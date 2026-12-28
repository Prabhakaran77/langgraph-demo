"""Retriever adapters, fail-closed authorization, and safe FAISS fallback."""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, List, Optional, Protocol, Sequence

from .access import (
    RETRIEVAL_POLICY_VERSION,
    AccessContextError,
    DocumentAccess,
    RetrievalAccess,
    RetrievalAuthorizationError,
    RetrievalConfigurationError,
    RetrievalError,
    RetrievalSchemaError,
    RetrievalTransientError,
    authorize_document,
    classify_backend_exception,
    ensure_k,
    ensure_query,
    ensure_retrieval_access,
)
from .citations import retrieval_summary
from .embeddings import EmbeddingProvider
from .models import RetrievalHit, RetrievalResult
from .settings import RagSettings
from .store import PgVectorStore

_SLUG = re.compile(r"[^a-z0-9]+")
_FAISS_MAX_CANDIDATES = 200


class SearchRetriever(Protocol):
    backend: str
    last_backend: str

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult: ...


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


def _required_string(metadata: dict[str, Any], key: str) -> str:
    value = metadata.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RetrievalSchemaError("retrieval metadata is incomplete")
    return value.strip()


def _document_access_from_metadata(metadata: dict[str, Any]) -> DocumentAccess:
    """Strictly parse P0-1 authorization metadata.

    A pre-migration record lacking tenant/ACL/schema metadata is denied rather
    than assigned a default tenant, ACL, or synthesized citation identity.
    """

    tenant = metadata.get("tenant_id")
    tags = metadata.get("acl_tags")
    schema_version = metadata.get("metadata_schema_version")
    if not isinstance(tenant, str) or not tenant.strip():
        raise RetrievalSchemaError("retrieval metadata is missing tenant_id")
    if not isinstance(tags, (list, tuple)) or isinstance(tags, str):
        raise RetrievalSchemaError("retrieval metadata is missing acl_tags")
    if not tags or any(not isinstance(tag, str) for tag in tags):
        raise RetrievalSchemaError("retrieval metadata has malformed acl_tags")
    try:
        version = int(schema_version)
    except (TypeError, ValueError) as exc:
        raise RetrievalSchemaError(
            "retrieval metadata is missing a migration marker"
        ) from exc
    if version < 1:
        raise RetrievalSchemaError("retrieval metadata migration marker is invalid")
    _required_string(metadata, "document_id")
    _required_string(metadata, "chunk_id")
    try:
        return DocumentAccess(tenant_id=tenant, acl_tags=tuple(tags))
    except AccessContextError as exc:
        raise RetrievalSchemaError("retrieval metadata is malformed") from exc


def _authorized_faiss_hits(
    pairs: Sequence[tuple[Any, Any]],
    access: RetrievalAccess,
    *,
    backend: str,
) -> tuple[List[RetrievalHit], int]:
    authorized: List[RetrievalHit] = []
    denied = 0
    for document, score in pairs:
        metadata = dict(getattr(document, "metadata", None) or {})
        try:
            document_access = _document_access_from_metadata(metadata)
            decision = authorize_document(document_access, access)
        except RetrievalError:
            denied += 1
            continue
        if not decision.allowed:
            denied += 1
            continue
        authorized.append(
            _faiss_hit(
                document,
                score,
                len(authorized) + 1,
                document_access,
                backend=backend,
            )
        )
    return authorized, denied


def _faiss_hit(
    document: Any,
    score: Any,
    rank: int,
    document_access: DocumentAccess,
    *,
    backend: str,
) -> RetrievalHit:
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
        document_access=document_access,
        page=page,
        section=str(metadata.get("section") or "Knowledge base"),
        score=_score_value(score),
        rank=rank,
        metadata=metadata,
        backend=backend,
    )


def _score_value(raw: Any, *, score_mode: str = "distance") -> Optional[float]:
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if score_mode == "similarity":
        return max(0.0, min(1.0, value))
    return max(0.0, min(1.0, 1.0 / (1.0 + max(0.0, value))))


def _vectorstore_query_vector(vectorstore: Any, query: str) -> Optional[List[float]]:
    """Embed a FAISS query once without changing custom test doubles."""

    embeddings = getattr(vectorstore, "embeddings", None)
    if embeddings is not None:
        embed_query = getattr(embeddings, "embed_query", None)
        if callable(embed_query):
            return list(embed_query(query))
    embedding_function = getattr(vectorstore, "embedding_function", None)
    if embedding_function is not None:
        embed_query = getattr(embedding_function, "embed_query", None)
        if callable(embed_query):
            return list(embed_query(query))
        if callable(embedding_function):
            return list(embedding_function(query))
    embed_query = getattr(vectorstore, "_embed_query", None)
    if callable(embed_query):
        return list(embed_query(query))
    return None


