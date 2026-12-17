"""Durable conversation sessions for the web application.

The original demo kept sessions in a process-local dictionary.  That loses the
visible conversation and the non-checkpointed graph state on restart.  This
module provides an API-compatible SQLite store that serializes the graph state
with LangGraph's typed JSON+ serializer and keeps the public chat history.

When the production graph is compiled with a checkpoint saver, the full graph
state also lives in ``langgraph_checkpoints`` keyed by the session id.  The
session record remains useful for the UI, for non-checkpointed demo graphs and
for restart-safe consent/idempotency fields.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from ..db import get_db_path

SESSION_TTL_SECONDS = 60 * 60 * 24 * 7
MAX_SESSIONS = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_sessions (
    id                 TEXT PRIMARY KEY,
    demo_mode          INTEGER NOT NULL DEFAULT 0,
    access_fingerprint TEXT NOT NULL DEFAULT '',
    state              BLOB NOT NULL,
    history            BLOB NOT NULL,
    created_at         REAL NOT NULL,
    updated_at         REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_web_sessions_updated
    ON web_sessions(updated_at DESC);
"""


class SessionAccessError(RuntimeError):
    """Raised when a session is used with a different access context."""


@dataclass
class DurableChatSession:
    id: str
    demo_mode: bool = False
    access_fingerprint: str = ""
    state: Dict[str, Any] = field(default_factory=lambda: {"messages": []})
    history: list = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)


