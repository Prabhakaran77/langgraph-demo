"""Agent-owned knowledge retrieval, separate from RAG Studio.

``AgentKnowledgeRetriever`` searches only documents that were uploaded through
the AI Agent Chat and accepted into the VPN Support Agent's knowledge base.
``CompositeRetriever`` fuses that source with the configured corpus retriever so
the agent can use both without either pipeline writing to the other's storage.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Sequence

from .access import RetrievalAccess, ensure_retrieval_access
from .models import RetrievalHit, RetrievalResult

LOGGER = logging.getLogger(__name__)

_RRF_K = 60


class AgentKnowledgeRetriever:
    """Search the agent's own uploaded documents through a private FAISS index.

    ``records_provider`` returns mappings with ``content``, ``chunk_id`` and
    authorization ``metadata``. The index is rebuilt only when the record set
    changes, so new uploads become searchable on the next query.
    """

    backend = "agent_kb"

    def __init__(
        self,
        records_provider: Callable[[], Sequence[Dict[str, Any]]],
        embeddings: Any,
    ) -> None:
        self._records_provider = records_provider
        self._embeddings = embeddings
        self._vectorstore: Any = None
        self._signature: Optional[tuple] = None
        self._lock = threading.RLock()
        self.last_backend = self.backend

    @staticmethod
    def _signature_for(records: Sequence[Dict[str, Any]]) -> tuple:
        return tuple(
            sorted(
                (
                    str(record.get("chunk_id") or ""),
                    hashlib.sha256(
                        str(record.get("content") or "").encode("utf-8")
                    ).hexdigest(),
                )
                for record in records
            )
        )

    def _ensure_index(self) -> Any:
        with self._lock:
            records = [dict(record) for record in self._records_provider()]
            signature = self._signature_for(records)
            if signature == self._signature:
                return self._vectorstore
            if not records:
                self._vectorstore = None
            else:
                from langchain_community.vectorstores import FAISS

                self._vectorstore = FAISS.from_texts(
                    [str(record.get("content") or "") for record in records],
                    self._embeddings,
                    metadatas=[
                        dict(record.get("metadata") or {}) for record in records
                    ],
                )
            self._signature = signature
            return self._vectorstore

    def summary(self) -> Dict[str, Any]:
        """Return a secret-free description for inspection surfaces."""

        with self._lock:
            store = self._vectorstore
            index = getattr(store, "index", None)
            return {
                "backend": self.backend,
                "available": store is not None,
                "total_vectors": int(getattr(index, "ntotal", 0) or 0) if index is not None else 0,
                "dimension": int(getattr(index, "d", 0) or 0) if index is not None else 0,
            }

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        self.last_backend = self.backend
        access = ensure_retrieval_access(access)
        store = self._ensure_index()
        if store is None:
            return RetrievalResult(
                hits=(),
                backend=self.backend,
                requested_k=k,
                candidate_count=0,
                denied_count=0,
                access_fingerprint=access.fingerprint(),
            )
        from .retrieval import FaissRetriever

        result = FaissRetriever(vectorstore=store).search(query, access=access, k=k)
        return replace(result, backend=self.backend)


def _reciprocal_rank_fusion(
    results: Sequence[RetrievalResult], *, k: int
) -> List[RetrievalHit]:
    scores: Dict[str, float] = {}
    hits: Dict[str, RetrievalHit] = {}
    best_rank: Dict[str, int] = {}
    for result in results:
        for rank, hit in enumerate(result.hits, start=1):
            key = hit.chunk_id
            scores[key] = scores.get(key, 0.0) + 1.0 / (_RRF_K + rank)
            best_rank[key] = min(best_rank.get(key, rank), rank)
            hits.setdefault(key, hit)
    ordered = sorted(
        scores,
        key=lambda key: (-scores[key], best_rank[key], key),
    )[:k]
    return [
        replace(hits[key], rank=index)
        for index, key in enumerate(ordered, start=1)
    ]


class CompositeRetriever:
    """Fuse the configured corpus retriever with the agent upload retriever."""

    backend = "composite"

    def __init__(self, primary: Any, extra: Any) -> None:
        self.primary = primary
        self.extra = extra
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        first = self.primary.search(query, access=access, k=k)
        try:
            second = self.extra.search(query, access=access, k=k)
        except Exception as exc:  # noqa: BLE001 - the extra source is additive
            # The corpus answer must still be delivered if the agent's own
            # upload index is unavailable; the failure is logged, never hidden.
            LOGGER.warning(
                "Agent knowledge-base retrieval failed (%s); continuing with "
                "the configured corpus.",
                type(exc).__name__,
            )
            second = None
        if second is None or not second.hits:
            self.last_backend = first.backend
            return first
        fused = _reciprocal_rank_fusion([first, second], k=k)
        self.last_backend = self.backend
        return RetrievalResult(
            hits=tuple(fused),
            backend=self.backend,
            requested_k=k,
            candidate_count=first.candidate_count + second.candidate_count,
            denied_count=first.denied_count + second.denied_count,
            policy_version=first.policy_version,
            access_fingerprint=access.fingerprint(),
            fallback_used=first.fallback_used,
            primary_error_category=first.primary_error_category,
        )
