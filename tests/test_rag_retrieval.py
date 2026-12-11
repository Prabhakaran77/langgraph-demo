"""Tests for retriever adapters, ACL filtering, fallback, and citations."""

from __future__ import annotations

from typing import Any, List, Sequence

import pytest
from langchain_core.documents import Document

from support_agent.rag import (
    FaissRetriever,
    FallbackRetriever,
    InMemoryRetriever,
    KnowledgeBaseTool,
    RagSettings,
    RetrievalError,
    RetrievalHit,
    build_citations,
    build_kb_tool,
    build_runtime_kb_tool,
    format_context,
)
from support_agent.tool_contract import execute_tool


def hit(
    chunk_id: str,
    *,
    document_id: str = "doc-vpn-windows",
    content: str = "Install the client as an administrator.",
    section: str = "Installing the client",
    page: int | None = 2,
    score: float | None = 0.9,
    rank: int = 1,
    metadata: dict[str, Any] | None = None,
    backend: str = "memory",
) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=document_id,
        title="VPN Client Setup — Windows",
        version="1.0",
        content=content,
        page=page,
        section=section,
        score=score,
        rank=rank,
        metadata=metadata or {},
        backend=backend,
    )


class RaisingRetriever:
    backend = "pgvector"

    def __init__(self) -> None:
        self.last_backend = self.backend

    def search(
        self, query: str, *, k: int = 4, tenant_id: str = "demo",
        acl_tags: Sequence[str] = ("employee",),
    ) -> List[RetrievalHit]:
        self.last_backend = self.backend
        raise RetrievalError("pgvector retrieval failed: OperationalError")


class FakeVectorStore:
    def __init__(self, documents: Sequence[Document]) -> None:
        self.documents = list(documents)
        self.calls = 0

    def similarity_search_with_score(self, query: str, k: int = 4):
        self.calls += 1
        return [(document, 0.25) for document in self.documents[:k]]


def test_in_memory_retriever_filters_tenant_and_acl_before_ranking() -> None:
    employee = hit("chk_employee", score=0.4)
    admin = hit(
        "chk_admin",
        document_id="doc-vpn-admin-runbook",
        section="Gateway certificate rotation",
        metadata={"acl_tags": ["admin"], "tenant_id": "demo"},
        score=0.99,
    )
    other_tenant = hit(
        "chk_other",
        document_id="doc-other",
        metadata={"acl_tags": ["employee"], "tenant_id": "other"},
        score=0.99,
    )
    retriever = InMemoryRetriever([employee, admin, other_tenant])

    employee_hits = retriever.search("certificate", acl_tags=["employee"])
    admin_hits = retriever.search("certificate", acl_tags=["admin"])

    assert [h.chunk_id for h in employee_hits] == ["chk_employee"]
    assert {h.chunk_id for h in admin_hits} == {"chk_employee", "chk_admin"}
    assert all(h.metadata.get("tenant_id") != "other" for h in employee_hits)


def test_fallback_retriever_uses_faiss_and_labels_the_backend() -> None:
    fallback = InMemoryRetriever([hit("chk_fallback")])
    retriever = FallbackRetriever(RaisingRetriever(), fallback, enabled=True)

    hits = retriever.search("install", k=3)

    assert retriever.last_backend == "faiss-fallback"
    assert retriever.last_error.startswith("RetrievalError")
    assert hits[0].backend == "faiss-fallback"
    assert all(h.backend == "faiss-fallback" for h in hits)


def test_fallback_can_fail_closed_when_disabled() -> None:
    retriever = FallbackRetriever(
        RaisingRetriever(), InMemoryRetriever([hit("chk_fallback")]), enabled=False
    )

    with pytest.raises(RetrievalError):
        retriever.search("install")


def test_faiss_adapter_synthesizes_stable_citation_ids() -> None:
    document = Document(
        page_content="Open the Company Portal and install the client.",
        metadata={
            "source": "vpn_user_guide.pdf",
            "title": "VPN Client User Guide",
            "page": 2,
            "page_label": "3",
        },
    )
    vectorstore = FakeVectorStore([document])
    retriever = FaissRetriever(vectorstore=vectorstore)

    first = retriever.search("install", k=1)[0]
    second = retriever.search("install", k=1)[0]

    assert first.document_id == "doc-vpn-user-guide"
    assert first.page == 3
    assert first.title == "VPN Client User Guide"
    assert first.chunk_id.startswith("chk_legacy_")
    assert first.chunk_id == second.chunk_id
    assert first.backend == "faiss"
    assert first.score == pytest.approx(0.8)
    assert vectorstore.calls == 2


def test_citation_builder_deduplicates_and_caps_snippets() -> None:
    long_text = "A" * 500
    duplicated = hit("chk_same", content=long_text, score=0.75)
    another = hit("chk_other", document_id="doc-vpn-faq", score=0.5)

    citations = build_citations([duplicated, duplicated, another])

    assert len(citations) == 2
    assert citations[0]["chunk_id"] == "chk_same"
    assert citations[0]["snippet"].endswith("…")
    assert len(citations[0]["snippet"]) == 240
    assert citations[0]["page"] == 2
    assert citations[1]["document_id"] == "doc-vpn-faq"


def test_context_format_includes_source_headers() -> None:
    text = format_context([hit("chk_1"), hit("chk_2", rank=2)])

    assert "[S1] VPN Client Setup — Windows — Installing the client · p. 2" in text
    assert "[S2]" in text
    assert "Install the client" in text
    assert format_context([]) == "No relevant internal documentation was found."


def test_kb_tool_returns_citations_and_retrieval_through_execute_tool() -> None:
    tool = build_kb_tool(
        InMemoryRetriever(
            [
                hit("chk_1", metadata={"tenant_id": "demo", "acl_tags": ["employee"]}),
                hit("chk_2", rank=2, score=0.6),
            ]
        )
    )
    assert isinstance(tool, KnowledgeBaseTool)

    run = execute_tool(tool, {"query": "install"}, tool_call_id="call_test")

    assert run.success is True
    assert "[S1]" in run.value
    artifact = run.artifact
    assert artifact["query"] == "install"
    assert len(artifact["citations"]) == 2
    assert artifact["retrieval"]["backend"] == "memory"
    assert artifact["retrieval"]["hit_count"] == 2
    assert artifact["retrieval"]["zero_hit"] is False


def test_kb_tool_reports_zero_hits_without_inventing_citations() -> None:
    tool = build_kb_tool(InMemoryRetriever([]))

    run = execute_tool(tool, {"query": "cafeteria"}, tool_call_id="call_zero")

    assert run.success is True
    assert "No relevant internal documentation" in run.value
    assert run.artifact["citations"] == []
    assert run.artifact["retrieval"]["zero_hit"] is True


def test_runtime_factory_defaults_to_faiss_and_can_build_pgvector_fallback() -> None:
    vectorstore = FakeVectorStore(
        [Document(page_content="install", metadata={"source": "guide.pdf"})]
    )

    default_tool = build_runtime_kb_tool(vectorstore, settings=RagSettings())
    assert isinstance(default_tool.retriever, FaissRetriever)

    pgvector_settings = RagSettings(
        retrieval_backend="pgvector",
        database_url="postgresql://nexus:nexus@127.0.0.1:5432/nexus",
        embedding_provider="fake",
        embedding_dim=8,
    )
    pg_tool = build_runtime_kb_tool(vectorstore, settings=pgvector_settings)
    assert isinstance(pg_tool.retriever, FallbackRetriever)
    assert pg_tool.retriever.primary.backend == "pgvector"
    assert pg_tool.retriever.fallback.backend == "faiss"
