import os
import requests
from pathlib import Path
from typing import List, Dict, Optional
from io import BytesIO

from config.settings import Settings
from config.logging_config import get_logger
from src.shared.adapters.seo_optimizer import extract_focus_keyphrase

logger = get_logger("news_bot")

# F13: Session compartida por servicio (WP) para reutilizar conexiones HTTP.
# Transporte puro: timeouts/headers/retries idénticos a los requests sueltos.
_wp_session = requests.Session()


def validate_wp_token() -> bool:
    """
    Validate WordPress JWT token before starting any pipeline.

    Returns:
        True if token is valid, False otherwise.

    Raises:
        RuntimeError: If token validation fails.
    """
    if not Settings.WP_HOSTING_JWT_TOKEN:
        logger.error("[WP-VALIDATE] WP_HOSTING_JWT_TOKEN not configured")
        raise RuntimeError("WordPress JWT token not configured")

    try:
        headers = {
            "Authorization": f"Bearer {Settings.WP_HOSTING_JWT_TOKEN}",
            "User-Agent": "Mozilla/5.0 (compatible; NBESBot/1.0)",
        }

        # Test with a simple GET request to verify token
        resp = _wp_session.get(
            f"{Settings.WP_API_URL}/posts?per_page=1",
            headers=headers,
            timeout=10,
        )

        if resp.status_code == 200:
            logger.info("[WP-VALIDATE] WordPress token is valid")
            return True
        elif resp.status_code in (401, 403):
            error_detail = resp.text[:200] if resp.text else "No details"
            logger.error(
                f"[WP-VALIDATE] WordPress token expired or invalid ({resp.status_code}): {error_detail}"
            )
            raise RuntimeError(
                f"WordPress JWT token expired or invalid (HTTP {resp.status_code}). "
                "Please generate a new token from your WordPress admin panel."
            )
        else:
            logger.warning(f"[WP-VALIDATE] Unexpected response: {resp.status_code}")
            # Don't fail on non-auth errors (could be network issues)
            return True

    except requests.exceptions.RequestException as e:
        logger.error(f"[WP-VALIDATE] Connection error: {e}")
        raise RuntimeError(f"Cannot connect to WordPress API: {e}")


def get_headers():
    """Get authentication headers for WordPress API. Auto-refreshes token if needed."""
    if not Settings.WP_HOSTING_JWT_TOKEN:
        # Try to auto-refresh before failing
        try:
            from src.shared.adapters.wordpress_token_manager import get_valid_wp_token

            get_valid_wp_token()
            logger.info("[HOSTING] WordPress token auto-refreshed")
        except Exception as e:
            logger.warning(f"[HOSTING] Token refresh failed: {e}")
            raise RuntimeError(
                "WP_HOSTING_JWT_TOKEN not configured and auto-refresh failed. "
                "Check WP_USER and WP_PASSWORD in .env"
            )

    return {
        "Authorization": f"Bearer {Settings.WP_HOSTING_JWT_TOKEN}",
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (compatible; NBESBot/1.0)",
    }


def rest_url(endpoint: str) -> str:
    """Build WordPress REST API URL for an endpoint."""
    return f"{Settings.WP_API_URL}/{endpoint}"


# F9: caché in-memory (name → id) a nivel de proceso para categorías y tags.
# Evita el REST GET de búsqueda en cada llamada a ensure_category/ensure_tag.
_CATEGORY_CACHE: Dict[str, Optional[int]] = {}
_TAG_CACHE: Dict[str, Optional[int]] = {}


