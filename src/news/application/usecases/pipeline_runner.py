"""PipelineRunner: ejecuta el pipeline completo (10 pasos) con estado, logging y métricas.

Extraído de execute_pipeline_async (B2). Mantiene toda la lógica original sin cambios.
"""

import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

from src.news.domain.ports import ContentExtractor
from src.shared.domain.ports.video_generator_port import VideoGeneratorPort
from src.shared.domain.services.ai_providers import AiProviders
from src.shared.utils.retry import FatalAuthError
# WordPressPublisher for reconciliation (FASE 4) - imported at top level per architecture rules
from src.shared.adapters.wordpress_publisher import WordPressPublisher

import logging
from src.news.application.usecases.pipeline_log_handler import (
    setup_pipeline_logging,
    teardown_pipeline_logging,
)
from src.news.application.usecases.pipeline_job import add_step, update_job_status
from src.news.application.usecases.content import run_content
from src.news.application.usecases.article import run as run_articles
from src.news.domain.entities.pipeline_job import (
    JobStatus,
    PipelineStepResult,
    ProcessingStepName,
    ProcessingStepStatus,
)
from src.news.domain.entities.processing_metric import (
    PipelineType,
    ProcessingMetric,
    StepMetric,
    StepStatus,
)

logger = logging.getLogger(__name__)
@dataclass
class PipelineContext:
    """Contexto compartido entre los pasos del pipeline. Se pasa por parámetro, no se guarda en self."""

    job_id: str
    provider: Optional[str] = None
    article: Optional[dict] = None
    post: Optional[dict] = None
    posts: Optional[list] = None
    images: Optional[list] = None
    audio_path: Optional[str] = None
    video_path: Optional[str] = None
    wp_url: Optional[str] = None
    candidates: Optional[list] = None


def _format_duration(milliseconds: int) -> str:
    """Convert milliseconds to human-readable hh:mm:ss format."""
    total_seconds = milliseconds // 1000
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _candidate_is_fresh(candidate: dict, max_age_hours: int = 24) -> bool:
    """Devuelve True si la candidata es reciente (no hay que rechazarla por fecha).

    No se rechaza por error de parseo: si la fecha no se puede leer, se asume fresca.
    """

    published_at = candidate.get("publishedAt")
    if not published_at:
        return False
    parsed_at: Optional[datetime] = None

    if isinstance(published_at, str):
        try:
            parsed_at = datetime.fromisoformat(
                published_at.replace("Z", "+00:00")
            )
        except ValueError:
            return False  # fecha no parseable → no elegible
    elif isinstance(published_at, datetime):
        parsed_at = published_at

    if parsed_at is not None:
        if parsed_at.tzinfo is None:
            parsed_at = parsed_at.replace(tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - parsed_at).total_seconds() / 3600
        if age_hours > max_age_hours:
            logger.warning(
                f"[PIPELINE-JOB] Candidata omitida (fecha: {parsed_at} | "
                f"antigüedad: {age_hours:.1f}h > {max_age_hours}h): "
                f"{candidate.get('url', 'unknown')}"
            )
            return False
    return True

def _execute_step(
    job_id: str,
    step_name: ProcessingStepName,
    step_func,
    metrics_steps: list,
    step_results: list,
) -> tuple[bool, str | None]:
    """Execute a single pipeline step. Returns (success, error_message).

    Detects both exceptions and error dict returns (e.g., {"status": "error", ...}).
    """
    is_critical = step_name.is_critical()
    add_step(job_id, step_name, ProcessingStepStatus.RUNNING)
    step_start_ns = time.time_ns()

    try:
        logger.info(f"[PIPELINE-JOB] {job_id} Ejecutando paso {step_name.value}...")
        result = step_func()
        step_duration_ms = (time.time_ns() - step_start_ns) // 1_000_000
        logger.info(f"[PIPELINE-JOB] {job_id} Paso {step_name.value} retornó en {step_duration_ms}ms")

        # Check if result is an error dict (e.g., {"status": "error", ...})
        if isinstance(result, dict) and result.get("status") == "error":
            error_msg = result.get("message", "Unknown error")
            logger.error(f"[PIPELINE-JOB] {job_id} {step_name.value} falló: {error_msg}")
            add_step(job_id, step_name, ProcessingStepStatus.ERROR)
            record_step_metric(metrics_steps, step_name.value, "FAILED", step_duration_ms, error_msg)
            step_results.append(PipelineStepResult(
                name=step_name,
                status=ProcessingStepStatus.ERROR,
                error=error_msg,
                critical=is_critical,
            ))
            return False, error_msg

        add_step(job_id, step_name, ProcessingStepStatus.OK)
        record_step_metric(metrics_steps, step_name.value, "OK", step_duration_ms)
        step_results.append(PipelineStepResult(
            name=step_name,
            status=ProcessingStepStatus.OK,
            critical=is_critical,
        ))
        logger.info(f"[PIPELINE-JOB] {job_id} {step_name.value} completado ({_format_duration(step_duration_ms)})")
        return True, None
    except Exception as e:
        step_duration_ms = (time.time_ns() - step_start_ns) // 1_000_000
        error_msg = str(e)
        logger.error(f"[PIPELINE-JOB] {job_id} Error en {step_name.value}: {e}")
        add_step(job_id, step_name, ProcessingStepStatus.ERROR)
        record_step_metric(metrics_steps, step_name.value, "FAILED", step_duration_ms, error_msg)
        step_results.append(PipelineStepResult(
            name=step_name,
            status=ProcessingStepStatus.ERROR,
            error=error_msg,
            critical=is_critical,
        ))
        return False, error_msg


