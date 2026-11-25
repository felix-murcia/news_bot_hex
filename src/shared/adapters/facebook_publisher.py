import os
import requests
from dotenv import load_dotenv
from typing import List, Dict

from config.settings import Settings
from config.logging_config import get_logger

logger = get_logger("news_bot")

load_dotenv()

# Use Settings for all configuration
PAGE_ID = Settings.FACEBOOK_PAGE_ID
PAGE_TOKEN = Settings.FACEBOOK_PAGE_ACCESS_TOKEN
APP_ID = Settings.FACEBOOK_APP_ID
APP_SECRET = Settings.FACEBOOK_APP_SECRET

if not PAGE_ID or not PAGE_TOKEN:
    raise ValueError("Facebook credentials not found in .env")

# F13: Session compartida por servicio (Facebook Graph API) para reutilizar conexiones.
_facebook_session = requests.Session()


def validate_image_url(url: str, max_size_mb: int = 10) -> bool:
    """Valida imagen antes de subir.

    Rechaza SVG (Facebook no lo acepta) y devuelve False para que el post
    se publique como texto plano sin imagen.
    """
    try:
        # Rechazar por extensión de archivo antes de hacer la petición
        if url.lower().endswith(".svg"):
            logger.warning(
                f"[FACEBOOK] Imagen SVG rechazada (no soportada por Facebook): {url}"
            )
            return False
        resp = _facebook_session.get(url, stream=True, timeout=15)
        if resp.status_code != 200:
            return False
        content_type = resp.headers.get("Content-Type", "")
        if not content_type.startswith("image/"):
            return False
        # Rechazar SVG por content-type (image/svg+xml)
        if content_type.strip().lower() == "image/svg+xml":
            logger.warning(
                f"[FACEBOOK] Imagen SVG rechazada por content-type: {url}"
            )
            return False
        size = int(resp.headers.get("Content-Length", 0))
        if size and size > max_size_mb * 1024 * 1024:
            logger.warning(
                f"[FACEBOOK] Imagen demasiado grande: {size / 1024 / 1024:.2f} MB"
            )
            return False
        return True
    except Exception as e:
        logger.warning(f"[FACEBOOK] Error validando imagen: {e}")
        return False


