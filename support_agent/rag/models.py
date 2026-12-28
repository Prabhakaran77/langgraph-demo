"""RAG models shared by ingestion, retrieval, and citations."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .access import RETRIEVAL_POLICY_VERSION, DocumentAccess


@dataclass(frozen=True)
class ManifestDefaults:
    tenant_id: str = "demo"
    acl_tags: Tuple[str, ...] = ("employee",)
    owner: str = "IT Support"
    language: str = "en"


@dataclass(frozen=True)
class DocumentSpec:
    id: str
    title: str
    source: str
    source_type: str
    version: str
    owner: str = "IT Support"
    tenant_id: str = "demo"
    acl_tags: Tuple[str, ...] = ("employee",)
    tags: Tuple[str, ...] = ()
    synthetic: bool = True
    language: str = "en"
    checksum: str = ""
    path: Optional[Path] = None

    @property
    def version_id(self) -> str:
        return f"{self.id}@{self.version}"


@dataclass(frozen=True)
class TextBlock:
    text: str
    page: Optional[int] = None
    section: str = "Document"
    headings: Tuple[str, ...] = ()
    has_table: bool = False
    table_count: int = 0


@dataclass(frozen=True)
class LoadedDocument:
    spec: DocumentSpec
    blocks: Tuple[TextBlock, ...]
    checksum: str


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    document_id: str
    version: str
    title: str
    ordinal: int
    content: str
    page: Optional[int]
    section: str
    token_estimate: int
    strategy: str
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RetrievalHit:
    chunk_id: str
    document_id: str
    title: str
    version: str
    content: str
    document_access: DocumentAccess
    page: Optional[int] = None
    section: str = ""
    score: Optional[float] = None
    rank: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    backend: str = ""

    def citation(self, *, snippet_chars: int = 240) -> Dict[str, Any]:
        snippet = " ".join((self.content or "").split())
        if len(snippet) > snippet_chars:
            snippet = snippet[: max(0, snippet_chars - 1)].rstrip() + "…"
        citation: Dict[str, Any] = {
            "document_id": self.document_id,
            "title": self.title,
            "version": self.version,
            "chunk_id": self.chunk_id,
            "snippet": snippet,
        }
        if self.page is not None:
            citation["page"] = self.page
        if self.section:
            citation["section"] = self.section
        if self.score is not None:
            citation["score"] = round(float(self.score), 4)
        return citation


@dataclass(frozen=True)
class RetrievalOutcome:
    hits: List[RetrievalHit]
    query: str
    backend: str
    k: int
    latency_ms: float
    zero_hit: bool


@dataclass(frozen=True)
class RetrievalResult:
    """An authorization-scoped retrieval page.

    Every hit in ``hits`` has already passed tenant and ACL authorization for
    the request identified by ``access_fingerprint``.
    """

    hits: Tuple[RetrievalHit, ...]
    backend: str
    requested_k: int
    candidate_count: int
    denied_count: int
    policy_version: str = RETRIEVAL_POLICY_VERSION
    access_fingerprint: str = ""
    fallback_used: bool = False
    primary_error_category: str = ""
    rerank: Optional[Dict[str, Any]] = None

    @property
    def zero_hit(self) -> bool:
        return not self.hits
