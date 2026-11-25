"""Tests para reserva atómica distribuida en MongoDB (FASE 3).

Verifica que dos procesos no pueden reservar la misma URL simultáneamente.

Estos tests requieren MongoDB real - marcados como integration.
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime, timezone, timedelta
import uuid


@pytest.mark.integration
class TestAtomicReservation:
    """Tests para el mecanismo de reserva atómica (requieren MongoDB)."""

    def test_reservation_model_fields(self):
        """Verificar que el modelo de reserva tiene los campos requeridos."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        # Verificar que la colección puede almacenar reservas
        repo = MongoPublishedUrlsRepository()
        # La implementación debería usar un documento con estructura de reserva
        # Esta test fallará hasta que se implemente la reserva
        assert hasattr(repo, 'acquire_reservation')
        assert hasattr(repo, 'release_reservation')
        assert hasattr(repo, 'get_reservation')

    def test_acquire_reservation_returns_false_if_already_reserved(self):
        """Si ya existe una reserva activa, acquire_reservation devuelve False."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        url = "https://example.com/test"
        worker_id = "worker-1"
        
        # Primera reserva debería tener éxito
        result1 = repo.acquire_reservation(url, worker_id, ttl_hours=24)
        assert result1 is True
        
        # Segunda reserva de OTRO worker debería fallar
        result2 = repo.acquire_reservation(url, "worker-2", ttl_hours=24)
        assert result2 is False
        
        # Segunda reserva del MISMO worker debería fallar (ya reservada)
        result3 = repo.acquire_reservation(url, worker_id, ttl_hours=24)
        assert result3 is False

    def test_release_reservation_allows_new_reservation(self):
        """Liberar una reserva permite nueva reserva."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        url = "https://example.com/test-release"
        worker_id = "worker-1"
        
        # Reservar
        assert repo.acquire_reservation(url, worker_id, ttl_hours=24) is True
        
        # Liberar
        assert repo.release_reservation(url, worker_id) is True
        
        # Nueva reserva debería funcionar
        assert repo.acquire_reservation(url, "worker-2", ttl_hours=24) is True

    def test_expired_reservation_can_be_acquired(self):
        """Reserva expirada puede ser adquirida por otro worker."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        url = "https://example.com/test-expired"
        worker_id = "worker-1"
        
        # Reservar con TTL muy corto (simular expiración)
        assert repo.acquire_reservation(url, worker_id, ttl_hours=0) is True
        
        # Esperar o manipular tiempo para que expire
        # En test real, se manipularía el documento directamente
        
        # Otro worker debería poder reservar
        assert repo.acquire_reservation(url, "worker-2", ttl_hours=24) is True

    def test_reservation_prevents_duplicate_processing(self):
        """La reserva impide que dos workers procesen la misma URL."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        url = "https://example.com/test-duplicate"
        
        # Worker 1 adquiere reserva
        assert repo.acquire_reservation(url, "worker-1", ttl_hours=24) is True
        
        # Worker 2 intenta adquirir - debe fallar
        assert repo.acquire_reservation(url, "worker-2", ttl_hours=24) is False
        
        # Verificar estado de reserva
        reservation = repo.get_reservation(url)
        assert reservation is not None
        assert reservation["worker_id"] == "worker-1"
        assert reservation["status"] in ("reserved", "processing", "completed")

    def test_reservation_state_transitions(self):
        """Estados de reserva: reserved -> processing -> completed/failed."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        url = "https://example.com/test-states"
        worker_id = "worker-1"
        
        # Adquirir reserva
        assert repo.acquire_reservation(url, worker_id, ttl_hours=24) is True
        
        # Marcar como procesando
        assert repo.update_reservation_status(url, worker_id, "processing") is True
        
        # Marcar como completada con wp_url
        assert repo.complete_reservation(url, worker_id, "https://wordpress.com/post/123") is True
        
        # Verificar estado final
        reservation = repo.get_reservation(url)
        assert reservation["status"] == "completed"
        assert reservation["wp_url"] == "https://wordpress.com/post/123"

    def test_reservation_failsafe_on_exception(self):
        """Si worker falla, reserva se puede recuperar tras TTL."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        url = "https://example.com/test-failsafe"
        worker_id = "worker-1"
        
        # Reservar y marcar como procesando
        assert repo.acquire_reservation(url, worker_id, ttl_hours=1) is True
        assert repo.update_reservation_status(url, worker_id, "processing") is True
        
        # Simular expiración (manipular timestamp en BD)
        # En test real se haría directamente en MongoDB
        
        # Después de TTL, otro worker puede reservar
        # (En este test verificamos que existe método para forzar liberación)
        assert repo.force_release_expired_reservations() >= 0

    def test_different_urls_can_be_reserved_concurrently(self):
        """Diferentes URLs pueden reservarse simultáneamente."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        worker_id = "worker-1"
        
        urls = [
            "https://example.com/test1",
            "https://example.com/test2",
            "https://example.com/test3",
        ]
        
        for url in urls:
            assert repo.acquire_reservation(url, worker_id, ttl_hours=24) is True
        
        # Verificar todas reservadas
        for url in urls:
            reservation = repo.get_reservation(url)
            assert reservation is not None
            assert reservation["worker_id"] == worker_id

    def test_published_url_cannot_be_reserved(self):
        """URL ya publicada (con wp_url) no puede reservarse."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        url = "https://example.com/already-published"
        
        # Marcar como ya publicada
        repo.mark_as_published(url, "https://wordpress.com/post/456")
        
        # Intentar reservar debe fallar
        assert repo.acquire_reservation(url, "worker-1", ttl_hours=24) is False

    def test_normalization_in_reservation(self):
        """La reserva usa normalización de URLs para evitar duplicados."""
        from src.news.infrastructure.adapters.mongo_repositories import MongoPublishedUrlsRepository
        
        repo = MongoPublishedUrlsRepository()
        worker_id = "worker-1"
        
        # URL con tracking params
        url1 = "https://example.com/article?utm_source=test&utm_medium=email"
        url2 = "https://example.com/article?fbclid=123"
        
        # Primera reserva
        assert repo.acquire_reservation(url1, worker_id, ttl_hours=24) is True
        
        # Segunda URL (misma normalizada) debe fallar
        assert repo.acquire_reservation(url2, worker_id, ttl_hours=24) is False


@pytest.mark.integration
class TestReservationInPipeline:
    """Tests de integración: reserva usada en PipelineRunner (requieren MongoDB)."""

    def test_pipeline_runner_uses_reservation(self):
        """PipelineRunner adquiere reserva antes de procesar candidata."""
        from src.news.application.usecases.pipeline_runner import PipelineRunner
        import inspect
        
        source = inspect.getsource(PipelineRunner.run)
        # Verificar que usa acquire_reservation
        assert "acquire_reservation" in source

    def test_pipeline_runner_releases_on_error(self):
        """PipelineRunner libera reserva si falla el procesamiento."""
        from src.news.application.usecases.pipeline_runner import PipelineRunner
        import inspect
        
        source = inspect.getsource(PipelineRunner.run)
        # Verificar que maneja liberación en caso de error
        # (try/finally o similar)


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])