"""Artifact-aware knowledge-base tool and runtime factory."""

from __future__ import annotations

import logging
from typing import Any, Dict, Literal, Sequence, Tuple

from langchain_core.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field

from .citations import build_citations, format_context, retrieval_summary
from .retrieval import (
    FaissRetriever,
    SearchRetriever,
    build_retriever,
    timed_search,
)
from .settings import ConfigurationError, RagSettings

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
    """Return readable context plus machine-readable citations."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str = TOOL_NAME
    description: str = TOOL_DESCRIPTION
    args_schema: type[BaseModel] = KBToolInput
    response_format: Literal["content_and_artifact"] = "content_and_artifact"

    retriever: Any
    k: int = 4
    tenant_id: str = "demo"
    acl_tags: Tuple[str, ...] = ("employee",)

    def _run(self, query: str) -> Tuple[str, Dict[str, Any]]:
        hits, latency_ms = timed_search(
            self.retriever,
            query,
            k=self.k,
            tenant_id=self.tenant_id,
            acl_tags=self.acl_tags,
        )
        citations = build_citations(hits)
        backend = getattr(
            self.retriever, "last_backend", getattr(self.retriever, "backend", "unknown")
        )
        retrieval = retrieval_summary(
            hits, backend=backend, k=self.k, latency_ms=latency_ms
        )
        content = format_context(hits)
        return content, {
            "query": query,
            "citations": citations,
            "retrieval": retrieval,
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
    tenant_id: str = "demo",
    acl_tags: Sequence[str] = ("employee",),
) -> KnowledgeBaseTool:
    """Build the KB tool around either a RAG retriever or the legacy FAISS one."""

    if isinstance(retriever, KnowledgeBaseTool):
        return retriever
    return KnowledgeBaseTool(
        retriever=_wrap_retriever(retriever),
        k=max(1, min(20, int(k))),
        tenant_id=tenant_id,
        acl_tags=tuple(acl_tags),
    )


def build_runtime_kb_tool(
    faiss_vectorstore: Any,
    *,
    settings: RagSettings | None = None,
) -> KnowledgeBaseTool:
    """Select FAISS or pgvector at runtime, retaining a safe FAISS fallback."""

    if settings is None:
        try:
            settings = RagSettings.from_env()
        except ConfigurationError as exc:
            LOGGER.warning(
                "Invalid RAG configuration; using FAISS defaults: %s", exc
            )
            settings = RagSettings()

    if settings.retrieval_backend == "faiss":
        return build_kb_tool(
            FaissRetriever(vectorstore=faiss_vectorstore),
            k=settings.k,
            tenant_id=settings.tenant_id,
            acl_tags=settings.acl_tags,
        )

    try:
        retriever = build_retriever(
            settings, faiss_vectorstore=faiss_vectorstore
        )
        return build_kb_tool(
            retriever,
            k=settings.k,
            tenant_id=settings.tenant_id,
            acl_tags=settings.acl_tags,
        )
    except Exception as exc:
        if not settings.fallback_enabled:
            raise
        LOGGER.warning(
            "pgvector retriever unavailable; using FAISS fallback: %s",
            type(exc).__name__,
        )
        return build_kb_tool(
            FaissRetriever(vectorstore=faiss_vectorstore),
            k=settings.k,
            tenant_id=settings.tenant_id,
            acl_tags=settings.acl_tags,
        )
