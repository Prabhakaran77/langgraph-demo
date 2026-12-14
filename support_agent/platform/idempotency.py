"""Durable operation ledger for side-effecting tools.

The graph keeps an in-state ledger for fast duplicate detection within a turn.
This module adds a restart-safe ledger keyed by session, turn, tool and business
identity.  It is intentionally fail-closed for side effects:

* ``completed`` → the prior result is replayed and the tool is not called again;
* ``in_progress`` / ``failed`` → the call is blocked for manual review instead of
  risking a second charge, ticket, or account mutation.

The SQLite file is shared by the web process and the CLI.  A PostgreSQL backend
can be selected by supplying ``PLATFORM_DATABASE_URL``; the SQL is written with
a small dialect adapter and is covered by the same integration tests.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

from ..db import get_db_path

try:  # pragma: no cover - optional deployment dependency
    import psycopg
    from psycopg.rows import dict_row
except Exception:  # pragma: no cover
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS platform_operations (
    operation_key TEXT PRIMARY KEY,
    session_id    TEXT NOT NULL DEFAULT '',
    turn_id       INTEGER NOT NULL DEFAULT 0,
    tool          TEXT NOT NULL,
    args_hash     TEXT NOT NULL DEFAULT '',
    args_json     TEXT NOT NULL DEFAULT '{}',
    status        TEXT NOT NULL,
    result        TEXT NOT NULL DEFAULT '',
    error         TEXT NOT NULL DEFAULT '',
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_platform_operations_session
    ON platform_operations(session_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_platform_operations_status
    ON platform_operations(status, updated_at DESC);
"""

POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS platform_operations (
    operation_key TEXT PRIMARY KEY,
    session_id    TEXT NOT NULL DEFAULT '',
    turn_id       INTEGER NOT NULL DEFAULT 0,
    tool          TEXT NOT NULL,
    args_hash     TEXT NOT NULL DEFAULT '',
    args_json     TEXT NOT NULL DEFAULT '{}',
    status        TEXT NOT NULL,
    result        TEXT NOT NULL DEFAULT '',
    error         TEXT NOT NULL DEFAULT '',
    created_at    DOUBLE PRECISION NOT NULL,
    updated_at    DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_platform_operations_session
    ON platform_operations(session_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_platform_operations_status
    ON platform_operations(status, updated_at DESC);
"""


@dataclass(frozen=True)
class OperationRecord:
    operation_key: str
    session_id: str
    turn_id: int
    tool: str
    status: str
    result: str
    error: str
    args: Dict[str, Any]
    updated_at: float

    @property
    def replayed(self) -> bool:
        return self.status == "completed"


class OperationConflict(RuntimeError):
    code = "operation_conflict"


def operation_key(
    *,
    session_id: str,
    turn_id: int,
    tool: str,
    args: Dict[str, Any],
) -> str:
    payload = json.dumps(args or {}, sort_keys=True, default=str)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return f"{session_id or 'local'}:{int(turn_id)}:{tool}:{digest}"


class DurableOperationLedger:
    """Atomic, restart-safe side-effect ledger.

    Constructing the ledger only creates its schema.  It never performs a
    network call.  When ``dsn`` is supplied (or ``PLATFORM_DATABASE_URL`` is
    set) PostgreSQL is used; otherwise the same SQLite database as the rest of
    the local platform is used.
    """

    def __init__(
        self,
        db_path: Optional[Path | str] = None,
        *,
        dsn: Optional[str] = None,
    ) -> None:
        self.dsn = dsn or os.getenv("PLATFORM_DATABASE_URL") or ""
        self.db_path = (
            Path(db_path).expanduser()
            if db_path is not None
            else get_db_path()
        )
        self._lock = threading.RLock()
        self.backend = "postgres" if self.dsn else "sqlite"
        if self.backend == "postgres":
            if psycopg is None:  # pragma: no cover
                raise RuntimeError(
                    "psycopg is required when PLATFORM_DATABASE_URL is set"
                )
            with self._connect() as conn:
                for statement in POSTGRES_SCHEMA.split(";"):
                    if statement.strip():
                        conn.execute(statement)
        else:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript(SQLITE_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        if self.backend == "postgres":
            conn = psycopg.connect(self.dsn, row_factory=dict_row)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            return
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @property
    def placeholder(self) -> str:
        return "%s" if self.backend == "postgres" else "?"

    def _row(self, row: Any) -> OperationRecord:
        return OperationRecord(
            operation_key=str(row["operation_key"]),
            session_id=str(row["session_id"]),
            turn_id=int(row["turn_id"]),
            tool=str(row["tool"]),
            status=str(row["status"]),
            result=str(row["result"] or ""),
            error=str(row["error"] or ""),
            args=json.loads(row["args_json"] or "{}"),
            updated_at=float(row["updated_at"]),
        )

    def get(self, key: str) -> Optional[OperationRecord]:
        marker = self.placeholder
        with self._lock, self._connect() as conn:
            if self.backend == "postgres":
                row = conn.execute(
                    f"SELECT * FROM platform_operations WHERE operation_key = {marker}",
                    (key,),
                ).fetchone()
            else:
                row = conn.execute(
                    f"SELECT * FROM platform_operations WHERE operation_key = {marker}",
                    (key,),
                ).fetchone()
        return self._row(row) if row is not None else None

    def begin(
        self,
        *,
        key: str,
        session_id: str,
        turn_id: int,
        tool: str,
        args: Dict[str, Any],
    ) -> tuple[OperationRecord, bool]:
        """Atomically claim an operation.

        Returns ``(record, claimed)``.  ``claimed`` is true only for the caller
        that inserted the row; every other caller receives the existing record
        and must not execute the side effect again.
        """

        now = time.time()
        args_json = json.dumps(args or {}, sort_keys=True, default=str)
        args_hash = hashlib.sha256(args_json.encode("utf-8")).hexdigest()
        with self._lock, self._connect() as conn:
            if self.backend == "postgres":
                row = conn.execute(
                    "INSERT INTO platform_operations "
                    "(operation_key, session_id, turn_id, tool, args_hash, "
                    "args_json, status, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, 'in_progress', %s, %s) "
                    "ON CONFLICT (operation_key) DO NOTHING RETURNING *",
                    (
                        key,
                        session_id,
                        int(turn_id),
                        tool,
                        args_hash,
                        args_json,
                        now,
                        now,
                    ),
                ).fetchone()
            else:
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO platform_operations "
                    "(operation_key, session_id, turn_id, tool, args_hash, "
                    "args_json, status, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'in_progress', ?, ?)",
                    (
                        key,
                        session_id,
                        int(turn_id),
                        tool,
                        args_hash,
                        args_json,
                        now,
                        now,
                    ),
                )
                row = (
                    conn.execute(
                        "SELECT * FROM platform_operations WHERE operation_key = ?",
                        (key,),
                    ).fetchone()
                    if cursor.rowcount
                    else conn.execute(
                        "SELECT * FROM platform_operations WHERE operation_key = ?",
                        (key,),
                    ).fetchone()
                )
            claimed = bool(getattr(cursor, "rowcount", 0)) if self.backend == "sqlite" else row is not None
            if self.backend == "postgres" and row is not None:
                # RETURNING only yields a row when the insert succeeded.
                claimed = True
            if row is None:  # pragma: no cover - defensive
                raise OperationConflict("operation claim failed")
            record = self._row(row)
        return record, claimed and record.status == "in_progress"

    def complete(self, key: str, *, result: str) -> OperationRecord:
        now = time.time()
        marker = self.placeholder
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE platform_operations SET status = 'completed', "
                f"result = {marker}, error = '', updated_at = {marker} "
                f"WHERE operation_key = {marker}",
                (str(result)[:20000], now, key),
            )
        record = self.get(key)
        if record is None:  # pragma: no cover - defensive
            raise OperationConflict("completed operation disappeared")
        return record

    def fail(self, key: str, *, error: str) -> OperationRecord:
        now = time.time()
        marker = self.placeholder
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE platform_operations SET status = 'failed', "
                f"error = {marker}, updated_at = {marker} "
                f"WHERE operation_key = {marker} AND status = 'in_progress'",
                (str(error)[:2000], now, key),
            )
        record = self.get(key)
        if record is None:  # pragma: no cover
            raise OperationConflict("failed operation disappeared")
        return record

    def uncertain(self, key: str, *, error: str) -> OperationRecord:
        """Record that a side effect may or may not have completed.

        Timeouts and interrupted executions cannot be classified as a clean
        failure: the external system may already have committed the change.
        The record blocks automatic retries until an operator reconciles it.
        """

        now = time.time()
        marker = self.placeholder
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE platform_operations SET status = 'uncertain', "
                f"error = {marker}, updated_at = {marker} "
                f"WHERE operation_key = {marker} AND status = 'in_progress'",
                (str(error)[:2000], now, key),
            )
        record = self.get(key)
        if record is None:  # pragma: no cover
            raise OperationConflict("uncertain operation disappeared")
        return record

    def release(self, key: str) -> None:
        """Release a claim for a call that failed before any side effect."""

        marker = self.placeholder
        with self._lock, self._connect() as conn:
            conn.execute(
                f"DELETE FROM platform_operations WHERE operation_key = {marker} "
                "AND status = 'in_progress'",
                (key,),
            )

    def recover_stale(self, *, older_than_seconds: float = 900.0) -> int:
        """Mark abandoned in-progress operations as uncertain for review.

        We never delete or re-run them automatically: the side effect may have
        reached the backing system before the process stopped, so the outcome
        is explicitly uncertain rather than a clean failure.
        """

        cutoff = time.time() - max(1.0, float(older_than_seconds))
        marker = self.placeholder
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                f"UPDATE platform_operations SET status = 'uncertain', "
                f"error = 'interrupted before completion; outcome unknown; "
                f"manual review required', "
                f"updated_at = {marker} "
                f"WHERE status = 'in_progress' AND updated_at < {marker}",
                (time.time(), cutoff),
            )
            return int(cursor.rowcount or 0)

    def summary(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS count FROM platform_operations "
                "GROUP BY status"
            ).fetchall()
        counts = {str(row["status"]): int(row["count"]) for row in rows}
        return {
            "backend": self.backend,
            "total": sum(counts.values()),
            "completed": counts.get("completed", 0),
            "in_progress": counts.get("in_progress", 0),
            "failed": counts.get("failed", 0),
            "uncertain": counts.get("uncertain", 0),
        }

    def list(self, *, limit: int = 50) -> list[OperationRecord]:
        limit = max(1, min(500, int(limit)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM platform_operations ORDER BY updated_at DESC LIMIT "
                + self.placeholder,
                (limit,),
            ).fetchall()
        return [self._row(row) for row in rows]


_ledger: Optional[DurableOperationLedger] = None
_ledger_lock = threading.Lock()


def get_operation_ledger(
    db_path: Optional[Path | str] = None,
) -> DurableOperationLedger:
    """Return the process-wide ledger, constructing it lazily."""

    global _ledger
    with _ledger_lock:
        if _ledger is None or db_path is not None:
            _ledger = DurableOperationLedger(db_path)
        return _ledger


def reset_operation_ledger() -> None:
    global _ledger
    with _ledger_lock:
        _ledger = None
