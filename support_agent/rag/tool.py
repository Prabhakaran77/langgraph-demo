"""Artifact-aware knowledge-base tool and runtime factory."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Literal, Optional, Sequence, Tuple

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field

from .access import (
    RetrievalAuthorizationError,
    authorize_document,
    require_access,
)
from .citations import (
    build_citations,
    format_context,
    retrieval_summary,
    wrap_untrusted_context,
)
from .retrieval import (
    FaissRetriever,
    SearchRetriever,
    build_retriever,
    timed_search,
)
from .settings import RagSettings

LOGGER = logging.getLogger(__name__)

TOOL_NAME = "search_vpn_knowledge_base"
TOOL_DESCRIPTION = (
    "Search Acme Corp's internal VPN knowledge base for installation steps, "
    "troubleshooting, configuration details, access policy, and resolution "
    "notes. Returns cited source context."
)


class KBToolInput(BaseModel):
    query: str = Field(
        ...,
        description="A focused natural-language VPN support question.",
    )


class KnowledgeBaseTool(BaseTool):
    """Return authorized readable context plus machine-readable citations."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str = TOOL_NAME
    description: str = TOOL_DESCRIPTION
    args_schema: type[BaseModel] = KBToolInput
    response_format: Literal["content_and_artifact"] = "content_and_artifact"

    retriever: Any
    k: int = 4
    cache: Any = None

    def _run(
        self,
        query: str,
        config: RunnableConfig,
    ) -> Tuple[str, Dict[str, Any]]:
        access = require_access(config)
        cache_hit = False
        cached = self.cache.get(access, query, self.k) if self.cache else None
        if cached is not None:
            result = cached
            latency_ms = 0.0
            cache_hit = True
        else:
            result, latency_ms = timed_search(
                self.retriever,
                query,
                access=access,
                k=self.k,
            )
            if self.cache is not None:
                self.cache.put(access, query, self.k, result)
        # Defense in depth: the retriever already authorized these hits, but
        # the tool boundary never trusts a backend's claim without re-checking.
        for hit in result.hits:
            decision = authorize_document(hit.document_access, access)
            if not decision.allowed:
                raise RetrievalAuthorizationError(
                    "knowledge-base result failed authorization"
                )

        citations = build_citations(result.hits)
        backend = getattr(
            self.retriever, "last_backend", getattr(self.retriever, "backend", "unknown")
        )
        retrieval = retrieval_summary(
            result.hits, backend=backend, k=result.requested_k, latency_ms=latency_ms
        )
        retrieval.update(
            {
                "policy_version": result.policy_version,
                "authorized_hit_count": len(result.hits),
                "candidate_count": result.candidate_count,
                "denied_count": result.denied_count,
                "fallback_used": result.fallback_used,
                "primary_error_category": result.primary_error_category,
            }
        )
        if cache_hit:
            retrieval["cache_hit"] = True
        rerank = getattr(result, "rerank", None)
        if rerank:
            retrieval["rerank"] = dict(rerank)
        iterations = getattr(result, "iterations", None)
        if iterations is not None:
            retrieval["iterative"] = {
                "enabled": True,
                "stopping_reason": str(getattr(result, "stopping_reason", "")),
                "iterations": list(iterations),
                "assessments": list(getattr(result, "assessments", ()) or ()),
                "queries": list(getattr(result, "queries", ()) or ()),
                "sources": list(getattr(result, "sources", ()) or ()),
            }
        content = wrap_untrusted_context(format_context(result.hits))
        return content, {
            "query": query,
            "citations": citations,
            "retrieval": retrieval,
            "authorization": {
                "policy_version": result.policy_version,
                "access_fingerprint": result.access_fingerprint,
                "authorized_hit_count": len(result.hits),
                "denied_count": result.denied_count,
                "backend": backend,
                "fallback_used": result.fallback_used,
            },
        }


def _wrap_retriever(
    retriever: Any,
) -> SearchRetriever:
    if hasattr(retriever, "search") and hasattr(retriever, "backend"):
        return retriever
    return FaissRetriever(retriever=retriever)


