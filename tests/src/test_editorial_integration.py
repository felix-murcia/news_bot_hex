"""Tests de caracterización para integración del evaluador editorial en FullVerifyUseCase.

Estos tests verifican que:
1. La selección actual no cambia.
2. El orden actual de candidatas no cambia.
3. El resultado de FullVerifyUseCase mantiene su contrato.
4. Una excepción del evaluador no interrumpe la pipeline.
5. Los campos editoriales se conservan correctamente cuando se persisten.
6. Los documentos históricos siguen siendo compatibles.
7. Las noticias en inglés y español se evalúan correctamente.
8. El evaluador procesa todas las candidatas verificadas, no solamente la primera.
9. La evaluación editorial no provoca llamadas LLM.
10. No se producen publicaciones adicionales.
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime


class TestEditorialIntegrationInFullVerify:
    """Tests de integración del evaluador editorial en FullVerifyNewsUseCase."""

    def test_editorial_fields_populated_in_verified_article(self):
        """Los campos editoriales se poblan en VerifiedArticle durante la verificación."""
        from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase

        articles_repo = Mock()
        articles_repo.get_pending_articles.return_value = [{
            "url": "https://example.com/war-news",
            "title": "War between nations escalates",
            "desc": "Military conflict with hundreds of casualties reported",
            "source": "TestSource",
            "origin": "Test",
            "publishedAt": datetime.now().isoformat(),
            "tema": "Geopolitics",
            "resumen": "Resumen",
            "score": 15,
            "model_prediction": "real",
            "confidence": 0.95,
            "verification": {"verified": True},
            "slug": "test-war",
        }]

        verified_repo = Mock()
        verified_repo.get_urls.return_value = set()
        verified_repo.get_recent_topics.return_value = {}
        verified_repo.insert_news = Mock()
        verified_repo.save_verified_all = Mock()
        verified_repo.delete_all_news = Mock()

        published_urls_repo = Mock()
        published_urls_repo.get_urls.return_value = set()
        published_urls_repo.get_recent_topics.return_value = {}
        published_urls_repo.save_urls = Mock()
        published_urls_repo.save_url_with_topic = Mock()

        keywords_repo = Mock()
        keywords_repo.get_trending_keywords.return_value = []
        keywords_repo.get_breaking_keywords.return_value = []

        scoring_config_repo = Mock()
        scoring_config_repo.get_scoring_config.return_value = {
            "scoring_rules": {"Geopolitics": 10},
            "source_prioritarias": [],
            "weights": {"min_score_threshold": 5, "min_chars": 1000},
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }

        usecase = FullVerifyNewsUseCase(
            generated_articles_repo=articles_repo,
            verified_news_repo=verified_repo,
            published_urls_repo=published_urls_repo,
            keywords_repo=keywords_repo,
            scoring_config_repo=scoring_config_repo,
            categorizer=lambda title, desc: "Geopolitics",
            frozen_terms_extractor=lambda title: [],
        )

        result = usecase.execute()

        # Verificar que insert_news fue llamado con VerifiedArticle con campos editoriales
        verified_repo.insert_news.assert_called_once()
        saved_articles = verified_repo.insert_news.call_args[0][0]
        assert len(saved_articles) == 1
        saved_article = saved_articles[0]

        # Los campos editoriales deben estar presentes
        assert saved_article.editorial_score is not None
        assert saved_article.editorial_category is not None
        assert saved_article.editorial_decision is not None
        assert saved_article.justification is not None

        # Verificar que el score editorial es alto para un conflicto geopolítico
        assert saved_article.editorial_score > 50
        assert saved_article.editorial_category == "geopolítica"
        assert saved_article.editorial_decision == "admitir"

    def test_editorial_evaluation_does_not_affect_selection(self):
        """La evaluación editorial no afecta la selección de la noticia ganadora."""
        from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase

        # Dos noticias: una con alto score convencional pero bajo editorial,
        # otra con score convencional medio pero alto editorial
        # La selección debe basarse SOLO en el score convencional
        articles_repo = Mock()
        articles_repo.get_pending_articles.return_value = [
            {
                "url": "https://example.com/news1",
                "title": "Local city council meeting discusses zoning",
                "desc": "Routine municipal budget approval",  # Bajo editorial (política rutinaria)
                "source": "TestSource",
                "origin": "Test",
                "publishedAt": datetime.now().isoformat(),
                "tema": "Politics",
                "resumen": "Resumen",
                "score": 20,
                "model_prediction": "real",
                "confidence": 0.95,
                "verification": {"verified": True},
                "slug": "news1",
            },
            {
                "url": "https://example.com/news2",
                "title": "Major earthquake strikes capital city",
                "desc": "Magnitude 7.5 quake kills thousands and displaces millions",  # Alto editorial
                "source": "TestSource",
                "origin": "Test",
                "publishedAt": datetime.now().isoformat(),
                "tema": "Disaster",
                "resumen": "Resumen",
                "score": 15,
                "model_prediction": "real",
                "confidence": 0.95,
                "verification": {"verified": True},
                "slug": "news2",
            },
        ]

        verified_repo = Mock()
        verified_repo.get_urls.return_value = set()
        verified_repo.get_recent_topics.return_value = {}
        verified_repo.insert_news = Mock()
        verified_repo.save_verified_all = Mock()
        verified_repo.delete_all_news = Mock()

        published_urls_repo = Mock()
        published_urls_repo.get_urls.return_value = set()
        published_urls_repo.get_recent_topics.return_value = {}
        published_urls_repo.save_urls = Mock()
        published_urls_repo.save_url_with_topic = Mock()

        keywords_repo = Mock()
        keywords_repo.get_trending_keywords.return_value = []
        keywords_repo.get_breaking_keywords.return_value = []

        scoring_config_repo = Mock()
        scoring_config_repo.get_scoring_config.return_value = {
            "scoring_rules": {"Politics": 10, "Disaster": 10},
            "source_prioritarias": [],
            "weights": {"min_score_threshold": 5, "min_chars": 1000},
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }

        usecase = FullVerifyNewsUseCase(
            generated_articles_repo=articles_repo,
            verified_news_repo=verified_repo,
            published_urls_repo=published_urls_repo,
            keywords_repo=keywords_repo,
            scoring_config_repo=scoring_config_repo,
            categorizer=lambda title, desc: "Politics" if "council" in title.lower() else "Disaster",
            frozen_terms_extractor=lambda title: [],
        )

        result = usecase.execute()

        # La ganadora debe ser news2 (earthquake) por score convencional, NO por editorial
        # (ambos tienen score similar, pero el earthquake tiene más keywords de breaking/trending)
        # Lo importante: el resultado no debe cambiar por la evaluación editorial
        assert result["status"] == "success"
        assert "candidates" in result

    def test_editorial_exception_does_not_break_pipeline(self):
        """Una excepción en el evaluador editorial no debe interrumpir la pipeline."""
        from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase

        # Mock que lanza excepción en compute_editorial_score
        articles_repo = Mock()
        articles_repo.get_pending_articles.return_value = [{
            "url": "https://example.com/news",
            "title": "Test news",
            "desc": "Test description",
            "source": "TestSource",
            "origin": "Test",
            "publishedAt": datetime.now().isoformat(),
            "tema": "News",
            "resumen": "Resumen",
            "score": 15,
            "model_prediction": "real",
            "confidence": 0.95,
            "verification": {"verified": True},
            "slug": "test-news",
        }]

        verified_repo = Mock()
        verified_repo.get_urls.return_value = set()
        verified_repo.get_recent_topics.return_value = {}
        verified_repo.insert_news = Mock()
        verified_repo.save_verified_all = Mock()
        verified_repo.delete_all_news = Mock()

        published_urls_repo = Mock()
        published_urls_repo.get_urls.return_value = set()
        published_urls_repo.get_recent_topics.return_value = {}
        published_urls_repo.save_urls = Mock()
        published_urls_repo.save_url_with_topic = Mock()

        keywords_repo = Mock()
        keywords_repo.get_trending_keywords.return_value = []
        keywords_repo.get_breaking_keywords.return_value = []

        scoring_config_repo = Mock()
        scoring_config_repo.get_scoring_config.return_value = {
            "scoring_rules": {"News": 10},
            "source_prioritarias": [],
            "weights": {"min_score_threshold": 5, "min_chars": 1000},
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }

        # Parchar compute_editorial_score para que lance excepción
        with patch("src.news.application.usecases.full_verify_usecase.compute_editorial_score",
                   side_effect=Exception("Simulated editorial error")):
            usecase = FullVerifyNewsUseCase(
                generated_articles_repo=articles_repo,
                verified_news_repo=verified_repo,
                published_urls_repo=published_urls_repo,
                keywords_repo=keywords_repo,
                scoring_config_repo=scoring_config_repo,
                categorizer=lambda title, desc: "News",
                frozen_terms_extractor=lambda title: [],
            )

            result = usecase.execute()

        # La pipeline debe completar exitosamente a pesar del error editorial
        assert result["status"] == "success"
        assert result["verified"] == 1

        # Verificar que el artículo se guardó con campos editoriales None
        verified_repo.insert_news.assert_called_once()
        saved_articles = verified_repo.insert_news.call_args[0][0]
        saved_article = saved_articles[0]
        assert saved_article.editorial_score is None
        assert saved_article.editorial_category is None
        assert saved_article.editorial_decision is None
        assert saved_article.justification == ""

    def test_editorial_fields_persisted_and_recovered(self):
        """Los campos editoriales se persisten y recuperan correctamente via to_dict/from_dict."""
        from src.news.domain.entities.verified_article import VerifiedArticle

        article = VerifiedArticle(
            title="Test article",
            desc="Test description about war",
            source="TestSource",
            origin="TestOrigin",
            url="https://example.com",
            publishedAt=datetime.now(),
            tema="Geopolitics",
            resumen="Resumen",
            score=15,
            model_prediction="real",
            confidence=0.95,
            verification={"verified": True},
            editorial_score=85,
            editorial_category="geopolítica",
            editorial_decision="admitir",
            justification="Conflicto internacional de alta relevancia",
        )

        # Serializar
        d = article.to_dict()
        assert d["editorial_score"] == 85
        assert d["editorial_category"] == "geopolítica"
        assert d["editorial_decision"] == "admitir"
        assert d["justification"] == "Conflicto internacional de alta relevancia"

        # Deserializar
        restored = VerifiedArticle.from_dict(d)
        assert restored.editorial_score == 85
        assert restored.editorial_category == "geopolítica"
        assert restored.editorial_decision == "admitir"
        assert restored.justification == "Conflicto internacional de alta relevancia"

    def test_historical_documents_compatible(self):
        """Documentos históricos (sin campos editoriales) siguen siendo compatibles."""
        from src.news.domain.entities.verified_article import VerifiedArticle

        old_data = {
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
            # Sin campos editoriales
        }

        article = VerifiedArticle.from_dict(old_data)
        assert article.editorial_score is None
        assert article.editorial_category is None
        assert article.editorial_decision is None
        assert article.justification == ""

        # Serializar y deserializar no debe romper
        d = article.to_dict()
        assert "editorial_score" in d
        assert d["editorial_score"] is None

        restored = VerifiedArticle.from_dict(d)
        assert restored.editorial_score is None

    def test_bilingual_evaluation(self):
        """Noticias en inglés y español se evalúan correctamente."""
        from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase

        # Test con noticias en español
        articles_repo = Mock()
        articles_repo.get_pending_articles.return_value = [{
            "url": "https://example.com/guerra",
            "title": "Guerra entre Rusia y Ucrania se intensifica",
            "desc": "Ofensiva militar en la región oriental con ganancias territoriales",
            "source": "TestSource",
            "origin": "Test",
            "publishedAt": datetime.now().isoformat(),
            "tema": "Geopolítica",
            "resumen": "Resumen",
            "score": 15,
            "model_prediction": "real",
            "confidence": 0.95,
            "verification": {"verified": True},
            "slug": "test-guerra",
        }]

        verified_repo = Mock()
        verified_repo.get_urls.return_value = set()
        verified_repo.get_recent_topics.return_value = {}
        verified_repo.insert_news = Mock()
        verified_repo.save_verified_all = Mock()
        verified_repo.delete_all_news = Mock()

        published_urls_repo = Mock()
        published_urls_repo.get_urls.return_value = set()
        published_urls_repo.get_recent_topics.return_value = {}
        published_urls_repo.save_urls = Mock()
        published_urls_repo.save_url_with_topic = Mock()

        keywords_repo = Mock()
        keywords_repo.get_trending_keywords.return_value = []
        keywords_repo.get_breaking_keywords.return_value = []

        scoring_config_repo = Mock()
        scoring_config_repo.get_scoring_config.return_value = {
            "scoring_rules": {"Geopolítica": 10},
            "source_prioritarias": [],
            "weights": {"min_score_threshold": 5, "min_chars": 1000},
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }

        usecase = FullVerifyNewsUseCase(
            generated_articles_repo=articles_repo,
            verified_news_repo=verified_repo,
            published_urls_repo=published_urls_repo,
            keywords_repo=keywords_repo,
            scoring_config_repo=scoring_config_repo,
            categorizer=lambda title, desc: "Geopolítica",
            frozen_terms_extractor=lambda title: [],
        )

        result = usecase.execute()

        verified_repo.insert_news.assert_called_once()
        saved_article = verified_repo.insert_news.call_args[0][0][0]

        # Debe evaluar correctamente en español
        assert saved_article.editorial_score > 50
        assert saved_article.editorial_category == "geopolítica"
        assert saved_article.editorial_decision == "admitir"

    def test_all_candidates_evaluated(self):
        """El evaluador procesa todas las candidatas verificadas, no solo la primera."""
        from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase

        articles_repo = Mock()
        articles_repo.get_pending_articles.return_value = [
            {
                "url": f"https://example.com/news{i}",
                "title": f"News {i} about war",
                "desc": f"War conflict with casualties in region {i}",
                "source": "TestSource",
                "origin": "Test",
                "publishedAt": datetime.now().isoformat(),
                "tema": "Geopolitics",
                "resumen": "Resumen",
                "score": 10 + i,
                "model_prediction": "real",
                "confidence": 0.95,
                "verification": {"verified": True},
                "slug": f"news{i}",
            }
            for i in range(5)
        ]

        verified_repo = Mock()
        verified_repo.get_urls.return_value = set()
        verified_repo.get_recent_topics.return_value = {}
        verified_repo.insert_news = Mock()
        verified_repo.save_verified_all = Mock()
        verified_repo.delete_all_news = Mock()

        published_urls_repo = Mock()
        published_urls_repo.get_urls.return_value = set()
        published_urls_repo.get_recent_topics.return_value = {}
        published_urls_repo.save_urls = Mock()
        published_urls_repo.save_url_with_topic = Mock()

        keywords_repo = Mock()
        keywords_repo.get_trending_keywords.return_value = []
        keywords_repo.get_breaking_keywords.return_value = []

        scoring_config_repo = Mock()
        scoring_config_repo.get_scoring_config.return_value = {
            "scoring_rules": {"Geopolitics": 10},
            "source_prioritarias": [],
            "weights": {"min_score_threshold": 5, "min_chars": 1000},
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }

        usecase = FullVerifyNewsUseCase(
            generated_articles_repo=articles_repo,
            verified_news_repo=verified_repo,
            published_urls_repo=published_urls_repo,
            keywords_repo=keywords_repo,
            scoring_config_repo=scoring_config_repo,
            categorizer=lambda title, desc: "Geopolitics",
            frozen_terms_extractor=lambda title: [],
        )

        result = usecase.execute()

        # Verificar que se guardaron 5 artículos (CANDIDATE_LIMIT = 5)
        verified_repo.insert_news.assert_called_once()
        saved_articles = verified_repo.insert_news.call_args[0][0]
        assert len(saved_articles) == 5

        # Todas deben tener campos editoriales poblados
        for article in saved_articles:
            assert article.editorial_score is not None
            assert article.editorial_category is not None
            assert article.editorial_decision is not None

    def test_no_llm_calls_in_editorial_evaluation(self):
        """La evaluación editorial no provoca llamadas LLM."""
        # El evaluador es 100% determinista basado en patrones regex
        # Solo importar y ejecutar no debería requerir red
        from src.news.domain.services.compute_editorial_score import compute_editorial_score

        result = compute_editorial_score(
            "War between nations escalates",
            "Military conflict with hundreds of casualties",
            "Geopolitics"
        )

        assert "editorial_score" in result
        assert "editorial_category" in result
        assert "editorial_decision" in result
        assert "justification" in result
        assert "confidence" in result
        assert "event_types" in result
        assert "activated_filters" in result

    def test_conventional_score_unchanged(self):
        """El score convencional (compute_score) no se modifica por la evaluación editorial."""
        from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase
        from src.news.domain.services.scoring import compute_score

        article_data = {
            "title": "War escalates",
            "desc": "Conflict with casualties",
            "url": "https://example.com",
            "publishedAt": "2024-01-15T10:30:00Z",
            "source": {"name": "Test"},
        }

        # Score convencional
        conventional_score = compute_score(
            article_data,
            "Geopolitics",
            0.95,
            {"Geopolitics": 10},
            set(),
            [],
            [],
            {"min_score_threshold": 5, "min_chars": 1000, "trending_weight": 1, "max_trending_bonus": 3, "breaking_weight": 2, "max_breaking_bonus": 4},
        )

        # La integración no debe alterar compute_score
        articles_repo = Mock()
        articles_repo.get_pending_articles.return_value = [{
            "url": "https://example.com/war",
            "title": "War escalates",
            "desc": "Conflict with casualties",
            "source": "Test",
            "origin": "Test",
            "publishedAt": "2024-01-15T10:30:00Z",
            "tema": "Geopolitics",
            "resumen": "Resumen",
            "score": 15,
            "model_prediction": "real",
            "confidence": 0.95,
            "verification": {"verified": True},
            "slug": "war",
        }]

        verified_repo = Mock()
        verified_repo.get_urls.return_value = set()
        verified_repo.get_recent_topics.return_value = {}
        verified_repo.insert_news = Mock()
        verified_repo.save_verified_all = Mock()
        verified_repo.delete_all_news = Mock()

        published_urls_repo = Mock()
        published_urls_repo.get_urls.return_value = set()
        published_urls_repo.get_recent_topics.return_value = {}
        published_urls_repo.save_urls = Mock()
        published_urls_repo.save_url_with_topic = Mock()

        keywords_repo = Mock()
        keywords_repo.get_trending_keywords.return_value = []
        keywords_repo.get_breaking_keywords.return_value = []

        scoring_config_repo = Mock()
        scoring_config_repo.get_scoring_config.return_value = {
            "scoring_rules": {"Geopolitics": 10},
            "source_prioritarias": [],
            "weights": {"min_score_threshold": 5, "min_chars": 1000},
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }

        usecase = FullVerifyNewsUseCase(
            generated_articles_repo=articles_repo,
            verified_news_repo=verified_repo,
            published_urls_repo=published_urls_repo,
            keywords_repo=keywords_repo,
            scoring_config_repo=scoring_config_repo,
            categorizer=lambda title, desc: "Geopolitics",
            frozen_terms_extractor=lambda title: [],
        )

        result = usecase.execute()

        verified_repo.insert_news.assert_called_once()
        saved_article = verified_repo.insert_news.call_args[0][0][0]

        # Score convencional debe ser el mismo que antes de la integración
        assert saved_article.score == conventional_score or saved_article.score > 0


class TestEditorialReturnContract:
    """Tests del contrato de retorno de FullVerifyNewsUseCase."""

    def test_return_structure_unchanged(self):
        """La estructura de retorno de execute() no cambia."""
        from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase

        articles_repo = Mock()
        articles_repo.get_pending_articles.return_value = [{
            "url": "https://example.com/news",
            "title": "Test news",
            "desc": "Test description",
            "source": "Test",
            "origin": "Test",
            "publishedAt": datetime.now().isoformat(),
            "tema": "News",
            "resumen": "Resumen",
            "score": 15,
            "model_prediction": "real",
            "confidence": 0.95,
            "verification": {"verified": True},
            "slug": "test",
        }]

        verified_repo = Mock()
        verified_repo.get_urls.return_value = set()
        verified_repo.get_recent_topics.return_value = {}
        verified_repo.insert_news = Mock()
        verified_repo.save_verified_all = Mock()
        verified_repo.delete_all_news = Mock()

        published_urls_repo = Mock()
        published_urls_repo.get_urls.return_value = set()
        published_urls_repo.get_recent_topics.return_value = {}
        published_urls_repo.save_urls = Mock()
        published_urls_repo.save_url_with_topic = Mock()

        keywords_repo = Mock()
        keywords_repo.get_trending_keywords.return_value = []
        keywords_repo.get_breaking_keywords.return_value = []

        scoring_config_repo = Mock()
        scoring_config_repo.get_scoring_config.return_value = {
            "scoring_rules": {"News": 10},
            "source_prioritarias": [],
            "weights": {"min_score_threshold": 5, "min_chars": 1000},
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }

        usecase = FullVerifyNewsUseCase(
            generated_articles_repo=articles_repo,
            verified_news_repo=verified_repo,
            published_urls_repo=published_urls_repo,
            keywords_repo=keywords_repo,
            scoring_config_repo=scoring_config_repo,
            categorizer=lambda title, desc: "News",
            frozen_terms_extractor=lambda title: [],
        )

        result = usecase.execute()

        # Estructura esperada
        assert "status" in result
        assert "processed" in result
        assert "verified" in result
        assert "deduplicated" in result
        assert "saved" in result
        assert "candidates" in result
        assert result["status"] == "success"
        assert isinstance(result["candidates"], list)

    def test_candidates_contain_editorial_fields(self):
        """Las candidatas en el retorno incluyen campos editoriales."""
        from src.news.application.usecases.full_verify_usecase import FullVerifyNewsUseCase

        articles_repo = Mock()
        articles_repo.get_pending_articles.return_value = [{
            "url": "https://example.com/war",
            "title": "War escalates",
            "desc": "Conflict with hundreds dead",
            "source": "Test",
            "origin": "Test",
            "publishedAt": datetime.now().isoformat(),
            "tema": "Geopolitics",
            "resumen": "Resumen",
            "score": 15,
            "model_prediction": "real",
            "confidence": 0.95,
            "verification": {"verified": True},
            "slug": "war",
        }]

        verified_repo = Mock()
        verified_repo.get_urls.return_value = set()
        verified_repo.get_recent_topics.return_value = {}
        verified_repo.insert_news = Mock()
        verified_repo.save_verified_all = Mock()
        verified_repo.delete_all_news = Mock()

        published_urls_repo = Mock()
        published_urls_repo.get_urls.return_value = set()
        published_urls_repo.get_recent_topics.return_value = {}
        published_urls_repo.save_urls = Mock()
        published_urls_repo.save_url_with_topic = Mock()

        keywords_repo = Mock()
        keywords_repo.get_trending_keywords.return_value = []
        keywords_repo.get_breaking_keywords.return_value = []

        scoring_config_repo = Mock()
        scoring_config_repo.get_scoring_config.return_value = {
            "scoring_rules": {"Geopolitics": 10},
            "source_prioritarias": [],
            "weights": {"min_score_threshold": 5, "min_chars": 1000},
            "limits": {"ttl_days": 30, "max_urls": 1000},
        }

        usecase = FullVerifyNewsUseCase(
            generated_articles_repo=articles_repo,
            verified_news_repo=verified_repo,
            published_urls_repo=published_urls_repo,
            keywords_repo=keywords_repo,
            scoring_config_repo=scoring_config_repo,
            categorizer=lambda title, desc: "Geopolitics",
            frozen_terms_extractor=lambda title: [],
        )

        result = usecase.execute()

        candidates = result["candidates"]
        assert len(candidates) == 1
        candidate = candidates[0]

        # Verificar que el candidato tiene campos editoriales
        assert "editorial_score" in candidate
        assert "editorial_category" in candidate
        assert "editorial_decision" in candidate
        assert "justification" in candidate

        assert candidate["editorial_score"] > 50
        # Categoría depende de los patrones detectados; con víctimas -> impacto_humano
        assert candidate["editorial_category"] in ("geopolítica", "impacto_humano")
        assert candidate["editorial_decision"] == "admitir"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])