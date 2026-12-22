"""Inspector knowledge-base operations: versioned reprocessing, PDFs, chunks.

This module is additive to :class:`StudioRagLab`.  Every management mutation
runs through a staged, copy-on-write pipeline: a new version is prepared from
the document's real parsed content, chunker, and embedding provider, and the
active chunks/vectors are only switched after all requested stages succeed.
The previous working version stays intact and can be restored by rollback.
"""

from __future__ import annotations

import base64
import binascii
import copy
import json
import math
import time
import uuid
from dataclasses import replace as dataclass_replace
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..rag.access import RetrievalAccess, ensure_retrieval_access
from ..rag.chunking import ChunkingError, chunk_document
from ..rag.embedding_lab import generate_embeddings
from ..rag.embeddings import EmbeddingError, validate_embedding_vector
from ..rag.loaders import LoaderError, load_document, normalize_text
from ..rag.manifest import sha256_bytes
from ..rag.models import Chunk, DocumentSpec, LoadedDocument, TextBlock
from ..rag.settings import SUPPORTED_STRATEGIES
from .chunk_content import (
    CLEANING_OPTIONS,
    clean_chunk_content,
    compact_warnings,
    content_views,
    diagnose_chunk,
)
from .errors import StudioBackendError, StudioNotFoundError, StudioRequestError
from .rag_lab import (
    _PARAGRAPH_SPLIT,
    ALLOWED_UPLOAD_EXTENSIONS,
    MAX_UPLOAD_BYTES,
    StudioRagLab,
    UploadedDocument,
    UploadStageError,
    _embed_query_for_stored_model,
    _Lifecycle,
    _now_iso,
    _safe_filename,
)

MAX_VERSIONS_KEPT = 12
MAX_INSPECTOR_CHUNKS = 2000
MAX_CHUNK_CONTENT_CHARS = 12_000
MAX_FILE_BYTES = 25 * 1024 * 1024
_CORPUS_MEDIA_TYPES = {
    "pdf": "application/pdf",
    "markdown": "text/markdown; charset=utf-8",
    "html": "text/html; charset=utf-8",
    "text": "text/plain; charset=utf-8",
}


# ---------------------------------------------------------------------------
# State snapshots & version records
# ---------------------------------------------------------------------------


def _capture_state(upload: UploadedDocument) -> Dict[str, Any]:
    return {
        "filename": upload.filename,
        "title": upload.title,
        "source_type": upload.source_type,
        "loaded": upload.loaded,
        "chunks": list(upload.chunks),
        "chunk_config": copy.deepcopy(dict(upload.chunk_config or {})),
        "chunks_updated_at": upload.chunks_updated_at,
        "embedding": copy.deepcopy(dict(upload.embedding or {})),
        "workflow_embedding": copy.deepcopy(
            dict(upload.workflow_embedding or {})
        ),
        "session_vectors": copy.deepcopy(list(upload.session_vectors or [])),
        "indexing": copy.deepcopy(dict(upload.indexing or {})),
        "durations": copy.deepcopy(dict(upload.durations or {})),
        "lifecycle": copy.deepcopy(tuple(upload.lifecycle or ())),
        "page_count": upload.page_count,
        "sections": tuple(upload.sections or ()),
        "size_bytes": upload.size_bytes,
        "raw_text_sample": upload.raw_text_sample,
    }


def _apply_state(upload: UploadedDocument, state: Mapping[str, Any]) -> None:
    upload.filename = str(state.get("filename") or upload.filename)
    upload.title = str(state.get("title") or upload.title)
    upload.source_type = str(state.get("source_type") or upload.source_type)
    upload.loaded = state["loaded"]  # type: ignore[assignment]
    upload.chunks = list(state.get("chunks") or [])
    upload.chunk_config = copy.deepcopy(dict(state.get("chunk_config") or {}))
    upload.chunks_updated_at = str(state.get("chunks_updated_at") or "")
    upload.embedding = copy.deepcopy(dict(state.get("embedding") or {}))
    upload.workflow_embedding = copy.deepcopy(
        dict(state.get("workflow_embedding") or {})
    )
    upload.session_vectors = copy.deepcopy(
        list(state.get("session_vectors") or [])
    )
    upload.indexing = copy.deepcopy(dict(state.get("indexing") or {}))
    upload.durations = copy.deepcopy(dict(state.get("durations") or {}))
    upload.lifecycle = tuple(copy.deepcopy(list(state.get("lifecycle") or ())))
    upload.page_count = int(state.get("page_count") or 0)
    upload.sections = tuple(state.get("sections") or ())
    upload.size_bytes = int(state.get("size_bytes") or 0)
    upload.raw_text_sample = str(state.get("raw_text_sample") or "")


def _chunk_stats(chunks: Sequence[Chunk]) -> Dict[str, Any]:
    sizes = [len(chunk.content) for chunk in chunks]
    return {
        "chunk_count": len(chunks),
        "total_chars": sum(sizes),
        "total_tokens": sum(chunk.token_estimate for chunk in chunks),
        "avg_chars": round(sum(sizes) / len(sizes), 2) if sizes else 0,
        "min_chars": min(sizes) if sizes else 0,
        "max_chars": max(sizes) if sizes else 0,
    }


def _version_record(
    *,
    version_id: str,
    revision: int,
    operation: str,
    status: str,
    state: Mapping[str, Any],
    created_at: Optional[str] = None,
    parent_version_id: str = "",
    restored_from: str = "",
    note: str = "",
) -> Dict[str, Any]:
    chunks = list(state.get("chunks") or [])
    vectors = list(state.get("session_vectors") or [])
    chunk_config = dict(state.get("chunk_config") or {})
    embedding = dict(state.get("embedding") or {})
    indexing = dict(state.get("indexing") or {})
    workflow = dict(state.get("workflow_embedding") or {})
    loaded = state.get("loaded")
    spec = getattr(loaded, "spec", None)
    checksum = getattr(loaded, "checksum", "") or getattr(spec, "checksum", "")
    record: Dict[str, Any] = {
        "version_id": version_id,
        "revision": revision,
        "operation": operation,
        "status": status,
        "created_at": created_at or _now_iso(),
        "parent_version_id": parent_version_id or None,
        "restored_from": restored_from or None,
        "note": str(note or "")[:400],
        "filename": state.get("filename"),
        "title": state.get("title"),
        "source_type": state.get("source_type"),
        "size_bytes": int(state.get("size_bytes") or 0),
        "page_count": int(state.get("page_count") or 0),
        "checksum": checksum,
        "document_version": str(getattr(spec, "version", "") or ""),
        "config": {
            "chunking": copy.deepcopy(chunk_config),
            "strategy": chunk_config.get("active_strategy")
            or (chunks[0].strategy if chunks else None),
            "chunk_size": chunk_config.get("chunk_size"),
            "chunk_overlap": chunk_config.get("chunk_overlap"),
            "boundary_policy": chunk_config.get("boundary_policy"),
            "embedding": {
                "status": embedding.get("status"),
                "provider": embedding.get("provider")
                or workflow.get("provider"),
                "model": embedding.get("model") or workflow.get("model"),
                "model_id": embedding.get("model_id")
                or workflow.get("model_id"),
                "dimensions": embedding.get("dimensions")
                or workflow.get("dimensions"),
                "created_at": embedding.get("created_at")
                or workflow.get("created_at"),
            },
            "indexing": copy.deepcopy(indexing),
        },
        "counts": {
            "blocks": len(getattr(loaded, "blocks", ()) or ()),
            "pages": int(state.get("page_count") or 0),
            **_chunk_stats(chunks),
            "vector_count": len(vectors),
        },
        "active": status == "active",
    }
    return record


def _ensure_versions(upload: UploadedDocument) -> None:
    if upload.versions and upload.active_version_id in upload._version_states:
        return
    state = _capture_state(upload)
    version_id = upload.active_version_id or "v1"
    revision = max(1, int(upload.revision or 1))
    upload.revision = revision
    upload.active_version_id = version_id
    upload._version_states[version_id] = state
    initial = _version_record(
        version_id=version_id,
        revision=revision,
        operation="upload",
        status="active",
        state=state,
        created_at=upload.uploaded_at,
        note="Original uploaded document.",
    )
    existing = [
        item for item in upload.versions if item.get("version_id") != version_id
    ]
    upload.versions = [initial, *existing]
    for item in upload.versions:
        item["active"] = item.get("version_id") == version_id
        if item.get("version_id") != version_id:
            item["status"] = "superseded"


def _next_version_id(upload: UploadedDocument) -> Tuple[str, int]:
    highest = max(
        [int(item.get("revision") or 0) for item in upload.versions]
        + [int(upload.revision or 1)]
        + [0]
    )
    revision = highest + 1
    return f"v{revision}", revision


def _require_upload(
    lab: StudioRagLab, access: RetrievalAccess, document_id: str
) -> UploadedDocument:
    upload = lab.uploads.get_for_access(access.fingerprint(), document_id)
    if upload is not None:
        _ensure_versions(upload)
        return upload
    shared = next(
        (spec for spec in lab.corpus_documents(access) if spec.id == document_id),
        None,
    )
    if shared is not None:
        raise StudioRequestError(
            "Shared corpus documents are read-only reference material; "
            "upload a document to modify chunks, embeddings, or versions."
        )
    raise StudioNotFoundError("Document not found.")


# ---------------------------------------------------------------------------
# Pipeline stages
# ---------------------------------------------------------------------------


class _Pipeline:
    def __init__(self, operation: str) -> None:
        self.run_id = f"run_{uuid.uuid4().hex[:12]}"
        self.operation = operation
        self.started_at = _now_iso()
        self.start_perf = time.perf_counter()
        self.steps: List[Dict[str, Any]] = []
        self._active: Optional[Dict[str, Any]] = None

    def start(self, stage: str, detail: str = "") -> None:
        if self._active is not None:
            self.complete("Completed.")
        self._active = {
            "stage": stage,
            "status": "running",
            "started_at": _now_iso(),
            "ended_at": None,
            "duration_ms": None,
            "detail": str(detail or "")[:600],
            "error": None,
            "_started": time.perf_counter(),
        }

    def complete(self, detail: str = "") -> None:
        if self._active is None:
            return
        step = self._active
        step["status"] = "completed"
        step["ended_at"] = _now_iso()
        step["duration_ms"] = round(
            (time.perf_counter() - step.pop("_started")) * 1000, 2
        )
        if detail:
            step["detail"] = str(detail)[:600]
        self.steps.append(step)
        self._active = None

    def fail(self, message: str) -> None:
        if self._active is None:
            self.steps.append(
                {
                    "stage": "pipeline",
                    "status": "failed",
                    "started_at": _now_iso(),
                    "ended_at": _now_iso(),
                    "duration_ms": 0.0,
                    "detail": "",
                    "error": str(message)[:600],
                }
            )
            return
        step = self._active
        step["status"] = "failed"
        step["ended_at"] = _now_iso()
        step["duration_ms"] = round(
            (time.perf_counter() - step.pop("_started")) * 1000, 2
        )
        step["error"] = str(message)[:600]
        self.steps.append(step)
        self._active = None

    def skip(self, stage: str, reason: str) -> None:
        if self._active is not None:
            self.complete("Completed.")
        now = _now_iso()
        self.steps.append(
            {
                "stage": stage,
                "status": "skipped",
                "started_at": now,
                "ended_at": now,
                "duration_ms": 0.0,
                "detail": str(reason)[:600],
                "error": None,
            }
        )

    def snapshot(self, *, status: str) -> Dict[str, Any]:
        steps = list(self.steps)
        if self._active is not None:
            current = dict(self._active)
            current.pop("_started", None)
            steps.append(current)
        return {
            "run_id": self.run_id,
            "operation": self.operation,
            "status": status,
            "started_at": self.started_at,
            "ended_at": _now_iso() if status != "running" else None,
            "duration_ms": round(
                (time.perf_counter() - self.start_perf) * 1000, 2
            ),
            "steps": steps,
        }


def _history_entry(
    pipeline: _Pipeline,
    *,
    status: str,
    before_version_id: str,
    after_version_id: Optional[str],
    requested: Mapping[str, Any],
    error: str = "",
) -> Dict[str, Any]:
    payload = pipeline.snapshot(status=status)
    payload.update(
        {
            "id": pipeline.run_id,
            "before_version_id": before_version_id,
            "after_version_id": after_version_id,
            "requested": copy.deepcopy(dict(requested)),
            "error": str(error or "")[:600] or None,
        }
    )
    return payload


def _error_detail(exc: Exception) -> str:
    if isinstance(exc, (StudioRequestError, StudioBackendError, StudioNotFoundError)):
        return str(getattr(exc, "detail", exc))
    if isinstance(exc, (EmbeddingError, ChunkingError, LoaderError)):
        return str(exc)
    return f"Pipeline failed ({type(exc).__name__})."


def _last_pipeline_error(upload: UploadedDocument) -> str:
    runs = list(upload.processing_history or [])
    if not runs:
        return ""
    latest = runs[-1]
    if latest.get("status") != "failed":
        return ""
    return str(latest.get("error") or "The last processing pipeline failed.")


