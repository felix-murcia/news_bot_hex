from datetime import datetime, timedelta
from typing import List, Optional, Set
from bson import ObjectId
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

from src.news.domain.entities.article import Article
from src.news.domain.entities.verified_article import VerifiedArticle
from src.news.domain.exceptions import RepositoryError
from src.news.domain.ports import (
    RSSSourceRepository,
    ArticleRepository,
    VerifiedNewsRepository,
    PublishedUrlsRepository,
    FrozenTermsRepository,
    KeywordsRepository,
    ScoringConfigRepository,
    GeneratedPostsRepository,
    GeneratedArticlesRepository,
)

from config.logging_config import get_logger


# Tracking query parameters to strip for URL normalization
TRACKING_QUERY_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "traffic_source", "fbclid", "gclid", "msclkid", "ref", "source",
    "share", "cid", "variant", "segment", "mc_cid", "mc_eid",
})

logger = get_logger("news_bot.infra.news_adapters")


class MongoRSSSourceRepository(RSSSourceRepository):
    COLLECTION_NAME = "sources_rss"

    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db
        self._collection = self._db[self.COLLECTION_NAME]

    def get_all_sources(self) -> List[dict]:
        try:
            result = self._collection.find_one({"_id": "sources"})
            if result and "sources" in result:
                return result["sources"]
            return []
        except Exception as e:
            logger.error(f"Error retrieving RSS sources: {e}")
            return []

    def get_source_by_origin(self, origin: str) -> dict | None:
        sources = self.get_all_sources()
        for src in sources:
            if src.get("origin") == origin:
                return src
        return None


class MongoArticleRepository(ArticleRepository):
    COLLECTION_NAME = "raw_news"

    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db
        self._collection = self._db[self.COLLECTION_NAME]

    def get_all_articles(self) -> List[Article]:
        try:
            raw = list(self._collection.find({}))
            return [Article.from_dict(item) for item in raw]
        except Exception as e:
            logger.error(f"Error retrieving raw news: {e}")
            return []

    def get_recent_articles(self, days: int = 2) -> List[Article]:
        try:
            cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat() + "Z"
            raw = list(self._collection.find(
                {"publishedAt": {"$gte": cutoff}},
            ))
            if not raw:
                raw = list(self._collection.find({}).sort("_id", -1).limit(500))
            logger.info(f"[RAW] Loaded {len(raw)} recent articles (last {days} days)")
            return [Article.from_dict(item) for item in raw]
        except Exception as e:
            logger.error(f"Error retrieving recent raw news: {e}")
            return []

    def insert_articles(self, articles: List[Article]) -> bool:
        try:
            data = [a.to_dict() for a in articles]
            self._collection.insert_many(data)
            return True
        except Exception as e:
            logger.error(f"Error inserting raw news: {e}")
            return False

    def count_articles(self) -> int:
        try:
            return self._collection.count_documents({})
        except Exception as e:
            logger.error(f"Error counting raw news: {e}")
            raise RepositoryError(f"Error counting articles: {e}") from e


