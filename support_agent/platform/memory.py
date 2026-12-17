"""Durable, access-scoped agent memory (episodic + semantic notes)."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from ..db import db_connection
from ..rag.access import RetrievalAccess, ensure_retrieval_access
from ..rag.advanced import tokenize
from .models import MemoryRecord, utc_now

MEMORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_memory (
    id           TEXT PRIMARY KEY,
    session_id   TEXT NOT NULL,
    tenant_id    TEXT NOT NULL,
    principal_id TEXT NOT NULL,
    role         TEXT NOT NULL,
    content      TEXT NOT NULL,
    metadata     TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_memory_scope
    ON agent_memory(session_id, tenant_id, principal_id, created_at);
"""


class MemoryStore:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path) if db_path is not None else None
        with db_connection(self.db_path) as conn:
            conn.executescript(MEMORY_SCHEMA)

    def add(
        self,
        *,
        session_id: str,
        access: RetrievalAccess,
        role: str,
        content: str,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> MemoryRecord:
        access = ensure_retrieval_access(access)
        if not str(session_id or "").strip():
            raise ValueError("session_id is required")
        if not str(content or "").strip():
            raise ValueError("memory content is required")
        record = MemoryRecord(
            id=uuid.uuid4().hex,
            session_id=str(session_id)[:128],
            tenant_id=access.tenant_id,
            principal_id=access.principal_id,
            role=str(role or "note")[:40],
            content=str(content)[:8000],
            created_at=utc_now(),
            metadata=dict(metadata or {}),
        )
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO agent_memory "
                "(id, session_id, tenant_id, principal_id, role, content, metadata, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.id,
                    record.session_id,
                    record.tenant_id,
                    record.principal_id,
                    record.role,
                    record.content,
                    json.dumps(record.metadata, sort_keys=True),
                    record.created_at,
                ),
            )
        return record

    def _rows(self, session_id: str, access: RetrievalAccess) -> List[MemoryRecord]:
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM agent_memory "
                "WHERE session_id = ? AND tenant_id = ? AND principal_id = ? "
                "ORDER BY created_at ASC",
                (str(session_id)[:128], access.tenant_id, access.principal_id),
            ).fetchall()
        return [
            MemoryRecord(
                id=row["id"],
                session_id=row["session_id"],
                tenant_id=row["tenant_id"],
                principal_id=row["principal_id"],
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
                metadata=json.loads(row["metadata"] or "{}"),
            )
            for row in rows
        ]

    def list(
        self, *, session_id: str, access: RetrievalAccess, limit: int = 50
    ) -> List[MemoryRecord]:
        access = ensure_retrieval_access(access)
        records = self._rows(session_id, access)
        return records[-max(1, min(200, int(limit))) :]

    def list_for_access(
        self,
        access: RetrievalAccess,
        *,
        session_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[MemoryRecord]:
        """List caller-scoped records across sessions (tenant + principal)."""

        access = ensure_retrieval_access(access)
        limit = max(1, min(200, int(limit)))
        params: List[Any] = [access.tenant_id, access.principal_id]
        sql = (
            "SELECT * FROM agent_memory "
            "WHERE tenant_id = ? AND principal_id = ? "
        )
        if session_id:
            sql += "AND session_id = ? "
            params.append(str(session_id)[:128])
        sql += "ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with db_connection(self.db_path) as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [
            MemoryRecord(
                id=row["id"],
                session_id=row["session_id"],
                tenant_id=row["tenant_id"],
                principal_id=row["principal_id"],
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
                metadata=json.loads(row["metadata"] or "{}"),
            )
            for row in rows
        ]

    def search_for_access(
        self,
        query: str,
        access: RetrievalAccess,
        *,
        session_id: Optional[str] = None,
        k: int = 5,
    ) -> List[MemoryRecord]:
        """Lexical memory search strictly scoped to the caller."""

        access = ensure_retrieval_access(access)
        query_tokens = set(tokenize(query))
        if not query_tokens:
            return []
        records = self.list_for_access(
            access, session_id=session_id, limit=200
        )
        scored = []
        for record in records:
            tokens = set(tokenize(record.content))
            overlap = len(query_tokens & tokens) / len(query_tokens)
            if overlap > 0:
                scored.append((overlap, record.created_at, record))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [record for _score, _created, record in scored[: max(1, int(k))]]

    def search(
        self,
        query: str,
        *,
        session_id: str,
        access: RetrievalAccess,
        k: int = 5,
    ) -> List[MemoryRecord]:
        access = ensure_retrieval_access(access)
        query_tokens = set(tokenize(query))
        if not query_tokens:
            return []
        scored = []
        for record in self._rows(session_id, access):
            tokens = set(tokenize(record.content))
            overlap = len(query_tokens & tokens) / len(query_tokens)
            if overlap > 0:
                scored.append((overlap, record.created_at, record))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [record for _score, _created, record in scored[: max(1, int(k))]]

    def delete(self, *, session_id: str, access: RetrievalAccess) -> int:
        access = ensure_retrieval_access(access)
        with db_connection(self.db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM agent_memory "
                "WHERE session_id = ? AND tenant_id = ? AND principal_id = ?",
                (str(session_id)[:128], access.tenant_id, access.principal_id),
            )
        return int(cursor.rowcount or 0)

    def summary(self) -> Dict[str, Any]:
        with db_connection(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM agent_memory").fetchone()[0]
        return {"total": int(total)}
