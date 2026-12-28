"""Offline tests for configurable reranking, top-K/top-N, and integration."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, List, Sequence

import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage

from support_agent.graph import build_agent
from support_agent.rag.access import (
    RETRIEVAL_POLICY_VERSION,
    DocumentAccess,
    RetrievalAccess,
    RetrievalConfigurationError,
    with_access,
)
from support_agent.rag.advanced import rerank_hits
from support_agent.rag.models import RetrievalHit, RetrievalResult
from support_agent.rag.reranking import (
    CrossEncoderReranker,
    LexicalCrossEncoderReranker,
    LLMReranker,
    RerankingRetriever,
    build_reranker,
    build_reranking_retriever,
)
from support_agent.rag.retrieval import (
    FaissRetriever,
    InMemoryRetriever,
    build_retriever,
)
from support_agent.rag.settings import ConfigurationError, RagSettings
from support_agent.rag.tool import build_kb_tool, build_runtime_kb_tool
from support_agent.tool_contract import execute_tool
from support_agent.tracing import run_config
from tests.conftest import (
    TEST_ACCESS,
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)

ACCESS = RetrievalAccess(
    tenant_id="demo", principal_id="test:employee", acl_tags=("employee",)
)
ADMIN_DOC_ACCESS = DocumentAccess(tenant_id="demo", acl_tags=("admin",))


def _hit(
    chunk_id: str,
    content: str,
    *,
    document_id: str = "doc-vpn",
    title: str = "VPN Guide",
    section: str = "Setup",
    page: int = 1,
    score: float = 0.5,
    tags: tuple[str, ...] = ("employee",),
    metadata: dict[str, Any] | None = None,
    rank: int = 0,
) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=document_id,
        title=title,
        version="1.0",
        content=content,
        document_access=DocumentAccess(tenant_id="demo", acl_tags=tags),
        page=page,
        section=section,
        score=score,
        rank=rank,
        metadata=dict(metadata or {"source": f"{document_id}.md"}),
        backend="memory",
    )


class _RecordingRetriever(InMemoryRetriever):
    backend = "recording"

    def __init__(
        self,
        hits: Sequence[RetrievalHit],
        *,
        override_hits: Sequence[RetrievalHit] | None = None,
    ) -> None:
        super().__init__(hits)
        self.backend = "recording"
        self.last_backend = self.backend
        self.requested_k: List[int] = []
        self.override_hits = (
            list(override_hits) if override_hits is not None else None
        )

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        self.requested_k.append(k)
        if self.override_hits is not None:
            self.last_backend = self.backend
            return RetrievalResult(
                hits=tuple(self.override_hits[:k]),
                backend=self.backend,
                requested_k=k,
                candidate_count=len(self.override_hits),
                denied_count=0,
                policy_version=RETRIEVAL_POLICY_VERSION,
                access_fingerprint=access.fingerprint(),
            )
        return super().search(query, access=access, k=k)


class _SpyReranker:
    name = "spy"

    def __init__(self, output: Sequence[RetrievalHit]) -> None:
        self.output = list(output)
        self.seen: List[RetrievalHit] = []
        self.top_n = 0

    def rerank(
        self,
        query: str,
        hits: Sequence[RetrievalHit],
        *,
        access: RetrievalAccess,
        top_n: int,
    ) -> Sequence[RetrievalHit]:
        self.seen = list(hits)
        self.top_n = top_n
        return self.output


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def test_rerank_settings_defaults_env_and_validation() -> None:
    default = RagSettings.from_env({})
    assert default.rerank_enabled is False
    assert default.retrieval_top_k == 20
    assert default.rerank_top_n == 4
    assert default.rerank_strategy == "lexical"
    summary = default.public_summary()
    assert summary["rerank_enabled"] is False
    assert summary["retrieval_top_k"] == 20
    assert summary["rerank_top_n"] == 4
    assert summary["rerank_strategy"] == "lexical"

    parsed = RagSettings.from_env(
        {
            "RETRIEVAL_RERANK_ENABLED": "1",
            "RETRIEVAL_TOP_K": "12",
            "RERANK_TOP_N": "3",
            "RERANK_STRATEGY": "LLM",
        }
    )
    assert parsed.rerank_enabled is True
    assert parsed.retrieval_top_k == 12
    assert parsed.rerank_top_n == 3
    assert parsed.rerank_strategy == "llm"

    alias = RagSettings.from_env({"RERANK_ENABLED": "yes"})
    assert alias.rerank_enabled is True

    with pytest.raises(ConfigurationError, match="RERANK_STRATEGY"):
        RagSettings(rerank_strategy="magic").validate()
    with pytest.raises(ConfigurationError, match="RETRIEVAL_TOP_K"):
        RagSettings(retrieval_top_k=0).validate()
    with pytest.raises(ConfigurationError, match="RERANK_TOP_N"):
        RagSettings(rerank_top_n=21).validate()
    with pytest.raises(ConfigurationError, match="RETRIEVAL_TOP_K"):
        RagSettings(retrieval_top_k=4, rerank_top_n=5).validate()
    with pytest.raises(ConfigurationError):
        RagSettings.from_env({"RETRIEVAL_TOP_K": "not-an-int"})


# ---------------------------------------------------------------------------
# RerankingRetriever
# ---------------------------------------------------------------------------


def test_reranking_retriever_fetches_top_k_and_returns_top_n_with_metadata() -> None:
    unrelated = _hit(
        "chk_unrelated",
        "Cafeteria menu and parking information.",
        document_id="doc-cafeteria",
        title="Cafeteria",
        section="Menu",
        page=2,
        score=0.95,
        metadata={"source": "cafeteria.md", "extra": "kept"},
    )
    relevant = _hit(
        "chk_relevant",
        "Reset the VPN password from the identity portal.",
        document_id="doc-vpn",
        title="VPN Guide",
        section="Password Reset",
        page=7,
        score=0.3,
        metadata={"source": "vpn.pdf", "heading": "Password Reset"},
    )
    other = _hit(
        "chk_other",
        "Install the VPN client from the Company Portal.",
        document_id="doc-install",
        title="VPN Install",
        section="Install",
        page=3,
        score=0.6,
    )
    base = _RecordingRetriever([unrelated, other, relevant])
    retriever = RerankingRetriever(
        base,
        LexicalCrossEncoderReranker(),
        retrieval_top_k=3,
        rerank_top_n=2,
        strategy="lexical",
    )

    result = retriever.search("reset vpn password", access=ACCESS, k=5)

    assert base.requested_k == [3]
    assert result.backend == "reranked"
    assert result.requested_k == 5
    assert result.candidate_count == 3
    assert len(result.hits) == 2
    assert result.hits[0].chunk_id == "chk_relevant"
    assert result.hits[0].rank == 1
    assert result.hits[0].backend == "reranked"
    assert result.hits[0].document_id == "doc-vpn"
    assert result.hits[0].page == 7
    assert result.hits[0].section == "Password Reset"
    assert result.hits[0].metadata["source"] == "vpn.pdf"
    assert result.hits[0].metadata["heading"] == "Password Reset"
    assert [hit.rank for hit in result.hits] == [1, 2]
    rerank = result.rerank
    assert rerank is not None
    assert rerank["enabled"] is True
    assert rerank["strategy"] == "lexical"
    assert rerank["reranker"] == "lexical"
    assert rerank["retrieval_top_k"] == 3
    assert rerank["rerank_top_n"] == 2
    assert rerank["candidate_k"] == 3
    assert rerank["candidate_count"] == 3
    assert rerank["output_count"] == 2
    assert rerank["source_backend"] == "recording"
    assert rerank["fallback_used"] is False
    assert rerank["reordered"] is True
    assert rerank["before"][0]["chunk_id"] == "chk_unrelated"
    assert rerank["before"][0]["source"] == "cafeteria.md"
    assert rerank["after"][0]["chunk_id"] == "chk_relevant"
    assert rerank["after"][0]["page"] == 7
    assert rerank["after"][0]["section"] == "Password Reset"
    assert rerank["after"][0]["source"] == "vpn.pdf"
    assert retriever.last_rerank == rerank


def test_reranking_retriever_respects_k_below_top_n_and_validation() -> None:
    hit = _hit("chk_1", "Reset the VPN password.", score=0.5)
    base = _RecordingRetriever([hit])
    retriever = RerankingRetriever(
        base,
        LexicalCrossEncoderReranker(),
        retrieval_top_k=4,
        rerank_top_n=3,
    )

    result = retriever.search("vpn password", access=ACCESS, k=1)

    assert len(result.hits) == 1
    assert base.requested_k == [4]
    assert result.rerank is not None
    assert result.rerank["candidate_k"] == 4

    with pytest.raises(RetrievalConfigurationError):
        RerankingRetriever(
            base,
            LexicalCrossEncoderReranker(),
            retrieval_top_k=3,
            rerank_top_n=4,
        )
    with pytest.raises(RetrievalConfigurationError):
        RerankingRetriever(
            base,
            LexicalCrossEncoderReranker(),
            retrieval_top_k=21,
            rerank_top_n=1,
        )
    with pytest.raises(RetrievalConfigurationError):
        RerankingRetriever(base, object(), retrieval_top_k=4, rerank_top_n=1)


def test_reranking_retriever_rechecks_authorization_before_and_after() -> None:
    authorized = _hit(
        "chk_employee", "Reset the VPN password.", score=0.4
    )
    unauthorized = _hit(
        "chk_admin",
        "ADMIN-ONLY-SECRET reset vpn password",
        score=0.99,
        tags=("admin",),
    )
    unknown = _hit("chk_invented", "invented hit", score=0.8)
    base = _RecordingRetriever(
        [authorized],
        override_hits=[unauthorized, authorized],
    )
    spy = _SpyReranker([unauthorized, unknown, authorized])
    retriever = RerankingRetriever(
        base, spy, retrieval_top_k=2, rerank_top_n=1
    )

    result = retriever.search("reset vpn password", access=ACCESS, k=1)

    assert [hit.chunk_id for hit in spy.seen] == ["chk_employee"]
    assert spy.top_n == 1
    assert [hit.chunk_id for hit in result.hits] == ["chk_employee"]
    assert result.backend == "reranked"
    assert result.denied_count == 2
    assert result.rerank is not None
    assert result.rerank["dropped_unauthorized"] == 2
    assert result.rerank["rejected_outputs"] == 1
    assert all(
        record["chunk_id"] != "chk_admin"
        for record in result.rerank["before"]
        + result.rerank["after"]
    )
    assert "ADMIN-ONLY-SECRET" not in json.dumps(result.rerank)


def test_reranking_retriever_falls_back_to_lexical_on_reranker_error() -> None:
    class _BrokenReranker:
        name = "broken"

        def rerank(self, query, hits, *, access, top_n):
            raise RuntimeError("boom")

    hits = [
        _hit("chk_unrelated", "Cafeteria menu", score=0.9),
        _hit(
            "chk_relevant",
            "Reset the vpn password in the portal",
            score=0.2,
            section="Password",
        ),
    ]
    retriever = RerankingRetriever(
        _RecordingRetriever(hits),
        _BrokenReranker(),
        retrieval_top_k=2,
        rerank_top_n=1,
    )

    result = retriever.search("reset vpn password", access=ACCESS, k=1)

    assert result.hits[0].chunk_id == "chk_relevant"
    assert result.rerank is not None
    assert result.rerank["fallback_used"] is True
    assert "RuntimeError" in result.rerank["fallback_reason"]
    assert result.rerank["reranker"] == "broken"


def test_lexical_reranker_matches_existing_rerank_hits_ordering() -> None:
    hits = [
        _hit("chk_a", "Install the VPN client.", title="VPN", section="Install"),
        _hit(
            "chk_b",
            "Reset the VPN password.",
            title="Password",
            section="Password Reset",
        ),
        _hit(
            "chk_c",
            "Cafeteria hours.",
            title="Cafeteria",
            section="Menu",
        ),
    ]
    expected = rerank_hits("password reset", hits, access=ACCESS, k=2)
    actual = LexicalCrossEncoderReranker().rerank(
        "password reset", hits, access=ACCESS, top_n=2
    )

    assert [hit.chunk_id for hit in actual] == [
        hit.chunk_id for hit in expected
    ]
    assert [hit.score for hit in actual] == [hit.score for hit in expected]
    assert all(hit.backend == "reranked" for hit in actual)


# ---------------------------------------------------------------------------
# Cross-encoder and LLM rerankers
# ---------------------------------------------------------------------------


def test_cross_encoder_reranker_uses_batch_scorer_and_falls_back() -> None:
    hits = [
        _hit("chk_1", "first passage", score=0.9),
        _hit("chk_2", "second passage", score=0.2),
    ]
    calls: List[tuple[str, List[str]]] = []

    def scorer(query: str, passages: Sequence[str]) -> List[float]:
        calls.append((query, list(passages)))
        return [0.1, 0.95]

    reranker = CrossEncoderReranker(scorer)
    ranked = reranker.rerank(
        "second passage", hits, access=ACCESS, top_n=2
    )

    assert calls == [("second passage", ["first passage", "second passage"])]
    assert [hit.chunk_id for hit in ranked] == ["chk_2", "chk_1"]
    assert ranked[0].score == 0.95
    assert ranked[0].backend == "reranked"
    assert reranker.last_fallback_used is False

    object_scorer = SimpleNamespace(
        predict=lambda pairs: [0.2, 0.8]
    )
    object_ranked = CrossEncoderReranker(object_scorer).rerank(
        "second passage", hits, access=ACCESS, top_n=1
    )
    assert [hit.chunk_id for hit in object_ranked] == ["chk_2"]

    def bad_scorer(query: str, passages: Sequence[str]) -> List[float]:
        return [0.5]

    fallback = CrossEncoderReranker(bad_scorer)
    fallback_ranked = fallback.rerank(
        "first passage", hits, access=ACCESS, top_n=1
    )
    assert fallback.last_fallback_used is True
    assert "RerankError" in fallback.last_fallback_reason
    assert fallback_ranked
    assert fallback_ranked[0].chunk_id == "chk_1"


@pytest.mark.parametrize(
    ("payload", "expected_ids", "expected_scores"),
    [
        ('```json\n{"ranking": [2, 1]}\n```', ["chk_2", "chk_1"], None),
        (
            '{"scores": {"1": 0.2, "2": 0.9}}',
            ["chk_2", "chk_1"],
            [0.9, 0.2],
        ),
        (
            '{"results": [{"index": 2, "score": 0.8}, '
            '{"index": 1, "score": 0.1}]}',
            ["chk_2", "chk_1"],
            [0.8, 0.1],
        ),
        ("[2, 1]", ["chk_2", "chk_1"], None),
        (
            'prefix {"ranking": ["chk_2", "chk_1"]} suffix',
            ["chk_2", "chk_1"],
            None,
        ),
    ],
)
def test_llm_reranker_parses_json_variants(
    payload: str,
    expected_ids: List[str],
    expected_scores: List[float] | None,
) -> None:
    hits = [
        _hit("chk_1", "first passage", score=0.9),
        _hit("chk_2", "second passage", score=0.1),
    ]
    reranker = LLMReranker(lambda prompt: payload)

    ranked = reranker.rerank("query", hits, access=ACCESS, top_n=2)

    assert [hit.chunk_id for hit in ranked] == expected_ids
    assert [hit.rank for hit in ranked] == [1, 2]
    assert all(hit.backend == "reranked" for hit in ranked)
    if expected_scores is not None:
        assert [hit.score for hit in ranked] == expected_scores
    assert reranker.calls == 1
    assert reranker.last_fallback_used is False


def test_llm_reranker_supports_chat_models_and_excludes_unauthorized_hits() -> None:
    secret = _hit(
        "chk_admin",
        "ADMIN-ONLY-SECRET password reset",
        tags=("admin",),
        score=0.99,
    )
    first = _hit(
        "chk_first",
        "Install the VPN client.",
        title="Install",
        score=0.8,
        metadata={"source": "install.md"},
    )
    second = _hit(
        "chk_second",
        "Reset the VPN password.",
        title="Password",
        section="Reset",
        page=4,
        score=0.3,
        metadata={"source": "password.md"},
    )

    class _ChatModel:
        def __init__(self) -> None:
            self.calls = 0
            self.prompts: List[str] = []

        def invoke(self, messages: Sequence[Any], **kwargs: Any) -> AIMessage:
            self.calls += 1
            self.prompts.append(messages[0].content)
            return AIMessage(
                content=(
                    '{"ranking": [2, 1], "scores": {"2": 0.9, "1": 0.2}}'
                )
            )

    model = _ChatModel()
    reranker = LLMReranker(model, name="llm")
    retriever = RerankingRetriever(
        _RecordingRetriever([secret, first, second]),
        reranker,
        retrieval_top_k=3,
        rerank_top_n=2,
        strategy="llm",
    )

    result = retriever.search("reset vpn password", access=ACCESS, k=2)

    assert model.calls == 1
    assert "ADMIN-ONLY-SECRET" not in model.prompts[0]
    assert "[1]" in model.prompts[0] and "[2]" in model.prompts[0]
    assert [hit.chunk_id for hit in result.hits] == [
        "chk_second",
        "chk_first",
    ]
    assert result.hits[0].metadata["source"] == "password.md"
    assert result.hits[0].page == 4
    assert result.rerank is not None
    assert result.rerank["strategy"] == "llm"
    assert result.rerank["reranker"] == "llm"
    assert result.rerank["candidate_count"] == 2
    assert result.rerank["prompt_chars"] == len(model.prompts[0])
    assert result.rerank["fallback_used"] is False


@pytest.mark.parametrize(
    "llm",
    [
        lambda prompt: "this is not json",
        lambda prompt: '{"ranking": [99]}',
        lambda prompt: (_ for _ in ()).throw(RuntimeError("timeout")),
    ],
)
def test_llm_reranker_failures_fall_back_to_lexical(llm: Any) -> None:
    hits = [
        _hit("chk_unrelated", "Cafeteria menu", score=0.9),
        _hit(
            "chk_relevant",
            "Reset the vpn password",
            score=0.2,
            section="Password",
        ),
    ]
    reranker = LLMReranker(llm)

    ranked = reranker.rerank("reset vpn password", hits, access=ACCESS, top_n=1)

    assert ranked[0].chunk_id == "chk_relevant"
    assert reranker.last_fallback_used is True
    assert reranker.last_fallback_reason

    wrapper = RerankingRetriever(
        _RecordingRetriever(hits),
        LLMReranker(llm),
        retrieval_top_k=2,
        rerank_top_n=1,
        strategy="llm",
    )
    result = wrapper.search("reset vpn password", access=ACCESS, k=1)
    assert result.rerank is not None
    assert result.rerank["fallback_used"] is True
    assert result.rerank["fallback_reason"]


def test_build_reranker_labels_proxy_fallbacks_and_accepts_injected_backends() -> None:
    lexical = build_reranker(RagSettings(rerank_strategy="lexical"))
    assert isinstance(lexical, LexicalCrossEncoderReranker)
    assert lexical.name == "lexical"
    assert lexical.proxy is False

    llm_proxy = build_reranker(RagSettings(rerank_strategy="llm"))
    assert isinstance(llm_proxy, LexicalCrossEncoderReranker)
    assert llm_proxy.proxy is True
    assert "No LLM reranker" in llm_proxy.proxy_reason

    cross_proxy = build_reranker(RagSettings(rerank_strategy="cross_encoder"))
    assert isinstance(cross_proxy, LexicalCrossEncoderReranker)
    assert cross_proxy.proxy is True
    assert "No neural cross-encoder" in cross_proxy.proxy_reason

    calls: List[Any] = []
    cross = build_reranker(
        RagSettings(rerank_strategy="cross_encoder"),
        cross_encoder=lambda query, passages: [0.1 for _ in passages],
    )
    assert isinstance(cross, CrossEncoderReranker)
    assert cross.calls == 0

    def scripted(prompt: str) -> str:
        return '{"ranking": [1]}'

    llm = build_reranker(
        RagSettings(rerank_strategy="llm"),
        llm=scripted,
    )
    assert isinstance(llm, LLMReranker)
    assert calls == []

    custom = _SpyReranker([])
    assert (
        build_reranker(
            RagSettings(rerank_strategy="cross_encoder"),
            cross_encoder=custom,
        )
        is custom
    )
    with pytest.raises(ConfigurationError, match="RERANK_STRATEGY"):
        build_reranker(RagSettings(rerank_strategy="invalid"))

    base = _RecordingRetriever([_hit("chk_1", "VPN password reset")])
    wrapper = build_reranking_retriever(
        base,
        RagSettings(
            rerank_enabled=True,
            retrieval_top_k=1,
            rerank_top_n=1,
            rerank_strategy="llm",
        ),
    )
    result = wrapper.search("vpn", access=ACCESS, k=1)
    assert result.rerank is not None
    assert result.rerank["strategy"] == "llm"
    assert result.rerank["proxy"] is True
    assert result.rerank["fallback_used"] is True
    assert "No LLM reranker" in result.rerank["fallback_reason"]


# ---------------------------------------------------------------------------
# Runtime tool, FAISS, and LangGraph integration
# ---------------------------------------------------------------------------


def _faiss_document(
    content: str,
    *,
    document_id: str,
    chunk_id: str,
    title: str = "VPN Guide",
    section: str = "Setup",
    page_label: str = "1",
    source: str = "vpn.md",
    tags: Sequence[str] = ("employee",),
) -> Document:
    return Document(
        page_content=content,
        metadata={
            "metadata_schema_version": 1,
            "tenant_id": "demo",
            "acl_tags": list(tags),
            "document_id": document_id,
            "chunk_id": chunk_id,
            "source": source,
            "title": title,
            "version": "1.0",
            "page_label": page_label,
            "section": section,
        },
    )


class _FakeVectorStore:
    def __init__(self, documents: Sequence[Document]) -> None:
        self.documents = list(documents)
        self.calls: List[tuple[str, int]] = []

    def similarity_search_with_score(
        self, query: str, k: int = 4
    ) -> List[tuple[Document, float]]:
        self.calls.append((query, k))
        return [
            (document, 0.1 + index * 0.1)
            for index, document in enumerate(self.documents[:k])
        ]


def _runtime_documents() -> List[Document]:
    return [
        _faiss_document(
            "Cafeteria menu and parking details.",
            document_id="doc-cafeteria",
            chunk_id="chk_cafeteria",
            title="Cafeteria",
            section="Menu",
            source="cafeteria.md",
            page_label="2",
        ),
        _faiss_document(
            "Reset the VPN password from the identity portal.",
            document_id="doc-password",
            chunk_id="chk_password",
            title="VPN Password Guide",
            section="Password Reset",
            source="password.pdf",
            page_label="7",
        ),
        _faiss_document(
            "Install the VPN client from the Company Portal.",
            document_id="doc-install",
            chunk_id="chk_install",
            title="VPN Install Guide",
            section="Install",
            source="install.pdf",
            page_label="3",
        ),
    ]


def test_build_retriever_rerank_is_opt_in_and_wraps_faiss() -> None:
    store = _FakeVectorStore(_runtime_documents())
    default_settings = RagSettings()
    default_retriever = build_retriever(
        default_settings, faiss_vectorstore=store
    )
    assert isinstance(default_retriever, FaissRetriever)
    default_result = default_retriever.search(
        "reset vpn password", access=ACCESS, k=2
    )
    assert default_result.rerank is None
    assert default_result.hits[0].chunk_id == "chk_cafeteria"

    settings = RagSettings(
        rerank_enabled=True,
        retrieval_top_k=3,
        rerank_top_n=2,
        rerank_strategy="lexical",
    )
    reranked = build_retriever(settings, faiss_vectorstore=store)
    assert isinstance(reranked, RerankingRetriever)
    result = reranked.search("reset vpn password", access=ACCESS, k=2)
    assert result.rerank is not None
    assert result.rerank["strategy"] == "lexical"
    assert result.rerank["retrieval_top_k"] == 3
    assert result.rerank["rerank_top_n"] == 2
    assert len(result.hits) == 2
    assert result.hits[0].chunk_id == "chk_password"
    assert result.hits[0].document_id == "doc-password"
    assert result.hits[0].page == 7
    assert result.hits[0].section == "Password Reset"
    assert result.hits[0].metadata["source"] == "password.pdf"
    assert result.hits[0].metadata["title"] == "VPN Password Guide"
    assert store.calls


def test_runtime_kb_tool_wires_reranking_and_exposes_artifact_metadata() -> None:
    store = _FakeVectorStore(_runtime_documents())
    default_tool = build_runtime_kb_tool(store, settings=RagSettings())
    assert isinstance(default_tool.retriever, FaissRetriever)
    assert default_tool.k == 4

    settings = RagSettings(
        rerank_enabled=True,
        retrieval_top_k=3,
        rerank_top_n=2,
        rerank_strategy="lexical",
    )
    tool = build_runtime_kb_tool(store, settings=settings)
    assert isinstance(tool.retriever, RerankingRetriever)
    assert tool.k == 2

    config = with_access({"configurable": {}}, ACCESS)
    run = execute_tool(
        tool, {"query": "reset vpn password"}, tool_call_id="call_rerank", config=config
    )
    assert run.success is True, run.error
    artifact = run.artifact
    assert artifact["authorization"]["authorized_hit_count"] == 2
    assert artifact["retrieval"]["authorized_hit_count"] == 2
    assert artifact["retrieval"]["backend"] == "reranked"
    rerank = artifact["retrieval"]["rerank"]
    assert rerank["strategy"] == "lexical"
    assert rerank["candidate_count"] == 3
    assert rerank["output_count"] == 2
    assert rerank["retrieval_top_k"] == 3
    assert rerank["rerank_top_n"] == 2
    assert artifact["citations"][0]["document_id"] == "doc-password"
    assert artifact["citations"][0]["page"] == 7
    assert artifact["citations"][0]["section"] == "Password Reset"


def test_runtime_kb_tool_accepts_injected_llm_reranker() -> None:
    store = _FakeVectorStore(_runtime_documents())
    prompts: List[str] = []

    def scripted_llm(prompt: str) -> str:
        prompts.append(prompt)
        return json.dumps({"ranking": [2, 1, 3]})

    settings = RagSettings(
        rerank_enabled=True,
        retrieval_top_k=3,
        rerank_top_n=1,
        rerank_strategy="llm",
    )
    tool = build_runtime_kb_tool(
        store, settings=settings, rerank_llm=scripted_llm
    )
    assert isinstance(tool.retriever.reranker, LLMReranker)
    run = execute_tool(
        tool,
        {"query": "reset vpn password"},
        tool_call_id="call_llm_rerank",
        config=with_access({"configurable": {}}, ACCESS),
    )
    assert run.success is True
    assert len(prompts) == 1
    rerank = run.artifact["retrieval"]["rerank"]
    assert rerank["strategy"] == "llm"
    assert rerank["reranker"] == "llm"
    assert rerank["fallback_used"] is False
    assert rerank["output_count"] == 1
    # Candidate index 2 is the password document in score order.
    assert run.artifact["citations"][0]["document_id"] == "doc-password"


def test_reranking_integrates_with_langgraph_authorization_checks(
    temp_db,
) -> None:
    hits = [
        _hit(
            "chk_cafeteria",
            "Cafeteria menu and parking details.",
            document_id="doc-cafeteria",
            title="Cafeteria",
            section="Menu",
            score=0.95,
        ),
        _hit(
            "chk_password",
            "Reset the VPN password from the identity portal.",
            document_id="doc-password",
            title="VPN Password Guide",
            section="Password Reset",
            page=7,
            score=0.2,
        ),
    ]
    retriever = RerankingRetriever(
        InMemoryRetriever(hits),
        LexicalCrossEncoderReranker(),
        retrieval_top_k=2,
        rerank_top_n=1,
    )
    tool = build_kb_tool(retriever, k=1)
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                goal="Explain how to reset the VPN password",
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the VPN knowledge base.",
                        "tool_hint": "search_vpn_knowledge_base",
                    }
                ],
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "reset vpn password"},
            ),
            "Reset it from the identity portal.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(93)])
    graph = build_agent(
        executor, planner, judge, [tool], persist_evaluations=False
    )

    result = graph.invoke(
        {"messages": [HumanMessage(content="How do I reset the VPN password?")]},
        config=with_access(
            run_config(run_name="test-rerank-graph"), TEST_ACCESS
        ),
    )

    assert result["evaluation"]["passed"] is True
    assert result["final_response"]
    assert planner.calls == 1
    assert executor.calls == 2
    assert judge.calls == 1
    # Inspect the tool artifact path through a fresh execute_tool call since
    # ScriptedStructuredLLM does not expose captured messages.
    run = execute_tool(
        tool,
        {"query": "reset vpn password"},
        tool_call_id="call_graph_rerank",
        config=with_access({"configurable": {}}, TEST_ACCESS),
    )
    assert run.success is True
    assert run.artifact["citations"][0]["document_id"] == "doc-password"
    assert run.artifact["retrieval"]["rerank"]["fallback_used"] is False


# ---------------------------------------------------------------------------
# Offline benchmark determinism
# ---------------------------------------------------------------------------


def test_offline_reranking_benchmark_is_deterministic_and_labeled() -> None:
    from experiments.rag.optimization_benchmark import benchmark_reranking

    first = benchmark_reranking()
    second = benchmark_reranking()

    assert first["evidence_level"] == "offline-deterministic"
    assert "not live" in first["note"].lower()
    assert first["retrieval_top_k"] == 20
    assert first["rerank_top_n"] == 10
    assert set(first["bases"]) == {"bm25", "dense_hash"}
    expected_variants = {
        "no_rerank",
        "lexical",
        "cross_encoder_scripted",
        "llm_scripted",
        "llm_failing_fallback",
    }
    for base_name in first["bases"]:
        variants = first["bases"][base_name]
        assert set(variants) == expected_variants
        for variant_name in expected_variants:
            assert (
                variants[variant_name]["quality"]
                == second["bases"][base_name][variant_name]["quality"]
            )
            assert variants[variant_name]["quality"]["leakage_cases"] == 0
        assert (
            variants["llm_failing_fallback"]["quality"]
            == variants["lexical"]["quality"]
        )
        assert (
            variants["llm_scripted"]["rerank"]["llm_calls"]
            == first["gold_cases"]
        )
        assert variants["llm_failing_fallback"]["rerank"]["fallback_count"] == (
            first["gold_cases"]
        )
        assert (
            variants["llm_scripted"]["rerank"]["rerank_runs"]
            == first["gold_cases"]
        )