def _compress_image(data: bytes, filename: str, max_width: int = 1200, quality: int = 82) -> tuple[bytes, str]:
    """Compress image with Pillow: resize to max_width, convert to WebP.

    Returns (compressed_bytes, new_filename). Falls back to original on error.
    """
    try:
        from PIL import Image
        img = Image.open(BytesIO(data))
        # Convert palette/RGBA modes for WebP compatibility
        if img.mode in ("P", "RGBA"):
            img = img.convert("RGBA")
        elif img.mode != "RGB":
            img = img.convert("RGB")
        # Resize only if wider than max_width
        if img.width > max_width:
            ratio = max_width / img.width
            new_size = (max_width, int(img.height * ratio))
            img = img.resize(new_size, Image.LANCZOS)
        buf = BytesIO()
        img.save(buf, format="WEBP", quality=quality, method=4)
        compressed = buf.getvalue()
        new_filename = Path(filename).stem + ".webp"
        original_kb = len(data) / 1024
        compressed_kb = len(compressed) / 1024
        logger.info(
            f"[HOSTING] Imagen comprimida: {original_kb:.0f} KB → {compressed_kb:.0f} KB "
            f"({100 - compressed_kb / original_kb * 100:.0f}% reducción)"
        )
        return compressed, new_filename
    except Exception as e:
        logger.warning(f"[HOSTING] Compresión de imagen fallida, usando original: {e}")
        return data, filename


def _set_media_meta(media_id: int, alt_text: Optional[str], credit: Optional[str]) -> None:
    try:
        meta_payload = {}
        if alt_text:
            meta_payload["alt_text"] = alt_text
        if credit:
            meta_payload["caption"] = credit
            meta_payload["description"] = credit
        if meta_payload:
            _wp_session.post(
                rest_url(f"media/{media_id}"),
                headers=get_headers(),
                json=meta_payload,
                timeout=15,
            )
    except Exception as e:
        logger.warning(f"[HOSTING] No se pudo asignar metadatos de imagen: {e}")


def upload_image(
    image_path: str, credit: Optional[str] = None, alt_text: Optional[str] = None
) -> Optional[int]:
    try:
        with open(image_path, "rb") as f:
            raw = f.read()
        compressed, filename = _compress_image(raw, os.path.basename(image_path))
        headers = get_headers()
        headers.pop("Content-Type", None)
        files = {"file": (filename, BytesIO(compressed), "image/webp")}
        logger.info(f"[HOSTING] Subiendo imagen: {image_path}")
        resp = _wp_session.post(rest_url("media"), headers=headers, files=files, timeout=30)
        if resp.status_code in (200, 201):
            media_id = resp.json().get("id")
            logger.info(f"[HOSTING] Imagen subida, ID={media_id}")
            if media_id:
                _set_media_meta(int(media_id), alt_text, credit)
            return int(media_id)
        else:
            logger.error(f"[HOSTING] Error al subir imagen: {resp.status_code}")
            return None
    except Exception as e:
        logger.error(f"[HOSTING] Excepción en upload_image: {e}")
        return None


