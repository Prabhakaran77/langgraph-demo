"""PostgreSQL + pgvector storage, ingestion, and similarity search."""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.types.json import Jsonb

from .access import (
    AccessContextError,
    DocumentAccess,
    RetrievalAccess,
    RetrievalAuthorizationError,
    RetrievalSchemaError,
    RetrievalValidationError,
    authorize_document,
    ensure_k,
    ensure_retrieval_access,
)
from .embeddings import EmbeddingError, EmbeddingProvider, validate_embedding_vector
from .migrations import apply_migrations, schema_status, validate_schema_name
from .models import Chunk, DocumentSpec, LoadedDocument, RetrievalHit


class StoreError(RuntimeError):
    """Raised when the M4 vector store cannot complete an operation."""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _as_floats(value: Any) -> List[float]:
    """Convert pgvector/numpy/list values into plain floats for the protocol."""

    if hasattr(value, "to_list"):
        value = value.to_list()
    return [float(item) for item in value]


def _vector_norm(value: Sequence[float]) -> float:
    return round(sum(float(item) * float(item) for item in value) ** 0.5, 6)


def _version_row_id(spec: DocumentSpec, strategy: str, model: str, dim: int) -> str:
    return f"{spec.id}@{spec.version}::{strategy}::{model}::{dim}"


