"""Artifact-aware knowledge-base tool and runtime factory."""

from __future__ import annotations

import logging
from typing import Any, Dict, Literal, Tuple

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field

from .access import (
    RetrievalAuthorizationError,
    authorize_document,
    require_access,
)
from .citations import build_citations, format_context, retrieval_summary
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

    def _run(
        self,
        query: str,
        config: RunnableConfig,
    ) -> Tuple[str, Dict[str, Any]]:
        access = require_access(config)
        result, latency_ms = timed_search(
            self.retriever,
            query,
            access=access,
            k=self.k,
        )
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
        content = format_context(result.hits)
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
) -> KnowledgeBaseTool:
    """Build the KB tool around either a RAG retriever or the legacy FAISS one."""

    if isinstance(retriever, KnowledgeBaseTool):
        return retriever
    return KnowledgeBaseTool(
        retriever=_wrap_retriever(retriever),
        k=max(1, min(20, int(k))),
    )


def build_runtime_kb_tool(
    faiss_vectorstore: Any,
    *,
    settings: RagSettings | None = None,
) -> KnowledgeBaseTool:
    """Select FAISS or pgvector at runtime.

    Configuration/startup failures are never converted into a silent FAISS
    fallback.  A fallback adapter is only used when the settings explicitly
    enable it and both backends were constructed successfully.
    """

    if settings is None:
        settings = RagSettings.from_env()

    if settings.retrieval_backend == "faiss":
        return build_kb_tool(
            FaissRetriever(vectorstore=faiss_vectorstore),
            k=settings.k,
        )

    retriever = build_retriever(settings, faiss_vectorstore=faiss_vectorstore)
    return build_kb_tool(retriever, k=settings.k)