def upload_image_from_url(
    image_url: str, alt_text: Optional[str] = None, credit: Optional[str] = None,
    max_width: int = 1200,
) -> Optional[int]:
    try:
        resp = _wp_session.get(image_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        resp.raise_for_status()
        
        url_path = image_url.split("?")[0]
        ext = os.path.splitext(url_path)[1].lower()
        
        # Pillow no soporta SVG. Si es SVG, subimos el original tal cual.
        if ext == ".svg":
            compressed = resp.content
            filename = f"image{ext}"
            mime_type = "image/svg+xml"
        else:
            compressed, filename = _compress_image(resp.content, "image.jpg", max_width=max_width)
            mime_type = "image/webp" if filename.endswith(".webp") else "image/jpeg"

        logger.info(f"[HOSTING] Subiendo imagen desde URL: {image_url} como {filename}")
        headers = get_headers()
        headers.pop("Content-Type", None)
        files = {"file": (filename, BytesIO(compressed), mime_type)}
        r = _wp_session.post(rest_url("media"), headers=headers, files=files, timeout=30)
        if r.status_code in (200, 201):
            media_id = r.json().get("id")
            if media_id:
                _set_media_meta(int(media_id), alt_text, credit)
            return int(media_id)
        else:
            logger.error(f"[HOSTING] Error al subir imagen: {r.status_code}")
            return None
    except Exception as e:
        logger.error(f"[HOSTING] Error subiendo imagen: {e}")
        return None


def upload_audio(audio_path: str) -> Optional[int]:
    """Sube un archivo de audio a WordPress. Solo acepta MP3."""
    try:
        # Validar extensión: solo MP3 permitido
        ext = Path(audio_path).suffix.lower()
        if ext == ".wav":
            logger.error(
                f"[HOSTING] ❌ Intento de subir archivo WAV ({audio_path}). No permitido. Convirtiendo a MP3..."
            )
            # Intentar conversión a MP3 como último recurso
            try:
                from src.shared.adapters.audio_converter_factory import get_audio_converter

                converter = get_audio_converter()
                mp3_path = converter.convert_to_mp3(
                    input_path=audio_path,
                    bitrate="64k",
                    delete_original=False,
                )
                if mp3_path and Path(mp3_path).exists():
                    mp3_size = Path(mp3_path).stat().st_size / (1024 * 1024)
                    logger.info(
                        f"[HOSTING] ✅ WAV convertido a MP3: {mp3_path} ({mp3_size:.1f} MB)"
                    )
                    audio_path = mp3_path
                else:
                    logger.error(
                        "[HOSTING] ❌ Conversión WAV→MP3 falló. Audio NO subido."
                    )
                    return None
            except Exception as e:
                logger.error(f"[HOSTING] ❌ Error en conversión WAV→MP3: {e}")
                return None

        # Ahora seguro de que es MP3 (o conversión exitosa)
        headers = get_headers()
        headers.pop("Content-Type", None)
        file_size = Path(audio_path).stat().st_size
        logger.info(
            f"[HOSTING] Subiendo audio MP3: {audio_path} ({file_size / 1024 / 1024:.1f} MB)"
        )
        with open(audio_path, "rb") as f:
            files = {"file": (os.path.basename(audio_path), f, "audio/mpeg")}
            resp = _wp_session.post(
                rest_url("media"), headers=headers, files=files, timeout=30
            )
        if resp.status_code in (200, 201):
            media_id = resp.json().get("id")
            logger.info(f"[HOSTING] Audio subido, ID={media_id}")
            return int(media_id)
        else:
            logger.error(
                f"[HOSTING] Error al subir audio: {resp.status_code} {resp.text}"
            )
            return None
    except Exception as e:
        logger.error(f"[HOSTING] Excepción en upload_audio: {e}")
        return None


def ensure_category(name: str) -> Optional[int]:
    # F9: caché de proceso — si ya se resolvió, no hay REST GET
    if name in _CATEGORY_CACHE:
        return _CATEGORY_CACHE[name]
    result: Optional[int] = None
    try:
        r = _wp_session.get(
            rest_url("categories"),
            headers=get_headers(),
            params={"search": name},
            timeout=30,
        )
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list) and data:
                result = data[0]["id"]
        if result is None:
            r = _wp_session.post(
                rest_url("categories"),
                headers=get_headers(),
                json={"name": name},
                timeout=30,
            )
            if r.status_code in (200, 201):
                result = r.json().get("id")
            else:
                logger.warning(f"[HOSTING] No se pudo crear categoría: {r.status_code}")
    except Exception as e:
        logger.warning(f"[HOSTING] Error con categoría: {e}")
    # Solo se cachea el éxito: un fallo no se cachea para reintentar después
    if result is not None:
        _CATEGORY_CACHE[name] = result
    return result


def ensure_tag(name: str) -> Optional[int]:
    # F9: caché de proceso — si ya se resolvió, no hay REST GET
    if name in _TAG_CACHE:
        return _TAG_CACHE[name]
    result: Optional[int] = None
    try:
        r = _wp_session.get(
            rest_url("tags"), headers=get_headers(), params={"search": name}, timeout=30
        )
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list) and data:
                result = data[0]["id"]
                logger.info(f"[HOSTING] Tag reutilizado: '{name}' → ID={result}")
        if result is None:
            r = _wp_session.post(
                rest_url("tags"), headers=get_headers(), json={"name": name}, timeout=30
            )
            if r.status_code in (200, 201):
                result = r.json().get("id")
                logger.info(f"[HOSTING] Tag creado: '{name}' → ID={result}")
            else:
                logger.warning(f"[HOSTING] No se pudo crear tag: {r.status_code}")
    except Exception as e:
        logger.warning(f"[HOSTING] Error con tag: {e}")
    # Solo se cachea el éxito: un fallo no se cachea para reintentar después
    if result is not None:
        _TAG_CACHE[name] = result
    return result


