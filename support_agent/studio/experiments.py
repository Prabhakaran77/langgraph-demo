"""Access-scoped experiment records and downstream-staleness comparison.

Experiments are stored in the existing SQLite database. Every record belongs
to one caller access fingerprint; listing, reading, and deleting are scoped to
that fingerprint so one caller can never see another caller's experiments.
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..db import db_connection
from ..rag.access import RetrievalAccess, ensure_retrieval_access

MAX_PAYLOAD_CHARS = 64_000
EXPERIMENT_KINDS = {"chunking", "embedding", "retrieval", "pipeline"}
EXPERIMENT_STATUSES = {"completed", "partial", "failed"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS studio_experiments (
    id                 TEXT PRIMARY KEY,
    access_fingerprint TEXT NOT NULL,
    name               TEXT NOT NULL,
    kind               TEXT NOT NULL,
    document_id        TEXT NOT NULL DEFAULT '',
    document_title     TEXT NOT NULL DEFAULT '',
    config             TEXT NOT NULL DEFAULT '{}',
    metrics            TEXT NOT NULL DEFAULT '{}',
    status             TEXT NOT NULL DEFAULT 'completed',
    error              TEXT NOT NULL DEFAULT '',
    created_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_studio_experiments_access
    ON studio_experiments(access_fingerprint, created_at DESC);
"""

