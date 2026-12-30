"""Session-only, module-scoped in-memory document storage for NEXUS Studio.

Documents, chunks, embeddings, and datasets exist only in process memory for a
browser session and one playground module. Nothing is written to SQLite or disk,
and nothing survives an application restart. ``DocumentStore`` keeps the same
public API as the earlier SQLite store so existing lab modules continue to work
without sharing state.
"""

from __future__ import annotations

import copy
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..db import get_db_path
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

LEGACY_DOCUMENT_TABLES = (
    "playground_documents",
    "playground_document_chunks",
    "playground_datasets",
    "playground_dataset_items",
    "playground_dataset_documents",
)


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
    """In-memory, access-scoped documents, chunks, and datasets.

    Each instance represents one ``(session_id, module_id)`` document
    collection. ``db_path`` is accepted only for backwards compatibility and is
    intentionally ignored.
    """

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        del db_path
        self.db_path = None
        self._lock = threading.RLock()
        self._documents: Dict[str, Dict[str, Any]] = {}
        self._chunks: Dict[str, List[Dict[str, Any]]] = {}
        self._datasets: Dict[str, Dict[str, Any]] = {}
        self._dataset_items_map: Dict[str, List[Dict[str, Any]]] = {}
        self._dataset_documents: Dict[str, List[str]] = {}

    # -- documents ---------------------------------------------------------
    @staticmethod
    def _document_public(
        document: Mapping[str, Any], *, include_chunks: bool = False
    ) -> Dict[str, Any]:
        payload = {
            "id": str(document["id"]),
            "access_fingerprint": str(document["access_fingerprint"]),
            "filename": str(document["filename"]),
            "title": str(document.get("title") or ""),
            "source_type": str(document.get("source_type") or ""),
            "status": str(document.get("status") or ""),
            "error": str(document.get("error") or ""),
            "size_bytes": int(document.get("size_bytes") or 0),
            "checksum": str(document.get("checksum") or ""),
            "text": str(document.get("text") or ""),
            "metadata": copy.deepcopy(document.get("metadata") or {}),
            "chunk_strategy": str(document.get("chunk_strategy") or ""),
            "chunk_size": int(document.get("chunk_size") or 0),
            "chunk_overlap": int(document.get("chunk_overlap") or 0),
            "chunk_count": int(document.get("chunk_count") or 0),
            "embedding_model": str(document.get("embedding_model") or ""),
            "embedding_dimensions": int(document.get("embedding_dimensions") or 0),
            "indexed": bool(document.get("indexed")),
            "version": int(document.get("version") or 1),
            "pipeline": copy.deepcopy(document.get("pipeline") or []),
            "created_at": str(document.get("created_at") or ""),
            "updated_at": str(document.get("updated_at") or ""),
        }
        if include_chunks:
            payload["chunks"] = copy.deepcopy(document.get("chunks") or [])
        return payload

    @staticmethod
    def _chunk_public(chunk: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "chunk_id": str(chunk["chunk_id"]),
            "document_id": str(chunk["document_id"]),
            "ordinal": int(chunk.get("ordinal") or 0),
            "content": str(chunk.get("content") or ""),
            "section": str(chunk.get("section") or ""),
            "page": chunk.get("page"),
            "char_start": int(chunk.get("char_start") or 0),
            "char_end": int(chunk.get("char_end") or 0),
            "char_count": int(chunk.get("char_count") or 0),
            "token_estimate": int(chunk.get("token_estimate") or 0),
            "embedding": copy.deepcopy(chunk.get("embedding") or []),
            "indexed": bool(chunk.get("indexed")),
            "metadata": copy.deepcopy(chunk.get("metadata") or {}),
        }

    def _chunks_for(
        self, access: RetrievalAccess, document_id: str
    ) -> List[Dict[str, Any]]:
        document = self._documents.get(str(document_id))
        if document is None or document.get("access_fingerprint") != access.fingerprint():
            return []
        return [
            self._chunk_public(chunk)
            for chunk in self._chunks.get(str(document_id), [])
        ]

    def create_document(
        self,
        access: RetrievalAccess,
        *,
        document: Mapping[str, Any],
        chunks: Sequence[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        timestamp = now_iso()
        document_id = str(document.get("id") or f"pg_doc_{uuid.uuid4().hex}")
        stored_chunks = []
        for ordinal, chunk in enumerate(chunks, start=1):
            stored_chunks.append(
                {
                    "chunk_id": str(chunk.get("chunk_id") or f"pg_chk_{uuid.uuid4().hex}"),
                    "document_id": document_id,
                    "ordinal": int(chunk.get("ordinal") or ordinal),
                    "content": str(chunk.get("content") or ""),
                    "section": str(chunk.get("section") or ""),
                    "page": chunk.get("page"),
                    "char_start": int(chunk.get("char_start") or 0),
                    "char_end": int(chunk.get("char_end") or 0),
                    "char_count": int(
                        chunk.get("char_count")
                        or len(str(chunk.get("content") or ""))
                    ),
                    "token_estimate": int(chunk.get("token_estimate") or 0),
                    "embedding": copy.deepcopy(chunk.get("embedding") or []),
                    "indexed": bool(chunk.get("indexed")),
                    "metadata": copy.deepcopy(chunk.get("metadata") or {}),
                }
            )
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
            "metadata": copy.deepcopy(document.get("metadata") or {}),
            "chunk_strategy": str(
                document.get("chunk_strategy") or DEFAULT_CHUNK_STRATEGY
            ),
            "chunk_size": int(document.get("chunk_size") or DEFAULT_CHUNK_SIZE),
            "chunk_overlap": int(
                document.get("chunk_overlap") or DEFAULT_CHUNK_OVERLAP
            ),
            "chunk_count": int(document.get("chunk_count") or len(stored_chunks)),
            "embedding_model": str(document.get("embedding_model") or ""),
            "embedding_dimensions": int(
                document.get("embedding_dimensions") or 0
            ),
            "indexed": bool(document.get("indexed")),
            "version": int(document.get("version") or 1),
            "pipeline": copy.deepcopy(document.get("pipeline") or []),
            "created_at": str(document.get("created_at") or timestamp),
            "updated_at": timestamp,
            "chunks": stored_chunks,
        }
        with self._lock:
            self._documents[document_id] = record
            self._chunks[document_id] = stored_chunks
        return self._document_public(record, include_chunks=True)

    def get_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        include_chunks: bool = False,
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        with self._lock:
            document = self._documents.get(str(document_id))
            if (
                document is None
                or document.get("access_fingerprint") != access.fingerprint()
            ):
                return None
            payload = dict(document)
            if include_chunks:
                payload["chunks"] = self._chunks_for(access, str(document_id))
            return self._document_public(payload, include_chunks=include_chunks)

    def list_documents(self, access: RetrievalAccess) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        with self._lock:
            rows = [
                document
                for document in self._documents.values()
                if document.get("access_fingerprint") == fingerprint
            ]
        rows.sort(
            key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or "")),
            reverse=True,
        )
        return [self._document_public(item) for item in rows]

    def update_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        document: Mapping[str, Any],
        chunks: Sequence[Mapping[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        with self._lock:
            existing = self._documents.get(str(document_id))
            if (
                existing is None
                or existing.get("access_fingerprint") != access.fingerprint()
            ):
                return None
            timestamp = now_iso()
            stored_chunks = []
            for ordinal, chunk in enumerate(chunks, start=1):
                stored_chunks.append(
                    {
                        "chunk_id": str(
                            chunk.get("chunk_id") or f"pg_chk_{uuid.uuid4().hex}"
                        ),
                        "document_id": str(document_id),
                        "ordinal": int(chunk.get("ordinal") or ordinal),
                        "content": str(chunk.get("content") or ""),
                        "section": str(chunk.get("section") or ""),
                        "page": chunk.get("page"),
                        "char_start": int(chunk.get("char_start") or 0),
                        "char_end": int(chunk.get("char_end") or 0),
                        "char_count": int(
                            chunk.get("char_count")
                            or len(str(chunk.get("content") or ""))
                        ),
                        "token_estimate": int(chunk.get("token_estimate") or 0),
                        "embedding": copy.deepcopy(chunk.get("embedding") or []),
                        "indexed": bool(chunk.get("indexed")),
                        "metadata": copy.deepcopy(chunk.get("metadata") or {}),
                    }
                )
            updated = dict(existing)
            updated.update(
                {
                    "title": str(document.get("title") or existing.get("title") or ""),
                    "status": str(document.get("status") or existing.get("status") or ""),
                    "error": str(document.get("error") or ""),
                    "size_bytes": int(
                        document.get("size_bytes") or existing.get("size_bytes") or 0
                    ),
                    "checksum": str(
                        document.get("checksum") or existing.get("checksum") or ""
                    ),
                    "text": str(document.get("text") or ""),
                    "metadata": copy.deepcopy(document.get("metadata") or {}),
                    "chunk_strategy": str(
                        document.get("chunk_strategy")
                        or existing.get("chunk_strategy")
                        or DEFAULT_CHUNK_STRATEGY
                    ),
                    "chunk_size": int(
                        document.get("chunk_size") or existing.get("chunk_size") or DEFAULT_CHUNK_SIZE
                    ),
                    "chunk_overlap": int(
                        document.get("chunk_overlap")
                        or existing.get("chunk_overlap")
                        or DEFAULT_CHUNK_OVERLAP
                    ),
                    "chunk_count": int(document.get("chunk_count") or len(stored_chunks)),
                    "embedding_model": str(document.get("embedding_model") or ""),
                    "embedding_dimensions": int(
                        document.get("embedding_dimensions") or 0
                    ),
                    "indexed": bool(document.get("indexed")),
                    "version": int(existing.get("version") or 1) + 1,
                    "pipeline": copy.deepcopy(document.get("pipeline") or []),
                    "updated_at": timestamp,
                    "chunks": stored_chunks,
                }
            )
            self._documents[str(document_id)] = updated
            self._chunks[str(document_id)] = stored_chunks
        return self.get_document(access, str(document_id), include_chunks=True)

    def delete_document(
        self, access: RetrievalAccess, document_id: str
    ) -> bool:
        access = ensure_retrieval_access(access)
        with self._lock:
            document = self._documents.get(str(document_id))
            if (
                document is None
                or document.get("access_fingerprint") != access.fingerprint()
            ):
                return False
            self._documents.pop(str(document_id), None)
            self._chunks.pop(str(document_id), None)
            for dataset_id, document_ids in list(self._dataset_documents.items()):
                if str(document_id) in document_ids:
                    self._dataset_documents[dataset_id] = [
                        item for item in document_ids if item != str(document_id)
                    ]
        return True

    def chunks_for_documents(
        self, access: RetrievalAccess, document_ids: Sequence[str]
    ) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        chunks: List[Dict[str, Any]] = []
        for document_id in document_ids:
            document = self.get_document(access, document_id)
            if document is None:
                raise PlaygroundNotFoundError("Selected document was not found.")
            for chunk in self._chunks_for(access, str(document_id)):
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
        dataset: Mapping[str, Any],
        items: Optional[Sequence[Mapping[str, Any]]] = None,
        document_ids: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "id": str(dataset["id"]),
            "name": str(dataset["name"]),
            "description": str(dataset.get("description") or ""),
            "kind": str(dataset.get("kind") or "qa"),
            "version": int(dataset.get("version") or 1),
            "created_at": str(dataset.get("created_at") or ""),
            "updated_at": str(dataset.get("updated_at") or ""),
        }
        if items is not None:
            payload["items"] = [copy.deepcopy(dict(item)) for item in items]
            payload["item_count"] = len(payload["items"])
        if document_ids is not None:
            payload["document_ids"] = list(document_ids)
        return payload

    def _dataset_items(
        self, access: RetrievalAccess, dataset_id: str
    ) -> List[Dict[str, Any]]:
        dataset = self._datasets.get(str(dataset_id))
        if dataset is None or dataset.get("access_fingerprint") != access.fingerprint():
            return []
        return copy.deepcopy(self._dataset_items_map.get(str(dataset_id), []))

    def _dataset_document_ids(
        self, access: RetrievalAccess, dataset_id: str
    ) -> List[str]:
        dataset = self._datasets.get(str(dataset_id))
        if dataset is None or dataset.get("access_fingerprint") != access.fingerprint():
            return []
        return list(self._dataset_documents.get(str(dataset_id), []))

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
        for document_id in document_ids:
            if self.get_document(access, document_id) is None:
                raise PlaygroundNotFoundError("Selected document was not found.")
        timestamp = now_iso()
        dataset_id = f"pg_ds_{uuid.uuid4().hex}"
        stored_items = []
        for index, item in enumerate(items, start=1):
            metadata = dict(item.get("metadata") or {})
            if item.get("expected_terms"):
                metadata["expected_terms"] = list(item["expected_terms"])
            if item.get("document_id"):
                metadata["document_id"] = str(item["document_id"])
            stored_items.append(
                {
                    "id": f"pg_dsitem_{uuid.uuid4().hex}",
                    "dataset_id": dataset_id,
                    "ordinal": index,
                    "input": str(item.get("input") or ""),
                    "expected": str(item.get("expected") or ""),
                    "context": str(item.get("context") or ""),
                    "metadata": metadata,
                }
            )
        with self._lock:
            self._datasets[dataset_id] = {
                "id": dataset_id,
                "access_fingerprint": access.fingerprint(),
                "name": name,
                "description": description,
                "kind": kind,
                "version": 1,
                "created_at": timestamp,
                "updated_at": timestamp,
            }
            self._dataset_items_map[dataset_id] = stored_items
            self._dataset_documents[dataset_id] = [str(item) for item in document_ids]
        return self.get_dataset(access, dataset_id) or {}

    def get_dataset(
        self, access: RetrievalAccess, dataset_id: str
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        with self._lock:
            dataset = self._datasets.get(str(dataset_id))
            if (
                dataset is None
                or dataset.get("access_fingerprint") != access.fingerprint()
            ):
                return None
            return self._dataset_public(
                dataset,
                self._dataset_items(access, str(dataset_id)),
                self._dataset_document_ids(access, str(dataset_id)),
            )

    def list_datasets(self, access: RetrievalAccess) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        with self._lock:
            datasets = [
                dataset
                for dataset in self._datasets.values()
                if dataset.get("access_fingerprint") == fingerprint
            ]
        datasets.sort(
            key=lambda item: (str(item.get("updated_at") or ""), str(item.get("id") or "")),
            reverse=True,
        )
        return [
            self._dataset_public(
                item,
                self._dataset_items(access, str(item["id"])),
                self._dataset_document_ids(access, str(item["id"])),
            )
            for item in datasets
        ]

    def dataset_count(self, access: RetrievalAccess) -> int:
        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        return sum(
            1
            for dataset in self._datasets.values()
            if dataset.get("access_fingerprint") == fingerprint
        )

    def document_count(self, access: RetrievalAccess) -> int:
        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        return sum(
            1
            for document in self._documents.values()
            if document.get("access_fingerprint") == fingerprint
        )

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
        with self._lock:
            existing = self._dataset_documents.setdefault(str(dataset_id), [])
            for document_id in document_ids:
                if str(document_id) not in existing:
                    existing.append(str(document_id))
        return self.get_dataset(access, dataset_id)

    def delete_dataset(self, access: RetrievalAccess, dataset_id: str) -> bool:
        access = ensure_retrieval_access(access)
        with self._lock:
            dataset = self._datasets.get(str(dataset_id))
            if (
                dataset is None
                or dataset.get("access_fingerprint") != access.fingerprint()
            ):
                return False
            self._datasets.pop(str(dataset_id), None)
            self._dataset_items_map.pop(str(dataset_id), None)
            self._dataset_documents.pop(str(dataset_id), None)
        return True

    def delete_all_for_access(self, access: RetrievalAccess) -> Dict[str, int]:
        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        with self._lock:
            doc_ids = [
                doc_id
                for doc_id, document in self._documents.items()
                if document.get("access_fingerprint") == fingerprint
            ]
            dataset_ids = [
                ds_id
                for ds_id, dataset in self._datasets.items()
                if dataset.get("access_fingerprint") == fingerprint
            ]
            chunks_removed = sum(
                len(self._chunks.pop(doc_id, [])) for doc_id in doc_ids
            )
            for doc_id in doc_ids:
                self._documents.pop(doc_id, None)
            for ds_id in dataset_ids:
                self._datasets.pop(ds_id, None)
                self._dataset_items_map.pop(ds_id, None)
                self._dataset_documents.pop(ds_id, None)
            return {
                "documents": len(doc_ids),
                "chunks": chunks_removed,
                "datasets": len(dataset_ids),
            }

    def snapshot_counts(self) -> Dict[str, int]:
        with self._lock:
            return {
                "documents": len(self._documents),
                "chunks": sum(len(items) for items in self._chunks.values()),
                "datasets": len(self._datasets),
            }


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

    def clear_documents(self, access: RetrievalAccess) -> Dict[str, Any]:
        """Remove every document, chunk, and dataset in this module scope."""

        access = ensure_retrieval_access(access)
        removed = self.store.delete_all_for_access(access)
        return {"cleared": True, "removed": removed, "module_scoped": True}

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




class SessionDocumentRegistry:
    """One independent in-memory document collection per session + module."""

    def __init__(self, *, ttl_seconds: int = 3600, max_scopes: int = 256) -> None:
        self.ttl_seconds = int(ttl_seconds)
        self.max_scopes = int(max_scopes)
        self._lock = threading.RLock()
        self._scopes: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self._sequence = 0

    def _prune_locked(self, now: float) -> None:
        expired = [
            key
            for key, entry in self._scopes.items()
            if now - float(entry.get("last_used") or 0.0) > self.ttl_seconds
        ]
        for key in expired:
            self._scopes.pop(key, None)
        while len(self._scopes) > self.max_scopes:
            oldest = min(
                self._scopes.items(),
                key=lambda item: float(item[1].get("last_used") or 0.0),
            )[0]
            self._scopes.pop(oldest, None)

    def for_scope(
        self,
        access: RetrievalAccess,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> DocumentService:
        access = ensure_retrieval_access(access)
        key = (
            access.fingerprint(),
            str(session_id or "default").strip()[:128] or "default",
            str(module_id or "default").strip()[:80] or "default",
        )
        now = time.time()
        with self._lock:
            self._prune_locked(now)
            entry = self._scopes.get(key)
            if entry is None:
                service = DocumentService(DocumentStore())
                entry = {"service": service, "created_at": now}
                self._scopes[key] = entry
            entry["last_used"] = now
            return entry["service"]

    def clear_module(
        self,
        access: RetrievalAccess,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> int:
        access = ensure_retrieval_access(access)
        key = (
            access.fingerprint(),
            str(session_id or "default").strip()[:128] or "default",
            str(module_id or "default").strip()[:80] or "default",
        )
        with self._lock:
            entry = self._scopes.get(key)
            if entry is None:
                return 0
            removed = entry["service"].store.delete_all_for_access(access)
            if entry["service"].store.snapshot_counts()["documents"] == 0 and entry["service"].store.snapshot_counts()["datasets"] == 0:
                self._scopes.pop(key, None)
            return int(removed.get("documents") or 0)

    def clear_session(
        self, access: RetrievalAccess, *, session_id: str = ""
    ) -> int:
        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        session = str(session_id or "default").strip()[:128] or "default"
        with self._lock:
            keys = [
                key
                for key in self._scopes
                if key[0] == fingerprint and key[1] == session
            ]
            removed = 0
            for key in keys:
                entry = self._scopes.pop(key, None)
                if entry is not None:
                    removed += int(entry["service"].store.snapshot_counts()["documents"])
            return removed

    def counts(
        self,
        access: RetrievalAccess,
        *,
        session_id: str | None = None,
    ) -> Dict[str, int]:
        access = ensure_retrieval_access(access)
        fingerprint = access.fingerprint()
        totals = {"documents": 0, "chunks": 0, "datasets": 0}
        with self._lock:
            self._prune_locked(time.time())
            for key, entry in self._scopes.items():
                if key[0] != fingerprint:
                    continue
                if session_id is not None and key[1] != (str(session_id or "default").strip()[:128] or "default"):
                    continue
                snapshot = entry["service"].store.snapshot_counts()
                for name in totals:
                    totals[name] += int(snapshot.get(name) or 0)
        return totals

    def clear_all(self) -> None:
        with self._lock:
            self._scopes.clear()

    def scope_count(self) -> int:
        with self._lock:
            self._prune_locked(time.time())
            return len(self._scopes)


def purge_persisted_document_storage(
    db_path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Drop legacy persistent NEXUS Studio document tables from SQLite."""

    path = Path(db_path) if db_path is not None else get_db_path()
    report: Dict[str, Any] = {
        "database": str(path),
        "tables_dropped": [],
        "rows_removed": 0,
    }
    if not path.exists():
        return report
    conn = sqlite3.connect(path)
    try:
        existing = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        for table in LEGACY_DOCUMENT_TABLES:
            if table not in existing:
                continue
            try:
                report["rows_removed"] += int(
                    conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                )
            except Exception:
                pass
            conn.execute(f'DROP TABLE IF EXISTS "{table}"')
            report["tables_dropped"].append(table)
        conn.commit()
    finally:
        conn.close()
    if report["tables_dropped"]:
        try:
            conn = sqlite3.connect(path)
            conn.execute("VACUUM")
            conn.close()
        except Exception:
            pass
    return report


_DEFAULT_REGISTRY = SessionDocumentRegistry()
_EPHEMERAL_LOCK = threading.Lock()
_EPHEMERAL_SERVICE: Optional[DocumentService] = None


def default_document_service() -> DocumentService:
    """Process-local in-memory service for direct module calls."""

    global _EPHEMERAL_SERVICE
    with _EPHEMERAL_LOCK:
        if _EPHEMERAL_SERVICE is None:
            _EPHEMERAL_SERVICE = DocumentService(DocumentStore())
        return _EPHEMERAL_SERVICE


def ensure_document_service(documents: Any) -> DocumentService:
    return documents if documents is not None else default_document_service()
