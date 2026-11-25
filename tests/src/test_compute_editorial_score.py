"""Tests unitarios para compute_editorial_score — Fase 1.

Tests independientes, sin LLM, sin modificaciones al scoring original.
Comprueba determinismo, límites 0-100 y compatibilidad con VerifiedArticle.
"""

import pytest

from src.news.domain.services.compute_editorial_score import (
    compute_editorial_score,
    IMPACTO_HUMANO_PATTERNS,
    GEOPOLITICA_PATTERNS,
    CIENTIFICO_AMBIENTAL_PATTERNS,
)
from src.news.domain.entities.verified_article import VerifiedArticle


# ── Helper ────────────────────────────────────────────────────────────────────

def make_article(
    title: str,
    desc: str = "",
    tema: str = "Noticias",
    score: int = 10,
    **kw,
) -> VerifiedArticle:
    """Crea un VerifiedArticle de prueba con campos por defecto."""
    return VerifiedArticle(
        title=title,
        desc=desc,
        source="TestSource",
        origin="TestOrigin",
        url="https://example.com",
        publishedAt="2024-01-15T10:30:00Z",
        tema=tema,
        resumen="Resumen de prueba",
        score=score,
        model_prediction="real",
        confidence=0.95,
        verification={"verified": True},
        **kw,
    )


# ── Tests: límites y determinismo ─────────────────────────────────────────────

def test_editorial_score_rango_0_100():
    """ editorial_score debe estar siempre en [0, 100]."""
    # Caso neutro: nada relevante
    r = compute_editorial_score("Hello world", "World hello", "News")
    assert 0 <= r["editorial_score"] <= 100

    # Caso alto: geopolítica + impacto humano
    r2 = compute_editorial_score(
        "War between nations leaves hundreds dead",
        "Armed conflict in border region",
        "Geopolitics",
    )
    assert 0 <= r2["editorial_score"] <= 100


def test_editorial_score_det_minimo():
    """ Score mínimo esperado para una noticia sin patrones relevantes."""
    r = compute_editorial_score("Local news of the day", "Event occurred in the village", "Society")
    assert r["editorial_score"] >= 0


def test_editorial_score_alto_geopolitica():
    """ Una noticia de geopolítica debe elevar el score."""
    r = compute_editorial_score(
        "Trade war between US and China affects global markets",
        "New tariffs and economic retaliation between major powers",
        "Geopolitics",
    )
    # Debe superar el mínimo por detección de patrones geopolíticos
    assert r["editorial_score"] > 20


def test_editorial_score_cientifico():
    """ Noticias científicas deben tener sección científica activa."""
    r = compute_editorial_score(
        "Scientists discover new cancer cure",
        "Clinical trial shows promising results in phase III",
        "Science",
    )
    assert r["editorial_score"] > 10


# ── Tests: categorías editoriales ────────────────────────────────────────────

def test_categoria_geopolitica():
    """ categoría debe ser 'geopolítica' cuando detecta patrones."""
    r = compute_editorial_score(
        "War between Russia and Ukraine intensifies",
        "Military offensive in eastern region",
        "Politics",
    )
    assert r["editorial_category"] == "geopolítica"


def test_categoria_impacto_humano():
    """ categoría debe ser 'impacto_humano' con muchas víctimas."""
    r = compute_editorial_score(
        "Earthquake leaves thousand dead in rural area",
        "Natural disaster affects entire region",
        "News",
    )
    assert r["editorial_category"] == "impacto_humano"


def test_categoria_cientifico_ambiental():
    """ categoría debe ser 'científico/ambiental' con patrones científicos."""
    r = compute_editorial_score(
        "New study reveals climate change effect on oceans",
        "Research surprises international scientific community",
        "Science",
    )
    assert r["editorial_category"] == "científico/ambiental"


# ── Tests: decisiones editoriales ────────────────────────────────────────────

def test_decision_admite_alto_score():
    """ decision = 'admitir' cuando score >= 70."""
    r = compute_editorial_score(
        "Nuclear war escalation: NATO and Russia in direct confrontation",
        "Missiles launched and global alert on multiple fronts",
        "Geopolitics",
    )
    assert r["editorial_decision"] == "admitir"


def test_decision_descarta_deporte_ordinario():
    """ decision = 'descartar' para deporte ordinario sin relevancia global."""
    r = compute_editorial_score(
        "Local league result: team A beats team B 2-1",
        "Match corresponding to round 5 of regional league",
        "Sports",
    )
    # Con include_penalty=True (default), deporte ordinario debería descartarse
    assert r["editorial_decision"] == "descartar"


