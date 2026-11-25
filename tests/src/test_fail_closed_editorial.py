"""Tests de caracterización para fail-closed editorial (FASE 1).

Estos tests verifican que el filtro editorial en PipelineRunner rechaza
candidatas sin decisión editorial explícita válida.
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime


def _make_runner_with_candidates(candidates):
    """Crea un PipelineRunner con candidatos mockeados que tienen editorial_decision."""
    from src.news.application.usecases.pipeline_runner import PipelineRunner

    # Mocks mínimos
    runner = PipelineRunner(
        generated_articles_repo=Mock(),
        generated_posts_repo=Mock(),
        verified_news_repo=Mock(),
        published_urls_repo=Mock(),
        rss_fetch_runner=Mock(return_value={"candidates": []}),
        prepare_articles_runner=Mock(return_value={"posts": []}),
        full_verify_runner=Mock(return_value={"candidates": candidates}),
        metrics_repo=Mock(),
        social_publisher=Mock(),
        tts_usecase=Mock(),
        image_unsplash_runner=Mock(return_value=None),
        image_google_runner=Mock(return_value=None),
        image_enricher_runner=Mock(return_value=None),
        wordpress_runner=Mock(return_value={"status": "ok"}),
        video_generator_factory=Mock(return_value=Mock()),
        social_truncator=Mock(return_value=""),
        post_editor=Mock(return_value=""),
        cache_loader=Mock(return_value=("", "")),
        seo_helpers=Mock(),
        ai_providers=Mock(),
        content_extractor=Mock(),
    )

    # Mock published_urls_repo.get_urls para devolver set vacío
    runner._published_urls_repo.get_urls.return_value = set()

    # Mock metrics_repo methods
    runner._metrics_repo.save_pipeline_metric = Mock()
    runner._metrics_repo.save_step_metric = Mock()

    return runner


def _make_context(job_id: str):
    """Crea un PipelineContext para testing."""
    from src.news.application.usecases.pipeline_runner import PipelineContext
    return PipelineContext(
        job_id=job_id,
    )


class TestPipelineRunnerFailClosed:
    """Tests para el comportamiento fail-closed del filtro editorial."""

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_editorial_decision_admitir_is_accepted(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """editorial_decision='admitir' → candidata admisible."""
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/news1", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/news1",
            "title": "Breaking: War escalates",
            "desc": "Major conflict with casualties",
            "score": 20,
            "tema": "Geopolitics",
            "editorial_decision": "admitir",
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-job-1")
        try:
            runner.run(ctx)
        except Exception as e:
            print(f"Exception in test_editorial_decision_admitir_is_accepted: {e}")
            import traceback
            traceback.print_exc()
        # Verificar que run_articles fue llamado (candidata aceptada)
        assert mock_run_articles.called, f"run_articles not called, call_count={mock_run_articles.call_count}"

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_editorial_decision_fallback_is_accepted(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """editorial_decision='fallback' → candidata admisible."""
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/news1", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/news1",
            "title": "Court rules on landmark case",
            "desc": "Supreme court decision affects millions",
            "score": 15,
            "tema": "Law",
            "editorial_decision": "fallback",
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-job-2")
        try:
            runner.run(ctx)
        except Exception as e:
            print(f"Exception in test_editorial_decision_fallback_is_accepted: {e}")
            import traceback
            traceback.print_exc()
        assert mock_run_articles.called, f"run_articles not called, call_count={mock_run_articles.call_count}"

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_editorial_decision_descarte_is_rejected(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """editorial_decision='descartar' → candidata RECHAZADA."""
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/news1", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/news1",
            "title": "Amazing miracle product! Buy now!",
            "desc": "This incredible supplement will change your life",
            "score": 5,
            "tema": "Health",
            "editorial_decision": "descartar",
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-job-3")
        try:
            runner.run(ctx)
        except Exception:
            pass
        # run_articles NO debe ser llamado porque la candidata fue filtrada
        assert not mock_run_articles.called

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_editorial_decision_none_is_rejected(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """editorial_decision=None → candidata RECHAZADA (fail-closed)."""
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/news1", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news article",
            "desc": "Some description",
            "score": 10,
            "tema": "News",
            "editorial_decision": None,
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-job-4")
        try:
            runner.run(ctx)
        except Exception:
            pass
        # run_articles NO debe ser llamado (fail-closed)
        assert not mock_run_articles.called

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_editorial_decision_absent_is_rejected(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """Campo editorial_decision ausente → candidata RECHAZADA (fail-closed)."""
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/news1", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news article",
            "desc": "Some description",
            "score": 10,
            "tema": "News",
            # editorial_decision AUSENTE
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-job-5")
        try:
            runner.run(ctx)
        except Exception:
            pass
        # run_articles NO debe ser llamado (fail-closed)
        assert not mock_run_articles.called

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_editorial_decision_empty_string_is_rejected(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """editorial_decision='' → candidata RECHAZADA (fail-closed)."""
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/news1", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news article",
            "desc": "Some description",
            "score": 10,
            "tema": "News",
            "editorial_decision": "",
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-job-6")
        try:
            runner.run(ctx)
        except Exception:
            pass
        assert not mock_run_articles.called

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_editorial_decision_unknown_is_rejected(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """editorial_decision='unknown_value' → candidata RECHAZADA (fail-closed)."""
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/news1", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news article",
            "desc": "Some description",
            "score": 10,
            "tema": "News",
            "editorial_decision": "unknown_value",
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-job-7")
        try:
            runner.run(ctx)
        except Exception:
            pass
        assert not mock_run_articles.called

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_editorial_exception_no_implicit_approval(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """Excepción en evaluador editorial no produce aprobación implícita."""
        # Este test verifica que si FullVerify falla al evaluar (y deja None),
        # la candidata no se aprueba implícitamente
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/news1", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news article",
            "desc": "Some description",
            "score": 10,
            "tema": "News",
            "editorial_decision": None,  # Simula excepción en evaluador
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-job-8")
        try:
            runner.run(ctx)
        except Exception:
            pass
        assert not mock_run_articles.called


class TestShellyRegression:
    """Test de regresión: Shelly sigue siendo excluida."""

    def test_shelly_editorial_decision_descarte(self):
        """Caso Shelly: editorial_decision='descartar' (PUBLICITARIO/PROMOCIONAL)."""
        from src.news.domain.services.compute_editorial_score import compute_editorial_score

        # Caso Shelly real (comercial encubierto)
        result = compute_editorial_score(
            "Shelly presenta su nueva gama de dispositivos inteligentes para el hogar",
            "La compañía lanza enchufes, interruptores y sensores con tecnología avanzada. Compra ahora con descuento exclusivo.",
            "Technology"
        )

        assert result["editorial_decision"] == "descartar"
        assert result["commercial_nature"] in ("PROMOCIONAL", "PUBLICITARIO")

    @patch("src.news.application.usecases.pipeline_runner.run_articles")
    @patch("src.news.application.usecases.pipeline_runner.run_content")
    @patch("src.news.application.usecases.pipeline_runner._candidate_is_fresh", return_value=True)
    @patch("src.news.application.usecases.pipeline_runner.setup_pipeline_logging")
    @patch("src.news.application.usecases.pipeline_runner.update_job_status")
    @patch("src.news.application.usecases.pipeline_runner.add_step")
    @patch("src.news.application.usecases.pipeline_runner.record_step_metric")
    def test_shelly_rejected_by_pipeline_runner(
        self, mock_record_metric, mock_add_step, mock_update_status,
        mock_setup_logging, mock_fresh, mock_run_content, mock_run_articles
    ):
        """PipelineRunner rechaza a Shelly por editorial_decision='descartar'."""
        mock_run_articles.return_value = [{
            "url": "https://example.com/article",
            "title": "Test Article",
            "content": "Test content",
            "status": "pending",
        }]
        mock_run_content.return_value = [{"url": "https://example.com/shelly", "title": "Test Post", "hashtags": []}]
        mock_setup_logging.return_value = Mock()

        candidates = [{
            "url": "https://example.com/shelly",
            "title": "Shelly presenta su nueva gama de dispositivos inteligentes para el hogar",
            "desc": "La compañía lanza enchufes, interruptores y sensores con tecnología avanzada. Compra ahora con descuento exclusivo.",
            "score": 15,
            "tema": "Technology",
            "editorial_decision": "descartar",
            "publishedAt": datetime.now().isoformat(),
        }]

        runner = _make_runner_with_candidates(candidates)
        ctx = _make_context("test-shelly")
        try:
            runner.run(ctx)
        except Exception:
            pass
        assert not mock_run_articles.called


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])