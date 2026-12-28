"""Offline retrieval variants used by the M13 benchmark.

The variants are deliberately deterministic and local. They compare retrieval
architectures on the same corpus and gold set; they are **not** live embedding
quality evidence. Every variant applies the real tenant/ACL contract before a
hit is returned.
"""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

from support_agent.db import PROJECT_ROOT
from support_agent.rag.access import (
    RETRIEVAL_POLICY_VERSION,
    DocumentAccess,
    RetrievalAccess,
    authorize_document,
    ensure_k,
    ensure_query,
    ensure_retrieval_access,
)
from support_agent.rag.advanced import (
    AdvancedRagConfig,
    AdvancedRagPipeline,
    BM25Index,
)
from support_agent.rag.chunking import chunk_document
from support_agent.rag.embeddings import FakeEmbeddingProvider
from support_agent.rag.loaders import load_document
from support_agent.rag.manifest import load_manifest
from support_agent.rag.models import RetrievalHit, RetrievalResult
from support_agent.rag.retrieval import SearchRetriever

MANIFEST_PATH = PROJECT_ROOT / "corpus" / "manifest.yaml"
GOLD_PATH = PROJECT_ROOT / "experiments" / "rag" / "gold_set_v1.json"

ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="m13:employee",
    acl_tags=("employee",),
)

_CORPUS_CACHE: Dict[Tuple[str, str], Tuple[RetrievalHit, ...]] = {}


def load_corpus_hits(
    manifest_path: str | Path = MANIFEST_PATH,
    *,
    strategy: str = "recursive",
) -> Tuple[RetrievalHit, ...]:
    """Load and chunk the approved corpus into in-memory retrieval hits."""

    cache_key = (str(Path(manifest_path).resolve()), str(strategy))
    cached = _CORPUS_CACHE.get(cache_key)
    if cached is not None:
        return cached

    manifest = load_manifest(manifest_path)
    hits: List[RetrievalHit] = []
    semantic_embedder = (
        FakeEmbeddingProvider(dimensions=64)
        if strategy in {"semantic", "semantic_embedding"}
        else None
    )
    for spec in manifest.documents:
        loaded = load_document(spec)
        chunks = chunk_document(
            loaded, strategy=strategy, embedder=semantic_embedder
        )
        for chunk in chunks:
            hits.append(
                RetrievalHit(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    title=chunk.title,
                    version=chunk.version,
                    content=chunk.content,
                    document_access=DocumentAccess(
                        tenant_id=spec.tenant_id,
                        acl_tags=spec.acl_tags,
                    ),
                    page=chunk.page,
                    section=chunk.section,
                    score=None,
                    rank=0,
                    metadata=dict(chunk.metadata),
                    backend="corpus",
                )
            )
    _CORPUS_CACHE[cache_key] = tuple(hits)
    return _CORPUS_CACHE[cache_key]