def publish_post(
    title: str,
    content: str,
    categories: Optional[List] = None,
    tags: Optional[List] = None,
    is_draft: bool = False,
    featured_image: Optional[int] = None,
    featured_image_url: Optional[str] = None,
    excerpt: Optional[str] = None,
    meta_description: Optional[str] = None,
    slug: Optional[str] = None,
    seo_title: Optional[str] = None,
    focus_keyword: Optional[str] = None,
    canonical_url: Optional[str] = None,
) -> Optional[str]:
    try:
        headers = get_headers()
        serp_title = seo_title or title
        meta_desc = meta_description or excerpt or ""

        payload = {
            "title": title,
            "content": content,
            "status": "draft" if is_draft else "publish",
            "categories": categories or [],
        }

        if excerpt:
            payload["excerpt"] = excerpt

        meta_fields = {
            "_yoast_wpseo_focuskw": focus_keyword or extract_focus_keyphrase(title),
            "_yoast_wpseo_title": serp_title,
            "_yoast_wpseo_metadesc": meta_desc,
            "_yoast_wpseo_opengraph-title": serp_title,
            "_yoast_wpseo_opengraph-description": meta_desc,
            "_yoast_wpseo_twitter-title": serp_title,
            "_yoast_wpseo_twitter-description": meta_desc,
            "_yoast_wpseo_twitter-card": "summary_large_image",
        }
        if canonical_url:
            meta_fields["_yoast_wpseo_canonical"] = canonical_url
        if featured_image_url:
            # Yoast requires a URL for og:image/twitter:image, not a numeric ID
            meta_fields["_yoast_wpseo_opengraph-image"] = featured_image_url
            meta_fields["_yoast_wpseo_twitter-image"] = featured_image_url
        elif featured_image:
            meta_fields["_yoast_wpseo_opengraph-image"] = str(featured_image)
            meta_fields["_yoast_wpseo_twitter-image"] = str(featured_image)

        payload["meta"] = meta_fields

        if slug:
            payload["slug"] = slug
        if tags:
            payload["tags"] = tags
        if featured_image:
            payload["featured_media"] = int(featured_image)

        logger.info(f"[HOSTING] Publicando: {title}")
        resp = _wp_session.post(
            rest_url("posts"), headers=headers, json=payload, timeout=30
        )

        if resp.status_code in (200, 201):
            post_url = resp.json().get("link")
            if post_url and Settings.WP_HOSTING_API_BASE in post_url:
                post_url = post_url.replace(Settings.WP_HOSTING_API_BASE, Settings.WP_SITE_URL)
            logger.info(f"[HOSTING] ✅Publicado: {post_url}")
            return post_url
        else:
            logger.error(f"[HOSTING] Error: {resp.status_code} {resp.text}")
            raise RuntimeError(f"Fallo crítico al publicar en WordPress (HTTP {resp.status_code}): {resp.text}")
    except Exception as e:
        logger.error(f"[HOSTING] Excepción: {e}")
        raise RuntimeError(f"Excepción al publicar en WordPress: {e}")


