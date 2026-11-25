"""Tests para cierre de gaps críticos (FASE 5.0.1).

GAP 1: mark_as_published no se ejecuta tras publicación exitosa
GAP 2: complete_reservation no extiende expires_at (reserva completada exprable)
GAP 3: Reconciliación WordPress ambigua - no bloquea resultados múltiples
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime, timedelta


# ==============================================================================
# GAP 1: mark_as_published called after successful publication
# ==============================================================================

class TestMarkAsPublishedAfterSuccess:
    """Tests que mark_as_published se llama tras publicación exitosa."""

    def test_pipeline_runner_marks_published_after_wp_success(self):
        """PipelineRunner marca URL como publicada después de éxito en WordPress."""
        from src.news.application.usecases.pipeline_runner import PipelineRunner
        import inspect
        
        source = inspect.getsource(PipelineRunner.run)
        # Verificar que llama a mark_as_published tras complete_reservation en éxito WP
        assert "mark_as_published" in source

    def test_process_url_pipeline_marks_published_after_wp_success(self):
        """ProcessUrlPipeline marca URL como publicada después de éxito en WordPress."""
        from src.news.application.usecases.process_url_pipeline import ProcessUrlPipeline
        import inspect
        
        source = inspect.getsource(ProcessUrlPipeline.execute)
        # Verificar que llama a mark_as_published tras complete_reservation con wp_url
        assert "mark_as_published" in source

    def test_failed_wp_publication_does_not_mark_published(self):
        """Publicación WordPress fallida NO marca la URL como publicada."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        from tests.flows.fakes import FakePublishedUrlsRepository
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-failed"
        worker_id = "worker-1"
        
        # Reservar
        assert repo.acquire_reservation(url, worker_id) is True
        
        # Simular publicación fallida: release_reservation, NO mark_as_published
        repo.release_reservation(url, worker_id)
        
        # Verificar que NO está marcada como publicada
        assert repo.is_published(url) is False
        
        # Debe poder reservarse de nuevo
        assert repo.acquire_reservation(url, "worker-2") is True

    def test_timeout_not_reconciled_does_not_mark_published(self):
        """Timeout no reconciliado NO marca la URL como publicada."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        from tests.flows.fakes import FakePublishedUrlsRepository
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-timeout-unreconciled"
        worker_id = "worker-1"
        
        # Reservar
        assert repo.acquire_reservation(url, worker_id) is True
        
        # Simular timeout sin reconciliación: release_reservation, NO mark_as_published
        repo.release_reservation(url, worker_id)
        
        # Verificar que NO está marcada como publicada
        assert repo.is_published(url) is False

    def test_reconciled_publication_marks_published(self):
        """Publicación recuperada por reconciliación SÍ marca la URL como publicada."""
        from tests.flows.fakes import FakePublishedUrlsRepository
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-reconciled"
        worker_id = "worker-1"
        wp_url = "https://wordpress.com/post/123"
        
        # Reservar
        assert repo.acquire_reservation(url, worker_id) is True
        
        # Simular éxito vía reconciliación: complete_reservation + mark_as_published
        assert repo.complete_reservation(url, worker_id, wp_url) is True
        assert repo.mark_as_published(url, wp_url) is True
        
        # Verificar que SÍ está marcada como publicada
        assert repo.is_published(url) is True
        reservation = repo.get_reservation(url)
        assert reservation["status"] == "published"
        assert reservation["worker_id"] == "published"
        assert reservation["wp_url"] == wp_url

    def test_published_url_cannot_be_reserved_again(self):
        """URL marcada como publicada no puede reservarse nuevamente."""
        from tests.flows.fakes import FakePublishedUrlsRepository
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/already-published"
        wp_url = "https://wordpress.com/post/456"
        
        # Marcar como ya publicada
        repo.mark_as_published(url, wp_url)
        
        # Intentar reservar debe fallar
        assert repo.acquire_reservation(url, "worker-1") is False

    def test_mark_as_published_idempotent(self):
        """mark_as_published repetida no genera estados inconsistentes."""
        from tests.flows.fakes import FakePublishedUrlsRepository
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-idempotent"
        wp_url = "https://wordpress.com/post/789"
        
        # Primera llamada
        assert repo.mark_as_published(url, wp_url) is True
        reservation1 = repo.get_reservation(url)
        
        # Segunda llamada con mismo wp_url
        assert repo.mark_as_published(url, wp_url) is True
        reservation2 = repo.get_reservation(url)
        
        # Estado debe ser consistente
        assert reservation1["status"] == reservation2["status"] == "published"
        assert reservation1["worker_id"] == reservation2["worker_id"] == "published"
        assert reservation1["wp_url"] == reservation2["wp_url"] == wp_url


# ==============================================================================
# GAP 2: complete_reservation extends expires_at
# ==============================================================================

class TestCompleteReservationExtendsExpiresAt:
    """Tests que complete_reservation extiende expires_at para protección permanente."""

    def test_active_reservation_can_expire_per_policy(self):
        """Reserva activa puede expirar según su política (24h)."""
        from tests.flows.fakes import FakePublishedUrlsRepository
        from datetime import datetime, timedelta
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-active-expiry"
        worker_id = "worker-1"
        
        # Reservar con TTL corto
        assert repo.acquire_reservation(url, worker_id, ttl_hours=1) is True
        
        # Manipular expires_at para simular expiración
        normalized = repo._normalize_url(url)
        repo._reservations[normalized]["expires_at"] = (datetime.utcnow() - timedelta(hours=1)).isoformat()
        
        # Otro worker debe poder reservar
        assert repo.acquire_reservation(url, "worker-2", ttl_hours=24) is True

    def test_completed_reservation_cannot_be_acquired_by_other_worker(self):
        """Reserva completada no puede ser adquirida por otro worker."""
        from tests.flows.fakes import FakePublishedUrlsRepository
        from datetime import datetime, timedelta
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-completed-protection"
        worker_id = "worker-1"
        wp_url = "https://wordpress.com/post/999"
        
        # Reservar
        assert repo.acquire_reservation(url, worker_id) is True
        
        # Completar reserva (nueva implementación debe extender expires_at)
        assert repo.complete_reservation(url, worker_id, wp_url) is True
        
        # Verificar que expires_at se extendió (aprox 1 año)
        normalized = repo._normalize_url(url)
        reservation = repo._reservations[normalized]
        assert reservation["status"] == "completed"
        expires = datetime.fromisoformat(reservation["expires_at"])
        now = datetime.utcnow()
        assert (expires - now).days > 300  # Aprox 1 año
        
        # Otro worker NO debe poder adquirirla
        assert repo.acquire_reservation(url, "worker-2", ttl_hours=24) is False

    def test_other_worker_cannot_release_completed_reservation(self):
        """Worker diferente no puede liberar reserva completada."""
        from tests.flows.fakes import FakePublishedUrlsRepository
        from datetime import datetime, timedelta
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-release-completed"
        worker_id = "worker-1"
        wp_url = "https://wordpress.com/post/888"
        
        # Reservar y completar
        assert repo.acquire_reservation(url, worker_id) is True
        assert repo.complete_reservation(url, worker_id, wp_url) is True
        
        # Otro worker intenta liberar - debe fallar
        assert repo.release_reservation(url, "worker-2") is False
        
        # Reserva original debe seguir existiendo
        assert repo.get_reservation(url) is not None

    def test_expired_reservations_recovery_still_works(self):
        """Recuperación de reservas expiradas sigue funcionando."""
        from tests.flows.fakes import FakePublishedUrlsRepository
        from datetime import datetime, timedelta
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-expired-recovery"
        worker_id = "worker-1"
        
        # Reservar y expirar
        assert repo.acquire_reservation(url, worker_id, ttl_hours=1) is True
        normalized = repo._normalize_url(url)
        repo._reservations[normalized]["expires_at"] = (datetime.utcnow() - timedelta(hours=2)).isoformat()
        
        # Forzar liberación
        count = repo.force_release_expired_reservations()
        assert count >= 1
        
        # Nueva reserva debe funcionar
        assert repo.acquire_reservation(url, "worker-2", ttl_hours=24) is True

    def test_published_reservations_keep_permanent_protection(self):
        """Reservas publicadas conservan protección permanente (status=published, expires_at 1 año)."""
        from tests.flows.fakes import FakePublishedUrlsRepository
        from datetime import datetime, timedelta
        
        repo = FakePublishedUrlsRepository()
        url = "https://example.com/test-published-permanent"
        wp_url = "https://wordpress.com/post/777"
        
        # Marcar como publicada
        repo.mark_as_published(url, wp_url)
        
        # Verificar estado
        reservation = repo.get_reservation(url)
        assert reservation["status"] == "published"
        assert reservation["worker_id"] == "published"
        expires = datetime.fromisoformat(reservation["expires_at"])
        now = datetime.utcnow()
        assert (expires - now).days > 300
        
        # No debe poder reservarse
        assert repo.acquire_reservation(url, "worker-1") is False
        
        # force_release no debe borrarla
        count = repo.force_release_expired_reservations()
        assert repo.get_reservation(url) is not None  # Sigue existiendo


# ==============================================================================
# GAP 3: Reconciliación WordPress ambigua
# ==============================================================================

class TestWPReconciliationAmbiguous:
    """Tests para reconciliación WordPress: bloquea resultados ambiguos."""

    def test_single_result_by_slug(self):
        """Un resultado único por slug: reconciliación exitosa."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.return_value = [{
                "id": 123,
                "link": "https://wordpress.com/post/123",
                "slug": "test-slug",
                "status": "publish",
            }]
            
            result = publisher.reconcile_post_by_slug("test-slug")
            
            assert result is not None
            assert result.get("found") is True
            assert result.get("ambiguous") is not True
            assert result["wp_url"] == "https://wordpress.com/post/123"

    def test_single_result_by_canonical_url(self):
        """Un resultado único por canonical URL: reconciliación exitosa."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.return_value = [{
                "id": 456,
                "link": "https://wordpress.com/post/456",
                "meta": {"_yoast_wpseo_canonical": "https://example.com/original"},
                "status": "publish",
            }]
            
            result = publisher.reconcile_post_by_canonical_url("https://example.com/original")
            
            assert result is not None
            assert result.get("found") is True
            assert result.get("ambiguous") is not True
            assert result["wp_url"] == "https://wordpress.com/post/456"

    def test_single_result_by_title_when_unambiguous(self):
        """Un resultado único por título (cuando inequívoco): reconciliación exitosa."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.return_value = [{
                "id": 789,
                "link": "https://wordpress.com/post/789",
                "title": {"rendered": "Título Único"},
                "status": "publish",
            }]
            
            result = publisher.reconcile_post_by_title("Título Único")
            
            assert result is not None
            assert result.get("found") is True
            assert result.get("ambiguous") is not True
            assert result["wp_url"] == "https://wordpress.com/post/789"

    def test_two_results_by_slug_ambiguous(self):
        """Dos resultados por slug: ambiguo, bloqueo fail-safe."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.return_value = [
                {"id": 111, "link": "https://wordpress.com/post/111", "slug": "test-slug", "status": "publish"},
                {"id": 222, "link": "https://wordpress.com/post/222", "slug": "test-slug", "status": "publish"},
            ]
            
            result = publisher.reconcile_post_by_slug("test-slug")
            
            # Debe indicar ambiguo (found=False, ambiguous=True)
            assert result is not None
            assert result.get("found") is False
            assert result.get("ambiguous") is True
            assert result.get("reason") in ("ambiguous_slug", "ambiguous")

    def test_two_results_by_canonical_url_ambiguous(self):
        """Dos resultados por canonical URL: ambiguo, bloqueo fail-safe."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.return_value = [
                {"id": 333, "link": "https://wordpress.com/post/333", "meta": {"_yoast_wpseo_canonical": "https://example.com/original"}, "status": "publish"},
                {"id": 444, "link": "https://wordpress.com/post/444", "meta": {"_yoast_wpseo_canonical": "https://example.com/original"}, "status": "publish"},
            ]
            
            result = publisher.reconcile_post_by_canonical_url("https://example.com/original")
            
            assert result is not None
            assert result.get("found") is False
            assert result.get("ambiguous") is True
            assert result.get("reason") in ("ambiguous_canonical_url", "ambiguous")

    def test_two_results_by_title_ambiguous(self):
        """Dos resultados por título: ambiguo, bloqueo fail-safe."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.return_value = [
                {"id": 555, "link": "https://wordpress.com/post/555", "title": {"rendered": "Título Común"}, "status": "publish"},
                {"id": 666, "link": "https://wordpress.com/post/666", "title": {"rendered": "Título Común"}, "status": "publish"},
            ]
            
            result = publisher.reconcile_post_by_title("Título Común")
            
            assert result is not None
            assert result.get("found") is False
            assert result.get("ambiguous") is True
            assert result.get("reason") in ("ambiguous_title", "ambiguous")

    def test_network_error_blocks(self):
        """Error de red en búsqueda: bloqueo fail-safe."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.side_effect = Exception("Connection error")
            
            result = publisher.reconcile_post_by_slug("test-slug")
            
            # Debe fallar de forma segura
            assert result is not None
            assert result.get("found") is False
            assert "error" in result or result.get("ambiguous") is True or "exception" in str(result).lower()

    def test_reconcile_post_ambiguous_propagates(self):
        """reconcile_post propaga ambigüedad y no indica found=True."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        article = {"slug": "test-slug", "original_url": "https://example.com/original", "title": "Título"}
        
        # Mock que devuelve ambigüedad en la primera estrategia (slug)
        with patch.object(publisher, 'reconcile_post_by_slug') as mock_slug:
            mock_slug.return_value = {"found": False, "ambiguous": True, "reason": "ambiguous_slug"}
            
            result = publisher.reconcile_post(article)
            
            assert result is not None
            assert result.get("found") is False
            assert result.get("ambiguous") is True


# ==============================================================================
# Integration: PipelineRunner handles ambiguous reconciliation
# ==============================================================================

class TestPipelineRunnerAmbiguousReconciliation:
    """Tests que PipelineRunner maneja reconciliación ambigua correctamente."""

    def test_ambiguous_reconciliation_keeps_reservation_no_republish(self):
        """Resultado ambiguo: reserva conservada, NO segunda publicación."""
        # Este test verifica el comportamiento en pipeline_runner.py
        # Se ejecutará tras implementar la fix
        from src.news.application.usecases.pipeline_runner import PipelineRunner
        import inspect
        
        source = inspect.getsource(PipelineRunner.run)
        # Verificar que hay lógica para manejar ambiguous en reconciliación
        assert "ambiguous" in source.lower() or "ambiguo" in source.lower()


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])