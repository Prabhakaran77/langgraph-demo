"""Access-scoped persistence for NEXUS Studio documents and datasets."""

from __future__ import annotations

import atexit
import json
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..db import db_connection
from ..rag.access import RetrievalAccess, ensure_retrieval_access
from .common import now_iso
from .documents import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_CHUNK_STRATEGY,
    SAMPLE_DOCUMENTS,
    build_document_payload,
    decode_upload,
    sample_chunks,
    sample_dataset,
    serialize_document,
)
from .errors import PlaygroundNotFoundError, PlaygroundValidationError

DOCUMENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS playground_documents (
    id                   TEXT PRIMARY KEY,
    access_fingerprint TEXT NOT NULL,
    filename             TEXT NOT NULL,
    title                TEXT NOT NULL DEFAULT '',
    source_type          TEXT NOT NULL,
    status               TEXT NOT NULL DEFAULT 'uploaded',
    error                TEXT NOT NULL DEFAULT '',
    size_bytes           INTEGER NOT NULL DEFAULT 0,
    checksum             TEXT NOT NULL DEFAULT '',
    text                 TEXT NOT NULL DEFAULT '',
    metadata             TEXT NOT NULL DEFAULT '{}',
    chunk_strategy       TEXT NOT NULL DEFAULT 'recursive',
    chunk_size           INTEGER NOT NULL DEFAULT 800,
    chunk_overlap        INTEGER NOT NULL DEFAULT 120,
    chunk_count          INTEGER NOT NULL DEFAULT 0,
    embedding_model      TEXT NOT NULL DEFAULT '',
    embedding_dimensions INTEGER NOT NULL DEFAULT 0,
    indexed              INTEGER NOT NULL DEFAULT 0,
    version              INTEGER NOT NULL DEFAULT 1,
    pipeline             TEXT NOT NULL DEFAULT '[]',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_playground_documents_access
    ON playground_documents(access_fingerprint, updated_at DESC);

CREATE TABLE IF NOT EXISTS playground_document_chunks (
    id                   TEXT PRIMARY KEY,
    document_id          TEXT NOT NULL,
    access_fingerprint TEXT NOT NULL,
    ordinal              INTEGER NOT NULL,
    content              TEXT NOT NULL,
    section              TEXT NOT NULL DEFAULT '',
    page                 INTEGER,
    char_start           INTEGER NOT NULL DEFAULT 0,
    char_end             INTEGER NOT NULL DEFAULT 0,
    char_count           INTEGER NOT NULL DEFAULT 0,
    token_estimate       INTEGER NOT NULL DEFAULT 0,
    embedding            TEXT NOT NULL DEFAULT '[]',
    indexed              INTEGER NOT NULL DEFAULT 0,
    metadata             TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_playground_chunks_document
    ON playground_document_chunks(access_fingerprint, document_id, ordinal);

CREATE TABLE IF NOT EXISTS playground_datasets (
    id                   TEXT PRIMARY KEY,
    access_fingerprint TEXT NOT NULL,
    name                 TEXT NOT NULL,
    description          TEXT NOT NULL DEFAULT '',
    kind                 TEXT NOT NULL DEFAULT 'qa',
    version              INTEGER NOT NULL DEFAULT 1,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_playground_datasets_access
    ON playground_datasets(access_fingerprint, updated_at DESC);

CREATE TABLE IF NOT EXISTS playground_dataset_items (
    id                   TEXT PRIMARY KEY,
    dataset_id           TEXT NOT NULL,
    access_fingerprint TEXT NOT NULL,
    ordinal              INTEGER NOT NULL,
    input                TEXT NOT NULL,
    expected             TEXT NOT NULL DEFAULT '',
    context              TEXT NOT NULL DEFAULT '',
    metadata             TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_playground_dataset_items_dataset
    ON playground_dataset_items(access_fingerprint, dataset_id, ordinal);

CREATE TABLE IF NOT EXISTS playground_dataset_documents (
    dataset_id           TEXT NOT NULL,
    document_id          TEXT NOT NULL,
    access_fingerprint TEXT NOT NULL,
    PRIMARY KEY (dataset_id, document_id)
);
"""


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _loads(value: Any, fallback: Any) -> Any:
    if value is None or value == "":
        return fallback
    try:
        return json.loads(str(value))
    except (TypeError, ValueError):
        return fallback


class DocumentStore:
    """SQLite-backed, access-scoped documents, chunks, and datasets."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else None
        self._lock = threading.Lock()
        self._ready = False

    def _ensure(self) -> None:
        if self._ready:
            return
        with self._lock:
            if self._ready:
                return
            with db_connection(self.db_path) as conn:
                conn.executescript(DOCUMENT_SCHEMA)
            self._ready = True

    # -- documents ---------------------------------------------------------
    @staticmethod
    def _document_public(
        row: Mapping[str, Any], *, include_chunks: bool = False
    ) -> Dict[str, Any]:
        document = {
            "id": str(row["id"]),
            "access_fingerprint": str(row["access_fingerprint"]),
            "filename": str(row["filename"]),
            "title": str(row["title"] or ""),
            "source_type": str(row["source_type"]),
            "status": str(row["status"]),
            "error": str(row["error"] or ""),
            "size_bytes": int(row["size_bytes"] or 0),
            "checksum": str(row["checksum"] or ""),
            "text": str(row["text"] or ""),
            "metadata": _loads(row["metadata"], {}),
            "chunk_strategy": str(row["chunk_strategy"] or ""),
            "chunk_size": int(row["chunk_size"] or 0),
            "chunk_overlap": int(row["chunk_overlap"] or 0),
            "chunk_count": int(row["chunk_count"] or 0),
            "embedding_model": str(row["embedding_model"] or ""),
            "embedding_dimensions": int(row["embedding_dimensions"] or 0),
            "indexed": bool(row["indexed"]),
            "version": int(row["version"] or 1),
            "pipeline": _loads(row["pipeline"], []),
            "created_at": str(row["created_at"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }
        if include_chunks:
            document["chunks"] = list(row.get("chunks") or [])
        return document

    @staticmethod
    def _chunk_public(row: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "chunk_id": str(row["id"]),
            "document_id": str(row["document_id"]),
            "ordinal": int(row["ordinal"] or 0),
            "content": str(row["content"] or ""),
            "section": str(row["section"] or ""),
            "page": row["page"],
            "char_start": int(row["char_start"] or 0),
            "char_end": int(row["char_end"] or 0),
            "char_count": int(row["char_count"] or 0),
            "token_estimate": int(row["token_estimate"] or 0),
            "embedding": _loads(row["embedding"], []),
            "indexed": bool(row["indexed"]),
            "metadata": _loads(row["metadata"], {}),
        }

    def _chunks_for(
        self, access: RetrievalAccess, document_id: str
    ) -> List[Dict[str, Any]]:
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM playground_document_chunks "
                "WHERE document_id = ? AND access_fingerprint = ? "
                "ORDER BY ordinal, id",
                (str(document_id), access.fingerprint()),
            ).fetchall()
        return [self._chunk_public(row) for row in rows]

    def create_document(
        self,
        access: RetrievalAccess,
        *,
        document: Mapping[str, Any],
        chunks: Sequence[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._ensure()
        timestamp = now_iso()
        document_id = str(document.get("id") or f"pg_doc_{uuid.uuid4().hex}")
        record = {
            "id": document_id,
            "access_fingerprint": access.fingerprint(),
            "filename": str(document.get("filename") or ""),
            "title": str(document.get("title") or ""),
            "source_type": str(document.get("source_type") or ""),
            "status": str(document.get("status") or "uploaded"),
            "error": str(document.get("error") or ""),
            "size_bytes": int(document.get("size_bytes") or 0),
            "checksum": str(document.get("checksum") or ""),
            "text": str(document.get("text") or ""),
            "metadata": _dump(document.get("metadata") or {}),
            "chunk_strategy": str(
                document.get("chunk_strategy") or DEFAULT_CHUNK_STRATEGY
            ),
            "chunk_size": int(document.get("chunk_size") or DEFAULT_CHUNK_SIZE),
            "chunk_overlap": int(
                document.get("chunk_overlap") or DEFAULT_CHUNK_OVERLAP
            ),
            "chunk_count": int(document.get("chunk_count") or len(chunks)),
            "embedding_model": str(document.get("embedding_model") or ""),
            "embedding_dimensions": int(
                document.get("embedding_dimensions") or 0
            ),
            "indexed": int(bool(document.get("indexed"))),
            "version": int(document.get("version") or 1),
            "pipeline": _dump(document.get("pipeline") or []),
            "created_at": str(document.get("created_at") or timestamp),
            "updated_at": timestamp,
        }
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO playground_documents "
                "(id, access_fingerprint, filename, title, source_type, status, "
                "error, size_bytes, checksum, text, metadata, chunk_strategy, "
                "chunk_size, chunk_overlap, chunk_count, embedding_model, "
                "embedding_dimensions, indexed, version, pipeline, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record["id"],
                    record["access_fingerprint"],
                    record["filename"],
                    record["title"],
                    record["source_type"],
                    record["status"],
                    record["error"],
                    record["size_bytes"],
                    record["checksum"],
                    record["text"],
                    record["metadata"],
                    record["chunk_strategy"],
                    record["chunk_size"],
                    record["chunk_overlap"],
                    record["chunk_count"],
                    record["embedding_model"],
                    record["embedding_dimensions"],
                    record["indexed"],
                    record["version"],
                    record["pipeline"],
                    record["created_at"],
                    record["updated_at"],
                ),
            )
            for chunk in chunks:
                self._insert_chunk(conn, access, document_id, chunk)
        return self.get_document(access, document_id, include_chunks=True) or {
            **record,
            "chunks": list(chunks),
        }

    def _insert_chunk(
        self,
        conn: Any,
        access: RetrievalAccess,
        document_id: str,
        chunk: Mapping[str, Any],
        *,
        ordinal: Optional[int] = None,
    ) -> None:
        ordinal_value = int(ordinal if ordinal is not None else chunk.get("ordinal") or 0)
        conn.execute(
            "INSERT INTO playground_document_chunks "
            "(id, document_id, access_fingerprint, ordinal, content, section, page, "
            "char_start, char_end, char_count, token_estimate, embedding, indexed, metadata) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(chunk.get("chunk_id") or f"pg_chk_{uuid.uuid4().hex}"),
                document_id,
                access.fingerprint(),
                ordinal_value,
                str(chunk.get("content") or ""),
                str(chunk.get("section") or ""),
                chunk.get("page"),
                int(chunk.get("char_start") or 0),
                int(chunk.get("char_end") or 0),
                int(
                    chunk.get("char_count")
                    or len(str(chunk.get("content") or ""))
                ),
                int(chunk.get("token_estimate") or 0),
                _dump(chunk.get("embedding") or []),
                int(bool(chunk.get("indexed"))),
                _dump(chunk.get("metadata") or {}),
            ),
        )

    def get_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        include_chunks: bool = False,
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM playground_documents "
                "WHERE id = ? AND access_fingerprint = ?",
                (str(document_id), access.fingerprint()),
            ).fetchone()
        if row is None:
            return None
        document = self._document_public(row)
        if include_chunks:
            document["chunks"] = self._chunks_for(access, document["id"])
        return document

    def list_documents(self, access: RetrievalAccess) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM playground_documents "
                "WHERE access_fingerprint = ? ORDER BY created_at DESC, id DESC",
                (access.fingerprint(),),
            ).fetchall()
        return [self._document_public(row) for row in rows]

    def update_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        document: Mapping[str, Any],
        chunks: Sequence[Mapping[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        existing = self.get_document(access, document_id)
        if existing is None:
            return None
        timestamp = now_iso()
        version = int(existing.get("version") or 1) + 1
        with db_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE playground_documents SET title = ?, status = ?, error = ?, "
                "size_bytes = ?, checksum = ?, text = ?, metadata = ?, "
                "chunk_strategy = ?, chunk_size = ?, chunk_overlap = ?, "
                "chunk_count = ?, embedding_model = ?, embedding_dimensions = ?, "
                "indexed = ?, version = ?, pipeline = ?, updated_at = ? "
                "WHERE id = ? AND access_fingerprint = ?",
                (
                    str(document.get("title") or existing["title"]),
                    str(document.get("status") or existing["status"]),
                    str(document.get("error") or ""),
                    int(document.get("size_bytes") or existing["size_bytes"]),
                    str(document.get("checksum") or existing["checksum"]),
                    str(document.get("text") or ""),
                    _dump(document.get("metadata") or {}),
                    str(
                        document.get("chunk_strategy") or existing["chunk_strategy"]
                    ),
                    int(document.get("chunk_size") or existing["chunk_size"]),
                    int(document.get("chunk_overlap") or existing["chunk_overlap"]),
                    int(document.get("chunk_count") or len(chunks)),
                    str(document.get("embedding_model") or ""),
                    int(document.get("embedding_dimensions") or 0),
                    int(bool(document.get("indexed"))),
                    version,
                    _dump(document.get("pipeline") or []),
                    timestamp,
                    str(document_id),
                    access.fingerprint(),
                ),
            )
            conn.execute(
                "DELETE FROM playground_document_chunks "
                "WHERE document_id = ? AND access_fingerprint = ?",
                (str(document_id), access.fingerprint()),
            )
            for chunk in chunks:
                self._insert_chunk(conn, access, document_id, chunk)
        return self.get_document(access, document_id, include_chunks=True)

    def delete_document(
        self, access: RetrievalAccess, document_id: str
    ) -> bool:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            conn.execute(
                "DELETE FROM playground_document_chunks "
                "WHERE document_id = ? AND access_fingerprint = ?",
                (str(document_id), access.fingerprint()),
            )
            conn.execute(
                "DELETE FROM playground_dataset_documents "
                "WHERE document_id = ? AND access_fingerprint = ?",
                (str(document_id), access.fingerprint()),
            )
            cursor = conn.execute(
                "DELETE FROM playground_documents "
                "WHERE id = ? AND access_fingerprint = ?",
                (str(document_id), access.fingerprint()),
            )
        return bool(cursor.rowcount)

    def chunks_for_documents(
        self, access: RetrievalAccess, document_ids: Sequence[str]
    ) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        chunks: List[Dict[str, Any]] = []
        for document_id in document_ids:
            document = self.get_document(access, document_id)
            if document is None:
                raise PlaygroundNotFoundError("Selected document was not found.")
            for chunk in self._chunks_for(access, document_id):
                chunk["document_title"] = (
                    document["title"] or document["filename"] or "Unnamed document"
                )
                chunk["document_filename"] = document["filename"] or ""
                chunks.append(chunk)
        return chunks

    def documents_for_ids(
        self, access: RetrievalAccess, document_ids: Sequence[str]
    ) -> List[Dict[str, Any]]:
        documents: List[Dict[str, Any]] = []
        for document_id in document_ids:
            document = self.get_document(access, document_id)
            if document is None:
                raise PlaygroundNotFoundError("Selected document was not found.")
            documents.append(document)
        return documents

    # -- datasets ----------------------------------------------------------
    @staticmethod
    def _dataset_public(
        row: Mapping[str, Any],
        items: Optional[Sequence[Mapping[str, Any]]] = None,
        document_ids: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "description": str(row["description"] or ""),
            "kind": str(row["kind"] or "qa"),
            "version": int(row["version"] or 1),
            "created_at": str(row["created_at"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }
        if items is not None:
            payload["items"] = [dict(item) for item in items]
            payload["item_count"] = len(payload["items"])
        if document_ids is not None:
            payload["document_ids"] = list(document_ids)
        return payload

    @staticmethod
    def _item_public(row: Mapping[str, Any]) -> Dict[str, Any]:
        metadata = _loads(row["metadata"], {})
        item: Dict[str, Any] = {
            "id": str(row["id"]),
            "dataset_id": str(row["dataset_id"]),
            "ordinal": int(row["ordinal"] or 0),
            "input": str(row["input"] or ""),
            "expected": str(row["expected"] or ""),
            "context": str(row["context"] or ""),
            "metadata": metadata,
        }
        if isinstance(metadata, Mapping):
            if metadata.get("expected_terms"):
                item["expected_terms"] = list(metadata["expected_terms"])
            if metadata.get("document_id"):
                item["document_id"] = str(metadata["document_id"])
        return item

    def _dataset_items(
        self, access: RetrievalAccess, dataset_id: str
    ) -> List[Dict[str, Any]]:
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM playground_dataset_items "
                "WHERE dataset_id = ? AND access_fingerprint = ? "
                "ORDER BY ordinal, id",
                (str(dataset_id), access.fingerprint()),
            ).fetchall()
        return [self._item_public(row) for row in rows]

    def _dataset_document_ids(
        self, access: RetrievalAccess, dataset_id: str
    ) -> List[str]:
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT document_id FROM playground_dataset_documents "
                "WHERE dataset_id = ? AND access_fingerprint = ? "
                "ORDER BY document_id",
                (str(dataset_id), access.fingerprint()),
            ).fetchall()
        return [str(row["document_id"]) for row in rows]

    def create_dataset(
        self,
        access: RetrievalAccess,
        *,
        name: str,
        description: str = "",
        kind: str = "qa",
        items: Sequence[Mapping[str, Any]] = (),
        document_ids: Sequence[str] = (),
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._ensure()
        # Validate ownership of attached documents before writing anything.
        for document_id in document_ids:
            if self.get_document(access, document_id) is None:
                raise PlaygroundNotFoundError("Selected document was not found.")
        timestamp = now_iso()
        dataset_id = f"pg_ds_{uuid.uuid4().hex}"
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO playground_datasets "
                "(id, access_fingerprint, name, description, kind, version, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
                (
                    dataset_id,
                    access.fingerprint(),
                    name,
                    description,
                    kind,
                    timestamp,
                    timestamp,
                ),
            )
            for index, item in enumerate(items, start=1):
                metadata = dict(item.get("metadata") or {})
                if item.get("expected_terms"):
                    metadata["expected_terms"] = list(item["expected_terms"])
                if item.get("document_id"):
                    metadata["document_id"] = str(item["document_id"])
                conn.execute(
                    "INSERT INTO playground_dataset_items "
                    "(id, dataset_id, access_fingerprint, ordinal, input, expected, "
                    "context, metadata) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        f"pg_dsitem_{uuid.uuid4().hex}",
                        dataset_id,
                        access.fingerprint(),
                        index,
                        str(item.get("input") or ""),
                        str(item.get("expected") or ""),
                        str(item.get("context") or ""),
                        _dump(metadata),
                    ),
                )
            for document_id in document_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO playground_dataset_documents "
                    "(dataset_id, document_id, access_fingerprint) VALUES (?, ?, ?)",
                    (dataset_id, str(document_id), access.fingerprint()),
                )
        return self.get_dataset(access, dataset_id) or {}

    def get_dataset(
        self, access: RetrievalAccess, dataset_id: str
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM playground_datasets "
                "WHERE id = ? AND access_fingerprint = ?",
                (str(dataset_id), access.fingerprint()),
            ).fetchone()
        if row is None:
            return None
        return self._dataset_public(
            row,
            self._dataset_items(access, str(dataset_id)),
            self._dataset_document_ids(access, str(dataset_id)),
        )

    def list_datasets(self, access: RetrievalAccess) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM playground_datasets "
                "WHERE access_fingerprint = ? ORDER BY updated_at DESC, id DESC",
                (access.fingerprint(),),
            ).fetchall()
        result: List[Dict[str, Any]] = []
        for row in rows:
            dataset_id = str(row["id"])
            result.append(
                self._dataset_public(
                    row,
                    self._dataset_items(access, dataset_id),
                    self._dataset_document_ids(access, dataset_id),
                )
            )
        return result

    def dataset_count(self, access: RetrievalAccess) -> int:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM playground_datasets "
                "WHERE access_fingerprint = ?",
                (access.fingerprint(),),
            ).fetchone()
        return int(row["total"] or 0)

    def document_count(self, access: RetrievalAccess) -> int:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM playground_documents "
                "WHERE access_fingerprint = ?",
                (access.fingerprint(),),
            ).fetchone()
        return int(row["total"] or 0)

    def attach_dataset_documents(
        self,
        access: RetrievalAccess,
        dataset_id: str,
        document_ids: Sequence[str],
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        if self.get_dataset(access, dataset_id) is None:
            return None
        for document_id in document_ids:
            if self.get_document(access, document_id) is None:
                raise PlaygroundNotFoundError("Selected document was not found.")
        with db_connection(self.db_path) as conn:
            for document_id in document_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO playground_dataset_documents "
                    "(dataset_id, document_id, access_fingerprint) VALUES (?, ?, ?)",
                    (str(dataset_id), str(document_id), access.fingerprint()),
                )
        return self.get_dataset(access, dataset_id)

    def delete_dataset(self, access: RetrievalAccess, dataset_id: str) -> bool:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            conn.execute(
                "DELETE FROM playground_dataset_items "
                "WHERE dataset_id = ? AND access_fingerprint = ?",
                (str(dataset_id), access.fingerprint()),
            )
            conn.execute(
                "DELETE FROM playground_dataset_documents "
                "WHERE dataset_id = ? AND access_fingerprint = ?",
                (str(dataset_id), access.fingerprint()),
            )
            cursor = conn.execute(
                "DELETE FROM playground_datasets "
                "WHERE id = ? AND access_fingerprint = ?",
                (str(dataset_id), access.fingerprint()),
            )
        return bool(cursor.rowcount)