class DurableSessionStore:
    """SQLite-backed sessions with the same interface as ``SessionStore``."""

    durable = True

    def __init__(
        self,
        db_path: Optional[Path | str] = None,
        *,
        ttl_seconds: int = SESSION_TTL_SECONDS,
        max_sessions: int = MAX_SESSIONS,
        checkpointer: Any = None,
    ) -> None:
        configured = db_path or os.getenv("NEXUS_SESSION_DB") or get_db_path()
        self.db_path = Path(configured).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self.checkpointer = checkpointer
        self.serde = JsonPlusSerializer()
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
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

    def _decode(self, blob: Any, default: Any) -> Any:
        try:
            raw = bytes(blob)
            if raw.startswith(b"LG1:"):
                header, _, payload = raw.partition(b"\n")
                type_name = header[4:].decode("utf-8", "replace") or "msgpack"
                return self.serde.loads_typed((type_name, payload))
            return self.serde.loads_typed(raw)
        except Exception:
            return default

    def _encode(self, value: Any) -> bytes:
        type_name, payload = self.serde.dumps_typed(value)
        # Keep the type alongside the payload; sessions are only read by this
        # module but the header makes the rows debuggable and future-proof.
        return b"LG1:" + type_name.encode("utf-8") + b"\n" + payload

    def _row_to_session(self, row: sqlite3.Row) -> DurableChatSession:
        return DurableChatSession(
            id=str(row["id"]),
            demo_mode=bool(row["demo_mode"]),
            access_fingerprint=str(row["access_fingerprint"] or ""),
            state=self._decode(row["state"], {"messages": []}),
            history=self._decode(row["history"], []),
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
        )

    def _prune_locked(self, conn: sqlite3.Connection) -> None:
        now = time.time()
        expired = conn.execute(
            "SELECT id FROM web_sessions WHERE updated_at < ?",
            (now - self.ttl_seconds,),
        ).fetchall()
        for row in expired:
            self._delete_locked(conn, str(row["id"]))
        excess = conn.execute(
            "SELECT id FROM web_sessions ORDER BY updated_at ASC LIMIT ?",
            (
                max(
                    0,
                    int(
                        conn.execute("SELECT COUNT(*) FROM web_sessions").fetchone()[0]
                    )
                    - self.max_sessions,
                ),
            ),
        ).fetchall()
        for row in excess:
            self._delete_locked(conn, str(row["id"]))

    def _delete_locked(self, conn: sqlite3.Connection, session_id: str) -> None:
        conn.execute("DELETE FROM web_sessions WHERE id = ?", (session_id,))
        if self.checkpointer is not None:
            try:
                self.checkpointer.delete_thread(session_id)
            except Exception:
                pass

    def get_or_create(
        self,
        session_id: Optional[str] = None,
        demo_mode: Optional[bool] = None,
        default_demo_mode: bool = False,
        *,
        access_fingerprint: str = "",
    ) -> DurableChatSession:
        with self._lock, self._connect() as conn:
            self._prune_locked(conn)
            row = (
                conn.execute(
                    "SELECT * FROM web_sessions WHERE id = ?", (session_id,)
                ).fetchone()
                if session_id
                else None
            )
            if row is not None:
                session = self._row_to_session(row)
                if (
                    access_fingerprint
                    and session.access_fingerprint
                    and session.access_fingerprint != access_fingerprint
                ):
                    raise SessionAccessError(
                        "session access context does not match"
                    )
                if access_fingerprint and not session.access_fingerprint:
                    session.access_fingerprint = access_fingerprint
                if demo_mode is not None:
                    session.demo_mode = bool(demo_mode)
                session.updated_at = time.time()
                self._write_locked(conn, session)
                return session

            new_id = session_id or uuid.uuid4().hex
            session = DurableChatSession(
                id=new_id,
                demo_mode=bool(default_demo_mode if demo_mode is None else demo_mode),
                access_fingerprint=access_fingerprint,
            )
            self._write_locked(conn, session)
            return session

    def _write_locked(
        self, conn: sqlite3.Connection, session: DurableChatSession
    ) -> None:
        conn.execute(
            "INSERT INTO web_sessions "
            "(id, demo_mode, access_fingerprint, state, history, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET demo_mode=excluded.demo_mode, "
            "access_fingerprint=excluded.access_fingerprint, state=excluded.state, "
            "history=excluded.history, updated_at=excluded.updated_at",
            (
                session.id,
                int(bool(session.demo_mode)),
                session.access_fingerprint,
                self._encode(session.state or {"messages": []}),
                self._encode(session.history or []),
                session.created_at,
                session.updated_at,
            ),
        )

    def list_sessions(
        self, access_fingerprint: str, limit: int = 50
    ) -> List[DurableChatSession]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return []
        limit = max(1, min(200, int(limit)))
        with self._lock, self._connect() as conn:
            self._prune_locked(conn)
            rows = conn.execute(
                "SELECT * FROM web_sessions WHERE access_fingerprint = ? "
                "ORDER BY updated_at DESC LIMIT ?",
                (fingerprint, limit),
            ).fetchall()
        return [self._row_to_session(row) for row in rows]

    def get(self, session_id: str) -> Optional[DurableChatSession]:
        with self._lock, self._connect() as conn:
            self._prune_locked(conn)
            row = conn.execute(
                "SELECT * FROM web_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if row is None:
                return None
            session = self._row_to_session(row)
            session.updated_at = time.time()
            self._write_locked(conn, session)
            return session

    def save(self, session: Any) -> None:
        """Persist the mutable fields after a turn or approval decision."""

        with self._lock, self._connect() as conn:
            self._write_locked(conn, session)

    def delete(self, session_id: str) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM web_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if row is None:
                return False
            self._delete_locked(conn, session_id)
            return True

    def summary(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count, MAX(updated_at) AS latest FROM web_sessions"
            ).fetchone()
        return {
            "backend": "sqlite",
            "sessions": int(row["count"] or 0),
            "latest": float(row["latest"] or 0),
        }


def create_session_store(
    *,
    backend: Optional[str] = None,
    db_path: Optional[Path | str] = None,
    checkpointer: Any = None,
) -> Any:
    """Create a session store from an explicit backend or the environment."""

    selected = (
        backend
        or os.getenv("NEXUS_SESSION_BACKEND")
        or ("durable" if os.getenv("NEXUS_DURABLE_SESSIONS") else "memory")
    ).strip().lower()
    if selected in {"durable", "sqlite", "persistent"}:
        return DurableSessionStore(db_path, checkpointer=checkpointer)
    # Imported lazily so this module can be used without importing FastAPI/web.
    from ..web import SessionStore

    return SessionStore()