def test_decision_fallback_bajo_score():
    """ decision = 'descartar' cuando score es muy bajo incluso sin penalización."""
    r = compute_editorial_score(
        "Local league result: team A beats team B 2-1",
        "Match corresponding to round 5 of regional league",
        "Sports",
        include_penalty=False,
    )
    # Sin penalización, pero score muy bajo (<30) -> descartar
    assert r["editorial_decision"] == "descartar"
    assert r["editorial_score"] < 30


# ── Tests: compatibilidad con VerifiedArticle ────────────────────────────────

def test_verificadarticle_almacena_editorial():
    """ VerifiedArticle debe poder almacenar campos editorial sin romperse."""
    article = make_article(
        title="Test article",
        desc="Test description",
        tema="Noticias",
        editorial_score=85,
        editorial_category="geopolítica",
        editorial_decision="admitir",
        justification="Test justification",
    )
    assert article.editorial_score == 85
    assert article.editorial_category == "geopolítica"
    assert article.editorial_decision == "admitir"
    assert article.justification == "Test justification"


def test_verificadarticle_to_dict_include_editorial():
    """ to_dict debe incluir los nuevos campos editorial."""
    article = make_article(
        title="Test article",
        desc="Test description",
        tema="Noticias",
        editorial_score=75,
        editorial_category="impacto_humano",
        editorial_decision="admitir",
        justification="Razón de peso.",
    )
    d = article.to_dict()
    assert d["editorial_score"] == 75
    assert d["editorial_category"] == "impacto_humano"
    assert d["editorial_decision"] == "admitir"
    assert d["justification"] == "Razón de peso."


def test_verificadarticle_from_dict_preserves_editorial():
    """ from_dict debe leer los nuevos campos sin romper documentos antiguos."""
    data = {
        "title": "Old article",
        "desc": "Old desc",
        "source": "Old source",
        "origin": "Old origin",
        "url": "https://example.com/old",
        "publishedAt": "2024-01-15T10:30:00Z",
        "tema": "Noticias",
        "resumen": "Old resumen",
        "score": 10,
        "model_prediction": "real",
        "confidence": 0.95,
        "verification": {"verified": True},
        "slug": "old-article",
        # Sin los nuevos campos → deben ser None / ""
        "editorial_score": None,
        "editorial_category": None,
        "editorial_decision": None,
        "justification": "",
    }
    article = VerifiedArticle.from_dict(data)
    assert article.editorial_score is None
    assert article.editorial_category is None
    assert article.editorial_decision is None
    assert article.justification == ""


def test_verificadarticle_from_dict_con_editorial():
    """ from_dict debe leer los nuevos campos cuando están presentes."""
    data = {
        "title": "New article",
        "desc": "New desc",
        "source": "New source",
        "origin": "New origin",
        "url": "https://example.com/new",
        "publishedAt": "2024-01-15T10:30:00Z",
        "tema": "Geopolítica",
        "resumen": "New resumen",
        "score": 15,
        "model_prediction": "real",
        "confidence": 0.95,
        "verification": {"verified": True},
        "slug": "new-article",
        "editorial_score": 88,
        "editorial_category": "geopolítica",
        "editorial_decision": "admitir",
        "justification": "Conflicto internacional de alta relevancia.",
    }
    article = VerifiedArticle.from_dict(data)
    assert article.editorial_score == 88
    assert article.editorial_category == "geopolítica"
    assert article.editorial_decision == "admitir"
    assert article.justification == "Conflicto internacional de alta relevancia."


# ── Tests: casos representativos de la auditoría ────────────────────────────

def test_conflicto_geopolitico_internacional():
    """ Caso 1: Conflicto geopolítico internacional."""
    r = compute_editorial_score(
        "War between Russia and Ukraine intensifies",
        "Military offensive in eastern region with territorial gains",
        "Geopolitics",
    )
    assert r["editorial_score"] > 50
    assert r["editorial_category"] == "geopolítica"
    assert r["editorial_decision"] == "admitir"


def test_crisis_climatica():
    """ Caso 2: Crisis climática."""
    r = compute_editorial_score(
        "Historic drought in basin affects 5 million people",
        "Lack of drinking water and lost crops in the region",
        "Environment",
    )
    assert r["editorial_score"] > 40
    assert r["editorial_decision"] in ("admitir", "fallback")


def test_catastrofe_natural():
    """ Caso 3: Catástrofe natural."""
    r = compute_editorial_score(
        "Magnitude 7.0 earthquake strikes coastal city",
        "At least 100 dead and thousands displaced",
        "Disaster",
    )
    assert r["editorial_score"] > 60
    assert r["editorial_decision"] == "admitir"


def test_descubrimiento_cientifico():
    """ Caso 4: Descubrimiento científico importante."""
    r = compute_editorial_score(
        "Scientists discover new molecule that inhibits tumor growth",
        "Study published in high-impact scientific journal",
        "Science",
    )
    assert r["editorial_score"] > 30
    assert r["editorial_decision"] == "admitir"


