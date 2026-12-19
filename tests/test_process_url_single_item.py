"""El flujo de URL concreta solo puede tocar y publicar ESA noticia."""

from unittest.mock import Mock, patch

import pytest

from src.news.application.usecases.process_url_pipeline import ProcessUrlPipeline

URL = "https://example.com/news/target"
WP_URL = "https://wp.example.com/target"
MODULE = "src.news.application.usecases.process_url_pipeline"


def _build(wp_result=None, social_results=None):
    deps = {
        "content_extractor": Mock(),
        "generated_articles_repo": Mock(),
        "generated_posts_repo": Mock(),
        "verified_news_repo": Mock(),
        "published_urls_repo": Mock(),
        "social_publisher": Mock(),
        "tts_usecase": Mock(),
        "image_unsplash_runner": Mock(),
        "image_google_runner": Mock(),
        "image_enricher_runner": Mock(),
        "wordpress_runner": Mock(
            return_value=wp_result or {"status": "success", "url": WP_URL}
        ),
        "video_generator_factory": Mock(),
        "social_truncator": Mock(),
        "post_editor": Mock(),
        "cache_loader": Mock(),
        "seo_helpers": Mock(),
        "ai_providers": Mock(),
    }
    deps["content_extractor"].extract.return_value = ("x" * 200, None, "Titulo")
    # Hay contenido antiguo en la base de datos, antes del de esta URL.
    deps["generated_articles_repo"].load_all.return_value = [
        {"_id": "old", "original_url": "https://example.com/old", "title": "Vieja"},
        {"_id": "new", "original_url": URL, "title": "Nueva", "content": "c"},
    ]
    deps["generated_posts_repo"].load_all.return_value = [
        {"url": "https://example.com/old", "tweet": "tweet viejo"},
        {"url": URL, "tweet": "tweet nuevo"},
    ]
    deps["tts_usecase"].execute_batch.return_value = []
    deps["video_generator_factory"].return_value.is_available.return_value = False
    deps["social_publisher"].publish.return_value = social_results or []
    return ProcessUrlPipeline(**deps), deps


def _run(pipeline):
    with patch(f"{MODULE}.run_content"), patch(f"{MODULE}.run_article"):
        return pipeline.execute(URL, job_id="job-12345678")


def test_image_steps_receive_only_this_url():
    pipeline, deps = _build()
    _run(pipeline)
    for name in (
        "image_unsplash_runner",
        "image_google_runner",
        "image_enricher_runner",
    ):
        deps[name].assert_called_once_with(url=URL)


def test_wordpress_receives_only_this_article_and_post():
    pipeline, deps = _build()
    result = _run(pipeline)

    article, post = deps["wordpress_runner"].call_args[0]
    assert article["original_url"] == URL
    assert post["url"] == URL
    deps["generated_articles_repo"].update_wp_url.assert_called_once_with("new", WP_URL)
    deps["published_urls_repo"].mark_as_published.assert_any_call(URL, WP_URL)
    assert result["article_data"]["article"]["wp_url"] == WP_URL
    assert result["post"].startswith("tweet nuevo")


def test_social_publishes_only_this_post_with_wordpress_url():
    pipeline, deps = _build()
    _run(pipeline)

    deps["social_publisher"].publish_all.assert_not_called()
    deps["social_publisher"].publish.assert_called_once()
    post = deps["social_publisher"].publish.call_args[0][0]
    assert post["url"] == URL
    assert post["wp_url"] == WP_URL
    assert WP_URL in post["tweet"]


@pytest.mark.parametrize(
    "wp_result",
    [
        {"status": "warning", "message": "No hay artículos"},
        {"status": "error", "message": "boom"},
    ],
)
def test_wordpress_without_url_fails_and_nothing_goes_to_social(wp_result):
    pipeline, deps = _build(wp_result=wp_result)

    with pytest.raises(RuntimeError, match="WordPress"):
        _run(pipeline)

    deps["social_publisher"].publish.assert_not_called()


def test_social_platform_error_is_not_reported_as_success():
    pipeline, _ = _build(
        social_results=[{"platform": "Mastodon", "status": "error", "error": "401"}]
    )

    with pytest.raises(RuntimeError, match="Mastodon"):
        _run(pipeline)
