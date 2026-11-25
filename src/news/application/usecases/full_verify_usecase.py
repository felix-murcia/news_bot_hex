from datetime import datetime
from typing import Optional, Dict

from src.news.domain.entities.verified_article import VerifiedArticle
from src.news.domain.ports import (
    ArticleRepository,
    VerifiedNewsRepository,
    PublishedUrlsRepository,
    KeywordsRepository,
    ScoringConfigRepository,
    FakeNewsModel,
    FrozenTermsRepository,
    GeneratedArticlesRepository,
)

import logging
import time
from typing import Callable

from src.news.domain.services.date_utils import (
    get_article_date,
    is_today_or_yesterday,
    parse_date_flexible,
)
from src.news.domain.services.scoring import (
    apply_diversity_penalty,
    apply_frozen_terms_penalty,
    check_breaking_keywords,
    compute_score,
    deduplicate_by_similarity,
    is_valid_score,
    resumir_noticia,
    sort_verified_news,
)
from src.news.domain.services.compute_editorial_score import compute_editorial_score

logger = logging.getLogger(__name__)

# Número de candidatas (mejor puntuadas) que se conservan para el fallback.
# Si la #1 falla (fecha vieja, artículo vacío, WP falla), se intenta con la #2, etc.
CANDIDATE_LIMIT = 5

# Decisiones editoriales que permiten ser candidata. Cualquier otro valor
# (descartar, None, vacío, desconocido) queda excluido (fail-closed).
ADMISSIBLE_EDITORIAL_DECISIONS = ("admitir", "fallback")