class PgVectorStore:
    """Small psycopg/pgvector repository.

    Connections are opened per operation. This keeps startup lazy and makes the
    offline default (FAISS) independent of Docker. A pool can replace this
    internal detail without changing the retriever contract.
    """

    def __init__(
        self,
        database_url: str,
        *,
        schema: str = "nexus",
        dimension: int = 1536,
    ):
        if not database_url:
            raise StoreError("DATABASE_URL is required for pgvector")
        self.database_url = database_url
        self.schema = validate_schema_name(schema)
        self.dimension = int(dimension)
        if self.dimension <= 0:
            raise StoreError("dimension must be positive")

    def _connect(self) -> psycopg.Connection:
        try:
            conn = psycopg.connect(self.database_url, connect_timeout=5)
        except Exception as exc:
            raise StoreError(
                f"could not connect to PostgreSQL: {type(exc).__name__}"
            ) from exc
        with conn.cursor() as cursor:
            cursor.execute(
                sql.SQL("SET search_path TO {}, public").format(
                    sql.Identifier(self.schema)
                )
            )
        try:
            register_vector(conn)
        except psycopg.ProgrammingError:
            # The vector extension is created by the first migration. Until
            # then, this connection can still run the migration itself.
            conn.rollback()
            with conn.cursor() as cursor:
                cursor.execute(
                    sql.SQL("SET search_path TO {}, public").format(
                        sql.Identifier(self.schema)
                    )
                )
        return conn

    def migrate(self) -> List[str]:
        with self._connect() as conn:
            return apply_migrations(
                conn, schema=self.schema, dimension=self.dimension
            )

    def status(self) -> Dict[str, Any]:
        try:
            with self._connect() as conn:
                status = schema_status(conn, schema=self.schema)
                with conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
                    )
                    row = cursor.fetchone()
                status["pgvector_version"] = row[0] if row else None
                return status
        except Exception as exc:
            return {
                "schema": self.schema,
                "initialized": False,
                "error": type(exc).__name__,
            }

    def health(self) -> Dict[str, Any]:
        info = self.status()
        if not info.get("initialized"):
            return {**info, "ok": False}
        try:
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT count(*) FROM documents"
                    )
                    documents = cursor.fetchone()[0]
                    cursor.execute("SELECT count(*) FROM chunks")
                    chunks = cursor.fetchone()[0]
            return {
                **info,
                "ok": True,
                "documents": documents,
                "chunks": chunks,
            }
        except Exception as exc:
            return {**info, "ok": False, "error": type(exc).__name__}

    def stats(self) -> Dict[str, Any]:
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM documents")
                documents = cursor.fetchone()[0]
                cursor.execute("SELECT count(*) FROM chunks")
                chunks = cursor.fetchone()[0]
                cursor.execute(
                    "SELECT status, count(*) FROM document_versions "
                    "GROUP BY status ORDER BY status"
                )
                versions = dict(cursor.fetchall())
                cursor.execute(
                    "SELECT chunking_strategy, embedding_dim, count(*) "
                    "FROM document_versions GROUP BY 1, 2 ORDER BY 1, 2"
                )
                strategies = [
                    {
                        "strategy": row[0],
                        "embedding_dim": row[1],
                        "versions": row[2],
                    }
                    for row in cursor.fetchall()
                ]
        return {
            "schema": self.schema,
            "documents": documents,
            "chunks": chunks,
            "versions_by_status": versions,
            "strategies": strategies,
        }

    def start_ingestion_run(
        self,
        *,
        run_id: str,
        strategy: str,
        model: str,
        dimension: int,
        git_commit: str = "",
    ) -> None:
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO ingestion_runs "
                    "(id, started_at, status, chunking_strategy, embedding_model, "
                    "embedding_dim, git_commit) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        run_id,
                        datetime.now(timezone.utc),
                        "running",
                        strategy,
                        model,
                        dimension,
                        git_commit,
                    ),
                )

    def finish_ingestion_run(
        self,
        run_id: str,
        *,
        status: str,
        document_count: int,
        chunk_count: int,
        embedding_tokens: int,
        errors: Sequence[dict],
    ) -> None:
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "UPDATE ingestion_runs SET finished_at = %s, status = %s, "
                    "document_count = %s, chunk_count = %s, "
                    "embedding_tokens = %s, errors = %s WHERE id = %s",
                    (
                        datetime.now(timezone.utc),
                        status,
                        document_count,
                        chunk_count,
                        embedding_tokens,
                        Jsonb(list(errors)),
                        run_id,
                    ),
                )

    def cached_embeddings(
        self,
        texts: Sequence[str],
        provider: EmbeddingProvider,
        *,
        batch_size: int = 64,
    ) -> List[List[float]]:
        if not texts:
            return []
        hashes = [_sha256(text) for text in texts]
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT content_hash, embedding FROM embedding_cache "
                    "WHERE model = %s AND dimensions = %s AND task = '' "
                    "AND content_hash = ANY(%s)",
                    (provider.model, provider.dimensions, hashes),
                )
                cached = {
                    row[0]: _as_floats(row[1])
                    for row in cursor.fetchall()
                }
        missing = [
            (index, text)
            for index, (text, digest) in enumerate(zip(texts, hashes))
            if digest not in cached
        ]
        if missing:
            vectors: List[List[float]] = []
            for start in range(0, len(missing), batch_size):
                batch = missing[start : start + batch_size]
                vectors.extend(
                    provider.embed_documents([text for _, text in batch])
                )
            if len(vectors) != len(missing):
                raise StoreError("embedding provider returned a mismatched batch")
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    for (index, text), vector in zip(missing, vectors):
                        if len(vector) != self.dimension:
                            raise StoreError(
                                f"embedding dimension {len(vector)} does not "
                                f"match schema dimension {self.dimension}"
                            )
                        digest = hashes[index]
                        cached[digest] = [float(value) for value in vector]
                        cursor.execute(
                            "INSERT INTO embedding_cache "
                            "(content_hash, model, dimensions, task, embedding) "
                            "VALUES (%s, %s, %s, '', %s) "
                            "ON CONFLICT (content_hash, model, dimensions, task) "
                            "DO NOTHING",
                            (
                                digest,
                                provider.model,
                                provider.dimensions,
                                Vector(vector),
                            ),
                        )
        return [cached[digest] for digest in hashes]

    def upsert_document(
        self,
        document: LoadedDocument,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Sequence[float]],
        *,
        strategy: str,
        model: str,
        dimension: int,
        corpus_version: str = "",
    ) -> Dict[str, Any]:
        if len(chunks) != len(embeddings):
            raise StoreError("chunk and embedding counts do not match")
        if dimension != self.dimension:
            raise StoreError(
                f"embedding dimension {dimension} does not match "
                f"schema dimension {self.dimension}"
            )
        spec = document.spec
        version_id = _version_row_id(spec, strategy, model, dimension)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO documents "
                    "(id, tenant_id, source, title, owner, acl_tags, metadata) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (id) DO UPDATE SET tenant_id = EXCLUDED.tenant_id, "
                    "source = EXCLUDED.source, title = EXCLUDED.title, "
                    "owner = EXCLUDED.owner, acl_tags = EXCLUDED.acl_tags, "
                    "metadata = EXCLUDED.metadata, updated_at = now()",
                    (
                        spec.id,
                        spec.tenant_id,
                        spec.source,
                        spec.title,
                        spec.owner,
                        list(spec.acl_tags),
                        Jsonb(
                            {
                                "tags": list(spec.tags),
                                "synthetic": spec.synthetic,
                                "language": spec.language,
                                "corpus_version": corpus_version,
                            }
                        ),
                    ),
                )
                cursor.execute(
                    "SELECT checksum, status FROM document_versions "
                    "WHERE document_id = %s AND version = %s "
                    "AND chunking_strategy = %s AND embedding_model = %s "
                    "AND embedding_dim = %s",
                    (spec.id, spec.version, strategy, model, dimension),
                )
                existing = cursor.fetchone()
                if existing is not None:
                    existing_checksum, existing_status = existing
                    if existing_checksum != spec.checksum:
                        raise StoreError(
                            f"{spec.id}@{spec.version} already exists with a "
                            "different checksum; bump the manifest version"
                        )
                    return {
                        "status": "unchanged",
                        "document_id": spec.id,
                        "version": spec.version,
                        "version_status": existing_status,
                        "chunks": 0,
                    }
                cursor.execute(
                    "UPDATE document_versions SET status = 'superseded' "
                    "WHERE document_id = %s AND chunking_strategy = %s "
                    "AND embedding_model = %s AND embedding_dim = %s "
                    "AND status = 'active'",
                    (spec.id, strategy, model, dimension),
                )
                cursor.execute(
                    "INSERT INTO document_versions "
                    "(id, document_id, version, checksum, source_type, "
                    "chunking_strategy, embedding_model, embedding_dim, status, "
                    "metadata) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, "
                    "'active', %s)",
                    (
                        version_id,
                        spec.id,
                        spec.version,
                        spec.checksum,
                        spec.source_type,
                        strategy,
                        model,
                        dimension,
                        Jsonb(
                            {
                                "tags": list(spec.tags),
                                "synthetic": spec.synthetic,
                                "language": spec.language,
                                "corpus_version": corpus_version,
                            }
                        ),
                    ),
                )
                rows = []
                for chunk, embedding in zip(chunks, embeddings):
                    if len(embedding) != dimension:
                        raise StoreError(
                            f"chunk {chunk.chunk_id} has dimension "
                            f"{len(embedding)}; expected {dimension}"
                        )
                    rows.append(
                        (
                            chunk.chunk_id,
                            version_id,
                            chunk.ordinal,
                            chunk.content,
                            chunk.token_estimate,
                            chunk.page,
                            chunk.section,
                            Jsonb(chunk.metadata),
                            Vector(list(embedding)),
                        )
                    )
                cursor.executemany(
                    "INSERT INTO chunks "
                    "(id, document_version_id, ordinal, content, token_estimate, "
                    "page, section, metadata, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    rows,
                )
        return {
            "status": "inserted",
            "document_id": spec.id,
            "version": spec.version,
            "version_id": version_id,
            "chunks": len(chunks),
        }

    # -- persistent RAG Studio upload vectors ------------------------------
    @staticmethod
    def _upload_vector_public(row: Sequence[Any]) -> Dict[str, Any]:
        (
            chunk_id,
            upload_id,
            document_id,
            document_name,
            ordinal,
            content,
            page,
            section,
            model,
            provider,
            provider_label,
            dimensions,
            owner_id,
            session_id,
            metadata,
            created_at,
            raw_embedding,
        ) = row
        values = _as_floats(raw_embedding)
        metadata = dict(metadata or {})
        model_id = f"{provider}:{model}" if provider else str(model)
        return {
            "chunk_id": str(chunk_id),
            "upload_id": str(upload_id),
            "document_id": str(document_id),
            "filename": str(document_name),
            "ordinal": int(ordinal),
            "page": page,
            "section": str(section or ""),
            "content": str(content),
            "content_preview": str(content)[:240],
            "content_truncated": len(str(content)) > 240,
            "char_count": len(str(content)),
            "dimensions": int(dimensions),
            "vector_preview": [round(value, 6) for value in values[:12]],
            "vector_values": values,
            "vector_norm": _vector_norm(values),
            "normalized": abs(_vector_norm(values) - 1.0) <= 1e-3,
            "provider": str(provider or ""),
            "provider_label": str(provider_label or ""),
            "model": str(model),
            "model_id": model_id,
            "owner_id": str(owner_id or ""),
            "session_id": str(session_id or ""),
            "created_at": (
                created_at.isoformat()
                if hasattr(created_at, "isoformat")
                else str(created_at or "")
            ),
            "metadata": metadata,
            "provenance": {
                "storage_backend": "pgvector",
                "persistent": True,
                "upload_id": str(upload_id),
                "document_id": str(document_id),
                "chunk_id": str(chunk_id),
                "embedding_model": str(model),
                "embedding_dimensions": int(dimensions),
                "owner_id": str(owner_id or ""),
                "session_id": str(session_id or ""),
                **{
                    key: metadata[key]
                    for key in (
                        "source_filename",
                        "page",
                        "section",
                        "created_at",
                    )
                    if key in metadata
                },
            },
        }

    @staticmethod
    def _group_upload_documents(
        records: Sequence[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        groups: Dict[str, Dict[str, Any]] = {}
        for record in records:
            key = str(record.get("upload_id") or record.get("document_id") or "")
            if not key:
                continue
            group = groups.setdefault(
                key,
                {
                    "document_id": str(record.get("document_id") or ""),
                    "upload_id": key,
                    "filename": str(record.get("filename") or ""),
                    "title": str(record.get("filename") or ""),
                    "chunk_count": 0,
                    "vector_count": 0,
                    "embedding": {},
                    "workflow_embedding": {},
                    "vectors": [],
                    "storage_backend": "pgvector",
                    "persistent": True,
                },
            )
            group["vectors"].append(record)
        results: List[Dict[str, Any]] = []
        for group in groups.values():
            vectors = group["vectors"]
            chunk_ids = {item.get("chunk_id") for item in vectors}
            dimensions = sorted(
                {
                    int(item.get("dimensions") or 0)
                    for item in vectors
                    if int(item.get("dimensions") or 0) > 0
                }
            )
            models = sorted(
                {str(item.get("model") or "") for item in vectors if item.get("model")}
            )
            providers = sorted(
                {
                    str(item.get("provider") or "")
                    for item in vectors
                    if item.get("provider")
                }
            )
            group["chunk_count"] = len(chunk_ids)
            group["vector_count"] = len(vectors)
            group["embedding"] = {
                "status": "persisted",
                "provider": providers[0] if providers else "",
                "model": models[0] if models else "",
                "dimensions": dimensions[0] if dimensions else None,
                "vector_count": len(vectors),
                "backend": "pgvector",
            }
            group["workflow_embedding"] = {
                "provider": providers[0] if providers else "",
                "provider_label": str(vectors[0].get("provider_label") or ""),
                "model": models[0] if models else "",
                "model_id": str(vectors[0].get("model_id") or ""),
                "dimensions": dimensions[0] if dimensions else None,
                "vector_count": len(vectors),
                "storage_backend": "pgvector",
                "persistent": True,
                "note": (
                    "Persisted in PostgreSQL + pgvector for this access scope; "
                    "not part of the shared FAISS corpus index."
                ),
            }
            results.append(group)
        results.sort(
            key=lambda item: str(
                (item["vectors"][0].get("created_at") if item["vectors"] else "") or ""
            ),
            reverse=True,
        )
        return results

    def upsert_upload_vectors(
        self,
        access: RetrievalAccess,
        *,
        upload_id: str,
        document_id: str,
        document_name: str,
        session_id: str = "",
        model: str,
        provider: str = "",
        provider_label: str = "",
        embeddings: Sequence[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Persist one upload's chunk vectors, replacing obsolete records."""

        access = ensure_retrieval_access(access)
        upload_key = str(upload_id or "").strip()
        document_key = str(document_id or "").strip()
        model_name = str(model or "").strip()
        if not upload_key or not document_key or not model_name:
            raise StoreError("upload_id, document_id and model are required")
        records = list(embeddings)
        if not records:
            raise StoreError("at least one embedding record is required")
        rows: List[tuple[Any, ...]] = []
        chunk_ids: List[str] = []
        for index, record in enumerate(records):
            chunk_id = str(record.get("chunk_id") or "").strip()
            content = str(record.get("content") or "")
            if not chunk_id:
                raise StoreError("every embedding record needs a chunk_id")
            vector = record.get("vector", record.get("vector_values"))
            try:
                validated = validate_embedding_vector(
                    vector,
                    provider="embedding provider",
                    expected_dimensions=self.dimension,
                )
            except EmbeddingError as exc:
                raise StoreError(str(exc)) from exc
            metadata = dict(record.get("metadata") or {})
            metadata.update(
                {
                    "document_id": document_key,
                    "chunk_id": chunk_id,
                    "upload_id": upload_key,
                    "session_id": str(session_id or ""),
                    "owner_id": access.principal_id,
                    "embedding_model": model_name,
                    "embedding_provider": str(provider or ""),
                    "embedding_dimensions": self.dimension,
                    "source_filename": str(document_name or ""),
                    "page": record.get("page"),
                    "section": str(record.get("section") or ""),
                }
            )
            chunk_ids.append(chunk_id)
            rows.append(
                (
                    f"{upload_key}:{chunk_id}",
                    upload_key,
                    document_key,
                    str(document_name or ""),
                    chunk_id,
                    int(record.get("ordinal") or index + 1),
                    content,
                    record.get("page"),
                    str(record.get("section") or ""),
                    model_name,
                    str(provider or ""),
                    str(provider_label or ""),
                    self.dimension,
                    access.principal_id,
                    access.tenant_id,
                    list(access.acl_tags),
                    access.fingerprint(),
                    str(session_id or ""),
                    Jsonb(metadata),
                    Vector(validated),
                )
            )

        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT access_fingerprint FROM upload_vectors "
                    "WHERE upload_id = %s LIMIT 1",
                    (upload_key,),
                )
                owner = cursor.fetchone()
                if owner is not None and owner[0] != access.fingerprint():
                    raise StoreError(
                        "this upload belongs to a different access scope"
                    )
                cursor.execute(
                    "SELECT embedding_model, embedding_dim, count(*) "
                    "FROM upload_vectors WHERE upload_id = %s "
                    "AND access_fingerprint = %s GROUP BY 1, 2",
                    (upload_key, access.fingerprint()),
                )
                existing = cursor.fetchall()
                if any(int(row[1]) != self.dimension for row in existing):
                    raise StoreError(
                        "stored upload vectors use a different dimension "
                        f"than the configured schema ({self.dimension})"
                    )
                replaced = any(str(row[0]) != model_name for row in existing)
                if replaced:
                    cursor.execute(
                        "DELETE FROM upload_vectors WHERE upload_id = %s "
                        "AND access_fingerprint = %s",
                        (upload_key, access.fingerprint()),
                    )
                    deleted = sum(int(row[2]) for row in existing)
                else:
                    cursor.execute(
                        "DELETE FROM upload_vectors WHERE upload_id = %s "
                        "AND access_fingerprint = %s "
                        "AND NOT (chunk_id = ANY(%s))",
                        (upload_key, access.fingerprint(), chunk_ids),
                    )
                    deleted = int(cursor.rowcount or 0)
                cursor.executemany(
                    "INSERT INTO upload_vectors "
                    "(id, upload_id, document_id, document_name, chunk_id, "
                    "chunk_ordinal, content, page, section, embedding_model, "
                    "embedding_provider, embedding_provider_label, "
                    "embedding_dim, owner_id, tenant_id, acl_tags, "
                    "access_fingerprint, session_id, metadata, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                    "%s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (upload_id, chunk_id) DO UPDATE SET "
                    "document_id = EXCLUDED.document_id, "
                    "document_name = EXCLUDED.document_name, "
                    "chunk_ordinal = EXCLUDED.chunk_ordinal, "
                    "content = EXCLUDED.content, page = EXCLUDED.page, "
                    "section = EXCLUDED.section, "
                    "embedding_model = EXCLUDED.embedding_model, "
                    "embedding_provider = EXCLUDED.embedding_provider, "
                    "embedding_provider_label = EXCLUDED.embedding_provider_label, "
                    "embedding_dim = EXCLUDED.embedding_dim, "
                    "owner_id = EXCLUDED.owner_id, tenant_id = EXCLUDED.tenant_id, "
                    "acl_tags = EXCLUDED.acl_tags, "
                    "access_fingerprint = EXCLUDED.access_fingerprint, "
                    "session_id = EXCLUDED.session_id, "
                    "metadata = EXCLUDED.metadata, embedding = EXCLUDED.embedding, "
                    "updated_at = now()",
                    rows,
                )
                cursor.execute(
                    "SELECT count(*) FROM upload_vectors WHERE upload_id = %s "
                    "AND access_fingerprint = %s",
                    (upload_key, access.fingerprint()),
                )
                stored_total = int(cursor.fetchone()[0])
        return {
            "persistent": True,
            "backend": "pgvector",
            "table": "upload_vectors",
            "upload_id": upload_key,
            "document_id": document_key,
            "model": model_name,
            "dimensions": self.dimension,
            "requested": len(rows),
            "stored_total": stored_total,
            "deleted_obsolete": deleted,
            "replaced_incompatible": replaced,
        }

    def list_upload_vectors(
        self,
        access: RetrievalAccess,
        *,
        document_id: Optional[str] = None,
        upload_id: Optional[str] = None,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        clauses = [
            "access_fingerprint = %s",
            "tenant_id = %s",
            "acl_tags && %s",
        ]
        params: List[Any] = [
            access.fingerprint(),
            access.tenant_id,
            list(access.acl_tags),
        ]
        if document_id:
            clauses.append("document_id = %s")
            params.append(str(document_id))
        if upload_id:
            clauses.append("upload_id = %s")
            params.append(str(upload_id))
        params.append(max(1, min(5000, int(limit))))
        query = (
            "SELECT chunk_id, upload_id, document_id, document_name, "
            "chunk_ordinal, content, page, section, embedding_model, "
            "embedding_provider, embedding_provider_label, embedding_dim, "
            "owner_id, session_id, metadata, created_at, embedding "
            "FROM upload_vectors WHERE "
            + " AND ".join(clauses)
            + " ORDER BY upload_id, chunk_ordinal LIMIT %s"
        )
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(query, params)
                rows = cursor.fetchall()
        return [self._upload_vector_public(row) for row in rows]

    def list_upload_documents(
        self, access: RetrievalAccess, *, limit: int = 1000
    ) -> List[Dict[str, Any]]:
        return self._group_upload_documents(
            self.list_upload_vectors(access, limit=limit)
        )

    def get_upload_document(
        self, access: RetrievalAccess, document_id: str
    ) -> Optional[Dict[str, Any]]:
        documents = self._group_upload_documents(
            self.list_upload_vectors(access, document_id=document_id)
        )
        return documents[0] if documents else None

    def search_upload_vectors(
        self,
        query_vector: Sequence[float],
        *,
        access: RetrievalAccess,
        k: int = 4,
        model: str,
        dimensions: Optional[int] = None,
        document_id: Optional[str] = None,
    ) -> List[RetrievalHit]:
        access = ensure_retrieval_access(access)
        vector = validate_embedding_vector(
            query_vector,
            provider="query embedding provider",
            expected_dimensions=int(dimensions or self.dimension),
        )
        if len(vector) != self.dimension:
            raise StoreError(
                f"query dimension {len(vector)} does not match "
                f"schema dimension {self.dimension}"
            )
        k = ensure_k(k)
        clauses = [
            "access_fingerprint = %s",
            "tenant_id = %s",
            "acl_tags && %s",
            "embedding_model = %s",
            "embedding_dim = %s",
        ]
        params: List[Any] = [
            Vector(vector),
            access.fingerprint(),
            access.tenant_id,
            list(access.acl_tags),
            str(model),
            self.dimension,
        ]
        if document_id:
            clauses.append("document_id = %s")
            params.append(str(document_id))
        params.extend([Vector(vector), k])
        query = (
            "SELECT chunk_id, content, page, section, metadata, document_id, "
            "document_name, tenant_id, acl_tags, "
            "GREATEST(0.0, LEAST(1.0, 1 - (embedding <=> %s))) AS score "
            "FROM upload_vectors WHERE "
            + " AND ".join(clauses)
            + " ORDER BY embedding <=> %s LIMIT %s"
        )
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(query, params)
                rows = cursor.fetchall()
        hits: List[RetrievalHit] = []
        for rank, row in enumerate(rows, start=1):
            try:
                document_access = DocumentAccess(
                    tenant_id=str(row[7] or ""),
                    acl_tags=tuple(row[8] or ()),
                )
            except AccessContextError as exc:
                raise RetrievalSchemaError(
                    "persistent upload row has malformed document access"
                ) from exc
            decision = authorize_document(document_access, access)
            if not decision.allowed:
                raise RetrievalAuthorizationError(
                    "persistent upload row failed authorization"
                )
            metadata = dict(row[4] or {})
            hits.append(
                RetrievalHit(
                    chunk_id=str(row[0]),
                    content=str(row[1] or ""),
                    page=row[2],
                    section=str(row[3] or ""),
                    metadata=metadata,
                    document_id=str(row[5]),
                    title=str(row[6] or ""),
                    version=str(metadata.get("version") or "upload"),
                    document_access=document_access,
                    score=float(row[9]) if row[9] is not None else None,
                    rank=rank,
                    backend="pgvector-upload",
                )
            )
        return hits

    def delete_upload_vectors(
        self,
        access: RetrievalAccess,
        *,
        upload_id: Optional[str] = None,
        document_id: Optional[str] = None,
    ) -> int:
        access = ensure_retrieval_access(access)
        clauses = [
            "access_fingerprint = %s",
            "tenant_id = %s",
            "acl_tags && %s",
        ]
        params: List[Any] = [
            access.fingerprint(),
            access.tenant_id,
            list(access.acl_tags),
        ]
        if upload_id:
            clauses.append("upload_id = %s")
            params.append(str(upload_id))
        if document_id:
            clauses.append("document_id = %s")
            params.append(str(document_id))
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM upload_vectors WHERE "
                    + " AND ".join(clauses),
                    params,
                )
                return int(cursor.rowcount or 0)

    def search(
        self,
        query_vector: Sequence[float],
        *,
        access: RetrievalAccess,
        k: int = 4,
        strategy: str = "recursive",
        model: str = "gemini-embedding-2",
        dimension: int | None = None,
    ) -> List[RetrievalHit]:
        if len(query_vector) != (dimension or self.dimension):
            raise StoreError(
                f"query dimension {len(query_vector)} does not match "
                f"schema dimension {dimension or self.dimension}"
            )
        try:
            k = ensure_k(k)
        except RetrievalValidationError as exc:
            raise StoreError(str(exc)) from exc
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT c.id, c.content, c.page, c.section, c.metadata, "
                    "d.id, d.title, dv.version, d.tenant_id, d.acl_tags, "
                    "GREATEST(0.0, LEAST(1.0, 1 - (c.embedding <=> %s))) AS score "
                    "FROM chunks c "
                    "JOIN document_versions dv ON dv.id = c.document_version_id "
                    "JOIN documents d ON d.id = dv.document_id "
                    "WHERE dv.status = 'active' "
                    "AND dv.chunking_strategy = %s "
                    "AND dv.embedding_model = %s "
                    "AND dv.embedding_dim = %s "
                    "AND d.tenant_id = %s "
                    "AND d.acl_tags && %s "
                    "ORDER BY c.embedding <=> %s "
                    "LIMIT %s",
                    (
                        Vector(list(query_vector)),
                        strategy,
                        model,
                        dimension or self.dimension,
                        access.tenant_id,
                        list(access.acl_tags),
                        Vector(list(query_vector)),
                        k,
                    ),
                )
                rows = cursor.fetchall()
        hits = []
        for rank, row in enumerate(rows, start=1):
            try:
                document_access = DocumentAccess(
                    tenant_id=str(row[8] or ""),
                    acl_tags=tuple(row[9] or ()),
                )
            except AccessContextError as exc:
                raise RetrievalSchemaError(
                    "retrieval row has malformed document access"
                ) from exc
            decision = authorize_document(document_access, access)
            if not decision.allowed:
                raise RetrievalAuthorizationError(
                    "retrieval row failed authorization"
                )
            hits.append(
                RetrievalHit(
                    chunk_id=row[0],
                    content=row[1],
                    page=row[2],
                    section=row[3] or "",
                    metadata=dict(row[4] or {}),
                    document_id=row[5],
                    title=row[6],
                    version=row[7],
                    document_access=document_access,
                    score=float(row[10]) if row[10] is not None else None,
                    rank=rank,
                    backend="pgvector",
                )
            )
        return hits


def vector_search_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)
