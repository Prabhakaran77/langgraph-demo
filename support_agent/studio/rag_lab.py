"""RAG Studio: uploads, chunk experiments, embeddings, vector store, retrieval.

Every result comes from real local execution: the manifest loader, the existing
chunking strategies, :class:`FakeEmbeddingProvider`, the FAISS docstore/index,
pgvector status, or the configured retriever.  Uploaded content and traces are
process-local and scoped to the caller's access fingerprint.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
import tempfile
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..db import PROJECT_ROOT
from ..rag.access import (
    RETRIEVAL_POLICY_VERSION,
    AccessContextError,
    DocumentAccess,
    RetrievalAccess,
    RetrievalError,
    authorize_document,
    ensure_retrieval_access,
)
from ..rag.advanced import (
    AdvancedRagConfig,
    BM25Index,
    HybridRetriever,
    build_advanced_pipeline,
    decompose_query,
    reciprocal_rank_fusion,
    rerank_hits,
    rewrite_query,
)
from ..rag.chunking import DEFAULT_SIZES, ChunkingError, chunk_document
from ..rag.embedding_lab import (
    OllamaPullRegistry,
    clear_discovery_cache,
    discover_models,
    generate_embeddings,
    influence_analysis,
    similarity_experiment,
    token_representations,
    tokenize_text,
)
from ..rag.embeddings import (
    EmbeddingError,
    FakeEmbeddingProvider,
    OllamaEmbeddingProvider,
    build_embedding_provider,
    validate_embedding_vector,
)
from ..rag.loaders import (
    LoaderError,
    load_document,
    normalize_text,
    pdf_page_diagnostics,
)
from ..rag.manifest import Manifest, ManifestError, load_manifest, sha256_bytes
from ..rag.models import (
    Chunk,
    DocumentSpec,
    LoadedDocument,
    RetrievalHit,
    RetrievalResult,
    TextBlock,
)
from ..rag.reranking import (
    RerankingRetriever,
    RerankStrategyUnavailable,
    build_configured_reranker,
    build_reranker,
    require_strategy_available,
    strategy_availability,
)
from ..rag.retrieval import SearchRetriever, timed_search
from ..rag.settings import (
    SUPPORTED_STRATEGIES,
    ConfigurationError,
    RagSettings,
)
from .errors import StudioBackendError, StudioNotFoundError, StudioRequestError

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_CHARS = 2 * 1024 * 1024
MAX_BATCH_DOCUMENTS = 20
MAX_BATCH_BYTES = 10 * 1024 * 1024
MAX_CHUNK_PREVIEWS = 30
MAX_PREVIEW_CONTENT = 2000
MAX_DETAIL_CHUNKS = 100
MAX_DETAIL_TEXT_CHARS = 200_000
DEFAULT_EMBEDDING_DIMENSIONS = [128, 384, 1536]
ALLOWED_UPLOAD_EXTENSIONS = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
    ".txt": "text",
    ".pdf": "pdf",
}
MANIFEST_PATH = PROJECT_ROOT / "corpus" / "manifest.yaml"
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")
_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class UploadStageError(StudioRequestError):
    """Upload validation/processing failure that carries the measured stages."""

    def __init__(self, message: str, lifecycle: Sequence[Mapping[str, Any]]) -> None:
        super().__init__(message)
        self.lifecycle = tuple(dict(stage) for stage in lifecycle)


class _Lifecycle:
    """Measure real ingestion stages for one uploaded document.

    Only measured values are recorded: a stage is ``running`` while it executes,
    ``completed`` when it returns, ``failed`` with the sanitized error message
    when it raises, or ``skipped`` with an explicit reason.
    """

    def __init__(self) -> None:
        self.stages: List[Dict[str, Any]] = []
        self._active: Optional[Dict[str, Any]] = None
        self._started = time.perf_counter()

    def start(self, stage: str) -> None:
        if self._active is not None:
            self.complete()
        self._active = {
            "stage": str(stage or "").strip()[:40],
            "status": "running",
            "started_at": _now_iso(),
            "ended_at": None,
            "duration_ms": None,
            "detail": "",
            "warnings": [],
            "error": None,
            "_started": time.perf_counter(),
        }

    def complete(
        self, detail: str = "", warnings: Optional[Sequence[str]] = None
    ) -> None:
        if self._active is None:
            return
        stage = self._active
        stage["status"] = "completed"
        stage["ended_at"] = _now_iso()
        stage["duration_ms"] = round(
            (time.perf_counter() - stage.pop("_started")) * 1000, 2
        )
        stage["detail"] = str(detail)[:500]
        if warnings:
            stage["warnings"] = [str(item)[:300] for item in warnings]
        self.stages.append(stage)
        self._active = None

    def fail(self, message: str) -> None:
        if self._active is None:
            return
        stage = self._active
        stage["status"] = "failed"
        stage["ended_at"] = _now_iso()
        stage["duration_ms"] = round(
            (time.perf_counter() - stage.pop("_started")) * 1000, 2
        )
        stage["error"] = str(message)[:300]
        self.stages.append(stage)
        self._active = None

    def skip(self, stage: str, reason: str) -> None:
        if self._active is not None:
            self.complete()
        self.stages.append(
            {
                "stage": str(stage or "").strip()[:40],
                "status": "skipped",
                "started_at": None,
                "ended_at": None,
                "duration_ms": None,
                "detail": "",
                "warnings": [],
                "error": None,
                "reason": str(reason)[:300],
            }
        )

    def snapshot(self) -> Tuple[Dict[str, Any], ...]:
        return tuple(dict(stage) for stage in self.stages)

    def durations(self) -> Dict[str, Any]:
        by_name = {
            str(stage.get("stage")): stage.get("duration_ms")
            for stage in self.stages
        }
        return {
            "parse_ms": by_name.get("parsed"),
            "chunk_ms": by_name.get("chunked"),
            "total_ms": round((time.perf_counter() - self._started) * 1000, 2),
        }



def _safe_filename(value: Any) -> str:
    name = Path(str(value or "").strip()).name
    name = _SAFE_NAME.sub("_", name).strip(" .")
    if not name or len(name) > 160:
        raise StudioRequestError("filename must be a non-empty file name (max 160).")
    return name


def _public_spec(spec: DocumentSpec) -> Dict[str, Any]:
    size = 0
    try:
        if spec.path is not None and spec.path.exists():
            size = int(spec.path.stat().st_size)
    except OSError:
        size = 0
    return {
        "id": spec.id,
        "document_id": spec.id,
        "title": spec.title,
        "source": spec.source,
        "source_type": spec.source_type,
        "version": spec.version,
        "owner": spec.owner,
        "tenant_id": spec.tenant_id,
        "acl_tags": list(spec.acl_tags),
        "tags": list(spec.tags),
        "synthetic": bool(spec.synthetic),
        "language": spec.language,
        "checksum": spec.checksum,
        "size_bytes": size or None,
    }


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(v * v for v in left))
    right_norm = math.sqrt(sum(v * v for v in right))
    if left_norm <= 0 or right_norm <= 0:
        return 0.0
    return round(max(-1.0, min(1.0, dot / (left_norm * right_norm))), 6)


def _vector_norm(vector: Sequence[float]) -> float:
    return round(math.sqrt(sum(v * v for v in vector)), 6)


@dataclass
class UploadedDocument:
    document_id: str
    filename: str
    title: str
    source_type: str
    loaded: LoadedDocument
    chunks: List[Chunk]
    uploaded_at: str
    size_bytes: int
    access_fingerprint: str
    tenant_id: str
    acl_tags: Tuple[str, ...]
    lifecycle: Tuple[Dict[str, Any], ...] = ()
    page_count: int = 0
    sections: Tuple[str, ...] = ()
    embedding: Dict[str, Any] = field(default_factory=dict)
    indexing: Dict[str, Any] = field(default_factory=dict)
    durations: Dict[str, Any] = field(default_factory=dict)
    raw_text_sample: str = ""
    chunk_config: Dict[str, Any] = field(default_factory=dict)
    chunks_updated_at: str = ""
    workflow_embedding: Dict[str, Any] = field(default_factory=dict)
    session_vectors: List[Dict[str, Any]] = field(default_factory=list)
    revision: int = 1
    active_version_id: str = "v1"
    versions: List[Dict[str, Any]] = field(default_factory=list)
    processing_history: List[Dict[str, Any]] = field(default_factory=list)
    _version_states: Dict[str, Dict[str, Any]] = field(
        default_factory=dict, repr=False
    )

    def public(self) -> Dict[str, Any]:
        sections = list(self.sections)
        extracted_chars = sum(len(block.text) for block in self.loaded.blocks)
        extracted_tokens = sum(
            max(1, len(block.text) // 4) for block in self.loaded.blocks
        )
        return {
            "id": self.document_id,
            "document_id": self.document_id,
            "filename": self.filename,
            "title": self.title,
            "source_type": self.source_type,
            "version": self.loaded.spec.version,
            "tenant_id": self.tenant_id,
            "acl_tags": list(self.acl_tags),
            "tags": list(self.loaded.spec.tags),
            "synthetic": True,
            "language": self.loaded.spec.language,
            "checksum": self.loaded.checksum,
            "size_bytes": self.size_bytes,
            "uploaded_at": self.uploaded_at,
            "block_count": len(self.loaded.blocks),
            "extracted_chars": extracted_chars,
            "extracted_token_estimate": extracted_tokens,
            "chunk_count": len(self.chunks),
            "token_estimate": sum(chunk.token_estimate for chunk in self.chunks),
            "chunking": (
                dict(self.chunk_config)
                if self.chunk_config
                else {
                    "status": "not_run",
                    "active_strategy": None,
                    "chunk_count": 0,
                    "updated_at": None,
                }
            ),
            "vector_count": len(self.session_vectors),
            "page_count": self.page_count,
            "section_count": len(sections),
            "sections": sections[:50],
            "lifecycle": [dict(stage) for stage in self.lifecycle],
            "embedding": dict(self.embedding),
            "indexing": dict(self.indexing),
            "durations": dict(self.durations),
            "revision": int(self.revision or 1),
            "active_version_id": self.active_version_id or "v1",
            "version_count": len(self.versions) or 1,
            "versions": [dict(item) for item in self.versions],
            "processing_history": [dict(item) for item in self.processing_history],
            "origin": "upload",
            "process_local": True,
        }


class UploadStore:
    """Bounded process-local store of uploaded documents by access fingerprint."""

    def __init__(
        self,
        max_documents_per_access: int = 20,
        max_total: int = 200,
        *,
        temp_dir_path: Optional[Path] = None,
    ):
        self.max_documents_per_access = max(1, int(max_documents_per_access))
        self.max_total = max(1, int(max_total))
        self._documents: Dict[str, List[UploadedDocument]] = {}
        self._temp_paths: Dict[str, set[Path]] = {}
        self._lock = threading.RLock()
        self._temp_dir: Optional[Path] = (
            Path(temp_dir_path) if temp_dir_path is not None else None
        )

    def export_state(self) -> Dict[str, Any]:
        """Return a pickle-safe snapshot of every caller-scoped document."""

        with self._lock:
            return {
                "documents": {
                    fingerprint: list(documents)
                    for fingerprint, documents in self._documents.items()
                }
            }

    def import_state(self, state: Mapping[str, Any]) -> int:
        """Restore a snapshot produced by :meth:`export_state`."""

        documents = dict(state.get("documents") or {}) if state else {}
        with self._lock:
            self._documents = {
                str(fingerprint): list(items)
                for fingerprint, items in documents.items()
            }
            self._temp_paths = {}
            for fingerprint, items in self._documents.items():
                for document in items:
                    self._register_temp_path_locked(fingerprint, document)
        return sum(len(items) for items in self._documents.values())

    def all_documents(self) -> List[UploadedDocument]:
        """Return every stored document across access contexts (read-only copies)."""

        with self._lock:
            return [
                document
                for documents in self._documents.values()
                for document in documents
            ]

    def temp_dir(self) -> Path:
        with self._lock:
            if self._temp_dir is None:
                self._temp_dir = Path(
                    tempfile.mkdtemp(prefix="nexus-studio-uploads-")
                )
            else:
                self._temp_dir.mkdir(parents=True, exist_ok=True)
            return self._temp_dir

    def _owned_temp_path(self, document: UploadedDocument) -> Optional[Path]:
        spec = getattr(document.loaded, "spec", None)
        raw_path = getattr(spec, "path", None)
        if raw_path is None:
            return None
        path = Path(raw_path)
        try:
            path.resolve().relative_to(self.temp_dir().resolve())
        except (OSError, ValueError):
            return None
        return path

    def _register_temp_path_locked(
        self, fingerprint: str, document: UploadedDocument
    ) -> None:
        path = self._owned_temp_path(document)
        if path is not None:
            self._temp_paths.setdefault(fingerprint, set()).add(path)

    def _discard_temp_path_locked(
        self, fingerprint: str, document: UploadedDocument
    ) -> None:
        path = self._owned_temp_path(document)
        if path is None:
            return
        paths = self._temp_paths.get(fingerprint)
        if paths is not None:
            paths.discard(path)
            if not paths:
                self._temp_paths.pop(fingerprint, None)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def add(
        self,
        access: RetrievalAccess,
        document: UploadedDocument,
    ) -> UploadedDocument:
        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        if document.access_fingerprint != fingerprint:
            raise ValueError("upload access fingerprint mismatch")
        with self._lock:
            items = self._documents.setdefault(fingerprint, [])
            items.insert(0, document)
            self._register_temp_path_locked(fingerprint, document)
            for evicted in items[self.max_documents_per_access :]:
                self._discard_temp_path_locked(fingerprint, evicted)
            del items[self.max_documents_per_access :]
            if not items:
                self._documents.pop(fingerprint, None)
            total = sum(len(value) for value in self._documents.values())
            while total > self.max_total:
                oldest_key = next(
                    (
                        key
                        for key, values in self._documents.items()
                        if values and key != fingerprint
                    ),
                    fingerprint,
                )
                victims = self._documents.get(oldest_key) or []
                if not victims:
                    break
                if oldest_key == fingerprint and len(victims) <= 1:
                    break
                evicted = victims.pop()
                self._discard_temp_path_locked(oldest_key, evicted)
                if not victims:
                    self._documents.pop(oldest_key, None)
                total -= 1
        return document

    def list_for_access(self, access_fingerprint: str) -> List[UploadedDocument]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return []
        with self._lock:
            return list(self._documents.get(fingerprint, []))

    def get_for_access(
        self, access_fingerprint: str, document_id: str
    ) -> Optional[UploadedDocument]:
        for document in self.list_for_access(access_fingerprint):
            if document.document_id == document_id:
                return document
        return None

    def delete_for_access(self, access_fingerprint: str) -> Dict[str, Any]:
        """Remove every upload and derived artifact owned by one fingerprint."""

        fingerprint = str(access_fingerprint or "").strip()
        removed = {
            "documents": 0,
            "extracted_documents": 0,
            "chunks": 0,
            "embeddings": 0,
            "vectors": 0,
            "temp_files_removed": 0,
        }
        errors: List[str] = []
        if not fingerprint:
            return {"cleared": True, "removed": removed, "errors": errors}
        with self._lock:
            documents = list(self._documents.pop(fingerprint, []) or [])
            paths = set(self._temp_paths.pop(fingerprint, set()) or set())
            for document in documents:
                owned = self._owned_temp_path(document)
                if owned is not None:
                    paths.add(owned)
            removed["documents"] = len(documents)
            removed["extracted_documents"] = len(documents)
            removed["chunks"] = sum(len(item.chunks) for item in documents)
            removed["embeddings"] = sum(
                1 for item in documents if item.workflow_embedding
            )
            removed["vectors"] = sum(
                len(item.session_vectors) for item in documents
            )
        for path in sorted(paths, key=str):
            try:
                existed = path.exists()
                path.unlink(missing_ok=True)
                if existed:
                    removed["temp_files_removed"] += 1
            except OSError:
                errors.append("A temporary uploaded file could not be removed.")
        if len(errors) > 1:
            errors = [errors[0]]
        return {"cleared": not errors, "removed": removed, "errors": errors}

    def delete_document_for_access(
        self,
        access_fingerprint: str,
        document_id: str,
        *,
        confirm: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Remove one caller-owned upload and every derived artifact."""

        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint or not str(document_id or "").strip():
            return None
        if not confirm:
            raise StudioRequestError(
                "Deleting a document requires explicit confirmation."
            )
        target_id = str(document_id).strip()
        removed: Dict[str, Any] = {}
        paths: set[Path] = set()
        with self._lock:
            items = list(self._documents.get(fingerprint, []) or [])
            target = next(
                (item for item in items if item.document_id == target_id), None
            )
            if target is None:
                return None
            items = [item for item in items if item.document_id != target_id]
            if items:
                self._documents[fingerprint] = items
            else:
                self._documents.pop(fingerprint, None)
            for version_state in (getattr(target, "_version_states", {}) or {}).values():
                loaded_state = version_state.get("loaded")
                spec = getattr(loaded_state, "spec", None)
                raw_path = getattr(spec, "path", None)
                if raw_path is not None:
                    try:
                        path = Path(raw_path)
                        path.resolve().relative_to(self.temp_dir().resolve())
                        paths.add(path)
                    except (OSError, ValueError):
                        pass
            current_path = self._owned_temp_path(target)
            if current_path is not None:
                paths.add(current_path)
            owned_set = self._temp_paths.get(fingerprint)
            if owned_set is not None:
                for path in list(paths):
                    owned_set.discard(path)
                if not owned_set:
                    self._temp_paths.pop(fingerprint, None)
            batch_count = len(list(getattr(target, "_version_states", {}) or {}))
            removed = {
                "documents": 1,
                "extracted_documents": 1,
                "chunks": sum(
                    len(state.get("chunks") or [])
                    for state in (getattr(target, "_version_states", {}) or {}).values()
                )
                or len(target.chunks),
                "embeddings": sum(
                    1
                    for state in (getattr(target, "_version_states", {}) or {}).values()
                    if state.get("workflow_embedding")
                )
                or (1 if target.workflow_embedding else 0),
                "vectors": sum(
                    len(state.get("session_vectors") or [])
                    for state in (getattr(target, "_version_states", {}) or {}).values()
                )
                or len(target.session_vectors),
                "versions": max(1, len(target.versions), batch_count),
            }
        temp_removed = 0
        errors: List[str] = []
        for path in sorted(paths, key=str):
            try:
                existed = path.exists()
                path.unlink(missing_ok=True)
                if existed:
                    temp_removed += 1
            except OSError:
                errors.append("A temporary uploaded file could not be removed.")
        removed["temp_files_removed"] = temp_removed
        return {
            "document_id": target_id,
            "removed": removed,
            "errors": errors,
            "cleared": not errors,
        }

    def clear(self) -> None:
        with self._lock:
            paths = {
                path
                for values in self._temp_paths.values()
                for path in values
            }
            self._documents.clear()
            self._temp_paths.clear()
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


