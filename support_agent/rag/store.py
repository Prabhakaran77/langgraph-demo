"""PostgreSQL + pgvector storage, ingestion, and similarity search."""

from __future__ import annotations

import hashlib
import math
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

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


_FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|call|"
    r"do|vacuum|analyze|refresh|reindex|set|reset|show|explain|into|listen|notify|"
    r"commit|rollback)\b",
    re.IGNORECASE,
)
_FORBIDDEN_SQL_TARGETS = re.compile(
    r"(\bnexus\s*\.|\bpublic\s*\.|\bpg_catalog\b|\binformation_schema\b|\bpg_|"
    r"\bdblink\b|\blo_|\bset_config\b|\bquery_to_xml\b)",
    re.IGNORECASE,
)
_FOR_UPDATE = re.compile(
    r"\bfor\s+(update|share|no\s+key\s+update|key\s+share)\b", re.IGNORECASE
)

# Tables the playground may browse. The frontend never decides this list: the
# backend returns only these authorized, access-scoped vector tables.
PLAYGROUND_TABLES: Dict[str, Dict[str, Any]] = {
    "upload_vectors": {
        "type": "table",
        "primary_key": "id",
        "vector_column": "embedding",
        "search_columns": (
            "chunk_id",
            "document_name",
            "content",
            "embedding_model",
        ),
    },
    "vector_experiments": {
        "type": "table",
        "primary_key": "id",
        "vector_column": "embedding",
        "search_columns": (
            "id",
            "label",
            "content",
            "embedding_model",
        ),
    },
}


def validate_readonly_sql(sql_text: str) -> str:
    """Allow one scoped SELECT statement and reject everything else."""

    text = str(sql_text or "").strip()
    if not text:
        raise StoreError("SQL is required.")
    if len(text) > 8000:
        raise StoreError("SQL must be at most 8000 characters.")
    if text.endswith(";"):
        text = text[:-1].strip()
    if ";" in text:
        raise StoreError("Only one SQL statement is allowed.")
    lowered = text.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise StoreError("Only read-only SELECT queries are allowed.")
    validation_text = re.sub(r"--[^\n]*", " ", text)
    validation_text = re.sub(r"/\*.*?\*/", " ", validation_text, flags=re.S)
    match = _FORBIDDEN_SQL.search(validation_text)
    if match:
        raise StoreError(
            f"SQL keyword '{match.group(1).upper()}' is not allowed."
        )
    if _FOR_UPDATE.search(validation_text):
        raise StoreError("Row-locking queries are not allowed.")
    if _FORBIDDEN_SQL_TARGETS.search(validation_text):
        raise StoreError(
            "Only the scoped temporary vector tables are available."
        )
    return text


