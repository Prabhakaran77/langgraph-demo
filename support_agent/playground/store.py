"""Access-scoped SQLite persistence for Playground experiments and runs.

Every query is filtered by the authenticated caller's access fingerprint. The
store never accepts a caller-supplied fingerprint: the service derives it from
the validated :class:`RetrievalAccess` object.
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from ..db import db_connection
from ..rag.access import RetrievalAccess, ensure_retrieval_access
from .common import PROGRESS_STEPS, now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS playground_experiments (
    id                 TEXT PRIMARY KEY,
    access_fingerprint TEXT NOT NULL,
    lab_id             TEXT NOT NULL,
    name               TEXT NOT NULL,
    description        TEXT NOT NULL DEFAULT '',
    config             TEXT NOT NULL DEFAULT '{}',
    tags               TEXT NOT NULL DEFAULT '[]',
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_playground_experiments_access
    ON playground_experiments(access_fingerprint, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_playground_experiments_lab
    ON playground_experiments(access_fingerprint, lab_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS playground_runs (
    id                 TEXT PRIMARY KEY,
    access_fingerprint TEXT NOT NULL,
    lab_id             TEXT NOT NULL,
    experiment_id      TEXT NOT NULL DEFAULT '',
    name               TEXT NOT NULL DEFAULT '',
    config             TEXT NOT NULL DEFAULT '{}',
    status             TEXT NOT NULL DEFAULT 'queued',
    result             TEXT NOT NULL DEFAULT '',
    summary            TEXT NOT NULL DEFAULT '',
    metrics            TEXT NOT NULL DEFAULT '{}',
    primary_metric     TEXT NOT NULL DEFAULT '{}',
    evaluation_score   REAL,
    evaluation_passed  INTEGER,
    error              TEXT NOT NULL DEFAULT '',
    job_id             TEXT NOT NULL DEFAULT '',
    trigger            TEXT NOT NULL DEFAULT 'manual',
    duration_ms        REAL NOT NULL DEFAULT 0,
    lineage            TEXT NOT NULL DEFAULT '{}',
    created_at         TEXT NOT NULL,
    started_at         TEXT NOT NULL DEFAULT '',
    finished_at        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_playground_runs_access
    ON playground_runs(access_fingerprint, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_playground_runs_lab
    ON playground_runs(access_fingerprint, lab_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_playground_runs_experiment
    ON playground_runs(access_fingerprint, experiment_id, created_at DESC);

CREATE TABLE IF NOT EXISTS playground_progress (
    access_fingerprint TEXT NOT NULL,
    lab_id             TEXT NOT NULL,
    step               TEXT NOT NULL,
    completions        INTEGER NOT NULL DEFAULT 1,
    first_completed_at TEXT NOT NULL,
    last_completed_at  TEXT NOT NULL,
    PRIMARY KEY (access_fingerprint, lab_id, step)
);
CREATE INDEX IF NOT EXISTS idx_playground_progress_access
    ON playground_progress(access_fingerprint, lab_id);
"""

RUN_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")


def _dump(value: Any, *, label: str) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} is not JSON serializable") from exc


def _loads(text: Any, fallback: Any) -> Any:
    if text is None or text == "":
        return fallback
    try:
        return json.loads(str(text))
    except (TypeError, ValueError):
        return fallback