class DocumentService:
    """High-level document/dataset operations and experiment context resolution."""

    def __init__(self, store: DocumentStore) -> None:
        self.store = store

    def upload_document(
        self,
        access: RetrievalAccess,
        *,
        filename: Any,
        content: Optional[str] = None,
        content_base64: Optional[str] = None,
        chunk_strategy: str = DEFAULT_CHUNK_STRATEGY,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
        process_embeddings: bool = True,
    ) -> Dict[str, Any]:
        clean_name, source_type, raw = decode_upload(
            filename=filename, content=content, content_base64=content_base64
        )
        try:
            document, chunks, _extra = build_document_payload(
                filename=clean_name,
                source_type=source_type,
                raw=raw,
                chunk_strategy=chunk_strategy,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                process_embeddings=process_embeddings,
            )
            stored = self.store.create_document(
                access, document=document, chunks=chunks
            )
        except PlaygroundValidationError as exc:
            failed = {
                "filename": clean_name,
                "title": clean_name,
                "source_type": source_type,
                "status": "failed",
                "error": str(exc.detail)
                if hasattr(exc, "detail")
                else str(exc),
                "size_bytes": len(raw),
                "pipeline": [
                    {
                        "stage": "process",
                        "status": "failed",
                        "detail": str(getattr(exc, "detail", exc))[:400],
                    }
                ],
            }
            self.store.create_document(access, document=failed, chunks=[])
            raise
        return serialize_document(stored, include_chunks=False)

    def upload_batch(
        self, access: RetrievalAccess, documents: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        if not documents:
            raise PlaygroundValidationError(
                "documents must contain at least one file."
            )
        if len(documents) > 20:
            raise PlaygroundValidationError(
                "A batch can contain at most 20 documents."
            )
        results: List[Dict[str, Any]] = []
        succeeded = 0
        failed = 0
        for item in documents:
            filename = str(item.get("filename") or "")
            try:
                payload = self.upload_document(
                    access,
                    filename=filename,
                    content=item.get("content"),
                    content_base64=item.get("content_base64"),
                    chunk_strategy=str(
                        item.get("chunk_strategy") or DEFAULT_CHUNK_STRATEGY
                    ),
                    chunk_size=int(item.get("chunk_size") or DEFAULT_CHUNK_SIZE),
                    chunk_overlap=int(
                        item.get("chunk_overlap") or DEFAULT_CHUNK_OVERLAP
                    ),
                    process_embeddings=bool(item.get("process_embeddings", True)),
                )
                succeeded += 1
                results.append(payload)
            except PlaygroundValidationError as exc:
                failed += 1
                results.append(
                    {
                        "filename": filename,
                        "status": "failed",
                        "error": str(getattr(exc, "detail", exc)),
                    }
                )
        return {
            "documents": results,
            "count": len(results),
            "succeeded": succeeded,
            "failed": failed,
        }

    def list_documents(self, access: RetrievalAccess) -> Dict[str, Any]:
        documents = [
            serialize_document(document)
            for document in self.store.list_documents(access)
        ]
        return {
            "documents": documents,
            "count": len(documents),
            "supported_extensions": [
                ".pdf",
                ".docx",
                ".txt",
                ".md",
                ".markdown",
                ".html",
                ".htm",
            ],
            "built_in_samples": [
                {
                    "id": str(item["id"]),
                    "title": str(item["title"]),
                    "synthetic": True,
                }
                for item in SAMPLE_DOCUMENTS
            ],
        }

    def get_document(
        self, access: RetrievalAccess, document_id: str, *, include_chunks: bool = True
    ) -> Dict[str, Any]:
        document = self.store.get_document(
            access, document_id, include_chunks=include_chunks
        )
        if document is None:
            raise PlaygroundNotFoundError("Document not found.")
        return {"document": serialize_document(document, include_chunks=include_chunks)}

    def delete_document(
        self, access: RetrievalAccess, document_id: str
    ) -> Dict[str, Any]:
        if self.store.get_document(access, document_id) is None:
            raise PlaygroundNotFoundError("Document not found.")
        deleted = self.store.delete_document(access, document_id)
        if not deleted:
            raise PlaygroundNotFoundError("Document not found.")
        return {"deleted": True, "id": document_id}

    def reprocess_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        chunk_strategy: Optional[str] = None,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        process_embeddings: bool = True,
    ) -> Dict[str, Any]:
        existing = self.store.get_document(
            access, document_id, include_chunks=True
        )
        if existing is None:
            raise PlaygroundNotFoundError("Document not found.")
        text = str(existing.get("text") or "")
        filename = str(existing.get("filename") or "document.txt")
        raw = text.encode("utf-8")
        from .documents import extract_document

        source_type = str(existing.get("source_type") or "text")
        # Re-chunk from stored extracted text. Binary formats (PDF/DOCX) are
        # treated as plain text because only their extracted text is retained.
        text_source = "markdown" if source_type == "markdown" else "text"
        extracted = extract_document(filename, text_source, raw)
        from .documents import chunk_blocks

        strategy = chunk_strategy or str(
            existing.get("chunk_strategy") or DEFAULT_CHUNK_STRATEGY
        )
        size = int(chunk_size or existing.get("chunk_size") or DEFAULT_CHUNK_SIZE)
        overlap = int(
            chunk_overlap
            if chunk_overlap is not None
            else existing.get("chunk_overlap") or DEFAULT_CHUNK_OVERLAP
        )
        chunks = chunk_blocks(
            extracted.blocks,
            strategy=strategy,
            chunk_size=size,
            chunk_overlap=overlap,
        )
        from .documents import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, embed_texts

        if process_embeddings:
            vectors = embed_texts([chunk["content"] for chunk in chunks])
            for chunk, vector in zip(chunks, vectors):
                chunk["embedding"] = vector
                chunk["indexed"] = True
        else:
            for chunk in chunks:
                chunk["embedding"] = []
                chunk["indexed"] = False
        metadata = dict(existing.get("metadata") or {})
        metadata.update(
            {
                "chunk_strategy": strategy,
                "chunk_size": size,
                "chunk_overlap": overlap,
                "chunk_count": len(chunks),
            }
        )
        document = {
            "title": existing.get("title") or filename,
            "status": "indexed" if process_embeddings else "chunked",
            "error": "",
            "text": text,
            "metadata": metadata,
            "chunk_strategy": strategy,
            "chunk_size": size,
            "chunk_overlap": overlap,
            "chunk_count": len(chunks),
            "embedding_model": EMBEDDING_MODEL if process_embeddings else "",
            "embedding_dimensions": EMBEDDING_DIMENSIONS
            if process_embeddings
            else 0,
            "indexed": bool(process_embeddings),
            "pipeline": [
                {
                    "stage": "reprocess",
                    "status": "completed",
                    "detail": (
                        f"Re-chunked stored text with {strategy} "
                        f"({size}/{overlap}) into {len(chunks)} chunk(s)."
                    ),
                }
            ],
        }
        updated = self.store.update_document(
            access, document_id, document=document, chunks=chunks
        )
        if updated is None:
            raise PlaygroundNotFoundError("Document not found.")
        return {"document": serialize_document(updated, include_chunks=True)}

    # -- datasets ----------------------------------------------------------
    def create_dataset(
        self,
        access: RetrievalAccess,
        *,
        name: Any,
        description: str = "",
        kind: str = "qa",
        items: Any = None,
        document_ids: Sequence[str] = (),
    ) -> Dict[str, Any]:
        from .documents import parse_dataset_items

        clean_name = str(name or "").strip()
        if not clean_name:
            raise PlaygroundValidationError("A dataset name is required.")
        if len(clean_name) > 120:
            raise PlaygroundValidationError(
                "Dataset name must be at most 120 characters."
            )
        parsed_items = parse_dataset_items(items)
        dataset = self.store.create_dataset(
            access,
            name=clean_name,
            description=str(description or "")[:500],
            kind=str(kind or "qa")[:40],
            items=parsed_items,
            document_ids=[str(item) for item in document_ids],
        )
        return {"dataset": dataset}

    def list_datasets(self, access: RetrievalAccess) -> Dict[str, Any]:
        datasets = self.store.list_datasets(access)
        return {"datasets": datasets, "count": len(datasets)}

    def get_dataset(
        self, access: RetrievalAccess, dataset_id: str
    ) -> Dict[str, Any]:
        dataset = self.store.get_dataset(access, dataset_id)
        if dataset is None:
            raise PlaygroundNotFoundError("Dataset not found.")
        return {"dataset": dataset}

    def attach_documents(
        self,
        access: RetrievalAccess,
        dataset_id: str,
        document_ids: Sequence[str],
    ) -> Dict[str, Any]:
        dataset = self.store.attach_dataset_documents(
            access, dataset_id, document_ids
        )
        if dataset is None:
            raise PlaygroundNotFoundError("Dataset not found.")
        return {"dataset": dataset}

    def delete_dataset(
        self, access: RetrievalAccess, dataset_id: str
    ) -> Dict[str, Any]:
        if self.store.get_dataset(access, dataset_id) is None:
            raise PlaygroundNotFoundError("Dataset not found.")
        if not self.store.delete_dataset(access, dataset_id):
            raise PlaygroundNotFoundError("Dataset not found.")
        return {"deleted": True, "id": dataset_id}

    # -- experiment context ------------------------------------------------
    def resolve_context(
        self,
        access: RetrievalAccess,
        *,
        document_ids: Optional[Sequence[str]] = None,
        dataset_id: str = "",
        chunk_strategy: str = DEFAULT_CHUNK_STRATEGY,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
        include_samples_when_empty: bool = True,
    ) -> Dict[str, Any]:
        """Resolve caller-owned documents/dataset or clearly labelled samples.

        Explicitly selected ids are validated against the caller's access
        fingerprint. A missing or foreign id raises 404 and never falls back to
        built-in or another caller's data.
        """

        access = ensure_retrieval_access(access)
        selected_ids = [str(item) for item in (document_ids or []) if str(item)]
        dataset: Optional[Dict[str, Any]] = None
        if dataset_id:
            dataset = self.store.get_dataset(access, str(dataset_id))
            if dataset is None:
                raise PlaygroundNotFoundError("Dataset not found.")
            if not selected_ids and dataset.get("document_ids"):
                selected_ids = list(dataset["document_ids"])
        documents: List[Dict[str, Any]] = []
        chunks: List[Dict[str, Any]] = []
        if selected_ids:
            documents = self.store.documents_for_ids(access, selected_ids)
            for document in documents:
                if document.get("status") == "failed":
                    raise PlaygroundValidationError(
                        f"Document '{document.get('filename')}' failed processing and cannot be used."
                    )
            chunks = self.store.chunks_for_documents(access, selected_ids)
            source = "user"
        elif include_samples_when_empty:
            sample_docs, synthetic_chunks = sample_chunks(
                chunk_strategy=chunk_strategy,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
            documents = sample_docs
            chunks = synthetic_chunks
            source = "builtin_sample"
            if dataset is None:
                dataset = sample_dataset()
        else:
            source = "none"
        items: List[Dict[str, Any]] = []
        if dataset is not None:
            items = list(dataset.get("items") or [])
        elif source == "builtin_sample":
            items = [dict(item) for item in sample_dataset()["items"]]
        return {
            "documents": documents,
            "chunks": chunks,
            "dataset": dataset,
            "items": items,
            "source": source,
            "synthetic": source == "builtin_sample",
        }

    def lineage(
        self,
        access: RetrievalAccess,
        *,
        document_ids: Optional[Sequence[str]] = None,
        dataset_id: str = "",
    ) -> Dict[str, Any]:
        """Return a reproducibility snapshot of selected inputs."""

        access = ensure_retrieval_access(access)
        documents: List[Dict[str, Any]] = []
        for document_id in document_ids or []:
            document = self.store.get_document(access, str(document_id))
            if document is None:
                raise PlaygroundNotFoundError("Selected document was not found.")
            documents.append(
                {
                    "id": document["id"],
                    "filename": document["filename"],
                    "title": document["title"],
                    "version": int(document["version"]),
                    "checksum": document["checksum"],
                    "chunk_count": int(document["chunk_count"]),
                    "chunk_strategy": document["chunk_strategy"],
                    "embedding_model": document["embedding_model"],
                }
            )
        dataset_snapshot: Optional[Dict[str, Any]] = None
        dataset_documents: List[Dict[str, Any]] = []
        if dataset_id:
            dataset = self.store.get_dataset(access, str(dataset_id))
            if dataset is None:
                raise PlaygroundNotFoundError("Dataset not found.")
            attached_ids = list(dataset.get("document_ids") or [])
            for attached_id in attached_ids:
                attached = self.store.get_document(access, str(attached_id))
                if attached is None:
                    continue
                dataset_documents.append(
                    {
                        "id": attached["id"],
                        "filename": attached["filename"],
                        "title": attached["title"],
                        "version": int(attached["version"]),
                        "checksum": attached["checksum"],
                        "chunk_count": int(attached["chunk_count"]),
                    }
                )
            dataset_snapshot = {
                "id": dataset["id"],
                "name": dataset["name"],
                "version": int(dataset["version"]),
                "item_count": int(dataset.get("item_count") or 0),
                "document_ids": attached_ids,
                "documents": dataset_documents,
                "updated_at": dataset["updated_at"],
            }
        return {
            "documents": documents,
            "dataset": dataset_snapshot,
            "captured_at": now_iso(),
        }


_EPHEMERAL_LOCK = threading.Lock()
_EPHEMERAL_SERVICE: Optional[DocumentService] = None


def default_document_service() -> DocumentService:
    """Process-local document service used when a module is invoked directly."""

    global _EPHEMERAL_SERVICE
    with _EPHEMERAL_LOCK:
        if _EPHEMERAL_SERVICE is None:
            temporary = tempfile.TemporaryDirectory(prefix="nexus-studio-docs-")
            atexit.register(temporary.cleanup)
            _EPHEMERAL_SERVICE = DocumentService(
                DocumentStore(Path(temporary.name) / "documents.sqlite3")
            )
        return _EPHEMERAL_SERVICE


def ensure_document_service(documents: Any) -> DocumentService:
    return documents if documents is not None else default_document_service()