def record_step_metric(metrics_steps: list, step_name: str, status: str, duration_ms: int, error: str = None):
    """Record a step metric."""
    try:
        step_status = StepStatus(status)
    except ValueError:
        step_status = StepStatus.FAILED

    metrics_steps.append(StepMetric(
        name=step_name,
        status=step_status,
        duration_ms=duration_ms,
        error=error,
    ))


class PipelineRunner:
    def __init__(
        self,
        generated_articles_repo,
        generated_posts_repo,
        verified_news_repo,
        published_urls_repo,
        rss_fetch_runner: Callable[[], dict],
        prepare_articles_runner: Callable[[], dict],
        full_verify_runner: Callable[[], dict],
        metrics_repo,
        social_publisher,
        tts_usecase,
        image_unsplash_runner: Callable[[], None],
        image_google_runner: Callable[[], None],
        image_enricher_runner: Callable[[], None],
        wordpress_runner: Callable[[dict, dict], Optional[dict]],
        video_generator_factory: Callable[[], VideoGeneratorPort],
        *,
        social_truncator: Callable[..., str],
        post_editor: Callable[..., str],
        cache_loader: Callable[..., tuple[Optional[str], str]],
        seo_helpers,
        ai_providers: AiProviders,
        content_extractor: Optional[ContentExtractor] = None,
    ):
        self._generated_articles_repo = generated_articles_repo
        self._generated_posts_repo = generated_posts_repo
        self._verified_news_repo = verified_news_repo
        self._published_urls_repo = published_urls_repo
        self._rss_fetch_runner = rss_fetch_runner
        self._prepare_articles_runner = prepare_articles_runner
        self._full_verify_runner = full_verify_runner
        self._metrics_repo = metrics_repo
        self._social_publisher = social_publisher
        self._tts_usecase = tts_usecase
        self._image_unsplash_runner = image_unsplash_runner
        self._image_google_runner = image_google_runner
        self._image_enricher_runner = image_enricher_runner
        self._wordpress_runner = wordpress_runner
        self._video_generator_factory = video_generator_factory
        self._social_truncator = social_truncator
        self._post_editor = post_editor
        self._cache_loader = cache_loader
        self._seo_helpers = seo_helpers
        self._ai_providers = ai_providers
        self._content_extractor = content_extractor

    def run(self, ctx: PipelineContext) -> None:
        log_handler = None
        try:
            try:
                log_handler = setup_pipeline_logging(ctx.job_id)
            except Exception as e:
                logger.error(f"[PIPELINE-JOB] {ctx.job_id} Error setup logging: {e}", exc_info=True)
                update_job_status(ctx.job_id, JobStatus.FAILED, f"Error en logging: {str(e)}", error=str(e))
                return

            metrics_steps = []
            step_results = []
            pipeline_start_ns = time.time_ns()

            try:
                update_job_status(ctx.job_id, JobStatus.RUNNING, "Pipeline iniciado")
                logger.info(f"[PIPELINE-JOB] {ctx.job_id} iniciado")

                # Step 1: Fetch RSS (CRITICAL)
                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.RSS_FETCH,
                    self._rss_fetch_runner,
                    metrics_steps,
                    step_results,
                )
                if not success:
                    raise RuntimeError(f"Fallo crítico en RSS: {error}")

                # Step 2: Prepare Articles (CRITICAL) - transform raw_news -> generated_articles
                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.PREPARE_ARTICLES,
                    self._prepare_articles_runner,
                    metrics_steps,
                    step_results,
                )
                if not success:
                    raise RuntimeError(f"Fallo crítico en Prepare Articles: {error}")

                # Capturar el resultado de Full Verify (para leer las candidatas top N).
                full_verify_result: Dict = {}

                # Step 3: Full Verification (CRITICAL)
                logger.info(f"[PIPELINE-JOB] {ctx.job_id} Iniciando FULL_VERIFICATION...")

                def _run_full_verify():
                    result = self._full_verify_runner()
                    if isinstance(result, dict):
                        full_verify_result.update(result)
                    return result

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.FULL_VERIFICATION,
                    _run_full_verify,
                    metrics_steps,
                    step_results,
                )
                logger.info(f"[PIPELINE-JOB] {ctx.job_id} FULL_VERIFICATION terminó (success={success}, error={error})")
                if not success:
                    raise RuntimeError(f"Fallo crítico en Verification: {error}")

                # Lista de candidatas ordenadas (top N) para fallback. Si la #1 falla,
                # se intenta con la #2, etc., hasta encontrar una publicable.
                ctx.candidates = full_verify_result.get("candidates", []) or []
                logger.info(
                    f"[PIPELINE-JOB] {ctx.job_id} Candidatas disponibles: {len(ctx.candidates)}"
                )

                # Fail-fast temprano: si no hay noticias candidatas válidas tras Full
                # Verification, abortar ANTES de llamar al LLM (paso 4) para no gastar
                # tokens de OpenRouter ni tiempo innecesariamente.
                if not ctx.candidates:
                    error_msg = "No hay noticias candidatas para procesar"
                    logger.error(
                        f"[PIPELINE-JOB] {ctx.job_id} {error_msg}. Abortando pasos 4-11."
                    )
                    raise RuntimeError(error_msg)

                # Filtrar candidatas por freshness (antigüedad ≤ 24h) ANTES de
                # llamar al LLM. Evita invocar al proveedor IA cuando ninguna
                # candidata cumple los requisitos deterministas.
                fresh_candidates = [c for c in ctx.candidates if _candidate_is_fresh(c)]
                if not fresh_candidates:
                    error_msg = (
                        "No hay noticias candidatas elegibles (todas >24h). "
                        "Abortando antes de LLM."
                    )
                    logger.warning(
                        f"[PIPELINE-JOB] {ctx.job_id} {error_msg}"
                    )
                    raise RuntimeError(error_msg)

                ctx.candidates = fresh_candidates

                # --- Filtro editorial (FASE 2B) ---
                # Fail-closed: solo se admiten decisiones editoriales EXPLÍCITAS y VÁLIDAS.
                # Valores válidos: "admitir", "fallback".
                # Valores que EXCLUYEN: "descartar", None, campo ausente, "", desconocidos.
                editorial_filtered: List[Dict] = []
                for candidate in ctx.candidates:
                    decision = candidate.get("editorial_decision")
                    candidate_url = candidate.get("url", "unknown")

                    # Validar que la decisión sea explícita y válida
                    if decision not in ("admitir", "fallback"):
                        # Log específico según el caso
                        if decision == "descartar":
                            logger.info(
                                f"[PIPELINE-JOB] {ctx.job_id} Candidata excluida (editorial descartar): {candidate_url}"
                            )
                        elif decision is None:
                            logger.info(
                                f"[PIPELINE-JOB] {ctx.job_id} Candidata excluida (editorial_decision ausente o None): {candidate_url}"
                            )
                        elif decision == "":
                            logger.info(
                                f"[PIPELINE-JOB] {ctx.job_id} Candidata excluida (editorial_decision vacío): {candidate_url}"
                            )
                        else:
                            logger.warning(
                                f"[PIPELINE-JOB] {ctx.job_id} Candidata excluida (editorial_decision inválido '{decision}'): {candidate_url}"
                            )
                        continue

                    editorial_filtered.append(candidate)

                # Si todas las candidatas fueron descartadas, editorial_filtered quedará vacío.
                # No continuar con el pipeline: sin candidatas admisibles no hay nada que publicar.
                if not editorial_filtered:
                    logger.warning(
                        f"[PIPELINE-JOB] {ctx.job_id} Todas las candidatas fueron descartadas por filtro editorial. Abortando."
                    )
                    raise RuntimeError("Todas las candidatas fueron descartadas por política editorial")

                ctx.candidates = editorial_filtered
                logger.info(
                    f"[PIPELINE-JOB] {ctx.job_id} Candidatas tras filtro editorial: {len(ctx.candidates)}"
                )

                # Step 4: Generate Posts (ENRICHMENT) - posts para las candidatas elegibles
                logger.info(f"[PIPELINE-JOB] {ctx.job_id} Iniciando GENERATE_POSTS (llamadas a LLM)...")
                all_posts: List[Dict] = []

                def _posts_for(url: str) -> None:
                    """Genera el post de UNA candidata. Solo la ganadora se procesa;
                    las demás se generan bajo demanda si el bucle llega a ellas."""
                    posts = run_content(
                        use_gemini=True,
                        mode="news",
                        ai_providers=self._ai_providers,
                        generated_posts_repo=self._generated_posts_repo,
                        verified_news_repo=self._verified_news_repo,
                        social_truncator=self._social_truncator,
                        post_editor=self._post_editor,
                        cache_loader=self._cache_loader,
                        limit=1,
                        url=url,
                    )
                    if isinstance(posts, list):
                        all_posts.extend(posts)
                    elif posts:
                        all_posts.append(posts)

                def _run_posts():
                    if ctx.candidates:
                        _posts_for(ctx.candidates[0].get("url") or "")
                    return None

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.GENERATE_POSTS,
                    _run_posts,
                    metrics_steps,
                    step_results,
                )
                logger.info(f"[PIPELINE-JOB] {ctx.job_id} GENERATE_POSTS terminó (success={success}, error={error})")
                ctx.posts = all_posts
                ctx.post = all_posts[0] if all_posts else None
                if ctx.post:
                    logger.info(
                        f"[PIPELINE-JOB] {ctx.job_id} Post ganador capturado: url={ctx.post.get('url')}"
                    )
                if not success:
                    raise RuntimeError(f"Fallo en Posts: {error}")

                # Si Full Verify no devolvió candidatas, usar el post del paso 4
                # como candidata única (compatibilidad con el flujo original).
                if not ctx.candidates and ctx.post:
                    ctx.candidates = [{"url": ctx.post.get("url")}]

                # --- Bucle de candidatas (paso 5) ---
                # Se genera artículo para cada candidata hasta que una lo logre.
                # SÍ se publica en WordPress aquí; la publicación real se hará después
                # del enriquecimiento multimedia en un único punto (step 10 posterior).
                # El bucle solo selecciona la primera candidata cuya artículo se genere.
                winner_found = False
                
                # Cargar URLs ya publicadas para deduplicación
                limits = getattr(self, '_scoring_limits', None)
                if limits is None:
                    # Obtener límites de configuración si están disponibles
                    limits = {"ttl_days": 30, "max_urls": 1000}
                published_urls = self._published_urls_repo.get_urls(
                    limits.get("ttl_days", 30), limits.get("max_urls", 1000)
                )
                
                # Worker ID único para esta ejecución del pipeline
                worker_id = f"pipeline-{ctx.job_id[:8]}"
                
                for candidate in (ctx.candidates or []):
                    candidate_url = candidate.get("url") or ""
                    if not candidate_url:
                        continue

                    # Deduplicación: excluir candidatas ya publicadas
                    TRACKING_QUERY_PARAMS = frozenset({
                        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
                        "traffic_source", "fbclid", "gclid", "msclkid", "ref", "source",
                        "share", "cid", "variant", "segment", "mc_cid", "mc_eid",
                    })
                    def normalize_url(url: str) -> str:
                        try:
                            parsed = urlparse(url)
                            scheme = parsed.scheme.lower()
                            netloc = parsed.netloc.lower()
                            path = parsed.path.rstrip("/").lower() or "/"
                            query_params = parse_qsl(parsed.query, keep_blank_values=True)
                            filtered_params = [(k, v) for k, v in query_params if k.lower() not in TRACKING_QUERY_PARAMS]
                            query = urlencode(filtered_params)
                            normalized = urlunparse((scheme, netloc, path, parsed.params, query, ""))
                            return normalized
                        except Exception:
                            return url.strip().rstrip("/").lower()
                    
                    # Comparar en forma normalizada en ambos lados: lo guardado en
                    # published_urls es la URL original (con UTM, barra final, etc.).
                    normalized_candidate_url = normalize_url(candidate_url)
                    normalized_published = {normalize_url(u) for u in published_urls}
                    if normalized_candidate_url in normalized_published:
                        logger.info(
                            f"[PIPELINE-JOB] {ctx.job_id} Candidata omitida (ya publicada): {candidate_url}"
                        )
                        continue

                    # Freshness: omitir candidatas con fecha > 24h.
                    if not _candidate_is_fresh(candidate):
                        logger.info(
                            f"[PIPELINE-JOB] {ctx.job_id} Candidata omitida (fecha no reciente): {candidate_url}"
                        )
                        continue

                    # RESERVA ATÓMICA: Intentar adquirir reserva para esta candidata
                    if not self._published_urls_repo.acquire_reservation(candidate_url, worker_id, ttl_hours=24):
                        logger.info(
                            f"[PIPELINE-JOB] {ctx.job_id} Candidata omitida (reserva activa por otro worker): {candidate_url}"
                        )
                        continue

                    # Post de esta candidata: el de la #1 viene del paso 4; los
                    # fallbacks se generan aquí, solo si el bucle llega a ellos.
                    def _find_post() -> Optional[dict]:
                        return next(
                            (
                                p
                                for p in all_posts
                                if (p.get("url") or "") == candidate_url
                            ),
                            None,
                        )

                    ctx.post = _find_post()
                    if not ctx.post:
                        try:
                            _posts_for(candidate_url)
                        except FatalAuthError as e:
                            raise RuntimeError(f"Error de autenticación fatal: {e}")
                        except Exception as e:
                            logger.error(
                                f"[PIPELINE-JOB] {ctx.job_id} Error generando post para {candidate_url}: {e}"
                            )
                        ctx.post = _find_post()
                        ctx.posts = all_posts
                    if not ctx.post:
                        # Liberar reserva si no hay post
                        self._published_urls_repo.release_reservation(candidate_url, worker_id)
                        continue

                    # Generar artículo para esta candidata.
                    try:
                        articles = run_articles(
                            use_gemini=True,
                            ai_providers=self._ai_providers,
                            generated_articles_repo=self._generated_articles_repo,
                            generated_posts_repo=self._generated_posts_repo,
                            verified_news_repo=self._verified_news_repo,
                            seo_helpers=self._seo_helpers,
                            content_extractor=self._content_extractor,
                            candidate_url=candidate_url,
                        )
                        ctx.article = (
                            articles[0] if isinstance(articles, list) and articles else None
                        )
                    except FatalAuthError as e:
                        # Error de autenticación global (401/403): abortar el
                        # pipeline inmediatamente, sin probar otras candidatas.
                        logger.error(
                            f"[PIPELINE-JOB] {ctx.job_id} Error de autenticación fatal: {e}"
                        )
                        raise RuntimeError(f"Error de autenticación fatal: {e}")
                    except Exception as e:
                        logger.error(
                            f"[PIPELINE-JOB] {ctx.job_id} Error generando artículo para {candidate_url}: {e}"
                        )
                        ctx.article = None
                        # Liberar reserva en caso de error
                        self._published_urls_repo.release_reservation(candidate_url, worker_id)
                        continue
                    if not ctx.article:
                        # Liberar reserva si no se generó artículo
                        self._published_urls_repo.release_reservation(candidate_url, worker_id)
                        continue

                    # Candidata seleccionada como ganador (primera que genera artículo).
                    winner_found = True
                    logger.info(
                        f"[PIPELINE-JOB] {ctx.job_id} Candidata seleccionada: {candidate_url}"
                    )
                    break

                if not winner_found:
                    msg = (
                        "No se generó ningún artículo para las candidatas; "
                        "el pipeline finaliza sin publicar."
                    )

                    def _run_wp_fail():
                        return {"status": "error", "message": msg}

                    _execute_step(
                        ctx.job_id,
                        ProcessingStepName.PUBLISH_WORDPRESS,
                        _run_wp_fail,
                        metrics_steps,
                        step_results,
                    )
                    raise RuntimeError(msg)

                # URL de la ganadora para imágenes/enriquecimiento.
                winning_url = (
                    ctx.article.get("original_url")
                    if ctx.article
                    else (ctx.post.get("url") if ctx.post else "")
                ) or ""
                logger.info(
                    f"[PIPELINE-JOB] {ctx.job_id} Noticia ganadora para enriquecimiento: {winning_url}"
                )

                # Step 5 (registro): Generar Articles (ya generado en el bucle; no se regenera dos veces).
                logger.info(f"[PIPELINE-JOB] {ctx.job_id} Iniciando GENERATE_ARTICLES (llamadas a LLM)...")
                articles_result: List[Dict] = []

                def _run_articles():
                    if ctx.article is not None:
                        # Artículo ya generado en el bucle de candidatas.
                        return None
                    articles = run_articles(
                        use_gemini=True,
                        ai_providers=self._ai_providers,
                        generated_articles_repo=self._generated_articles_repo,
                        generated_posts_repo=self._generated_posts_repo,
                        verified_news_repo=self._verified_news_repo,
                        seo_helpers=self._seo_helpers,
                        content_extractor=self._content_extractor,
                    )
                    if isinstance(articles, list):
                        articles_result.extend(articles)
                    elif articles:
                        articles_result.append(articles)
                    return None

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.GENERATE_ARTICLES,
                    _run_articles,
                    metrics_steps,
                    step_results,
                )
                logger.info(f"[PIPELINE-JOB] {ctx.job_id} GENERATE_ARTICLES terminó (success={success}, error={error})")
                if ctx.article:
                    logger.info(
                        f"[PIPELINE-JOB] {ctx.job_id} Artículo ganador: original_url={ctx.article.get('original_url')}"
                    )
                if not success:
                    raise RuntimeError(f"Fallo crítico en Articles: {error}")

                # Fail-fast global: si no hay artículo ganador tras Generate Articles,
                # no continuar con Audio, Video, WordPress ni Social (pasos 6-11).
                if not ctx.article:
                    error_msg = "[PIPELINE] No hay artículo ganador. Abortando pasos 6-11."
                    logger.error(f"[PIPELINE-JOB] {ctx.job_id} {error_msg}")
                    raise RuntimeError(error_msg)

                # Step 6: Fetch Images (ENRICHMENT) - solo noticia ganadora
                def _run_fetch_images():
                    if not winning_url:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} FETCH_IMAGES omitido: no hay noticia ganadora"
                        )
                        return None
                    return (
                        self._image_unsplash_runner(url=winning_url),
                        self._image_google_runner(url=winning_url),
                    )

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.FETCH_IMAGES,
                    _run_fetch_images,
                    metrics_steps,
                    step_results,
                )

                # Step 7: Enrich Images (ENRICHMENT) - solo noticia ganadora
                def _run_enrich_images():
                    if not winning_url:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} ENRICH_IMAGES omitido: no hay noticia ganadora"
                        )
                        return None
                    return self._image_enricher_runner(url=winning_url)

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.ENRICH_IMAGES,
                    _run_enrich_images,
                    metrics_steps,
                    step_results,
                )

                # Transferir image_url desde MongoDB a ctx.article y ctx.post para que esté disponible en la publicación
                # El enriquecedor de imágenes establece image_url en los artículos de MongoDB,
                # pero no en ctx.article ni ctx.post en memoria.
                if winning_url:
                    article_from_mongo = self._generated_articles_repo.get_by_original_url(winning_url)
                    if article_from_mongo and article_from_mongo.get("image_url"):
                        ctx.article["image_url"] = article_from_mongo["image_url"]
                        # También transferir a ctx.post para el publisher de redes sociales (Bluesky, Mastodon)
                        ctx.post["image_url"] = article_from_mongo["image_url"]
                        logger.info(
                            f"[PIPELINE-JOB] {ctx.job_id} image_url transferido a ctx.article y ctx.post: {ctx.article['image_url']}"
                        )

                # Step 8: Generate Audio (ENRICHMENT) - single-item para la noticia ganadora
                def _run_audio():
                    if not ctx.article:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} AUDIO omitido: no hay artículo ganador"
                        )
                        return None
                    # Obtener el artículo desde Mongo (tiene _id) usando la URL original del ganador
                    article = self._generated_articles_repo.get_by_original_url(
                        ctx.article.get("original_url", "")
                    )
                    if not article:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} AUDIO omitido: artículo no encontrado en Mongo "
                            f"(original_url={ctx.article.get('original_url')})"
                        )
                        return None
                    updated = self._tts_usecase.execute(article)
                    audio_path = updated.get("tts_audio_path")
                    if audio_path:
                        article_id = article.get("_id")
                        if article_id:
                            self._generated_articles_repo.update_tts_audio_path(str(article_id), audio_path)
                            # Transferir tts_audio_path a ctx.article para que esté disponible en la publicación
                            ctx.article["tts_audio_path"] = audio_path
                            logger.info(
                                f"[PIPELINE-JOB] {ctx.job_id} Audio generado para artículo ganador: {audio_path}"
                            )
                    else:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} No se generó audio para el artículo ganador"
                        )
                    return None

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.GENERATE_AUDIO,
                    _run_audio,
                    metrics_steps,
                    step_results,
                )

                # Step 9: Generate Video (ENRICHMENT) - single-item para la noticia ganadora
                def _run_video():
                    if not ctx.article:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} VIDEO omitido: no hay artículo ganador"
                        )
                        return None
                    article = self._generated_articles_repo.get_by_original_url(
                        ctx.article.get("original_url", "")
                    )
                    if not article:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} VIDEO omitido: artículo no encontrado en Mongo "
                            f"(original_url={ctx.article.get('original_url')})"
                        )
                        return None
                    audio_path = article.get("tts_audio_path")
                    if not audio_path or not os.path.exists(audio_path):
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} VIDEO omitido: no hay audio para el artículo ganador"
                        )
                        return None
                    video_gen = self._video_generator_factory()
                    if video_gen.is_available():
                        video_path = video_gen.create_video_from_audio(
                            audio_path=audio_path,
                            image=article.get("image_url"),
                        )
                        if video_path:
                            article_id = article.get("_id")
                            if article_id:
                                self._generated_articles_repo.update_generated_video_path(str(article_id), video_path)
                                logger.info(
                                    f"[PIPELINE-JOB] {ctx.job_id} Video generado para artículo ganador: {video_path}"
                                )
                    return None

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.GENERATE_VIDEO,
                    _run_video,
                    metrics_steps,
                    step_results,
                )

                # Transferir video_path desde MongoDB a ctx.article para que esté disponible
                # en la publicación de WordPress y redes sociales.
                # El generador de video persiste video_path en MongoDB (campo generated_video_path),
                # pero no lo actualiza en ctx.article en memoria.
                article_from_mongo = self._generated_articles_repo.get_by_original_url(
                    ctx.article.get("original_url", "")
                )
                if article_from_mongo and article_from_mongo.get("generated_video_path"):
                    video_path = article_from_mongo["generated_video_path"]
                    ctx.article["video_path"] = video_path
                    # También transferir video_path a ctx.post para el publisher de redes sociales
                    ctx.post["video_path"] = video_path
                    logger.info(
                        f"[PIPELINE-JOB] {ctx.job_id} video_path transferido a ctx.article y ctx.post: {video_path}"
                    )

                # Step 10: WordPress (CRITICAL) - single-item para la noticia ganadora
                def _run_wordpress():
                    if not ctx.article or not ctx.post:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} WORDPRESS omitido: no hay artículo/post ganador"
                        )
                        return None
                    result = self._wordpress_runner(ctx.article, ctx.post)
                    # Capturar la URL de WordPress devuelta por publish_article()
                    if isinstance(result, dict):
                        wp_url = result.get("url") or ""
                        if wp_url:
                            ctx.wp_url = wp_url
                            # Persistir wp_url en el artículo en MongoDB
                            article_from_mongo = self._generated_articles_repo.get_by_original_url(
                                ctx.article.get("original_url", "")
                            )
                            if article_from_mongo and article_from_mongo.get("_id"):
                                self._generated_articles_repo.update_wp_url(
                                    str(article_from_mongo["_id"]), wp_url
                                )
                                logger.info(
                                    f"[PIPELINE-JOB] {ctx.job_id} wp_url persistido en artículo: {wp_url}"
                                )
                            # También actualizar ctx.article y ctx.post en memoria
                            ctx.article["wp_url"] = wp_url
                            ctx.post["wp_url"] = wp_url
                            logger.info(
                                f"[PIPELINE-JOB] {ctx.job_id} URL WordPress capturada (paso 10): {wp_url}"
                            )
                            # COMPLETAR RESERVA con wp_url
                            try:
                                self._published_urls_repo.complete_reservation(
                                    ctx.article.get("original_url", ""), worker_id, wp_url
                                )
                                logger.info(
                                    f"[PIPELINE-JOB] {ctx.job_id} Reserva completada con wp_url: {wp_url}"
                                )
                                # Marcar URL como publicada de forma permanente
                                self._published_urls_repo.mark_as_published(
                                    ctx.article.get("original_url", ""), wp_url
                                )
                            except Exception as e:
                                logger.warning(
                                    f"[PIPELINE-JOB] {ctx.job_id} Error completando reserva: {e}"
                                )
                        elif result.get("status") == "error":
                            # MANEJO DE TIMEOUT/ERROR: Intentar reconciliación
                            error_msg = result.get("message", "Error desconocido en WordPress")
                            is_timeout = "timeout" in error_msg.lower() or "timed out" in error_msg.lower() or "connection" in error_msg.lower()
                            
                            if is_timeout:
                                logger.warning(
                                    f"[PIPELINE-JOB] {ctx.job_id} Timeout en WordPress, intentando reconciliación..."
                                )
                                # Intentar reconciliar con WordPressPublisher
                                ambiguous = False
                                try:
                                    wp_publisher = WordPressPublisher()
                                    reconcile_result = wp_publisher.reconcile_post(ctx.article)
                                    if reconcile_result and reconcile_result.get("found"):
                                        recovered_wp_url = reconcile_result.get("wp_url")
                                        if recovered_wp_url:
                                            ctx.wp_url = recovered_wp_url
                                            ctx.article["wp_url"] = recovered_wp_url
                                            ctx.post["wp_url"] = recovered_wp_url
                                            logger.info(
                                                f"[PIPELINE-JOB] {ctx.job_id} Reconciliación exitosa tras timeout: wp_url={recovered_wp_url}"
                                            )
                                            # Persistir wp_url recuperado
                                            if article_from_mongo and article_from_mongo.get("_id"):
                                                self._generated_articles_repo.update_wp_url(
                                                    str(article_from_mongo["_id"]), recovered_wp_url
                                                )
                                            # Completar reserva con wp_url recuperado
                                            self._published_urls_repo.complete_reservation(
                                                ctx.article.get("original_url", ""), worker_id, recovered_wp_url
                                            )
                                            # Marcar URL como publicada de forma permanente tras reconciliación
                                            self._published_urls_repo.mark_as_published(
                                                ctx.article.get("original_url", ""), recovered_wp_url
                                            )
                                            # Retornar éxito simulado para continuar
                                            return {"status": "success", "url": recovered_wp_url, "reconciled": True}
                                    elif reconcile_result and reconcile_result.get("ambiguous"):
                                        ambiguous = True
                                        logger.error(
                                            f"[PIPELINE-JOB] {ctx.job_id} Reconciliación AMBIGUA: múltiples posts "
                                            f"coinciden. Reserva conservada, NO se republica."
                                        )
                                except Exception as e:
                                    logger.error(f"[PIPELINE-JOB] {ctx.job_id} Error en reconciliación: {e}")

                                if ambiguous:
                                    # Fail-safe: NO liberar reserva, NO republicar.
                                    raise RuntimeError(
                                        "Reconciliación ambigua en WordPress: múltiples posts coinciden; "
                                        "no se libera la reserva ni se republica. Requiere intervención manual."
                                    )

                            # Si no se pudo reconciliar, liberar reserva y propagar error
                            if ctx.article and ctx.article.get("original_url"):
                                self._published_urls_repo.release_reservation(
                                    ctx.article["original_url"], worker_id
                                )
                            raise RuntimeError(f"Fallo crítico en WordPress: {error_msg}")
                    return result

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.PUBLISH_WORDPRESS,
                    _run_wordpress,
                    metrics_steps,
                    step_results,
                )
                if not success:
                    # Liberar reserva si falla WordPress
                    if ctx.article and ctx.article.get("original_url"):
                        self._published_urls_repo.release_reservation(
                            ctx.article["original_url"], worker_id
                        )
                    raise RuntimeError(f"Fallo crítico en WordPress: {error}")

                # Step 11: Social Networks (CRITICAL) - single-item para la noticia ganadora
                def _run_social():
                    if not ctx.post:
                        logger.warning(
                            f"[PIPELINE-JOB] {ctx.job_id} SOCIAL omitido: no hay post ganador"
                        )
                        return None
                    # Fail-fast: si no hay URL de WordPress (paso 10 omitido o fallido),
                    # no publicar en redes sociales con la URL original de la noticia.
                    wp_url = ctx.wp_url or ""
                    if not wp_url:
                        error_msg = (
                            "No hay URL de WordPress (paso 10 omitido o fallido); "
                            "no se publicará en redes sociales con la URL original de la noticia"
                        )
                        logger.error(f"[PIPELINE-JOB] {ctx.job_id} {error_msg}")
                        raise RuntimeError(error_msg)
                    # Reemplazar la URL original por la de WordPress en el texto del post
                    # antes de publicar en redes sociales (paso 11).
                    tweet = ctx.post.get("tweet", "")
                    original_url = (
                        ctx.post.get("url")
                        or ctx.post.get("original_url")
                        or ""
                    )
                    if original_url and original_url in tweet:
                        ctx.post["tweet"] = tweet.replace(original_url, wp_url)
                        logger.info(
                            f"[PIPELINE-JOB] {ctx.job_id} URL original reemplazada por WP en tweet"
                        )
                    elif "http" not in tweet:
                        # Añadir "Más info: <url_wordpress>" respetando el límite de 280 caracteres
                        suffix = f" Más info: {wp_url}"
                        if len(tweet) + len(suffix) <= 280:
                            ctx.post["tweet"] = tweet + suffix
                            logger.info(
                                f"[PIPELINE-JOB] {ctx.job_id} URL de WordPress añadida al tweet"
                            )
                    # Exponer wp_url también como metadata del post (social.py la usa)
                    ctx.post["wp_url"] = wp_url
                    self._social_publisher.publish(ctx.post)
                    logger.info(f"[PIPELINE-JOB] {ctx.job_id} Redes sociales completadas (single post)")

                success, error = _execute_step(
                    ctx.job_id,
                    ProcessingStepName.PUBLISH_SOCIAL,
                    _run_social,
                    metrics_steps,
                    step_results,
                )
                if not success:
                    raise RuntimeError(f"Fallo crítico en Social: {error}")

                # All steps completed - determine final status
                failed_critical = [s for s in step_results if s.status == ProcessingStepStatus.ERROR and s.critical]
                failed_enrichment = [s for s in step_results if s.status == ProcessingStepStatus.ERROR and not s.critical]

                if failed_critical:
                    final_status = JobStatus.FAILED
                    error_msg = f"Fallo crítico: {', '.join(s.name.value for s in failed_critical)}"
                    failed_steps = [s.name.value for s in failed_critical] + [s.name.value for s in failed_enrichment]
                elif failed_enrichment:
                    final_status = JobStatus.PARTIAL
                    error_msg = f"Fallo en enriquecimiento: {', '.join(s.name.value for s in failed_enrichment)}"
                    failed_steps = [s.name.value for s in failed_enrichment]
                else:
                    final_status = JobStatus.COMPLETED
                    error_msg = None
                    failed_steps = []

                update_job_status(ctx.job_id, final_status, error_msg or "Pipeline completado", error=error_msg)
                logger.info(f"[PIPELINE-JOB] {ctx.job_id} {final_status.value.upper()}")

                # Save metrics to database
                try:
                    pipeline_duration_ms = (time.time_ns() - pipeline_start_ns) // 1_000_000
                    has_failures = any(step.status == StepStatus.FAILED for step in metrics_steps)
                    success = not has_failures

                    metric = ProcessingMetric(
                        execution_id=ctx.job_id,
                        pipeline_type=PipelineType.NEWS,
                        steps=metrics_steps,
                        total_duration_ms=pipeline_duration_ms,
                        success=success,
                        created_at=datetime.now(),
                    )

                    self._metrics_repo.save(metric)
                    logger.info(
                        f"[PIPELINE-JOB] {ctx.job_id} Métricas guardadas: "
                        f"{pipeline_duration_ms}ms, {len(metrics_steps)} pasos, success={success}"
                    )
                except Exception as e:
                    logger.warning(f"[PIPELINE-JOB] {ctx.job_id} No se pudieron guardar métricas: {e}")

            except Exception as e:
                logger.error(f"[PIPELINE-JOB] {ctx.job_id} Error general: {e}", exc_info=True)
                update_job_status(ctx.job_id, JobStatus.FAILED, f"Error: {str(e)}", error=str(e))

                try:
                    pipeline_duration_ms = (time.time_ns() - pipeline_start_ns) // 1_000_000
                    metric = ProcessingMetric(
                        execution_id=ctx.job_id,
                        pipeline_type=PipelineType.NEWS,
                        steps=metrics_steps,
                        total_duration_ms=pipeline_duration_ms,
                        success=False,
                        created_at=datetime.now(),
                    )

                    self._metrics_repo.save(metric)
                    logger.debug(f"[PIPELINE-JOB] {ctx.job_id} Métricas de error guardadas")
                except Exception as metric_err:
                    logger.warning(f"[PIPELINE-JOB] {ctx.job_id} No se pudieron guardar métricas de error: {metric_err}")

        finally:
            # Cleanup logging handler
            if log_handler:
                teardown_pipeline_logging(log_handler)