class PlaygroundStore:
    """SQLite-backed experiments, runs, and learning progress."""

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
                conn.executescript(SCHEMA)
                columns = {
                    str(row[1])
                    for row in conn.execute(
                        "PRAGMA table_info(playground_runs)"
                    ).fetchall()
                }
                if "lineage" not in columns:
                    conn.execute(
                        "ALTER TABLE playground_runs "
                        "ADD COLUMN lineage TEXT NOT NULL DEFAULT '{}'"
                    )
            self._ready = True

    # -- experiments -------------------------------------------------------
    @staticmethod
    def _experiment_public(row: Mapping[str, Any]) -> Dict[str, Any]:
        tags = _loads(row["tags"], [])
        return {
            "id": str(row["id"]),
            "lab_id": str(row["lab_id"]),
            "name": str(row["name"]),
            "description": str(row["description"] or ""),
            "config": _loads(row["config"], {}),
            "tags": [str(item) for item in tags] if isinstance(tags, list) else [],
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "durable": True,
        }

    def create_experiment(
        self,
        access: RetrievalAccess,
        *,
        lab_id: str,
        name: str,
        description: str,
        config: Mapping[str, Any],
        tags: Sequence[str],
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._ensure()
        timestamp = now_iso()
        record = {
            "id": f"pg_exp_{uuid.uuid4().hex}",
            "access_fingerprint": access.fingerprint(),
            "lab_id": lab_id,
            "name": name,
            "description": description,
            "config": _dump(dict(config), label="config"),
            "tags": _dump(list(tags), label="tags"),
            "created_at": timestamp,
            "updated_at": timestamp,
        }
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO playground_experiments "
                "(id, access_fingerprint, lab_id, name, description, config, "
                "tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record["id"],
                    record["access_fingerprint"],
                    record["lab_id"],
                    record["name"],
                    record["description"],
                    record["config"],
                    record["tags"],
                    record["created_at"],
                    record["updated_at"],
                ),
            )
        return self._experiment_public(record)

    def get_experiment(
        self, access: RetrievalAccess, experiment_id: str
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM playground_experiments "
                "WHERE id = ? AND access_fingerprint = ?",
                (str(experiment_id), access.fingerprint()),
            ).fetchone()
        return self._experiment_public(row) if row is not None else None

    def list_experiments(
        self,
        access: RetrievalAccess,
        *,
        lab_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        clauses = ["access_fingerprint = ?"]
        params: List[Any] = [access.fingerprint()]
        if lab_id:
            clauses.append("lab_id = ?")
            params.append(str(lab_id))
        params.append(max(1, min(500, int(limit))))
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM playground_experiments WHERE "
                + " AND ".join(clauses)
                + " ORDER BY updated_at DESC, id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [self._experiment_public(row) for row in rows]

    def update_experiment(
        self,
        access: RetrievalAccess,
        experiment_id: str,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        config: Optional[Mapping[str, Any]] = None,
        tags: Optional[Sequence[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        sets: List[str] = []
        params: List[Any] = []
        if name is not None:
            sets.append("name = ?")
            params.append(name)
        if description is not None:
            sets.append("description = ?")
            params.append(description)
        if config is not None:
            sets.append("config = ?")
            params.append(_dump(dict(config), label="config"))
        if tags is not None:
            sets.append("tags = ?")
            params.append(_dump(list(tags), label="tags"))
        if not sets:
            return self.get_experiment(access, experiment_id)
        sets.append("updated_at = ?")
        params.append(now_iso())
        params.extend([str(experiment_id), access.fingerprint()])
        with db_connection(self.db_path) as conn:
            cursor = conn.execute(
                "UPDATE playground_experiments SET "
                + ", ".join(sets)
                + " WHERE id = ? AND access_fingerprint = ?",
                tuple(params),
            )
        if not cursor.rowcount:
            return None
        return self.get_experiment(access, experiment_id)

    def delete_experiment(
        self, access: RetrievalAccess, experiment_id: str
    ) -> bool:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE playground_runs SET experiment_id = '' "
                "WHERE experiment_id = ? AND access_fingerprint = ?",
                (str(experiment_id), access.fingerprint()),
            )
            cursor = conn.execute(
                "DELETE FROM playground_experiments "
                "WHERE id = ? AND access_fingerprint = ?",
                (str(experiment_id), access.fingerprint()),
            )
        return bool(cursor.rowcount)

    # -- runs --------------------------------------------------------------
    @staticmethod
    def _run_public(row: Mapping[str, Any], *, include_result: bool = False) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "id": str(row["id"]),
            "lab_id": str(row["lab_id"]),
            "experiment_id": str(row["experiment_id"] or ""),
            "name": str(row["name"] or ""),
            "config": _loads(row["config"], {}),
            "status": str(row["status"]),
            "summary": str(row["summary"] or ""),
            "metrics": _loads(row["metrics"], {}),
            "primary_metric": _loads(row["primary_metric"], {}),
            "error": str(row["error"] or ""),
            "job_id": str(row["job_id"] or ""),
            "trigger": str(row["trigger"] or "manual"),
            "duration_ms": float(row["duration_ms"] or 0.0),
            "lineage": _loads(row["lineage"], {}),
            "created_at": str(row["created_at"]),
            "started_at": str(row["started_at"] or ""),
            "finished_at": str(row["finished_at"] or ""),
            "durable": True,
        }
        if row["evaluation_score"] is not None:
            payload["evaluation_score"] = float(row["evaluation_score"])
            payload["evaluation_passed"] = bool(row["evaluation_passed"])
        if include_result:
            result = _loads(row["result"], {})
            payload["result"] = result if isinstance(result, dict) else {}
        return payload

    def create_run(
        self,
        access: RetrievalAccess,
        *,
        lab_id: str,
        config: Mapping[str, Any],
        experiment_id: str = "",
        name: str = "",
        trigger: str = "manual",
        status: str = "queued",
        lineage: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._ensure()
        timestamp = now_iso()
        record = {
            "id": f"pg_run_{uuid.uuid4().hex}",
            "access_fingerprint": access.fingerprint(),
            "lab_id": lab_id,
            "experiment_id": experiment_id,
            "name": name,
            "config": _dump(dict(config), label="config"),
            "status": status if status in RUN_STATUSES else "queued",
            "result": "",
            "summary": "",
            "metrics": "{}",
            "primary_metric": "{}",
            "evaluation_score": None,
            "evaluation_passed": None,
            "error": "",
            "job_id": "",
            "trigger": trigger,
            "duration_ms": 0.0,
            "lineage": _dump(dict(lineage or {}), label="lineage"),
            "created_at": timestamp,
            "started_at": "",
            "finished_at": "",
        }
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO playground_runs "
                "(id, access_fingerprint, lab_id, experiment_id, name, config, "
                "status, result, summary, metrics, primary_metric, error, job_id, "
                "trigger, duration_ms, lineage, created_at, started_at, finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, '', '', '{}', '{}', '', '', ?, 0, ?, ?, '', '')",
                (
                    record["id"],
                    record["access_fingerprint"],
                    record["lab_id"],
                    record["experiment_id"],
                    record["name"],
                    record["config"],
                    record["status"],
                    record["trigger"],
                    record["lineage"],
                    record["created_at"],
                ),
            )
        return self._run_public(record)

    def attach_job(self, run_id: str, job_id: str) -> None:
        self._ensure()
        with db_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE playground_runs SET job_id = ? WHERE id = ?",
                (str(job_id), str(run_id)),
            )

    def mark_run_running(self, run_id: str) -> None:
        self._ensure()
        with db_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE playground_runs SET status = 'running', "
                "started_at = CASE WHEN started_at = '' THEN ? ELSE started_at END "
                "WHERE id = ? AND status IN ('queued', 'running')",
                (now_iso(), str(run_id)),
            )

    def complete_run(
        self,
        run_id: str,
        *,
        result: Mapping[str, Any],
        duration_ms: float,
    ) -> None:
        self._ensure()
        metrics = result.get("metrics") if isinstance(result, Mapping) else {}
        primary = result.get("primary_metric") if isinstance(result, Mapping) else {}
        evaluation = result.get("evaluation") if isinstance(result, Mapping) else {}
        summary = str(result.get("summary") or "") if isinstance(result, Mapping) else ""
        score = evaluation.get("score") if isinstance(evaluation, Mapping) else None
        passed = evaluation.get("passed") if isinstance(evaluation, Mapping) else None
        timestamp = now_iso()
        with db_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE playground_runs SET status = 'succeeded', result = ?, "
                "summary = ?, metrics = ?, primary_metric = ?, "
                "evaluation_score = ?, evaluation_passed = ?, error = '', "
                "duration_ms = ?, started_at = CASE WHEN started_at = '' THEN ? "
                "ELSE started_at END, finished_at = ? WHERE id = ?",
                (
                    _dump(dict(result), label="result"),
                    summary[:600],
                    _dump(metrics if isinstance(metrics, Mapping) else {}, label="metrics"),
                    _dump(primary if isinstance(primary, Mapping) else {}, label="primary_metric"),
                    float(score) if isinstance(score, (int, float)) else None,
                    int(bool(passed)) if passed is not None else None,
                    round(float(duration_ms), 3),
                    timestamp,
                    timestamp,
                    str(run_id),
                ),
            )

    def fail_run(
        self,
        run_id: str,
        *,
        error: str,
        duration_ms: Optional[float] = None,
        cancelled: bool = False,
    ) -> None:
        self._ensure()
        timestamp = now_iso()
        with db_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE playground_runs SET status = ?, error = ?, "
                "started_at = CASE WHEN started_at = '' THEN ? ELSE started_at END, "
                "finished_at = ?, duration_ms = COALESCE(?, duration_ms) "
                "WHERE id = ? AND status IN ('queued', 'running')",
                (
                    "cancelled" if cancelled else "failed",
                    str(error or "Playground run failed.")[:1000],
                    timestamp,
                    timestamp,
                    round(float(duration_ms), 3) if duration_ms is not None else None,
                    str(run_id),
                ),
            )

    def get_run(
        self, access: RetrievalAccess, run_id: str, *, include_result: bool = True
    ) -> Optional[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM playground_runs WHERE id = ? AND access_fingerprint = ?",
                (str(run_id), access.fingerprint()),
            ).fetchone()
        if row is None:
            return None
        return self._run_public(row, include_result=include_result)

    def get_run_internal(self, run_id: str) -> Optional[Dict[str, Any]]:
        """Internal lookup used by async job handlers already bound to a job."""

        self._ensure()
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM playground_runs WHERE id = ?", (str(run_id),)
            ).fetchone()
        return self._run_public(row, include_result=True) if row is not None else None

    def list_runs(
        self,
        access: RetrievalAccess,
        *,
        lab_id: Optional[str] = None,
        status: Optional[str] = None,
        experiment_id: Optional[str] = None,
        limit: int = 50,
        include_result: bool = False,
    ) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        clauses = ["access_fingerprint = ?"]
        params: List[Any] = [access.fingerprint()]
        if lab_id:
            clauses.append("lab_id = ?")
            params.append(str(lab_id))
        if status:
            normalized = str(status).strip().lower()
            if normalized not in RUN_STATUSES:
                raise ValueError("unknown run status")
            clauses.append("status = ?")
            params.append(normalized)
        if experiment_id:
            clauses.append("experiment_id = ?")
            params.append(str(experiment_id))
        params.append(max(1, min(500, int(limit))))
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM playground_runs WHERE "
                + " AND ".join(clauses)
                + " ORDER BY created_at DESC, id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [
            self._run_public(row, include_result=include_result)
            for row in rows
        ]

    # -- progress ----------------------------------------------------------
    def record_progress(
        self, access: RetrievalAccess, lab_id: str, steps: Iterable[str]
    ) -> None:
        access = ensure_retrieval_access(access)
        self._ensure()
        valid = [step for step in dict.fromkeys(steps) if step in PROGRESS_STEPS]
        if not valid:
            return
        timestamp = now_iso()
        with db_connection(self.db_path) as conn:
            for step in valid:
                conn.execute(
                    "INSERT INTO playground_progress "
                    "(access_fingerprint, lab_id, step, completions, "
                    "first_completed_at, last_completed_at) "
                    "VALUES (?, ?, ?, 1, ?, ?) "
                    "ON CONFLICT(access_fingerprint, lab_id, step) DO UPDATE SET "
                    "completions = completions + 1, last_completed_at = excluded.last_completed_at",
                    (access.fingerprint(), lab_id, step, timestamp, timestamp),
                )

    def list_progress(self, access: RetrievalAccess) -> List[Dict[str, Any]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT lab_id, step, completions, first_completed_at, "
                "last_completed_at FROM playground_progress "
                "WHERE access_fingerprint = ? ORDER BY lab_id, step",
                (access.fingerprint(),),
            ).fetchall()
        return [
            {
                "lab_id": str(row["lab_id"]),
                "step": str(row["step"]),
                "completions": int(row["completions"] or 0),
                "first_completed_at": str(row["first_completed_at"]),
                "last_completed_at": str(row["last_completed_at"]),
            }
            for row in rows
        ]

    def lab_status_counts(self, access: RetrievalAccess) -> Dict[str, Dict[str, int]]:
        access = ensure_retrieval_access(access)
        self._ensure()
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT lab_id, status, COUNT(*) AS count FROM playground_runs "
                "WHERE access_fingerprint = ? GROUP BY lab_id, status",
                (access.fingerprint(),),
            ).fetchall()
        result: Dict[str, Dict[str, int]] = {}
        for row in rows:
            result.setdefault(str(row["lab_id"]), {})[str(row["status"])] = int(
                row["count"] or 0
            )
        return result

    # -- dashboard aggregates ---------------------------------------------
    def aggregate_counts(self, access: RetrievalAccess) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._ensure()
        fingerprint = access.fingerprint()
        with db_connection(self.db_path) as conn:
            experiments = conn.execute(
                "SELECT COUNT(*) AS total FROM playground_experiments "
                "WHERE access_fingerprint = ?",
                (fingerprint,),
            ).fetchone()
            runs = conn.execute(
                "SELECT COUNT(*) AS total FROM playground_runs "
                "WHERE access_fingerprint = ?",
                (fingerprint,),
            ).fetchone()
            status_rows = conn.execute(
                "SELECT status, COUNT(*) AS count FROM playground_runs "
                "WHERE access_fingerprint = ? GROUP BY status",
                (fingerprint,),
            ).fetchall()
            lab_rows = conn.execute(
                "SELECT lab_id, COUNT(*) AS count FROM playground_runs "
                "WHERE access_fingerprint = ? GROUP BY lab_id",
                (fingerprint,),
            ).fetchall()
            recent_rows = conn.execute(
                "SELECT created_at FROM playground_runs "
                "WHERE access_fingerprint = ? ORDER BY created_at DESC LIMIT 500",
                (fingerprint,),
            ).fetchall()
        seven_days_ago = (
            datetime.now(timezone.utc) - timedelta(days=7)
        ).strftime("%Y-%m-%d")
        recent_count = sum(
            1
            for row in recent_rows
            if str(row["created_at"] or "")[:10] >= seven_days_ago
        )
        return {
            "total_experiments": int(experiments["total"] or 0),
            "total_runs": int(runs["total"] or 0),
            "status_counts": {
                str(row["status"]): int(row["count"]) for row in status_rows
            },
            "lab_run_counts": {
                str(row["lab_id"]): int(row["count"]) for row in lab_rows
            },
            "recent_runs_7d": recent_count,
        }
