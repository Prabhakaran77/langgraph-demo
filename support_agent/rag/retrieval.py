"""Retriever adapters, backend selection, and safe FAISS fallback."""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, List, Optional, Protocol, Sequence

from .citations import retrieval_summary
from .embeddings import EmbeddingProvider
from .models import RetrievalHit
from .settings import RagSettings
from .store import PgVectorStore

_SLUG = re.compile(r"[^a-z0-9]+")


class RetrievalError(RuntimeError):
    """Raised when retrieval cannot produce evidence."""


class SearchRetriever(Protocol):
    backend: str
    last_backend: str

    def search(
        self,
        query: str,
        *,
        k: int = 4,
        tenant_id: str = "demo",
        acl_tags: Sequence[str] = ("employee",),
    ) -> List[RetrievalHit]: ...


def document_id_from_source(source: str) -> str:
    stem = Path(str(source or "document")).stem
    slug = _SLUG.sub("-", stem.casefold()).strip("-") or "document"
    return f"doc-{slug}"


def _as_page(metadata: dict[str, Any]) -> Optional[int]:
    label = metadata.get("page_label")
    if label is not None:
        try:
            return int(str(label).strip())
        except (TypeError, ValueError):
            pass
    page = metadata.get("page")
    if page is None:
        return None
    try:
        return int(page) + 1
    except (TypeError, ValueError):
        return None


def legacy_chunk_id(
    document_id: str, page: Optional[int], content: str
) -> str:
    """Return the stable chunk ID used by the legacy FAISS adapter.

    ``page`` is the 1-based page number exposed by the adapter, derived from
    ``page_label`` when available.
    """

    digest = hashlib.sha256(
        f"{document_id}|{page}|{content}".encode("utf-8")
    ).hexdigest()
    return f"chk_legacy_{digest[:16]}"


class FaissRetriever:
    """Adapter around the existing FAISS store/retriever.

    The legacy index has title/source/page metadata but no document or chunk
    IDs. The adapter synthesizes stable IDs so the citation contract works
    without rebuilding the index.
    """

    backend = "faiss"

    def __init__(
        self,
        *,
        vectorstore: Any = None,
        retriever: Any = None,
        score_mode: str = "distance",
    ):
        if vectorstore is None and retriever is None:
            raise RetrievalError("FaissRetriever needs a vectorstore or retriever")
        if vectorstore is None and retriever is not None:
            vectorstore = getattr(retriever, "vectorstore", None)
        self.vectorstore = vectorstore
        self.retriever = retriever
        self.score_mode = score_mode
        self.last_backend = self.backend

    def _score(self, raw: Any) -> Optional[float]:
        if raw is None:
            return None
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return None
        if self.score_mode == "similarity":
            return max(0.0, min(1.0, value))
        return max(0.0, min(1.0, 1.0 / (1.0 + max(0.0, value))))

    def _hit(self, document: Any, score: Any, rank: int) -> RetrievalHit:
        metadata = dict(getattr(document, "metadata", None) or {})
        content = str(getattr(document, "page_content", "") or "")
        source = str(metadata.get("source") or "vpn_user_guide.pdf")
        document_id = str(
            metadata.get("document_id") or document_id_from_source(source)
        )
        page = _as_page(metadata)
        chunk_id = str(
            metadata.get("chunk_id")
            or legacy_chunk_id(document_id, page, content)
        )
        return RetrievalHit(
            chunk_id=chunk_id,
            document_id=document_id,
            title=str(metadata.get("title") or "VPN User Guide"),
            version=str(metadata.get("version") or "legacy"),
            content=content,
            page=page,
            section=str(metadata.get("section") or "Knowledge base"),
            score=self._score(score),
            rank=rank,
            metadata=metadata,
            backend=self.backend,
        )

    def search(
        self,
        query: str,
        *,
        k: int = 4,
        tenant_id: str = "demo",
        acl_tags: Sequence[str] = ("employee",),
    ) -> List[RetrievalHit]:
        self.last_backend = self.backend
        k = max(1, min(20, int(k)))
        try:
            if self.vectorstore is not None and hasattr(
                self.vectorstore, "similarity_search_with_score"
            ):
                pairs = self.vectorstore.similarity_search_with_score(query, k=k)
                return [
                    self._hit(document, score, rank)
                    for rank, (document, score) in enumerate(pairs, start=1)
                ]
            if self.retriever is not None:
                documents = self.retriever.invoke(query)
                return [
                    self._hit(document, None, rank)
                    for rank, document in enumerate(list(documents)[:k], start=1)
                ]
        except Exception as exc:
            raise RetrievalError(
                f"FAISS retrieval failed: {type(exc).__name__}"
            ) from exc
        raise RetrievalError("FAISS retriever is not configured")


