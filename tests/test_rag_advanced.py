"""Offline tests for advanced RAG techniques."""

from __future__ import annotations

import pytest

from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.advanced import (
    AdvancedRagConfig,
    AdvancedRagPipeline,
    BM25Index,
    ContextCache,
    HybridRetriever,
    KnowledgeGraph,
    auto_merge,
    compress_hits,
    decompose_query,
    reciprocal_rank_fusion,
    rerank_hits,
    rewrite_query,
    sentence_window,
)
from support_agent.rag.models import RetrievalHit
from support_agent.rag.retrieval import InMemoryRetriever


def _access(tags=("employee",), tenant="demo") -> RetrievalAccess:
    return RetrievalAccess(tenant_id=tenant, principal_id="alice", acl_tags=tags)


def _hit(
    chunk_id: str,
    content: str,
    *,
    document_id: str = "doc-vpn",
    title: str = "VPN Guide",
    page: int = 1,
    section: str = "Setup",
    score: float = 0.5,
    tenant: str = "demo",
    tags=("employee",),
) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=document_id,
        title=title,
        version="1.0",
        content=content,
        document_access=DocumentAccess(tenant_id=tenant, acl_tags=tuple(tags)),
        page=page,
        section=section,
        score=score,
        metadata={},
        backend="memory",
    )


@pytest.fixture()
def corpus() -> list[RetrievalHit]:
    return [
        _hit(
            "c1",
            "Install the VPN client from the Company Portal. Restart after setup.",
            page=1,
        ),
        _hit(
            "c2",
            "If the VPN client will not connect, reset the network adapter.",
            page=2,
        ),
        _hit(
            "c3",
            "Password reset requires the identity verification portal.",
            document_id="doc-password",
            title="Password Policy",
            page=1,
        ),
        _hit(
            "c4",
            "Finance VPN access is restricted to the finance ACL.",
            document_id="doc-finance",
            title="Finance VPN",
            tenant="finance",
            tags=("finance",),
        ),
    ]


def test_bm25_ranks_relevant_hits_and_excludes_unauthorized(corpus) -> None:
    index = BM25Index(corpus)
    hits = index.search("install vpn client", access=_access(), k=4)

    assert hits[0].chunk_id == "c1"
    assert all(hit.chunk_id != "c4" for hit in hits)
    assert hits[0].backend == "bm25"


def test_hybrid_fusion_combines_vector_and_keyword(corpus) -> None:
    base = InMemoryRetriever(corpus)
    hybrid = HybridRetriever(base, BM25Index(corpus))
    result = hybrid.search("vpn password reset", access=_access(), k=3)

    assert result.backend == "hybrid"
    assert result.hits
    assert all(hit.document_access.tenant_id == "demo" for hit in result.hits)


def test_reciprocal_rank_fusion_rejects_unauthorized_hits(corpus) -> None:
    fused = reciprocal_rank_fusion(
        [corpus[0], corpus[3]], [corpus[3], corpus[1]], access=_access(), k=3
    )

    assert [hit.chunk_id for hit in fused] == ["c1", "c2"]
    assert all(hit.backend == "hybrid" for hit in fused)


def test_query_rewrite_and_decomposition() -> None:
    rewritten = rewrite_query("my vpn login fails")
    assert "vpn" in rewritten
    assert "virtual" in rewritten
    assert "credential" in rewritten

    assert decompose_query("How do I install the VPN and reset my password?") == [
        "How do I install the VPN",
        "reset my password",
    ]


def test_rerank_prefers_query_overlap(corpus) -> None:
    ranked = rerank_hits("password reset", corpus[:3], access=_access(), k=3)

    assert ranked[0].chunk_id == "c3"
    assert ranked[0].backend == "reranked"


def test_context_compression_keeps_relevant_sentences(corpus) -> None:
    compressed = compress_hits(
        "restart after setup", [corpus[0]], access=_access(), max_chars=200
    )

    assert compressed
    assert "Restart" in compressed[0].content
    assert len(compressed[0].content) <= 200


def test_sentence_window_and_auto_merge_expand_context(corpus) -> None:
    windowed = sentence_window([corpus[1]], corpus, access=_access())
    assert "Company Portal" in windowed[0].content
    assert "reset the network adapter" in windowed[0].content

    merged = auto_merge([corpus[0]], corpus, access=_access())
    assert "Company Portal" in merged[0].content
    assert "reset the network adapter" in merged[0].content


def test_knowledge_graph_expands_related_authorized_content(corpus) -> None:
    graph = KnowledgeGraph.from_hits(corpus, access=_access())
    expanded = graph.expand(
        "vpn client", [corpus[0]], access=_access(), limit=2
    )

    ids = [hit.chunk_id for hit in expanded]
    assert "c1" in ids
    assert "c2" in ids
    assert "c4" not in ids
    assert "vpn" in graph.related_terms("vpn client")


def test_context_cache_is_access_scoped(corpus) -> None:
    cache = ContextCache(max_entries=2)
    access = _access()
    result = InMemoryRetriever(corpus).search("vpn", access=access, k=2)
    cache.put(access, "vpn", 2, result)

    assert cache.get(access, "vpn", 2) is result
    assert cache.get(_access(tags=("finance",)), "vpn", 2) is None
    assert cache.hits == 1
    assert cache.misses == 1


def test_pipeline_preserves_authorization_and_public_metadata(corpus) -> None:
    pipeline = AdvancedRagPipeline(
        InMemoryRetriever(corpus),
        corpus=corpus,
        config=AdvancedRagConfig(
            hybrid=True,
            rerank=True,
            rewrite=True,
            decompose=True,
            compress=True,
            sentence_window=True,
            auto_merge=True,
            graph=True,
            cache=True,
        ),
    )
    result = pipeline.search(
        "How do I install the VPN and reset my password?",
        access=_access(),
        k=3,
    )

    assert result.hits
    assert result.backend in {"advanced", "cache"}
    assert all(hit.document_access.tenant_id == "demo" for hit in result.hits)
    assert all(hit.chunk_id != "c4" for hit in result.hits)
    assert all(len(hit.content) <= 2400 for hit in result.hits)
    assert result.access_fingerprint == _access().fingerprint()

    cached = pipeline.search(
        "How do I install the VPN and reset my password?",
        access=_access(),
        k=3,
    )
    assert cached.backend == "cache"