class WordPressPublisher:
    """Publisher para WordPress Hosting."""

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
            logger.error(f"[HOSTING] Error guardando post: {e}")
            return False

    def _load_articles_from_mongo(self) -> List[Dict]:
        """Deprecated: el pipeline single-item no usa carga masiva de Mongo."""
        return []

    def _load_posts_from_mongo(self) -> List[Dict]:
        """Deprecated: el pipeline single-item no usa carga masiva de Mongo."""
        return []

    @staticmethod
    def _resolve_title(art: Dict, matched_post: Dict) -> Optional[str]:
        """Título del post, con cadena de recadas entre artículo y post."""
        return (
            art.get("title")
            or matched_post.get("title_es")
            or art.get("title_es")
            or matched_post.get("tweet")
        )

    @staticmethod
    def _resolve_featured_media(art: Dict) -> tuple[Optional[int], Optional[str]]:
        """Sube la imagen destacada y resuelve su URL real para og:image.

        Devuelve (media_id, url). La resolución de la URL real es fail-fast:
        si WordPress no responde, el error se propaga.
        """
        image_path = art.get("image_path")
        image_url = art.get("image_url")
        alt_text = art.get("alt_text")
        image_credit = art.get("image_credit")

        featured_image = None
        featured_image_url = None
        if image_path and Path(image_path).exists():
            featured_image = upload_image(
                image_path, credit=image_credit, alt_text=alt_text
            )
            featured_image_url = image_url  # fallback; upload returns ID not URL
        elif image_url:
            featured_image = upload_image_from_url(
                image_url, alt_text=alt_text, credit=image_credit
            )
            featured_image_url = image_url

        if featured_image:
            try:
                media_resp = _wp_session.get(
                    rest_url(f"media/{featured_image}"),
                    headers=get_headers(),
                    timeout=10,
                )
                if media_resp.status_code == 200:
                    featured_image_url = media_resp.json().get("source_url", featured_image_url)
            except Exception as e:
                logger.error(f"[HOSTING] No se pudo resolver featured_image_url: {e}")
                raise
        return featured_image, featured_image_url

    @staticmethod
    def _build_audio_block(art: Dict) -> str:
        """Sube el audio TTS y devuelve el bloque Gutenberg ("" si no hay audio).

        El fallo de subida o la lectura de la URL son degradados (se loguea y
        se continúa sin audio); solo se elimina el archivo local con warning.
        """
        audio_path = art.get("tts_audio_path")
        audio_block = ""
        if audio_path and Path(audio_path).exists():
            audio_id = upload_audio(audio_path)
            if audio_id:
                try:
                    media_resp = _wp_session.get(
                        rest_url(f"media/{audio_id}"),
                        headers=get_headers(),
                        timeout=15,
                    )
                    if media_resp.status_code == 200:
                        audio_url = media_resp.json().get("source_url", "")
                        # Bloque Gutenberg con atributos de accesibilidad
                        audio_block = f"""
<!-- wp:audio {{"id": {audio_id}}} -->
<figure class="wp-block-audio"><audio controls src="{audio_url}" controlsList="nodownload" aria-label="Audio del artículo" title="Escuchar artículo en audio"></audio></figure>
<!-- /wp:audio -->
"""
                        logger.info(f"[HOSTING] Audio bloque preparado (ID={audio_id})")
                except Exception as e:
                    logger.warning(f"[HOSTING] No se pudo obtener URL del audio: {e}")
            try:
                Path(audio_path).unlink(missing_ok=True)
                logger.debug(f"[HOSTING] Audio local eliminado: {audio_path}")
            except Exception as e:
                logger.warning(f"[HOSTING] No se pudo eliminar audio local: {e}")
        return audio_block

    @staticmethod
    def _build_final_content(
        art: Dict, audio_block: str, featured_image_url: Optional[str], title: str
    ) -> str:
        """Monta el contenido final: bloque de audio + cuerpo + schema JSON-LD.

        El schema es degradado: si falla se loguea y se publica sin él.
        """
        article_content = art.get("content", "")
        if audio_block:
            article_content = audio_block + "\n\n" + article_content

        try:
            from src.shared.adapters.seo_optimizer import build_news_article_schema
            from datetime import datetime, timezone
            schema_block = build_news_article_schema(
                title=title,
                description=art.get("meta_description") or art.get("excerpt") or "",
                url=art.get("canonical_url") or art.get("url") or "",
                image_url=featured_image_url or art.get("image_url") or "",
                date_published=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
            article_content = article_content + schema_block
        except Exception as e:
            logger.warning(f"[HOSTING] No se pudo añadir schema JSON-LD: {e}")
        return article_content

    def publish_articles(
        self, articles: Optional[List[Dict]] = None, posts: Optional[List[Dict]] = None
    ) -> Dict:
        """Publica artículos en WordPress (single-item/batch, sin find({})).

        articles y posts se reciben directamente; cuando no se proveen,
        se usan stubs vacíos (sin find({})).
        """
        if articles is None:
            articles = self._load_articles_from_mongo()
        if posts is None:
            posts = self._load_posts_from_mongo()

        if not articles:
            logger.warning("[HOSTING] No hay artículos para publicar")
            return {"status": "warning", "message": "No hay artículos"}

        if not posts:
            logger.warning("[HOSTING] No hay posts para publicar")
            return {"status": "warning", "message": "No hay posts"}

        logger.info(f"[HOSTING] Publicando {len(articles)} artículos")

        # Build lookup by url for O(1) matching — positional index is unreliable
        # when collections contain entries from previous pipeline runs
        posts_by_url = {p["url"]: p for p in posts if p.get("url")}

        published = 0
        published_urls = []
        errors = 0

        for art in articles:
            # original_url = fuente (BBC, Reuters...), url = WP canónica; posts están indexados por original URL
            art_url = art.get("original_url") or art.get("url", "")
            matched_post = posts_by_url.get(art_url, {})

            title = self._resolve_title(art, matched_post)
            if not title or not art.get("content"):
                logger.warning(f"[HOSTING] Artículo inválido url={art_url}")
                continue

            if matched_post.get("wp_url"):
                logger.warning(f"[HOSTING] Ya publicado: {title}")
                continue

            labels = art.get("labels", [])
            categoria = labels[0] if labels else "Noticias"
            if categoria in ["Video", "Política", "Política internacional"]:
                categoria = "Noticias"
            categoria_id = ensure_category(categoria)

            precomputed_tags = matched_post.get("hashtags", [])
            all_tags = list(set((labels or art.get("tags", [])) + precomputed_tags))
            tag_ids = [ensure_tag(t) for t in all_tags if isinstance(t, str)]
            tag_ids = [tid for tid in tag_ids if tid is not None]

            featured_image, featured_image_url = self._resolve_featured_media(art)
            audio_block = self._build_audio_block(art)
            article_content = self._build_final_content(
                art, audio_block, featured_image_url, title
            )

            post_url = publish_post(
                title=title,
                content=article_content,
                categories=[categoria_id] if categoria_id else None,
                tags=tag_ids,
                is_draft=art.get("is_draft", False),
                excerpt=art.get("excerpt"),
                meta_description=art.get("meta_description"),
                featured_image=featured_image,
                featured_image_url=featured_image_url,
                slug=art.get("slug"),
                seo_title=art.get("seo_title"),
                focus_keyword=art.get("focus_keyword"),
                canonical_url=art.get("canonical_url"),
            )

            if post_url:
                logger.info(f"[HOSTING] ✅Publicado: {post_url}")
                published_urls.append(post_url)
                if matched_post:
                    matched_post["wp_url"] = post_url
                    self._save_post(matched_post)
                published += 1
            else:
                logger.error(f"[HOSTING] Error al publicar: {title}")
                errors += 1

        return {
            "status": "success",
            "published": published,
            "errors": errors,
            "total": len(articles),
            "url": published_urls[0] if published_urls else "",
            "urls": published_urls,
        }

    def publish_article(self, article: Dict, post: Optional[Dict] = None) -> Dict:
        """Publica un solo artículo en WordPress (single-item, sin find({}))."""
        matched_post = post or {}
        art_url = article.get("original_url") or article.get("url", "")

        title = self._resolve_title(article, matched_post)
        if not title or not article.get("content"):
            logger.warning(f"[HOSTING] Artículo inválido url={art_url}")
            return {"status": "warning", "message": f"Artículo inválido url={art_url}", "published": 0}

        # Check idempotency: article wp_url (persisted) OR post wp_url (in-memory)
        existing_wp_url = article.get("wp_url") or matched_post.get("wp_url")
        if existing_wp_url:
            logger.warning(f"[HOSTING] Ya publicado (wp_url={existing_wp_url}): {title}")
            return {"status": "warning", "message": f"Ya publicado: {title}", "published": 0}

        labels = article.get("labels", [])
        categoria = labels[0] if labels else "Noticias"
        if categoria in ["Video", "Política", "Política internacional"]:
            categoria = "Noticias"
        categoria_id = ensure_category(categoria)

        precomputed_tags = matched_post.get("hashtags", [])
        all_tags = list(set((labels or article.get("tags", [])) + precomputed_tags))
        tag_ids = [ensure_tag(t) for t in all_tags if isinstance(t, str)]
        tag_ids = [tid for tid in tag_ids if tid is not None]

        featured_image, featured_image_url = self._resolve_featured_media(article)
        audio_block = self._build_audio_block(article)
        article_content = self._build_final_content(
            article, audio_block, featured_image_url, title
        )

        post_url = publish_post(
            title=title,
            content=article_content,
            categories=[categoria_id] if categoria_id else None,
            tags=tag_ids,
            is_draft=article.get("is_draft", False),
            excerpt=article.get("excerpt"),
            meta_description=article.get("meta_description"),
            featured_image=featured_image,
            featured_image_url=featured_image_url,
            slug=article.get("slug"),
            seo_title=article.get("seo_title"),
            focus_keyword=article.get("focus_keyword"),
            canonical_url=article.get("canonical_url"),
        )

        if post_url:
            logger.info(f"[HOSTING] ✅Publicado: {post_url}")
            matched_post["wp_url"] = post_url
            self._save_post(matched_post)
            return {"status": "success", "published": 1, "url": post_url}
        else:
            logger.error(f"[HOSTING] Error al publicar: {title}")
            return {"status": "error", "message": f"Error al publicar: {title}", "published": 0, "errors": 1}

    # ============================================================================
    # RECONCILIACIÓN WORDPRESS (FASE 4)
    # ============================================================================

    def search_posts(self, *, slug: Optional[str] = None, canonical_url: Optional[str] = None, 
                     title: Optional[str] = None, status: str = "publish") -> List[Dict]:
        """Busca posts en WordPress por slug, canonical_url o título.
        
        Args:
            slug: Slug del post a buscar
            canonical_url: URL canónica (original_url del artículo)
            title: Título del post
            status: Estado del post (publish, draft, etc.)
            
        Returns:
            Lista de posts encontrados (máx. 5)
        """
        try:
            headers = get_headers()
            params = {"per_page": 5, "status": status}
            
            if slug:
                params["slug"] = slug
            elif title:
                params["search"] = title[:50]  # Limitar longitud búsqueda
            
            resp = _wp_session.get(
                rest_url("posts"), headers=headers, params=params, timeout=30
            )
            
            if resp.status_code == 200:
                posts = resp.json()
                results = []
                for p in posts:
                    # Verificar canonical_url si se proporcionó
                    if canonical_url:
                        meta = p.get("meta", {})
                        post_canonical = meta.get("_yoast_wpseo_canonical", "")
                        if canonical_url in post_canonical or post_canonical in canonical_url:
                            results.append(p)
                    else:
                        results.append(p)
                return results[:5]
            else:
                logger.warning(f"[HOSTING] Error buscando posts: HTTP {resp.status_code}")
                return []
        except Exception as e:
            logger.error(f"[HOSTING] Excepción buscando posts: {e}")
            return []

    def reconcile_post_by_slug(self, slug: str) -> Optional[Dict]:
        """Reconcilia un post buscando por slug.
        
        Returns:
            Dict con wp_url y found=True si se encuentra UNICO resultado.
            Dict con found=False y ambiguous=True si hay MULTIPLES resultados (bloqueo fail-safe).
        """
        try:
            posts = self.search_posts(slug=slug)
        except Exception as e:
            logger.error(f"[HOSTING] Error buscando post por slug {slug}: {e}")
            return {"found": False, "error": f"reconcile_error_{slug}", "wp_url": None}
        if len(posts) > 1:
            logger.warning(
                f"[HOSTING] Reconciliación AMBIGUA por slug: {len(posts)} resultados para '{slug}'"
            )
            return {
                "found": False,
                "ambiguous": True,
                "reason": "ambiguous_slug",
                "wp_url": None,
                "posts": posts,
            }
        if posts:
            post = posts[0]
            return {
                "found": True,
                "wp_url": post.get("link", ""),
                "post_id": post.get("id"),
                "status": post.get("status", ""),
            }
        return {"found": False, "wp_url": None}

    def reconcile_post_by_canonical_url(self, canonical_url: str) -> Optional[Dict]:
        """Reconcilia un post buscando por URL canónica (original_url).
        
        Returns:
            Dict con wp_url y found=True si se encuentra UNICO resultado.
            Dict con found=False y ambiguous=True si hay MULTIPLES resultados (bloqueo fail-safe).
        """
        try:
            posts = self.search_posts(canonical_url=canonical_url)
        except Exception as e:
            logger.error(f"[HOSTING] Error buscando post por canonical_url {canonical_url}: {e}")
            return {"found": False, "error": f"reconcile_error_{canonical_url}", "wp_url": None}
        if len(posts) > 1:
            logger.warning(
                f"[HOSTING] Reconciliación AMBIGUA por canonical_url: {len(posts)} resultados para '{canonical_url}'"
            )
            return {
                "found": False,
                "ambiguous": True,
                "reason": "ambiguous_canonical_url",
                "wp_url": None,
                "posts": posts,
            }
        if posts:
            post = posts[0]
            return {
                "found": True,
                "wp_url": post.get("link", ""),
                "post_id": post.get("id"),
                "status": post.get("status", ""),
            }
        return {"found": False, "wp_url": None}

    def reconcile_post_by_title(self, title: str) -> Optional[Dict]:
        """Reconcilia un post buscando por título (fallback).
        
        Returns:
            Dict con wp_url y found=True si se encuentra UNICO resultado.
            Dict con found=False y ambiguous=True si hay MULTIPLES resultados (bloqueo fail-safe).
        """
        try:
            posts = self.search_posts(title=title)
        except Exception as e:
            logger.error(f"[HOSTING] Error buscando post por título {title[:50]}: {e}")
            return {"found": False, "error": f"reconcile_error_{title}", "wp_url": None}
        if len(posts) > 1:
            logger.warning(
                f"[HOSTING] Reconciliación AMBIGUA por título: {len(posts)} resultados para '{title[:50]}'"
            )
            return {
                "found": False,
                "ambiguous": True,
                "reason": "ambiguous_title",
                "wp_url": None,
                "posts": posts,
            }
        if posts:
            post = posts[0]
            return {
                "found": True,
                "wp_url": post.get("link", ""),
                "post_id": post.get("id"),
                "status": post.get("status", ""),
            }
        return {"found": False, "wp_url": None}

    def reconcile_post(self, article: Dict) -> Optional[Dict]:
        """Intenta reconciliar un post usando múltiples estrategias.
        
        Orden de prioridad:
        1. Slug (si existe)
        2. Canonical URL (original_url)
        3. Título
        
        Fail-safe: si una estrategia devuelve ambigüedad (múltiples resultados),
        se detiene y propaga el bloqueo sin intentar estrategias posteriores.
        
        Returns:
            Dict con found=True y wp_url si hay UNICO match.
            Dict con found=False, ambiguous=True si hay multiples coincidencias.
            Dict con found=False si no hay match.
        """
        # Estrategia 1: Slug
        slug = article.get("slug")
        if slug:
            result = self.reconcile_post_by_slug(slug)
            if result and result.get("ambiguous"):
                logger.error(f"[HOSTING] Reconciliación ambigua por slug; bloqueo fail-safe: {slug}")
                return result
            if result and result.get("found"):
                logger.info(f"[HOSTING] Reconciliación exitosa por slug: {slug}")
                return result
        
        # Estrategia 2: Canonical URL / original_url
        canonical = article.get("canonical_url") or article.get("original_url") or article.get("url")
        if canonical:
            result = self.reconcile_post_by_canonical_url(canonical)
            if result and result.get("ambiguous"):
                logger.error(f"[HOSTING] Reconciliación ambigua por canonical_url; bloqueo fail-safe: {canonical}")
                return result
            if result and result.get("found"):
                logger.info(f"[HOSTING] Reconciliación exitosa por canonical_url: {canonical}")
                return result
        
        # Estrategia 3: Título (último recurso, menos fiable)
        title = article.get("title") or article.get("seo_title")
        if title:
            result = self.reconcile_post_by_title(title)
            if result and result.get("ambiguous"):
                logger.error(f"[HOSTING] Reconciliación ambigua por título; bloqueo fail-safe: {title[:50]}")
                return result
            if result and result.get("found"):
                logger.warning(f"[HOSTING] Reconciliación por título (menos fiable): {title[:50]}")
                return result
        
        logger.info(f"[HOSTING] Reconciliación fallida: no se encontró post para article")
        return {"found": False, "wp_url": None}


def run() -> Dict:
    """Función principal."""
    publisher = WordPressPublisher()
    return publisher.publish_articles()


if __name__ == "__main__":
    result = run()
    print(f"[HOSTING] Resultado: {result}")