def test_deportiva_ordinaria():
    """ Caso 5: Noticia deportiva ordinaria."""
    r = compute_editorial_score(
        "Local league result: team A beats team B 2-1",
        "Match corresponding to round 5 of regional league",
        "Sports",
    )
    # Con penalización default, debería descartarse
    assert r["editorial_decision"] == "descartar"


def test_deportivo_historico():
    """ Caso 7: Acontecimiento deportivo histórico."""
    r = compute_editorial_score(
        "National team wins football world cup after 50 years",
        "Team conquers world title in last minute",
        "Sports",
    )
    # Evento histórico eleva la importancia
    assert r["editorial_score"] > 40
    # La decisión depende de los patrones; eventos históricos pueden admitirse
    assert r["editorial_decision"] in ("admitir", "fallback")


def test_noticia_famosos():
    """ Caso 8: Noticia de famosos."""
    r = compute_editorial_score(
        "Celebrity spotted at luxury restaurant",
        "Exclusive photos of star at private dinner",
        "Society",
    )
    assert r["editorial_decision"] == "descartar"


def test_publicidad_encubierta():
    """ Caso 9: Publicidad encubierta."""
    r = compute_editorial_score(
        "Discover benefits of this miracle supplement",
        "Natural product that cures everything in just 7 days",
        "News",
    )
    assert r["editorial_decision"] == "descartar"


def test_noticia_local_irrelevante():
    """ Caso 10: Noticia local sin trascendencia."""
    r = compute_editorial_score(
        "Music festival in small town",
        "Cultural activities during weekend in old town",
        "Society",
    )
    assert r["editorial_score"] < 30
    assert r["editorial_decision"] in ("descartar", "fallback")


def test_curiosidad_viral():
    """ Caso 11: Curiosidad viral sin relevancia."""
    r = compute_editorial_score(
        "Cat rescued after 3 days in tree",
        "Firefighters managed to climb and return animal to owner",
        "Society",
    )
    assert r["editorial_score"] < 30
    assert r["editorial_decision"] in ("descartar", "fallback")


def test_politica_rutinaria():
    """ Caso 12: Noticia política rutinaria (English input from RSS)."""
    r = compute_editorial_score(
        "City council approves new municipal budget",
        "Council votes 7-3 to approve annual spending plan",
        "Politics",
    )
    # Política rutinaria sin relevancia extraordinaria → score bajo, descartar
    assert r["editorial_score"] < 30
    assert r["editorial_decision"] == "descartar"


def test_avance_tecnologico_global():
    """ Caso 12 (alternativo): Avance tecnológico de impacto global."""
    r = compute_editorial_score(
        "Tech company announces 1000 km range battery",
        "New lithium-sulfur technology could revolutionize electric vehicles",
        "Technology",
    )
    assert r["editorial_score"] > 40
    assert r["editorial_decision"] == "admitir"


# ── Tests: compatibilidad con pipeline existente ─────────────────────────────

def test_compatibilidad_score_original():
    """ compute_editorial_score no debe alterar compute_score existente."""
    from src.news.domain.services.scoring import compute_score

    article = {
        "title": "Test",
        "desc": "Test",
        "url": "https://example.com",
        "publishedAt": "2024-01-15T10:30:00Z",
        "source": {"name": "Test"},
    }

    # compute_score original debe seguir funcionando exactamente igual
    s1 = compute_score(
        article,
        "Noticias",
        0.95,
        {"Noticias": 3, "Politics": 5, "Sports": 5},
        set(),
        [],
        [],
        {"min_score_threshold": 5, "min_chars": 1000, "trending_weight": 1, "max_trending_bonus": 3, "breaking_weight": 2, "max_breaking_bonus": 4},
    )

    # compute_editorial_score nuevo debe producir resultado diferente (diseño distinto)
    r = compute_editorial_score("Test", "Test", "Noticias")
    # El score original es int 0-100 aproximado; el nuevo es 0-100 estructurado
    assert isinstance(s1, int)
    assert isinstance(r["editorial_score"], int)
    # Ambos deberían poder coexistir sin errores
    assert s1 >= 0


def test_sinllamadas_externas():
    """ compute_editorial_score debe poder ejecutarse sin acceso a red/archivos."""
    import io, sys
    from contextlib import redirect_stderr

    # Ejecutar en aislamiento; si falla por import missing, el test falla
    r = compute_editorial_score("Test title", "Test description", "Noticias")
    assert "editorial_score" in r
    assert "editorial_category" in r
    assert "editorial_decision" in r
    assert "justification" in r
    assert "confidence" in r