"""Deterministic tests for the Gemini embedding provider paths."""

from __future__ import annotations

import math
import os
from typing import Any

import pytest

from support_agent.rag.embedding_lab import generate_embeddings
from support_agent.rag.embeddings import (
    ConfigurationError,
    EmbeddingError,
    _GeminiEmbeddingProvider,
    build_embedding_provider,
    gemini_uses_prompt_tasks,
    prepare_gemini_document_text,
    prepare_gemini_query_text,
)
from support_agent.rag.settings import RagSettings


class _Embedding:
    def __init__(self, values: list[Any]):
        self.values = values


class _Response:
    def __init__(self, embeddings: list[_Embedding]):
        self.embeddings = embeddings


class _Models:
    def __init__(self, calls: list[dict[str, Any]], values: list[list[Any]]):
        self.calls = calls
        self.values = values

    def embed_content(
        self, *, model: str, contents: list[str], config: Any
    ) -> _Response:
        self.calls.append(
            {"model": model, "contents": list(contents), "config": config}
        )
        return _Response(
            [_Embedding(vector) for vector in self.values[: len(contents)]]
        )


class _Client:
    def __init__(self, calls: list[dict[str, Any]], values: list[list[Any]]):
        self.models = _Models(calls, values)


def _provider(
    monkeypatch: pytest.MonkeyPatch,
    model: str,
    values: list[list[Any]],
    dimensions: int = 8,
) -> tuple[_GeminiEmbeddingProvider, list[dict[str, Any]]]:
    provider = _GeminiEmbeddingProvider(model, dimensions, "test-key")
    calls: list[dict[str, Any]] = []
    client = _Client(calls, values)
    monkeypatch.setattr(provider, "_client_or_create", lambda: client)
    return provider, calls


def test_gemini_model_task_style_is_model_specific() -> None:
    assert gemini_uses_prompt_tasks("gemini-embedding-2") is True
    assert gemini_uses_prompt_tasks("gemini-embedding-2-preview") is True
    assert gemini_uses_prompt_tasks("gemini-embedding-001") is False
    assert prepare_gemini_document_text("hello", "Guide") == (
        "title: Guide | text: hello"
    )
    assert prepare_gemini_document_text("hello") == "title: none | text: hello"
    assert prepare_gemini_query_text("reset vpn") == (
        "task: search result | query: reset vpn"
    )


def _texts(call: dict[str, Any]) -> list[str]:
    return [
        str(item["parts"][0]["text"]) if isinstance(item, dict) else str(item)
        for item in call["contents"]
    ]


def test_gemini_embedding_two_uses_prompt_tasks_not_task_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider, calls = _provider(
        monkeypatch,
        "gemini-embedding-2",
        [[0.1] * 8, [-0.2] * 8],
    )

    documents = provider.embed_documents(["first chunk", "second chunk"])
    query = provider.embed_query("reset vpn")

    assert len(documents) == 2
    assert len(query) == 8
    document_call, query_call = calls
    assert document_call["model"] == "gemini-embedding-2"
    assert _texts(document_call) == [
        "title: none | text: first chunk",
        "title: none | text: second chunk",
    ]
    assert document_call["config"].task_type is None
    assert document_call["config"].output_dimensionality == 8
    assert _texts(query_call) == ["task: search result | query: reset vpn"]
    assert query_call["config"].task_type is None
    assert query_call["config"].output_dimensionality == 8


def test_gemini_embedding_one_uses_retrieval_task_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider, calls = _provider(
        monkeypatch,
        "gemini-embedding-001",
        [[0.5] * 8],
    )

    provider.embed_documents(["first chunk"])
    provider.embed_query("reset vpn")

    document_call, query_call = calls
    assert _texts(document_call) == ["first chunk"]
    assert document_call["config"].task_type == "RETRIEVAL_DOCUMENT"
    assert _texts(query_call) == ["reset vpn"]
    assert query_call["config"].task_type == "RETRIEVAL_QUERY"


def test_gemini_rejects_malformed_or_inconsistent_vectors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider, _calls = _provider(
        monkeypatch, "gemini-embedding-2", [[0.1] * 8]
    )
    with pytest.raises(EmbeddingError, match="malformed embeddings response"):
        provider.embed_documents(["one", "two"])

    provider, _calls = _provider(
        monkeypatch, "gemini-embedding-2", [[0.1] * 4]
    )
    with pytest.raises(EmbeddingError, match="expected 8"):
        provider.embed_documents(["one"])

    provider, _calls = _provider(
        monkeypatch, "gemini-embedding-2", [[float("nan")] * 8]
    )
    with pytest.raises(EmbeddingError, match="non-finite"):
        provider.embed_documents(["one"])

    provider, _calls = _provider(
        monkeypatch, "gemini-embedding-2", [["not-a-number"] * 8]
    )
    with pytest.raises(EmbeddingError, match="malformed embedding values"):
        provider.embed_documents(["one"])


def test_gemini_errors_are_mapped_without_request_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _GeminiEmbeddingProvider("gemini-embedding-2", 8, "test-key")

    class _FailingModels:
        def embed_content(self, **_kwargs: Any) -> Any:
            raise RuntimeError("429 RESOURCE_EXHAUSTED secret-request-detail")

    class _FailingClient:
        models = _FailingModels()

    monkeypatch.setattr(provider, "_client_or_create", lambda: _FailingClient())
    with pytest.raises(EmbeddingError, match="quota or rate limit") as caught:
        provider.embed_documents(["one"])
    assert "secret-request-detail" not in str(caught.value)

    class _DeniedModels:
        def embed_content(self, **_kwargs: Any) -> Any:
            raise RuntimeError("403 PERMISSION_DENIED")

    class _DeniedClient:
        models = _DeniedModels()

    monkeypatch.setattr(provider, "_client_or_create", lambda: _DeniedClient())
    with pytest.raises(EmbeddingError, match="rejected the configured credentials"):
        provider.embed_documents(["one"])


def test_build_embedding_provider_never_falls_back_to_fake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    settings = RagSettings(
        embedding_provider="gemini",
        embedding_model="gemini-embedding-2",
        embedding_dim=768,
        allow_live_calls=True,
    )
    with pytest.raises(ConfigurationError, match="GEMINI_API_KEY"):
        build_embedding_provider(settings)

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    provider = build_embedding_provider(settings)
    assert type(provider).__name__ == "BudgetedEmbeddingProvider"
    assert type(provider.provider).__name__ == "_GeminiEmbeddingProvider"
    assert provider.model == "gemini-embedding-2"
    assert provider.dimensions == 768

    legacy = build_embedding_provider(
        settings.with_overrides(embedding_model="gemini-embedding-001")
    )
    assert type(legacy.provider).__name__ == "_LangChainEmbeddingAdapter"


@pytest.mark.integration
def test_real_gemini_embedding_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Optional live test; requires RUN_LIVE_TESTS=1 and Gemini credentials."""

    if os.getenv("RUN_LIVE_TESTS") != "1":
        pytest.skip("Set RUN_LIVE_TESTS=1 to run live Gemini integration tests.")
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        pytest.skip("Gemini credentials are not configured.")
    monkeypatch.setenv("ALLOW_LIVE_PROVIDER_CALLS", "1")
    result = generate_embeddings(
        "gemini",
        "gemini-embedding-2",
        ["NEXUS real Gemini integration probe"],
        dimensions=768,
    )
    assert result["provider"] == "gemini"
    assert result["model"] == "gemini-embedding-2"
    assert result["dimensions"] == 768
    assert len(result["vectors"][0]) == 768
    assert all(math.isfinite(value) for value in result["vectors"][0])
