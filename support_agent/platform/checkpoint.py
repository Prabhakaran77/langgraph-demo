"""Durable LangGraph checkpoint savers for SQLite and PostgreSQL.

The project intentionally keeps a small dependency surface.  Instead of adding
the optional ``langgraph-checkpoint-sqlite`` / ``langgraph-checkpoint-postgres``
packages we implement the public ``BaseCheckpointSaver`` contract directly.
Both savers persist the complete checkpoint (including channel values) plus the
pending writes that LangGraph needs to resume an interrupted task.  The SQLite
implementation is the local-development default; PostgreSQL is selected for a
deployment by setting ``DATABASE_URL`` (or ``NEXUS_CHECKPOINT_DSN``).

The implementation is synchronous because the existing application and its
tools are synchronous; asynchronous wrappers are provided for LangGraph's async
API surface.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence

from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    PendingWrite,
    get_checkpoint_id,
    get_checkpoint_metadata,
    writes_sort_key,
)

try:  # pragma: no cover - psycopg is an optional deployment dependency
    import psycopg
    from psycopg.rows import dict_row
except Exception:  # pragma: no cover
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS langgraph_checkpoints (
    thread_id            TEXT NOT NULL,
    checkpoint_ns        TEXT NOT NULL DEFAULT '',
    checkpoint_id        TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    checkpoint           BLOB NOT NULL,
    metadata             BLOB NOT NULL,
    created_at           REAL NOT NULL,
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE INDEX IF NOT EXISTS idx_langgraph_checkpoints_thread
    ON langgraph_checkpoints(thread_id, checkpoint_ns, checkpoint_id DESC);

CREATE TABLE IF NOT EXISTS langgraph_checkpoint_writes (
    thread_id     TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    task_id       TEXT NOT NULL,
    idx           INTEGER NOT NULL,
    channel       TEXT NOT NULL,
    type          TEXT NOT NULL,
    value         BLOB NOT NULL,
    task_path     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
CREATE INDEX IF NOT EXISTS idx_langgraph_writes_lookup
    ON langgraph_checkpoint_writes(thread_id, checkpoint_ns, checkpoint_id);
"""

POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS langgraph_checkpoints (
    thread_id            TEXT NOT NULL,
    checkpoint_ns        TEXT NOT NULL DEFAULT '',
    checkpoint_id        TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    checkpoint           BYTEA NOT NULL,
    metadata             BYTEA NOT NULL,
    created_at           DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE INDEX IF NOT EXISTS idx_langgraph_checkpoints_thread
    ON langgraph_checkpoints(thread_id, checkpoint_ns, checkpoint_id DESC);

CREATE TABLE IF NOT EXISTS langgraph_checkpoint_writes (
    thread_id     TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    task_id       TEXT NOT NULL,
    idx           INTEGER NOT NULL,
    channel       TEXT NOT NULL,
    type          TEXT NOT NULL,
    value         BYTEA NOT NULL,
    task_path     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
CREATE INDEX IF NOT EXISTS idx_langgraph_writes_lookup
    ON langgraph_checkpoint_writes(thread_id, checkpoint_ns, checkpoint_id);
"""


def _parent_config(
    thread_id: str, checkpoint_ns: str, parent_checkpoint_id: Optional[str]
) -> Optional[Dict[str, Any]]:
    if not parent_checkpoint_id:
        return None
    return {
        "configurable": {
            "thread_id": thread_id,
            "checkpoint_ns": checkpoint_ns,
            "checkpoint_id": parent_checkpoint_id,
        }
    }


def _config_value(config: Optional[Mapping[str, Any]], key: str, default: str = "") -> str:
    if not config:
        return default
    configurable = config.get("configurable") or {}
    value = configurable.get(key, default)
    return str(value) if value is not None else default


class SQLiteCheckpointSaver(BaseCheckpointSaver[str]):
    """Thread-safe, restart-safe LangGraph checkpointer backed by SQLite."""

    def __init__(self, db_path: Path | str):
        super().__init__()
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.executescript(SQLITE_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _checkpoint_tuple(
        self,
        conn: sqlite3.Connection,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
        *,
        include_parent: bool = True,
    ) -> Optional[CheckpointTuple]:
        row = conn.execute(
            "SELECT * FROM langgraph_checkpoints WHERE thread_id = ? "
            "AND checkpoint_ns = ? AND checkpoint_id = ?",
            (thread_id, checkpoint_ns, checkpoint_id),
        ).fetchone()
        if row is None:
            return None
        checkpoint: Checkpoint = self.serde.loads_typed(
            self._typed_blob(row["checkpoint"])
        )
        metadata = self.serde.loads_typed(self._typed_blob(row["metadata"]))
        writes = self._load_writes(conn, thread_id, checkpoint_ns, checkpoint_id)
        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": checkpoint_id,
                }
            },
            checkpoint=checkpoint,
            metadata=metadata,
            pending_writes=writes,
            parent_config=(
                _parent_config(thread_id, checkpoint_ns, row["parent_checkpoint_id"])
                if include_parent
                else None
            ),
        )

    def _typed_blob(self, blob: Any) -> tuple[str, bytes]:
        """SQLite stores one BLOB; the first byte distinguishes type stores.

        ``serde.dumps_typed`` already returns ``(type, payload)``.  We store the
        pair with a tiny header so the standard serializer can be used
        unchanged.  Legacy rows written by early builds (raw bytes) are decoded
        as msgpack.
        """

        raw = bytes(blob)
        if raw.startswith(b"LG1:"):
            header, _, payload = raw.partition(b"\n")
            type_name = header[4:].decode("utf-8", "replace") or "msgpack"
            return type_name, payload
        return "msgpack", raw

    def _encode_typed(self, type_name: str, payload: bytes) -> bytes:
        return b"LG1:" + type_name.encode("utf-8") + b"\n" + payload

    def _load_writes(
        self, conn: sqlite3.Connection, thread_id: str, checkpoint_ns: str, checkpoint_id: str
    ) -> List[PendingWrite]:
        rows = conn.execute(
            "SELECT * FROM langgraph_checkpoint_writes WHERE thread_id = ? "
            "AND checkpoint_ns = ? AND checkpoint_id = ?",
            (thread_id, checkpoint_ns, checkpoint_id),
        ).fetchall()
        ordered = sorted(
            rows,
            key=lambda row: writes_sort_key(
                str(row["task_path"]), str(row["task_id"]), int(row["idx"])
            ),
        )
        writes: List[PendingWrite] = []
        for row in ordered:
            type_name, payload = self._typed_blob(row["value"])
            writes.append(
                (
                    str(row["task_id"]),
                    str(row["channel"]),
                    self.serde.loads_typed((type_name, payload)),
                )
            )
        return writes

    def get_tuple(self, config: Mapping[str, Any]) -> Optional[CheckpointTuple]:
        thread_id = _config_value(config, "thread_id")
        checkpoint_ns = _config_value(config, "checkpoint_ns")
        checkpoint_id = get_checkpoint_id(config)
        if not thread_id:
            return None
        with self._lock, self._connect() as conn:
            if checkpoint_id:
                return self._checkpoint_tuple(
                    conn, thread_id, checkpoint_ns, str(checkpoint_id)
                )
            row = conn.execute(
                "SELECT checkpoint_id FROM langgraph_checkpoints WHERE thread_id = ? "
                "AND checkpoint_ns = ? ORDER BY checkpoint_id DESC LIMIT 1",
                (thread_id, checkpoint_ns),
            ).fetchone()
            if row is None:
                return None
            return self._checkpoint_tuple(
                conn, thread_id, checkpoint_ns, str(row["checkpoint_id"])
            )

    def list(
        self,
        config: Optional[Mapping[str, Any]],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[Mapping[str, Any]] = None,
        limit: Optional[int] = None,
    ) -> Iterator[CheckpointTuple]:
        thread_id = _config_value(config, "thread_id") if config else ""
        checkpoint_ns = (
            _config_value(config, "checkpoint_ns") if config else ""
        )
        checkpoint_filter = get_checkpoint_id(config) if config else None
        before_id = get_checkpoint_id(before) if before else None
        remaining = limit
        with self._lock, self._connect() as conn:
            clauses = []
            params: List[Any] = []
            if thread_id:
                clauses.append("thread_id = ?")
                params.append(thread_id)
            if checkpoint_ns:
                clauses.append("checkpoint_ns = ?")
                params.append(checkpoint_ns)
            if checkpoint_filter:
                clauses.append("checkpoint_id = ?")
                params.append(str(checkpoint_filter))
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                "SELECT * FROM langgraph_checkpoints "
                f"{where} ORDER BY checkpoint_id DESC",
                tuple(params),
            ).fetchall()
            for row in rows:
                checkpoint_id = str(row["checkpoint_id"])
                if before_id and checkpoint_id >= str(before_id):
                    continue
                if filter:
                    metadata = self.serde.loads_typed(
                        self._typed_blob(row["metadata"])
                    )
                    if not all(
                        metadata.get(key) == value
                        for key, value in filter.items()
                    ):
                        continue
                if remaining is not None and remaining <= 0:
                    break
                if remaining is not None:
                    remaining -= 1
                yield self._checkpoint_tuple(
                    conn,
                    str(row["thread_id"]),
                    str(row["checkpoint_ns"]),
                    checkpoint_id,
                )

    def put(
        self,
        config: Mapping[str, Any],
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> Dict[str, Any]:
        del new_versions  # complete checkpoint values are stored directly
        thread_id = _config_value(config, "thread_id")
        checkpoint_ns = _config_value(config, "checkpoint_ns")
        checkpoint_id = str(checkpoint["id"])
        parent_checkpoint_id = _config_value(config, "checkpoint_id") or None
        checkpoint_type, checkpoint_payload = self.serde.dumps_typed(checkpoint)
        metadata_type, metadata_payload = self.serde.dumps_typed(
            get_checkpoint_metadata(config, metadata)
        )
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO langgraph_checkpoints "
                "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
                "checkpoint, metadata, created_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id) DO UPDATE SET "
                "parent_checkpoint_id=excluded.parent_checkpoint_id, "
                "checkpoint=excluded.checkpoint, metadata=excluded.metadata",
                (
                    thread_id,
                    checkpoint_ns,
                    checkpoint_id,
                    parent_checkpoint_id,
                    self._encode_typed(checkpoint_type, checkpoint_payload),
                    self._encode_typed(metadata_type, metadata_payload),
                    time.time(),
                ),
            )
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    def put_writes(
        self,
        config: Mapping[str, Any],
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id = _config_value(config, "thread_id")
        checkpoint_ns = _config_value(config, "checkpoint_ns")
        checkpoint_id = _config_value(config, "checkpoint_id")
        if not checkpoint_id:
            raise ValueError("checkpoint_id is required to store writes")
        with self._lock, self._connect() as conn:
            for index, (channel, value) in enumerate(writes):
                write_index = WRITES_IDX_MAP.get(channel, index)
                type_name, payload = self.serde.dumps_typed(value)
                if write_index >= 0:
                    conn.execute(
                        "INSERT INTO langgraph_checkpoint_writes "
                        "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, "
                        "channel, type, value, task_path) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id, "
                        "task_id, idx) DO NOTHING",
                        (
                            thread_id,
                            checkpoint_ns,
                            checkpoint_id,
                            str(task_id),
                            int(write_index),
                            str(channel),
                            type_name,
                            self._encode_typed(type_name, payload),
                            str(task_path),
                        ),
                    )
                else:
                    conn.execute(
                        "INSERT INTO langgraph_checkpoint_writes "
                        "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, "
                        "channel, type, value, task_path) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            thread_id,
                            checkpoint_ns,
                            checkpoint_id,
                            str(task_id),
                            int(write_index),
                            str(channel),
                            type_name,
                            self._encode_typed(type_name, payload),
                            str(task_path),
                        ),
                    )

    def delete_thread(self, thread_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM langgraph_checkpoint_writes WHERE thread_id = ?",
                (str(thread_id),),
            )
            conn.execute(
                "DELETE FROM langgraph_checkpoints WHERE thread_id = ?",
                (str(thread_id),),
            )

    def copy_thread(self, source_thread_id: str, target_thread_id: str) -> None:
        source = str(source_thread_id)
        target = str(target_thread_id)
        if source == target:
            return
        with self._lock, self._connect() as conn:
            checkpoints = conn.execute(
                "SELECT * FROM langgraph_checkpoints WHERE thread_id = ?",
                (source,),
            ).fetchall()
            for row in checkpoints:
                conn.execute(
                    "INSERT OR REPLACE INTO langgraph_checkpoints "
                    "(thread_id, checkpoint_ns, checkpoint_id, "
                    "parent_checkpoint_id, checkpoint, metadata, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        target,
                        row["checkpoint_ns"],
                        row["checkpoint_id"],
                        row["parent_checkpoint_id"],
                        row["checkpoint"],
                        row["metadata"],
                        row["created_at"],
                    ),
                )
            writes = conn.execute(
                "SELECT * FROM langgraph_checkpoint_writes WHERE thread_id = ?",
                (source,),
            ).fetchall()
            for row in writes:
                conn.execute(
                    "INSERT OR REPLACE INTO langgraph_checkpoint_writes "
                    "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, "
                    "channel, type, value, task_path) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        target,
                        row["checkpoint_ns"],
                        row["checkpoint_id"],
                        row["task_id"],
                        row["idx"],
                        row["channel"],
                        row["type"],
                        row["value"],
                        row["task_path"],
                    ),
                )

    def prune(
        self,
        thread_ids: Sequence[str],
        *,
        strategy: str = "keep_latest",
    ) -> None:
        if strategy not in {"keep_latest", "delete"}:
            raise ValueError(f"unsupported prune strategy {strategy!r}")
        for thread_id in thread_ids:
            if strategy == "delete":
                self.delete_thread(thread_id)
                continue
            with self._lock, self._connect() as conn:
                namespaces = conn.execute(
                    "SELECT DISTINCT checkpoint_ns FROM langgraph_checkpoints "
                    "WHERE thread_id = ?",
                    (str(thread_id),),
                ).fetchall()
                for namespace_row in namespaces:
                    checkpoint_ns = str(namespace_row["checkpoint_ns"])
                    latest = conn.execute(
                        "SELECT checkpoint_id FROM langgraph_checkpoints "
                        "WHERE thread_id = ? AND checkpoint_ns = ? "
                        "ORDER BY checkpoint_id DESC LIMIT 1",
                        (str(thread_id), checkpoint_ns),
                    ).fetchone()
                    if latest is None:
                        continue
                    conn.execute(
                        "DELETE FROM langgraph_checkpoint_writes WHERE thread_id = ? "
                        "AND checkpoint_ns = ? AND checkpoint_id != ?",
                        (str(thread_id), checkpoint_ns, str(latest["checkpoint_id"])),
                    )
                    conn.execute(
                        "DELETE FROM langgraph_checkpoints WHERE thread_id = ? "
                        "AND checkpoint_ns = ? AND checkpoint_id != ?",
                        (str(thread_id), checkpoint_ns, str(latest["checkpoint_id"])),
                    )

    async def aget_tuple(self, config: Mapping[str, Any]) -> Optional[CheckpointTuple]:
        return self.get_tuple(config)

    async def alist(
        self,
        config: Optional[Mapping[str, Any]],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[Mapping[str, Any]] = None,
        limit: Optional[int] = None,
    ):
        for item in self.list(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(
        self,
        config: Mapping[str, Any],
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> Dict[str, Any]:
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: Mapping[str, Any],
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        return self.put_writes(config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        return self.delete_thread(thread_id)


class PostgresCheckpointSaver(SQLiteCheckpointSaver):
    """PostgreSQL checkpoint saver sharing the SQLite tuple logic.

    Only connection handling and the small SQL dialect differences are
    overridden.  The public behaviour is identical, so the same tests run
    against both backends when ``TEST_DATABASE_URL`` is configured.
    """

    def __init__(self, dsn: str, *, schema: str = "public"):
        if psycopg is None:  # pragma: no cover - dependency guard
            raise RuntimeError(
                "psycopg is required for the PostgreSQL checkpoint saver"
            )
        self.dsn = str(dsn)
        if not self.dsn:
            raise ValueError("a PostgreSQL DSN is required")
        safe_schema = "".join(
            character for character in str(schema) if character.isalnum() or character == "_"
        ) or "public"
        self.schema = safe_schema
        # Do not call SQLiteCheckpointSaver.__init__ (it expects a path), but
        # the shared query logic still requires the re-entrant lock it creates.
        self._lock = threading.RLock()
        BaseCheckpointSaver.__init__(self)
        with self._connect() as conn:
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
            conn.execute(f'SET search_path TO "{self.schema}"')
            for statement in POSTGRES_SCHEMA.split(";"):
                if statement.strip():
                    conn.execute(statement)

    @contextmanager
    def _connect(self):
        if psycopg is None:  # pragma: no cover
            raise RuntimeError("psycopg is not installed")
        conn = psycopg.connect(
            self.dsn,
            row_factory=dict_row,
            options=f'-c search_path="{getattr(self, "schema", "public")}"',
        )
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _typed_blob(self, blob: Any) -> tuple[str, bytes]:
        return super()._typed_blob(blob)

    def _load_writes(
        self, conn: Any, thread_id: str, checkpoint_ns: str, checkpoint_id: str
    ) -> List[PendingWrite]:
        rows = conn.execute(
            "SELECT * FROM langgraph_checkpoint_writes WHERE thread_id = %s "
            "AND checkpoint_ns = %s AND checkpoint_id = %s",
            (thread_id, checkpoint_ns, checkpoint_id),
        ).fetchall()
        ordered = sorted(
            rows,
            key=lambda row: writes_sort_key(
                str(row["task_path"]), str(row["task_id"]), int(row["idx"])
            ),
        )
        writes: List[PendingWrite] = []
        for row in ordered:
            type_name, payload = self._typed_blob(row["value"])
            writes.append(
                (
                    str(row["task_id"]),
                    str(row["channel"]),
                    self.serde.loads_typed((type_name, payload)),
                )
            )
        return writes

    def get_tuple(self, config: Mapping[str, Any]) -> Optional[CheckpointTuple]:
        thread_id = _config_value(config, "thread_id")
        checkpoint_ns = _config_value(config, "checkpoint_ns")
        checkpoint_id = get_checkpoint_id(config)
        if not thread_id:
            return None
        with self._lock, self._connect() as conn:
            if checkpoint_id:
                return self._checkpoint_tuple(
                    conn, thread_id, checkpoint_ns, str(checkpoint_id)
                )
            row = conn.execute(
                "SELECT checkpoint_id FROM langgraph_checkpoints WHERE thread_id = %s "
                "AND checkpoint_ns = %s ORDER BY checkpoint_id DESC LIMIT 1",
                (thread_id, checkpoint_ns),
            ).fetchone()
            if row is None:
                return None
            return self._checkpoint_tuple(
                conn, thread_id, checkpoint_ns, str(row["checkpoint_id"])
            )

    def _checkpoint_tuple(
        self,
        conn: Any,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
        *,
        include_parent: bool = True,
    ) -> Optional[CheckpointTuple]:
        row = conn.execute(
            "SELECT * FROM langgraph_checkpoints WHERE thread_id = %s "
            "AND checkpoint_ns = %s AND checkpoint_id = %s",
            (thread_id, checkpoint_ns, checkpoint_id),
        ).fetchone()
        if row is None:
            return None
        checkpoint = self.serde.loads_typed(self._typed_blob(row["checkpoint"]))
        metadata = self.serde.loads_typed(self._typed_blob(row["metadata"]))
        writes = self._load_writes(conn, thread_id, checkpoint_ns, checkpoint_id)
        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": checkpoint_id,
                }
            },
            checkpoint=checkpoint,
            metadata=metadata,
            pending_writes=writes,
            parent_config=(
                _parent_config(thread_id, checkpoint_ns, row["parent_checkpoint_id"])
                if include_parent
                else None
            ),
        )

    def list(
        self,
        config: Optional[Mapping[str, Any]],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[Mapping[str, Any]] = None,
        limit: Optional[int] = None,
    ) -> Iterator[CheckpointTuple]:
        thread_id = _config_value(config, "thread_id") if config else ""
        checkpoint_ns = _config_value(config, "checkpoint_ns") if config else ""
        checkpoint_filter = get_checkpoint_id(config) if config else None
        before_id = get_checkpoint_id(before) if before else None
        remaining = limit
        with self._lock, self._connect() as conn:
            clauses = []
            params: List[Any] = []
            if thread_id:
                clauses.append("thread_id = %s")
                params.append(thread_id)
            if checkpoint_ns:
                clauses.append("checkpoint_ns = %s")
                params.append(checkpoint_ns)
            if checkpoint_filter:
                clauses.append("checkpoint_id = %s")
                params.append(str(checkpoint_filter))
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                "SELECT * FROM langgraph_checkpoints "
                f"{where} ORDER BY checkpoint_id DESC",
                tuple(params),
            ).fetchall()
            for row in rows:
                checkpoint_id = str(row["checkpoint_id"])
                if before_id and checkpoint_id >= str(before_id):
                    continue
                if filter:
                    metadata = self.serde.loads_typed(
                        self._typed_blob(row["metadata"])
                    )
                    if not all(
                        metadata.get(key) == value for key, value in filter.items()
                    ):
                        continue
                if remaining is not None and remaining <= 0:
                    break
                if remaining is not None:
                    remaining -= 1
                yield self._checkpoint_tuple(
                    conn,
                    str(row["thread_id"]),
                    str(row["checkpoint_ns"]),
                    checkpoint_id,
                )

    def put(
        self,
        config: Mapping[str, Any],
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> Dict[str, Any]:
        del new_versions
        thread_id = _config_value(config, "thread_id")
        checkpoint_ns = _config_value(config, "checkpoint_ns")
        checkpoint_id = str(checkpoint["id"])
        parent_checkpoint_id = _config_value(config, "checkpoint_id") or None
        checkpoint_type, checkpoint_payload = self.serde.dumps_typed(checkpoint)
        metadata_type, metadata_payload = self.serde.dumps_typed(
            get_checkpoint_metadata(config, metadata)
        )
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO langgraph_checkpoints "
                "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
                "checkpoint, metadata, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id) DO UPDATE SET "
                "parent_checkpoint_id=excluded.parent_checkpoint_id, "
                "checkpoint=excluded.checkpoint, metadata=excluded.metadata",
                (
                    thread_id,
                    checkpoint_ns,
                    checkpoint_id,
                    parent_checkpoint_id,
                    self._encode_typed(checkpoint_type, checkpoint_payload),
                    self._encode_typed(metadata_type, metadata_payload),
                    time.time(),
                ),
            )
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    def put_writes(
        self,
        config: Mapping[str, Any],
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id = _config_value(config, "thread_id")
        checkpoint_ns = _config_value(config, "checkpoint_ns")
        checkpoint_id = _config_value(config, "checkpoint_id")
        if not checkpoint_id:
            raise ValueError("checkpoint_id is required to store writes")
        with self._lock, self._connect() as conn:
            for index, (channel, value) in enumerate(writes):
                write_index = WRITES_IDX_MAP.get(channel, index)
                type_name, payload = self.serde.dumps_typed(value)
                if write_index >= 0:
                    conn.execute(
                        "INSERT INTO langgraph_checkpoint_writes "
                        "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, "
                        "channel, type, value, task_path) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id, "
                        "task_id, idx) DO NOTHING",
                        (
                            thread_id,
                            checkpoint_ns,
                            checkpoint_id,
                            str(task_id),
                            int(write_index),
                            str(channel),
                            type_name,
                            self._encode_typed(type_name, payload),
                            str(task_path),
                        ),
                    )
                else:
                    conn.execute(
                        "INSERT INTO langgraph_checkpoint_writes "
                        "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, "
                        "channel, type, value, task_path) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            thread_id,
                            checkpoint_ns,
                            checkpoint_id,
                            str(task_id),
                            int(write_index),
                            str(channel),
                            type_name,
                            self._encode_typed(type_name, payload),
                            str(task_path),
                        ),
                    )

    def delete_thread(self, thread_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM langgraph_checkpoint_writes WHERE thread_id = %s",
                (str(thread_id),),
            )
            conn.execute(
                "DELETE FROM langgraph_checkpoints WHERE thread_id = %s",
                (str(thread_id),),
            )

    def copy_thread(self, source_thread_id: str, target_thread_id: str) -> None:
        source = str(source_thread_id)
        target = str(target_thread_id)
        if source == target:
            return
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO langgraph_checkpoints "
                "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
                "checkpoint, metadata, created_at) "
                "SELECT %s, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
                "checkpoint, metadata, created_at FROM langgraph_checkpoints "
                "WHERE thread_id = %s "
                "ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id) DO NOTHING",
                (target, source),
            )
            conn.execute(
                "INSERT INTO langgraph_checkpoint_writes "
                "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, "
                "type, value, task_path) "
                "SELECT %s, checkpoint_ns, checkpoint_id, task_id, idx, channel, "
                "type, value, task_path FROM langgraph_checkpoint_writes "
                "WHERE thread_id = %s "
                "ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id, task_id, idx) "
                "DO NOTHING",
                (target, source),
            )

    def prune(
        self,
        thread_ids: Sequence[str],
        *,
        strategy: str = "keep_latest",
    ) -> None:
        if strategy not in {"keep_latest", "delete"}:
            raise ValueError(f"unsupported prune strategy {strategy!r}")
        for thread_id in thread_ids:
            if strategy == "delete":
                self.delete_thread(thread_id)
                continue
            with self._lock, self._connect() as conn:
                namespaces = conn.execute(
                    "SELECT DISTINCT checkpoint_ns FROM langgraph_checkpoints "
                    "WHERE thread_id = %s",
                    (str(thread_id),),
                ).fetchall()
                for namespace_row in namespaces:
                    checkpoint_ns = str(namespace_row["checkpoint_ns"])
                    latest = conn.execute(
                        "SELECT checkpoint_id FROM langgraph_checkpoints "
                        "WHERE thread_id = %s AND checkpoint_ns = %s "
                        "ORDER BY checkpoint_id DESC LIMIT 1",
                        (str(thread_id), checkpoint_ns),
                    ).fetchone()
                    if latest is None:
                        continue
                    conn.execute(
                        "DELETE FROM langgraph_checkpoint_writes WHERE thread_id = %s "
                        "AND checkpoint_ns = %s AND checkpoint_id != %s",
                        (str(thread_id), checkpoint_ns, str(latest["checkpoint_id"])),
                    )
                    conn.execute(
                        "DELETE FROM langgraph_checkpoints WHERE thread_id = %s "
                        "AND checkpoint_ns = %s AND checkpoint_id != %s",
                        (str(thread_id), checkpoint_ns, str(latest["checkpoint_id"])),
                    )


def default_sqlite_checkpoint_path() -> Path:
    configured = os.getenv("NEXUS_CHECKPOINT_DB") or os.getenv("SUPPORT_CHECKPOINT_DB")
    if configured:
        return Path(configured).expanduser().resolve()
    db_path = os.getenv("SUPPORT_DB_PATH")
    if db_path:
        path = Path(db_path).expanduser().resolve()
        return path.with_name(path.stem + "_checkpoints.db")
    return Path(__file__).resolve().parents[2] / "support_checkpoints.db"


def checkpoint_backend_from_env() -> str:
    configured = (
        os.getenv("NEXUS_CHECKPOINT_BACKEND") or os.getenv("CHECKPOINT_BACKEND") or ""
    ).strip().lower()
    if configured:
        return configured
    if os.getenv("NEXUS_CHECKPOINT_DSN") or os.getenv("DATABASE_URL"):
        return "postgres"
    return "sqlite"


def create_checkpointer(
    backend: Optional[str] = None,
    *,
    sqlite_path: Optional[Path | str] = None,
    postgres_dsn: Optional[str] = None,
    schema: str = "public",
) -> BaseCheckpointSaver:
    """Create a durable checkpointer from explicit arguments or environment.

    ``memory`` is available only for tests and explicitly ephemeral runs; the
    production entry point always selects SQLite or PostgreSQL.
    """

    selected = (backend or checkpoint_backend_from_env()).strip().lower()
    if selected in {"sqlite", "local"}:
        path = Path(sqlite_path).expanduser() if sqlite_path else default_sqlite_checkpoint_path()
        return SQLiteCheckpointSaver(path)
    if selected in {"postgres", "postgresql", "pg"}:
        dsn = postgres_dsn or os.getenv("NEXUS_CHECKPOINT_DSN") or os.getenv("DATABASE_URL")
        if not dsn:
            raise RuntimeError(
                "PostgreSQL checkpointing requires NEXUS_CHECKPOINT_DSN or DATABASE_URL"
            )
        return PostgresCheckpointSaver(dsn, schema=schema)
    if selected in {"memory", "inmemory"}:
        from langgraph.checkpoint.memory import InMemorySaver

        return InMemorySaver()
    raise ValueError(f"unknown checkpoint backend {selected!r}")


def checkpoint_status(checkpointer: Any) -> Dict[str, Any]:
    """Return a secret-free health description for readiness endpoints."""

    if checkpointer is None:
        return {"enabled": False, "backend": "none"}
    if isinstance(checkpointer, PostgresCheckpointSaver):
        return {
            "enabled": True,
            "backend": "postgres",
            "durable": True,
            "schema": checkpointer.schema,
        }
    if isinstance(checkpointer, SQLiteCheckpointSaver):
        return {
            "enabled": True,
            "backend": "sqlite",
            "durable": True,
            "path": str(checkpointer.db_path),
        }
    return {
        "enabled": True,
        "backend": type(checkpointer).__name__,
        "durable": False,
    }


def new_thread_id(prefix: str = "thread") -> str:
    return f"{prefix}-{uuid.uuid4().hex}"