class MongoVerifiedNewsRepository(VerifiedNewsRepository):
    COLLECTION_NAME = "verified_news"

    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db
        self._collection = self._db[self.COLLECTION_NAME]

    def get_all_news(self) -> List[VerifiedArticle]:
        try:
            raw = list(self._collection.find({}, {"_id": 0}))
            return [VerifiedArticle.from_dict(item) for item in raw]
        except Exception as e:
            logger.error(f"Error retrieving verified news: {e}")
            return []

    @staticmethod
    def _normalize_url(url: str) -> str:
        """Normalize URL for comparison: strip tracking params, trailing slash, lowercase scheme/host/path."""
        try:
            parsed = urlparse(url)
            # Lowercase scheme, host, and path
            scheme = parsed.scheme.lower()
            netloc = parsed.netloc.lower()
            path = parsed.path.rstrip("/").lower() or "/"
            # Strip tracking query parameters
            query_params = parse_qsl(parsed.query, keep_blank_values=True)
            filtered_params = [(k, v) for k, v in query_params if k.lower() not in TRACKING_QUERY_PARAMS]
            query = urlencode(filtered_params)
            # Reconstruct normalized URL
            normalized = urlunparse((scheme, netloc, path, parsed.params, query, ""))
            return normalized
        except Exception:
            return url.strip().rstrip("/").lower()

    def _get_url_variants(self, url: str) -> List[str]:
        """Generate URL variants to try for matching."""
        normalized = self._normalize_url(url)
        variants = [url, normalized]
        # Also try with/without trailing slash
        if url.endswith("/"):
            variants.append(url.rstrip("/"))
        else:
            variants.append(url + "/")
        if normalized.endswith("/"):
            variants.append(normalized.rstrip("/"))
        else:
            variants.append(normalized + "/")
        # Deduplicate preserving order
        seen = set()
        unique = []
        for v in variants:
            if v not in seen:
                seen.add(v)
                unique.append(v)
        return unique

    def get_news_by_url(self, url: str) -> VerifiedArticle | None:
        try:
            # Try exact match first (fast path)
            raw = self._collection.find_one({"url": url}, {"_id": 0})
            if raw:
                return VerifiedArticle.from_dict(raw)
            # Try normalized variants
            for variant in self._get_url_variants(url):
                if variant == url:
                    continue
                raw = self._collection.find_one({"url": variant}, {"_id": 0})
                if raw:
                    logger.debug(f"[VERIFIED_REPO] Matched URL via variant: {variant} (original: {url})")
                    return VerifiedArticle.from_dict(raw)
            return None
        except Exception as e:
            logger.error(f"Error retrieving news by URL: {e}")
            raise RepositoryError(f"Error retrieving news by URL: {e}") from e

    def get_verified_news(self) -> List[VerifiedArticle]:
        try:
            raw = list(
                self._collection.find({"verification.verified": True}, {"_id": 0})
            )
            return [VerifiedArticle.from_dict(item) for item in raw]
        except Exception as e:
            logger.error(f"Error retrieving verified news: {e}")
            return []

    def get_all_for_soft_verify(self) -> List[dict]:
        """Returns raw dicts for soft verify from verified_all collection."""
        try:
            coll = self._db["verified_all"]
            raw = list(coll.find({}, {"_id": 0}))
            return raw
        except Exception as e:
            logger.error(f"Error loading all verified news for soft verify: {e}")
            return []

    def insert_news(self, articles: List[VerifiedArticle]) -> bool:
        try:
            data = [a.to_dict() for a in articles]
            self._collection.insert_many(data)
            return True
        except Exception as e:
            logger.error(f"Error inserting verified news: {e}")
            return False

    def delete_all_news(self) -> bool:
        try:
            self._collection.delete_many({})
            return True
        except Exception as e:
            logger.error(f"Error deleting verified news: {e}")
            return False

    def save_verified_all(self, articles: List[VerifiedArticle]) -> bool:
        try:
            coll = self._db["verified_all"]
            coll.delete_many({})
            if articles:
                data = [a.to_dict() for a in articles]
                coll.insert_many(data)
            return True
        except Exception as e:
            logger.error(f"Error saving verified_all: {e}")
            return False


