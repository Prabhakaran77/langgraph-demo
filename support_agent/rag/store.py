"""PostgreSQL + pgvector storage, ingestion, and similarity search."""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence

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
from .embeddings import EmbeddingProvider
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
