"""Tests para la integración de política editorial en SoftVerifyUseCase (FASE 2).

Verifica que SoftVerify no puede evadir la política editorial.
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime, timezone


class TestSoftVerifyEditorialPolicy:
    """Tests para que SoftVerify aplique la política editorial."""

    def _make_soft_verify_use_case(self, candidates):
        """Crea un SoftVerifyUseCase con candidatos mockeados."""
        from src.news.application.usecases.soft_verify import SoftVerifyUseCase
        from src.news.domain.ports import VerifiedNewsRepository, PublishedUrlsRepository, ContentExtractor
        from typing import Callable, Optional, Tuple

        verified_repo = Mock(spec=VerifiedNewsRepository)
        published_urls_repo = Mock(spec=PublishedUrlsRepository)
        content_extractor = Mock(spec=ContentExtractor)
        content_extractor.extract = Mock(return_value=("Valid content " * 100, "jina", "Title"))
        cache_loader = Mock(spec=Callable[..., Tuple[Optional[str], str]])
        cache_loader.return_value = ("Cached content", "cache")
        cache_clearer = Mock(spec=Callable[..., int])

        # Mock _load_verified_all
        def mock_load_verified_all(repo):
            return candidates

        verified_repo.get_all_for_soft_verify = Mock(return_value=candidates)
        published_urls_repo.get_urls = Mock(return_value=set())
        published_urls_repo.save_urls = Mock(return_value=True)

        return SoftVerifyUseCase(
            verified_repo=verified_repo,
            published_urls_repo=published_urls_repo,
            content_extractor=content_extractor,
            cache_loader=cache_loader,
            cache_clearer=cache_clearer,
        )

    def test_soft_verify_rejects_promocional_candidate(self):
        """SoftVerify rechaza candidato con editorial_decision='descartar' (PROMOCIONAL)."""
        candidates = [{
            "url": "https://example.com/shelly",
            "title": "Shelly presenta nueva gama",
            "desc": "Compra ahora con descuento",
            "score": 15,
            "tema": "Technology",
            "publishedAt": datetime.now(timezone.utc).isoformat(),
            "editorial_decision": "descartar",
            "commercial_nature": "PROMOCIONAL",
        }]

        use_case = self._make_soft_verify_use_case(candidates)
        
        with patch("src.news.application.usecases.soft_verify._save_verified_news") as mock_save:
            mock_save.return_value = True
            with patch("src.news.application.usecases.soft_verify._add_to_published_urls") as mock_add:
                mock_add.return_value = True
                result = use_case.execute()

        # No debe seleccionar la candidata promocional
        assert result["status"] == "error"
        assert "ninguna" in result["message"].lower() or "rechaz" in result["message"].lower()
        assert not mock_save.called

    def test_soft_verify_rejects_none_editorial_decision(self):
        """SoftVerify rechaza candidato con editorial_decision=None."""
        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news",
            "desc": "Description",
            "score": 10,
            "tema": "News",
            "publishedAt": datetime.now(timezone.utc).isoformat(),
            "editorial_decision": None,
        }]

        use_case = self._make_soft_verify_use_case(candidates)
        
        with patch("src.news.application.usecases.soft_verify._save_verified_news") as mock_save:
            mock_save.return_value = True
            with patch("src.news.application.usecases.soft_verify._add_to_published_urls") as mock_add:
                mock_add.return_value = True
                result = use_case.execute()

        assert result["status"] == "error"
        assert not mock_save.called

    def test_soft_verify_rejects_absent_editorial_decision(self):
        """SoftVerify rechaza candidato sin campo editorial_decision."""
        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news",
            "desc": "Description",
            "score": 10,
            "tema": "News",
            "publishedAt": datetime.now(timezone.utc).isoformat(),
            # editorial_decision AUSENTE
        }]

        use_case = self._make_soft_verify_use_case(candidates)
        
        with patch("src.news.application.usecases.soft_verify._save_verified_news") as mock_save:
            mock_save.return_value = True
            with patch("src.news.application.usecases.soft_verify._add_to_published_urls") as mock_add:
                mock_add.return_value = True
                result = use_case.execute()

        assert result["status"] == "error"
        assert not mock_save.called

    def test_soft_verify_rejects_empty_editorial_decision(self):
        """SoftVerify rechaza candidato con editorial_decision=''."""
        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news",
            "desc": "Description",
            "score": 10,
            "tema": "News",
            "publishedAt": datetime.now(timezone.utc).isoformat(),
            "editorial_decision": "",
        }]

        use_case = self._make_soft_verify_use_case(candidates)
        
        with patch("src.news.application.usecases.soft_verify._save_verified_news") as mock_save:
            mock_save.return_value = True
            with patch("src.news.application.usecases.soft_verify._add_to_published_urls") as mock_add:
                mock_add.return_value = True
                result = use_case.execute()

        assert result["status"] == "error"
        assert not mock_save.called

    def test_soft_verify_rejects_unknown_editorial_decision(self):
        """SoftVerify rechaza candidato con editorial_decision desconocido."""
        candidates = [{
            "url": "https://example.com/news1",
            "title": "Some news",
            "desc": "Description",
            "score": 10,
            "tema": "News",
            "publishedAt": datetime.now(timezone.utc).isoformat(),
            "editorial_decision": "unknown_value",
        }]

        use_case = self._make_soft_verify_use_case(candidates)
        
        with patch("src.news.application.usecases.soft_verify._save_verified_news") as mock_save:
            mock_save.return_value = True
            with patch("src.news.application.usecases.soft_verify._add_to_published_urls") as mock_add:
                mock_add.return_value = True
                result = use_case.execute()

        assert result["status"] == "error"
        assert not mock_save.called

    def test_soft_verify_accepts_admitir_candidate(self):
        """SoftVerify ACEPTA candidato con editorial_decision='admitir'."""
        candidates = [{
            "url": "https://example.com/news1",
            "title": "War escalates in region",
            "desc": "Major conflict with casualties reported",
            "score": 20,
            "tema": "Geopolitics",
            "publishedAt": datetime.now(timezone.utc).isoformat(),
            "editorial_decision": "admitir",
        }]

        use_case = self._make_soft_verify_use_case(candidates)
        
        with patch("src.news.application.usecases.soft_verify._save_verified_news") as mock_save:
            mock_save.return_value = True
            with patch("src.news.application.usecases.soft_verify._add_to_published_urls") as mock_add:
                mock_add.return_value = True
                # Mock content extractor to return valid content
                use_case._content_extractor.extract = Mock(return_value=("Valid content " * 100, "jina", "Title"))
                result = use_case.execute()

        # Debe seleccionar la candidata admitida
        assert result["status"] == "success"
        assert mock_save.called

    def test_soft_verify_accepts_fallback_candidate(self):
        """SoftVerify ACEPTA candidato con editorial_decision='fallback'."""
        candidates = [{
            "url": "https://example.com/news1",
            "title": "Court rules on case",
            "desc": "Supreme court decision affects millions",
            "score": 15,
            "tema": "Law",
            "publishedAt": datetime.now(timezone.utc).isoformat(),
            "editorial_decision": "fallback",
        }]

        use_case = self._make_soft_verify_use_case(candidates)
        
        with patch("src.news.application.usecases.soft_verify._save_verified_news") as mock_save:
            mock_save.return_value = True
            with patch("src.news.application.usecases.soft_verify._add_to_published_urls") as mock_add:
                mock_add.return_value = True
                use_case._content_extractor.extract = Mock(return_value=("Valid content " * 100, "jina", "Title"))
                result = use_case.execute()

        assert result["status"] == "success"
        assert mock_save.called

    def test_soft_verify_shelly_rejected(self):
        """Regresión: Shelly rechazada por SoftVerify."""
        candidates = [{
            "url": "https://example.com/shelly",
            "title": "Shelly presenta nueva gama de dispositivos",
            "desc": "La compañía lanza enchufes con descuento exclusivo",
            "score": 15,
            "tema": "Technology",
            "publishedAt": datetime.now(timezone.utc).isoformat(),
            "editorial_decision": "descartar",
            "commercial_nature": "PROMOCIONAL",
        }]

        use_case = self._make_soft_verify_use_case(candidates)
        
        with patch("src.news.application.usecases.soft_verify._save_verified_news") as mock_save:
            mock_save.return_value = True
            with patch("src.news.application.usecases.soft_verify._add_to_published_urls") as mock_add:
                mock_add.return_value = True
                result = use_case.execute()

        assert result["status"] == "error"
        assert not mock_save.called


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])