class PgVectorRetriever:
    backend = "pgvector"

    def __init__(
        self,
        store: PgVectorStore,
        embedder: EmbeddingProvider,
        *,
        strategy: str = "recursive",
        model: Optional[str] = None,
        dimension: Optional[int] = None,
    ):
        self.store = store
        self.embedder = embedder
        self.strategy = strategy
        self.model = model or embedder.model
        self.dimension = dimension or embedder.dimensions
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        k: int = 4,
        tenant_id: str = "demo",
        acl_tags: Sequence[str] = ("employee",),
    ) -> List[RetrievalHit]:
        self.last_backend = self.backend
        try:
            vector = self.embedder.embed_query(query)
            return self.store.search(
                vector,
                k=k,
                tenant_id=tenant_id,
                acl_tags=acl_tags,
                strategy=self.strategy,
                model=self.model,
                dimension=self.dimension,
            )
        except Exception as exc:
            raise RetrievalError(
                f"pgvector retrieval failed: {type(exc).__name__}"
            ) from exc


class InMemoryRetriever:
    """Deterministic retriever used by offline tests and local smoke runs."""

    backend = "memory"

    def __init__(self, hits: Sequence[RetrievalHit]):
        self.hits = list(hits)
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        k: int = 4,
        tenant_id: str = "demo",
        acl_tags: Sequence[str] = ("employee",),
    ) -> List[RetrievalHit]:
        self.last_backend = self.backend
        principal = set(acl_tags)
        matches = []
        for hit in self.hits:
            metadata = hit.metadata or {}
            if metadata.get("tenant_id") and metadata["tenant_id"] != tenant_id:
                continue
            hit_tags = set(metadata.get("acl_tags") or acl_tags)
            if principal and not (hit_tags & principal):
                continue
            matches.append(hit)
        matches.sort(key=lambda hit: (-(hit.score or 0.0), hit.rank))
        return matches[: max(1, min(20, int(k)))]


class FallbackRetriever:
    """Use FAISS only when the primary backend fails, never silently."""

    def __init__(
        self,
        primary: SearchRetriever,
        fallback: SearchRetriever,
        *,
        enabled: bool = True,
    ):
        self.primary = primary
        self.fallback = fallback
        self.enabled = enabled
        self.backend = primary.backend
        self.last_backend = primary.backend
        self.last_error = ""

    def search(
        self,
        query: str,
        *,
        k: int = 4,
        tenant_id: str = "demo",
        acl_tags: Sequence[str] = ("employee",),
    ) -> List[RetrievalHit]:
        try:
            hits = self.primary.search(
                query, k=k, tenant_id=tenant_id, acl_tags=acl_tags
            )
            self.last_backend = getattr(self.primary, "last_backend", self.primary.backend)
            return hits
        except Exception as exc:
            if not self.enabled:
                raise
            self.last_error = f"{type(exc).__name__}: {exc}"[:240]
            hits = self.fallback.search(
                query, k=k, tenant_id=tenant_id, acl_tags=acl_tags
            )
            self.last_backend = "faiss-fallback"
            return [
                replace(hit, backend="faiss-fallback") for hit in hits
            ]


def build_retriever(
    settings: RagSettings,
    *,
    faiss_vectorstore: Any = None,
    faiss_retriever: Any = None,
) -> SearchRetriever:
    fallback: Optional[SearchRetriever] = None
    if faiss_vectorstore is not None or faiss_retriever is not None:
        fallback = FaissRetriever(
            vectorstore=faiss_vectorstore, retriever=faiss_retriever
        )
    if settings.retrieval_backend == "faiss":
        if fallback is None:
            raise RetrievalError("FAISS backend selected but no FAISS store provided")
        return fallback

    from .embeddings import build_embedding_provider

    provider = build_embedding_provider(settings)
    store = PgVectorStore(
        settings.database_url,
        schema=settings.schema,
        dimension=settings.embedding_dim,
    )
    primary = PgVectorRetriever(
        store,
        provider,
        strategy=settings.strategy,
        model=settings.embedding_model,
        dimension=settings.embedding_dim,
    )
    if fallback is not None:
        return FallbackRetriever(
            primary, fallback, enabled=settings.fallback_enabled
        )
    return primary


def retrieval_metadata(
    retriever: SearchRetriever,
    hits: Sequence[RetrievalHit],
    *,
    k: int,
    latency_ms: float,
) -> dict[str, Any]:
    return retrieval_summary(
        hits,
        backend=getattr(retriever, "last_backend", retriever.backend),
        k=k,
        latency_ms=latency_ms,
    )


def timed_search(
    retriever: SearchRetriever,
    query: str,
    *,
    k: int,
    tenant_id: str,
    acl_tags: Sequence[str],
) -> tuple[List[RetrievalHit], float]:
    started = time.perf_counter()
    hits = retriever.search(
        query, k=k, tenant_id=tenant_id, acl_tags=acl_tags
    )
    return hits, round((time.perf_counter() - started) * 1000, 2)
