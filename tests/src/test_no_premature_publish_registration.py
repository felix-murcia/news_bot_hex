"""Regresión: FullVerify no debe marcar candidatas como publicadas.

Si FullVerify registrara las candidatas en published_urls, PipelineRunner las
descartaría todas como "ya publicadas" y ninguna noticia llegaría a publicarse.
La URL solo puede entrar en published_urls tras una publicación confirmada.
"""

from datetime import datetime

from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase
from tests.flows.fakes import (
    FakeGeneratedArticlesRepository,
    FakeKeywordsRepository,
    FakePublishedUrlsRepository,
    FakeScoringConfigRepository,
    FakeVerifiedNewsRepository,
)


class _PublishedUrlsRepo(FakePublishedUrlsRepository):
    def get_recent_topics(self, hours: int = 24) -> dict:
        return {}


def _build_full_verify(published_repo):
    articles = FakeGeneratedArticlesRepository()
    now = datetime.utcnow().isoformat()
    for i in range(3):
        url = f"https://news.example.org/economia/noticia-{i}"
        articles._articles[url] = {
            "url": url,
            "original_url": url,
            "title": f"El gobierno aprueba la ley número {i} sobre energía",
            "desc": "La reforma fue aprobada tras el debate parlamentario de esta semana.",
            "source": "NBES",
            "origin": "Noticias Web",
            "publishedAt": now,
            "status": "pending",
        }
    scoring = FakeScoringConfigRepository(_config={
        "scoring_rules": {},
        "source_prioritarias": [],
        "weights": {"min_score_threshold": 0},
        "limits": {"ttl_days": 30, "max_urls": 1000},
    })
    return FullVerifyNewsUseCase(
        generated_articles_repo=articles,
        verified_news_repo=FakeVerifiedNewsRepository(),
        published_urls_repo=published_repo,
        keywords_repo=FakeKeywordsRepository(),
        scoring_config_repo=scoring,
        categorizer=lambda title, desc: "economia",
        frozen_terms_extractor=lambda title: [],
    )


def test_full_verify_returns_candidates_without_marking_them_published():
    published = _PublishedUrlsRepo()
    result = _build_full_verify(published).execute()

    assert result["status"] == "success"
    candidates = result["candidates"]
    assert len(candidates) == 3

    published_now = published.get_urls(30, 1000)
    for candidate in candidates:
        assert candidate["url"] not in published_now, (
            "Una candidata no publicada no puede estar en published_urls"
        )


def _article(url, title, desc, published_at):
    return {
        "url": url,
        "original_url": url,
        "title": title,
        "desc": desc,
        "source": "NBES",
        "origin": "Noticias Web",
        "publishedAt": published_at,
        "status": "pending",
    }


def test_promotional_items_never_occupy_candidate_slots():
    """Publireportajes no pueden llenar el top N y dejar la pipeline sin candidatas."""
    shelly = (
        "Shelly presenta una válvula inteligente que se instala en la tubería principal "
        "del hogar y corta el agua antes de que una fuga se convierta en inundación. "
        "Complementa su sensor de fugas de batería de dos años."
    )
    now = datetime.utcnow().isoformat()
    articles = FakeGeneratedArticlesRepository()
    for i in range(6):
        url = f"https://news.example.org/promo/shelly-{i}"
        articles._articles[url] = _article(url, f"Shelly presenta válvula inteligente {i}", shelly, now)
    neutral_url = "https://news.example.org/economia/congreso-ley"
    articles._articles[neutral_url] = _article(
        neutral_url,
        "El Congreso aprueba la ley de energía con apoyo de todos los grupos",
        "La reforma fue aprobada tras el debate parlamentario de esta semana.",
        now,
    )
    scoring = FakeScoringConfigRepository(_config={
        "scoring_rules": {},
        "source_prioritarias": [],
        "weights": {"min_score_threshold": 0},
        "limits": {"ttl_days": 30, "max_urls": 1000},
    })
    uc = FullVerifyNewsUseCase(
        generated_articles_repo=articles,
        verified_news_repo=FakeVerifiedNewsRepository(),
        published_urls_repo=_PublishedUrlsRepo(),
        keywords_repo=FakeKeywordsRepository(),
        scoring_config_repo=scoring,
        categorizer=lambda title, desc: "economia",
        frozen_terms_extractor=lambda title: [],
    )
    result = uc.execute()

    assert result["status"] == "success"
    urls = [c["url"] for c in result["candidates"]]
    assert neutral_url in urls
    assert all("/promo/" not in u for u in urls)
    assert all(c["editorial_decision"] in ("admitir", "fallback") for c in result["candidates"])
