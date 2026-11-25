"""Use case para transformar artículos raw (raw_news) a formato generated_articles.

Este paso conecta el flujo RSS_FETCH → FULL_VERIFICATION moviendo datos
desde la colección raw_news (ArticleRepository) a generated_articles
(GeneratedArticlesRepository), que es lo que FullVerifyNewsUseCase lee.

También filtra las noticias cuya fecha de publicación tiene más de 24h
para no procesarlas innecesariamente en FullVerify.
"""

from datetime import datetime, timezone
from typing import List, Dict, Optional

from src.news.domain.ports import ArticleRepository, GeneratedArticlesRepository
from src.news.domain.entities.article import Article

import logging

logger = logging.getLogger(__name__)


class PrepareArticlesUseCase:
    """Transforma artículos crudos de raw_news al formato expected por generated_articles.

    Filtra las noticias cuya fecha de publicación tiene más de 24h para no
    procesarlas innecesariamente en FullVerify.
    """

    def __init__(
        self,
        raw_articles_repo: ArticleRepository,
        generated_articles_repo: GeneratedArticlesRepository,
    ):
        self._raw_repo = raw_articles_repo
        self._generated_repo = generated_articles_repo

    def _is_recent(self, article: Article, max_age_hours: int = 24) -> bool:
        """Devuelve True si la fecha de publicación de la noticia es reciente.

        El entity usa `published_at` (snake_case), que se mapea a `publishedAt`
        (camelCase) en MongoDB via to_dict()/from_dict().
        El repositorio puede inyectar artículos con el campo MongoDB `publishedAt`
        directo (los Mocks de test usan ese nombre).
        """

        # Intentar primero el atributo Python del entity (published_at)
        published_at = getattr(article, "published_at", None)
        if published_at is None:
            # Fallback: intentar el campo MongoDB publishedAt (camelCase)
            published_at = getattr(article, "publishedAt", None)

        if not published_at:
            return True
        parsed_at: Optional[datetime] = None

        if isinstance(published_at, str):
            try:
                parsed_at = datetime.fromisoformat(
                    published_at.replace("Z", "+00:00")
                )
            except ValueError:
                pass
        elif isinstance(published_at, datetime):
            parsed_at = published_at

        if parsed_at is not None:
            if parsed_at.tzinfo is None:
                parsed_at = parsed_at.replace(tzinfo=timezone.utc)
            age_hours = (datetime.now(timezone.utc) - parsed_at).total_seconds() / 3600
            return age_hours <= max_age_hours
        return True

    def execute(self) -> dict:
        """Ejecuta la transformación y guardado.

        Returns:
            dict con status, processed count, y error si falla.
        """
        try:
            raw_articles = self._raw_repo.get_all_articles()
            if not raw_articles:
                logger.warning("[PREPARE] No hay artículos en raw_news para procesar")
                return {"status": "error", "message": "No hay artículos en raw_news para procesar", "processed": 0}

            # Filtrar noticias viejas (> 24h) y loguear cuántas se descartan
            recent_articles = []
            discarded_count = 0
            for article in raw_articles:
                if self._is_recent(article):
                    recent_articles.append(article)
                else:
                    discarded_count += 1
                    logger.info(
                        f"[PREPARE] Artículo descartado por antigüedad: {article.url} "
                        f"(fecha: {article.published_at})"
                    )

            # Convertir Article objects a dicts para generated_articles
            generated_articles = [article.to_dict() for article in recent_articles]

            # Guardar en generated_articles (sobrescribe la colección completa)
            success = self._generated_repo.save_all(generated_articles)
            if not success:
                return {"status": "error", "message": "Error guardando en generated_articles", "processed": 0}

            logger.info(
                f"[PREPARE] {len(generated_articles)} artículos preparados para verificación "
                f"({discarded_count} descartadas por antigüedad}})"
            )
            return {"status": "success", "processed": len(generated_articles)}

        except Exception as e:
            logger.error(f"[PREPARE] Error transformando artículos: {e}")
            return {"status": "error", "message": str(e), "processed": 0}