class MongoPublishedUrlsRepository(PublishedUrlsRepository):
    COLLECTION_NAME = "published_urls"
    RESERVATION_COLLECTION_NAME = "url_reservations"

    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db
        self._collection = self._db[self.COLLECTION_NAME]
        self._reservation_collection = self._db[self.RESERVATION_COLLECTION_NAME]
        # Crear índice único en url_normalized para reservas
        self._reservation_collection.create_index("url_normalized", unique=True)

    def get_urls(self, ttl_days: int, max_urls: int) -> set:
        try:
            data = self._collection.find_one({})
            urls_data = data.get("urls", []) if data else []
            cutoff = datetime.utcnow() - timedelta(days=ttl_days)
            cleaned = []
            for item in urls_data:
                if isinstance(item, dict) and "url" in item:
                    try:
                        ts = datetime.fromisoformat(item.get("published_at"))
                    except Exception:
                        ts = datetime.utcnow()
                    if ts > cutoff:
                        cleaned.append(
                            {"url": item["url"], "published_at": ts.isoformat()}
                        )
            cleaned = sorted(cleaned, key=lambda x: x["published_at"])[-max_urls:]
            return {c["url"] for c in cleaned}
        except Exception as e:
            logger.error(f"Error loading URLs: {e}")
            return set()

    def save_urls(self, urls: Set[str], ttl_days: int, max_urls: int) -> bool:
        try:
            existing = self._collection.find_one({"_id": "urls"})
            url_map = {}
            tema_map = {}
            if existing and "urls" in existing:
                for item in existing["urls"]:
                    if isinstance(item, dict):
                        url_map[item["url"]] = item.get(
                            "published_at", datetime.utcnow().isoformat()
                        )
                        if item.get("tema"):
                            tema_map[item["url"]] = item["tema"]
            now = datetime.utcnow().isoformat()
            for u in urls:
                if u not in url_map:
                    url_map[u] = now
            cutoff = datetime.utcnow() - timedelta(days=ttl_days)
            filtered = []
            for u, ts in url_map.items():
                if datetime.fromisoformat(ts) > cutoff:
                    entry = {"url": u, "published_at": ts}
                    if u in tema_map:
                        entry["tema"] = tema_map[u]
                    filtered.append(entry)
            filtered = sorted(filtered, key=lambda x: x["published_at"])[-max_urls:]
            self._collection.delete_many({})
            self._collection.insert_one({"_id": "urls", "urls": filtered})
            return True
        except Exception as e:
            logger.error(f"Error saving URLs: {e}")
            return False

    def get_recent_topics(self, hours: int = 24) -> dict:
        try:
            data = self._collection.find_one({"_id": "urls"})
            urls_data = data.get("urls", []) if data else []
            cutoff = (datetime.utcnow() - timedelta(hours=hours)).isoformat()
            topic_counts = {}
            for item in urls_data:
                if isinstance(item, dict) and item.get("published_at", "") > cutoff:
                    tema = item.get("tema", "")
                    if tema:
                        topic_counts[tema] = topic_counts.get(tema, 0) + 1
            return topic_counts
        except Exception as e:
            logger.error(f"Error getting recent topics: {e}")
            return {}

    def save_url_with_topic(self, url: str, tema: str) -> bool:
        try:
            existing = self._collection.find_one({"_id": "urls"})
            urls = existing.get("urls", []) if existing else []
            for item in urls:
                if isinstance(item, dict) and item.get("url") == url:
                    item["tema"] = tema
                    break
            else:
                urls.append({
                    "url": url,
                    "published_at": datetime.utcnow().isoformat(),
                    "tema": tema,
                })
            self._collection.update_one(
                {"_id": "urls"},
                {"$set": {"urls": urls}},
                upsert=True,
            )
            return True
        except Exception as e:
            logger.error(f"Error saving URL with topic: {e}")
            return False

    # ============================================================================
    # ATOMIC RESERVATION METHODS (FASE 3)
    # ============================================================================

    def _normalize_url(self, url: str) -> str:
        """Normaliza URL para deduplicación (idéntica a pipeline_runner)."""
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

    def acquire_reservation(self, url: str, worker_id: str, ttl_hours: int = 24) -> bool:
        """Adquiere reserva atómica para una URL.
        
        Returns:
            True si la reserva se adquirió, False si ya existe reserva activa.
        """
        try:
            normalized = self._normalize_url(url)
            now = datetime.utcnow()
            expires_at = now + timedelta(hours=ttl_hours)
            
            reservation_doc = {
                "url": url,
                "url_normalized": normalized,
                "worker_id": worker_id,
                "status": "reserved",
                "acquired_at": now.isoformat(),
                "expires_at": expires_at.isoformat(),
                "wp_url": None,
            }
            
            # Intentar insertar con índice único en url_normalized
            # Si ya existe, DuplicateKeyError se lanza y retornamos False
            from pymongo.errors import DuplicateKeyError
            try:
                self._reservation_collection.insert_one(reservation_doc)
                logger.info(f"[RESERVATION] Worker {worker_id} reservó {normalized}")
                return True
            except DuplicateKeyError:
                # Verificar si la reserva existente está expirada Y no está completada/publicada
                existing = self._reservation_collection.find_one({"url_normalized": normalized})
                if existing:
                    status = existing.get("status", "reserved")
                    # Bloqueo permanente: reservas completadas o publicadas nunca se toman
                    if status in ("completed", "published"):
                        logger.info(f"[RESERVATION] Worker {worker_id} NO pudo reservar {normalized} (status={status} protegido)")
                        return False
                    expires_at_str = existing.get("expires_at")
                    if expires_at_str:
                        try:
                            existing_expires = datetime.fromisoformat(expires_at_str)
                            if existing_expires < now:
                                # Reserva expirada y no completada/publicada - actualizar a nuevo worker
                                self._reservation_collection.update_one(
                                    {"url_normalized": normalized},
                                    {"$set": {
                                        "worker_id": worker_id,
                                        "status": "reserved",
                                        "acquired_at": now.isoformat(),
                                        "expires_at": expires_at.isoformat(),
                                        "wp_url": None,
                                    }}
                                )
                                logger.info(f"[RESERVATION] Worker {worker_id} tomó reserva expirada de {normalized}")
                                return True
                        except Exception:
                            pass
                
                logger.info(f"[RESERVATION] Worker {worker_id} NO pudo reservar {normalized} (ya reservada)")
                return False
                
        except Exception as e:
            logger.error(f"[RESERVATION] Error adquiriendo reserva para {url}: {e}")
            return False

    def release_reservation(self, url: str, worker_id: str) -> bool:
        """Libera una reserva si pertenece al worker especificado."""
        try:
            normalized = self._normalize_url(url)
            result = self._reservation_collection.delete_one({
                "url_normalized": normalized,
                "worker_id": worker_id,
            })
            if result.deleted_count > 0:
                logger.info(f"[RESERVATION] Worker {worker_id} liberó reserva de {normalized}")
                return True
            else:
                logger.warning(f"[RESERVATION] Worker {worker_id} intentó liberar reserva inexistente o ajena: {normalized}")
                return False
        except Exception as e:
            logger.error(f"[RESERVATION] Error liberando reserva para {url}: {e}")
            return False

    def get_reservation(self, url: str) -> dict | None:
        """Obtiene información de la reserva actual para una URL."""
        try:
            normalized = self._normalize_url(url)
            reservation = self._reservation_collection.find_one(
                {"url_normalized": normalized},
                {"_id": 0}
            )
            return reservation
        except Exception as e:
            logger.error(f"[RESERVATION] Error obteniendo reserva para {url}: {e}")
            return None

    def update_reservation_status(self, url: str, worker_id: str, status: str) -> bool:
        """Actualiza el estado de una reserva (reserved -> processing -> completed/failed)."""
        try:
            normalized = self._normalize_url(url)
            result = self._reservation_collection.update_one(
                {"url_normalized": normalized, "worker_id": worker_id},
                {"$set": {"status": status, "updated_at": datetime.utcnow().isoformat()}}
            )
            if result.modified_count > 0:
                logger.info(f"[RESERVATION] Worker {worker_id} cambió estado de {normalized} a {status}")
                return True
            return False
        except Exception as e:
            logger.error(f"[RESERVATION] Error actualizando estado de reserva para {url}: {e}")
            return False

    def complete_reservation(self, url: str, worker_id: str, wp_url: str) -> bool:
        """Marca una reserva como completada con la URL de WordPress.
        
        Extiende expires_at a 1 año para que la reserva completada no pueda
        ser tomada por otro worker como si estuviera abandonada (protección permanente).
        """
        try:
            normalized = self._normalize_url(url)
            result = self._reservation_collection.update_one(
                {"url_normalized": normalized, "worker_id": worker_id},
                {"$set": {
                    "status": "completed",
                    "wp_url": wp_url,
                    "completed_at": datetime.utcnow().isoformat(),
                    "expires_at": (datetime.utcnow() + timedelta(days=365)).isoformat(),  # Protección permanente
                }}
            )
            if result.modified_count > 0:
                logger.info(f"[RESERVATION] Worker {worker_id} completó reserva de {normalized} con wp_url={wp_url}")
                return True
            return False
        except Exception as e:
            logger.error(f"[RESERVATION] Error completando reserva para {url}: {e}")
            return False

    def mark_as_published(self, url: str, wp_url: str) -> bool:
        """Marca una URL como ya publicada (para evitar reservas futuras)."""
        try:
            normalized = self._normalize_url(url)
            now = datetime.utcnow()
            # Usar upsert para crear o actualizar
            self._reservation_collection.update_one(
                {"url_normalized": normalized},
                {"$set": {
                    "url": url,
                    "url_normalized": normalized,
                    "worker_id": "published",
                    "status": "published",
                    "wp_url": wp_url,
                    "acquired_at": now.isoformat(),
                    "expires_at": (now + timedelta(days=365)).isoformat(),  # 1 año
                    "published_at": now.isoformat(),
                }},
                upsert=True
            )
            # También guardar en published_urls principal
            self.save_url_with_topic(url, "published")
            logger.info(f"[RESERVATION] URL {normalized} marcada como publicada con wp_url={wp_url}")
            return True
        except Exception as e:
            logger.error(f"[RESERVATION] Error marcando como publicada {url}: {e}")
            return False

    def force_release_expired_reservations(self) -> int:
        """Libera reservas expiradas (status != completed/published y expires_at < now).
        
        Returns:
            Número de reservas liberadas.
        """
        try:
            now = datetime.utcnow().isoformat()
            result = self._reservation_collection.delete_many({
                "status": {"$nin": ["completed", "published"]},
                "expires_at": {"$lt": now},
            })
            if result.deleted_count > 0:
                logger.info(f"[RESERVATION] Liberadas {result.deleted_count} reservas expiradas")
            return result.deleted_count
        except Exception as e:
            logger.error(f"[RESERVATION] Error liberando reservas expiradas: {e}")
            return 0

    def is_published(self, url: str) -> bool:
        """Verifica si una URL ya está publicada (tiene wp_url en reservas o en published_urls)."""
        # Verificar en reservas
        reservation = self.get_reservation(url)
        if reservation and reservation.get("status") == "published" and reservation.get("wp_url"):
            return True
        
        # Verificar en published_urls principal
        urls = self.get_urls(ttl_days=365, max_urls=10000)
        normalized = self._normalize_url(url)
        if normalized in urls:
            return True
            
        return False