# Which saved configuration keys identify each pipeline stage. A change to a
# stage invalidates that stage and everything downstream of it.
STAGE_CONFIG_KEYS: Dict[str, Sequence[str]] = {
    "chunking": ("chunking",),
    "embedding": ("embedding",),
    "vector_store": ("vector_store", "index"),
    "retrieval": ("retrieval", "top_k", "k", "search"),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(value: Optional[Mapping[str, Any]], label: str) -> str:
    if value is None:
        return "{}"
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    try:
        text = json.dumps(dict(value), sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be JSON serializable") from exc
    if len(text) > MAX_PAYLOAD_CHARS:
        raise ValueError(
            f"{label} exceeds the {MAX_PAYLOAD_CHARS}-character limit"
        )
    return text


def _loads(value: Any) -> Dict[str, Any]:
    try:
        parsed = json.loads(str(value or "{}"))
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


class ExperimentStore:
    """SQLite-backed experiment records scoped by access fingerprint."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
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
                conn.executescript(SCHEMA)
            self._ready = True

    @staticmethod
    def _public(row: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "kind": str(row["kind"]),
            "document_id": str(row["document_id"]),
            "document_title": str(row["document_title"]),
            "config": _loads(row["config"]),
            "metrics": _loads(row["metrics"]),
            "status": str(row["status"]),
            "error": str(row["error"]),
            "created_at": str(row["created_at"]),
            "durable": True,
        }

    def save(
        self,
        access: RetrievalAccess,
        *,
        name: str,
        kind: str,
        document_id: str = "",
        document_title: str = "",
        config: Optional[Mapping[str, Any]] = None,
        metrics: Optional[Mapping[str, Any]] = None,
        status: str = "completed",
        error: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        clean_name = str(name or "").strip()
        if not clean_name or len(clean_name) > 120:
            raise ValueError("name must be 1-120 characters")
        clean_kind = str(kind or "").strip().lower()
        if clean_kind not in EXPERIMENT_KINDS:
            raise ValueError(
                "kind must be chunking, embedding, retrieval, or pipeline"
            )
        clean_status = str(status or "").strip().lower()
        if clean_status not in EXPERIMENT_STATUSES:
            raise ValueError("status must be completed, partial, or failed")
        record = {
            "id": f"exp_{uuid.uuid4().hex}",
            "access_fingerprint": access.fingerprint(),
            "name": clean_name,
            "kind": clean_kind,
            "document_id": str(document_id or "")[:160],
            "document_title": str(document_title or "")[:200],
            "config": _dump(config, "config"),
            "metrics": _dump(metrics, "metrics"),
            "status": clean_status,
            "error": str(error or "")[:2000],
            "created_at": _now_iso(),
        }
        self._ensure()
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO studio_experiments "
                "(id, access_fingerprint, name, kind, document_id, "
                "document_title, config, metrics, status, error, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record["id"],
                    record["access_fingerprint"],
                    record["name"],
                    record["kind"],
                    record["document_id"],
                    record["document_title"],
                    record["config"],
                    record["metrics"],
                    record["status"],
                    record["error"],
                    record["created_at"],
                ),
            )
        return self._public(record)

    def list_for_access(
        self,
        access_fingerprint: str,
        *,
        limit: int = 50,
        kind: Optional[str] = None,
        document_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return []
        self._ensure()
        limit = max(1, min(200, int(limit)))
        sql = "SELECT * FROM studio_experiments WHERE access_fingerprint = ?"
        params: List[Any] = [fingerprint]
        if kind:
            sql += " AND kind = ?"
            params.append(str(kind))
        clean_document_id = str(document_id or "").strip()
        if clean_document_id:
            sql += " AND document_id = ?"
            params.append(clean_document_id)
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(limit)
        with db_connection(self.db_path) as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._public(row) for row in rows]

    def get_for_access(
        self, experiment_id: str, access_fingerprint: str
    ) -> Optional[Dict[str, Any]]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return None
        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM studio_experiments "
                "WHERE id = ? AND access_fingerprint = ?",
                (str(experiment_id), fingerprint),
            ).fetchone()
        return self._public(row) if row is not None else None

    def delete_for_access(self, experiment_id: str, access_fingerprint: str) -> bool:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return False
        self._ensure()
        with db_connection(self.db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM studio_experiments "
                "WHERE id = ? AND access_fingerprint = ?",
                (str(experiment_id), fingerprint),
            )
        return cursor.rowcount > 0

    def delete_all_for_access(self, access_fingerprint: str) -> int:
        """Delete every saved experiment belonging to one caller fingerprint."""

        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return 0
        self._ensure()
        with db_connection(self.db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM studio_experiments WHERE access_fingerprint = ?",
                (fingerprint,),
            )
        return int(cursor.rowcount or 0)

    def count_for_access(self, access_fingerprint: str) -> int:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return 0
        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM studio_experiments "
                "WHERE access_fingerprint = ?",
                (fingerprint,),
            ).fetchone()
        return int(row["total"] or 0) if row is not None else 0


def _section(config: Mapping[str, Any], keys: Sequence[str]) -> Dict[str, Any]:
    return {key: config[key] for key in keys if key in config}


def compare_experiments(
    left: Mapping[str, Any], right: Mapping[str, Any]
) -> Dict[str, Any]:
    """Compare two experiment records and flag stale downstream stages."""

    left_config = left.get("config") or {}
    right_config = right.get("config") or {}
    changed = {
        stage: _section(left_config, keys) != _section(right_config, keys)
        for stage, keys in STAGE_CONFIG_KEYS.items()
    }
    stale: List[str] = []
    if changed["chunking"]:
        stale = ["chunking", "embedding", "index", "retrieval"]
    elif changed["embedding"]:
        stale = ["embedding", "index", "retrieval"]
    elif changed["vector_store"]:
        stale = ["index", "retrieval"]
    elif changed["retrieval"]:
        stale = ["retrieval"]
    changed_labels = [
        stage
        for stage in ("chunking", "embedding", "vector_store", "retrieval")
        if changed[stage]
    ]
    if not changed_labels:
        summary = "Configurations match; only the recorded results differ."
    else:
        summary = (
            f"Changed: {', '.join(changed_labels)}. "
            f"Stale downstream stages: {', '.join(stale)}."
        )
    return {
        "left": dict(left),
        "right": dict(right),
        "same_document": str(left.get("document_id") or "")
        == str(right.get("document_id") or ""),
        "changed": changed,
        "stale_downstream": stale,
        "requires_reprocessing": bool(stale),
        "summary": summary,
    }