def _json_cell(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json_cell(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_cell(item) for item in value]
    return str(value)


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

    _METRIC_OPERATORS = {
        "cosine": "<=>",
        "l2": "<->",
        "inner_product": "<#>",
    }

    @staticmethod
    def metric_score(metric: str, distance: Optional[float]) -> Optional[float]:
        if distance is None:
            return None
        value = float(distance)
        if metric == "cosine":
            return round(max(0.0, min(1.0, 1.0 - value)), 6)
        if metric == "l2":
            return round(1.0 / (1.0 + max(0.0, value)), 6)
        return round(-value, 6)

    def search_upload_vectors(
        self,
        query_vector: Sequence[float],
        *,
        access: RetrievalAccess,
        k: int = 4,
        model: str,
        dimensions: Optional[int] = None,
        document_id: Optional[str] = None,
        metric: str = "cosine",
        include_experiments: bool = False,
    ) -> List[RetrievalHit]:
        access = ensure_retrieval_access(access)
        metric_name = str(metric or "cosine").strip().lower()
        if metric_name not in self._METRIC_OPERATORS:
            raise StoreError(
                "metric must be cosine, l2, or inner_product"
            )
        operator = self._METRIC_OPERATORS[metric_name]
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
        pg_vector = Vector(vector)
        rows: List[Tuple[Any, ...]] = []
        with self._connect() as conn:
            with conn.cursor() as cursor:
                clauses = [
                    "access_fingerprint = %s",
                    "tenant_id = %s",
                    "acl_tags && %s",
                    "embedding_model = %s",
                    "embedding_dim = %s",
                ]
                params: List[Any] = [
                    access.fingerprint(),
                    access.tenant_id,
                    list(access.acl_tags),
                    str(model),
                    self.dimension,
                ]
                if document_id:
                    clauses.append("document_id = %s")
                    params.append(str(document_id))
                cursor.execute(
                    "SELECT chunk_id, content, page, section, metadata, "
                    "document_id, document_name, tenant_id, acl_tags, "
                    f"embedding {operator} %s AS distance, 'pgvector-upload' "
                    "FROM upload_vectors WHERE "
                    + " AND ".join(clauses)
                    + " ORDER BY distance LIMIT %s",
                    [pg_vector, *params, max(k * 3, k)],
                )
                rows.extend(cursor.fetchall())
                if include_experiments:
                    exp_clauses = [
                        "access_fingerprint = %s",
                        "tenant_id = %s",
                        "acl_tags && %s",
                        "embedding_model = %s",
                        "embedding_dim = %s",
                    ]
                    exp_params: List[Any] = [
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                        str(model),
                        self.dimension,
                    ]
                    cursor.execute(
                        "SELECT id, content, NULL::integer, ''::text, metadata, "
                        "'experiment'::text, label, tenant_id, acl_tags, "
                        f"embedding {operator} %s AS distance, "
                        "'pgvector-experiment'::text "
                        "FROM vector_experiments WHERE "
                        + " AND ".join(exp_clauses)
                        + " ORDER BY distance LIMIT %s",
                        [pg_vector, *exp_params, max(k * 3, k)],
                    )
                    rows.extend(cursor.fetchall())
        rows.sort(key=lambda row: float(row[9]) if row[9] is not None else 1e9)
        hits: List[RetrievalHit] = []
        for row in rows[:k]:
            try:
                document_access = DocumentAccess(
                    tenant_id=str(row[7] or ""),
                    acl_tags=tuple(row[8] or ()),
                )
            except AccessContextError as exc:
                raise RetrievalSchemaError(
                    "persistent vector row has malformed document access"
                ) from exc
            decision = authorize_document(document_access, access)
            if not decision.allowed:
                raise RetrievalAuthorizationError(
                    "persistent vector row failed authorization"
                )
            metadata = dict(row[4] or {})
            distance = float(row[9]) if row[9] is not None else None
            hits.append(
                RetrievalHit(
                    chunk_id=str(row[0]),
                    content=str(row[1] or ""),
                    page=row[2],
                    section=str(row[3] or ""),
                    metadata={
                        **metadata,
                        "similarity_metric": metric_name,
                        "distance": distance,
                    },
                    document_id=str(row[5]),
                    title=str(row[6] or ""),
                    version=str(metadata.get("version") or "upload"),
                    document_access=document_access,
                    score=self.metric_score(metric_name, distance),
                    rank=len(hits) + 1,
                    backend=str(row[10] or "pgvector-upload"),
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

    # -- playground inspection, comparison, and isolated experiments ------
    def inspect_schema(self, access: RetrievalAccess) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT current_database(), version()")
                database, server_version = cursor.fetchone()
                cursor.execute(
                    "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
                )
                row = cursor.fetchone()
                vector_version = row[0] if row else None
                cursor.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = %s AND table_type = 'BASE TABLE' "
                    "ORDER BY table_name",
                    (self.schema,),
                )
                table_names = [str(item[0]) for item in cursor.fetchall()]
                cursor.execute(
                    "SELECT table_name, column_name, data_type, udt_name, "
                    "is_nullable, column_default "
                    "FROM information_schema.columns WHERE table_schema = %s "
                    "ORDER BY table_name, ordinal_position",
                    (self.schema,),
                )
                columns: Dict[str, List[Dict[str, Any]]] = {}
                for table, name, data_type, udt_name, nullable, default in cursor.fetchall():
                    columns.setdefault(str(table), []).append(
                        {
                            "column": str(name),
                            "data_type": str(data_type),
                            "udt_name": str(udt_name),
                            "nullable": str(nullable) == "YES",
                            "default": default,
                        }
                    )
                cursor.execute(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = %s ORDER BY indexname",
                    (self.schema,),
                )
                indexes = [
                    {"name": str(name), "definition": str(definition)}
                    for name, definition in cursor.fetchall()
                ]
                cursor.execute("SELECT current_setting('hnsw.ef_search', true)")
                hnsw_ef_search = cursor.fetchone()[0]
        return {
            "available": True,
            "backend": "pgvector",
            "schema": self.schema,
            "database": str(database),
            "server_version": str(server_version),
            "pgvector_version": vector_version,
            "configured_vector_dimension": self.dimension,
            "tables": [
                {
                    "name": name,
                    "columns": columns.get(name, []),
                }
                for name in table_names
            ],
            "indexes": indexes,
            "configuration": {
                "schema": self.schema,
                "vector_dimension": self.dimension,
                "hnsw_ef_search": hnsw_ef_search,
                "connection": "Backend-managed PostgreSQL connection",
            },
            "scope": "access_fingerprint",
        }

    def get_upload_vector(
        self, access: RetrievalAccess, chunk_id: str
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT chunk_id, upload_id, document_id, document_name, "
                    "chunk_ordinal, content, page, section, embedding_model, "
                    "embedding_provider, embedding_provider_label, embedding_dim, "
                    "owner_id, session_id, metadata, created_at, embedding "
                    "FROM upload_vectors WHERE access_fingerprint = %s "
                    "AND tenant_id = %s AND acl_tags && %s AND chunk_id = %s "
                    "LIMIT 1",
                    (
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                        str(chunk_id),
                    ),
                )
                row = cursor.fetchone()
        return self._upload_vector_public(row) if row else None

    @staticmethod
    def _experiment_public(row: Sequence[Any]) -> Dict[str, Any]:
        (
            experiment_id,
            label,
            content,
            metadata,
            model,
            provider,
            provider_label,
            dimensions,
            created_at,
            updated_at,
            raw_embedding,
        ) = row
        values = _as_floats(raw_embedding)
        return {
            "id": str(experiment_id),
            "chunk_id": str(experiment_id),
            "document_id": "experiment",
            "filename": str(label or "Experiment"),
            "label": str(label or "Experiment"),
            "content": str(content),
            "content_preview": str(content)[:240],
            "content_truncated": len(str(content)) > 240,
            "dimensions": int(dimensions),
            "vector_preview": [round(value, 6) for value in values[:12]],
            "vector_values": values,
            "vector_norm": _vector_norm(values),
            "provider": str(provider or ""),
            "provider_label": str(provider_label or ""),
            "model": str(model),
            "model_id": (
                f"{provider}:{model}" if provider else str(model)
            ),
            "metadata": dict(metadata or {}),
            "created_at": (
                created_at.isoformat()
                if hasattr(created_at, "isoformat")
                else str(created_at or "")
            ),
            "updated_at": (
                updated_at.isoformat()
                if hasattr(updated_at, "isoformat")
                else str(updated_at or "")
            ),
            "source": "experiment",
        }

    def list_vector_experiments(
        self, access: RetrievalAccess
    ) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT id, label, content, metadata, embedding_model, "
                    "embedding_provider, embedding_provider_label, embedding_dim, "
                    "created_at, updated_at, embedding FROM vector_experiments "
                    "WHERE access_fingerprint = %s AND tenant_id = %s "
                    "AND acl_tags && %s ORDER BY created_at DESC",
                    (
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                    ),
                )
                rows = cursor.fetchall()
        return [self._experiment_public(row) for row in rows]

    def create_vector_experiment(
        self,
        access: RetrievalAccess,
        *,
        label: str,
        content: str,
        vector: Sequence[float],
        model: str,
        provider: str = "",
        provider_label: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        validated = validate_embedding_vector(
            vector,
            provider="embedding provider",
            expected_dimensions=self.dimension,
        )
        experiment_id = f"exp_{uuid.uuid4().hex[:12]}"
        metadata = {
            "source": "vector_experiment",
            "owner_id": access.principal_id,
            "tenant_id": access.tenant_id,
        }
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO vector_experiments "
                    "(id, owner_id, tenant_id, acl_tags, access_fingerprint, "
                    "label, content, embedding_model, embedding_provider, "
                    "embedding_provider_label, embedding_dim, metadata, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "RETURNING id, label, content, metadata, embedding_model, "
                    "embedding_provider, embedding_provider_label, embedding_dim, "
                    "created_at, updated_at, embedding",
                    (
                        experiment_id,
                        access.principal_id,
                        access.tenant_id,
                        list(access.acl_tags),
                        access.fingerprint(),
                        str(label or "Experiment")[:160],
                        str(content),
                        str(model),
                        str(provider or ""),
                        str(provider_label or ""),
                        self.dimension,
                        Jsonb(metadata),
                        Vector(validated),
                    ),
                )
                row = cursor.fetchone()
        return self._experiment_public(row)

    def get_vector_experiment(
        self, access: RetrievalAccess, experiment_id: str
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT id, label, content, metadata, embedding_model, "
                    "embedding_provider, embedding_provider_label, embedding_dim, "
                    "created_at, updated_at, embedding FROM vector_experiments "
                    "WHERE id = %s AND access_fingerprint = %s "
                    "AND tenant_id = %s AND acl_tags && %s LIMIT 1",
                    (
                        str(experiment_id),
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                    ),
                )
                row = cursor.fetchone()
        return self._experiment_public(row) if row else None

    def update_vector_experiment(
        self,
        access: RetrievalAccess,
        experiment_id: str,
        *,
        label: Optional[str] = None,
        content: Optional[str] = None,
        vector: Optional[Sequence[float]] = None,
        model: Optional[str] = None,
        provider: Optional[str] = None,
        provider_label: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        fields: Dict[str, Any] = {}
        if label is not None:
            fields["label"] = str(label or "Experiment")[:160]
        if content is not None:
            fields["content"] = str(content)
        if model is not None:
            fields["embedding_model"] = str(model)
        if provider is not None:
            fields["embedding_provider"] = str(provider)
        if provider_label is not None:
            fields["embedding_provider_label"] = str(provider_label)
        if vector is not None:
            fields["embedding"] = Vector(
                validate_embedding_vector(
                    vector,
                    provider="embedding provider",
                    expected_dimensions=self.dimension,
                )
            )
            fields["embedding_dim"] = self.dimension
        if not fields:
            return self.get_vector_experiment(access, experiment_id)
        assignments = sql.SQL(", ").join(
            sql.SQL("{} = %s").format(sql.Identifier(key))
            for key in fields
        )
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    sql.SQL(
                        "UPDATE vector_experiments SET {}, updated_at = now() "
                        "WHERE id = %s AND access_fingerprint = %s "
                        "AND tenant_id = %s AND acl_tags && %s "
                        "RETURNING id, label, content, metadata, embedding_model, "
                        "embedding_provider, embedding_provider_label, embedding_dim, "
                        "created_at, updated_at, embedding"
                    ).format(assignments),
                    [
                        *fields.values(),
                        str(experiment_id),
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                    ],
                )
                row = cursor.fetchone()
        return self._experiment_public(row) if row else None

    def delete_vector_experiment(
        self, access: RetrievalAccess, experiment_id: str
    ) -> bool:
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM vector_experiments WHERE id = %s "
                    "AND access_fingerprint = %s AND tenant_id = %s "
                    "AND acl_tags && %s",
                    (
                        str(experiment_id),
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                    ),
                )
                return bool(cursor.rowcount)

    def reset_vector_experiments(self, access: RetrievalAccess) -> int:
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM vector_experiments WHERE access_fingerprint = %s "
                    "AND tenant_id = %s AND acl_tags && %s",
                    (
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                    ),
                )
                return int(cursor.rowcount or 0)

    def run_readonly_query(
        self,
        access: RetrievalAccess,
        sql_text: str,
        *,
        max_rows: int = 100,
        timeout_ms: int = 5000,
    ) -> Dict[str, Any]:
        """Execute one validated SELECT against scoped temporary tables only."""

        access = ensure_retrieval_access(access)
        statement = validate_readonly_sql(sql_text)
        row_limit = max(1, min(200, int(max_rows)))
        timeout = max(100, min(15000, int(timeout_ms)))
        conn = self._connect()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "CREATE TEMP TABLE upload_vectors AS "
                    "SELECT id, upload_id, document_id, document_name, chunk_id, "
                    "chunk_ordinal, content, page, section, embedding_model, "
                    "embedding_provider, embedding_provider_label, embedding_dim, "
                    "owner_id, tenant_id, acl_tags, session_id, metadata, "
                    "created_at, updated_at FROM "
                    f"{self.schema}.upload_vectors WHERE access_fingerprint = %s "
                    "AND tenant_id = %s AND acl_tags && %s",
                    (
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                    ),
                )
                cursor.execute(
                    "CREATE TEMP TABLE vector_experiments AS "
                    "SELECT id, label, content, embedding_model, "
                    "embedding_provider, embedding_provider_label, embedding_dim, "
                    "metadata, created_at, updated_at FROM "
                    f"{self.schema}.vector_experiments WHERE access_fingerprint = %s "
                    "AND tenant_id = %s AND acl_tags && %s",
                    (
                        access.fingerprint(),
                        access.tenant_id,
                        list(access.acl_tags),
                    ),
                )
            conn.commit()
            with conn.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(
                    sql.SQL("SET LOCAL statement_timeout = {}").format(
                        sql.Literal(timeout)
                    )
                )
                cursor.execute("SET LOCAL search_path TO pg_temp")
                wrapped = (
                    f"SELECT * FROM ({statement}) AS nexus_user_query "
                    f"LIMIT {row_limit + 1}"
                )
                started = time.perf_counter()
                cursor.execute(wrapped)
                columns = [str(item.name) for item in (cursor.description or [])]
                raw_rows = cursor.fetchmany(row_limit + 1)
                duration_ms = round((time.perf_counter() - started) * 1000, 2)
            conn.rollback()
        finally:
            conn.close()
        truncated = len(raw_rows) > row_limit
        rows = [
            {column: _json_cell(value) for column, value in zip(columns, row)}
            for row in raw_rows[:row_limit]
        ]
        return {
            "available": True,
            "sql": statement,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "max_rows": row_limit,
            "duration_ms": duration_ms,
            "read_only": True,
            "tables": ["upload_vectors", "vector_experiments"],
            "note": (
                "Executed in a read-only transaction against temporary tables "
                "containing only your access-scoped records. The embedding "
                "column is not exposed in SQL results; inspect it in Database "
                "Explorer."
            ),
        }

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


    # -- table browser ----------------------------------------------------
    @staticmethod
    def _playground_table(table_name: str) -> Dict[str, Any]:
        definition = PLAYGROUND_TABLES.get(str(table_name or ""))
        if definition is None:
            raise StoreError("Table is not available in the playground.")
        return definition

    @staticmethod
    def _scope_sql(access: RetrievalAccess, alias: str = "") -> tuple[str, List[Any]]:
        prefix = f"{alias}." if alias else ""
        return (
            f"{prefix}access_fingerprint = %s AND {prefix}tenant_id = %s "
            f"AND {prefix}acl_tags && %s",
            [access.fingerprint(), access.tenant_id, list(access.acl_tags)],
        )

    def _table_columns(
        self, cursor: Any, table_name: str
    ) -> List[Dict[str, Any]]:
        cursor.execute(
            "SELECT column_name, data_type, udt_name, is_nullable, "
            "column_default FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s "
            "ORDER BY ordinal_position",
            (self.schema, table_name),
        )
        columns = [
            {
                "column": str(name),
                "data_type": str(data_type),
                "udt_name": str(udt_name),
                "nullable": str(nullable) == "YES",
                "default": default,
                "primary_key": False,
                "foreign_key": None,
            }
            for name, data_type, udt_name, nullable, default in cursor.fetchall()
        ]
        by_name = {column["column"]: column for column in columns}
        cursor.execute(
            "SELECT kcu.column_name, tc.constraint_type, "
            "ccu.table_schema, ccu.table_name, ccu.column_name "
            "FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "ON tc.constraint_name = kcu.constraint_name "
            "AND tc.table_schema = kcu.table_schema "
            "LEFT JOIN information_schema.constraint_column_usage ccu "
            "ON tc.constraint_name = ccu.constraint_name "
            "AND tc.constraint_type = 'FOREIGN KEY' "
            "WHERE tc.table_schema = %s AND tc.table_name = %s "
            "AND tc.constraint_type IN ('PRIMARY KEY', 'FOREIGN KEY')",
            (self.schema, table_name),
        )
        for column_name, constraint_type, ref_schema, ref_table, ref_column in cursor.fetchall():
            column = by_name.get(str(column_name))
            if column is None:
                continue
            if constraint_type == "PRIMARY KEY":
                column["primary_key"] = True
            elif constraint_type == "FOREIGN KEY":
                column["foreign_key"] = {
                    "schema": ref_schema,
                    "table": ref_table,
                    "column": ref_column,
                }
        return columns

    def _table_indexes(
        self, cursor: Any, table_name: str
    ) -> List[Dict[str, Any]]:
        cursor.execute(
            "SELECT i.relname, am.amname, pg_get_indexdef(ix.indexrelid), "
            "array_agg(a.attname ORDER BY keys.ord) "
            "FROM pg_index ix "
            "JOIN pg_class t ON t.oid = ix.indrelid "
            "JOIN pg_class i ON i.oid = ix.indexrelid "
            "JOIN pg_am am ON am.oid = i.relam "
            "JOIN pg_namespace n ON n.oid = t.relnamespace "
            "CROSS JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY "
            "AS keys(attnum, ord) "
            "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = keys.attnum "
            "WHERE n.nspname = %s AND t.relname = %s "
            "GROUP BY i.relname, am.amname, ix.indexrelid "
            "ORDER BY i.relname",
            (self.schema, table_name),
        )
        return [
            {
                "name": str(name),
                "type": str(index_type),
                "definition": str(definition),
                "columns": [str(item) for item in (columns or [])],
            }
            for name, index_type, definition, columns in cursor.fetchall()
        ]

    def _table_statistics(
        self, cursor: Any, access: RetrievalAccess, table_name: str
    ) -> Dict[str, Any]:
        definition = self._playground_table(table_name)
        scope, params = self._scope_sql(access, "t")
        cursor.execute(
            f"SELECT count(*), coalesce(sum(pg_column_size(t)), 0) "
            f"FROM {self.schema}.{table_name} t WHERE {scope}",
            params,
        )
        row_count, row_bytes = cursor.fetchone()
        vector_column = definition.get("vector_column")
        dimensions: List[Dict[str, Any]] = []
        if vector_column:
            cursor.execute(
                f"SELECT embedding_dim, count(*) FROM {self.schema}.{table_name} t "
                f"WHERE {scope} GROUP BY embedding_dim ORDER BY embedding_dim",
                params,
            )
            dimensions = [
                {"dimensions": int(dim), "records": int(count)}
                for dim, count in cursor.fetchall()
            ]
        cursor.execute(
            "SELECT c.reltuples::bigint FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relname = %s",
            (self.schema, table_name),
        )
        estimate = cursor.fetchone()
        estimate_value = int(estimate[0]) if estimate else None
        if estimate_value is not None and estimate_value < 0:
            estimate_value = None
        return {
            "row_count_exact": int(row_count or 0),
            "scoped_row_bytes_exact": int(row_bytes or 0),
            "table_row_estimate": estimate_value,
            "vector_dimensions": dimensions,
            "note": (
                "row_count_exact and scoped_row_bytes_exact cover only your "
                "authorized rows. table_row_estimate is PostgreSQL's whole-table "
                "planner estimate and is not exact."
            ),
        }

    def browse_tables(self, access: RetrievalAccess) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        tables: List[Dict[str, Any]] = []
        with self._connect() as conn:
            with conn.cursor() as cursor:
                for table_name, definition in PLAYGROUND_TABLES.items():
                    scope, params = self._scope_sql(access, "t")
                    cursor.execute(
                        f"SELECT count(*) FROM {self.schema}.{table_name} t "
                        f"WHERE {scope}",
                        params,
                    )
                    row_count = int(cursor.fetchone()[0])
                    tables.append(
                        {
                            "schema": self.schema,
                            "name": table_name,
                            "type": definition["type"],
                            "row_count": row_count,
                            "row_count_exact": True,
                            "columns": len(self._table_columns(cursor, table_name)),
                            "vector_column": definition.get("vector_column"),
                        }
                    )
        return tables

    def table_metadata(
        self, access: RetrievalAccess, table_name: str
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._playground_table(table_name)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                columns = self._table_columns(cursor, table_name)
                indexes = self._table_indexes(cursor, table_name)
                statistics = self._table_statistics(cursor, access, table_name)
        return {
            "available": True,
            "schema": self.schema,
            "table": table_name,
            "type": PLAYGROUND_TABLES[table_name]["type"],
            "columns": columns,
            "indexes": indexes,
            "statistics": statistics,
            "configured_vector_dimension": self.dimension,
            "note": "Introspected from PostgreSQL for this authorized table.",
        }

    @staticmethod
    def _vector_summary(values: Sequence[float]) -> Dict[str, Any]:
        vector = [float(value) for value in values]
        return {
            "type": "vector",
            "dimensions": len(vector),
            "preview": [round(value, 6) for value in vector[:8]],
            "norm": _vector_norm(vector),
        }

    def table_records(
        self,
        access: RetrievalAccess,
        table_name: str,
        *,
        page: int = 1,
        page_size: int = 25,
        sort_column: Optional[str] = None,
        sort_direction: str = "asc",
        search: str = "",
        filter_column: Optional[str] = None,
        filter_value: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        definition = self._playground_table(table_name)
        current_page = max(1, int(page or 1))
        size = max(5, min(100, int(page_size or 25)))
        direction = "DESC" if str(sort_direction).lower() == "desc" else "ASC"
        started = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                columns = self._table_columns(cursor, table_name)
                column_names = [column["column"] for column in columns]
                if sort_column and sort_column not in column_names:
                    raise StoreError("Unknown sort column.")
                if filter_column and filter_column not in column_names:
                    raise StoreError("Unknown filter column.")
                where, params = self._scope_sql(access, "t")
                if search.strip():
                    searchable = [
                        column
                        for column in definition.get("search_columns", ())
                        if column in column_names
                    ]
                    if not searchable:
                        raise StoreError("This table has no searchable columns.")
                    pattern = f"%{search.strip()}%"
                    where += " AND (" + " OR ".join(
                        f"CAST(t.{column} AS text) ILIKE %s"
                        for column in searchable
                    ) + ")"
                    params.extend([pattern] * len(searchable))
                if filter_column and filter_value.strip():
                    where += f" AND CAST(t.{filter_column} AS text) ILIKE %s"
                    params.append(f"%{filter_value.strip()}%")
                cursor.execute(
                    f"SELECT count(*) FROM {self.schema}.{table_name} t WHERE {where}",
                    params,
                )
                total = int(cursor.fetchone()[0])
                total_pages = max(1, math.ceil(total / size))
                current_page = min(current_page, total_pages)
                order = (
                    f"t.{sort_column} {direction}"
                    if sort_column
                    else "t.created_at DESC"
                )
                cursor.execute(
                    f"SELECT * FROM {self.schema}.{table_name} t WHERE {where} "
                    f"ORDER BY {order} LIMIT %s OFFSET %s",
                    [*params, size, (current_page - 1) * size],
                )
                names = [str(item.name) for item in (cursor.description or [])]
                raw_rows = cursor.fetchall()
        rows: List[Dict[str, Any]] = []
        vector_column = str(definition.get("vector_column") or "")
        primary_key = str(definition.get("primary_key") or "id")
        for raw in raw_rows:
            row: Dict[str, Any] = {}
            for name, value in zip(names, raw):
                if name == vector_column and value is not None:
                    row[name] = self._vector_summary(_as_floats(value))
                else:
                    row[name] = _json_cell(value)
            row["_row_id"] = row.get(primary_key)
            rows.append(row)
        return {
            "available": True,
            "schema": self.schema,
            "table": table_name,
            "type": definition["type"],
            "columns": columns,
            "rows": rows,
            "page": current_page,
            "page_size": size,
            "total_rows": total,
            "total_pages": total_pages,
            "has_next": current_page < total_pages,
            "has_previous": current_page > 1,
            "sort_column": sort_column,
            "sort_direction": direction.lower(),
            "search": search,
            "filter_column": filter_column,
            "filter_value": filter_value,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "note": (
                "Rows are access-scoped. The embedding column is summarized; "
                "open a row for its full vector."
            ),
        }

    def table_record_detail(
        self, access: RetrievalAccess, table_name: str, row_id: str
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        definition = self._playground_table(table_name)
        primary_key = str(definition.get("primary_key") or "id")
        vector_column = str(definition.get("vector_column") or "")
        where, params = self._scope_sql(access)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    f"SELECT * FROM {self.schema}.{table_name} "
                    f"WHERE {where} AND {primary_key} = %s LIMIT 1",
                    [*params, str(row_id)],
                )
                raw = cursor.fetchone()
                if raw is None:
                    return {"available": False}
                names = [str(item.name) for item in (cursor.description or [])]
        fields: Dict[str, Any] = {}
        vector_values: List[float] = []
        for name, value in zip(names, raw):
            if name == vector_column and value is not None:
                vector_values = _as_floats(value)
                fields[name] = self._vector_summary(vector_values)
            else:
                fields[name] = _json_cell(value)
        return {
            "available": True,
            "schema": self.schema,
            "table": table_name,
            "row_id": str(row_id),
            "fields": fields,
            "vector_values": vector_values,
            "vector_dimensions": len(vector_values),
            "note": "One access-scoped row with its complete stored values.",
        }


def vector_search_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)