class MongoKeywordsRepository(KeywordsRepository):
    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db

    def get_breaking_keywords(self) -> List[str]:
        try:
            coll = self._db["breaking_keywords"]
            data = coll.find_one({})
            if data and "breaking_keywords" in data:
                return [w.lower() for w in data["breaking_keywords"]]
            return []
        except Exception as e:
            logger.error(f"Error loading breaking keywords: {e}")
            return []

    def get_trending_keywords(self) -> List[str]:
        try:
            coll = self._db["trending_keywords"]
            data = coll.find_one({})
            if data and "trending_keywords" in data:
                return [w.lower() for w in data["trending_keywords"]]
            return []
        except Exception as e:
            logger.error(f"Error loading trending keywords: {e}")
            return []


class MongoFrozenTermsRepository(FrozenTermsRepository):
    COLLECTION_NAME = "frozen_terms"

    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db
        self._collection = self._db[self.COLLECTION_NAME]

    def get_active_terms(self, ttl_hours: int = 5) -> list:
        try:
            cutoff = (datetime.utcnow() - timedelta(hours=ttl_hours)).isoformat()
            entries = list(self._collection.find(
                {"frozen_at": {"$gte": cutoff}},
                {"_id": 0},
            ))
            terms = set()
            for entry in entries:
                terms.update(entry.get("terms", []))
            return sorted(terms)
        except Exception as e:
            logger.error(f"Error loading frozen terms: {e}")
            return []

    def freeze_terms(self, terms: list, title: str) -> bool:
        try:
            self._collection.insert_one({
                "terms": terms,
                "title": title,
                "frozen_at": datetime.utcnow().isoformat(),
            })
            cutoff = (datetime.utcnow() - timedelta(hours=48)).isoformat()
            self._collection.delete_many({"frozen_at": {"$lt": cutoff}})
            return True
        except Exception as e:
            logger.error(f"Error freezing terms: {e}")
            return False


