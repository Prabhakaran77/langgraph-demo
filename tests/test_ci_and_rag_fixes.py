"""Regression tests for lazy startup and genuine RAG chunking/reranking."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List, Sequence

import pytest

from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.chunking import ChunkingError, chunk_document
from support_agent.rag.models import (
    DocumentSpec,
    LoadedDocument,
    RetrievalHit,
    TextBlock,
)
from support_agent.rag.reranking import (
    CrossEncoderReranker,
    LexicalCrossEncoderReranker,
    RerankingRetriever,
    build_reranker,
)
from support_agent.rag.retrieval import InMemoryRetriever
from support_agent.rag.settings import RagSettings

ROOT = Path(__file__).resolve().parents[1]
ACCESS = RetrievalAccess(
    tenant_id="demo", principal_id="test:employee", acl_tags=("employee",)
)


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for name in (
        "ALLOW_LIVE_PROVIDER_CALLS",
        "DATABASE_URL",
        "EMBEDDING_PROVIDER",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENAI_API_KEY",
        "NEXUS_ITERATIVE_RAG",
        "NEXUS_OKF_BUNDLE",
        "NEXUS_RAG_CACHE",
        "RETRIEVAL_BACKEND",
    ):
        env.pop(name, None)
    env["PYTHONPATH"] = str(ROOT)
    return env


def _run_python(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        cwd=str(ROOT),
        env=_clean_env(),
        text=True,
        capture_output=True,
        check=False,
    )


# ---------------------------------------------------------------------------
# tech_support_agent lazy initialization
# ---------------------------------------------------------------------------


def test_tech_support_agent_imports_and_selects_tools_without_api_keys() -> None:
    completed = _run_python(
        """
        import os
        import dotenv
        dotenv.load_dotenv = lambda *args, **kwargs: False
        for name in (
            "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY",
            "EMBEDDING_PROVIDER", "ALLOW_LIVE_PROVIDER_CALLS", "DATABASE_URL",
        ):
            os.environ.pop(name, None)

        import tech_support_agent as app
        from support_agent.agent_config import default_profile

        assert "llm" not in vars(app)
        assert "agent" not in vars(app)
        assert "vectorstore" not in vars(app)

        tools = app._profile_tools(default_profile())
        names = {tool.name for tool in tools}
        assert "search_vpn_knowledge_base" in names
        assert "create_support_ticket" in names
        assert "vectorstore" not in vars(app)

        try:
            _ = app.llm
        except Exception as exc:
            assert type(exc).__name__ in {"ValidationError", "RuntimeError"}
        else:
            raise AssertionError("missing key must not create a live LLM")
        print("ok")
        """
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "ok"


def test_tech_support_agent_lazy_exports_are_cached_and_backwards_compatible() -> None:
    completed = _run_python(
        """
        import os
        import dotenv
        dotenv.load_dotenv = lambda *args, **kwargs: False
        for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            os.environ.pop(name, None)
        os.environ["GEMINI_API_KEY"] = "unit-test-key"

        import langchain_google_genai
        import tech_support_agent as app

        created = []
        class FakeChat:
            def __init__(self, **kwargs):
                created.append(kwargs)

        langchain_google_genai.ChatGoogleGenerativeAI = FakeChat
        assert "llm" not in vars(app)
        first = app.llm
        second = app.llm
        assert first is second
        assert len(created) == 1
        assert created[0]["api_key"] == "unit-test-key"
        assert "llm" in vars(app)
        print("ok")
        """
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "ok"


# ---------------------------------------------------------------------------
# Semantic chunking uses the real embedding provider
# ---------------------------------------------------------------------------


class _RecordingEmbeddingProvider:
    provider = "unit-embed"
    model = "unit-semantic-v1"

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors
        self.calls: List[List[str]] = []

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        self.calls.append(list(texts))
        return [self.vectors[text] for text in texts]


class _FailingEmbeddingProvider:
    provider = "broken"
    model = "broken-model"

    def __init__(self, error: Exception) -> None:
        self.error = error

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        raise self.error


def _semantic_document() -> LoadedDocument:
    return LoadedDocument(
        spec=DocumentSpec(
            id="doc-semantic",
            title="Semantic test",
            source="semantic.md",
            source_type="markdown",
            version="1.0",
        ),
        blocks=(
            TextBlock(
                text=(
                    "VPN install steps. VPN setup details. "
                    "Cafeteria menu. Parking rules."
                )
            ),
        ),
        checksum="0" * 64,
    )


def test_semantic_chunking_uses_the_injected_embedding_provider() -> None:
    vectors = {
        "VPN install steps.": [1.0, 0.0],
        "VPN setup details.": [0.99, 0.01],
        "Cafeteria menu.": [0.0, 1.0],
        "Parking rules.": [0.01, 0.99],
    }
    provider = _RecordingEmbeddingProvider(vectors)

    chunks = chunk_document(
        _semantic_document(),
        strategy="semantic",
        chunk_size=500,
        chunk_overlap=0,
        embedder=provider,
    )

    assert provider.calls == [
        [
            "VPN install steps.",
            "VPN setup details.",
            "Cafeteria menu.",
            "Parking rules.",
        ]
    ]
    assert [chunk.content for chunk in chunks] == [
        "VPN install steps. VPN setup details.",
        "Cafeteria menu. Parking rules.",
    ]
    for chunk in chunks:
        metadata = chunk.metadata
        assert metadata["semantic_embedding_provider"] == "unit-embed"
        assert metadata["semantic_embedding_model"] == "unit-semantic-v1"
        assert metadata["semantic_fallback_used"] is False
        assert metadata["semantic_fallback_reason"] == ""
        assert metadata["semantic_similarity_floor"] == 0.12


def test_semantic_chunking_accepts_configured_fake_provider_via_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "fake")

    chunks = chunk_document(
        _semantic_document(),
        strategy="semantic_embedding",
        chunk_size=500,
    )

    assert chunks
    assert all(
        chunk.metadata["semantic_fallback_used"] is False for chunk in chunks
    )
    assert all(
        chunk.metadata["semantic_embedding_model"] == "fake-hash-v1"
        for chunk in chunks
    )


def test_semantic_chunking_accepts_explicit_settings_provider() -> None:
    chunks = chunk_document(
        _semantic_document(),
        strategy="semantic",
        chunk_size=500,
        settings=RagSettings(
            embedding_provider="fake", embedding_dim=16
        ),
    )

    assert chunks
    assert all(
        chunk.metadata["semantic_fallback_used"] is False for chunk in chunks
    )


def test_semantic_chunking_fails_closed_when_injected_provider_fails() -> None:
    provider = _FailingEmbeddingProvider(
        RuntimeError("provider failure with secret-token-value")
    )

    with pytest.raises(
        ChunkingError, match="embedding provider failed \\(RuntimeError\\)"
    ) as exc_info:
        chunk_document(
            _semantic_document(),
            strategy="semantic",
            chunk_size=500,
            embedder=provider,
        )

    assert "secret-token-value" not in str(exc_info.value)


def test_semantic_chunking_rejects_bad_provider_vectors() -> None:
    with pytest.raises(ChunkingError, match="unexpected number of vectors"):
        chunk_document(
            _semantic_document(),
            strategy="semantic",
            chunk_size=500,
            embedder=SimpleNamespace(
                provider="bad",
                model="bad-model",
                embed_documents=lambda texts: [[1.0, 0.0]],
            ),
        )

    with pytest.raises(ChunkingError, match="invalid vectors"):
        chunk_document(
            _semantic_document(),
            strategy="semantic",
            chunk_size=500,
            embedder=SimpleNamespace(
                provider="bad",
                model="bad-model",
                embed_documents=lambda texts: [
                    [float("nan"), 0.0] for _ in texts
                ],
            ),
        )

    with pytest.raises(ChunkingError, match="requires an embedding provider"):
        chunk_document(
            _semantic_document(),
            strategy="semantic",
            chunk_size=500,
            embedder=object(),
        )


def test_semantic_chunking_explicit_settings_failure_does_not_use_fake_fallback() -> None:
    with pytest.raises(ChunkingError, match="embedding provider is unavailable"):
        chunk_document(
            _semantic_document(),
            strategy="semantic",
            chunk_size=500,
            settings=RagSettings(
                embedding_provider="gemini",
                allow_live_calls=False,
            ),
        )


def test_semantic_chunking_default_without_provider_is_labeled_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "EMBEDDING_PROVIDER",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENAI_API_KEY",
        "ALLOW_LIVE_PROVIDER_CALLS",
    ):
        monkeypatch.delenv(name, raising=False)

    chunks = chunk_document(
        _semantic_document(), strategy="semantic", chunk_size=500
    )

    assert chunks
    for chunk in chunks:
        assert chunk.metadata["semantic_fallback_used"] is True
        assert "offline" in chunk.metadata["semantic_fallback_reason"]
        assert chunk.metadata["semantic_embedding_model"] == "fake-hash-v1"


# ---------------------------------------------------------------------------
# Genuine cross-encoder reranker and explicit fallback metadata
# ---------------------------------------------------------------------------


def _hit(
    chunk_id: str,
    content: str,
    *,
    score: float = 0.5,
    tags: tuple[str, ...] = ("employee",),
) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=f"doc-{chunk_id}",
        title="VPN Guide",
        version="1.0",
        content=content,
        document_access=DocumentAccess(tenant_id="demo", acl_tags=tags),
        page=1,
        section="Setup",
        score=score,
        metadata={"source": f"{chunk_id}.md"},
        backend="memory",
    )


class _ArrayLike:
    def __init__(self, values: Sequence[float]) -> None:
        self.values = list(values)

    def tolist(self) -> List[float]:
        return list(self.values)


def test_cross_encoder_builds_and_uses_default_sentence_transformers_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: List[str] = []
    predicted: List[List[tuple[str, str]]] = []

    class FakeCrossEncoder:
        def __init__(self, model_name: str) -> None:
            self.model_name = model_name
            created.append(model_name)

        def predict(self, pairs: Sequence[tuple[str, str]]) -> Any:
            predicted.append(list(pairs))
            return _ArrayLike(
                [0.95 if "second" in passage else 0.1 for _q, passage in pairs]
            )

    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(CrossEncoder=FakeCrossEncoder),
    )
    monkeypatch.setenv("RERANK_CROSS_ENCODER_MODEL", "unit/cross-encoder")

    reranker = build_reranker(RagSettings(rerank_strategy="cross_encoder"))
    assert isinstance(reranker, CrossEncoderReranker)
    assert reranker.proxy is False
    hits = [
        _hit("chk_first", "first passage", score=0.9),
        _hit("chk_second", "second passage", score=0.2),
    ]
    ranked = reranker.rerank("second passage", hits, access=ACCESS, top_n=2)

    assert created == ["unit/cross-encoder"]
    assert predicted == [
        [
            ("second passage", "first passage"),
            ("second passage", "second passage"),
        ]
    ]
    assert [hit.chunk_id for hit in ranked] == ["chk_second", "chk_first"]
    assert [hit.score for hit in ranked] == [0.95, 0.1]
    assert reranker.last_fallback_used is False
    assert reranker.model_name == "unit/cross-encoder"

    retriever = RerankingRetriever(
        InMemoryRetriever(hits),
        build_reranker(RagSettings(rerank_strategy="cross_encoder")),
        retrieval_top_k=2,
        rerank_top_n=2,
        strategy="cross_encoder",
    )
    result = retriever.search("second passage", access=ACCESS, k=2)
    assert result.rerank is not None
    assert result.rerank["strategy"] == "cross_encoder"
    assert result.rerank["reranker"] == "cross_encoder"
    assert result.rerank["model"] == "unit/cross-encoder"
    assert result.rerank["model_name"] == "unit/cross-encoder"
    assert result.rerank["fallback_used"] is False
    assert result.rerank["fallback_reason"] == ""
    assert result.rerank["fallback_reranker"] == ""
    assert result.rerank["proxy"] is False
    assert [hit.chunk_id for hit in result.hits] == [
        "chk_second",
        "chk_first",
    ]


def test_cross_encoder_lexical_fallback_is_explicit_in_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    hits = [
        _hit("chk_unrelated", "Cafeteria menu", score=0.9),
        _hit("chk_relevant", "Reset the vpn password", score=0.2),
    ]

    reranker = build_reranker(RagSettings(rerank_strategy="cross_encoder"))
    assert isinstance(reranker, LexicalCrossEncoderReranker)
    assert reranker.proxy is True
    assert "No neural cross-encoder" in reranker.proxy_reason

    retriever = RerankingRetriever(
        InMemoryRetriever(hits),
        reranker,
        retrieval_top_k=2,
        rerank_top_n=1,
        strategy="cross_encoder",
    )
    result = retriever.search("reset vpn password", access=ACCESS, k=1)

    assert result.hits[0].chunk_id == "chk_relevant"
    assert result.rerank is not None
    assert result.rerank["strategy"] == "cross_encoder"
    assert result.rerank["model"] == "lexical-overlap-v1"
    assert result.rerank["fallback_used"] is True
    assert result.rerank["proxy"] is True
    assert result.rerank["fallback_reranker"] == "lexical_proxy"
    assert "No neural cross-encoder" in result.rerank["fallback_reason"]


def test_cross_encoder_model_load_failure_falls_back_with_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenCrossEncoder:
        def __init__(self, model_name: str) -> None:
            raise RuntimeError(f"cannot load {model_name}")

    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(CrossEncoder=BrokenCrossEncoder),
    )
    hits = [
        _hit("chk_unrelated", "Cafeteria menu", score=0.9),
        _hit("chk_relevant", "Reset the vpn password", score=0.2),
    ]
    reranker = build_reranker(RagSettings(rerank_strategy="cross_encoder"))
    assert isinstance(reranker, CrossEncoderReranker)

    retriever = RerankingRetriever(
        InMemoryRetriever(hits),
        reranker,
        retrieval_top_k=2,
        rerank_top_n=1,
        strategy="cross_encoder",
    )
    result = retriever.search("reset vpn password", access=ACCESS, k=1)

    assert result.hits[0].chunk_id == "chk_relevant"
    assert result.rerank is not None
    assert result.rerank["fallback_used"] is True
    assert result.rerank["proxy"] is True
    assert result.rerank["fallback_reranker"] == "lexical_fallback"
    assert "CrossEncoderUnavailable" in result.rerank["fallback_reason"]


def test_cross_encoder_invalid_scores_fall_back_and_rechecks_acl() -> None:
    secret = _hit(
        "chk_admin",
        "ADMIN-ONLY-SECRET password reset",
        score=0.99,
        tags=("admin",),
    )
    authorized = _hit("chk_user", "Reset the vpn password", score=0.2)
    other = _hit("chk_other", "VPN installation guide", score=0.1)
    seen: List[str] = []

    def scorer(query: str, passages: Sequence[str]) -> List[float]:
        seen.extend(passages)
        return [0.5]  # one score for two authorized candidates

    retriever = RerankingRetriever(
        InMemoryRetriever([secret, authorized, other]),
        CrossEncoderReranker(scorer),
        retrieval_top_k=3,
        rerank_top_n=1,
        strategy="cross_encoder",
    )
    result = retriever.search("reset vpn password", access=ACCESS, k=1)

    assert seen == [authorized.content, other.content]
    assert [hit.chunk_id for hit in result.hits] == ["chk_user"]
    assert result.rerank is not None
    assert result.rerank["fallback_used"] is True
    assert result.rerank["proxy"] is True
    assert "RerankError" in result.rerank["fallback_reason"]