def build_kb_tool(
    retriever: Any,
    *,
    k: int = 4,
    cache: Any = None,
) -> KnowledgeBaseTool:
    """Build the KB tool around either a RAG retriever or the legacy FAISS one.

    ``cache`` is optional and must be an access-scoped cache such as
    :class:`~support_agent.rag.advanced.ContextCache`; it is disabled by
    default so a fresh retrieval failure is never hidden by cached data.
    """

    if isinstance(retriever, KnowledgeBaseTool):
        return retriever
    return KnowledgeBaseTool(
        retriever=_wrap_retriever(retriever),
        k=max(1, min(20, int(k))),
        cache=cache,
    )


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def build_iterative_kb_tool(
    base_retriever: Any,
    *,
    k: int = 4,
    include_ticket_history: bool = True,
    max_rounds: int = 3,
    okf_bundle: Optional[str | Path] = None,
    extra_sources: Sequence[Any] = (),
) -> KnowledgeBaseTool:
    """Wrap one or more authorized sources in the iterative RAG loop.

    Ticket history is an authorized second source: its own employee/admin
    scoping is applied before the iterative pipeline re-authorizes every hit.
    An optional OKF bundle is loaded as another source; a configured but
    unreadable bundle is a startup error, never a silent fallback.
    """

    from .iterative import (
        IterativeRagConfig,
        IterativeRagPipeline,
        TicketHistoryRetriever,
    )
    from .okf import OKFRetriever

    sources: list[Any] = [_wrap_retriever(base_retriever)]
    if include_ticket_history:
        sources.append(TicketHistoryRetriever())
    if okf_bundle:
        sources.append(OKFRetriever(okf_bundle))
    sources.extend(extra_sources)
    pipeline = IterativeRagPipeline(
        sources,
        config=IterativeRagConfig(max_rounds=max(1, int(max_rounds))),
    )
    return build_kb_tool(pipeline, k=k)


def build_runtime_kb_tool(
    faiss_vectorstore: Any,
    *,
    settings: RagSettings | None = None,
    extra_retriever: Any = None,
    rerank_llm: Any = None,
    rerank_cross_encoder: Any = None,
) -> KnowledgeBaseTool:
    """Select FAISS or pgvector at runtime.

    Configuration/startup failures are never converted into a silent FAISS
    fallback.  A fallback adapter is only used when the settings explicitly
    enable it and both backends were constructed successfully.

    ``extra_retriever`` adds another authorized source (for example the agent's
    own uploaded documents) and fuses its hits with the configured corpus.

    When ``settings.rerank_enabled`` is true, the selected retriever (after any
    composite fusion) retrieves ``settings.retrieval_top_k`` candidates and a
    configurable reranker returns at most ``settings.rerank_top_n`` hits.  LLM
    and neural cross-encoder backends are injected via ``rerank_llm`` and
    ``rerank_cross_encoder``; unavailable backends are reported as a labeled
    deterministic lexical fallback.

    ``NEXUS_ITERATIVE_RAG=1`` wraps the selected backend in the bounded
    retrieve → assess → refine loop and adds authorized ticket history.
    ``NEXUS_OKF_BUNDLE=<dir>`` adds a validated OKF v0.3 bundle as an
    additional source and enables the iterative loop automatically.
    ``NEXUS_RAG_CACHE=1`` adds a bounded access-scoped result cache to the
    ordinary (non-iterative) path; the iterative pipeline has its own cache.
    """

    if settings is None:
        settings = RagSettings.from_env()

    if settings.retrieval_backend == "faiss":
        base_retriever: Any = FaissRetriever(vectorstore=faiss_vectorstore)
    else:
        base_retriever = build_retriever(
            settings,
            faiss_vectorstore=faiss_vectorstore,
            rerank=False,
        )
    if extra_retriever is not None:
        from .agent_kb import CompositeRetriever

        base_retriever = CompositeRetriever(base_retriever, extra_retriever)
    if settings.rerank_enabled:
        from .reranking import build_reranking_retriever

        base_retriever = build_reranking_retriever(
            base_retriever,
            settings,
            cross_encoder=rerank_cross_encoder,
            llm=rerank_llm,
        )
    output_k = (
        settings.rerank_top_n if settings.rerank_enabled else settings.k
    )

    okf_bundle = (os.getenv("NEXUS_OKF_BUNDLE") or "").strip()
    if _env_flag("NEXUS_ITERATIVE_RAG") or okf_bundle:
        return build_iterative_kb_tool(
            base_retriever,
            k=output_k,
            include_ticket_history=_env_flag(
                "NEXUS_TICKET_HISTORY_RAG", default=True
            ),
            max_rounds=int(os.getenv("NEXUS_ITERATIVE_RAG_ROUNDS") or 3),
            okf_bundle=okf_bundle or None,
        )

    cache = None
    if _env_flag("NEXUS_RAG_CACHE"):
        from .advanced import ContextCache

        raw_entries = (os.getenv("NEXUS_RAG_CACHE_ENTRIES") or "128").strip()
        try:
            entries = max(1, min(4096, int(raw_entries)))
        except ValueError:
            entries = 128
        cache = ContextCache(max_entries=entries)
    return build_kb_tool(base_retriever, k=output_k, cache=cache)