class MongoScoringConfigRepository(ScoringConfigRepository):
    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db

    def get_scoring_config(self) -> dict:
        try:
            coll = self._db["scoring"]
            config = coll.find_one({})
            if config:
                config.pop("_id", None)
                return config
            return self._default_config()
        except Exception as e:
            logger.error(f"Error loading scoring config: {e}")
            raise RepositoryError(f"Error loading scoring config: {e}") from e

    def _default_config(self) -> dict:
        return {
            "scoring_rules": {
                "Politics": 5,
                "Technology": 5,
                "Sports": 5,
                "Entertainment": 4,
                "Business": 5,
                "Science": 4,
                "Health": 4,
                "Noticias": 3,
            },
            "source_prioritarias": set(),
            "weights": {
                "min_score_threshold": 5,
                "min_chars": 1000,
                "trending_weight": 1,
                "max_trending_bonus": 3,
                "breaking_weight": 2,
                "max_breaking_bonus": 4,
            },
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }


class MongoGeneratedPostsRepository(GeneratedPostsRepository):
    """Repositorio de posts generados (tweets/content)."""

    COLLECTION_NAME = "generated_posts"

    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db
        self._collection = self._db[self.COLLECTION_NAME]

    def load_all(self) -> List[dict]:
        try:
            posts = list(self._collection.find({}))
            for p in posts:
                p.pop("_id", None)
            return posts
        except Exception as e:
            logger.error(f"Error loading generated posts: {e}")
            raise RepositoryError(f"Error loading generated posts: {e}") from e

    def save_all(self, posts: List[dict]) -> bool:
        """Backward compatibility: delegates to upsert_posts."""
        return self.upsert_posts(posts)

    def upsert_posts(self, posts: List[dict]) -> bool:
        """Upsert posts preservando wp_url existente.
        
        Usa url como clave primaria de deduplicación.
        """
        try:
            if not posts:
                logger.info("No posts to upsert")
                return True
            
            from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
            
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
            
            from pymongo import UpdateOne
            operations = []
            
            for post in posts:
                raw_key = post.get("url") or ""
                if not raw_key:
                    logger.warning(f"Post without url, skipping: {post.get('title', 'unknown')}")
                    continue
                
                key = normalize_url(raw_key)
                
                doc = post.copy()
                doc["url_normalized"] = key
                
                operations.append(UpdateOne(
                    {"url_normalized": key},
                    {
                        "$set": doc,
                        "$setOnInsert": {
                            "wp_url": doc.get("wp_url"),
                        }
                    },
                    upsert=True
                ))
            
            if operations:
                result = self._collection.bulk_write(operations, ordered=False)
                logger.info(f"Upserted {result.upserted_count + result.modified_count} generated posts (inserted={result.upserted_count}, modified={result.modified_count})")
            
            return True
        except Exception as e:
            logger.error(f"Error upserting generated posts: {e}")
            return False

    def delete_all(self) -> bool:
        try:
            self._collection.delete_many({})
            return True
        except Exception as e:
            logger.error(f"Error deleting generated posts: {e}")
            return False

    def update_post(self, url: str, updates: dict) -> bool:
        try:
            self._collection.update_one({"url": url}, {"$set": updates})
            return True
        except Exception as e:
            logger.error(f"Error updating generated post {url}: {e}")
            return False