class _StoredHitsRetriever:
    """Replay already-retrieved, authorized Studio hits without re-querying."""

    backend = "studio-retained-candidates"

    def __init__(self, hits: Sequence[RetrievalHit]) -> None:
        self.hits = list(hits)
        self.last_backend = self.backend

    def search(
        self, query: str, *, access: RetrievalAccess, k: int = 4
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        authorized = [
            hit
            for hit in self.hits
            if getattr(hit, "document_access", None) is not None
            and authorize_document(hit.document_access, access).allowed
        ]
        requested = max(1, int(k))
        return RetrievalResult(
            hits=tuple(authorized[:requested]),
            backend=self.backend,
            requested_k=requested,
            candidate_count=len(self.hits),
            denied_count=len(self.hits) - len(authorized),
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class _UploadRetriever:
    """BM25 lexical retriever over the caller's own uploaded chunks."""

    backend = "uploads-bm25"

    def __init__(self, hits: Sequence[RetrievalHit]):
        self.hits = list(hits)
        self.index = BM25Index(self.hits) if self.hits else None
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        hits = (
            self.index.search(query, access=access, k=k)
            if self.index is not None
            else []
        )
        self.last_backend = self.backend
        return RetrievalResult(
            hits=tuple(hits),
            backend=self.backend,
            requested_k=k,
            candidate_count=len(self.hits),
            denied_count=0,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


def _embed_query_for_stored_model(
    *,
    provider: str,
    model: str,
    model_id: str,
    dimensions: int,
    query: str,
) -> Tuple[List[float], Dict[str, Any]]:
    """Embed a query with the exact model stored beside document vectors."""

    requested_dimensions = (
        None if provider in {"ollama", "sentence_transformers"} else dimensions
    )
    try:
        result = generate_embeddings(
            provider,
            model,
            [query],
            dimensions=requested_dimensions,
        )
    except (EmbeddingError, ValueError) as exc:
        raise StudioBackendError(
            f"Query embedding failed for {model_id}: {exc}. "
            "No fake-hash or lexical fallback was used."
        ) from exc
    if (
        result.get("provider") != provider
        or result.get("model") != model
        or result.get("model_id") != model_id
    ):
        raise StudioBackendError(
            "The query embedding model did not match the model stored "
            "with this document's vectors."
        )
    if int(result.get("dimensions") or 0) != dimensions:
        raise StudioBackendError(
            "The query embedding dimension did not match the dimensions "
            "of this document's stored vectors."
        )
    try:
        vector = validate_embedding_vector(
            result["vectors"][0],
            provider="The query embedding provider",
            expected_dimensions=dimensions,
        )
    except EmbeddingError as exc:
        raise StudioBackendError(str(exc)) from exc
    info = {
        "available": True,
        "backend": provider,
        "model": result["model"],
        "model_id": result["model_id"],
        "dimensions": dimensions,
        "vector_preview": result["vector_previews"][0],
        "latency_ms": result["latency_ms"],
        "note": (
            f"Query embedded with the same stored model ({model_id}) using "
            f"{dimensions} dimensions."
        ),
    }
    return vector, info


class _UploadVectorRetriever:
    """Semantic retriever over stored session vectors for caller uploads."""

    backend = "uploads-semantic"

    def __init__(
        self,
        hits: Sequence[RetrievalHit],
        records: Mapping[str, Sequence[float]],
        *,
        provider: str,
        model: str,
        model_id: str,
        dimensions: int,
    ):
        self.hits = list(hits)
        self.provider = provider
        self.model = model
        self.model_id = model_id
        self.dimensions = int(dimensions)
        if self.dimensions <= 0:
            raise StudioBackendError(
                "Stored session embeddings report no vector dimensions."
            )
        self.records: Dict[str, List[float]] = {}
        for key, vector in records.items():
            try:
                validated = validate_embedding_vector(
                    list(vector),
                    provider="Stored session embedding",
                    expected_dimensions=self.dimensions,
                )
            except EmbeddingError as exc:
                raise StudioBackendError(
                    f"Stored session vector is invalid ({key}): {exc}"
                ) from exc
            self.records[str(key)] = validated
        self.last_backend = self.backend
        self.last_embedding: Dict[str, Any] = {}

    def _query_vector(self, query: str) -> List[float]:
        vector, info = _embed_query_for_stored_model(
            provider=self.provider,
            model=self.model,
            model_id=self.model_id,
            dimensions=self.dimensions,
            query=query,
        )
        self.last_embedding = info
        return vector

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        k = max(1, min(20, int(k or 4)))
        vector = self._query_vector(query)
        ranked: List[tuple[float, RetrievalHit]] = []
        for hit in self.hits:
            decision = authorize_document(hit.document_access, access)
            if not decision.allowed:
                continue
            stored = self.records.get(hit.chunk_id)
            if stored is None:
                continue
            if len(stored) != len(vector):
                raise StudioBackendError(
                    "Stored session vector dimensions do not match the query "
                    "embedding dimensions."
                )
            ranked.append((_cosine(vector, stored), hit))
        ranked.sort(key=lambda item: item[0], reverse=True)
        self.last_backend = self.backend
        results = [
            replace(
                hit,
                score=round(score, 6),
                rank=rank,
                backend=self.backend,
            )
            for rank, (score, hit) in enumerate(ranked[:k], start=1)
        ]
        return RetrievalResult(
            hits=tuple(results),
            backend=self.backend,
            requested_k=k,
            candidate_count=len(ranked),
            denied_count=0,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class _PgUploadVectorRetriever:
    """Semantic retriever over persisted PostgreSQL/pgvector upload records."""

    backend = "pgvector-upload"

    def __init__(
        self,
        store: Any,
        *,
        provider: str,
        model: str,
        model_id: str,
        dimensions: int,
        document_id: str,
    ) -> None:
        self.store = store
        self.provider = provider
        self.model = model
        self.model_id = model_id
        self.dimensions = int(dimensions)
        self.document_id = str(document_id or "")
        self.last_backend = self.backend
        self.last_embedding: Dict[str, Any] = {}

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        k = max(1, min(20, int(k or 4)))
        vector, info = _embed_query_for_stored_model(
            provider=self.provider,
            model=self.model,
            model_id=self.model_id,
            dimensions=self.dimensions,
            query=query,
        )
        self.last_embedding = info
        hits = self.store.search_upload_vectors(
            vector,
            access=access,
            k=k,
            model=self.model,
            dimensions=self.dimensions,
            document_id=self.document_id or None,
        )
        self.last_backend = self.backend
        return RetrievalResult(
            hits=tuple(hits),
            backend=self.backend,
            requested_k=k,
            candidate_count=len(hits),
            denied_count=0,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class _CombinedRetriever:
    """Fuse configured and upload retrieval results with RRF."""

    backend = "combined"

    def __init__(self, primary: SearchRetriever, uploads: SearchRetriever):
        self.primary = primary
        self.uploads = uploads
        self.last_backend = self.backend

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult:
        first = self.primary.search(query, access=access, k=k)
        second = self.uploads.search(query, access=access, k=k)
        fused = reciprocal_rank_fusion(
            first.hits, second.hits, access=access, k=k
        )
        self.last_backend = self.backend
        return RetrievalResult(
            hits=tuple(fused),
            backend=self.backend,
            requested_k=k,
            candidate_count=first.candidate_count + second.candidate_count,
            denied_count=first.denied_count,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
            fallback_used=first.fallback_used,
            primary_error_category=first.primary_error_category,
        )


def _iter_faiss_vectorstores(retriever: Any) -> List[Any]:
    """Collect any FAISS vectorstores attached to a retriever chain."""

    found: List[Any] = []
    seen: set[int] = set()
    stack = [retriever]
    while stack:
        current = stack.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        vectorstore = getattr(current, "vectorstore", None)
        if vectorstore is not None and not any(
            vectorstore is item for item in found
        ):
            found.append(vectorstore)
        for attribute in ("primary", "fallback", "base"):
            child = getattr(current, attribute, None)
            if child is not None and id(child) not in seen:
                stack.append(child)
    return found


def _metadata_document_access(metadata: Mapping[str, Any]) -> DocumentAccess:
    tenant = metadata.get("tenant_id")
    tags = metadata.get("acl_tags")
    schema_version = metadata.get("metadata_schema_version")
    if not isinstance(tenant, str) or not tenant.strip():
        raise AccessContextError("missing tenant")
    if (
        not isinstance(tags, (list, tuple))
        or isinstance(tags, str)
        or not tags
        or any(not isinstance(tag, str) for tag in tags)
    ):
        raise AccessContextError("missing acl tags")
    try:
        version = int(schema_version)
    except (TypeError, ValueError) as exc:
        raise AccessContextError("missing schema marker") from exc
    if version < 1:
        raise AccessContextError("invalid schema marker")
    if not str(metadata.get("document_id") or "").strip():
        raise AccessContextError("missing document id")
    if not str(metadata.get("chunk_id") or "").strip():
        raise AccessContextError("missing chunk id")
    return DocumentAccess(tenant_id=tenant, acl_tags=tuple(tags))


class StudioRagLab:
    """Real RAG experimentation surface for one Studio service."""

    def __init__(
        self,
        *,
        retriever: Any = None,
        uploads: Optional[UploadStore] = None,
        project_root: Path = PROJECT_ROOT,
        settings: Optional[RagSettings] = None,
        manifest_path: Optional[Path] = None,
        platform: Any = None,
    ) -> None:
        self.retriever = retriever
        self.uploads = uploads or UploadStore()
        self.project_root = Path(project_root)
        self._settings = settings
        self.manifest_path = Path(manifest_path or MANIFEST_PATH)
        self.platform = platform
        self.ollama_pulls = OllamaPullRegistry()
        self._pgvector: Any = None
        self._pgvector_checked = False
        self._pgvector_reason = ""

    # -- settings / manifest helpers --------------------------------------
    def _settings_or_default(self) -> RagSettings:
        if self._settings is not None:
            return self._settings
        try:
            return RagSettings.from_env()
        except (ConfigurationError, ValueError):
            return RagSettings()

    def rerank_strategy_availability(self) -> Dict[str, Any]:
        return strategy_availability(self.platform)

    def _pgvector_store(self) -> Tuple[Optional[Any], str]:
        """Return the persistent upload-vector store, or an honest reason."""

        settings = self._settings_or_default()
        if not settings.database_url:
            return None, "DATABASE_URL is not configured."
        if self._pgvector_checked:
            return self._pgvector, self._pgvector_reason
        self._pgvector_checked = True
        try:
            from ..rag.store import PgVectorStore

            store = PgVectorStore(
                settings.database_url,
                schema=settings.schema,
                dimension=settings.embedding_dim,
            )
            store.migrate()
            self._pgvector = store
            self._pgvector_reason = ""
        except Exception as exc:  # noqa: BLE001 - report availability honestly
            self._pgvector = None
            self._pgvector_reason = (
                f"PostgreSQL/pgvector is unavailable ({type(exc).__name__})."
            )
        return self._pgvector, self._pgvector_reason

    def _load_manifest(self) -> Tuple[Optional[Manifest], str]:
        try:
            return load_manifest(self.manifest_path), ""
        except (ManifestError, OSError) as exc:
            return None, f"Corpus manifest is unavailable ({type(exc).__name__})."

    def corpus_documents(self, access: RetrievalAccess) -> List[DocumentSpec]:
        manifest, _reason = self._load_manifest()
        if manifest is None:
            return []
        accessible: List[DocumentSpec] = []
        for spec in manifest.active_documents:
            try:
                decision = authorize_document(
                    DocumentAccess(spec.tenant_id, spec.acl_tags), access
                )
            except AccessContextError:
                continue
            if decision.allowed:
                accessible.append(spec)
        return accessible

    def corpus_counts(self, access: RetrievalAccess) -> Dict[str, Any]:
        manifest, reason = self._load_manifest()
        documents = self.corpus_documents(access)
        return {
            "available": manifest is not None,
            "reason": reason,
            "accessible_documents": len(documents),
            "uploads": len(self.uploads.list_for_access(access.fingerprint())),
            "manifest_version": manifest.version if manifest is not None else "",
        }

    def _resolve_document(
        self, access: RetrievalAccess, document_id: str
    ) -> Tuple[LoadedDocument, Dict[str, Any]]:
        upload = self.uploads.get_for_access(access.fingerprint(), document_id)
        if upload is not None:
            return upload.loaded, upload.public()
        for spec in self.corpus_documents(access):
            if spec.id != document_id:
                continue
            try:
                loaded = load_document(spec)
            except LoaderError as exc:
                raise StudioRequestError(
                    f"Document could not be loaded: {type(exc).__name__}."
                ) from exc
            return loaded, _public_spec(spec)
        raise StudioNotFoundError("Document not found.")

    # -- document inspection ----------------------------------------------
    def document_detail(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        text_limit: int = 1200,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        loaded, document = self._resolve_document(access, document_id)
        upload = self.uploads.get_for_access(access.fingerprint(), document_id)
        path = loaded.spec.path
        path_available = bool(path is not None and Path(path).exists())
        original_bytes = 0
        if path_available:
            try:
                original_bytes = int(Path(path).stat().st_size)
            except OSError:
                original_bytes = 0
        total_chars = sum(len(block.text) for block in loaded.blocks)
        per_block_limit = max(100, min(20_000, int(text_limit or 1200)))
        remaining_chars = MAX_DETAIL_TEXT_CHARS
        blocks = []
        for index, block in enumerate(loaded.blocks[:120], start=1):
            allowed = max(0, min(per_block_limit, remaining_chars))
            text = block.text[:allowed]
            remaining_chars -= len(text)
            blocks.append(
                {
                    "index": index,
                    "page": block.page,
                    "section": block.section,
                    "headings": list(getattr(block, "headings", ()) or ()),
                    "has_table": bool(getattr(block, "has_table", False)),
                    "table_count": int(getattr(block, "table_count", 0) or 0),
                    "char_count": len(block.text),
                    "token_estimate": max(1, len(block.text) // 4),
                    "text": text,
                    "text_truncated": len(block.text) > len(text),
                }
            )
        pdf_pages: List[Dict[str, Any]] = []
        pdf_error = ""
        if loaded.spec.source_type == "pdf" and path_available:
            try:
                pdf_pages = pdf_page_diagnostics(loaded.spec, Path(path))
            except (LoaderError, OSError) as exc:
                pdf_error = (
                    f"Page diagnostics unavailable ({type(exc).__name__})."
                )
        sections = sorted({block.section for block in loaded.blocks if block.section})
        pages = sorted(
            {block.page for block in loaded.blocks if block.page is not None}
        )
        chunk_previews: List[Dict[str, Any]] = []
        if upload is not None:
            for chunk in upload.chunks[:MAX_DETAIL_CHUNKS]:
                meta = getattr(chunk, "metadata", None) or {}
                content_text = chunk.content
                chunk_meta = {
                    key: meta[key]
                    for key in (
                        "boundary_policy",
                        "offset_scope",
                        "block_index",
                        "char_start",
                        "char_end",
                        "overlap_with_previous",
                        "page_start",
                        "page_end",
                        "pages",
                        "section_start",
                        "section_end",
                        "heading",
                        "headings",
                        "has_table",
                        "table_count",
                        "parent_id",
                        "parent_ordinal",
                        "parent_expanded",
                    )
                    if key in meta
                }
                chunk_previews.append(
                    {
                        "chunk_id": chunk.chunk_id,
                        "ordinal": chunk.ordinal,
                        "page": chunk.page,
                        "section": chunk.section,
                        "char_count": len(content_text),
                        "token_estimate": chunk.token_estimate,
                        "content": content_text[:MAX_PREVIEW_CONTENT],
                        "content_full": (
                            content_text
                            if len(content_text) > MAX_PREVIEW_CONTENT
                            else None
                        ),
                        "content_truncated": len(content_text) > MAX_PREVIEW_CONTENT,
                        "metadata": chunk_meta,
                    }
                )
        return {
            "available": True,
            "document": document,
            "original": {
                "filename": str(
                    document.get("filename") or document.get("source") or ""
                ),
                "source_type": str(document.get("source_type") or ""),
                "size_bytes": document.get("size_bytes") or original_bytes or None,
                "version": str(document.get("version") or ""),
                "checksum": str(document.get("checksum") or loaded.checksum),
                "tenant_id": str(document.get("tenant_id") or ""),
                "acl_tags": list(document.get("acl_tags") or []),
                "path_available": path_available,
            },
            "extracted": {
                "source_type": loaded.spec.source_type,
                "block_count": len(loaded.blocks),
                "total_chars": total_chars,
                "token_estimate": sum(
                    max(1, len(block.text) // 4) for block in loaded.blocks
                ),
            },
            "normalization": {
                "applied": True,
                "original_bytes": original_bytes or None,
                "structured_chars": total_chars,
                "removed_pdf_lines": (
                    sum(item["removed_line_count"] for item in pdf_pages)
                    if pdf_pages
                    else None
                ),
                "page_diagnostics": bool(pdf_pages),
                "original_sample": upload.raw_text_sample if upload else "",
                "note": (
                    "The shared loaders normalize Unicode (NFKC), collapse "
                    "whitespace, and strip navigation/scripts from HTML. PDF "
                    "running headers, footers, and page numbers are removed "
                    "before blocks are built; per-page details are reported "
                    "below when available."
                ),
            },
            "structure": {
                "section_count": len(sections),
                "sections": sections[:100],
                "page_count": len(pages),
                "pages": pages[:200],
                "detected_headings": list(
                    dict.fromkeys(
                        heading
                        for block in loaded.blocks
                        for heading in (getattr(block, "headings", ()) or ())
                    )
                )[:100],
                "table_count": sum(
                    int(getattr(block, "table_count", 0) or 0)
                    for block in loaded.blocks
                ),
                "pages_with_tables": sum(
                    1
                    for block in loaded.blocks
                    if getattr(block, "has_table", False)
                    or int(getattr(block, "table_count", 0) or 0) > 0
                ),
            },
            "blocks": blocks,
            "block_count": len(loaded.blocks),
            "blocks_truncated": len(loaded.blocks) > len(blocks),
            "text_limit": per_block_limit,
            "chunks": chunk_previews,
            "chunk_count": len(upload.chunks) if upload else 0,
            "chunks_truncated": bool(upload and len(upload.chunks) > len(chunk_previews)),
            "lifecycle": [dict(stage) for stage in upload.lifecycle] if upload else [],
            "embedding": dict(upload.embedding) if upload else None,
            "indexing": dict(upload.indexing) if upload else None,
            "durations": dict(upload.durations) if upload else None,
            "pdf_pages": pdf_pages[:60],
            "pdf_pages_truncated": len(pdf_pages) > 60,
            "pdf_error": pdf_error,
            "process_local": True,
            "note": (
                "Block and chunk text is capped for transport; counts cover every "
                "block. Values come from the real loader, not a stored preview."
            ),
        }

    # -- uploads -----------------------------------------------------------
    def upload_document(
        self,
        access: RetrievalAccess,
        *,
        filename: str,
        content: Optional[str] = None,
        content_base64: Optional[str] = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        lifecycle = _Lifecycle()
        lifecycle.start("received")
        clean_name = _safe_filename(filename)
        extension = Path(clean_name).suffix.lower()
        if extension not in ALLOWED_UPLOAD_EXTENSIONS:
            raise StudioRequestError(
                "Unsupported file type; upload Markdown, HTML, plain text, or PDF."
            )
        source_type = ALLOWED_UPLOAD_EXTENSIONS[extension]
        if content is not None and content_base64 is not None:
            raise StudioRequestError(
                "Provide either content or content_base64, not both."
            )
        if content is None and content_base64 is None:
            raise StudioRequestError("content or content_base64 is required.")
        if source_type == "pdf" and content_base64 is None:
            raise StudioRequestError("PDF uploads require content_base64.")
        if content_base64 is not None:
            encoded = "".join(str(content_base64).split())
            try:
                raw = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise StudioRequestError("content_base64 is not valid base64.") from exc
        else:
            raw = str(content or "").encode("utf-8")
        if not raw:
            raise StudioRequestError("Uploaded content is empty.")
        if len(raw) > MAX_UPLOAD_BYTES:
            raise StudioRequestError(
                "Uploaded document exceeds the 2 MB Studio limit."
            )
        if source_type == "pdf" and len(raw) < 5:
            raise StudioRequestError("Uploaded PDF is not a valid document.")
        if source_type != "pdf" and len(str(content if content is not None else "")) > MAX_UPLOAD_CHARS * 2:
            raise StudioRequestError(
                "Uploaded document exceeds the 2 MB Studio limit."
            )
        lifecycle.complete(
            detail=(
                f"{source_type} upload · {len(raw)} bytes · "
                "type, size, and encoding validated"
            )
        )

        document_id = f"upload-{uuid.uuid4().hex[:12]}"
        fingerprint = access.fingerprint()
        checksum = sha256_bytes(raw)
        spec_path: Optional[Path] = None
        raw_text_sample = ""
        lifecycle.start("parsed")
        try:
            if source_type == "text":
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise StudioRequestError(
                        "Text uploads must be valid UTF-8."
                    ) from exc
                raw_text_sample = text[:2000]
                normalized = normalize_text(text)
                paragraphs = [
                    part.strip()
                    for part in _PARAGRAPH_SPLIT.split(normalized)
                    if part.strip()
                ]
                if not paragraphs:
                    raise StudioRequestError("Uploaded document has no readable text.")
                blocks = tuple(
                    TextBlock(text=part, section="Document")
                    for part in paragraphs
                )
            else:
                directory = self.uploads.temp_dir()
                spec_path = directory / f"{document_id}{extension}"
                spec_path.write_bytes(raw)
            spec = DocumentSpec(
                id=document_id,
                title=clean_name,
                source=clean_name,
                source_type=source_type,
                version="1",
                owner=access.principal_id,
                tenant_id=access.tenant_id,
                acl_tags=tuple(access.acl_tags),
                tags=("upload",),
                synthetic=True,
                language="en",
                checksum=checksum,
                path=spec_path,
            )
            if source_type == "text":
                loaded = LoadedDocument(spec=spec, blocks=blocks, checksum=checksum)
            else:
                try:
                    loaded = load_document(spec)
                except LoaderError as exc:
                    raise StudioRequestError(
                        f"Uploaded document could not be parsed ({type(exc).__name__})."
                    ) from exc
            lifecycle.complete(
                detail=(
                    f"{len(loaded.blocks)} structured block(s) from the real "
                    f"{source_type} loader; text normalized (NFKC, whitespace)"
                )
            )
            if not loaded.blocks:
                raise StudioRequestError("Uploaded document has no readable text.")
        except StudioRequestError as exc:
            lifecycle.fail(str(exc))
            if spec_path is not None:
                try:
                    spec_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise UploadStageError(str(exc), lifecycle.snapshot()) from exc
        except OSError as exc:
            lifecycle.fail(
                f"Uploaded document could not be stored ({type(exc).__name__})."
            )
            raise UploadStageError(
                f"Uploaded document could not be stored ({type(exc).__name__}).",
                lifecycle.snapshot(),
            ) from exc

        pages = sorted(
            {block.page for block in loaded.blocks if block.page is not None}
        )
        sections = tuple(
            dict.fromkeys(
                block.section for block in loaded.blocks if block.section
            )
        )
        embedding = {
            "status": "not_run",
            "provider": None,
            "model": None,
            "dimensions": None,
            "reason": (
                "No workflow embeddings have been generated for this upload "
                "yet; generate them in Stage 3 from active Stage 2 chunks."
            ),
        }
        indexing = {
            "status": "not_indexed",
            "backend": "none",
            "vector_store": "none",
            "reason": (
                "Uploaded documents are parsed on upload and chunked only in "
                "Stage 2; nothing is written to the shared FAISS index or "
                "pgvector."
            ),
        }

        uploaded = UploadedDocument(
            document_id=document_id,
            filename=clean_name,
            title=clean_name,
            source_type=source_type,
            loaded=loaded,
            chunks=[],
            uploaded_at=_now_iso(),
            size_bytes=len(raw),
            access_fingerprint=fingerprint,
            tenant_id=access.tenant_id,
            acl_tags=tuple(access.acl_tags),
            lifecycle=lifecycle.snapshot(),
            page_count=len(pages),
            sections=sections,
            embedding=embedding,
            indexing=indexing,
            durations=lifecycle.durations(),
            raw_text_sample=raw_text_sample,
        )
        lifecycle.start("stored")
        self.uploads.add(access, uploaded)
        lifecycle.complete(
            detail=(
                "Registered in the process-local upload store for this access "
                "fingerprint (bounded, caller-scoped); no chunks generated yet."
            )
        )
        uploaded.lifecycle = lifecycle.snapshot()
        uploaded.durations = lifecycle.durations()
        payload = uploaded.public()
        payload.update(
            {
                "available": True,
                "uploaded": True,
                "process_local": True,
                "note": (
                    "Uploaded and extracted in this process only; chunks are "
                    "generated explicitly in Stage 2."
                ),
            }
        )
        return payload

    def upload_documents(
        self,
        access: RetrievalAccess,
        documents: Sequence[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        """Process a folder of uploads independently and report every outcome.

        One invalid or unreadable file never aborts the rest of the folder; each
        entry carries its own measured lifecycle or sanitized error.
        """

        access = ensure_retrieval_access(access)
        items = list(documents or [])
        if not items:
            raise StudioRequestError("documents must contain at least one file.")
        if len(items) > MAX_BATCH_DOCUMENTS:
            raise StudioRequestError(
                f"A folder upload is limited to {MAX_BATCH_DOCUMENTS} files."
            )
        declared_bytes = 0
        for item in items:
            content = item.get("content") if isinstance(item, Mapping) else None
            encoded = (
                item.get("content_base64") if isinstance(item, Mapping) else None
            )
            if isinstance(content, str):
                declared_bytes += len(content.encode("utf-8"))
            elif isinstance(encoded, str):
                declared_bytes += (len(encoded) * 3) // 4
        if declared_bytes > MAX_BATCH_BYTES:
            raise StudioRequestError(
                "Folder upload exceeds the 10 MB total Studio limit."
            )

        started = time.perf_counter()
        results: List[Dict[str, Any]] = []
        succeeded = 0
        failed = 0
        total_bytes = 0
        for item in items:
            filename = str(item.get("filename") or "")
            try:
                payload = self.upload_document(
                    access,
                    filename=filename,
                    content=item.get("content"),
                    content_base64=item.get("content_base64"),
                )
            except StudioRequestError as exc:
                failed += 1
                lifecycle = list(getattr(exc, "lifecycle", ()) or ())
                failed_stage = next(
                    (
                        str(stage.get("stage"))
                        for stage in reversed(lifecycle)
                        if stage.get("status") == "failed"
                    ),
                    "validation",
                )
                results.append(
                    {
                        "available": False,
                        "uploaded": False,
                        "filename": filename,
                        "error": {
                            "message": str(exc),
                            "stage": failed_stage,
                        },
                        "lifecycle": lifecycle,
                    }
                )
                continue
            succeeded += 1
            total_bytes += int(payload.get("size_bytes") or 0)
            results.append(payload)

        return {
            "available": True,
            "process_local": True,
            "folder": {
                "received": len(items),
                "succeeded": succeeded,
                "failed": failed,
                "total_bytes": total_bytes,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "note": (
                    "Each file is processed independently; one failure does not "
                    "stop the folder."
                ),
            },
            "documents": results,
        }

    # -- overview ----------------------------------------------------------
    def overview(self, access: RetrievalAccess) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        manifest, manifest_error = self._load_manifest()
        documents = self.corpus_documents(access)
        uploads = self.uploads.list_for_access(access.fingerprint())
        settings = self._settings_or_default()
        live_available, live_reason = self._live_embedding_availability(settings)
        ollama_status = self._ollama_embedding_status()
        strategies = [
            {
                "strategy": strategy,
                "available": True,
                "reason": "",
                "default_chunk_size": DEFAULT_SIZES.get(strategy, (None, 0))[0],
                "default_chunk_overlap": DEFAULT_SIZES.get(strategy, (None, 0))[1],
                "unit": "characters",
                "supports_overlap": strategy
                in {
                    "fixed",
                    "recursive",
                    "heading",
                    "structure",
                    "sliding_window",
                    "parent_child",
                },
            }
            for strategy in sorted(SUPPORTED_STRATEGIES)
        ]
        configured_available = self.retriever is not None and hasattr(
            self.retriever, "search"
        )
        return {
            "available": True,
            "corpus": {
                "available": manifest is not None,
                "reason": manifest_error,
                "manifest_version": manifest.version if manifest else "",
                "document_count": len(documents),
                "documents": [_public_spec(spec) for spec in documents],
                "policy_version": RETRIEVAL_POLICY_VERSION,
                "note": "Documents are filtered with authorize_document per caller.",
            },
            "uploads": {
                "available": True,
                "count": len(uploads),
                "documents": [item.public() for item in uploads],
                "process_local": True,
                "note": "Uploads are process-local and visible only to their caller.",
            },
            "settings": settings.public_summary(),
            "retrieval": {
                "configured": configured_available,
                "backend": settings.retrieval_backend,
                "reason": (
                    ""
                    if configured_available
                    else "No configured retriever is attached to this runtime."
                ),
            },
            "embeddings": {
                "offline": {
                    "available": True,
                    "model": "fake-hash-v1",
                    "dimensions": DEFAULT_EMBEDDING_DIMENSIONS,
                    "note": (
                        "Deterministic hashing probe for offline plumbing; "
                        "not a semantic-quality model."
                    ),
                },
                "live": {
                    "available": live_available,
                    "provider": "gemini",
                    "model": settings.embedding_model,
                    "reason": live_reason,
                },
                "ollama": {
                    "available": bool(ollama_status.get("available")),
                    "configured": bool(ollama_status.get("configured")),
                    "model": str(ollama_status.get("model") or ""),
                    "reason": str(ollama_status.get("reason") or ""),
                },
            },
            "chunking": {
                "available": True,
                "strategies": strategies,
                "fail_closed": [],
            },
            "vector_store": self.vector_store(access),
        }

    # -- chunking ----------------------------------------------------------
    def chunking_run(
        self,
        access: RetrievalAccess,
        *,
        document_id: str,
        strategies: Sequence[str],
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        boundary_policy: Optional[str] = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        ordered: List[str] = []
        for strategy in strategies:
            cleaned = str(strategy or "").strip().lower()
            if cleaned not in SUPPORTED_STRATEGIES:
                raise StudioRequestError(
                    f"Unknown chunking strategy: {cleaned or '<empty>'}"
                )
            if cleaned not in ordered:
                ordered.append(cleaned)
        if not ordered:
            raise StudioRequestError("At least one strategy is required.")
        if chunk_size is not None and int(chunk_size) <= 0:
            raise StudioRequestError("chunk_size must be positive.")
        if chunk_overlap is not None and int(chunk_overlap) < 0:
            raise StudioRequestError("chunk_overlap must be >= 0.")
        policy = str(boundary_policy or "continuous").strip().lower()
        if policy not in {"continuous", "page_aware"}:
            raise StudioRequestError(
                "boundary_policy must be continuous or page_aware."
            )

        upload = self.uploads.get_for_access(access.fingerprint(), document_id)
        if upload is None:
            shared = next(
                (
                    spec
                    for spec in self.corpus_documents(access)
                    if spec.id == document_id
                ),
                None,
            )
            if shared is not None:
                raise StudioRequestError(
                    "Chunking runs only on documents uploaded in this session; "
                    "shared corpus documents are read-only reference material."
                )
            raise StudioNotFoundError("Document not found.")
        loaded = upload.loaded
        document = upload.public()
        started = time.perf_counter()
        results: List[Dict[str, Any]] = []
        active_chunks: Optional[List[Chunk]] = None
        active_strategy = ""
        for strategy in ordered:
            strategy_started = time.perf_counter()
            try:
                chunks = chunk_document(
                    loaded,
                    strategy=strategy,
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                    boundary_policy=policy,
                )
            except ChunkingError as exc:
                results.append(
                    {
                        "strategy": strategy,
                        "available": False,
                        "reason": str(exc),
                        "chunk_count": 0,
                        "total_chars": 0,
                        "total_tokens": 0,
                        "latency_ms": round(
                            (time.perf_counter() - strategy_started) * 1000, 2
                        ),
                        "chunks": [],
                    }
                )
                continue
            if active_chunks is None:
                active_chunks = list(chunks)
                active_strategy = strategy
            latency_ms = round((time.perf_counter() - strategy_started) * 1000, 2)
            previews: List[Dict[str, Any]] = []
            for chunk in chunks[:MAX_CHUNK_PREVIEWS]:
                meta = getattr(chunk, "metadata", None) or {}
                chunk_meta: Dict[str, Any] = {}
                for key in (
                    "boundary_policy",
                    "offset_scope",
                    "block_index",
                    "char_start",
                    "char_end",
                    "overlap_with_previous",
                    "page_start",
                    "page_end",
                    "pages",
                    "section_start",
                    "section_end",
                    "heading",
                    "headings",
                    "has_table",
                    "table_count",
                    "parent_id",
                    "parent_ordinal",
                    "parent_char_count",
                    "parent_expanded",
                    "child_ordinal",
                    "child_count",
                    "semantic_embedding_provider",
                    "semantic_embedding_model",
                    "semantic_fallback_used",
                    "semantic_fallback_reason",
                    "semantic_similarity_floor",
                ):
                    if key in meta:
                        chunk_meta[key] = meta[key]
                content = chunk.content
                previews.append(
                    {
                        "chunk_id": chunk.chunk_id,
                        "ordinal": chunk.ordinal,
                        "section": chunk.section,
                        "page": chunk.page,
                        "char_count": len(content),
                        "token_estimate": chunk.token_estimate,
                        "preview": content[:240],
                        "preview_truncated": len(content) > 240,
                        "content": content[:MAX_PREVIEW_CONTENT],
                        "content_truncated": len(content) > MAX_PREVIEW_CONTENT,
                        "parent_context_available": bool(meta.get("parent_content")),
                        "metadata": chunk_meta,
                    }
                )
            sizes = [len(chunk.content) for chunk in chunks]
            overlaps: List[int] = []
            for chunk in chunks[1:]:
                value = (getattr(chunk, "metadata", None) or {}).get(
                    "overlap_with_previous"
                )
                if isinstance(value, int):
                    overlaps.append(value)
            results.append(
                {
                    "strategy": strategy,
                    "available": True,
                    "reason": "",
                    "chunk_count": len(chunks),
                    "total_chars": sum(sizes),
                    "total_tokens": sum(chunk.token_estimate for chunk in chunks),
                    "avg_chars": (
                        round(sum(sizes) / max(1, len(sizes)), 2) if sizes else 0
                    ),
                    "min_chars": min(sizes) if sizes else 0,
                    "max_chars": max(sizes) if sizes else 0,
                    "latency_ms": latency_ms,
                    "preview_count": len(previews),
                    "chunks_truncated": len(chunks) > len(previews),
                    "overlap": (
                        {
                            "measured": True,
                            "total": sum(overlaps),
                            "avg": (
                                round(sum(overlaps) / len(overlaps), 2)
                                if overlaps
                                else 0
                            ),
                            "min": min(overlaps) if overlaps else 0,
                            "max": max(overlaps) if overlaps else 0,
                            "chunks_with_overlap": sum(
                                1 for value in overlaps if value > 0
                            ),
                        }
                        if overlaps
                        else {"measured": False, "reason": "No overlap metadata for this strategy."}
                    ),
                    "chunks": previews,
                }
            )
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        persisted: Dict[str, Any]
        if active_chunks:
            had_downstream = bool(
                upload.workflow_embedding or upload.session_vectors
            )
            upload.chunks = active_chunks
            upload.chunks_updated_at = _now_iso()
            upload.chunk_config = {
                "status": "completed",
                "active_strategy": active_strategy,
                "strategies": ordered,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "boundary_policy": policy,
                "chunk_count": len(active_chunks),
                "total_chars": sum(
                    len(chunk.content) for chunk in active_chunks
                ),
                "total_tokens": sum(
                    chunk.token_estimate for chunk in active_chunks
                ),
                "updated_at": upload.chunks_updated_at,
            }
            upload.workflow_embedding = {}
            upload.session_vectors = []
            upload.embedding = {
                "status": "not_run",
                "provider": None,
                "model": None,
                "dimensions": None,
                "reason": (
                    "Stage 2 chunking changed the active chunks; regenerate "
                    "Stage 3 embeddings."
                ),
            }
            upload.indexing = {
                "status": "not_indexed",
                "backend": "none",
                "vector_store": "none",
                "reason": (
                    "Stage 2 chunking changed the active chunks; regenerate "
                    "Stage 3 embeddings before session vectors exist."
                ),
            }
            upload.durations = {
                **dict(upload.durations),
                "chunk_ms": latency_ms,
            }
            pg_store, pg_reason = self._pgvector_store()
            deleted_persisted = 0
            if pg_store is not None:
                try:
                    deleted_persisted = pg_store.delete_upload_vectors(
                        access, upload_id=upload.document_id
                    )
                except Exception as exc:  # noqa: BLE001 - never leave stale vectors
                    raise StudioBackendError(
                        "Old persisted vectors could not be removed "
                        f"({type(exc).__name__})."
                    ) from exc
            elif self._settings_or_default().database_url:
                raise StudioBackendError(
                    pg_reason or "Persistent vector storage is unavailable."
                )
            document = upload.public()
            persisted = {
                "document_id": upload.document_id,
                "active_strategy": active_strategy,
                "chunk_count": len(active_chunks),
                "chunk_config": dict(upload.chunk_config),
                "chunks_updated_at": upload.chunks_updated_at,
                "downstream_invalidated": had_downstream,
                "deleted_persisted_vectors": deleted_persisted,
            }
        else:
            persisted = {
                "document_id": upload.document_id,
                "active_strategy": None,
                "chunk_count": len(upload.chunks),
                "chunk_config": dict(upload.chunk_config),
                "chunks_updated_at": upload.chunks_updated_at or None,
                "downstream_invalidated": False,
                "note": (
                    "No requested strategy succeeded; active chunks are "
                    "unchanged."
                ),
            }
        return {
            "available": True,
            "document": document,
            "requested": {
                "strategies": ordered,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "boundary_policy": policy,
            },
            "strategies": results,
            "persisted": persisted,
            "latency_ms": latency_ms,
            "measurement": {
                "source": "real chunk_document execution",
                "process_local": True,
            },
        }

    # -- embeddings --------------------------------------------------------
    @staticmethod
    def _live_embedding_availability(settings: RagSettings) -> Tuple[bool, str]:
        if not settings.allow_live_calls:
            return (
                False,
                "ALLOW_LIVE_PROVIDER_CALLS is not enabled; live Gemini "
                "embeddings are blocked.",
            )
        key_names = (
            ("GEMINI_API_KEY", "GOOGLE_API_KEY")
            if settings.embedding_adapter == "google"
            else ("GEMINI_API_KEY", "OPENAI_API_KEY")
        )
        if not any(str(os.getenv(name) or "").strip() for name in key_names):
            return (
                False,
                "Missing provider credentials (" + " or ".join(key_names) + ").",
            )
        return True, ""

    @staticmethod
    def _ollama_embedding_status() -> Dict[str, Any]:
        """Report whether an optional local Ollama embedding model is usable."""

        provider_env = (os.getenv("EMBEDDING_PROVIDER") or "").strip().lower()
        model = (
            os.getenv("OLLAMA_EMBEDDING_MODEL")
            or os.getenv("EMBEDDING_MODEL")
            or ("nomic-embed-text" if provider_env == "ollama" else "")
        ).strip()
        raw_base = str(
            os.getenv("OLLAMA_BASE_URL")
            or os.getenv("OLLAMA_HOST")
            or "http://127.0.0.1:11434"
        ).strip()
        base_url = (
            raw_base
            if raw_base.startswith(("http://", "https://"))
            else f"http://{raw_base}"
        )
        if not model:
            return {
                "available": False,
                "configured": False,
                "model": "",
                "base_url": base_url,
                "reason": (
                    "No local Ollama embedding model is configured on this "
                    "runtime."
                ),
            }
        try:
            request = urllib.request.Request(
                f"{base_url.rstrip('/')}/api/tags", method="GET"
            )
            with urllib.request.urlopen(request, timeout=1.0) as response:
                payload = json.loads(response.read().decode("utf-8"))
            entries = (
                payload.get("models") if isinstance(payload, dict) else None
            )
            names: List[str] = []
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, Mapping):
                        value = entry.get("name") or entry.get("model")
                        if value:
                            names.append(str(value))
        except Exception as exc:  # noqa: BLE001 - report availability honestly
            return {
                "available": False,
                "configured": True,
                "model": model,
                "base_url": base_url,
                "reason": (
                    f"Could not reach Ollama at {base_url} "
                    f"({type(exc).__name__})."
                ),
            }
        if not any(
            name == model or name.split(":")[0] == model for name in names
        ):
            return {
                "available": False,
                "configured": True,
                "model": model,
                "base_url": base_url,
                "reason": (
                    f"Ollama is reachable but the model '{model}' is not pulled."
                ),
            }
        return {
            "available": True,
            "configured": True,
            "model": model,
            "base_url": base_url,
            "reason": "",
        }

    def embedding_compare(
        self,
        access: RetrievalAccess,
        *,
        texts: Optional[Sequence[str]] = None,
        query: Optional[str] = None,
        document_id: Optional[str] = None,
        dimensions: Optional[Sequence[int]] = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        requested_dimensions: List[int] = []
        for raw in dimensions or DEFAULT_EMBEDDING_DIMENSIONS:
            try:
                dim = int(raw)
            except (TypeError, ValueError) as exc:
                raise StudioRequestError("dimensions must be integers.") from exc
            if dim < 8 or dim > 2000:
                raise StudioRequestError(
                    "dimensions must be between 8 and 2000."
                )
            if dim not in requested_dimensions:
                requested_dimensions.append(dim)
        if not requested_dimensions or len(requested_dimensions) > 5:
            raise StudioRequestError("Provide between 1 and 5 dimensions.")

        samples = [str(text) for text in (texts or []) if str(text).strip()]
        source = "request"
        document: Optional[Dict[str, Any]] = None
        upload: Optional[UploadedDocument] = None
        if not samples:
            if not document_id:
                raise StudioRequestError(
                    "Provide sample texts or document_id for embedding comparison."
                )
            upload = self.uploads.get_for_access(
                access.fingerprint(), document_id
            )
            if upload is None:
                shared = next(
                    (
                        spec
                        for spec in self.corpus_documents(access)
                        if spec.id == document_id
                    ),
                    None,
                )
                if shared is not None:
                    raise StudioRequestError(
                        "Embeddings use the active chunks of a document "
                        "uploaded in this session; shared corpus documents are "
                        "reference material only."
                    )
                raise StudioNotFoundError("Document not found.")
            if not upload.chunks:
                raise StudioRequestError(
                    "The selected document has no active chunks. Run Stage 2 "
                    "chunking for this document before generating embeddings."
                )
            source = "document"
            document = upload.public()
            samples = [chunk.content[:2000] for chunk in upload.chunks[:8]]
            if not samples:
                raise StudioRequestError("Document has no chunks to embed.")
        if len(samples) > 8:
            raise StudioRequestError("At most 8 sample texts are supported.")
        if any(len(sample) > 8000 for sample in samples):
            raise StudioRequestError("Sample texts must be at most 8000 characters.")
        query_text = str(query).strip() if query is not None else samples[0]
        if not query_text:
            query_text = samples[0]
        if len(query_text) > 8000:
            raise StudioRequestError("query must be at most 8000 characters.")

        candidates: List[Dict[str, Any]] = []
        primary_vectors: Optional[List[List[float]]] = None
        primary_model = ""
        for dim in requested_dimensions:
            provider = FakeEmbeddingProvider(dimensions=dim)
            started = time.perf_counter()
            vectors = provider.embed_documents(samples)
            document_latency = round((time.perf_counter() - started) * 1000, 3)
            if dim == requested_dimensions[0]:
                primary_vectors = list(vectors)
                primary_model = provider.model
            query_started = time.perf_counter()
            query_vector = provider.embed_query(query_text)
            query_latency = round((time.perf_counter() - query_started) * 1000, 3)
            similarities = [
                _cosine(query_vector, vector) for vector in vectors
            ]
            top_index = max(
                range(len(similarities)), key=lambda idx: similarities[idx]
            )
            candidates.append(
                {
                    "provider": "fake",
                    "model": provider.model,
                    "dimensions": dim,
                    "available": True,
                    "reason": "",
                    "live": False,
                    "offline_probe": True,
                    "sample_count": len(samples),
                    "query_latency_ms": query_latency,
                    "document_latency_ms": document_latency,
                    "latency_ms": round(document_latency + query_latency, 3),
                    "similarities": similarities,
                    "avg_similarity": round(
                        sum(similarities) / max(1, len(similarities)), 6
                    ),
                    "top_match": {
                        "index": top_index,
                        "similarity": similarities[top_index],
                    },
                    "vector_norm": _vector_norm(vectors[0]),
                    "vector_preview": [
                        round(value, 6) for value in vectors[0][:8]
                    ],
                    "query_vector_preview": [
                        round(value, 6) for value in query_vector[:8]
                    ],
                    "vector_values": [
                        round(value, 6) for value in vectors[0]
                    ],
                    "query_vector_values": [
                        round(value, 6) for value in query_vector
                    ],
                    "vector_bytes_estimate": dim * 4,
                    "storage_bytes_estimate": dim * 4 * len(samples),
                    "note": (
                        "Deterministic offline hashing probe; validates "
                        "plumbing and timing, not semantic quality."
                    ),
                }
            )

        settings = self._settings_or_default()
        live_available, live_reason = self._live_embedding_availability(settings)
        live_candidate: Dict[str, Any] = {
            "provider": "gemini",
            "model": settings.embedding_model,
            "dimensions": settings.embedding_dim,
            "adapter": settings.embedding_adapter,
            "available": live_available,
            "reason": live_reason,
            "live": False,
        }
        if live_available:
            try:
                live_settings = settings.with_overrides(
                    embedding_provider="gemini", allow_live_calls=True
                )
                provider = build_embedding_provider(live_settings)
                live_samples = samples[:3]
                started = time.perf_counter()
                vectors = provider.embed_documents(live_samples)
                document_latency = round(
                    (time.perf_counter() - started) * 1000, 3
                )
                query_started = time.perf_counter()
                query_vector = provider.embed_query(query_text)
                query_latency = round(
                    (time.perf_counter() - query_started) * 1000, 3
                )
                similarities = [
                    _cosine(query_vector, vector) for vector in vectors
                ]
                top_index = (
                    max(range(len(similarities)), key=lambda idx: similarities[idx])
                    if similarities
                    else 0
                )
                live_candidate.update(
                    {
                        "available": True,
                        "reason": "",
                        "live": True,
                        "sample_count": len(live_samples),
                        "query_latency_ms": query_latency,
                        "document_latency_ms": document_latency,
                        "latency_ms": round(document_latency + query_latency, 3),
                        "similarities": similarities,
                        "avg_similarity": (
                            round(sum(similarities) / len(similarities), 6)
                            if similarities
                            else 0.0
                        ),
                        "top_match": (
                            {
                                "index": top_index,
                                "similarity": similarities[top_index],
                            }
                            if similarities
                            else None
                        ),
                        "vector_norm": (
                            _vector_norm(vectors[0]) if vectors else 0.0
                        ),
                        "vector_preview": (
                            [round(value, 6) for value in vectors[0][:8]]
                            if vectors
                            else []
                        ),
                        "query_vector_preview": [
                            round(value, 6) for value in query_vector[:8]
                        ],
                        "vector_values": (
                            [round(value, 6) for value in vectors[0]]
                            if vectors
                            else []
                        ),
                        "query_vector_values": [
                            round(value, 6) for value in query_vector
                        ],
                        "vector_bytes_estimate": settings.embedding_dim * 4,
                        "storage_bytes_estimate": (
                            settings.embedding_dim * 4 * len(live_samples)
                        ),
                        "note": "Measured live provider call (bounded samples).",
                    }
                )
            except Exception as exc:  # noqa: BLE001 - report honestly, never leak
                live_candidate.update(
                    {
                        "available": False,
                        "live": False,
                        "reason": (
                            "Live embedding call failed "
                            f"({type(exc).__name__})."
                        ),
                    }
                )
        candidates.append(live_candidate)
        ollama_status = self._ollama_embedding_status()
        if ollama_status.get("configured"):
            ollama_model = str(ollama_status.get("model") or "")
            ollama_candidate: Dict[str, Any] = {
                "provider": "ollama",
                "model": ollama_model,
                "dimensions": 0,
                "available": False,
                "reason": str(ollama_status.get("reason") or ""),
                "live": False,
                "offline_probe": False,
                "note": (
                    "Local semantic embeddings served by Ollama on this machine."
                ),
            }
            if ollama_status.get("available"):
                try:
                    provider = OllamaEmbeddingProvider(
                        ollama_model,
                        base_url=str(
                            ollama_status.get("base_url")
                            or "http://127.0.0.1:11434"
                        ),
                    )
                    ollama_samples = samples[:3]
                    started = time.perf_counter()
                    vectors = provider.embed_documents(ollama_samples)
                    document_latency = round(
                        (time.perf_counter() - started) * 1000, 3
                    )
                    query_started = time.perf_counter()
                    query_vector = provider.embed_query(query_text)
                    query_latency = round(
                        (time.perf_counter() - query_started) * 1000, 3
                    )
                    dimensions = len(query_vector)
                    similarities = [
                        _cosine(query_vector, vector) for vector in vectors
                    ]
                    top_index = (
                        max(
                            range(len(similarities)),
                            key=lambda idx: similarities[idx],
                        )
                        if similarities
                        else 0
                    )
                    ollama_candidate.update(
                        {
                            "dimensions": dimensions,
                            "available": True,
                            "reason": "",
                            "live": True,
                            "sample_count": len(ollama_samples),
                            "query_latency_ms": query_latency,
                            "document_latency_ms": document_latency,
                            "latency_ms": round(
                                document_latency + query_latency, 3
                            ),
                            "similarities": similarities,
                            "avg_similarity": (
                                round(
                                    sum(similarities) / len(similarities), 6
                                )
                                if similarities
                                else 0.0
                            ),
                            "top_match": (
                                {
                                    "index": top_index,
                                    "similarity": similarities[top_index],
                                }
                                if similarities
                                else None
                            ),
                            "vector_norm": (
                                _vector_norm(vectors[0]) if vectors else 0.0
                            ),
                            "vector_preview": (
                                [round(value, 6) for value in vectors[0][:8]]
                                if vectors
                                else []
                            ),
                            "query_vector_preview": [
                                round(value, 6) for value in query_vector[:8]
                            ],
                            "vector_values": (
                                [round(value, 6) for value in vectors[0]]
                                if vectors
                                else []
                            ),
                            "query_vector_values": [
                                round(value, 6) for value in query_vector
                            ],
                            "vector_bytes_estimate": dimensions * 4,
                            "storage_bytes_estimate": (
                                dimensions * 4 * len(ollama_samples)
                            ),
                            "note": (
                                "Measured local Ollama embedding call "
                                "(bounded samples)."
                            ),
                        }
                    )
                except Exception as exc:  # noqa: BLE001 - report honestly
                    ollama_candidate.update(
                        {
                            "available": False,
                            "live": False,
                            "reason": (
                                "Ollama embedding call failed "
                                f"({type(exc).__name__})."
                            ),
                        }
                    )
            candidates.append(ollama_candidate)
        persisted: Optional[Dict[str, Any]] = None
        vector_count = 0
        if upload is not None and primary_vectors:
            had_downstream = bool(
                upload.workflow_embedding or upload.session_vectors
            )
            created_at = _now_iso()
            records: List[Dict[str, Any]] = []
            sampled_chunks = upload.chunks[: len(primary_vectors)]
            for chunk, sample, vector in zip(
                sampled_chunks, samples, primary_vectors
            ):
                rounded = [round(value, 6) for value in vector]
                records.append(
                    {
                        "chunk_id": chunk.chunk_id,
                        "ordinal": chunk.ordinal,
                        "page": chunk.page,
                        "section": chunk.section,
                        "content_preview": sample[:240],
                        "content_truncated": len(chunk.content) > 240,
                        "char_count": len(chunk.content),
                        "document_id": upload.document_id,
                        "filename": upload.filename,
                        "content": chunk.content,
                        "dimensions": len(rounded),
                        "vector_preview": rounded[:12],
                        "vector_values": rounded,
                        "vector_norm": _vector_norm(rounded),
                        "provider": "fake",
                        "model": primary_model,
                        "model_id": f"fake:{primary_model}",
                        "normalized": abs(_vector_norm(rounded) - 1.0) <= 1e-3,
                        "created_at": created_at,
                    }
                )
            dimensions = len(primary_vectors[0]) if primary_vectors else 0
            workflow = {
                "status": "completed",
                "provider": "fake",
                "model": primary_model,
                "dimensions": dimensions,
                "sample_count": len(records),
                "chunk_count": len(upload.chunks),
                "document_id": upload.document_id,
                "created_at": created_at,
                "note": (
                    "Offline fake-hash workflow embeddings generated from "
                    "this document's active Stage 2 chunks for the current "
                    "session; not written to shared FAISS or pgvector."
                ),
            }
            upload.workflow_embedding = workflow
            upload.embedding = {
                "status": "completed",
                "provider": "fake",
                "model": primary_model,
                "dimensions": dimensions,
                "reason": "",
                "sample_count": len(records),
                "vector_count": len(records),
                "created_at": created_at,
            }
            upload.session_vectors = records
            upload.indexing = {
                "status": "session_stored",
                "backend": "session-vector-store",
                "vector_store": "session",
                "vector_count": len(records),
                "indexed_at": created_at,
                "reason": (
                    "Workflow vectors are held in process memory for this "
                    "caller and document only; shared FAISS and pgvector are "
                    "not modified."
                ),
            }
            document = upload.public()
            vector_count = len(records)
            persisted = {
                "document_id": upload.document_id,
                "workflow_embedding": dict(workflow),
                "vector_count": vector_count,
                "downstream_invalidated": had_downstream,
            }
        return {
            "available": True,
            "source": source,
            "document": document,
            "persisted": persisted,
            "vector_count": vector_count,
            "sample_count": len(samples),
            "query": query_text[:200],
            "candidates": candidates,
            "settings": {
                "embedding_provider": settings.embedding_provider,
                "embedding_model": settings.embedding_model,
                "embedding_dim": settings.embedding_dim,
                "embedding_adapter": settings.embedding_adapter,
                "allow_live_calls": settings.allow_live_calls,
            },
            "process_local": True,
            "tokenization": {
                "available": False,
                "reason": (
                    "The embedding providers do not expose token IDs; token "
                    "counts are estimates (about four characters per token)."
                ),
            },
            "vector_preview_note": (
                "Vector previews show the first 8 dimensions of the actual "
                "returned vector; full vector values are included for "
                "inspection."
            ),
            "note": (
                "Offline candidates are deterministic fake-hash probes "
                "(plumbing and timing only, not semantic quality); local "
                "Ollama and live providers are only reported when actually "
                "reachable and configured."
            ),
        }

    # -- interactive embedding lab ----------------------------------------
    def _require_upload_with_chunks(
        self, access: RetrievalAccess, document_id: str
    ) -> UploadedDocument:
        upload = self.uploads.get_for_access(access.fingerprint(), document_id)
        if upload is None:
            shared = next(
                (
                    spec
                    for spec in self.corpus_documents(access)
                    if spec.id == document_id
                ),
                None,
            )
            if shared is not None:
                raise StudioRequestError(
                    "Embeddings use the active chunks of a document uploaded "
                    "in this session; shared corpus documents are reference "
                    "material only."
                )
            raise StudioNotFoundError("Document not found.")
        if not upload.chunks:
            raise StudioRequestError(
                "The selected document has no active chunks. Run Stage 2 "
                "chunking for this document before generating embeddings."
            )
        return upload

    def embedding_models(
        self, access: RetrievalAccess, *, refresh: bool = False
    ) -> Dict[str, Any]:
        ensure_retrieval_access(access)
        if refresh:
            clear_discovery_cache()
        # Local models can take a few seconds to load for the first probe.
        return discover_models(use_cache=not refresh, timeout=5.0)

    def embedding_test_connection(
        self,
        access: RetrievalAccess,
        *,
        provider: str,
        model: str,
        dimensions: Optional[int] = None,
    ) -> Dict[str, Any]:
        ensure_retrieval_access(access)
        try:
            result = generate_embeddings(
                provider,
                model,
                ["Embedding connection test for the VPN support guide."],
                dimensions=dimensions,
            )
        except ValueError as exc:
            raise StudioRequestError(str(exc)) from exc
        except EmbeddingError as exc:
            return {
                "available": False,
                "provider": str(provider or "").strip().lower(),
                "model": str(model or "").strip(),
                "reason": str(exc),
            }
        return {
            "available": True,
            "provider": result["provider"],
            "provider_label": result["provider_label"],
            "model": result["model"],
            "model_id": result["model_id"],
            "dimensions": result["dimensions"],
            "latency_ms": result["latency_ms"],
            "vector_preview": result["vector_previews"][0],
            "vector_norm": result["norms"][0],
            "observed_unit_length": result["observed_unit_length"],
            "explanation": result["explanation"],
            "offline_probe": result["offline_probe"],
        }

    def embedding_tokenize(
        self,
        access: RetrievalAccess,
        *,
        provider: str,
        model: str,
        text: str,
    ) -> Dict[str, Any]:
        ensure_retrieval_access(access)
        try:
            return tokenize_text(provider, model, text)
        except ValueError as exc:
            raise StudioRequestError(str(exc)) from exc

    def embedding_token_representations(
        self,
        access: RetrievalAccess,
        *,
        provider: str,
        model: str,
        text: str,
    ) -> Dict[str, Any]:
        ensure_retrieval_access(access)
        try:
            return token_representations(provider, model, text)
        except ValueError as exc:
            raise StudioRequestError(str(exc)) from exc

    def embedding_generate(
        self,
        access: RetrievalAccess,
        *,
        document_id: str,
        provider: str,
        model: str,
        chunk_ids: Optional[Sequence[str]] = None,
        dimensions: Optional[int] = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        upload = self._require_upload_with_chunks(access, document_id)
        requested_ids = [
            str(item).strip() for item in (chunk_ids or []) if str(item).strip()
        ]
        if requested_ids:
            by_id = {chunk.chunk_id: chunk for chunk in upload.chunks}
            unknown = [item for item in requested_ids if item not in by_id]
            if unknown:
                raise StudioRequestError(
                    "Unknown chunk id(s) for this document: "
                    + ", ".join(unknown[:5])
                )
            selected = [by_id[item] for item in requested_ids]
        else:
            selected = list(upload.chunks)
        if not selected:
            raise StudioRequestError("Select at least one chunk to embed.")

        collected: List[Dict[str, Any]] = []
        meta: Dict[str, Any] = {}
        total_latency = 0.0
        batch_size = 32
        try:
            for offset in range(0, len(selected), batch_size):
                batch = selected[offset : offset + batch_size]
                batch_result = generate_embeddings(
                    provider,
                    model,
                    [chunk.content[:8000] for chunk in batch],
                    dimensions=dimensions,
                )
                if not meta:
                    meta = batch_result
                else:
                    for key in (
                        "provider",
                        "provider_label",
                        "model",
                        "model_id",
                        "offline_probe",
                    ):
                        if batch_result.get(key) != meta.get(key):
                            raise EmbeddingError(
                                "The embedding provider changed model or "
                                f"provenance between batches ({key})."
                            )
                    if batch_result.get("dimensions") != meta.get("dimensions"):
                        raise EmbeddingError(
                            "The embedding provider returned inconsistent "
                            "dimensions between batches."
                        )
                batch_dimensions = int(batch_result.get("dimensions") or 0)
                vectors = batch_result.get("vectors")
                previews = batch_result.get("vector_previews")
                norms = batch_result.get("norms")
                if (
                    not isinstance(vectors, list)
                    or len(vectors) != len(batch)
                    or not isinstance(previews, list)
                    or len(previews) != len(batch)
                    or not isinstance(norms, list)
                    or len(norms) != len(batch)
                    or batch_dimensions <= 0
                ):
                    raise EmbeddingError(
                        "The embedding provider returned an incomplete batch "
                        "of vectors."
                    )
                total_latency += float(batch_result["latency_ms"])
                for chunk, vector, preview, norm in zip(
                    batch, vectors, previews, norms
                ):
                    validated = validate_embedding_vector(
                        vector,
                        provider="The embedding provider",
                        expected_dimensions=batch_dimensions,
                    )
                    if len(preview) != min(12, batch_dimensions):
                        raise EmbeddingError(
                            "The embedding provider returned a malformed "
                            "vector preview."
                        )
                    if not math.isfinite(float(norm)):
                        raise EmbeddingError(
                            "The embedding provider returned a non-finite "
                            "vector norm."
                        )
                    collected.append(
                        {
                            "chunk": chunk,
                            "vector": validated,
                            "preview": [round(value, 6) for value in preview],
                            "norm": float(norm),
                        }
                    )
        except ValueError as exc:
            raise StudioRequestError(str(exc)) from exc
        except EmbeddingError as exc:
            raise StudioRequestError(str(exc)) from exc

        if not collected or not meta:
            raise StudioRequestError(
                "The embedding provider returned no vectors for the selected "
                "chunks."
            )
        actual_dimensions = len(collected[0]["vector"])
        if any(len(item["vector"]) != actual_dimensions for item in collected):
            raise StudioRequestError(
                "The embedding provider returned inconsistent vector "
                "dimensions; nothing was stored."
            )
        created_at = _now_iso()
        previous_embedding = dict(upload.embedding) if upload.embedding else {}
        previous_workflow = (
            dict(upload.workflow_embedding) if upload.workflow_embedding else {}
        )
        previous_vectors = list(upload.session_vectors)
        previous_model_id = str(
            previous_workflow.get("model_id")
            or previous_embedding.get("model_id")
            or (
                f"{previous_workflow.get('provider')}:{previous_workflow.get('model')}"
                if previous_workflow.get("model")
                else ""
            )
        )
        previous_dimensions = previous_workflow.get("dimensions") or previous_embedding.get("dimensions")
        had_downstream = bool(previous_vectors or previous_workflow)
        replaced_incompatible = bool(
            had_downstream
            and (
                previous_model_id != meta["model_id"]
                or previous_dimensions != actual_dimensions
            )
        )

        records: List[Dict[str, Any]] = []
        results: List[Dict[str, Any]] = []
        for item in collected:
            chunk = item["chunk"]
            vector = item["vector"]
            preview = item["preview"]
            norm = item["norm"]
            record = {
                "chunk_id": chunk.chunk_id,
                "document_id": upload.document_id,
                "filename": upload.filename,
                "ordinal": chunk.ordinal,
                "page": chunk.page,
                "section": chunk.section,
                "content": chunk.content,
                "content_preview": chunk.content[:240],
                "content_truncated": len(chunk.content) > 240,
                "char_count": len(chunk.content),
                "embedded_char_count": min(len(chunk.content), 8000),
                "embedding_text_truncated": len(chunk.content) > 8000,
                "dimensions": len(vector),
                "vector_preview": preview,
                "vector_values": vector,
                "vector_norm": norm,
                "provider": meta["provider"],
                "provider_label": meta["provider_label"],
                "model": meta["model"],
                "model_id": meta["model_id"],
                "normalized": abs(norm - 1.0) <= 1e-3,
                "created_at": created_at,
                "provenance": {
                    "stage": "stage3_embedding_lab",
                    "source_document_id": upload.document_id,
                    "source_filename": upload.filename,
                    "chunk_id": chunk.chunk_id,
                    "page": chunk.page,
                    "section": chunk.section,
                    "model_id": meta["model_id"],
                    "dimensions": len(vector),
                    "created_at": created_at,
                },
            }
            records.append(record)
            results.append(
                {
                    "chunk_id": chunk.chunk_id,
                    "ordinal": chunk.ordinal,
                    "page": chunk.page,
                    "section": chunk.section,
                    "status": "completed",
                    "char_count": len(chunk.content),
                    "embedded_char_count": min(len(chunk.content), 8000),
                    "embedding_text_truncated": len(chunk.content) > 8000,
                    "content_preview": chunk.content[:240],
                    "content_truncated": len(chunk.content) > 240,
                    "dimensions": len(vector),
                    "vector_preview": preview,
                    "vector_values": vector,
                    "vector_norm": norm,
                    "normalized": abs(norm - 1.0) <= 1e-3,
                    "provider": meta["provider"],
                    "provider_label": meta["provider_label"],
                    "model": meta["model"],
                    "model_id": meta["model_id"],
                    "offline_probe": meta["offline_probe"],
                }
            )

        pg_store, pg_reason = self._pgvector_store()
        if pg_store is not None:
            try:
                storage: Dict[str, Any] = pg_store.upsert_upload_vectors(
                    access,
                    upload_id=upload.document_id,
                    document_id=upload.document_id,
                    document_name=upload.filename,
                    session_id=f"studio:{access.fingerprint()[:24]}",
                    model=meta["model"],
                    provider=meta["provider"],
                    provider_label=meta["provider_label"],
                    embeddings=[
                        {
                            "chunk_id": record["chunk_id"],
                            "ordinal": record["ordinal"],
                            "content": record["content"],
                            "page": record["page"],
                            "section": record["section"],
                            "vector": record["vector_values"],
                            "metadata": record["provenance"],
                        }
                        for record in records
                    ],
                )
            except Exception as exc:  # noqa: BLE001 - never fake persistence
                raise StudioBackendError(
                    "Persistent vector storage failed "
                    f"({type(exc).__name__})."
                ) from exc
        elif self._settings_or_default().database_url:
            raise StudioBackendError(
                pg_reason or "Persistent vector storage is unavailable."
            )
        else:
            storage = {
                "persistent": False,
                "backend": "process-memory",
                "stored_total": len(records),
                "reason": (
                    "DATABASE_URL is not configured; vectors are temporary "
                    "process memory."
                ),
            }

        workflow = {
            "status": "completed",
            "provider": meta["provider"],
            "provider_label": meta["provider_label"],
            "model": meta["model"],
            "model_id": meta["model_id"],
            "dimensions": actual_dimensions,
            "sample_count": len(records),
            "chunk_count": len(upload.chunks),
            "document_id": upload.document_id,
            "created_at": created_at,
            "text_limit_chars": 8000,
            "observed_unit_length": meta["observed_unit_length"],
            "explanation": dict(meta["explanation"]),
            "offline_probe": meta["offline_probe"],
            "storage_backend": storage["backend"],
            "persistent": bool(storage.get("persistent")),
            "note": (
                "Real embeddings generated in Stage 3 from this document's "
                "active Stage 2 chunks and persisted in PostgreSQL + pgvector "
                "for this access scope. The shared FAISS corpus index is "
                "separate. Every stored vector belongs to the same model and "
                "dimension."
                if storage.get("persistent")
                else (
                    "Real embeddings generated in Stage 3 from this document's "
                    "active Stage 2 chunks, held in temporary process memory. "
                    + str(storage.get("reason") or "")
                )
            ),
        }
        upload.workflow_embedding = workflow
        upload.embedding = {
            "status": "completed",
            "provider": meta["provider"],
            "provider_label": meta["provider_label"],
            "model": meta["model"],
            "model_id": meta["model_id"],
            "dimensions": actual_dimensions,
            "normalized": meta["observed_unit_length"],
            "reason": "",
            "sample_count": len(records),
            "vector_count": len(records),
            "created_at": created_at,
        }
        upload.session_vectors = records
        stored_count = int(storage.get("stored_total") or len(records))
        if storage.get("persistent"):
            upload.indexing = {
                "status": "persisted",
                "backend": "pgvector",
                "vector_store": "pgvector",
                "vector_count": stored_count,
                "indexed_at": created_at,
                "reason": (
                    "Stored in PostgreSQL + pgvector for this access scope; "
                    "the shared FAISS corpus index is separate."
                ),
            }
        else:
            upload.indexing = {
                "status": "temporary",
                "backend": "session-vector-store",
                "vector_store": "session",
                "vector_count": len(records),
                "indexed_at": created_at,
                "reason": str(
                    storage.get("reason")
                    or "Vectors are held in temporary process memory."
                ),
            }
        persisted = {
            "document_id": upload.document_id,
            "workflow_embedding": dict(workflow),
            "vector_count": stored_count,
            "storage": dict(storage),
            "downstream_invalidated": had_downstream,
            "replaced_incompatible": replaced_incompatible,
            "previous_model_id": previous_model_id or None,
            "previous_dimensions": previous_dimensions,
            "previous_vector_count": len(previous_vectors),
            "invalidation_note": (
                "Previous vectors from an incompatible model or dimension "
                "were discarded; retrieval results must be regenerated."
                if replaced_incompatible
                else ""
            ),
        }
        return {
            "available": True,
            "document": upload.public(),
            "provider": meta["provider"],
            "provider_label": meta["provider_label"],
            "model": meta["model"],
            "model_id": meta["model_id"],
            "dimensions": actual_dimensions,
            "latency_ms": round(total_latency, 3),
            "observed_unit_length": meta["observed_unit_length"],
            "explanation": dict(meta["explanation"]),
            "offline_probe": meta["offline_probe"],
            "text_limit_chars": 8000,
            "results": results,
            "persisted": persisted,
            "chunk_count": len(upload.chunks),
            "embedded_count": len(records),
            "note": workflow["note"],
        }

    def embedding_compare_models(
        self,
        access: RetrievalAccess,
        *,
        models: Sequence[Mapping[str, Any]],
        text: Optional[str] = None,
        document_id: Optional[str] = None,
        chunk_id: Optional[str] = None,
        dimensions: Optional[int] = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        selected_text = str(text or "").strip()
        source_chunk_id = str(chunk_id or "").strip() or None
        if not selected_text:
            if not document_id:
                raise StudioRequestError(
                    "Provide text or a document chunk to compare models."
                )
            upload = self._require_upload_with_chunks(access, document_id)
            chunk = (
                next(
                    (item for item in upload.chunks if item.chunk_id == chunk_id),
                    None,
                )
                if chunk_id
                else upload.chunks[0]
            )
            if chunk is None:
                raise StudioRequestError("Chunk not found for this document.")
            selected_text = chunk.content[:8000]
            source_chunk_id = chunk.chunk_id
        if len(selected_text) > 8000:
            raise StudioRequestError("text must be at most 8000 characters.")
        specs = list(models or [])
        if not specs:
            raise StudioRequestError("Select at least one model to compare.")
        if len(specs) > 6:
            raise StudioRequestError("At most six models can be compared at once.")
        results: List[Dict[str, Any]] = []
        for raw in specs:
            if not isinstance(raw, Mapping):
                raise StudioRequestError("Each model must be an object.")
            provider = str(raw.get("provider") or "")
            model = str(raw.get("model") or "")
            spec_dimensions = raw.get("dimensions")
            if spec_dimensions is None:
                spec_dimensions = dimensions
            try:
                result = generate_embeddings(
                    provider,
                    model,
                    [selected_text],
                    dimensions=(
                        int(spec_dimensions)
                        if spec_dimensions is not None
                        else None
                    ),
                )
            except ValueError as exc:
                raise StudioRequestError(str(exc)) from exc
            except EmbeddingError as exc:
                results.append(
                    {
                        "provider": provider,
                        "model": model,
                        "model_id": f"{provider}:{model}",
                        "available": False,
                        "reason": str(exc),
                    }
                )
                continue
            results.append(
                {
                    "available": True,
                    "provider": result["provider"],
                    "provider_label": result["provider_label"],
                    "model": result["model"],
                    "model_id": result["model_id"],
                    "dimensions": result["dimensions"],
                    "requested_dimensions": result["requested_dimensions"],
                    "latency_ms": result["latency_ms"],
                    "vector_preview": result["vector_previews"][0],
                    "vector_values": result["vectors"][0],
                    "vector_norm": result["norms"][0],
                    "observed_unit_length": result["observed_unit_length"],
                    "explanation": result["explanation"],
                    "offline_probe": result["offline_probe"],
                }
            )
        return {
            "available": True,
            "text": selected_text,
            "chunk_id": source_chunk_id,
            "results": results,
            "note": (
                "Each model produces its own vector space. Vectors from "
                "different models or dimensions are not compared with cosine "
                "similarity because their axes do not share a meaning."
            ),
        }

    def embedding_similarity(
        self,
        access: RetrievalAccess,
        *,
        provider: str,
        model: str,
        sentences: Sequence[str],
        dimensions: Optional[int] = None,
    ) -> Dict[str, Any]:
        ensure_retrieval_access(access)
        try:
            return similarity_experiment(
                provider,
                model,
                sentences,
                dimensions=dimensions,
            )
        except ValueError as exc:
            raise StudioRequestError(str(exc)) from exc
        except EmbeddingError as exc:
            raise StudioRequestError(str(exc)) from exc

    def embedding_influence(
        self,
        access: RetrievalAccess,
        *,
        provider: str,
        model: str,
        text: str,
        token_index: Optional[int] = None,
        word: Optional[str] = None,
        dimensions: Optional[int] = None,
    ) -> Dict[str, Any]:
        ensure_retrieval_access(access)
        try:
            return influence_analysis(
                provider,
                model,
                text,
                dimensions=dimensions,
                token_index=token_index,
                word=word,
            )
        except ValueError as exc:
            raise StudioRequestError(str(exc)) from exc
        except EmbeddingError as exc:
            raise StudioRequestError(str(exc)) from exc

    def ollama_pull_start(
        self, access: RetrievalAccess, *, model: str
    ) -> Dict[str, Any]:
        ensure_retrieval_access(access)
        try:
            return self.ollama_pulls.start(
                model, owner=access.fingerprint()
            )
        except ValueError as exc:
            raise StudioRequestError(str(exc)) from exc

    def ollama_pull_status(
        self, access: RetrievalAccess, *, job_id: str
    ) -> Dict[str, Any]:
        ensure_retrieval_access(access)
        job = self.ollama_pulls.public(job_id, owner=access.fingerprint())
        if job is None:
            raise StudioNotFoundError("Ollama pull job not found.")
        return job

    # -- vector database playground ---------------------------------------
    def _require_vector_playground_store(
        self, access: RetrievalAccess
    ) -> Any:
        store, reason = self._pgvector_store()
        if store is None:
            raise StudioBackendError(
                reason or "PostgreSQL/pgvector is unavailable."
            )
        return store

    def _experiment_embedding_model(self) -> Tuple[str, str, int]:
        settings = self._settings_or_default()
        provider = str(settings.embedding_provider or "").strip()
        model = str(settings.embedding_model or "").strip()
        dimensions = int(settings.embedding_dim or 0)
        if not provider or not model or dimensions <= 0:
            raise StudioRequestError(
                "No embedding model is configured for experiments."
            )
        return provider, model, dimensions

    def vector_database_overview(
        self, access: RetrievalAccess
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        store = self._require_vector_playground_store(access)
        schema = store.inspect_schema(access)
        documents = store.list_upload_documents(access)
        experiments = store.list_vector_experiments(access)
        vector_count = sum(len(item.get("vectors") or []) for item in documents)
        chunk_count = sum(int(item.get("chunk_count") or 0) for item in documents)
        return {
            "available": True,
            "backend": "pgvector",
            "persistent": True,
            "process_local": False,
            "schema": schema,
            "documents": documents,
            "document_count": len(documents),
            "chunk_count": chunk_count,
            "vector_count": vector_count,
            "experiments": experiments,
            "experiment_count": len(experiments),
            "note": (
                "All values are read from PostgreSQL + pgvector for this access "
                "scope. Uploaded-document records and isolated experiments are "
                "separate; the shared FAISS corpus index is not part of this "
                "playground."
            ),
        }

    def vector_database_records(
        self,
        access: RetrievalAccess,
        *,
        document_id: Optional[str] = None,
        limit: int = 200,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        store = self._require_vector_playground_store(access)
        records = store.list_upload_vectors(
            access, document_id=document_id, limit=limit
        )
        documents = store.list_upload_documents(access)
        experiments = store.list_vector_experiments(access)
        return {
            "available": True,
            "backend": "pgvector",
            "records": records,
            "count": len(records),
            "documents": documents,
            "experiments": experiments,
            "note": (
                "Records are scoped by access fingerprint, tenant, and ACL. "
                "Full vector values are returned for the caller's own records."
            ),
        }

    def vector_database_search(
        self,
        access: RetrievalAccess,
        *,
        query: str,
        top_k: int = 5,
        metric: str = "cosine",
        document_id: Optional[str] = None,
        include_experiments: bool = False,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        cleaned = str(query or "").strip()
        if not cleaned:
            raise StudioRequestError("query is required.")
        if len(cleaned) > 2000:
            raise StudioRequestError("query must be at most 2000 characters.")
        k = max(1, min(20, int(top_k or 5)))
        metric_name = str(metric or "cosine").strip().lower()
        if metric_name not in {"cosine", "l2", "inner_product"}:
            raise StudioRequestError(
                "metric must be cosine, l2, or inner_product."
            )
        store = self._require_vector_playground_store(access)
        records = store.list_upload_vectors(
            access, document_id=document_id, limit=2000
        )
        models = {
            (
                str(item.get("provider") or ""),
                str(item.get("model") or ""),
                int(item.get("dimensions") or 0),
            )
            for item in records
            if item.get("model") and item.get("dimensions")
        }
        if len(models) > 1:
            raise StudioRequestError(
                "Stored vectors use more than one embedding model. Select one "
                "document before searching."
            )
        if models:
            provider, model, dimensions = next(iter(models))
        else:
            provider, model, dimensions = self._experiment_embedding_model()
        model_id = f"{provider}:{model}" if provider else model
        vector, embedding_info = _embed_query_for_stored_model(
            provider=provider,
            model=model,
            model_id=model_id,
            dimensions=dimensions,
            query=cleaned,
        )
        hits = store.search_upload_vectors(
            vector,
            access=access,
            k=k,
            model=model,
            dimensions=dimensions,
            document_id=document_id,
            metric=metric_name,
            include_experiments=include_experiments,
        )
        metric_explanation = {
            "cosine": (
                "Cosine ranks by vector direction; the score is 1 - cosine "
                "distance, where 1 means the same direction."
            ),
            "l2": (
                "Euclidean (L2) ranks by straight-line distance; the displayed "
                "score is 1 / (1 + distance), so closer is higher."
            ),
            "inner_product": (
                "Inner product ranks by dot product; the displayed score is the "
                "dot product (it can be negative)."
            ),
        }[metric_name]
        return {
            "available": True,
            "query": cleaned,
            "metric": metric_name,
            "top_k": k,
            "model": model,
            "model_id": model_id,
            "dimensions": dimensions,
            "embedding": embedding_info,
            "results": [
                {
                    "rank": hit.rank,
                    "chunk_id": hit.chunk_id,
                    "document_id": hit.document_id,
                    "document_name": hit.title,
                    "version": hit.version,
                    "page": hit.page,
                    "section": hit.section,
                    "content": hit.content,
                    "score": hit.score,
                    "distance": (hit.metadata or {}).get("distance"),
                    "backend": hit.backend,
                    "source": (
                        "experiment"
                        if hit.backend == "pgvector-experiment"
                        else "upload"
                    ),
                    "metadata": hit.metadata,
                }
                for hit in hits
            ],
            "result_count": len(hits),
            "explanation": metric_explanation,
            "note": (
                "Scores are comparable only within this metric and model. "
                "Uploaded-document and experiment records are labelled "
                "separately."
            ),
        }

    def vector_database_sql(
        self, access: RetrievalAccess, *, sql_text: str
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        store = self._require_vector_playground_store(access)
        from ..rag.store import StoreError

        try:
            return store.run_readonly_query(access, sql_text)
        except StoreError as exc:
            raise StudioRequestError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - never leak SQL details
            raise StudioBackendError(
                f"SQL execution failed ({type(exc).__name__})."
            ) from exc

    def _playground_vector(
        self, access: RetrievalAccess, record_id: str
    ) -> Optional[Dict[str, Any]]:
        store = self._require_vector_playground_store(access)
        record = store.get_upload_vector(access, record_id)
        if record is not None:
            return {**record, "source": "upload"}
        experiment = store.get_vector_experiment(access, record_id)
        if experiment is not None:
            return {**experiment, "source": "experiment"}
        return None

    def vector_database_compare(
        self,
        access: RetrievalAccess,
        *,
        left_id: str,
        right_id: str,
        metric: str = "cosine",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        left = self._playground_vector(access, left_id)
        right = self._playground_vector(access, right_id)
        if left is None or right is None:
            raise StudioNotFoundError("Vector record not found.")
        left_vector = [float(value) for value in left.get("vector_values") or []]
        right_vector = [float(value) for value in right.get("vector_values") or []]
        if not left_vector or not right_vector:
            raise StudioRequestError("Both records need stored vector values.")
        if len(left_vector) != len(right_vector):
            raise StudioRequestError(
                "These vectors have different dimensions and cannot be compared."
            )
        dot = sum(a * b for a, b in zip(left_vector, right_vector))
        left_norm = math.sqrt(sum(value * value for value in left_vector))
        right_norm = math.sqrt(sum(value * value for value in right_vector))
        cosine = (
            dot / (left_norm * right_norm)
            if left_norm > 0 and right_norm > 0
            else None
        )
        l2 = math.sqrt(
            sum((a - b) ** 2 for a, b in zip(left_vector, right_vector))
        )
        manhattan = sum(abs(a - b) for a, b in zip(left_vector, right_vector))
        differences = [
            {
                "index": index,
                "left": left_value,
                "right": right_value,
                "delta": right_value - left_value,
                "abs_delta": abs(right_value - left_value),
            }
            for index, (left_value, right_value) in enumerate(
                zip(left_vector, right_vector)
            )
        ]
        top_differences = sorted(
            differences, key=lambda item: item["abs_delta"], reverse=True
        )[:16]
        metric_name = str(metric or "cosine").strip().lower()
        return {
            "available": True,
            "metric": metric_name,
            "dimensions": len(left_vector),
            "same_dimensions": True,
            "left": left,
            "right": right,
            "metrics": {
                "cosine_similarity": (
                    round(cosine, 6) if cosine is not None else None
                ),
                "cosine_distance": (
                    round(1.0 - cosine, 6) if cosine is not None else None
                ),
                "l2_distance": round(l2, 6),
                "inner_product": round(dot, 6),
                "manhattan_distance": round(manhattan, 6),
                "mean_abs_delta": round(
                    sum(item["abs_delta"] for item in differences)
                    / len(differences),
                    6,
                ),
                "max_abs_delta": round(
                    max(item["abs_delta"] for item in differences), 6
                ),
            },
            "top_differences": top_differences,
            "explanation": (
                "Cosine compares direction and ignores length; L2 compares "
                "straight-line distance; inner product also depends on vector "
                "length. A large per-dimension delta means that coordinate "
                "changed more, not that it has a human-readable meaning."
            ),
            "note": (
                "Both records belong to your access scope. Uploaded and "
                "experimental records are labelled; nothing was modified."
            ),
        }

    def vector_experiment_list(
        self, access: RetrievalAccess
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        store = self._require_vector_playground_store(access)
        experiments = store.list_vector_experiments(access)
        return {
            "available": True,
            "backend": "pgvector",
            "table": "vector_experiments",
            "experiments": experiments,
            "count": len(experiments),
            "note": (
                "Experiments are isolated from uploaded-document records and "
                "scoped to your access fingerprint."
            ),
        }

    def vector_experiment_create(
        self,
        access: RetrievalAccess,
        *,
        label: str,
        content: str,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        cleaned = str(content or "").strip()
        if not cleaned:
            raise StudioRequestError("content is required.")
        if len(cleaned) > 8000:
            raise StudioRequestError("content must be at most 8000 characters.")
        store = self._require_vector_playground_store(access)
        provider, model, dimensions = self._experiment_embedding_model()
        model_id = f"{provider}:{model}"
        vector, info = _embed_query_for_stored_model(
            provider=provider,
            model=model,
            model_id=model_id,
            dimensions=dimensions,
            query=cleaned,
        )
        record = store.create_vector_experiment(
            access,
            label=str(label or "Experiment")[:160],
            content=cleaned,
            vector=vector,
            model=model,
            provider=provider,
            provider_label=info.get("backend") or provider,
        )
        return {
            "available": True,
            "record": record,
            "model": model,
            "dimensions": dimensions,
            "latency_ms": info.get("latency_ms"),
            "note": "Stored only in vector_experiments; upload records were not changed.",
        }

    def vector_experiment_update(
        self,
        access: RetrievalAccess,
        *,
        experiment_id: str,
        label: Optional[str] = None,
        content: Optional[str] = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        store = self._require_vector_playground_store(access)
        existing = store.get_vector_experiment(access, experiment_id)
        if existing is None:
            raise StudioNotFoundError("Experiment not found.")
        vector = None
        model = None
        provider = None
        provider_label = None
        if content is not None:
            cleaned = str(content).strip()
            if not cleaned:
                raise StudioRequestError("content cannot be empty.")
            if len(cleaned) > 8000:
                raise StudioRequestError("content must be at most 8000 characters.")
            provider, model, dimensions = self._experiment_embedding_model()
            vector, info = _embed_query_for_stored_model(
                provider=provider,
                model=model,
                model_id=f"{provider}:{model}",
                dimensions=dimensions,
                query=cleaned,
            )
            provider_label = info.get("backend") or provider
        record = store.update_vector_experiment(
            access,
            experiment_id,
            label=label,
            content=content,
            vector=vector,
            model=model,
            provider=provider,
            provider_label=provider_label,
        )
        if record is None:
            raise StudioNotFoundError("Experiment not found.")
        return {"available": True, "record": record}

    def vector_experiment_delete(
        self, access: RetrievalAccess, *, experiment_id: str
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        store = self._require_vector_playground_store(access)
        deleted = store.delete_vector_experiment(access, experiment_id)
        if not deleted:
            raise StudioNotFoundError("Experiment not found.")
        return {"available": True, "deleted": True, "id": experiment_id}

    def vector_experiment_reset(
        self, access: RetrievalAccess
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        store = self._require_vector_playground_store(access)
        deleted = store.reset_vector_experiments(access)
        return {"available": True, "deleted": deleted}

    def _require_playground_table(self, table_name: str) -> None:
        from ..rag.store import PLAYGROUND_TABLES

        if str(table_name or "") not in PLAYGROUND_TABLES:
            raise StudioNotFoundError("Table not found.")

    def vector_table_list(self, access: RetrievalAccess) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        store = self._require_vector_playground_store(access)
        tables = store.browse_tables(access)
        return {
            "available": True,
            "schema": self._settings_or_default().schema,
            "tables": tables,
            "count": len(tables),
            "note": (
                "Only access-scoped vector tables are exposed. System catalogs "
                "and shared corpus tables are not part of this browser."
            ),
        }

    def vector_table_metadata(
        self, access: RetrievalAccess, *, table_name: str
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._require_playground_table(table_name)
        store = self._require_vector_playground_store(access)
        return store.table_metadata(access, table_name)

    def vector_table_records(
        self,
        access: RetrievalAccess,
        *,
        table_name: str,
        page: int = 1,
        page_size: int = 25,
        sort_column: Optional[str] = None,
        sort_direction: str = "asc",
        search: str = "",
        filter_column: Optional[str] = None,
        filter_value: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._require_playground_table(table_name)
        store = self._require_vector_playground_store(access)
        return store.table_records(
            access,
            table_name,
            page=page,
            page_size=page_size,
            sort_column=sort_column,
            sort_direction=sort_direction,
            search=search,
            filter_column=filter_column,
            filter_value=filter_value,
        )

    def vector_table_record(
        self, access: RetrievalAccess, *, table_name: str, row_id: str
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._require_playground_table(table_name)
        store = self._require_vector_playground_store(access)
        record = store.table_record_detail(access, table_name, row_id)
        if not record.get("available"):
            raise StudioNotFoundError("Record not found.")
        return record

    # -- vector store ------------------------------------------------------
    def _faiss_docstore_records(
        self, access: RetrievalAccess, *, with_ids: bool = False
    ) -> Any:
        """Return authorized (access, metadata, content[, docstore_id]), denied, scanned."""

        records: List[Tuple[Any, ...]] = []
        denied = 0
        scanned = 0
        for vectorstore in _iter_faiss_vectorstores(self.retriever):
            docstore = getattr(vectorstore, "docstore", None)
            mapping = getattr(docstore, "_dict", None)
            if not isinstance(mapping, Mapping):
                continue
            for docstore_id, document in list(mapping.items()):
                scanned += 1
                metadata = dict(getattr(document, "metadata", None) or {})
                try:
                    document_access = _metadata_document_access(metadata)
                    decision = authorize_document(document_access, access)
                except (AccessContextError, RetrievalError):
                    denied += 1
                    continue
                if not decision.allowed:
                    denied += 1
                    continue
                row: Tuple[Any, ...] = (
                    document_access,
                    metadata,
                    str(getattr(document, "page_content", "") or ""),
                )
                if with_ids:
                    row = (*row, str(docstore_id))
                records.append(row)
            break
        return records, denied, scanned

    @staticmethod
    def _faiss_vector_positions(vectorstore: Any) -> Dict[str, int]:
        mapping = getattr(vectorstore, "index_to_docstore_id", None)
        if not isinstance(mapping, Mapping):
            return {}
        positions: Dict[str, int] = {}
        for position, docstore_id in mapping.items():
            try:
                positions[str(docstore_id)] = int(position)
            except (TypeError, ValueError):
                continue
        return positions

    @staticmethod
    def _reconstruct_faiss_vector(
        index: Any, position: int, dimension: int
    ) -> Optional[List[float]]:
        reconstruct = getattr(index, "reconstruct", None)
        if not callable(reconstruct):
            return None
        try:
            raw = reconstruct(int(position))
            values = [float(value) for value in raw]
        except Exception:  # noqa: BLE001 - unsupported index types fail closed
            return None
        if dimension > 0 and len(values) != dimension:
            return None
        if not values or not all(math.isfinite(value) for value in values):
            return None
        return [round(value, 6) for value in values]

    def vector_store(
        self,
        access: RetrievalAccess,
        *,
        include_pgvector: bool = True,
        include_uploads: bool = True,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        faiss_payload: Dict[str, Any]
        vectorstores = _iter_faiss_vectorstores(self.retriever)
        if not vectorstores:
            faiss_payload = {
                "available": False,
                "backend": "faiss",
                "reason": (
                    "No configured FAISS vector store is attached to the "
                    "runtime retriever."
                ),
            }
        else:
            try:
                vectorstore = vectorstores[0]
                index = getattr(vectorstore, "index", None)
                total_vectors = int(getattr(index, "ntotal", 0) or 0)
                dimension = int(getattr(index, "d", 0) or 0)
                records, denied, scanned = self._faiss_docstore_records(
                    access, with_ids=True
                )
                positions = self._faiss_vector_positions(vectorstore)
                documents: Dict[str, Dict[str, Any]] = {}
                for document_access, metadata, _content, _docstore_id in records:
                    document_id = str(metadata.get("document_id") or "")
                    entry = documents.setdefault(
                        document_id,
                        {
                            "document_id": document_id,
                            "title": str(metadata.get("title") or ""),
                            "version": str(metadata.get("version") or ""),
                            "tenant_id": document_access.tenant_id,
                            "acl_tags": list(document_access.acl_tags),
                            "chunk_count": 0,
                        },
                    )
                    entry["chunk_count"] += 1
                chunk_payloads: List[Dict[str, Any]] = []
                vectors_available = False
                faiss_index = getattr(vectorstore, "index", None)
                for index, (document_access, metadata, content, docstore_id) in enumerate(
                    records[:50]
                ):
                    vector: Optional[List[float]] = None
                    position = positions.get(docstore_id)
                    if position is not None:
                        vector = self._reconstruct_faiss_vector(
                            faiss_index, position, dimension
                        )
                    if vector is not None:
                        vectors_available = True
                    entry: Dict[str, Any] = {
                        "chunk_id": str(metadata.get("chunk_id") or ""),
                        "document_id": str(metadata.get("document_id") or ""),
                        "title": str(metadata.get("title") or ""),
                        "version": str(metadata.get("version") or ""),
                        "page": (
                            metadata.get("page")
                            if isinstance(metadata.get("page"), int)
                            else None
                        ),
                        "section": str(metadata.get("section") or "")[:120],
                        "tenant_id": document_access.tenant_id,
                        "acl_tags": list(document_access.acl_tags),
                        "strategy": str(metadata.get("strategy") or "")[:40],
                        "content_preview": content[:240],
                        "content": content[:4000],
                        "content_full_truncated": len(content) > 4000,
                        "content_truncated": len(content) > 240,
                    }
                    if vector is not None:
                        entry["vector_preview"] = vector[:12]
                        entry["vector_dimension"] = len(vector)
                        if index < 5:
                            entry["vector_values"] = vector
                    chunk_payloads.append(entry)
                faiss_payload = {
                    "available": True,
                    "backend": "faiss",
                    "read_only": True,
                    "index": {
                        "total_vectors": total_vectors,
                        "dimension": dimension,
                    },
                    "documents": sorted(
                        documents.values(), key=lambda item: item["document_id"]
                    ),
                    "accessible_document_count": len(documents),
                    "accessible_chunk_count": len(records),
                    "denied_chunk_count": denied,
                    "scanned_chunks": scanned,
                    "embedding": {
                        "dimension": dimension,
                        "model": str(
                            getattr(
                                getattr(vectorstore, "embedding_function", None),
                                "model",
                                "",
                            )
                            or ""
                        )[:80],
                        "available": dimension > 0,
                    },
                    "chunks": chunk_payloads,
                    "chunk_count": len(records),
                    "chunks_truncated": len(records) > 50,
                    "vectors": (
                        {
                            "available": True,
                            "reason": (
                                "Vectors are read directly from the FAISS index "
                                "for authorized records only."
                            ),
                        }
                        if vectors_available
                        else {
                            "available": False,
                            "reason": (
                                "Raw vectors are held by the FAISS index and "
                                "are not reconstructed by this read-only "
                                "inspection (or this index type does not "
                                "support reconstruction)."
                            ),
                        }
                    ),
                    "note": (
                        "Index metadata and authorized document identifiers only; "
                        "unauthorized and pre-migration records are excluded."
                    ),
                }
            except Exception as exc:  # noqa: BLE001 - inspection is read-only
                faiss_payload = {
                    "available": False,
                    "backend": "faiss",
                    "reason": f"FAISS inspection failed ({type(exc).__name__}).",
                }

        settings = self._settings_or_default()
        pg_store, pg_reason = (
            self._pgvector_store()
            if include_pgvector
            else (None, "excluded from the Agent Inspector")
        )
        if not include_pgvector:
            pgvector_payload: Dict[str, Any] = {
                "available": False,
                "excluded": True,
                "backend": "pgvector",
                "reason": (
                    "RAG Studio vector storage is excluded from the Agent "
                    "Inspector."
                ),
            }
        elif not settings.database_url:
            pgvector_payload: Dict[str, Any] = {
                "available": False,
                "backend": "pgvector",
                "configured": False,
                "schema": settings.schema,
                "reason": "PostgreSQL/pgvector is not configured (DATABASE_URL is empty).",
            }
        elif pg_store is None:
            pgvector_payload = {
                "available": False,
                "backend": "pgvector",
                "configured": True,
                "schema": settings.schema,
                "reason": pg_reason or "PostgreSQL/pgvector is unavailable.",
            }
        else:
            try:
                status = pg_store.status()
                initialized = bool(status.get("initialized"))
                pgvector_payload = {
                    "available": initialized,
                    "backend": "pgvector",
                    "configured": True,
                    "schema": settings.schema,
                    "status": status,
                    "reason": (
                        ""
                        if initialized
                        else "pgvector schema is not initialized or the database is unreachable."
                    ),
                }
            except Exception as exc:  # noqa: BLE001 - report availability honestly
                pgvector_payload = {
                    "available": False,
                    "backend": "pgvector",
                    "configured": True,
                    "schema": settings.schema,
                    "reason": f"pgvector status check failed ({type(exc).__name__}).",
                }

        uploads = (
            self.uploads.list_for_access(access.fingerprint())
            if include_uploads
            else []
        )
        upload_payload = {
            "available": True,
            "excluded": not include_uploads,
            "count": len(uploads),
            "chunk_count": sum(len(item.chunks) for item in uploads),
            "token_estimate": sum(
                chunk.token_estimate for item in uploads for chunk in item.chunks
            ),
            "documents": [
                {
                    "document_id": item.document_id,
                    "filename": item.filename,
                    "source_type": item.source_type,
                    "chunk_count": len(item.chunks),
                    "vector_count": len(item.session_vectors),
                    "uploaded_at": item.uploaded_at,
                }
                for item in uploads
            ],
            "process_local": True,
        }
        session_documents: List[Dict[str, Any]] = []
        session_vector_total = 0
        persistent_documents: List[Dict[str, Any]] = []
        persistent_error = ""
        if pg_store is not None:
            try:
                persistent_documents = pg_store.list_upload_documents(access)
            except Exception as exc:  # noqa: BLE001 - report, never fake
                persistent_error = (
                    "Persisted upload vectors could not be read "
                    f"({type(exc).__name__})."
                )
        if pg_store is not None and not persistent_error:
            session_documents = persistent_documents
            session_vector_total = sum(
                len(item.get("vectors") or [])
                for item in persistent_documents
            )
            session_payload = {
                "available": True,
                "backend": "pgvector",
                "persistent": True,
                "storage_status": "persisted",
                "scope": "access_fingerprint",
                "documents": session_documents,
                "document_count": len(session_documents),
                "vector_count": session_vector_total,
                "process_local": False,
                "note": (
                    "Read from PostgreSQL + pgvector for your access scope. "
                    "These upload vectors survive application restarts and are "
                    "separate from the shared FAISS corpus index."
                ),
            }
        else:
            for item in uploads:
                vectors = [dict(record) for record in item.session_vectors]
                session_vector_total += len(vectors)
                if not vectors and not item.workflow_embedding:
                    continue
                session_documents.append(
                    {
                        "document_id": item.document_id,
                        "filename": item.filename,
                        "title": item.title,
                        "chunk_count": len(item.chunks),
                        "vector_count": len(vectors),
                        "embedding": dict(item.embedding),
                        "workflow_embedding": dict(item.workflow_embedding),
                        "vectors": vectors,
                    }
                )
            storage_error = persistent_error or (
                pg_reason if settings.database_url else ""
            )
            session_payload = {
                "available": True,
                "backend": "process-memory",
                "persistent": False,
                "storage_status": "temporary",
                "storage_error": storage_error,
                "scope": "access_fingerprint",
                "documents": session_documents,
                "document_count": len(session_documents),
                "vector_count": session_vector_total,
                "process_local": True,
                "note": (
                    (
                        "PostgreSQL/pgvector is unavailable; these vectors are "
                        "temporary process memory and will not survive a restart. "
                        + storage_error
                    )
                    if settings.database_url
                    else (
                        "DATABASE_URL is not configured; vectors are temporary "
                        "process memory. Configure PostgreSQL + pgvector for "
                        "persistent storage."
                    )
                ),
            }
        return {
            "available": True,
            "read_only": True,
            "faiss": faiss_payload,
            "pgvector": pgvector_payload,
            "uploads": upload_payload,
            "session": session_payload,
            "policy_version": RETRIEVAL_POLICY_VERSION,
        }

    # -- retrieval playground ---------------------------------------------
    def runtime_vector_store(self, access: RetrievalAccess) -> Dict[str, Any]:
        """Return only the agent runtime knowledge-base vector state.

        RAG Studio's experimental uploads and experiments are deliberately
        excluded so the Inspector cannot display another feature's records.
        """

        access = ensure_retrieval_access(access)
        payload = self.vector_store(
            access, include_pgvector=False, include_uploads=False
        )
        return {
            "available": bool(payload.get("available")),
            "read_only": True,
            "scope": "agent_runtime",
            "faiss": payload.get("faiss"),
            "pgvector": payload.get("pgvector"),
            "policy_version": payload.get("policy_version"),
            "note": (
                "Agent runtime knowledge-base index only. RAG Studio "
                "experimental uploads, session vectors, and experiments are "
                "excluded."
            ),
        }

    @staticmethod
    def _query_embedding_info(retriever: Any, query: str) -> Dict[str, Any]:
        """Describe the query embedding without triggering live provider calls."""

        target = retriever
        if isinstance(target, (_UploadVectorRetriever, _PgUploadVectorRetriever)):
            if target.last_embedding:
                return dict(target.last_embedding)
            return {
                "available": False,
                "backend": target.provider,
                "model": target.model,
                "model_id": target.model_id,
                "dimensions": target.dimensions,
                "reason": (
                    "Run a search to observe the query embedding for this "
                    "stored model."
                ),
            }
        if isinstance(target, _CombinedRetriever):
            target = target.primary
        if isinstance(target, _UploadRetriever):
            return {
                "available": False,
                "backend": "bm25",
                "reason": (
                    "BM25 lexical retrieval scores terms directly and does not "
                    "embed the query."
                ),
            }
        vectorstores = _iter_faiss_vectorstores(target)
        if not vectorstores:
            return {
                "available": False,
                "reason": (
                    "No vector store is attached to the active retriever, so "
                    "the query embedding cannot be inspected."
                ),
            }
        embedder = getattr(vectorstores[0], "embedding_function", None)
        if embedder is None:
            return {
                "available": False,
                "reason": (
                    "The vector store does not expose its embedding function."
                ),
            }
        model = str(
            getattr(embedder, "model", "")
            or getattr(embedder, "model_name", "")
            or type(embedder).__name__
        )[:80]
        dimensions = getattr(embedder, "dimensions", None)
        if isinstance(embedder, FakeEmbeddingProvider):
            started = time.perf_counter()
            vector = embedder.embed_query(query)
            return {
                "available": True,
                "backend": "fake-hash",
                "model": model,
                "dimensions": len(vector),
                "vector_preview": [round(value, 6) for value in vector[:8]],
                "latency_ms": round(
                    (time.perf_counter() - started) * 1000, 3
                ),
                "note": (
                    "Deterministic offline query vector; the full vector is "
                    "not transported."
                ),
            }
        return {
            "available": False,
            "model": model,
            "dimensions": dimensions if isinstance(dimensions, int) else None,
            "reason": (
                "Previewing this query embedding would invoke the configured "
                "live provider; the Studio does not make live calls during "
                "inspection."
            ),
        }

    def _upload_hits(
        self, access: RetrievalAccess, *, document_id: Optional[str] = None
    ) -> List[RetrievalHit]:
        hits: List[RetrievalHit] = []
        for upload in self.uploads.list_for_access(access.fingerprint()):
            if document_id and upload.document_id != document_id:
                continue
            document_access = DocumentAccess(
                tenant_id=upload.tenant_id, acl_tags=upload.acl_tags
            )
            spec = upload.loaded.spec
            for chunk in upload.chunks:
                hits.append(
                    RetrievalHit(
                        chunk_id=chunk.chunk_id,
                        document_id=spec.id,
                        title=spec.title,
                        version=spec.version,
                        content=chunk.content,
                        document_access=document_access,
                        page=chunk.page,
                        section=chunk.section,
                        metadata=dict(chunk.metadata or {}),
                        backend="uploads-bm25",
                    )
                )
        return hits

    def _document_corpus(
        self, access: RetrievalAccess, first_chunk: Optional[str] = None
    ) -> List[RetrievalHit]:
        hits: List[RetrievalHit] = []
        for spec in self.corpus_documents(access):
            if spec.source_type not in {"markdown", "html", "pdf"}:
                continue
            try:
                loaded = load_document(spec)
                chunks = chunk_document(loaded, strategy="recursive")
            except (LoaderError, ChunkingError, OSError):
                continue
            document_access = DocumentAccess(
                tenant_id=spec.tenant_id, acl_tags=spec.acl_tags
            )
            for chunk in chunks:
                hits.append(
                    RetrievalHit(
                        chunk_id=chunk.chunk_id,
                        document_id=spec.id,
                        title=spec.title,
                        version=spec.version,
                        content=chunk.content,
                        document_access=document_access,
                        page=chunk.page,
                        section=chunk.section,
                        metadata=dict(chunk.metadata or {}),
                        backend="corpus",
                    )
                )
        if first_chunk:
            # Normalize the helper signature for potential future scoping.
            del first_chunk
        return hits

    def retrieval_query(
        self,
        access: RetrievalAccess,
        *,
        query: str,
        k: int = 4,
        source: str = "configured",
        technique: str = "basic",
        document_id: Optional[str] = None,
        retrieval_top_k: Optional[int] = None,
        rerank_top_n: Optional[int] = None,
        rerank_strategy: Optional[str] = None,
        enable_reranking: bool = False,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        settings = self._settings_or_default()
        enable_reranking = bool(enable_reranking)
        if rerank_strategy is not None:
            strategy_name = str(rerank_strategy).strip().lower()
            if strategy_name not in {"lexical", "cross_encoder", "llm"}:
                raise StudioRequestError(
                    "rerank_strategy must be one of: lexical, cross_encoder, llm."
                )
            settings = settings.with_overrides(rerank_strategy=strategy_name)
        if enable_reranking:
            try:
                require_strategy_available(settings.rerank_strategy, self.platform)
            except RerankStrategyUnavailable as exc:
                raise StudioRequestError(str(exc)) from exc
        if technique not in {
            "basic",
            "rewrite",
            "decompose",
            "hybrid",
            "rerank",
            "advanced",
        }:
            raise StudioRequestError(
                "technique must be basic, rewrite, decompose, hybrid, rerank, or advanced."
            )
        configured = self.retriever if hasattr(self.retriever, "search") else None
        notes: List[str] = []
        sources_used: List[str] = []
        scope_id = str(document_id or "").strip()
        scope_kind = ""
        scope_title = ""
        upload_scope: Optional[UploadedDocument] = None
        persisted_upload: Optional[Dict[str, Any]] = None
        persisted_store: Optional[Any] = None
        if scope_id:
            upload_scope = self.uploads.get_for_access(
                access.fingerprint(), scope_id
            )
            if upload_scope is not None:
                scope_kind = "upload"
                scope_title = upload_scope.title
                if source == "configured":
                    raise StudioRequestError(
                        "The selected document is an uploaded document; choose "
                        "source='uploads' or 'both' for document-scoped "
                        "retrieval."
                    )
            else:
                spec = next(
                    (
                        item
                        for item in self.corpus_documents(access)
                        if item.id == scope_id
                    ),
                    None,
                )
                if spec is not None:
                    scope_kind = "shared_corpus"
                    scope_title = spec.title
                else:
                    candidate_store, _pg_reason = self._pgvector_store()
                    if candidate_store is not None:
                        persisted_upload = candidate_store.get_upload_document(
                            access, scope_id
                        )
                        persisted_store = candidate_store
                    if persisted_upload is None:
                        raise StudioNotFoundError("Document not found.")
                    scope_kind = "upload"
                    scope_title = str(
                        persisted_upload.get("filename")
                        or persisted_upload.get("title")
                        or scope_id
                    )
                    if source == "configured":
                        raise StudioRequestError(
                            "The selected document is an uploaded document; "
                            "choose source='uploads' or 'both' for "
                            "document-scoped retrieval."
                        )
        scope_payload = (
            {
                "document_id": scope_id,
                "kind": scope_kind,
                "title": scope_title,
                "restricted": True,
            }
            if scope_id
            else {
                "document_id": None,
                "kind": "all_visible",
                "title": "",
                "restricted": False,
            }
        )
        upload_hits = self._upload_hits(
            access,
            document_id=scope_id if scope_kind == "upload" else None,
        )
        if persisted_upload is not None:
            upload_hits = [
                RetrievalHit(
                    chunk_id=str(record.get("chunk_id") or ""),
                    document_id=str(record.get("document_id") or scope_id),
                    title=str(
                        record.get("filename")
                        or persisted_upload.get("filename")
                        or "Uploaded document"
                    ),
                    version=str(
                        (record.get("metadata") or {}).get("version")
                        or "upload"
                    ),
                    content=str(record.get("content") or ""),
                    document_access=DocumentAccess(
                        tenant_id=access.tenant_id,
                        acl_tags=tuple(access.acl_tags),
                    ),
                    page=record.get("page"),
                    section=str(record.get("section") or ""),
                    metadata=dict(record.get("metadata") or {}),
                    backend="pgvector-upload",
                )
                for record in (persisted_upload.get("vectors") or [])
            ]
        upload_retriever: Optional[SearchRetriever] = (
            _UploadRetriever(upload_hits) if upload_hits else None
        )
        if persisted_upload is not None and persisted_store is not None:
            workflow = dict(persisted_upload.get("workflow_embedding") or {})
            provider_name = str(workflow.get("provider") or "").strip()
            model_name = str(workflow.get("model") or "").strip()
            model_id = str(workflow.get("model_id") or "").strip()
            try:
                stored_dimensions = int(workflow.get("dimensions") or 0)
            except (TypeError, ValueError):
                stored_dimensions = 0
            if provider_name and model_name and model_id and stored_dimensions > 0:
                upload_retriever = _PgUploadVectorRetriever(
                    persisted_store,
                    provider=provider_name,
                    model=model_name,
                    model_id=model_id,
                    dimensions=stored_dimensions,
                    document_id=scope_id,
                )
                notes.append(
                    "Upload retrieval read persisted pgvector records and used "
                    f"the stored model {model_id} ({stored_dimensions} "
                    "dimensions) for both document and query vectors."
                )
        if (
            source in {"uploads", "both"}
            and persisted_upload is None
            and (not scope_id or upload_scope is not None)
        ):
            if scope_id:
                candidate_uploads: List[UploadedDocument] = (
                    [upload_scope] if upload_scope is not None else []
                )
            else:
                candidate_uploads = [
                    item
                    for item in self.uploads.list_for_access(
                        access.fingerprint()
                    )
                    if item.chunks
                ]
            semantic_groups: List[
                Tuple[str, str, str, int, Dict[str, List[float]]]
            ] = []
            for candidate in candidate_uploads:
                if not candidate.session_vectors:
                    continue
                workflow = dict(candidate.workflow_embedding or {})
                provider_name = str(workflow.get("provider") or "").strip()
                model_name = str(workflow.get("model") or "").strip()
                model_id = str(workflow.get("model_id") or "").strip()
                try:
                    stored_dimensions = int(workflow.get("dimensions") or 0)
                except (TypeError, ValueError):
                    stored_dimensions = 0
                # The offline hash probe stays lexical: its "vectors" are a
                # plumbing check, not semantic document vectors.
                if provider_name == "fake":
                    continue
                if (
                    not provider_name
                    or not model_name
                    or not model_id
                    or stored_dimensions <= 0
                ):
                    raise StudioBackendError(
                        "Stored session vectors are missing embedding model "
                        "identity or dimensions. Regenerate embeddings for "
                        "this document."
                    )
                records: Dict[str, List[float]] = {}
                for record in candidate.session_vectors:
                    if not isinstance(record, Mapping):
                        raise StudioBackendError(
                            "Stored session vector records are malformed."
                        )
                    record_identity = (
                        str(record.get("provider") or "").strip(),
                        str(record.get("model") or "").strip(),
                        str(record.get("model_id") or "").strip(),
                    )
                    if record_identity != (
                        provider_name,
                        model_name,
                        model_id,
                    ):
                        raise StudioBackendError(
                            "Stored session vectors mix embedding models in "
                            "one document collection. Regenerate embeddings "
                            "with a single model."
                        )
                    chunk_id = str(record.get("chunk_id") or "").strip()
                    if not chunk_id or chunk_id in records:
                        raise StudioBackendError(
                            "Stored session vectors contain missing or "
                            "duplicate chunk identifiers."
                        )
                    try:
                        vector = validate_embedding_vector(
                            record.get("vector_values"),
                            provider="Stored session embedding",
                            expected_dimensions=stored_dimensions,
                        )
                    except EmbeddingError as exc:
                        raise StudioBackendError(
                            f"Stored session vector is invalid ({chunk_id}): "
                            f"{exc}"
                        ) from exc
                    records[chunk_id] = vector
                if not records:
                    raise StudioBackendError(
                        "Stored session vectors contain no usable vectors. "
                        "Regenerate embeddings for this document."
                    )
                semantic_groups.append(
                    (
                        provider_name,
                        model_name,
                        model_id,
                        stored_dimensions,
                        records,
                    )
                )
            if semantic_groups:
                signatures = {
                    (
                        provider_name,
                        model_name,
                        model_id,
                        stored_dimensions,
                    )
                    for (
                        provider_name,
                        model_name,
                        model_id,
                        stored_dimensions,
                        _records,
                    ) in semantic_groups
                }
                if len(signatures) > 1:
                    raise StudioBackendError(
                        "Uploaded documents in scope have vectors from "
                        "different embedding models or dimensions. Clear the "
                        "session or regenerate embeddings with one model "
                        "before semantic retrieval."
                    )
                if len(semantic_groups) != len(candidate_uploads):
                    raise StudioBackendError(
                        "Some uploaded documents in scope have real "
                        "embeddings and others do not. Regenerate embeddings "
                        "for all documents or scope retrieval to one document."
                    )
                (
                    provider_name,
                    model_name,
                    model_id,
                    stored_dimensions,
                ) = next(iter(signatures))
                merged_records: Dict[str, List[float]] = {}
                for (
                    _provider,
                    _model,
                    _model_id,
                    _dimensions,
                    records,
                ) in semantic_groups:
                    merged_records.update(records)
                upload_retriever = _UploadVectorRetriever(
                    upload_hits,
                    merged_records,
                    provider=provider_name,
                    model=model_name,
                    model_id=model_id,
                    dimensions=stored_dimensions,
                )
                notes.append(
                    "Upload retrieval used the stored session model "
                    f"{model_id} ({stored_dimensions} dimensions) for both "
                    "document and query vectors."
                )
        base: Optional[SearchRetriever] = None

        if source == "configured":
            if configured is None:
                return {
                    "available": False,
                    "source": source,
                    "technique": technique,
                    "query": query,
                    "reason": (
                        "Configured retriever is not available on this runtime."
                    ),
                    "hits": [],
                    "policy_version": RETRIEVAL_POLICY_VERSION,
                    "scope": scope_payload,
                }
            base = configured
            sources_used = ["configured"]
            if scope_kind == "shared_corpus":
                notes.append(
                    "Document scope restricts configured retrieval results to "
                    "the selected shared-corpus document."
                )
        elif source == "uploads":
            if scope_kind == "shared_corpus":
                return {
                    "available": False,
                    "source": source,
                    "technique": technique,
                    "query": query,
                    "reason": (
                        "The selected shared-corpus document is not one of "
                        "your uploads."
                    ),
                    "hits": [],
                    "policy_version": RETRIEVAL_POLICY_VERSION,
                    "scope": scope_payload,
                }
            if upload_retriever is None:
                if upload_scope is not None:
                    reason = (
                        "The selected uploaded document has no active chunks. "
                        "Run Stage 2 chunking first."
                    )
                else:
                    reason = (
                        "No uploaded documents with active chunks are "
                        "available for this caller. Upload a document and run "
                        "Stage 2 chunking first."
                    )
                return {
                    "available": False,
                    "source": source,
                    "technique": technique,
                    "query": query,
                    "reason": reason,
                    "hits": [],
                    "policy_version": RETRIEVAL_POLICY_VERSION,
                    "scope": scope_payload,
                }
            base = upload_retriever
            sources_used = ["uploads"]
        elif source == "both":
            if scope_kind == "upload":
                if upload_retriever is None:
                    return {
                        "available": False,
                        "source": source,
                        "technique": technique,
                        "query": query,
                        "reason": (
                            "The selected uploaded document has no active "
                            "chunks. Run Stage 2 chunking first."
                        ),
                        "hits": [],
                        "policy_version": RETRIEVAL_POLICY_VERSION,
                        "scope": scope_payload,
                    }
                base = upload_retriever
                sources_used = ["uploads"]
                notes.append(
                    "Document scope restricts retrieval to the selected "
                    "upload; shared corpus sources are excluded."
                )
            elif scope_kind == "shared_corpus":
                if configured is None:
                    return {
                        "available": False,
                        "source": source,
                        "technique": technique,
                        "query": query,
                        "reason": (
                            "Configured retriever is not available on this "
                            "runtime."
                        ),
                        "hits": [],
                        "policy_version": RETRIEVAL_POLICY_VERSION,
                        "scope": scope_payload,
                    }
                base = configured
                sources_used = ["configured"]
                notes.append(
                    "Document scope restricts retrieval to the selected "
                    "shared-corpus document; uploads are excluded."
                )
            elif configured is not None and upload_retriever is not None:
                base = _CombinedRetriever(configured, upload_retriever)
                sources_used = ["configured", "uploads"]
            elif configured is not None:
                base = configured
                sources_used = ["configured"]
                notes.append(
                    "No uploaded documents with active chunks; searched the "
                    "configured retriever only."
                )
            elif upload_retriever is not None:
                base = upload_retriever
                sources_used = ["uploads"]
                notes.append(
                    "Configured retriever unavailable; searched caller uploads only."
                )
            else:
                return {
                    "available": False,
                    "source": source,
                    "technique": technique,
                    "query": query,
                    "reason": (
                        "Neither a configured retriever nor uploaded documents "
                        "with active chunks are available. Upload and run "
                        "Stage 2 chunking, or configure a retriever."
                    ),
                    "hits": [],
                    "policy_version": RETRIEVAL_POLICY_VERSION,
                    "scope": scope_payload,
                }
        else:
            raise StudioRequestError(
                "source must be configured, uploads, or both."
            )

        corpus: Optional[List[RetrievalHit]] = None
        if technique in {"hybrid", "advanced"}:
            if source == "uploads" or (
                scope_kind == "upload" and source == "both"
            ):
                corpus = upload_hits
            else:
                records, _denied, _scanned = self._faiss_docstore_records(access)
                if records:
                    corpus = [
                        RetrievalHit(
                            chunk_id=str(metadata.get("chunk_id") or ""),
                            document_id=str(metadata.get("document_id") or ""),
                            title=str(metadata.get("title") or "Document"),
                            version=str(metadata.get("version") or "unknown"),
                            content=content,
                            document_access=document_access,
                            page=(
                                int(metadata["page"])
                                if str(metadata.get("page") or "").isdigit()
                                else None
                            ),
                            section=str(metadata.get("section") or ""),
                            metadata=metadata,
                            backend="faiss-docstore",
                        )
                        for document_access, metadata, content in records
                        if not scope_id
                        or str(metadata.get("document_id") or "") == scope_id
                    ]
                if not corpus:
                    candidate_result, _latency = timed_search(
                        base, query, access=access, k=min(20, max(k * 3, 10))
                    )
                    corpus = [
                        hit
                        for hit in candidate_result.hits
                        if not scope_id or hit.document_id == scope_id
                    ]
                    notes.append(
                        "BM25 corpus built from vector candidates because no "
                        "authorized docstore/metadata corpus was available."
                    )

        final_n = (
            int(rerank_top_n) if rerank_top_n is not None else int(settings.rerank_top_n)
        )
        configured_top_k = (
            int(retrieval_top_k)
            if retrieval_top_k is not None
            else int(settings.retrieval_top_k)
        )
        if enable_reranking:
            final_n = max(1, min(20, final_n))
            configured_top_k = max(final_n, min(20, configured_top_k))
        initial_limit = configured_top_k if enable_reranking else k

        started = time.perf_counter()
        rewritten_query: Optional[str] = None
        subqueries: Optional[List[str]] = None
        try:
            if technique == "basic":
                result, latency_ms = timed_search(
                    base, query, access=access, k=initial_limit
                )
                backend = getattr(base, "last_backend", base.backend)
            elif technique == "rewrite":
                rewritten_query = rewrite_query(query)
                result, latency_ms = timed_search(
                    base, rewritten_query, access=access, k=initial_limit
                )
                backend = getattr(base, "last_backend", base.backend)
            elif technique == "decompose":
                subqueries = decompose_query(query)
                collected: List[RetrievalHit] = []
                seen_keys: set[str] = set()
                candidates = 0
                denied = 0
                fallback_used = False
                primary_error = ""
                for subquery in subqueries:
                    sub_result, _sub_latency = timed_search(
                        base, subquery, access=access, k=initial_limit
                    )
                    candidates += sub_result.candidate_count
                    denied += sub_result.denied_count
                    fallback_used = fallback_used or sub_result.fallback_used
                    primary_error = (
                        primary_error or sub_result.primary_error_category
                    )
                    for hit in sub_result.hits:
                        key = hit.chunk_id or (
                            f"{hit.document_id}|{hit.page}|{hit.section}"
                        )
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                        collected.append(hit)
                reranked = rerank_hits(query, collected, access=access, k=k)
                latency_ms = round(
                    (time.perf_counter() - started) * 1000, 2
                )
                result = RetrievalResult(
                    hits=tuple(reranked),
                    backend="decomposed",
                    requested_k=k,
                    candidate_count=candidates,
                    denied_count=denied,
                    policy_version=RETRIEVAL_POLICY_VERSION,
                    access_fingerprint=access.fingerprint(),
                    fallback_used=fallback_used,
                    primary_error_category=primary_error,
                )
                backend = "decomposed"
            elif technique == "hybrid":
                index = BM25Index(corpus or [])
                hybrid = HybridRetriever(base, index, candidate_multiplier=3)
                result, latency_ms = timed_search(
                    hybrid, query, access=access, k=initial_limit
                )
                backend = "hybrid"
            elif technique == "rerank":
                candidate_k = max(
                    1, min(20, max(configured_top_k, final_n))
                )
                reranker = (
                    build_configured_reranker(
                        settings.rerank_strategy, self.platform
                    )
                    if enable_reranking
                    else build_reranker(settings)
                )
                rerank_retriever = RerankingRetriever(
                    base,
                    reranker,
                    retrieval_top_k=candidate_k,
                    rerank_top_n=max(1, min(20, final_n)),
                    strategy=settings.rerank_strategy,
                )
                result, latency_ms = timed_search(
                    rerank_retriever,
                    query,
                    access=access,
                    k=max(1, min(20, final_n)),
                )
                backend = result.backend or "reranked"
            else:  # advanced
                config = AdvancedRagConfig(
                    hybrid=bool(corpus),
                    rerank=True,
                    rewrite=True,
                    decompose=True,
                    compress=True,
                    sentence_window=False,
                    auto_merge=False,
                    graph=False,
                    cache=False,
                    max_context_chars=1200,
                    candidate_multiplier=3,
                )
                pipeline = build_advanced_pipeline(
                    base, corpus=corpus or [], config=config
                )
                result, latency_ms = timed_search(
                    pipeline, query, access=access, k=initial_limit
                )
                backend = "advanced"
        except RetrievalError as exc:
            raise StudioBackendError(
                f"Retrieval failed: {str(exc) or exc.code}"
            ) from exc

        if enable_reranking and technique != "rerank":
            candidates = list(result.hits)[:configured_top_k]
            reranker = build_configured_reranker(
                settings.rerank_strategy, self.platform
            )
            stored_retriever = _StoredHitsRetriever(candidates)
            stored_k = max(1, len(candidates))
            rerank_retriever = RerankingRetriever(
                stored_retriever,
                reranker,
                retrieval_top_k=stored_k,
                rerank_top_n=max(1, min(final_n, stored_k)),
                strategy=settings.rerank_strategy,
            )
            result, rerank_latency = timed_search(
                rerank_retriever,
                query,
                access=access,
                k=max(1, min(final_n, stored_k)),
            )
            latency_ms += rerank_latency
            backend = result.backend or "reranked"

        result_hits = list(result.hits)
        if scope_id:
            result_hits = [
                hit for hit in result_hits if hit.document_id == scope_id
            ]
        hits = [
            {
                **hit.citation(snippet_chars=240),
                "rank": index,
                "backend": hit.backend or result.backend or backend,
            }
            for index, hit in enumerate(result_hits, start=1)
        ]
        scores = [
            float(hit.score) for hit in result_hits if hit.score is not None
        ]
        rerank_meta = (
            dict(rerank) if (rerank := getattr(result, "rerank", None)) else None
        )
        response_payload: Dict[str, Any] = {
            "available": True,
            "source": source,
            "sources_used": sources_used,
            "scope": scope_payload,
            "technique": technique,
            "query": query,
            "rewritten_query": rewritten_query,
            "subqueries": subqueries,
            "k": k,
            "latency_ms": latency_ms,
            "backend": result.backend or backend,
            "hits": hits,
            "hit_count": len(hits),
            "zero_hit": not hits,
            "top_score": (
                round(float(result_hits[0].score), 4)
                if result_hits and result_hits[0].score is not None
                else None
            ),
            "candidate_count": result.candidate_count,
            "denied_count": result.denied_count,
            "fallback_used": result.fallback_used,
            "primary_error_category": result.primary_error_category,
            "rerank": rerank_meta,
            "policy_version": result.policy_version,
            "query_processing": {
                "original": query,
                "rewritten": rewritten_query,
                "subqueries": subqueries,
                "technique": technique,
                "backend": result.backend or backend,
            },
            "embedding": self._query_embedding_info(base, query),
            "authorization": {
                "policy_version": result.policy_version,
                "authorized_hits": len(hits),
                "candidate_count": result.candidate_count,
                "denied_count": result.denied_count,
            },
            "score_summary": {
                "top": max(scores) if scores else None,
                "min": min(scores) if scores else None,
                "max": max(scores) if scores else None,
                "interpretation": (
                    "Scores come from the active backend and are only "
                    "comparable within one run."
                ),
            },
            "corpus": {
                "size": len(corpus or []),
                "configured_backend": settings.retrieval_backend,
            },
            "notes": notes,
            "process_local": True,
        }
        if enable_reranking:
            meta = rerank_meta or {}
            response_payload["optional_reranking"] = {
                "enabled": True,
                "strategy": settings.rerank_strategy,
                "retrieval_top_k": configured_top_k,
                "rerank_top_n": final_n,
                "fallback_used": bool(meta.get("fallback_used")),
                "fallback_reason": str(meta.get("fallback_reason") or ""),
                "proxy": bool(meta.get("proxy")),
                "initial_count": len(meta.get("before") or []),
                "final_count": len(meta.get("after") or []),
            }
        return response_payload

    # -- session clearing --------------------------------------------------
    def clear_session(self, access: RetrievalAccess) -> Dict[str, Any]:
        """Remove every upload and derived artifact owned by this caller."""

        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        report = self.uploads.delete_for_access(fingerprint)
        removed = dict(report.get("removed") or {})
        errors = list(report.get("errors") or [])
        pg_store, pg_reason = self._pgvector_store()
        persisted_deleted = 0
        if pg_store is not None:
            try:
                persisted_deleted = pg_store.delete_upload_vectors(access)
            except Exception:  # noqa: BLE001 - fail closed, never claim success
                errors.append("Persisted upload vectors could not be cleared.")
        elif self._settings_or_default().database_url:
            errors.append(
                pg_reason or "Persistent vector storage is unavailable."
            )
        removed["pgvector_vectors"] = persisted_deleted
        if persisted_deleted:
            # The same logical vectors may exist in process memory and the
            # database; report the persistent count without double-counting.
            removed["vectors"] = persisted_deleted
        preserved_documents = len(self.corpus_documents(access))
        cleared = bool(report.get("cleared")) and not errors
        return {
            "cleared": cleared,
            "scope": "access_fingerprint",
            "removed": {
                "uploaded_documents": int(removed.get("documents") or 0),
                "extracted_documents": int(
                    removed.get("extracted_documents") or 0
                ),
                "chunks": int(removed.get("chunks") or 0),
                "embeddings": int(removed.get("embeddings") or 0),
                "vectors": int(removed.get("vectors") or 0),
                "pgvector_vectors": persisted_deleted,
                "temp_files": int(removed.get("temp_files_removed") or 0),
            },
            "preserved": {
                "shared_corpus_documents": preserved_documents,
                "other_callers": True,
                "note": (
                    "Shared/system corpus documents (including demo corpus "
                    "documents) and other callers' uploads and experiments "
                    "are preserved."
                ),
            },
            "errors": errors,
            "note": (
                "Removed this caller's uploads, extracted content, chunks, "
                "embeddings, and stored upload vectors."
                if cleared
                else "Some session data could not be removed."
            ),
        }