class DenseHashRetriever:
    """Deterministic dense baseline backed by ``FakeEmbeddingProvider``."""

    backend = "dense-hash"

    def __init__(
        self,
        hits: Sequence[RetrievalHit],
        *,
        dimensions: int = 1536,
        embedder: FakeEmbeddingProvider | None = None,
    ) -> None:
        self.hits = list(hits)
        self.embedder = embedder or FakeEmbeddingProvider(dimensions=dimensions)
        self.vectors = self.embedder.embed_documents([hit.content for hit in self.hits])
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)
        query_vector = self.embedder.embed_query(query)
        ranked: List[Tuple[float, RetrievalHit]] = []
        denied = 0
        for hit, vector in zip(self.hits, self.vectors):
            decision = authorize_document(hit.document_access, access)
            if not decision.allowed:
                denied += 1
                continue
            score = sum(
                query_value * document_value
                for query_value, document_value in zip(query_vector, vector)
            )
            ranked.append((score, hit))
        ranked.sort(key=lambda item: (-item[0], item[1].chunk_id))
        hits = tuple(
            replace(
                hit,
                score=round(score, 4),
                rank=rank,
                backend=self.backend,
            )
            for rank, (score, hit) in enumerate(ranked[:k], start=1)
        )
        self.last_backend = self.backend
        return RetrievalResult(
            hits=hits,
            backend=self.backend,
            requested_k=k,
            candidate_count=len(self.hits),
            denied_count=denied,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class BM25Retriever:
    """Lexical-only baseline over the same authorized corpus."""

    backend = "bm25"

    def __init__(self, hits: Sequence[RetrievalHit]) -> None:
        self.hits = list(hits)
        self.index = BM25Index(self.hits)
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)
        denied = sum(
            1
            for hit in self.hits
            if not authorize_document(hit.document_access, access).allowed
        )
        hits = tuple(self.index.search(query, access=access, k=k))
        self.last_backend = self.backend
        return RetrievalResult(
            hits=hits,
            backend=self.backend,
            requested_k=k,
            candidate_count=len(self.hits),
            denied_count=denied,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class NamedRetriever:
    """Expose a stable benchmark label around another retriever."""

    def __init__(self, retriever: SearchRetriever, name: str) -> None:
        self.retriever = retriever
        self.name = name
        self.backend = name
        self.last_backend = name

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        result = self.retriever.search(query, access=access, k=k)
        self.last_backend = self.name
        return replace(result, backend=self.name)


def _pipeline(
    base: SearchRetriever,
    corpus: Sequence[RetrievalHit],
    **config: object,
) -> AdvancedRagPipeline:
    return AdvancedRagPipeline(
        base,
        corpus=corpus,
        config=AdvancedRagConfig(**config),
    )


def build_retrieval_variants(
    corpus: Sequence[RetrievalHit] | None = None,
) -> Dict[str, SearchRetriever]:
    """Return baseline, hybrid, and NEXUS retrieval alternatives."""

    hits = list(corpus or load_corpus_hits())
    dense = DenseHashRetriever(hits)
    bm25 = BM25Retriever(hits)
    hybrid = _pipeline(
        dense,
        hits,
        hybrid=True,
        rerank=True,
        rewrite=False,
        decompose=False,
        compress=False,
        cache=False,
    )
    # Synonym rewriting measurably lowered gold-set recall in this corpus, so it
    # is kept as a comparison branch rather than the NEXUS default.
    hybrid_rewrite = _pipeline(
        dense,
        hits,
        hybrid=True,
        rerank=True,
        rewrite=True,
        decompose=False,
        compress=False,
        cache=False,
    )
    agentic = _pipeline(
        dense,
        hits,
        hybrid=True,
        rerank=True,
        rewrite=False,
        decompose=True,
        compress=True,
        cache=False,
    )
    graph = _pipeline(
        dense,
        hits,
        hybrid=True,
        rerank=True,
        rewrite=False,
        decompose=True,
        compress=True,
        graph=True,
        cache=False,
    )
    return {
        "bm25_baseline": NamedRetriever(bm25, "bm25_baseline"),
        "dense_baseline": NamedRetriever(dense, "dense_baseline"),
        "hybrid": NamedRetriever(hybrid, "hybrid"),
        "hybrid_rewrite": NamedRetriever(hybrid_rewrite, "hybrid_rewrite"),
        "nexus_agentic": NamedRetriever(agentic, "nexus_agentic"),
        "nexus_graph": NamedRetriever(graph, "nexus_graph"),
    }


def build_scenario_retriever(
    corpus: Sequence[RetrievalHit] | None = None,
) -> SearchRetriever:
    """Build the cached NEXUS pipeline used by the demo scenarios."""

    hits = list(corpus or load_corpus_hits())
    dense = DenseHashRetriever(hits)
    return NamedRetriever(
        _pipeline(
            dense,
            hits,
            hybrid=True,
            rerank=True,
            rewrite=False,
            decompose=True,
            compress=True,
            cache=True,
        ),
        "nexus_agentic",
    )


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Small helper retained for experiment notebooks and tests."""

    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def hit_ids(hits: Iterable[RetrievalHit]) -> List[str]:
    return [hit.chunk_id for hit in hits]