class FaissRetriever:
    """Fail-closed adapter around the existing FAISS store/retriever.

    The legacy index has title/source/page metadata but P0-1 added the
    authoritative tenant/ACL/provenance fields.  Records without that schema
    marker are denied.
    """

    backend = "faiss"

    def __init__(
        self,
        *,
        vectorstore: Any = None,
        retriever: Any = None,
        score_mode: str = "distance",
        max_candidates: int = _FAISS_MAX_CANDIDATES,
    ):
        if vectorstore is None and retriever is None:
            raise RetrievalConfigurationError(
                "FaissRetriever needs a vectorstore or retriever"
            )
        if vectorstore is None and retriever is not None:
            vectorstore = getattr(retriever, "vectorstore", None)
        self.vectorstore = vectorstore
        self.retriever = retriever
        self.score_mode = score_mode
        self.max_candidates = max(1, int(max_candidates))
        self.last_backend = self.backend

    def _score(self, raw: Any) -> Optional[float]:
        return _score_value(raw, score_mode=self.score_mode)

    def _hit(
        self,
        document: Any,
        score: Any,
        rank: int,
        document_access: DocumentAccess,
    ) -> RetrievalHit:
        hit = _faiss_hit(
            document,
            score,
            rank,
            document_access,
            backend=self.backend,
        )
        return replace(hit, score=self._score(score))

    def _candidate_target(self, k: int, ntotal: Optional[int]) -> int:
        target = max(k * 4, k + 8)
        cap = self.max_candidates
        if ntotal is not None:
            cap = min(cap, max(0, int(ntotal)))
        return max(k, min(cap or k, target))

    def _next_target(
        self, target: int, k: int, ntotal: Optional[int]
    ) -> Optional[int]:
        cap = self.max_candidates
        if ntotal is not None:
            cap = min(cap, max(0, int(ntotal)))
        if target >= cap:
            return None
        return min(cap, max(k, target * 2))

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        self.last_backend = self.backend
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)

        try:
            text_search = getattr(
                self.vectorstore, "similarity_search_with_score", None
            ) if self.vectorstore is not None else None
            vector_search = getattr(
                self.vectorstore,
                "similarity_search_with_score_by_vector",
                None,
            ) if self.vectorstore is not None else None
            if self.vectorstore is not None and callable(text_search):
                query_vector: Optional[List[float]] = None
                if callable(vector_search):
                    query_vector = _vectorstore_query_vector(
                        self.vectorstore, query
                    )
                ntotal = None
                index = getattr(self.vectorstore, "index", None)
                if index is not None:
                    try:
                        ntotal = int(getattr(index, "ntotal"))
                    except (TypeError, ValueError, AttributeError):
                        ntotal = None
                target = self._candidate_target(k, ntotal)
                pairs: List[tuple[Any, Any]] = []
                authorized: List[RetrievalHit] = []
                denied = 0
                while True:
                    if query_vector is not None and callable(vector_search):
                        pairs = list(vector_search(query_vector, k=target))
                    else:
                        pairs = list(text_search(query, k=target))
                    authorized, denied = _authorized_faiss_hits(
                        pairs, access, backend=self.backend
                    )
                    if len(authorized) >= k:
                        break
                    next_target = self._next_target(target, k, ntotal)
                    if next_target is None:
                        break
                    target = next_target
                final_hits = tuple(authorized[:k])
                return RetrievalResult(
                    hits=final_hits,
                    backend=self.backend,
                    requested_k=k,
                    candidate_count=len(pairs),
                    denied_count=denied,
                    policy_version=RETRIEVAL_POLICY_VERSION,
                    access_fingerprint=access.fingerprint(),
                )
            if self.retriever is not None:
                documents = list(self.retriever.invoke(query))
                pairs = [(document, None) for document in documents]
                authorized, denied = _authorized_faiss_hits(
                    pairs, access, backend=self.backend
                )
                return RetrievalResult(
                    hits=tuple(authorized[:k]),
                    backend=self.backend,
                    requested_k=k,
                    candidate_count=len(pairs),
                    denied_count=denied,
                    policy_version=RETRIEVAL_POLICY_VERSION,
                    access_fingerprint=access.fingerprint(),
                )
        except RetrievalError:
            raise
        except Exception as exc:
            raise classify_backend_exception(exc, backend=self.backend) from exc
        raise RetrievalConfigurationError("FAISS retriever is not configured")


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
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        self.last_backend = self.backend
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)
        try:
            vector = self.embedder.embed_query(query)
            hits = self.store.search(
                vector,
                access=access,
                k=k,
                strategy=self.strategy,
                model=self.model,
                dimension=self.dimension,
            )
        except RetrievalError:
            raise
        except Exception as exc:
            raise classify_backend_exception(exc, backend=self.backend) from exc

        for hit in hits:
            decision = authorize_document(hit.document_access, access)
            if not decision.allowed:
                raise RetrievalAuthorizationError(
                    "retrieval authorization check failed (pgvector)"
                )
        return RetrievalResult(
            hits=tuple(hits[:k]),
            backend=self.backend,
            requested_k=k,
            candidate_count=len(hits),
            denied_count=0,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class InMemoryRetriever:
    """Deterministic retriever for offline tests and local smoke runs.

    It obeys the production authorization contract exactly; there is no
    test-only bypass or implicit metadata fallback.
    """

    backend = "memory"

    def __init__(self, hits: Sequence[RetrievalHit]):
        self.hits = list(hits)
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        self.last_backend = self.backend
        access = ensure_retrieval_access(access)
        ensure_query(query)
        k = ensure_k(k)
        matches: List[RetrievalHit] = []
        denied = 0
        for hit in self.hits:
            document_access = getattr(hit, "document_access", None)
            if not isinstance(document_access, DocumentAccess):
                denied += 1
                continue
            decision = authorize_document(document_access, access)
            if not decision.allowed:
                denied += 1
                continue
            matches.append(hit)
        matches.sort(key=lambda hit: (-(hit.score or 0.0), hit.rank))
        final_hits = tuple(
            replace(hit, rank=rank)
            for rank, hit in enumerate(matches[:k], start=1)
        )
        return RetrievalResult(
            hits=final_hits,
            backend=self.backend,
            requested_k=k,
            candidate_count=len(self.hits),
            denied_count=denied,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class FallbackRetriever:
    """Use a fallback backend only for explicitly enabled transient failures."""

    def __init__(
        self,
        primary: SearchRetriever,
        fallback: SearchRetriever,
        *,
        enabled: bool = False,
    ):
        self.primary = primary
        self.fallback = fallback
        self.enabled = bool(enabled)
        self.backend = primary.backend
        self.last_backend = primary.backend
        self.last_error = ""
        self.last_error_category = ""

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        try:
            result = self.primary.search(query, access=access, k=k)
            self.last_backend = getattr(
                self.primary, "last_backend", self.primary.backend
            )
            return result
        except Exception as exc:
            classified = classify_backend_exception(
                exc, backend=getattr(self.primary, "backend", "primary")
            )
            if not self.enabled or not isinstance(
                classified, (RetrievalTransientError,)
            ):
                raise classified from exc
            self.last_error_category = classified.code
            self.last_error = classified.code
            fallback_result = self.fallback.search(query, access=access, k=k)
            for hit in fallback_result.hits:
                decision = authorize_document(hit.document_access, access)
                if not decision.allowed:
                    raise RetrievalAuthorizationError(
                        "fallback retrieval returned an unauthorized document"
                    )
            self.last_backend = "faiss-fallback"
            return RetrievalResult(
                hits=tuple(
                    replace(hit, backend="faiss-fallback")
                    for hit in fallback_result.hits
                ),
                backend="faiss-fallback",
                requested_k=fallback_result.requested_k,
                candidate_count=fallback_result.candidate_count,
                denied_count=fallback_result.denied_count,
                policy_version=RETRIEVAL_POLICY_VERSION,
                access_fingerprint=access.fingerprint(),
                fallback_used=True,
                primary_error_category=classified.code,
            )


def build_retriever(
    settings: RagSettings,
    *,
    faiss_vectorstore: Any = None,
    faiss_retriever: Any = None,
    rerank: Optional[bool] = None,
    rerank_llm: Any = None,
    cross_encoder: Any = None,
) -> SearchRetriever:
    fallback: Optional[SearchRetriever] = None
    if faiss_vectorstore is not None or faiss_retriever is not None:
        fallback = FaissRetriever(
            vectorstore=faiss_vectorstore, retriever=faiss_retriever
        )
    if settings.retrieval_backend == "faiss":
        if fallback is None:
            raise RetrievalConfigurationError(
                "FAISS backend selected but no FAISS store provided"
            )
        retriever: SearchRetriever = fallback
    else:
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
        if fallback is not None and settings.fallback_enabled:
            retriever = FallbackRetriever(primary, fallback, enabled=True)
        else:
            retriever = primary

    should_rerank = (
        settings.rerank_enabled if rerank is None else bool(rerank)
    )
    if not should_rerank:
        return retriever
    from .reranking import build_reranking_retriever

    return build_reranking_retriever(
        retriever,
        settings,
        cross_encoder=cross_encoder,
        llm=rerank_llm,
    )


def retrieval_metadata(
    retriever: SearchRetriever,
    result: RetrievalResult,
    *,
    latency_ms: float,
) -> dict[str, Any]:
    summary = retrieval_summary(
        result.hits,
        backend=getattr(retriever, "last_backend", retriever.backend),
        k=result.requested_k,
        latency_ms=latency_ms,
    )
    summary.update(
        {
            "policy_version": result.policy_version,
            "authorized_hit_count": len(result.hits),
            "candidate_count": result.candidate_count,
            "denied_count": result.denied_count,
            "fallback_used": result.fallback_used,
            "primary_error_category": result.primary_error_category,
        }
    )
    rerank = getattr(result, "rerank", None)
    if rerank:
        summary["rerank"] = dict(rerank)
    return summary


def timed_search(
    retriever: SearchRetriever,
    query: str,
    *,
    access: RetrievalAccess,
    k: int,
) -> tuple[RetrievalResult, float]:
    started = time.perf_counter()
    result = retriever.search(query, access=access, k=k)
    return result, round((time.perf_counter() - started) * 1000, 2)