class FullVerifyNewsUseCase:
    """Caso de uso para verificación completa de noticias (DIP: inyección de repositorios)."""

    def __init__(
        self,
        generated_articles_repo: GeneratedArticlesRepository,
        verified_news_repo: VerifiedNewsRepository,
        published_urls_repo: PublishedUrlsRepository,
        keywords_repo: KeywordsRepository,
        scoring_config_repo: ScoringConfigRepository,
        categorizer: Callable[[str, str], str],
        frozen_terms_extractor: Callable[[str], list[str]],
        fake_news_model: Optional[FakeNewsModel] = None,
        frozen_terms_repo: Optional[FrozenTermsRepository] = None,
        config: Optional[Dict] = None,
    ):
        self.generated_articles_repo = generated_articles_repo
        self._verified_repo = verified_news_repo
        self._published_urls_repo = published_urls_repo
        self._keywords_repo = keywords_repo
        self._scoring_config_repo = scoring_config_repo
        self._categorizer = categorizer
        self._frozen_terms_extractor = frozen_terms_extractor
        self._fake_news_model = fake_news_model
        self._frozen_terms_repo = frozen_terms_repo
        self._config = config or {}
        self._weights = self._config.get(
            "weights", {"min_score_threshold": 5, "min_chars": 1000}
        )
        self._limits = self._config.get("limits", {"ttl_days": 30, "max_urls": 1000})

    def execute(self) -> dict:
        t0 = time.time()
        logger.info(f"[FULL_VERIFY] Iniciando verificación masiva")
        config = self._scoring_config_repo.get_scoring_config()
        logger.info(f"[FULL_VERIFY] Config cargado en {(time.time()-t0)*1000:.0f}ms")
        scoring_rules = config.get("scoring_rules", {})
        source_prioritarias = set(config.get("source_prioritarias", set()))
        weights = config.get("weights", {})

        trending_keywords = self._keywords_repo.get_trending_keywords()
        breaking_keywords = self._keywords_repo.get_breaking_keywords()

        # Query eficiente: solo artículos pendientes (no todo el histórico 66k)
        raw_articles = self.generated_articles_repo.get_pending_articles()
        logger.info(f"[FULL_VERIFY] {len(raw_articles)} artículos pendientes cargados en {(time.time()-t0)*1000:.0f}ms")

        if not raw_articles:
            logger.warning(f"[FULL_VERIFY] No hay artículos pendientes para procesar")
            return {
                "status": "error",
                "message": "No hay artículos pendientes para procesar.",
            }

        logger.info(f"[FULL_VERIFY] {len(raw_articles)} artículos para verificar en {(time.time()-t0)*1000:.0f}ms")
        verified = []
        processed_urls = []
        for article in raw_articles:
            title = article.get("title", "")
            desc = article.get("desc", "")
            url = article.get("url", "")
            processed_urls.append(url)

            if self._fake_news_model:
                is_real, confidence = self._fake_news_model.predict(title, desc)
            else:
                is_real, confidence = True, 1.0

            tema = self._categorizer(title, desc)
            score = compute_score(
                {
                    "title": title,
                    "desc": desc,
                    "url": url,
                    "publishedAt": article.get("publishedAt", ""),
                },
                tema,
                confidence,
                scoring_rules,
                source_prioritarias,
                trending_keywords,
                breaking_keywords,
                weights,
            )

            breaking_hits = check_breaking_keywords(title, desc, breaking_keywords)

            if not is_valid_score(
                score, breaking_hits, weights.get("min_score_threshold", 5)
            ):
                continue

            # Evaluación editorial en modo observación (no afecta selección ni publicación)
            editorial_score = None
            editorial_category = None
            editorial_decision = None
            justification = ""
            try:
                editorial_result = compute_editorial_score(title, desc, tema)
                editorial_score = editorial_result.get("editorial_score")
                editorial_category = editorial_result.get("editorial_category")
                editorial_decision = editorial_result.get("editorial_decision")
                justification = editorial_result.get("justification", "")
            except Exception as e:
                logger.warning(f"[FULL_VERIFY] Error evaluación editorial para '{title[:50]}': {e}")

            verified_article = VerifiedArticle(
                title=title,
                desc=desc,
                source=article.get("source", "NBES"),
                origin=article.get("origin", "Noticias Web"),
                url=url,
                publishedAt=datetime.now()
                if not article.get("publishedAt")
                else article.get("publishedAt"),
                tema=tema,
                resumen=resumir_noticia(title, desc),
                score=int(score),
                model_prediction="real" if is_real else "fake",
                confidence=confidence,
                verification={"verified": bool(is_real)},
                editorial_score=editorial_score,
                editorial_category=editorial_category,
                editorial_decision=editorial_decision,
                justification=justification,
            )
            verified.append(verified_article)

        logger.info(f"[FULL_VERIFY] {len(verified)} artículos verificados en {(time.time()-t0)*1000:.0f}ms")
        verificadas_sorted = sort_verified_news([v.to_dict() for v in verified])
        deduplicated = deduplicate_by_similarity(verificadas_sorted)

        recent_topics = self._published_urls_repo.get_recent_topics(hours=24)
        diversified = apply_diversity_penalty(deduplicated, recent_topics)

        if self._frozen_terms_repo:
            frozen_terms = self._frozen_terms_repo.get_active_terms(ttl_hours=5)
            diversified = apply_frozen_terms_penalty(diversified, frozen_terms)

        diversified_sorted = sort_verified_news(diversified)
        logger.info(f"[FULL_VERIFY] Ordenación y deduplicación completadas en {(time.time()-t0)*1000:.0f}ms")

        self._verified_repo.save_verified_all(
            [VerifiedArticle.from_dict(v) for v in diversified_sorted]
        )

        # Marcar TODOS los artículos procesados como verified (no repetirlos mañana)
        self.generated_articles_repo.mark_verified(processed_urls)

        # Política editorial en la SELECCIÓN: las candidatas admisibles ocupan las
        # plazas del top N, así una racha de contenido promocional no deja sin
        # candidatas válidas a la pipeline. Si no hay ninguna admisible se conserva
        # el orden original: PipelineRunner la excluye (fail-closed) y aborta.
        admissible = [
            v for v in diversified_sorted
            if v.get("editorial_decision") in ADMISSIBLE_EDITORIAL_DECISIONS
        ]
        pool = admissible or diversified_sorted
        top = pool[0] if pool else None
        if not top:
            self._verified_repo.delete_all_news()
            logger.warning(f"[FULL_VERIFY] Ninguna noticia pasó el filtro")
            return {"status": "warning", "message": "Ninguna noticia pasó el filtro."}

        # NO registrar candidatas en published_urls aquí: son solo candidatas, no
        # publicadas. Si se registraran, PipelineRunner las descartaría todas como
        # "ya publicadas" y la URL solo se escribe tras publicación confirmada en
        # WordPress (PipelineRunner → mark_as_published).
        candidates = pool[:CANDIDATE_LIMIT]

        # Freeze terms solo para el top candidate (comportamiento original)
        title = top.get("title", "")
        if self._frozen_terms_repo and title:
            terms = self._frozen_terms_extractor(title)
            if terms:
                self._frozen_terms_repo.freeze_terms(terms, title)

        self._verified_repo.delete_all_news()
        # Guardar las top N candidatas (no solo la #1) para permitir fallback.
        self._verified_repo.insert_news(
            [VerifiedArticle.from_dict(v) for v in candidates]
        )

        logger.info(f"[FULL_VERIFY] Completado en {(time.time()-t0)*1000:.0f}ms → top: {top.get('title','')[:60]} ({len(candidates)} candidatas registradas en published_urls)")

        return {
            "status": "success",
            "processed": len(raw_articles),
            "verified": len(verified),
            "deduplicated": len(deduplicated),
            "saved": len(candidates),
            "candidates": candidates,
        }
