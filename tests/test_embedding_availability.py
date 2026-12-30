"""Tests for embedding provider availability and discovery diagnostics."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from typing import Any

import pytest

from support_agent.rag import embedding_lab
from support_agent.rag.embedding_lab import (
    discover_gemini_models,
    discover_models,
)


class _FakeResponse:
    def __init__(self, payload: Any) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


def _http_error(code: int, message: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://generativelanguage.googleapis.com/v1beta/models",
        code,
        "error",
        {},
        io.BytesIO(json.dumps({"error": {"message": message}}).encode("utf-8")),
    )


@pytest.fixture(autouse=True)
def _clean_discovery_state(monkeypatch: pytest.MonkeyPatch):
    for name in (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "ALLOW_LIVE_PROVIDER_CALLS",
        "OLLAMA_BASE_URL",
        "OLLAMA_HOST",
    ):
        monkeypatch.delenv(name, raising=False)
    embedding_lab.clear_discovery_cache()
    yield
    embedding_lab.clear_discovery_cache()


def test_gemini_missing_credentials_is_a_distinct_state(monkeypatch) -> None:
    payload = discover_gemini_models()
    assert payload["configured"] is False
    assert payload["error_code"] == "credentials_missing"
    assert payload["auth_failed"] is False
    assert payload["available"] is False
    assert "credentials are not configured" in payload["reason"]
    assert "Google AI Studio" in payload["setup"]
    assert "GEMINI_API_KEY" not in json.dumps(payload)


def test_gemini_authentication_failure_is_distinguished_from_unavailable(
    monkeypatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-invalid-credential")
    monkeypatch.setenv("ALLOW_LIVE_PROVIDER_CALLS", "1")

    def fake_urlopen(request: Any, timeout: float | None = None):
        del request, timeout
        raise _http_error(401, "API key not valid. Please pass a valid API key.")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    payload = discover_gemini_models()
    assert payload["configured"] is True
    assert payload["reachable"] is False
    assert payload["auth_failed"] is True
    assert payload["error_code"] == "authentication_failed"
    assert payload["available"] is False
    assert "authentication failed" in payload["reason"].lower()
    assert "HTTP 401" in payload["reason"]
    assert "Google AI Studio" in payload["setup"]
    assert "test-invalid-credential" not in json.dumps(payload)


def test_gemini_live_calls_disabled_reports_models_as_unavailable(
    monkeypatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    def fake_urlopen(request: Any, timeout: float | None = None):
        del request, timeout
        return _FakeResponse(
            {
                "models": [
                    {
                        "name": "models/gemini-embedding-001",
                        "displayName": "Gemini Embedding",
                        "supportedGenerationMethods": ["embedContent"],
                    }
                ]
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    payload = discover_gemini_models()
    assert payload["reachable"] is True
    assert payload["live_allowed"] is False
    assert payload["error_code"] == "live_calls_disabled"
    assert payload["available"] is False
    assert payload["models"][0]["available"] is False
    assert "disabled" in payload["models"][0]["reason"].lower()


def test_gemini_and_ollama_discovery_report_genuinely_available_models(
    monkeypatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ALLOW_LIVE_PROVIDER_CALLS", "1")

    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if "generativelanguage.googleapis.com" in url:
            return _FakeResponse(
                {
                    "models": [
                        {
                            "name": "models/gemini-embedding-001",
                            "displayName": "Gemini Embedding",
                            "supportedGenerationMethods": ["embedContent"],
                        }
                    ]
                }
            )
        if url.endswith("/api/tags"):
            return _FakeResponse(
                {
                    "models": [
                        {
                            "name": "nomic-embed-text:latest",
                            "size": 123,
                            "details": {"family": "nomic-bert"},
                        }
                    ]
                }
            )
        if url.endswith("/api/show"):
            return _FakeResponse(
                {
                    "capabilities": ["embedding"],
                    "model_info": {"nomic-bert.embedding_length": 8},
                }
            )
        if url.endswith("/api/embed"):
            return _FakeResponse({"embeddings": [[0.1] * 8]})
        raise OSError(f"unexpected url: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    def fake_generate(
        provider: str,
        model: str,
        texts: list[str],
        *,
        dimensions: int | None = None,
    ) -> dict[str, Any]:
        del provider, model, texts, dimensions
        return {"dimensions": 8, "vectors": [[0.1] * 8]}

    monkeypatch.setattr(
        "support_agent.rag.embedding_lab.generate_embeddings", fake_generate
    )
    payload = discover_models(use_cache=False, timeout=0.2)
    providers = {item["provider"]: item for item in payload["providers"]}
    assert providers["gemini"]["available"] is True
    assert providers["gemini"]["error_code"] == ""
    gemini = [m for m in payload["models"] if m["provider"] == "gemini"]
    assert len(gemini) == 1
    assert gemini[0]["model"] == "gemini-embedding-001"
    assert gemini[0]["available"] is True
    assert gemini[0]["dimensions_verified"] is True

    assert providers["ollama"]["available"] is True
    assert providers["ollama"]["error_code"] == ""
    ollama = [m for m in payload["models"] if m["provider"] == "ollama"]
    assert len(ollama) == 1
    assert ollama[0]["model"] == "nomic-embed-text:latest"
    assert ollama[0]["available"] is True
    assert ollama[0]["dimensions"] == 8

    fake = [m for m in payload["models"] if m["provider"] == "fake"]
    assert len(fake) == 1
    assert fake[0]["offline_probe"] is True
    assert "Offline Test Embedding (Non-semantic)" == fake[0]["display_name"]