class MongoGeneratedArticlesRepository(GeneratedArticlesRepository):
    """Repositorio de artículos generados."""

    COLLECTION_NAME = "generated_articles"

    def __init__(self, db=None):
        if db is None:
            from src.shared.adapters.mongo_db import get_database
            db = get_database()
        self._db = db
        self._collection = self._db[self.COLLECTION_NAME]

    def load_all(self) -> List[dict]:
        try:
            articles = list(self._collection.find({}))
            for a in articles:
                a.pop("_id", None)
            return articles
        except Exception as e:
            logger.error(f"Error loading generated articles: {e}")
            raise RepositoryError(f"Error loading generated articles: {e}") from e

    def save_all(self, articles: List[dict]) -> bool:
        """Backward compatibility: delegates to upsert_articles."""
        return self.upsert_articles(articles)

    def upsert_articles(self, articles: List[dict]) -> bool:
        """Upsert artículos preservando status y wp_url existentes.
        
        Usa original_url como clave primaria de deduplicación. Si no existe original_url,
        usa url. Normaliza la URL antes de usarla como clave.
        """
        try:
            if not articles:
                logger.info("No articles to upsert")
                return True
            
            from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
            from config.logging_config import get_logger
            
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
            
            # Preparar operaciones de bulk upsert
            from pymongo import UpdateOne
            operations = []
            
            for article in articles:
                # Determinar la clave de identidad: original_url > url
                raw_key = article.get("original_url") or article.get("url") or ""
                if not raw_key:
                    logger.warning(f"Article without url/original_url, skipping: {article.get('title', 'unknown')}")
                    continue
                
                key = normalize_url(raw_key)
                
                # Preservar campos que no deben sobrescribirse si ya existen
                # status y wp_url deben mantenerse si ya tienen valor
                doc = article.copy()
                doc["url_normalized"] = key
                
                # Usar upsert con $setOnInsert para campos que solo se establecen en creación
                # y $set para campos que se actualizan
                operations.append(UpdateOne(
                    {"url_normalized": key},
                    {
                        "$set": doc,
                        "$setOnInsert": {
                            "status": doc.get("status", "pending"),
                            "wp_url": doc.get("wp_url"),
                        }
                    },
                    upsert=True
                ))
            
            if operations:
                result = self._collection.bulk_write(operations, ordered=False)
                logger.info(f"Upserted {result.upserted_count + result.modified_count} generated articles (inserted={result.upserted_count}, modified={result.modified_count})")
            
            return True
        except Exception as e:
            logger.error(f"Error upserting generated articles: {e}")
            return False

    def update_wp_url(self, article_id: str, wp_url: str) -> bool:
        """Actualiza la URL de WordPress de un artículo."""
        try:
            from bson import ObjectId
            result = self._collection.update_one(
                {"_id": ObjectId(article_id)},
                {"$set": {"wp_url": wp_url}}
            )
            if result.modified_count > 0:
                logger.info(f"Updated wp_url for article {article_id}: {wp_url}")
            return result.modified_count > 0
        except Exception as e:
            logger.error(f"Error updating wp_url for article {article_id}: {e}")
            return False

    def get_pending_articles(self, limit: int = 1000) -> List[dict]:
        """Devuelve solo artículos con status='pending' (query eficiente, sin load_all)."""
        try:
            articles = list(
                self._collection.find({"status": "pending"}).limit(limit)
            )
            for a in articles:
                a.pop("_id", None)
            logger.info(f"Cargados {len(articles)} artículos pending (límite={limit})")
            return articles
        except Exception as e:
            logger.error(f"Error loading pending articles: {e}")
            raise RepositoryError(f"Error loading pending articles: {e}") from e

    def mark_verified(self, urls: List[str]) -> bool:
        """Marca artículos como 'verified' para no reprocesarlos en futuros runs."""
        if not urls:
            return True
        try:
            result = self._collection.update_many(
                {"url": {"$in": urls}},
                {"$set": {"status": "verified"}},
            )
            logger.info(f"Marcados {result.modified_count} artículos como verified")
            return True
        except Exception as e:
            logger.error(f"Error marking articles as verified: {e}")
            return False

    def get_by_original_url(self, url: str) -> Optional[dict]:
        """Obtiene un artículo generado por su URL original (single-item)."""
        try:
            article = self._collection.find_one({"original_url": url})
            return article
        except Exception as e:
            logger.error(f"Error getting article by original_url {url}: {e}")
            return None

    def delete_all(self) -> bool:
        try:
            self._collection.delete_many({})
            return True
        except Exception as e:
            logger.error(f"Error deleting generated articles: {e}")
            return False

    def update_tts_audio_path(self, article_id: str, path: str) -> bool:
        try:
            result = self._collection.update_one(
                {"_id": ObjectId(article_id)},
                {"$set": {"tts_audio_path": path}},
            )
            return result.modified_count > 0
        except Exception as e:
            logger.error(f"Error updating tts_audio_path for article {article_id}: {e}")
            return False

    def update_generated_video_path(self, article_id: str, path: str) -> bool:
        try:
            result = self._collection.update_one(
                {"_id": ObjectId(article_id)},
                {"$set": {"generated_video_path": path}},
            )
            return result.modified_count > 0
        except Exception as e:
            logger.error(f"Error updating generated_video_path for article {article_id}: {e}")
            return False