# ---------------------------------------------------------------------------
# Embedding & index helpers
# ---------------------------------------------------------------------------


def _generate_records(
    upload: UploadedDocument,
    chunks: Sequence[Chunk],
    *,
    provider: str,
    model: str,
    dimensions: Optional[int],
    version_id: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], int, float]:
    selected = list(chunks)
    if not selected:
        raise StudioRequestError("Select at least one chunk to embed.")
    collected: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    total_latency = 0.0
    batch_size = 32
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
                        "The embedding provider changed model or provenance "
                        f"between batches ({key})."
                    )
            if batch_result.get("dimensions") != meta.get("dimensions"):
                raise EmbeddingError(
                    "The embedding provider returned inconsistent dimensions "
                    "between batches."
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
                "The embedding provider returned an incomplete batch of vectors."
            )
        total_latency += float(batch_result.get("latency_ms") or 0.0)
        for chunk, vector, preview, norm in zip(batch, vectors, previews, norms):
            validated = validate_embedding_vector(
                vector,
                provider="The embedding provider",
                expected_dimensions=batch_dimensions,
            )
            if len(preview) != min(12, batch_dimensions):
                raise EmbeddingError(
                    "The embedding provider returned a malformed vector preview."
                )
            if norm != norm:
                raise EmbeddingError(
                    "The embedding provider returned a non-finite vector norm."
                )
            collected.append(
                {
                    "chunk": chunk,
                    "vector": validated,
                    "preview": [round(value, 6) for value in preview],
                    "norm": float(norm),
                }
            )
    if not collected or not meta:
        raise StudioRequestError(
            "The embedding provider returned no vectors for the selected chunks."
        )
    actual_dimensions = len(collected[0]["vector"])
    if any(len(item["vector"]) != actual_dimensions for item in collected):
        raise StudioRequestError(
            "The embedding provider returned inconsistent vector dimensions; "
            "nothing was stored."
        )
    created_at = _now_iso()
    records: List[Dict[str, Any]] = []
    for item in collected:
        chunk = item["chunk"]
        vector = item["vector"]
        norm = item["norm"]
        records.append(
            {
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
                "dimensions": actual_dimensions,
                "vector_preview": item["preview"],
                "vector_values": vector,
                "vector_norm": norm,
                "provider": meta["provider"],
                "provider_label": meta["provider_label"],
                "model": meta["model"],
                "model_id": meta["model_id"],
                "normalized": abs(norm - 1.0) <= 1e-3,
                "created_at": created_at,
                "status": "stored",
                "provenance": {
                    "stage": "inspector_reprocess",
                    "version_id": version_id,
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
        )
    return records, meta, actual_dimensions, total_latency


def _sync_persistent_vectors(
    lab: StudioRagLab,
    access: RetrievalAccess,
    upload: UploadedDocument,
    *,
    records: Sequence[Mapping[str, Any]],
    workflow: Mapping[str, Any],
) -> Dict[str, Any]:
    settings = lab._settings_or_default()
    pg_store, pg_reason = lab._pgvector_store()
    if pg_store is None:
        if settings.database_url:
            raise StudioBackendError(
                pg_reason or "Persistent vector storage is unavailable."
            )
        return {
            "persistent": False,
            "backend": "process-memory",
            "stored_total": len(records),
            "reason": (
                "DATABASE_URL is not configured; vectors are temporary "
                "process memory."
            ),
        }
    try:
        if not records:
            deleted = pg_store.delete_upload_vectors(
                access, upload_id=upload.document_id
            )
            return {
                "persistent": True,
                "backend": "pgvector",
                "table": "upload_vectors",
                "stored_total": 0,
                "deleted_obsolete": int(deleted or 0),
            }
        dimensions = {
            len(record.get("vector_values") or [])
            for record in records
            if isinstance(record, Mapping)
        }
        if len(dimensions) != 1 or 0 in dimensions:
            raise StudioBackendError(
                "Generated embeddings do not have consistent vector dimensions; "
                "nothing was persisted."
            )
        actual_dimensions = next(iter(dimensions))
        configured_dimension = int(getattr(pg_store, "dimension", 0) or 0)
        if configured_dimension and actual_dimensions != configured_dimension:
            raise StudioBackendError(
                f"Embedding dimension mismatch: generated vectors have "
                f"{actual_dimensions} dimensions but pgvector is configured for "
                f"{configured_dimension} (EMBEDDING_DIM). Set "
                f"EMBEDDING_DIM={actual_dimensions} before initializing the "
                "database, or choose a model that produces "
                f"{configured_dimension}-dimensional vectors."
            )
        stored = pg_store.upsert_upload_vectors(
            access,
            upload_id=upload.document_id,
            document_id=upload.document_id,
            document_name=upload.filename,
            session_id=f"studio:{access.fingerprint()[:24]}",
            model=str(workflow.get("model") or ""),
            provider=str(workflow.get("provider") or ""),
            provider_label=str(workflow.get("provider_label") or ""),
            embeddings=[
                {
                    "chunk_id": record.get("chunk_id"),
                    "ordinal": record.get("ordinal"),
                    "content": record.get("content"),
                    "page": record.get("page"),
                    "section": record.get("section"),
                    "vector": record.get("vector_values"),
                    "metadata": record.get("provenance") or {},
                }
                for record in records
                if isinstance(record, Mapping)
            ],
        )
        return stored if isinstance(stored, dict) else {"persistent": True}
    except StudioBackendError:
        raise
    except Exception as exc:  # noqa: BLE001 - honest, atomic failure
        raise StudioBackendError(
            f"Persistent vector storage failed ({type(exc).__name__})."
        ) from exc


def _workflow_from_meta(
    upload: UploadedDocument,
    meta: Mapping[str, Any],
    *,
    dimensions: int,
    chunk_count: int,
    storage: Mapping[str, Any],
    version_id: str,
    component_count: int,
    created_at: str,
) -> Dict[str, Any]:
    return {
        "status": "completed",
        "provider": meta["provider"],
        "provider_label": meta["provider_label"],
        "model": meta["model"],
        "model_id": meta["model_id"],
        "dimensions": dimensions,
        "sample_count": component_count,
        "chunk_count": chunk_count,
        "document_id": upload.document_id,
        "version_id": version_id,
        "created_at": created_at,
        "text_limit_chars": 8000,
        "observed_unit_length": meta.get("observed_unit_length"),
        "explanation": dict(meta.get("explanation") or {}),
        "offline_probe": meta.get("offline_probe"),
        "storage_backend": storage.get("backend"),
        "persistent": bool(storage.get("persistent")),
        "note": (
            "Real embeddings generated from this version's active chunks and "
            "persisted for this access scope."
            if storage.get("persistent")
            else (
                "Real embeddings generated from this version's active chunks, "
                "held in temporary process memory. "
                + str(storage.get("reason") or "")
            )
        ),
    }


def _embedding_summary(
    meta: Mapping[str, Any], dimensions: int, *, count: int, created_at: str
) -> Dict[str, Any]:
    return {
        "status": "completed",
        "provider": meta["provider"],
        "provider_label": meta["provider_label"],
        "model": meta["model"],
        "model_id": meta["model_id"],
        "dimensions": dimensions,
        "normalized": meta.get("observed_unit_length"),
        "reason": "",
        "sample_count": count,
        "vector_count": count,
        "created_at": created_at,
    }


def _indexing_summary(
    storage: Mapping[str, Any], *, count: int, created_at: str
) -> Dict[str, Any]:
    if storage.get("persistent"):
        return {
            "status": "persisted",
            "backend": "pgvector",
            "vector_store": "pgvector",
            "vector_count": int(storage.get("stored_total") or count),
            "indexed_at": created_at,
            "reason": (
                "Stored in PostgreSQL + pgvector for this access scope; the "
                "shared FAISS corpus index is separate."
            ),
        }
    return {
        "status": "temporary",
        "backend": "session-vector-store",
        "vector_store": "session",
        "vector_count": count,
        "indexed_at": created_at,
        "reason": str(
            storage.get("reason")
            or "Vectors are held in temporary process memory."
        ),
    }


def _public_result(
    upload: UploadedDocument,
    pipeline: _Pipeline,
    *,
    status: str,
    before_version_id: str,
    after_version_id: Optional[str],
    error: str = "",
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "available": True,
        "status": status,
        "document": upload.public(),
        "before_version_id": before_version_id,
        "after_version_id": after_version_id,
        "active_version_id": upload.active_version_id,
        "pipeline": pipeline.snapshot(status=status),
        "processing_history": [dict(item) for item in upload.processing_history],
        "error": error or None,
    }
    if extra:
        payload.update(extra)
    return payload


# ---------------------------------------------------------------------------
# Reprocess / rollback / replace / delete
# ---------------------------------------------------------------------------


def _discover_default_embedding(
    lab: StudioRagLab, access: RetrievalAccess
) -> Tuple[str, str, Optional[int]]:
    """Pick a real, currently available embedding model for automatic processing."""

    try:
        payload = lab.embedding_models(access, refresh=True)
    except Exception:  # noqa: BLE001 - discovery failure is reported below
        payload = {}
    candidates: List[Mapping[str, Any]] = []
    for item in (payload.get("models") if isinstance(payload, Mapping) else []) or []:
        if not isinstance(item, Mapping):
            continue
        provider = str(item.get("provider") or "").strip()
        model = str(item.get("model") or "").strip()
        if not item.get("available") or not provider or not model:
            continue
        # The offline fake probe is only used when explicitly requested.
        if provider == "fake":
            continue
        candidates.append(item)

    def _rank(item: Mapping[str, Any]) -> int:
        provider = str(item.get("provider") or "")
        model = str(item.get("model") or "")
        if provider == "ollama" and model.split(":")[0] == "nomic-embed-text":
            return 0
        if provider == "ollama":
            return 1
        if provider == "gemini" and model == "gemini-embedding-2":
            return 2
        if provider == "gemini":
            return 3
        if provider == "openai_compat":
            return 4
        if provider == "sentence_transformers":
            return 5
        return 6

    candidates.sort(key=_rank)
    if candidates:
        chosen = candidates[0]
        provider = str(chosen.get("provider") or "").strip()
        model = str(chosen.get("model") or "").strip()
        # Ollama defines its own dimensions; passing dimensions would be rejected.
        dimensions = None if provider == "ollama" else None
        return provider, model, dimensions
    raise StudioRequestError(
        "No embedding model is available for automatic embedding. Install an "
        "Ollama embedding model (for example `ollama pull nomic-embed-text`), "
        "configure GEMINI_API_KEY and ALLOW_LIVE_PROVIDER_CALLS=1, or select "
        "an available provider and model explicitly."
    )


def reprocess_document(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    operation: Optional[str] = None,
    strategy: Optional[str] = None,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
    boundary_policy: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    dimensions: Optional[int] = None,
    note: str = "",
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    upload = _require_upload(lab, access, document_id)
    requested_operation = str(operation or "").strip().lower()
    has_chunk_params = any(
        value is not None
        for value in (strategy, chunk_size, chunk_overlap, boundary_policy)
    )
    has_embed_params = bool(
        str(provider or "").strip()
        or str(model or "").strip()
        or dimensions is not None
    )
    if requested_operation not in {
        "",
        "rechunk",
        "reembed",
        "rechunk_reembed",
        "reindex",
        "auto",
        "reprocess",
        "process",
    }:
        raise StudioRequestError(
            "operation must be rechunk, reembed, rechunk_reembed, reindex, or process."
        )
    if requested_operation in {"", "auto", "reprocess", "process"}:
        # Inspector automatic processing always produces searchable vectors for
        # the chunks it creates; callers that explicitly want chunking only use
        # operation="rechunk".
        if has_embed_params and has_chunk_params:
            operation_name = "rechunk_reembed"
        elif has_embed_params:
            operation_name = "reembed"
        else:
            operation_name = "rechunk_reembed"
    else:
        operation_name = requested_operation
    chunk_flag = operation_name in {"rechunk", "rechunk_reembed"}
    embed_flag = operation_name in {"reembed", "rechunk_reembed"}
    reindex_flag = operation_name == "reindex"

    # Reuse stored chunk/embedding settings when only one side is changed.
    current_chunk_config = dict(upload.chunk_config or {})
    active_strategy = str(
        strategy
        or current_chunk_config.get("active_strategy")
        or (upload.chunks[0].strategy if upload.chunks else "")
        or "recursive"
    ).strip().lower()
    policy = str(
        boundary_policy
        or current_chunk_config.get("boundary_policy")
        or "continuous"
    ).strip().lower()
    if chunk_flag and active_strategy not in SUPPORTED_STRATEGIES:
        raise StudioRequestError(
            f"Unknown chunking strategy: {active_strategy or '<empty>'}"
        )
    if chunk_flag and active_strategy == "semantic":
        raise StudioRequestError(
            "semantic chunking is not implemented in this codebase."
        )
    if chunk_flag:
        if chunk_size is not None and int(chunk_size) <= 0:
            raise StudioRequestError("chunk_size must be positive.")
        if chunk_overlap is not None and int(chunk_overlap) < 0:
            raise StudioRequestError("chunk_overlap must be >= 0.")
    if policy not in {"continuous", "page_aware"}:
        raise StudioRequestError("boundary_policy must be continuous or page_aware.")

    previous_workflow = dict(upload.workflow_embedding or {})
    previous_embedding = dict(upload.embedding or {})
    selected_provider = str(provider or "").strip()
    selected_model = str(model or "").strip()
    selected_dimensions = dimensions
    if embed_flag:
        if not selected_provider:
            selected_provider = str(
                previous_workflow.get("provider")
                or previous_embedding.get("provider")
                or ""
            )
        if not selected_model:
            selected_model = str(
                previous_workflow.get("model")
                or previous_embedding.get("model")
                or ""
            )
        if not selected_provider and not selected_model:
            # No explicit or previous model: discover a real available provider.
            (
                auto_provider,
                auto_model,
                auto_dimensions,
            ) = _discover_default_embedding(lab, access)
            selected_provider = auto_provider
            selected_model = auto_model
            if selected_dimensions is None:
                selected_dimensions = auto_dimensions
        if selected_provider and not selected_model:
            raise StudioRequestError("model is required for embedding generation.")
        if selected_model and not selected_provider:
            selected_provider = str(
                previous_workflow.get("provider")
                or previous_embedding.get("provider")
                or ""
            )
        if not selected_provider or not selected_model:
            raise StudioRequestError(
                "provider and model are required to embed this document."
            )
    if reindex_flag and not upload.session_vectors:
        raise StudioRequestError(
            "No active vectors exist to re-index; run reembed first."
        )

    _ensure_versions(upload)
    before_version_id = upload.active_version_id
    before_state = _capture_state(upload)
    before_counts = _chunk_stats(before_state["chunks"])
    requested = {
        "operation": operation_name,
        "strategy": active_strategy if chunk_flag else None,
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "boundary_policy": policy if chunk_flag else None,
        "provider": selected_provider or None,
        "model": selected_model or None,
        "dimensions": selected_dimensions,
        "note": str(note or "")[:400],
    }
    pipeline = _Pipeline(operation_name)
    try:
        pipeline.start("snapshot", "Captured current active version as immutable rollback state.")
        pipeline.complete(
            f"Active version {before_version_id} preserved: "
            f"{before_counts['chunk_count']} chunk(s), "
            f"{len(before_state['session_vectors'])} vector(s)."
        )

        new_chunks: List[Chunk] = list(before_state["chunks"])
        new_chunk_config = copy.deepcopy(
            dict(before_state.get("chunk_config") or {})
        )
        new_chunks_updated_at = str(before_state.get("chunks_updated_at") or "")
        if chunk_flag:
            pipeline.start(
                "chunk",
                f"Running real chunker strategy={active_strategy}, "
                f"size={chunk_size}, overlap={chunk_overlap}, policy={policy}.",
            )
            try:
                new_chunks = list(
                    chunk_document(
                        upload.loaded,
                        strategy=active_strategy,
                        chunk_size=chunk_size,
                        chunk_overlap=chunk_overlap,
                        boundary_policy=policy,
                    )
                )
            except ChunkingError as exc:
                raise StudioRequestError(str(exc)) from exc
            if not new_chunks:
                raise StudioRequestError(
                    "Chunking produced no chunks for this document."
                )
            new_chunks_updated_at = _now_iso()
            stats = _chunk_stats(new_chunks)
            new_chunk_config = {
                "status": "completed",
                "active_strategy": active_strategy,
                "strategies": [active_strategy],
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "boundary_policy": policy,
                "chunk_count": stats["chunk_count"],
                "total_chars": stats["total_chars"],
                "total_tokens": stats["total_tokens"],
                "updated_at": new_chunks_updated_at,
            }
            pipeline.complete(
                f"Produced {stats['chunk_count']} chunk(s), "
                f"{stats['total_chars']} chars, {stats['total_tokens']} token estimate."
            )
        else:
            pipeline.skip("chunk", "Operation keeps the active chunks unchanged.")

        new_records: List[Dict[str, Any]] = list(
            copy.deepcopy(before_state["session_vectors"])
        )
        new_workflow = copy.deepcopy(
            dict(before_state.get("workflow_embedding") or {})
        )
        new_embedding = copy.deepcopy(dict(before_state.get("embedding") or {}))
        new_indexing = copy.deepcopy(dict(before_state.get("indexing") or {}))
        new_version_id, new_revision = _next_version_id(upload)
        if embed_flag:
            pipeline.start(
                "embed",
                f"Generating real embeddings with provider={selected_provider}, "
                f"model={selected_model}, dimensions={selected_dimensions}.",
            )
            try:
                new_records, meta, actual_dimensions, latency_ms = _generate_records(
                    upload,
                    new_chunks,
                    provider=selected_provider,
                    model=selected_model,
                    dimensions=selected_dimensions,
                    version_id=new_version_id,
                )
            except ValueError as exc:
                raise StudioRequestError(str(exc)) from exc
            except EmbeddingError as exc:
                raise StudioRequestError(str(exc)) from exc
            created_at = _now_iso()
            new_workflow = _workflow_from_meta(
                upload,
                meta,
                dimensions=actual_dimensions,
                chunk_count=len(new_chunks),
                storage={"persistent": False, "backend": "pending", "reason": ""},
                version_id=new_version_id,
                component_count=len(new_records),
                created_at=created_at,
            )
            new_embedding = _embedding_summary(
                meta,
                actual_dimensions,
                count=len(new_records),
                created_at=created_at,
            )
            pipeline.complete(
                f"Generated {len(new_records)} real vector(s) of "
                f"{actual_dimensions} dimensions in {latency_ms:.2f} ms."
            )
        elif chunk_flag:
            pipeline.skip(
                "embed",
                "Rechunk without re-embedding: new version starts with no "
                "vectors so stale chunk vectors are never reused.",
            )
            new_records = []
            new_workflow = {}
            new_embedding = {
                "status": "not_run",
                "provider": None,
                "model": None,
                "dimensions": None,
                "reason": (
                    "This version was rechunked without re-embedding; generate "
                    "embeddings for the new chunks."
                ),
            }
            new_indexing = {
                "status": "not_indexed",
                "backend": "none",
                "vector_store": "none",
                "reason": "No vectors exist for this chunk version yet.",
            }
        else:
            pipeline.skip(
                "embed",
                "Operation reuses existing vectors"
                + (" and updates indexing metadata." if reindex_flag else "."),
            )

        if embed_flag or reindex_flag or chunk_flag:
            pipeline.start(
                "index",
                "Synchronizing vectors with the configured vector store.",
            )
            if embed_flag:
                storage = _sync_persistent_vectors(
                    lab, access, upload, records=new_records, workflow=new_workflow
                )
                created_at = str(new_workflow.get("created_at") or _now_iso())
                new_workflow = _workflow_from_meta(
                    upload,
                    {
                        "provider": new_workflow.get("provider"),
                        "provider_label": new_workflow.get("provider_label"),
                        "model": new_workflow.get("model"),
                        "model_id": new_workflow.get("model_id"),
                        "observed_unit_length": new_workflow.get(
                            "observed_unit_length"
                        ),
                        "explanation": new_workflow.get("explanation") or {},
                        "offline_probe": new_workflow.get("offline_probe"),
                    },
                    dimensions=int(new_workflow.get("dimensions") or 0),
                    chunk_count=len(new_chunks),
                    storage=storage,
                    version_id=new_version_id,
                    component_count=len(new_records),
                    created_at=created_at,
                )
                new_indexing = _indexing_summary(
                    storage, count=len(new_records), created_at=created_at
                )
                pipeline.complete(
                    f"Stored {len(new_records)} vector(s) via "
                    f"{storage.get('backend')}"
                    + (
                        " (persistent)."
                        if storage.get("persistent")
                        else " (process memory; DATABASE_URL not configured)."
                    )
                )
            elif chunk_flag:
                storage = _sync_persistent_vectors(
                    lab, access, upload, records=[], workflow={}
                )
                new_workflow = {}
                new_indexing = {
                    "status": "not_indexed",
                    "backend": "none",
                    "vector_store": "none",
                    "reason": (
                        "Rechunked without re-embedding; persisted vectors for "
                        "the previous version were removed on commit."
                    ),
                }
                pipeline.complete(
                    "Removed obsolete persisted vectors for the new empty index."
                    if storage.get("persistent")
                    else "No persistent vector store configured; index empty."
                )
            else:
                storage = _sync_persistent_vectors(
                    lab,
                    access,
                    upload,
                    records=new_records,
                    workflow=new_workflow,
                )
                created_at = _now_iso()
                new_indexing = _indexing_summary(
                    storage, count=len(new_records), created_at=created_at
                )
                pipeline.complete(
                    f"Re-indexed {len(new_records)} existing vector(s) via "
                    f"{storage.get('backend')}."
                )
        else:
            pipeline.skip("index", "No index changes requested.")

        pipeline.start(
            "commit",
            "Atomically activating the staged version and preserving the old one.",
        )
        new_state = copy.deepcopy(before_state)
        new_state.update(
            {
                "chunks": new_chunks,
                "chunk_config": new_chunk_config,
                "chunks_updated_at": new_chunks_updated_at,
                "embedding": new_embedding,
                "workflow_embedding": new_workflow,
                "session_vectors": new_records,
                "indexing": new_indexing,
            }
        )
        created_at = _now_iso()
        new_record = _version_record(
            version_id=new_version_id,
            revision=new_revision,
            operation=operation_name,
            status="active",
            state=new_state,
            created_at=created_at,
            parent_version_id=before_version_id,
            note=note,
        )
        new_history = list(upload.processing_history) + [
            _history_entry(
                pipeline,
                status="completed",
                before_version_id=before_version_id,
                after_version_id=new_version_id,
                requested=requested,
            )
        ]
        # Mark previous active version superseded before applying.
        next_versions: List[Dict[str, Any]] = []
        for item in upload.versions:
            updated = dict(item)
            if updated.get("version_id") == before_version_id:
                updated["status"] = "superseded"
                updated["active"] = False
            next_versions.append(updated)
        next_versions.insert(0, new_record)
        next_versions.sort(key=lambda item: int(item.get("revision") or 0), reverse=True)
        # Prune oldest snapshots beyond cap, never dropping the active version.
        kept_versions: List[Dict[str, Any]] = []
        kept_states: Dict[str, Dict[str, Any]] = {}
        for item in next_versions:
            vid = str(item.get("version_id") or "")
            if len(kept_versions) >= MAX_VERSIONS_KEPT and vid != new_version_id:
                continue
            state = (
                new_state
                if vid == new_version_id
                else upload._version_states.get(vid)
            )
            if state is None:
                continue
            kept_versions.append(item)
            kept_states[vid] = state
        upload._version_states = kept_states
        _apply_state(upload, new_state)
        upload.versions = kept_versions
        upload.processing_history = new_history[-60:]
        upload.revision = new_revision
        upload.active_version_id = new_version_id
        pipeline.complete(
            f"Activated version {new_version_id} (revision {new_revision}); "
            f"version {before_version_id} preserved for rollback."
        )
        return _public_result(
            upload,
            pipeline,
            status="success",
            before_version_id=before_version_id,
            after_version_id=new_version_id,
            extra={
                "version": new_record,
                "previous_counts": before_counts,
                "counts": new_record["counts"],
            },
        )
    except Exception as exc:  # noqa: BLE001 - stage pipeline reports sanitized errors
        message = _error_detail(exc)
        pipeline.fail(message)
        failed_entry = _history_entry(
            pipeline,
            status="failed",
            before_version_id=before_version_id,
            after_version_id=None,
            requested=requested,
            error=message,
        )
        upload.processing_history = (list(upload.processing_history) + [failed_entry])[-60:]
        return _public_result(
            upload,
            pipeline,
            status="failed",
            before_version_id=before_version_id,
            after_version_id=None,
            error=message,
            extra={
                "version": None,
                "previous_counts": before_counts,
                "preserved": True,
            },
        )


def _parse_replacement(
    lab: StudioRagLab,
    access: RetrievalAccess,
    upload: UploadedDocument,
    *,
    filename: str,
    content: Optional[str],
    content_base64: Optional[str],
    next_revision: int,
) -> Tuple[LoadedDocument, str, int, str, List[TextBlock], str]:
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
        raise StudioRequestError("Provide either content or content_base64, not both.")
    if content is None and content_base64 is None:
        raise StudioRequestError("content or content_base64 is required.")
    if source_type == "pdf" and content_base64 is None:
        raise StudioRequestError("PDF uploads require content_base64.")
    if content_base64 is not None:
        try:
            raw = base64.b64decode("".join(str(content_base64).split()), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise StudioRequestError("content_base64 is not valid base64.") from exc
    else:
        raw = str(content or "").encode("utf-8")
    if not raw:
        raise StudioRequestError("Uploaded content is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise StudioRequestError("Uploaded document exceeds the 2 MB Studio limit.")
    if source_type == "pdf" and len(raw) < 5:
        raise StudioRequestError("Uploaded PDF is not a valid document.")
    lifecycle.complete(
        detail=(
            f"{source_type} replacement · {len(raw)} bytes · "
            "type, size, and encoding validated"
        )
    )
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
                part.strip() for part in _PARAGRAPH_SPLIT.split(normalized) if part.strip()
            ]
            if not paragraphs:
                raise StudioRequestError("Uploaded document has no readable text.")
            blocks: Tuple[TextBlock, ...] = tuple(
                TextBlock(text=part, section="Document") for part in paragraphs
            )
        else:
            directory = lab.uploads.temp_dir()
            spec_path = (
                directory
                / f"{upload.document_id}-v{next_revision}{extension}"
            )
            spec_path.write_bytes(raw)
            blocks = ()
        checksum = sha256_bytes(raw)
        spec = DocumentSpec(
            id=upload.document_id,
            title=clean_name,
            source=clean_name,
            source_type=source_type,
            version=str(next_revision),
            owner=access.principal_id,
            tenant_id=access.tenant_id,
            acl_tags=tuple(access.acl_tags),
            tags=("upload", "replaced"),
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
                f"{source_type} loader; replacement parsed before activation"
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
        lifecycle.fail(f"Replacement could not be stored ({type(exc).__name__}).")
        raise UploadStageError(
            f"Replacement could not be stored ({type(exc).__name__}).",
            lifecycle.snapshot(),
        ) from exc
    return loaded, clean_name, len(raw), raw_text_sample, list(blocks), source_type


def replace_document(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    filename: str,
    content: Optional[str] = None,
    content_base64: Optional[str] = None,
    confirm: bool = False,
    note: str = "",
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    upload = _require_upload(lab, access, document_id)
    if not confirm:
        raise StudioRequestError(
            "Replacing a document requires explicit confirmation."
        )
    _ensure_versions(upload)
    before_version_id = upload.active_version_id
    before_state = _capture_state(upload)
    before_counts = _chunk_stats(before_state["chunks"])
    pipeline = _Pipeline("replace")
    requested = {
        "operation": "replace",
        "filename": filename,
        "note": str(note or "")[:400],
    }
    try:
        pipeline.start("snapshot", "Captured current active version for rollback.")
        pipeline.complete(
            f"Active version {before_version_id} preserved: "
            f"{before_counts['chunk_count']} chunk(s)."
        )
        new_version_id, new_revision = _next_version_id(upload)
        pipeline.start("validate", "Validating replacement type, size, and encoding.")
        pipeline.start("parse", "Parsing replacement with the real document loader.")
        try:
            loaded, clean_name, size_bytes, raw_text_sample, blocks, source_type = (
                _parse_replacement(
                    lab,
                    access,
                    upload,
                    filename=filename,
                    content=content,
                    content_base64=content_base64,
                    next_revision=new_revision,
                )
            )
        except UploadStageError as exc:
            pipeline.fail(str(exc))
            raise StudioRequestError(str(exc)) from exc
        pipeline.complete(
            f"Parsed {len(loaded.blocks)} block(s); replacement staged only."
        )
        pipeline.start("index", "Clearing persisted vectors for the replaced content on commit.")
        storage = _sync_persistent_vectors(
            lab, access, upload, records=[], workflow={}
        )
        pipeline.complete(
            "Cleared persisted vectors for the new empty index."
            if storage.get("persistent")
            else "No persistent vector store configured; new index empty."
        )
        pages = sorted(
            {block.page for block in loaded.blocks if block.page is not None}
        )
        sections = tuple(
            dict.fromkeys(block.section for block in loaded.blocks if block.section)
        )
        now = _now_iso()
        lifecycle = (
            {
                "stage": "received",
                "status": "completed",
                "started_at": now,
                "ended_at": now,
                "duration_ms": 0.0,
                "detail": f"Replacement {source_type} · {size_bytes} bytes validated",
                "warnings": [],
                "error": None,
            },
            {
                "stage": "parsed",
                "status": "completed",
                "started_at": now,
                "ended_at": now,
                "duration_ms": 0.0,
                "detail": f"{len(loaded.blocks)} structured block(s) parsed by loader",
                "warnings": [],
                "error": None,
            },
            {
                "stage": "stored",
                "status": "completed",
                "started_at": now,
                "ended_at": now,
                "duration_ms": 0.0,
                "detail": "Replacement active as a new version; previous version preserved.",
                "warnings": [],
                "error": None,
            },
        )
        new_state = copy.deepcopy(before_state)
        new_state.update(
            {
                "filename": clean_name,
                "title": clean_name,
                "source_type": source_type,
                "loaded": loaded,
                "chunks": [],
                "chunk_config": {
                    "status": "not_run",
                    "active_strategy": None,
                    "chunk_count": 0,
                    "updated_at": None,
                },
                "chunks_updated_at": "",
                "embedding": {
                    "status": "not_run",
                    "provider": None,
                    "model": None,
                    "dimensions": None,
                    "reason": (
                        "Document content was replaced; chunk and embed the new "
                        "version."
                    ),
                },
                "workflow_embedding": {},
                "session_vectors": [],
                "indexing": {
                    "status": "not_indexed",
                    "backend": "none",
                    "vector_store": "none",
                    "reason": "Document content was replaced; no vectors exist yet.",
                },
                "durations": {"parse_ms": 0.0, "chunk_ms": None, "total_ms": 0.0},
                "lifecycle": lifecycle,
                "page_count": len(pages),
                "sections": sections,
                "size_bytes": size_bytes,
                "raw_text_sample": raw_text_sample,
            }
        )
        pipeline.start("commit", "Activating replacement version.")
        new_record = _version_record(
            version_id=new_version_id,
            revision=new_revision,
            operation="replace",
            status="active",
            state=new_state,
            created_at=now,
            parent_version_id=before_version_id,
            note=note,
        )
        next_versions: List[Dict[str, Any]] = []
        for item in upload.versions:
            updated = dict(item)
            if updated.get("version_id") == before_version_id:
                updated["status"] = "superseded"
                updated["active"] = False
            next_versions.append(updated)
        next_versions.insert(0, new_record)
        next_versions.sort(key=lambda item: int(item.get("revision") or 0), reverse=True)
        kept_versions: List[Dict[str, Any]] = []
        kept_states: Dict[str, Dict[str, Any]] = {}
        for item in next_versions:
            vid = str(item.get("version_id") or "")
            if len(kept_versions) >= MAX_VERSIONS_KEPT and vid != new_version_id:
                continue
            state = (
                new_state if vid == new_version_id else upload._version_states.get(vid)
            )
            if state is None:
                continue
            kept_versions.append(item)
            kept_states[vid] = state
        upload._version_states = kept_states
        _apply_state(upload, new_state)
        upload.versions = kept_versions
        upload.revision = new_revision
        upload.active_version_id = new_version_id
        pipeline.complete(
            f"Activated replacement version {new_version_id}; "
            f"version {before_version_id} preserved for rollback."
        )
        history_entry = _history_entry(
            pipeline,
            status="completed",
            before_version_id=before_version_id,
            after_version_id=new_version_id,
            requested=requested,
        )
        upload.processing_history = (list(upload.processing_history) + [history_entry])[-60:]
        return _public_result(
            upload,
            pipeline,
            status="success",
            before_version_id=before_version_id,
            after_version_id=new_version_id,
            extra={
                "version": new_record,
                "previous_counts": before_counts,
                "counts": new_record["counts"],
            },
        )
    except Exception as exc:  # noqa: BLE001 - pipeline failure preserves active
        message = _error_detail(exc)
        pipeline.fail(message)
        failed_entry = _history_entry(
            pipeline,
            status="failed",
            before_version_id=before_version_id,
            after_version_id=None,
            requested=requested,
            error=message,
        )
        upload.processing_history = (list(upload.processing_history) + [failed_entry])[-60:]
        return _public_result(
            upload,
            pipeline,
            status="failed",
            before_version_id=before_version_id,
            after_version_id=None,
            error=message,
            extra={"version": None, "previous_counts": before_counts, "preserved": True},
        )


def rollback_document(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    version_id: str,
    note: str = "",
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    upload = _require_upload(lab, access, document_id)
    _ensure_versions(upload)
    target_id = str(version_id or "").strip()
    if not target_id or target_id not in upload._version_states:
        raise StudioNotFoundError("Version not found for this document.")
    if target_id == upload.active_version_id:
        raise StudioRequestError("That version is already active.")
    before_version_id = upload.active_version_id
    target_state = copy.deepcopy(upload._version_states[target_id])
    pipeline = _Pipeline("rollback")
    requested = {
        "operation": "rollback",
        "version_id": target_id,
        "note": str(note or "")[:400],
    }
    try:
        pipeline.start("snapshot", f"Captured active version {before_version_id}.")
        pipeline.complete("Current active version preserved in history.")
        pipeline.start(
            "validate",
            f"Validating rollback target {target_id} configuration and vectors.",
        )
        target_chunks = _chunk_stats(target_state.get("chunks") or [])
        target_workflow = dict(target_state.get("workflow_embedding") or {})
        target_vectors = list(target_state.get("session_vectors") or [])
        pipeline.complete(
            f"Target {target_id}: {target_chunks['chunk_count']} chunk(s), "
            f"{len(target_vectors)} vector(s)."
        )
        pipeline.start("index", "Restoring target version vectors in the configured store.")
        if target_vectors and target_workflow:
            storage = _sync_persistent_vectors(
                lab,
                access,
                upload,
                records=target_vectors,
                workflow=target_workflow,
            )
            created_at = _now_iso()
            restored_workflow = _workflow_from_meta(
                upload,
                {
                    "provider": target_workflow.get("provider"),
                    "provider_label": target_workflow.get("provider_label"),
                    "model": target_workflow.get("model"),
                    "model_id": target_workflow.get("model_id"),
                    "observed_unit_length": target_workflow.get(
                        "observed_unit_length"
                    ),
                    "explanation": target_workflow.get("explanation") or {},
                    "offline_probe": target_workflow.get("offline_probe"),
                },
                dimensions=int(target_workflow.get("dimensions") or 0),
                chunk_count=len(target_state.get("chunks") or []),
                storage=storage,
                version_id=target_id,
                component_count=len(target_vectors),
                created_at=created_at,
            )
            target_state["workflow_embedding"] = restored_workflow
            target_state["indexing"] = _indexing_summary(
                storage, count=len(target_vectors), created_at=created_at
            )
            pipeline.complete(
                f"Restored {len(target_vectors)} vector(s) via "
                f"{storage.get('backend')}."
            )
        else:
            storage = _sync_persistent_vectors(
                lab, access, upload, records=[], workflow={}
            )
            target_state["indexing"] = {
                "status": "not_indexed",
                "backend": "none",
                "vector_store": "none",
                "reason": (
                    f"Rolled back to version {target_id}, which has no vectors."
                ),
            }
            pipeline.complete(
                "Target version has no vectors; cleared active persisted vectors."
            )
        pipeline.start("commit", f"Activating restored content from {target_id}.")
        new_version_id, new_revision = _next_version_id(upload)
        new_state = copy.deepcopy(target_state)
        new_state["durations"] = {
            **dict(new_state.get("durations") or {}),
            "rollback_ms": pipeline.snapshot(status="running")["duration_ms"],
        }
        created_at = _now_iso()
        new_record = _version_record(
            version_id=new_version_id,
            revision=new_revision,
            operation="rollback",
            status="active",
            state=new_state,
            created_at=created_at,
            parent_version_id=before_version_id,
            restored_from=target_id,
            note=note,
        )
        next_versions: List[Dict[str, Any]] = []
        for item in upload.versions:
            updated = dict(item)
            updated["status"] = "superseded"
            updated["active"] = False
            next_versions.append(updated)
        next_versions.insert(0, new_record)
        next_versions.sort(key=lambda item: int(item.get("revision") or 0), reverse=True)
        kept_versions: List[Dict[str, Any]] = []
        kept_states: Dict[str, Dict[str, Any]] = {}
        for item in next_versions:
            vid = str(item.get("version_id") or "")
            if len(kept_versions) >= MAX_VERSIONS_KEPT and vid != new_version_id:
                continue
            state = (
                new_state if vid == new_version_id else upload._version_states.get(vid)
            )
            if state is None:
                continue
            kept_versions.append(item)
            kept_states[vid] = state
        upload._version_states = kept_states
        _apply_state(upload, new_state)
        upload.versions = kept_versions
        upload.revision = new_revision
        upload.active_version_id = new_version_id
        pipeline.complete(
            f"Rolled back to {target_id} as new active version {new_version_id}."
        )
        history_entry = _history_entry(
            pipeline,
            status="completed",
            before_version_id=before_version_id,
            after_version_id=new_version_id,
            requested=requested,
        )
        upload.processing_history = (list(upload.processing_history) + [history_entry])[-60:]
        return _public_result(
            upload,
            pipeline,
            status="success",
            before_version_id=before_version_id,
            after_version_id=new_version_id,
            extra={
                "version": new_record,
                "restored_from": target_id,
                "counts": new_record["counts"],
            },
        )
    except Exception as exc:  # noqa: BLE001
        message = _error_detail(exc)
        pipeline.fail(message)
        failed_entry = _history_entry(
            pipeline,
            status="failed",
            before_version_id=before_version_id,
            after_version_id=None,
            requested=requested,
            error=message,
        )
        upload.processing_history = (list(upload.processing_history) + [failed_entry])[-60:]
        return _public_result(
            upload,
            pipeline,
            status="failed",
            before_version_id=before_version_id,
            after_version_id=None,
            error=message,
            extra={"version": None, "preserved": True},
        )


def delete_document(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    confirm: bool = False,
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    if not confirm:
        raise StudioRequestError("Deleting a document requires explicit confirmation.")
    upload = _require_upload(lab, access, document_id)
    _ensure_versions(upload)
    pg_store, pg_reason = lab._pgvector_store()
    persisted_deleted = 0
    if pg_store is not None:
        try:
            persisted_deleted = int(
                pg_store.delete_upload_vectors(
                    access, upload_id=upload.document_id, document_id=upload.document_id
                )
                or 0
            )
        except Exception as exc:  # noqa: BLE001 - fail closed, keep document
            raise StudioBackendError(
                f"Persisted vectors could not be deleted ({type(exc).__name__})."
            ) from exc
    elif lab._settings_or_default().database_url:
        raise StudioBackendError(
            pg_reason or "Persistent vector storage is unavailable."
        )
    report = lab.uploads.delete_document_for_access(
        access.fingerprint(), document_id, confirm=True
    )
    if report is None:
        raise StudioNotFoundError("Document not found.")
    removed = dict(report.get("removed") or {})
    removed["pgvector_vectors"] = persisted_deleted
    if persisted_deleted and not removed.get("vectors"):
        removed["vectors"] = persisted_deleted
    return {
        "available": True,
        "deleted": bool(report.get("cleared")),
        "document_id": document_id,
        "scope": "access_fingerprint",
        "removed": removed,
        "errors": list(report.get("errors") or []),
        "note": "Removed this caller's uploaded document, versions, chunks, vectors, and temp files.",
    }


# ---------------------------------------------------------------------------
# Read-only explorer endpoints
# ---------------------------------------------------------------------------


def _document_summary(
    lab: StudioRagLab, access: RetrievalAccess, upload: UploadedDocument
) -> Dict[str, Any]:
    _ensure_versions(upload)
    payload = upload.public()
    spec_path = getattr(upload.loaded.spec, "path", None)
    payload.update(
        {
            "source_collection": "upload",
            "read_only": False,
            "manageable": True,
            "pdf_available": bool(
                upload.source_type == "pdf"
                and spec_path is not None
                and Path(spec_path).exists()
            ),
            "history_count": len(upload.processing_history),
            "version_count": len(upload.versions),
        }
    )
    return payload


def runtime_vectors(
    lab: StudioRagLab, access: RetrievalAccess
) -> Dict[str, Any]:
    """Agent runtime vector index only; RAG Studio data is excluded."""

    access = ensure_retrieval_access(access)
    payload, documents, records = _runtime_vector_records(lab, access)
    faiss = payload.get("faiss") or {}
    index = faiss.get("index") or {}
    embedding = faiss.get("embedding") or {}
    return {
        "available": True,
        "backend": "faiss",
        "persistent": True,
        "process_local": False,
        "scope": "agent_runtime",
        "documents": documents,
        "records": records,
        "document_count": len(documents),
        "vector_count": len(records),
        "index": {
            "backend": "faiss",
            "available": bool(faiss.get("available")),
            "reason": str(faiss.get("reason") or ""),
            "total_vectors": index.get("total_vectors"),
            "dimension": index.get("dimension"),
            "model": embedding.get("model"),
            "embedding_available": embedding.get("available"),
        },
        "pgvector": payload.get("pgvector"),
        "note": (
            "Agent runtime knowledge-base index only. RAG Studio experimental "
            "uploads, session vectors, and experiments are excluded."
        ),
    }


def runtime_search(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    query: str,
    k: int = 4,
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    cleaned = str(query or "").strip()
    if not cleaned:
        raise StudioRequestError("query is required.")
    return lab.retrieval_query(
        access,
        query=cleaned,
        k=max(1, min(20, int(k or 4))),
        source="configured",
        technique="basic",
    )


def kb_overview(
    lab: StudioRagLab, access: RetrievalAccess, *, search: str = ""
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    needle = str(search or "").strip().lower()
    manifest, manifest_error = lab._load_manifest()
    shared: List[Dict[str, Any]] = []
    for spec in lab.corpus_documents(access):
        item = {
            "id": spec.id,
            "document_id": spec.id,
            "title": spec.title,
            "filename": spec.source,
            "source_type": spec.source_type,
            "version": spec.version,
            "owner": spec.owner,
            "tenant_id": spec.tenant_id,
            "acl_tags": list(spec.acl_tags),
            "tags": list(spec.tags),
            "synthetic": bool(spec.synthetic),
            "language": spec.language,
            "checksum": spec.checksum,
            "size_bytes": (
                int(spec.path.stat().st_size)
                if spec.path is not None and spec.path.exists()
                else None
            ),
            "source_collection": "shared_corpus",
            "origin": "shared_corpus",
            "read_only": True,
            "manageable": False,
            "pdf_available": bool(
                spec.source_type == "pdf"
                and spec.path is not None
                and spec.path.exists()
            ),
            "status": "shared_indexed_document",
            "note": "Shared corpus document from the manifest; read-only reference.",
        }
        if needle and not any(
            needle in str(item.get(key) or "").lower()
            for key in ("id", "title", "filename", "source_type")
        ) and not any(needle in str(tag).lower() for tag in item["tags"]):
            continue
        shared.append(item)
    uploads: List[Dict[str, Any]] = []
    for upload in lab.uploads.list_for_access(access.fingerprint()):
        item = _document_summary(lab, access, upload)
        if needle and not any(
            needle in str(item.get(key) or "").lower()
            for key in ("document_id", "title", "filename", "source_type")
        ) and not any(needle in str(tag).lower() for tag in item.get("tags") or []):
            continue
        uploads.append(item)
    return {
        "available": True,
        "scope": "agent_knowledge_base",
        "shared_corpus": {
            "available": manifest is not None,
            "reason": manifest_error,
            "manifest_version": manifest.version if manifest is not None else "",
            "documents": shared,
            "count": len(shared),
            "read_only": True,
            "note": "Shared/sample corpus documents are authorized by tenant/ACL and read-only.",
        },
        "uploads": {
            "available": True,
            "documents": uploads,
            "count": len(uploads),
            "process_local": True,
            "persistent": True,
            "excluded": False,
            "scope": "agent_knowledge_base",
            "note": (
                "Documents uploaded through the AI Agent Chat into the VPN "
                "Support Agent's knowledge base. RAG Studio experimental "
                "uploads are excluded from the Agent Inspector."
            ),
        },
        "totals": {
            "shared_corpus": len(shared),
            "uploads": len(uploads),
            "documents": len(shared) + len(uploads),
        },
        "supported_file_types": sorted(ALLOWED_UPLOAD_EXTENSIONS.keys()),
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "search": str(search or ""),
        "process_local": False,
    }


def document_history(
    lab: StudioRagLab, access: RetrievalAccess, document_id: str
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    upload = _require_upload(lab, access, document_id)
    _ensure_versions(upload)
    return {
        "available": True,
        "document_id": upload.document_id,
        "active_version_id": upload.active_version_id,
        "revision": upload.revision,
        "versions": [dict(item) for item in upload.versions],
        "processing_history": [dict(item) for item in upload.processing_history],
        "process_local": True,
    }


def compare_versions(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    left: str,
    right: str,
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    upload = _require_upload(lab, access, document_id)
    _ensure_versions(upload)
    left_id = str(left or "").strip()
    right_id = str(right or "").strip()
    if not left_id or not right_id:
        raise StudioRequestError("left and right version ids are required.")
    left_state = upload._version_states.get(left_id)
    right_state = upload._version_states.get(right_id)
    if left_state is None or right_state is None:
        raise StudioNotFoundError("Version not found for this document.")
    left_record = next(
        (dict(item) for item in upload.versions if item.get("version_id") == left_id),
        None,
    )
    right_record = next(
        (dict(item) for item in upload.versions if item.get("version_id") == right_id),
        None,
    )
    if left_record is None or right_record is None:
        raise StudioNotFoundError("Version not found for this document.")
    left_chunks = list(left_state.get("chunks") or [])
    right_chunks = list(right_state.get("chunks") or [])
    left_ids = {chunk.chunk_id for chunk in left_chunks}
    right_ids = {chunk.chunk_id for chunk in right_chunks}
    left_config = left_record.get("config") or {}
    right_config = right_record.get("config") or {}
    changed_fields: List[str] = []
    for field in (
        "strategy",
        "chunk_size",
        "chunk_overlap",
        "boundary_policy",
    ):
        if left_config.get(field) != right_config.get(field):
            changed_fields.append(field)
    left_emb = left_config.get("embedding") or {}
    right_emb = right_config.get("embedding") or {}
    for field in ("provider", "model", "model_id", "dimensions"):
        if left_emb.get(field) != right_emb.get(field):
            changed_fields.append(f"embedding.{field}")
    for field in ("filename", "title", "checksum", "source_type"):
        if left_record.get(field) != right_record.get(field):
            changed_fields.append(field)
    left_counts = left_record.get("counts") or {}
    right_counts = right_record.get("counts") or {}
    delta = {
        key: int(right_counts.get(key) or 0) - int(left_counts.get(key) or 0)
        for key in (
            "chunk_count",
            "total_chars",
            "total_tokens",
            "vector_count",
            "blocks",
            "pages",
        )
    }
    return {
        "available": True,
        "document_id": document_id,
        "left": left_record,
        "right": right_record,
        "delta": delta,
        "changed_fields": changed_fields,
        "identical_config": not changed_fields,
        "chunk_ids": {
            "left_count": len(left_ids),
            "right_count": len(right_ids),
            "added": sorted(right_ids - left_ids)[:100],
            "removed": sorted(left_ids - right_ids)[:100],
            "common_count": len(left_ids & right_ids),
        },
        "note": (
            "Comparison is computed from the real stored version snapshots; "
            "chunk ids change when content, strategy, or boundaries change."
        ),
    }


def _chunks_payload(
    *,
    document: Mapping[str, Any],
    chunks: Sequence[Chunk],
    strategy: str,
    chunk_config: Mapping[str, Any],
    source_collection: str,
    truncate: bool = True,
) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        meta = dict(getattr(chunk, "metadata", None) or {})
        content = chunk.content or ""
        truncated = truncate and len(content) > MAX_CHUNK_CONTENT_CHARS
        entries.append(
            {
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "document_version": chunk.version,
                "title": chunk.title,
                "ordinal": chunk.ordinal,
                "page": chunk.page,
                "section": chunk.section,
                "content": (
                    content[:MAX_CHUNK_CONTENT_CHARS] if truncated else content
                ),
                "content_preview": content[:280],
                "content_truncated": truncated,
                "char_count": len(content),
                "token_estimate": chunk.token_estimate,
                "strategy": chunk.strategy or strategy,
                "chunk_size": (
                    meta.get("chunk_size")
                    if meta.get("chunk_size") is not None
                    else chunk_config.get("chunk_size")
                ),
                "chunk_overlap": (
                    meta.get("chunk_overlap")
                    if meta.get("chunk_overlap") is not None
                    else chunk_config.get("chunk_overlap")
                ),
                "boundary_policy": (
                    meta.get("boundary_policy")
                    or chunk_config.get("boundary_policy")
                ),
                "metadata": meta,
                "prev_chunk_id": (
                    chunks[index - 1].chunk_id if index > 0 else None
                ),
                "next_chunk_id": (
                    chunks[index + 1].chunk_id if index + 1 < len(chunks) else None
                ),
                "source_collection": source_collection,
            }
        )
        # Diagnostics always run over the complete chunk text, never the
        # truncated list payload.
        warnings = diagnose_chunk({**entries[-1], "content": content})
        entries[-1]["quality"] = compact_warnings(warnings)
        entries[-1]["quality_count"] = len(warnings)
    return entries


def _chunk_source(
    lab: StudioRagLab, access: RetrievalAccess, document_id: str
) -> Tuple[Dict[str, Any], List[Chunk], str, Dict[str, Any], str]:
    upload = lab.uploads.get_for_access(access.fingerprint(), document_id)
    if upload is not None:
        _ensure_versions(upload)
        document = _document_summary(lab, access, upload)
        config = dict(upload.chunk_config or {})
        strategy = str(
            config.get("active_strategy")
            or (upload.chunks[0].strategy if upload.chunks else "")
            or "recursive"
        )
        return document, list(upload.chunks), strategy, config, "upload"
    shared = next(
        (spec for spec in lab.corpus_documents(access) if spec.id == document_id),
        None,
    )
    if shared is None:
        raise StudioNotFoundError("Document not found.")
    try:
        loaded = load_document(shared)
        chunks = chunk_document(loaded, strategy="recursive")
    except (LoaderError, ChunkingError, OSError) as exc:
        raise StudioRequestError(
            f"Shared document could not be loaded for chunk inspection ({type(exc).__name__})."
        ) from exc
    document = {
        "id": shared.id,
        "document_id": shared.id,
        "title": shared.title,
        "filename": shared.source,
        "source_type": shared.source_type,
        "version": shared.version,
        "source_collection": "shared_corpus",
        "read_only": True,
        "manageable": False,
        "tenant_id": shared.tenant_id,
        "acl_tags": list(shared.acl_tags),
    }
    config = {
        "status": "computed_on_request",
        "active_strategy": "recursive",
        "chunk_size": None,
        "chunk_overlap": None,
        "boundary_policy": "continuous",
        "chunk_count": len(chunks),
        "note": (
            "Shared corpus chunking is computed from the manifest document with "
            "the default recursive chunker for inspection; the shared index is "
            "read-only."
        ),
    }
    return document, list(chunks), "recursive", config, "shared_corpus"


def list_chunks(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    search: str = "",
    section: str = "",
    page_number: Optional[int] = None,
    strategy: str = "",
    page: int = 1,
    page_size: int = 25,
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    document, chunks, active_strategy, config, collection = _chunk_source(
        lab, access, document_id
    )
    all_entries = _chunks_payload(
        document=document,
        chunks=chunks,
        strategy=active_strategy,
        chunk_config=config,
        source_collection=collection,
    )
    needle = str(search or "").strip().lower()
    wanted_section = str(section or "").strip()
    wanted_strategy = str(strategy or "").strip().lower()
    filtered = all_entries
    if needle:
        filtered = [
            item
            for item in filtered
            if needle in str(item.get("content") or "").lower()
            or needle in str(item.get("section") or "").lower()
            or needle in str(item.get("chunk_id") or "").lower()
            or needle in json.dumps(item.get("metadata") or {}, default=str).lower()
        ]
    if wanted_section:
        filtered = [
            item for item in filtered if str(item.get("section") or "") == wanted_section
        ]
    if page_number is not None:
        filtered = [item for item in filtered if item.get("page") == int(page_number)]
    if wanted_strategy:
        filtered = [
            item
            for item in filtered
            if str(item.get("strategy") or "").lower() == wanted_strategy
        ]
    safe_page_size = max(1, min(200, int(page_size or 25)))
    safe_page = max(1, int(page or 1))
    total = len(filtered)
    total_pages = max(1, (total + safe_page_size - 1) // safe_page_size)
    safe_page = min(safe_page, total_pages)
    start = (safe_page - 1) * safe_page_size
    page_items = filtered[start : start + safe_page_size]
    sections = sorted({str(item.get("section") or "") for item in all_entries if item.get("section")})
    pages = sorted(
        {int(item["page"]) for item in all_entries if isinstance(item.get("page"), int)}
    )
    return {
        "available": True,
        "document": document,
        "source_collection": collection,
        "chunk_config": config,
        "active_strategy": active_strategy,
        "total_chunks": total,
        "all_chunks": len(all_entries),
        "page": safe_page,
        "page_size": safe_page_size,
        "total_pages": total_pages,
        "chunks": page_items,
        "filters": {
            "search": str(search or ""),
            "section": wanted_section,
            "page": page_number,
            "strategy": wanted_strategy,
        },
        "facets": {
            "sections": sections[:100],
            "pages": pages[:200],
            "strategies": sorted(
                {str(item.get("strategy") or "") for item in all_entries}
            ),
        },
        "truncated": total > len(page_items),
        "note": (
            "Chunks come from the active version for uploads or freshly chunked "
            "authorized shared-corpus content; prev/next ids refer to real "
            "neighboring chunks."
        ),
    }


def _pdf_source_info(
    document: Mapping[str, Any], chunk: Mapping[str, Any]
) -> Dict[str, Any]:
    """Describe honest PDF comparison support for one chunk."""

    page = chunk.get("page")
    metadata = dict(chunk.get("metadata") or {})
    coordinate_fields = sorted(
        key
        for key in (
            "bbox",
            "bounding_box",
            "coordinates",
            "coords",
            "rect",
            "polygon",
            "spans",
            "text_positions",
        )
        if metadata.get(key)
    )
    pdf_available = str(document.get("source_type") or "") == "pdf"
    page_mapped = bool(pdf_available and isinstance(page, int) and page > 0)
    if not pdf_available:
        reason = "The source document is not a PDF."
    elif not page_mapped:
        reason = "The parser did not map this chunk to a PDF page."
    elif coordinate_fields:
        reason = (
            "Page mapping is available. Coordinate metadata exists but the "
            "browser PDF viewer cannot render reliable highlights, so none are "
            "claimed."
        )
    else:
        reason = (
            "Page mapping is available. The parser exposes no text coordinates "
            "for this chunk, so the original page is opened without highlighting."
        )
    return {
        "available": pdf_available,
        "page_mapping_available": page_mapped,
        "page": page if page_mapped else None,
        "highlighting_available": False,
        "coordinate_fields": coordinate_fields,
        "file_path": (
            f"/api/studio/inspector/kb/documents/{chunk.get('document_id')}/file"
        ),
        "reason": reason,
    }


def chunk_detail(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    chunk_id: str,
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    document, chunks, active_strategy, config, collection = _chunk_source(
        lab, access, document_id
    )
    entries = _chunks_payload(
        document=document,
        chunks=chunks,
        strategy=active_strategy,
        chunk_config=config,
        source_collection=collection,
        truncate=False,
    )
    target = next((item for item in entries if item["chunk_id"] == chunk_id), None)
    if target is None:
        raise StudioNotFoundError("Chunk not found.")
    warnings = diagnose_chunk(target)
    return {
        "available": True,
        "document": document,
        "chunk": target,
        "source_collection": collection,
        "chunk_config": config,
        "views": content_views(str(target.get("content") or ""), chunk=target),
        "quality": {
            "warnings": warnings,
            "count": len(warnings),
            "note": "Warnings are deterministic evidence checks, not a quality score.",
        },
        "pdf": _pdf_source_info(document, target),
        "cleaning_options": [dict(option) for option in CLEANING_OPTIONS],
    }


def clean_chunk_preview(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    chunk_id: str,
    options: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Preview a cleaning proposal without touching stored chunks."""

    access = ensure_retrieval_access(access)
    _document, chunks, _strategy, _config, collection = _chunk_source(
        lab, access, document_id
    )
    target = next((item for item in chunks if item.chunk_id == chunk_id), None)
    if target is None:
        raise StudioNotFoundError("Chunk not found.")
    try:
        preview = clean_chunk_content(target.content, options)
    except ValueError as exc:
        raise StudioRequestError(str(exc)) from exc
    preview.update(
        {
            "chunk_id": target.chunk_id,
            "document_id": target.document_id,
            "source_collection": collection,
            "option_catalog": [dict(option) for option in CLEANING_OPTIONS],
        }
    )
    return preview


def _loaded_text(loaded: LoadedDocument) -> str:
    return "\n\n".join(block.text for block in loaded.blocks)


def _loaded_with_replacement(
    loaded: LoadedDocument, old_text: str, new_text: str
) -> LoadedDocument:
    """Return a LoadedDocument whose extracted text has one exact edit.

    The edit is mapped back onto the real block structure so page and section
    metadata survive. Ambiguous matches are refused rather than guessed.
    """

    blocks = list(loaded.blocks)
    full_text = _loaded_text(loaded)
    occurrences = full_text.count(old_text)
    if occurrences == 0:
        raise StudioRequestError(
            "The chunk text no longer matches the document source; "
            "re-chunk the document before editing it."
        )
    if occurrences > 1:
        raise StudioRequestError(
            "The chunk text occurs multiple times in the document source; "
            "an exact edit cannot be mapped safely. Re-chunk with a "
            "page-aware policy or replace the full document instead."
        )
    position = full_text.find(old_text)
    old_end = position + len(old_text)
    spans: List[Tuple[TextBlock, int, int]] = []
    offset = 0
    for block in blocks:
        start = offset
        end = start + len(block.text)
        spans.append((block, start, end))
        offset = end + 2  # chunker joins blocks with "\n\n"

    new_blocks: List[TextBlock] = []
    placed = False
    for block, start, end in spans:
        if end <= position or start >= old_end:
            new_blocks.append(block)
            continue
        prefix = block.text[: max(0, position - start)] if start < position else ""
        suffix = block.text[min(len(block.text), old_end - start) :] if end > old_end else ""
        middle = "" if placed else new_text
        placed = True
        text = prefix + middle + suffix
        if text.strip():
            new_blocks.append(
                TextBlock(text=text, page=block.page, section=block.section)
            )
    if not placed or not new_blocks:
        raise StudioRequestError("The cleaned content could not be mapped to the source.")
    new_full_text = "\n\n".join(block.text for block in new_blocks)
    checksum = sha256_bytes(new_full_text.encode("utf-8"))
    spec = dataclass_replace(loaded.spec, checksum=checksum)
    return LoadedDocument(spec=spec, blocks=tuple(new_blocks), checksum=checksum)


def apply_chunk_cleaning(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    chunk_id: str,
    cleaned_content: str,
    options: Optional[Sequence[str]] = None,
    confirm: bool = False,
    note: str = "",
    provider: Optional[str] = None,
    model: Optional[str] = None,
    dimensions: Optional[int] = None,
) -> Dict[str, Any]:
    """Persist an accepted cleaning as a new version with fresh vectors.

    The original source and every previous version stay intact. Re-chunking,
    re-embedding, and re-indexing run through the existing staged pipeline and
    only become active together when every stage succeeds.
    """

    access = ensure_retrieval_access(access)
    if not confirm:
        raise StudioRequestError(
            "Explicit confirmation is required before saving cleaned content."
        )
    upload = _require_upload(lab, access, document_id)
    _ensure_versions(upload)
    chunk = next(
        (item for item in upload.chunks if item.chunk_id == chunk_id), None
    )
    if chunk is None:
        raise StudioNotFoundError("Chunk not found.")
    proposed = str(cleaned_content or "")
    if not proposed.strip():
        raise StudioRequestError("Cleaned content is empty; nothing was saved.")
    try:
        preview = clean_chunk_content(chunk.content, options)
    except ValueError as exc:
        raise StudioRequestError(str(exc)) from exc
    if proposed != preview["proposed"]:
        raise StudioRequestError(
            "The accepted content does not match the current cleaning preview; "
            "regenerate the preview and accept it again."
        )
    if proposed == chunk.content:
        raise StudioRequestError(
            "The proposed content is identical to the stored chunk; nothing to apply."
        )

    new_loaded = _loaded_with_replacement(upload.loaded, chunk.content, proposed)
    previous_loaded = upload.loaded
    previous_sample = upload.raw_text_sample
    upload.loaded = new_loaded
    upload.raw_text_sample = _loaded_text(new_loaded)[:2000]
    config = dict(upload.chunk_config or {})
    result: Optional[Dict[str, Any]] = None
    try:
        result = reprocess_document(
            lab,
            access,
            document_id=document_id,
            operation="rechunk_reembed",
            strategy=str(config.get("active_strategy") or chunk.strategy or ""),
            chunk_size=config.get("chunk_size"),
            chunk_overlap=config.get("chunk_overlap"),
            boundary_policy=config.get("boundary_policy"),
            provider=provider,
            model=model,
            dimensions=dimensions,
            note=(
                f"Chunk cleaning applied to {chunk_id}: {str(note or '').strip()}"
            )[:400],
        )
    finally:
        if result is None or result.get("status") != "success":
            upload.loaded = previous_loaded
            upload.raw_text_sample = previous_sample

    if result.get("status") == "success":
        version = result.get("version")
        if isinstance(version, dict):
            version["operation"] = "chunk_cleaning"
        result["applied"] = {
            "chunk_id": chunk_id,
            "document_id": document_id,
            "options": preview["options"],
            "changes": preview["changes"],
            "chars_before": len(chunk.content),
            "chars_after": len(proposed),
            "source_version_id": result.get("before_version_id"),
            "after_version_id": result.get("after_version_id"),
            "rechunked": True,
            "embeddings_regenerated": True,
            "vectors_reindexed": True,
            "original_preserved": True,
        }
        result["original_content"] = chunk.content
        result["cleaned_content"] = proposed
    return result


def document_file(
    lab: StudioRagLab, access: RetrievalAccess, *, document_id: str
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    loaded, document = lab._resolve_document(access, document_id)
    source_type = loaded.spec.source_type
    filename = str(
        document.get("filename")
        or document.get("source")
        or f"{document_id}.{source_type}"
    )
    media_type = _CORPUS_MEDIA_TYPES.get(source_type, "application/octet-stream")
    path = loaded.spec.path
    reconstructed = False
    raw: bytes = b""
    if path is not None and Path(path).exists():
        try:
            file_path = Path(path)
            if file_path.stat().st_size > MAX_FILE_BYTES:
                raise StudioRequestError("Document file exceeds the 25 MB preview limit.")
            raw = file_path.read_bytes()
        except OSError as exc:
            raise StudioRequestError(
                f"Document file could not be read ({type(exc).__name__})."
            ) from exc
    elif source_type == "text":
        reconstructed = True
        raw = "\n\n".join(block.text for block in loaded.blocks).encode("utf-8")
    else:
        raise StudioNotFoundError("Original document file is unavailable.")
    if source_type == "pdf" and not raw.startswith(b"%PDF"):
        raise StudioRequestError("Stored file is not a valid PDF payload.")
    return {
        "content": raw,
        "media_type": media_type,
        "filename": filename,
        "size_bytes": len(raw),
        "source_type": source_type,
        "reconstructed": reconstructed,
        "document_id": document_id,
        "source_collection": (
            "upload"
            if lab.uploads.get_for_access(access.fingerprint(), document_id)
            is not None
            else "shared_corpus"
        ),
    }


def _runtime_vector_records(
    lab: StudioRagLab, access: RetrievalAccess
) -> tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Read the agent runtime index only; RAG Studio uploads are excluded."""

    payload = lab.runtime_vector_store(access)
    faiss = payload.get("faiss") or {}
    embedding = dict(faiss.get("embedding") or {})
    records: List[Dict[str, Any]] = []
    for index, chunk in enumerate(faiss.get("chunks") or []):
        if not isinstance(chunk, Mapping):
            continue
        preview = [float(value) for value in (chunk.get("vector_preview") or [])]
        full = [float(value) for value in (chunk.get("vector_values") or [])]
        shown = full or preview
        records.append(
            {
                "chunk_id": str(chunk.get("chunk_id") or f"runtime-{index}"),
                "document_id": str(chunk.get("document_id") or ""),
                "title": str(chunk.get("title") or ""),
                "page": chunk.get("page"),
                "section": str(chunk.get("section") or ""),
                "content": str(
                    chunk.get("content")
                    or chunk.get("content_preview")
                    or ""
                ),
                "content_preview": str(chunk.get("content_preview") or ""),
                "content_truncated": bool(chunk.get("content_full_truncated")),
                "dimensions": int(
                    chunk.get("vector_dimension")
                    or embedding.get("dimension")
                    or len(shown)
                ),
                "vector_preview": preview or shown[:12],
                "vector_values": full,
                "vector_norm": round(
                    sum(value * value for value in shown) ** 0.5, 6
                ),
                "provider": "",
                "model": str(embedding.get("model") or ""),
                "model_id": str(embedding.get("model") or ""),
                "storage_backend": "faiss",
                "persistent": True,
                "status": "indexed",
            }
        )
    documents = [
        dict(item)
        for item in (faiss.get("documents") or [])
        if isinstance(item, Mapping)
    ]
    return payload, documents, records


def document_embeddings(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: str,
    include_values: bool = True,
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    runtime, documents, records = _runtime_vector_records(lab, access)
    faiss = runtime.get("faiss") or {}
    embedding = dict(faiss.get("embedding") or {})
    summary = next(
        (item for item in documents if item.get("document_id") == document_id),
        None,
    )
    document_records = [
        item for item in records if item.get("document_id") == document_id
    ]
    if summary is not None or document_records:
        output: List[Dict[str, Any]] = []
        for record in document_records[:500]:
            item = copy.deepcopy(record)
            if not include_values:
                item.pop("vector_values", None)
            output.append(item)
        return {
            "available": bool(output),
            "reason": (
                ""
                if output
                else "No vector values were reconstructed for this runtime document."
            ),
            "last_error": None,
            "document": {
                "id": document_id,
                "document_id": document_id,
                "filename": str((summary or {}).get("title") or document_id),
                "title": str((summary or {}).get("title") or document_id),
                "source_type": "runtime_corpus",
                "chunk_count": int((summary or {}).get("chunk_count") or 0),
                "vector_count": len(document_records),
                "source_collection": "agent_runtime",
                "origin": "agent_runtime_index",
                "read_only": True,
                "manageable": False,
                "status": "indexed",
            },
            "embedding": embedding,
            "workflow_index": {
                "backend": "faiss",
                "vector_store": "faiss",
                "model": embedding.get("model"),
                "dimensions": embedding.get("dimension"),
            },
            "records": output,
            "vector_count": len(document_records),
            "truncated": len(document_records) > 500,
            "include_values": bool(include_values),
            "note": (
                "Read from the agent runtime FAISS index. RAG Studio "
                "experimental uploads and session vectors are excluded."
            ),
        }
    shared = next(
        (spec for spec in lab.corpus_documents(access) if spec.id == document_id),
        None,
    )
    if shared is None:
        raise StudioNotFoundError("Document not found.")
    return {
        "available": False,
        "reason": (
            "This agent runtime document is listed, but its vector values were "
            "not reconstructed by the configured index."
        ),
        "document": {
            "document_id": shared.id,
            "title": shared.title,
            "source_collection": "agent_runtime",
            "read_only": True,
        },
        "records": [],
        "vector_count": 0,
    }


def embeddings_overview(
    lab: StudioRagLab, access: RetrievalAccess
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    runtime, documents, records = _runtime_vector_records(lab, access)
    faiss = runtime.get("faiss") or {}
    embedding = dict(faiss.get("embedding") or {})
    by_document: Dict[str, List[Dict[str, Any]]] = {}
    for record in records:
        by_document.setdefault(record["document_id"], []).append(record)
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in documents:
        document_id = str(item.get("document_id") or "")
        if not document_id:
            continue
        seen.add(document_id)
        document_records = by_document.get(document_id, [])
        rows.append(
            {
                "document_id": document_id,
                "filename": str(item.get("title") or document_id),
                "title": str(item.get("title") or document_id),
                "source_collection": "agent_runtime",
                "active_version_id": "",
                "status": "indexed",
                "provider": "",
                "model": embedding.get("model"),
                "model_id": embedding.get("model"),
                "dimensions": embedding.get("dimension"),
                "created_at": None,
                "vector_count": len(document_records),
                "chunk_count": int(item.get("chunk_count") or 0),
                "storage_backend": "faiss",
                "persistent": True,
                "reason": "",
                "last_error": None,
            }
        )
    for document_id, document_records in by_document.items():
        if document_id in seen:
            continue
        rows.append(
            {
                "document_id": document_id,
                "filename": str(document_records[0].get("title") or document_id),
                "title": str(document_records[0].get("title") or document_id),
                "source_collection": "agent_runtime",
                "active_version_id": "",
                "status": "indexed",
                "provider": "",
                "model": embedding.get("model"),
                "model_id": embedding.get("model"),
                "dimensions": embedding.get("dimension"),
                "created_at": None,
                "vector_count": len(document_records),
                "chunk_count": len(document_records),
                "storage_backend": "faiss",
                "persistent": True,
                "reason": "",
                "last_error": None,
            }
        )
    return {
        "available": True,
        "documents": rows,
        "document_count": len(rows),
        "vector_count": len(records),
        "shared_corpus": {
            "available": bool(faiss.get("available")),
            "reason": str(faiss.get("reason") or ""),
        },
        "process_local": False,
        "storage": {
            "backend": "faiss",
            "persistent": True,
            "reason": "",
        },
    }


# ---------------------------------------------------------------------------
# Inspector upload vector database (pgvector with honest process-memory fallback)
# ---------------------------------------------------------------------------


def vector_storage_status(lab: StudioRagLab) -> Tuple[Dict[str, Any], Optional[Any]]:
    settings = lab._settings_or_default()
    configured = bool(str(getattr(settings, "database_url", "") or "").strip())
    configured_dimension = int(getattr(settings, "embedding_dim", 0) or 0)
    schema_name = str(getattr(settings, "schema", "nexus") or "nexus")
    store, reason = lab._pgvector_store()
    info: Dict[str, Any] = {
        "configured": configured,
        "available": store is not None,
        "backend": "pgvector" if store is not None else "unavailable",
        "schema": schema_name,
        "configured_dimension": configured_dimension,
        "migration_required": bool(configured and store is None),
        "reason": "",
        "setup_hint": "",
        "pgvector_version": None,
        "migrations": [],
        "up_to_date": False,
    }
    if store is None:
        info["reason"] = (
            reason
            if configured
            else "DATABASE_URL is not configured (postgresql:// user and password are supplied by the environment)."
        )
        info["setup_hint"] = (
            "Check DATABASE_URL, PostgreSQL reachability, the pgvector extension "
            "(CREATE EXTENSION vector), and EMBEDDING_DIM."
            if configured
            else (
                "Set DATABASE_URL in the backend environment to a PostgreSQL "
                "database with the pgvector extension, set EMBEDDING_DIM to the "
                "embedding model's vector dimension, and restart the backend. "
                "Migrations create the schema, tables, and HNSW index "
                "automatically on startup."
            )
        )
        return info, None
    try:
        status = store.status()
    except Exception as exc:  # noqa: BLE001 - report availability honestly
        info["available"] = False
        info["backend"] = "unavailable"
        info["reason"] = f"pgvector status check failed ({type(exc).__name__})."
        info["setup_hint"] = (
            "Check DATABASE_URL, PostgreSQL reachability, the pgvector "
            "extension, and EMBEDDING_DIM."
        )
        return info, None
    initialized = bool(status.get("initialized"))
    info["pgvector_version"] = status.get("pgvector_version")
    info["migrations"] = list(status.get("versions") or [])
    info["up_to_date"] = bool(status.get("up_to_date"))
    info["available"] = initialized
    info["backend"] = "pgvector" if initialized else "unavailable"
    if not initialized:
        info["migration_required"] = True
        info["reason"] = "pgvector schema is not initialized."
        info["setup_hint"] = (
            "Restart the backend so migrations can initialize the pgvector "
            "schema, or check database permissions."
        )
    else:
        info["reason"] = ""
        info["migration_required"] = False
    return info, store


def _normalize_session_record(
    upload: UploadedDocument,
    access: RetrievalAccess,
    record: Mapping[str, Any],
    *,
    include_values: bool = True,
) -> Dict[str, Any]:
    item = copy.deepcopy(dict(record))
    vector = item.get("vector_values")
    dimensions = item.get("dimensions")
    if not dimensions and isinstance(vector, list):
        dimensions = len(vector)
    metadata = dict(item.get("metadata") or item.get("provenance") or {})
    content = str(item.get("content") or "")
    item.update(
        {
            "document_id": str(item.get("document_id") or upload.document_id),
            "upload_id": str(item.get("upload_id") or upload.document_id),
            "filename": str(item.get("filename") or upload.filename),
            "document_name": str(item.get("document_name") or upload.filename),
            "ordinal": int(item.get("ordinal") or 0),
            "dimensions": int(dimensions or 0),
            "provider": str(item.get("provider") or ""),
            "provider_label": str(item.get("provider_label") or ""),
            "model": str(item.get("model") or ""),
            "model_id": str(item.get("model_id") or ""),
            "owner_id": str(item.get("owner_id") or access.principal_id),
            "tenant_id": str(item.get("tenant_id") or access.tenant_id),
            "session_id": str(
                item.get("session_id") or f"studio:{access.fingerprint()[:24]}"
            ),
            "metadata": metadata,
            "provenance": dict(
                item.get("provenance")
                or {
                    "storage_backend": "process-memory",
                    "persistent": False,
                    "upload_id": upload.document_id,
                    "document_id": upload.document_id,
                    "chunk_id": item.get("chunk_id"),
                    "source_filename": upload.filename,
                }
            ),
            "status": str(item.get("status") or "stored"),
            "content_preview": str(item.get("content_preview") or content[:240]),
            "content_truncated": bool(
                item.get("content_truncated") or len(content) > 240
            ),
            "char_count": int(item.get("char_count") or len(content)),
            "storage_backend": "process-memory",
            "persistent": False,
        }
    )
    if not include_values:
        item.pop("vector_values", None)
    return item


def _session_vector_documents(
    access: RetrievalAccess, uploads: Sequence[UploadedDocument]
) -> List[Dict[str, Any]]:
    documents: List[Dict[str, Any]] = []
    for upload in uploads:
        _ensure_versions(upload)
        vectors = [
            _normalize_session_record(upload, access, record)
            for record in upload.session_vectors
            if isinstance(record, Mapping)
        ]
        if not vectors:
            continue
        documents.append(
            {
                "document_id": upload.document_id,
                "upload_id": upload.document_id,
                "filename": upload.filename,
                "title": upload.title,
                "chunk_count": len(upload.chunks),
                "vector_count": len(vectors),
                "embedding": dict(upload.embedding or {}),
                "workflow_embedding": dict(upload.workflow_embedding or {}),
                "vectors": vectors,
                "active_version_id": upload.active_version_id,
                "storage_backend": "process-memory",
                "persistent": False,
            }
        )
    return documents


def vector_database_overview(
    lab: StudioRagLab, access: RetrievalAccess
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    info, pg_store = vector_storage_status(lab)
    uploads = list(lab.uploads.list_for_access(access.fingerprint()))
    shared_note = {
        "available": False,
        "read_only": True,
        "reason": (
            "Shared/sample corpus vectors live in the separate configured "
            "index (FAISS/pgvector corpus index) and are never mixed with "
            "uploaded-document vectors or used as upload search fallback."
        ),
    }
    if pg_store is not None and info.get("available"):
        try:
            schema = pg_store.inspect_schema(access)
            documents = pg_store.list_upload_documents(access)
            experiments = pg_store.list_vector_experiments(access)
            for document in documents:
                document["storage_backend"] = "pgvector"
                document["persistent"] = True
            return {
                "available": True,
                "backend": "pgvector",
                "persistent": True,
                "process_local": False,
                "documents": documents,
                "document_count": len(documents),
                "chunk_count": sum(
                    int(item.get("chunk_count") or 0) for item in documents
                ),
                "vector_count": sum(
                    int(item.get("vector_count") or 0) for item in documents
                ),
                "experiments": experiments,
                "experiment_count": len(experiments),
                "schema": schema,
                "database": info,
                "shared_corpus": shared_note,
                "note": (
                    "All upload vector records are read from PostgreSQL + "
                    "pgvector for this access scope and survive restarts. "
                    "They are separate from the shared/sample corpus index."
                ),
            }
        except Exception as exc:  # noqa: BLE001 - report, never fake
            info = dict(info)
            info["available"] = False
            info["backend"] = "unavailable"
            info["reason"] = (
                "Persisted upload vectors could not be read "
                f"({type(exc).__name__})."
            )
    documents = _session_vector_documents(access, uploads)
    vector_count = sum(int(item["vector_count"]) for item in documents)
    reason = str(info.get("reason") or "")
    if not info.get("configured"):
        note = (
            "DATABASE_URL is not configured, so persistent PostgreSQL/pgvector "
            "storage is unavailable and pgvector similarity SQL cannot run. "
            "The records below are real vectors generated by the configured "
            "embedding provider and held in temporary process memory for this "
            "access scope; they are lost on backend restart. Upload-only "
            "similarity search works against these process-memory vectors and "
            "never falls back to shared/sample corpus data."
        )
    elif not info.get("available"):
        note = (
            "PostgreSQL/pgvector is configured but unavailable, so persistent "
            f"storage is not active ({reason}). The records below are real "
            "vectors held in temporary process memory for this access scope and "
            "will be lost on restart. Upload-only similarity search still works "
            "against these temporary vectors."
        )
    else:
        note = (
            "Persisted vector reads failed "
            f"({reason}); showing temporary process-memory records instead."
        )
    return {
        "available": True,
        "backend": "process-memory",
        "persistent": False,
        "process_local": True,
        "documents": documents,
        "document_count": len(documents),
        "chunk_count": sum(int(item["chunk_count"]) for item in documents),
        "vector_count": vector_count,
        "experiments": [],
        "experiment_count": 0,
        "schema": None,
        "database": info,
        "shared_corpus": shared_note,
        "note": note,
    }


def vector_database_records(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    document_id: Optional[str] = None,
    limit: int = 200,
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    limit = max(1, min(2000, int(limit or 200)))
    info, pg_store = vector_storage_status(lab)
    upload: Optional[UploadedDocument] = None
    if document_id:
        upload = lab.uploads.get_for_access(access.fingerprint(), document_id)
        if upload is None:
            shared = next(
                (
                    spec
                    for spec in lab.corpus_documents(access)
                    if spec.id == document_id
                ),
                None,
            )
            if shared is not None:
                return {
                    "available": True,
                    "backend": info.get("backend") or "none",
                    "persistent": False,
                    "records": [],
                    "count": 0,
                    "database": info,
                    "reason": (
                        "Shared/sample corpus documents are read-only reference "
                        "material stored in the separate shared index."
                    ),
                    "note": "No shared/sample vectors are exposed as uploaded-document records.",
                }
    persisted: List[Dict[str, Any]] = []
    pg_error = ""
    if pg_store is not None and info.get("available"):
        try:
            persisted = pg_store.list_upload_vectors(
                access, document_id=document_id, limit=limit
            )
        except Exception as exc:  # noqa: BLE001 - report, never fake
            pg_error = (
                "Persisted upload vectors could not be read "
                f"({type(exc).__name__})."
            )
            info = dict(info)
            info["available"] = False
            info["backend"] = "unavailable"
            info["reason"] = pg_error
    if persisted:
        return {
            "available": True,
            "backend": "pgvector",
            "persistent": True,
            "records": persisted,
            "count": len(persisted),
            "database": info,
            "reason": "",
            "note": (
                "Records are read from PostgreSQL + pgvector and scoped by "
                "access fingerprint, tenant, and ACL. Shared/sample corpus "
                "vectors are never included."
            ),
        }
    if document_id and upload is None:
        raise StudioNotFoundError("Document not found.")
    uploads = (
        [upload]
        if upload is not None
        else list(lab.uploads.list_for_access(access.fingerprint()))
    )
    records: List[Dict[str, Any]] = []
    for item in uploads:
        if item is None:
            continue
        _ensure_versions(item)
        for record in item.session_vectors:
            if isinstance(record, Mapping):
                records.append(_normalize_session_record(item, access, record))
    records = records[:limit]
    reason = pg_error or str(info.get("reason") or "")
    status_info = dict(info)
    status_info["effective_backend"] = "process-memory" if records else status_info.get("backend") or "none"
    return {
        "available": True,
        "backend": "process-memory",
        "persistent": False,
        "records": records,
        "count": len(records),
        "database": status_info,
        "reason": (
            reason
            or (
                ""
                if records
                else "No uploaded vectors are stored for this access scope yet."
            )
        ),
        "note": (
            "Records are real vectors generated by the configured embedding "
            "provider, scoped by access fingerprint/tenant/ACL. They are held "
            "in process memory because persistent PostgreSQL/pgvector storage "
            "is not active; they reset when the backend restarts."
            if records
            else "No uploaded-document vector records exist for this scope."
        ),
    }


def _vector_metric_score(
    metric: str, left: Sequence[float], right: Sequence[float]
) -> Tuple[float, float]:
    if metric == "l2":
        distance = math.sqrt(sum((a - b) ** 2 for a, b in zip(left, right)))
        return round(1.0 / (1.0 + distance), 6), round(distance, 6)
    dot = sum(a * b for a, b in zip(left, right))
    if metric == "inner_product":
        return round(dot, 6), round(-dot, 6)
    left_norm = math.sqrt(sum(v * v for v in left))
    right_norm = math.sqrt(sum(v * v for v in right))
    if left_norm <= 0 or right_norm <= 0:
        return 0.0, 1.0
    cosine = max(-1.0, min(1.0, dot / (left_norm * right_norm)))
    return round(max(0.0, min(1.0, cosine)), 6), round(1.0 - cosine, 6)


def vector_database_search(
    lab: StudioRagLab,
    access: RetrievalAccess,
    *,
    query: str,
    top_k: int = 8,
    metric: str = "cosine",
    document_id: Optional[str] = None,
) -> Dict[str, Any]:
    access = ensure_retrieval_access(access)
    cleaned = str(query or "").strip()
    if not cleaned:
        raise StudioRequestError("query is required.")
    if len(cleaned) > 2000:
        raise StudioRequestError("query must be at most 2000 characters.")
    k = max(1, min(20, int(top_k or 8)))
    metric_name = str(metric or "cosine").strip().lower()
    if metric_name not in {"cosine", "l2", "inner_product"}:
        raise StudioRequestError("metric must be cosine, l2, or inner_product.")
    info, pg_store = vector_storage_status(lab)
    upload: Optional[UploadedDocument] = None
    if document_id:
        upload = lab.uploads.get_for_access(access.fingerprint(), document_id)
        if upload is None:
            shared = next(
                (
                    spec
                    for spec in lab.corpus_documents(access)
                    if spec.id == document_id
                ),
                None,
            )
            if shared is not None:
                raise StudioRequestError(
                    "Upload similarity search searches only uploaded documents; "
                    "shared/sample corpus documents are read-only reference "
                    "material in a separate index and are never used as a fallback."
                )
    records: List[Dict[str, Any]] = []
    backend = "process-memory"
    if pg_store is not None and info.get("available"):
        try:
            records = pg_store.list_upload_vectors(
                access, document_id=document_id, limit=5000
            )
            if records:
                backend = "pgvector"
        except Exception as exc:  # noqa: BLE001 - report, never fake
            records = []
            info = dict(info)
            info["available"] = False
            info["backend"] = "unavailable"
            info["reason"] = (
                "Persisted upload vectors could not be read "
                f"({type(exc).__name__})."
            )
    if not records:
        if document_id and upload is None:
            raise StudioNotFoundError("Document not found.")
        candidates = (
            [upload]
            if upload is not None
            else list(lab.uploads.list_for_access(access.fingerprint()))
        )
        for item in candidates:
            if item is None:
                continue
            _ensure_versions(item)
            for record in item.session_vectors:
                if isinstance(record, Mapping):
                    records.append(
                        _normalize_session_record(
                            item, access, record, include_values=True
                        )
                    )
        backend = "process-memory"
    if document_id:
        records = [
            record
            for record in records
            if str(
                record.get("document_id") or record.get("upload_id") or ""
            )
            == document_id
        ]
    usable: List[Tuple[Dict[str, Any], List[float]]] = []
    identities = set()
    for record in records:
        values = record.get("vector_values")
        if not isinstance(values, list) or not values:
            raise StudioBackendError(
                "A stored upload vector record is missing its actual vector "
                "values; re-embed the document."
            )
        provider = str(record.get("provider") or "").strip()
        model = str(record.get("model") or "").strip()
        if not provider or not model:
            raise StudioBackendError(
                "Stored upload vectors are missing provider/model identity; "
                "re-embed the document."
            )
        vector_values = [float(value) for value in values]
        dimensions = len(vector_values)
        identities.add((provider, model, dimensions))
        usable.append((record, vector_values))
    if not usable:
        return {
            "available": False,
            "query": cleaned,
            "metric": metric_name,
            "top_k": k,
            "model": "",
            "model_id": "",
            "dimensions": 0,
            "embedding": {
                "available": False,
                "reason": (
                    "No uploaded-document vectors are stored for this access scope."
                ),
            },
            "results": [],
            "result_count": 0,
            "backend": backend,
            "explanation": (
                "No uploaded-document vectors exist yet. Upload a document and "
                "run processing so chunks are embedded and indexed. "
                "Shared/sample corpus data is never used as a fallback."
            ),
            "note": "Upload-only similarity search.",
            "database": info,
        }
    if len(identities) > 1:
        raise StudioRequestError(
            "Stored upload vectors use more than one embedding model or "
            "dimension set. Select one document or re-embed documents with "
            "the same model before searching."
        )
    provider, model, dimensions = next(iter(identities))
    model_id = f"{provider}:{model}"
    query_vector, embedding_info = _embed_query_for_stored_model(
        provider=provider,
        model=model,
        model_id=model_id,
        dimensions=dimensions,
        query=cleaned,
    )
    hits: List[Dict[str, Any]] = []
    for record, values in usable:
        if len(values) != dimensions:
            raise StudioBackendError(
                "A stored upload vector's dimensions do not match its model "
                "metadata; re-embed the document."
            )
        score, distance = _vector_metric_score(metric_name, query_vector, values)
        metadata = dict(
            record.get("metadata") or record.get("provenance") or {}
        )
        metadata["distance"] = distance
        metadata["similarity_metric"] = metric_name
        hits.append(
            {
                "rank": 0,
                "chunk_id": str(record.get("chunk_id") or ""),
                "document_id": str(
                    record.get("document_id") or record.get("upload_id") or ""
                ),
                "document_name": str(
                    record.get("filename") or record.get("document_name") or ""
                ),
                "version": str(metadata.get("version") or "upload"),
                "page": record.get("page"),
                "section": str(record.get("section") or ""),
                "content": str(record.get("content") or ""),
                "score": score,
                "distance": distance,
                "backend": backend,
                "source": "upload",
                "metadata": metadata,
            }
        )
    hits.sort(
        key=lambda item: float(
            item["score"] if item["score"] is not None else -1e9
        ),
        reverse=True,
    )
    ranked = hits[:k]
    for index, hit in enumerate(ranked, start=1):
        hit["rank"] = index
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
        "results": ranked,
        "result_count": len(ranked),
        "backend": backend,
        "explanation": metric_explanation,
        "note": (
            "Scores are comparable only within this metric and stored model. "
            "Search is restricted to caller-authorized uploaded-document "
            "vectors; shared/sample corpus data is never included."
        ),
        "database": info,
    }
