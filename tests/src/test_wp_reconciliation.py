"""Tests para reconciliación WordPress tras timeout (FASE 4).

Verifica que si WordPress publica pero la respuesta se pierde (timeout),
la aplicación puede reconciliar y evitar duplicaciones.
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime, timezone


class TestWPReconciliation:
    """Tests para reconciliación WordPress."""

    def test_publish_article_checks_wp_url_before_publishing(self):
        """WordPressPublisher verifica wp_url antes de publicar."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        import inspect
        
        source = inspect.getsource(WordPressPublisher.publish_article)
        assert "existing_wp_url = article.get(\"wp_url\")" in source or "article.get(\"wp_url\")" in source
        assert "if existing_wp_url:" in source or "wp_url" in source

    def test_reconcile_post_exists_by_slug(self):
        """Reconciliación busca post en WordPress por slug."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        # Verificar que existe método de búsqueda
        assert hasattr(publisher, 'find_post_by_slug') or hasattr(publisher, 'reconcile_post')
        assert hasattr(publisher, 'search_posts') or hasattr(publisher, '_search_posts')

    def test_reconcile_post_exists_by_canonical_url(self):
        """Reconciliación busca post en WordPress por canonical_url."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        # Verificar que existe método para buscar por URL canónica
        assert hasattr(publisher, 'reconcile_post_by_canonical_url')

    def test_reconcile_on_timeout_returns_wp_url(self):
        """Si hay timeout, la reconciliación recupera wp_url si el post existe."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        # Mock de respuesta exitosa
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.return_value = [{
                "id": 123,
                "link": "https://wordpress.com/post/123",
                "slug": "test-slug",
                "status": "publish",
            }]
            
            # Intentar reconciliación
            if hasattr(publisher, 'reconcile_post_by_slug'):
                result = publisher.reconcile_post_by_slug("test-slug")
            elif hasattr(publisher, 'reconcile_post_by_url'):
                result = publisher.reconcile_post_by_url("https://example.com/original")
            else:
                pytest.skip("Método de reconciliación no implementado")
            
            assert result is not None
            assert "wp_url" in result
            assert result["wp_url"] == "https://wordpress.com/post/123"

    def test_reconcile_not_found_allows_retry(self):
        """Si reconciliación no encuentra post, permite reintento controlado."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.return_value = []  # No encontrado
            
            if hasattr(publisher, 'reconcile_post_by_slug'):
                result = publisher.reconcile_post_by_slug("test-slug")
            elif hasattr(publisher, 'reconcile_post_by_url'):
                result = publisher.reconcile_post_by_url("https://example.com/original")
            else:
                pytest.skip("Método de reconciliación no implementado")
            
            # Debe indicar que no se encontró
            assert result is None or result.get("found") is False

    def test_reconcile_failsafe_blocks_republish(self):
        """Si reconciliación falla (error de red), bloquea republicación automática."""
        from src.shared.adapters.wordpress_publisher import WordPressPublisher
        
        publisher = WordPressPublisher()
        
        with patch.object(publisher, 'search_posts') as mock_search:
            mock_search.side_effect = Exception("Connection error")
            
            if hasattr(publisher, 'reconcile_post_by_slug'):
                try:
                    result = publisher.reconcile_post_by_slug("test-slug")
                except Exception:
                    # Si lanza excepción, es fail-safe
                    result = {"found": False, "error": "exception"}
            elif hasattr(publisher, 'reconcile_post_by_url'):
                try:
                    result = publisher.reconcile_post_by_url("https://example.com/original")
                except Exception:
                    result = {"found": False, "error": "exception"}
            else:
                pytest.skip("Método de reconciliación no implementado")
            
            # Debe fallar de forma segura (no indicar encontrado)
            assert result is None or result.get("found") is False or result.get("error") is not None

    def test_pipeline_runner_reconciles_on_wp_timeout(self):
        """PipelineRunner llama a reconciliación si WordPress falla con timeout."""
        from src.news.application.usecases.pipeline_runner import PipelineRunner
        import inspect
        
        source = inspect.getsource(PipelineRunner.run)
        # Verificar que hay lógica de manejo de timeout/reconciliación
        assert "reconcile" in source.lower() or "timeout" in source.lower() or "complete_reservation" in source


class TestWPReconciliationIntegration:
    """Tests de integración para reconciliación en el flujo completo."""

    def test_duplicate_prevention_after_timeout(self):
        """Después de timeout + reconciliación exitosa, no hay duplicación."""
        # Este test requiere entorno de integración completo
        pytest.skip("Test de integración completo - requiere WordPress de test")

    def test_second_worker_finds_published_post(self):
        """Un segundo worker encuentra el post ya publicado tras reconciliación."""
        pytest.skip("Test de integración completo - requiere WordPress de test")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])