class FacebookPublisher:
    """Publisher para Facebook."""

    def _load_posts_from_mongo(self) -> List[Dict]:
        try:
            from src.shared.adapters.mongo_db import get_database

            db = get_database()
            coll = db["generated_posts"]
            posts = list(coll.find({}))
            for p in posts:
                p.pop("_id", None)
            return posts
        except Exception as e:
            logger.error(f"[FACEBOOK] Error cargando posts: {e}")
            return []

    def _save_post(self, post: Dict) -> bool:
        try:
            from src.shared.adapters.mongo_db import get_database

            db = get_database()
            coll = db["generated_posts"]
            url = post.get("url")
            if url:
                coll.update_one({"url": url}, {"$set": post})
            return True
        except Exception as e:
            logger.error(f"[FACEBOOK] Error guardando post: {e}")
            return False

    def publish_posts(
        self, posts: List[Dict] = None, articles: List[Dict] = None
    ) -> Dict:
        """Publica posts en Facebook.

        Contrato: publica exactamente los artículos pasados por parámetro.
        Si `posts` es None y `articles` tiene contenido, usa `articles`.
        Si ambos son None, avisa y devuelve warning (sin cargar desde MongoDB).
        """
        # Usar `posts` si viene definido; sino, usar `articles` si viene definido
        if posts is None and articles is not None:
            posts = articles
        elif posts is None:
            # Ambos son None: error de orquestación, no cargar desde MongoDB
            logger.warning(
                "[FACEBOOK] No hay posts ni articles para publicar; "
                "el caso de uso debe entregar la noticia ganadora explícitamente"
            )
            return {"status": "warning", "message": "No hay posts ni articles"}

        if not posts:
            logger.warning("[FACEBOOK] No hay posts para publicar")
            return {"status": "warning", "message": "No hay posts"}

        logger.info(f"[FACEBOOK] Publicando {len(posts)} posts")

        published = 0

        for post in posts:
            if post.get("facebook_url"):
                logger.warning(
                    f"[FACEBOOK] Post ya publicado: {post.get('title', '')[:60]}..."
                )
                continue

            # Usar solo el contenido del post (tweet)
            tweet = (post.get("tweet") or "").strip()
            if not tweet:
                logger.warning(
                    f"[FACEBOOK] Post sin tweet: {post.get('title', '')[:60]}..."
                )
                continue

            title_es = (post.get("title_es") or "").strip()
            title_orig = (post.get("title") or "Noticia destacada").strip()
            title = title_es or title_orig

            hashtags = post.get("hashtags", [])
            hashtags_str = " ".join(hashtags) if hashtags else ""

            # Formato simple: título + tweet + hashtags
            message_text = f"📌 {title}\n\n{tweet}"
            if hashtags_str:
                message_text += f"\n\n{hashtags_str}"

            wp_url = (post.get("wp_url") or "").strip()
            if wp_url:
                message_text += f"\n\nMás info: {wp_url}"

            # 1️⃣ INTENTAR SUBIR VIDEO PRIMERO (tiene prioridad)
            video_path = post.get("video_path")
            logger.info(f"[FACEBOOK] video_path: {video_path}")
            if video_path and os.path.exists(video_path):
                endpoint = f"{Settings.FACEBOOK_GRAPH_API_BASE}/{Settings.FACEBOOK_GRAPH_API_VERSION}/{PAGE_ID}/videos"
                logger.info(f"[FACEBOOK] Subiendo video a {endpoint}")

                files = {"source": open(video_path, "rb")}
                payload = {"description": message_text, "access_token": PAGE_TOKEN}

                resp = _facebook_session.post(endpoint, data=payload, files=files)

                if resp.status_code != 200:
                    error_msg = f"Error subiendo video: {resp.status_code} {resp.text}"
                    logger.error(f"[FACEBOOK] {error_msg}")
                    raise RuntimeError(f"Fallo crítico al publicar en Facebook: {error_msg}")

                fb_resp = resp.json()
                post_id = fb_resp.get("id")
                post_url = f"https://www.facebook.com/{post_id}" if post_id else None

                logger.info(f"[FACEBOOK] 🎥 Video publicado: {post_url}")
                post["facebook_url"] = post_url
                self._save_post(post)
                published += 1
                continue

            # 2️⃣ SI NO HAY VIDEO, INTENTAR SUBIR IMAGEN
            image_url = (post.get("image_url") or "").strip()
            if (
                image_url
                and image_url.startswith("http")
                and validate_image_url(image_url)
            ):
                endpoint = f"{Settings.FACEBOOK_GRAPH_API_BASE}/{Settings.FACEBOOK_GRAPH_API_VERSION}/{PAGE_ID}/photos"
                payload = {
                    "url": image_url,
                    "caption": message_text,
                    "access_token": PAGE_TOKEN,
                }
            else:
                endpoint = f"{Settings.FACEBOOK_GRAPH_API_BASE}/{Settings.FACEBOOK_GRAPH_API_VERSION}/{PAGE_ID}/feed"
                payload = {"message": message_text, "access_token": PAGE_TOKEN}

            logger.info(f"[FACEBOOK] Publicando en {endpoint}")
            resp = _facebook_session.post(endpoint, data=payload)

            if resp.status_code != 200:
                error_msg = f"Error publicando: {resp.status_code} {resp.text}"
                logger.error(f"[FACEBOOK] {error_msg}")
                raise RuntimeError(f"Fallo crítico al publicar en Facebook: {error_msg}")

            fb_resp = resp.json()
            post_id = fb_resp.get("id")
            post_url = f"https://www.facebook.com/{post_id}" if post_id else None

            logger.info(f"[FACEBOOK] ✅Publicado: {post_url}")
            post["facebook_url"] = post_url
            self._save_post(post)
            published += 1

        return {
            "status": "success",
            "published": published,
            "total": len(posts),
        }


def run(posts: List[Dict] = None, articles: List[Dict] = None) -> Dict:
    """Función principal.

    Recibe explícitamente los posts/ articles a publicar.
    No carga nada desde MongoDB por defecto.
    """
    publisher = FacebookPublisher()
    return publisher.publish_posts(posts=posts, articles=articles)


if __name__ == "__main__":
    result = run()
    print(f"[FACEBOOK] Resultado: {result}")
