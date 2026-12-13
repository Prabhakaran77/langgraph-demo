"""Durable asynchronous jobs for ingestion, evaluation, and platform work.

The demo previously ran long operations in the request thread.  This module
adds a small, dependency-free job system with production-relevant semantics:

* SQLite-backed records survive process restarts;
* atomic queue claims (``BEGIN IMMEDIATE``) make multiple workers safe;
* explicit ``queued`` → ``running`` → ``succeeded``/``failed``/``cancelled``
  states plus ``interrupted`` for lost workers;
* tenant-scoped access control on every read and mutation;
* idempotency keys to prevent duplicate submissions;
* bounded retries for transient failures and operator-triggered retries for
  failed/interrupted/cancelled jobs;
* cooperative cancellation and heartbeat-based stale-worker recovery;
* optional background worker thread for the single-process deployment.

Handlers receive a :class:`JobContext` and should call ``context.check()``
between side-effect steps.  Jobs are intentionally executed in-process; a
multi-instance deployment can run the same worker loop in a dedicated service
because claims are transactional.  No job result is fabricated: a job that
needs an unavailable external system fails with an explicit error.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional

from ..db import get_db_path
from ..rag.access import (
    RetrievalAccess,
    ensure_retrieval_access,
)
from .metrics import JOB_EVENTS, JOBS_WORKER

JOB_SCHEMA = """
CREATE TABLE IF NOT EXISTS platform_jobs (
    id              TEXT PRIMARY KEY,
    kind            TEXT NOT NULL,
    status          TEXT NOT NULL,
    payload         TEXT NOT NULL,
    result          TEXT NOT NULL DEFAULT '',
    error           TEXT NOT NULL DEFAULT '',
    progress        TEXT NOT NULL DEFAULT '',
    attempts        INTEGER NOT NULL DEFAULT 0,
    max_attempts    INTEGER NOT NULL DEFAULT 3,
    requested_by    TEXT NOT NULL DEFAULT '',
    tenant_id       TEXT NOT NULL,
    acl_tags        TEXT NOT NULL DEFAULT '[]',
    idempotency_key TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    started_at      TEXT,
    finished_at     TEXT,
    heartbeat_at    REAL NOT NULL DEFAULT 0,
    available_at    REAL NOT NULL DEFAULT 0,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    worker_id       TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_platform_jobs_queue
    ON platform_jobs(status, available_at, created_at);
CREATE INDEX IF NOT EXISTS idx_platform_jobs_tenant
    ON platform_jobs(tenant_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_platform_jobs_idem
    ON platform_jobs(tenant_id, idempotency_key)
    WHERE idempotency_key != '';
"""

ACTIVE_STATUSES = {"queued", "running"}
FINAL_STATUSES = {"succeeded", "failed", "cancelled", "interrupted"}
ALL_STATUSES = ACTIVE_STATUSES | FINAL_STATUSES
MAX_PAYLOAD_BYTES = 64 * 1024
MAX_RESULT_BYTES = 512 * 1024
MAX_ERROR_CHARS = 500


class JobError(RuntimeError):
    code = "job_error"


class JobValidationError(JobError):
    code = "job_validation_error"


class JobNotFound(JobError):
    code = "job_not_found"


class JobConflict(JobError):
    code = "job_conflict"


class JobCancelled(JobError):
    code = "job_cancelled"


class JobTransientError(JobError):
    """Raised by a handler when a retry may succeed later."""

    def __init__(self, message: str, *, retry_in: float = 1.0):
        super().__init__(message)
        self.retry_in = max(0.0, min(300.0, float(retry_in)))


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()


def _json_text(
    value: Any,
    *,
    limit: int,
    field_name: str,
    stringify: bool = True,
) -> str:
    try:
        text = json.dumps(
            value,
            default=str if stringify else None,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise JobValidationError(f"{field_name} is not JSON serializable") from exc
    if len(text.encode("utf-8")) > limit:
        raise JobValidationError(
            f"{field_name} exceeds the {limit} byte limit"
        )
    return text


def _loads(text: Any, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(str(text))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class JobRecord:
    id: str
    kind: str
    status: str
    payload: Dict[str, Any]
    result: Dict[str, Any]
    error: str
    progress: str
    attempts: int
    max_attempts: int
    requested_by: str
    tenant_id: str
    acl_tags: tuple[str, ...]
    idempotency_key: str
    created_at: str
    updated_at: str
    started_at: str
    finished_at: str
    heartbeat_at: float
    available_at: float
    cancel_requested: bool
    worker_id: str

    def public(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "payload": self.payload,
            "result": self.result,
            "error": self.error,
            "progress": self.progress,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "requested_by": self.requested_by,
            "tenant_id": self.tenant_id,
            "idempotency_key": self.idempotency_key,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "cancel_requested": self.cancel_requested,
            "worker_id": self.worker_id,
        }


class JobContext:
    """Execution handle passed to a registered job handler."""

    def __init__(
        self,
        manager: "JobManager",
        job: JobRecord,
    ) -> None:
        self._manager = manager
        self.job = job

    @property
    def access(self) -> RetrievalAccess:
        return RetrievalAccess(
            tenant_id=self.job.tenant_id,
            principal_id=self.job.requested_by or "system:job",
            acl_tags=self.job.acl_tags or ("employee",),
        )

    def heartbeat(self) -> None:
        self._manager.heartbeat(self.job.id)

    def cancelled(self) -> bool:
        return self._manager.cancel_requested(self.job.id)

    def check(self) -> None:
        """Raise :class:`JobCancelled` when a cancellation was requested."""

        self.heartbeat()
        if self.cancelled():
            raise JobCancelled("job cancellation requested")

    def progress(self, message: str) -> None:
        self._manager.set_progress(self.job.id, message)


Handler = Callable[[Dict[str, Any], JobContext], Any]


class JobManager:
    """Durable, tenant-scoped job queue with a cooperative worker."""

    def __init__(
        self,
        db_path: Optional[Path | str] = None,
        *,
        audit: Any = None,
        clock: Any = None,
        stale_after_seconds: float = 180.0,
        poll_seconds: float = 0.5,
    ) -> None:
        configured = db_path or get_db_path()
        self.db_path = Path(configured).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.audit = audit
        self._clock = clock or time.time
        self.stale_after_seconds = max(5.0, float(stale_after_seconds))
        self.poll_seconds = max(0.05, float(poll_seconds))
        self._handlers: Dict[str, Handler] = {}
        self._lock = threading.RLock()
        self._worker: Optional[threading.Thread] = None
        self._stop = threading.Event()
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.executescript(JOB_SCHEMA)

    # -- database ----------------------------------------------------------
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

    def _now(self) -> float:
        return float(self._clock())

    def _now_iso(self) -> str:
        return _iso(self._now())

    def _row(self, row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            id=str(row["id"]),
            kind=str(row["kind"]),
            status=str(row["status"]),
            payload=_loads(row["payload"], {}),
            result=_loads(row["result"], {}),
            error=str(row["error"] or ""),
            progress=str(row["progress"] or ""),
            attempts=int(row["attempts"] or 0),
            max_attempts=int(row["max_attempts"] or 1),
            requested_by=str(row["requested_by"] or ""),
            tenant_id=str(row["tenant_id"] or ""),
            acl_tags=tuple(str(tag) for tag in _loads(row["acl_tags"], [])),
            idempotency_key=str(row["idempotency_key"] or ""),
            created_at=str(row["created_at"] or ""),
            updated_at=str(row["updated_at"] or ""),
            started_at=str(row["started_at"] or ""),
            finished_at=str(row["finished_at"] or ""),
            heartbeat_at=float(row["heartbeat_at"] or 0.0),
            available_at=float(row["available_at"] or 0.0),
            cancel_requested=bool(row["cancel_requested"]),
            worker_id=str(row["worker_id"] or ""),
        )

    def _audit(
        self,
        *,
        actor: str,
        action: str,
        resource: str,
        outcome: str,
        detail: Mapping[str, Any],
    ) -> None:
        if self.audit is None:
            return
        try:
            self.audit.record(
                actor=actor or "system:jobs",
                action=action,
                resource=resource,
                outcome=outcome,
                detail=dict(detail),
            )
        except Exception:  # pragma: no cover - audit must not break jobs
            pass

    # -- handlers ----------------------------------------------------------
    def register(self, kind: str, handler: Handler, *, replace: bool = False) -> None:
        kind = str(kind or "").strip()
        if not kind or not all(char.isalnum() or char in "._-" for char in kind):
            raise JobValidationError("job kind is invalid")
        if not callable(handler):
            raise JobValidationError("job handler is not callable")
        with self._lock:
            if kind in self._handlers and not replace:
                raise JobValidationError(f"job kind {kind!r} is already registered")
            self._handlers[kind] = handler

    def kinds(self) -> List[str]:
        with self._lock:
            return sorted(self._handlers)

    # -- submission --------------------------------------------------------
    def submit(
        self,
        kind: str,
        payload: Optional[Mapping[str, Any]],
        *,
        access: RetrievalAccess,
        idempotency_key: str = "",
        max_attempts: int = 3,
    ) -> JobRecord:
        access = ensure_retrieval_access(access)
        kind = str(kind or "").strip()
        with self._lock:
            if kind not in self._handlers:
                raise JobValidationError(f"unknown job kind {kind!r}")
        payload_dict = dict(payload or {})
        payload_text = _json_text(
            payload_dict,
            limit=MAX_PAYLOAD_BYTES,
            field_name="payload",
            stringify=False,
        )
        attempts_limit = max(1, min(20, int(max_attempts)))
        idem = str(idempotency_key or "").strip()[:128]
        now = self._now()
        record = JobRecord(
            id=uuid.uuid4().hex,
            kind=kind,
            status="queued",
            payload=payload_dict,
            result={},
            error="",
            progress="",
            attempts=0,
            max_attempts=attempts_limit,
            requested_by=access.principal_id,
            tenant_id=access.tenant_id,
            acl_tags=tuple(access.acl_tags),
            idempotency_key=idem,
            created_at=_iso(now),
            updated_at=_iso(now),
            started_at="",
            finished_at="",
            heartbeat_at=0.0,
            available_at=now,
            cancel_requested=False,
            worker_id="",
        )
        with self._connect() as conn:
            if idem:
                existing = conn.execute(
                    "SELECT * FROM platform_jobs WHERE tenant_id = ? "
                    "AND idempotency_key = ?",
                    (access.tenant_id, idem),
                ).fetchone()
                if existing is not None:
                    return self._row(existing)
            try:
                conn.execute(
                    "INSERT INTO platform_jobs ("
                    "id, kind, status, payload, result, error, progress, attempts, "
                    "max_attempts, requested_by, tenant_id, acl_tags, "
                    "idempotency_key, created_at, updated_at, started_at, "
                    "finished_at, heartbeat_at, available_at, cancel_requested, "
                    "worker_id"
                    ") VALUES (?, ?, ?, ?, '', '', '', 0, ?, ?, ?, ?, ?, ?, ?, "
                    "NULL, NULL, 0, ?, 0, '')",
                    (
                        record.id,
                        record.kind,
                        record.status,
                        payload_text,
                        record.max_attempts,
                        record.requested_by,
                        record.tenant_id,
                        json.dumps(list(record.acl_tags)),
                        record.idempotency_key,
                        record.created_at,
                        record.updated_at,
                        record.available_at,
                    ),
                )
            except sqlite3.IntegrityError:
                existing = conn.execute(
                    "SELECT * FROM platform_jobs WHERE tenant_id = ? "
                    "AND idempotency_key = ?",
                    (access.tenant_id, idem),
                ).fetchone()
                if existing is None:
                    raise
                return self._row(existing)
        self._audit(
            actor=record.requested_by,
            action="job.submit",
            resource=record.id,
            outcome="success",
            detail={"kind": kind, "max_attempts": attempts_limit},
        )
        JOB_EVENTS.inc({"event": "submit", "status": "queued", "kind": kind})
        return record

    # -- reads -------------------------------------------------------------
    def get(self, job_id: str, access: RetrievalAccess) -> JobRecord:
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM platform_jobs WHERE id = ? AND tenant_id = ?",
                (str(job_id), access.tenant_id),
            ).fetchone()
        if row is None:
            raise JobNotFound("job not found")
        return self._row(row)

    def list(
        self,
        access: RetrievalAccess,
        *,
        status: Optional[str] = None,
        kind: Optional[str] = None,
        limit: int = 50,
    ) -> List[JobRecord]:
        access = ensure_retrieval_access(access)
        limit = max(1, min(200, int(limit)))
        clauses = ["tenant_id = ?"]
        params: List[Any] = [access.tenant_id]
        if status:
            normalized = str(status).strip().lower()
            if normalized not in ALL_STATUSES:
                raise JobValidationError("unknown job status")
            clauses.append("status = ?")
            params.append(normalized)
        if kind:
            clauses.append("kind = ?")
            params.append(str(kind).strip())
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM platform_jobs WHERE "
                + " AND ".join(clauses)
                + " ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._row(row) for row in rows]

    def summary(self, access: RetrievalAccess) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS count FROM platform_jobs "
                "WHERE tenant_id = ? GROUP BY status",
                (access.tenant_id,),
            ).fetchall()
        counts = {status: 0 for status in ALL_STATUSES}
        for row in rows:
            counts[str(row["status"])] = int(row["count"])
        return {
            "total": sum(counts.values()),
            "counts": counts,
            "worker": self.worker_status(),
        }

    # -- cancellation / retry ---------------------------------------------
    def cancel(self, job_id: str, access: RetrievalAccess) -> JobRecord:
        access = ensure_retrieval_access(access)
        now = self._now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM platform_jobs WHERE id = ? AND tenant_id = ?",
                (str(job_id), access.tenant_id),
            ).fetchone()
            if row is None:
                raise JobNotFound("job not found")
            status = str(row["status"])
            if status in {"succeeded", "failed", "cancelled", "interrupted"}:
                raise JobConflict(f"job is already {status}")
            if status == "queued":
                conn.execute(
                    "UPDATE platform_jobs SET status = 'cancelled', "
                    "cancel_requested = 1, finished_at = ?, updated_at = ? "
                    "WHERE id = ?",
                    (_iso(now), _iso(now), str(job_id)),
                )
            else:
                conn.execute(
                    "UPDATE platform_jobs SET cancel_requested = 1, "
                    "updated_at = ? WHERE id = ?",
                    (_iso(now), str(job_id)),
                )
            row = conn.execute(
                "SELECT * FROM platform_jobs WHERE id = ?", (str(job_id),)
            ).fetchone()
        record = self._row(row)
        self._audit(
            actor=access.principal_id,
            action="job.cancel",
            resource=record.id,
            outcome="success",
            detail={"status": record.status},
        )
        JOB_EVENTS.inc(
            {"event": "cancel", "status": record.status, "kind": record.kind}
        )
        return record

    def retry(
        self,
        job_id: str,
        access: RetrievalAccess,
        *,
        max_attempts: Optional[int] = None,
    ) -> JobRecord:
        access = ensure_retrieval_access(access)
        now = self._now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM platform_jobs WHERE id = ? AND tenant_id = ?",
                (str(job_id), access.tenant_id),
            ).fetchone()
            if row is None:
                raise JobNotFound("job not found")
            status = str(row["status"])
            if status not in {"failed", "cancelled", "interrupted"}:
                raise JobConflict(
                    f"job cannot be retried from status {status}"
                )
            attempts = int(row["attempts"] or 0)
            budget = int(row["max_attempts"] or 1)
            if max_attempts is not None:
                budget = max(budget, max(1, min(20, int(max_attempts))))
            if attempts >= budget:
                raise JobConflict(
                    "retry budget exhausted; submit a new job with a higher "
                    "max_attempts"
                )
            conn.execute(
                "UPDATE platform_jobs SET status = 'queued', error = '', "
                "result = '', progress = '', cancel_requested = 0, "
                "worker_id = '', started_at = NULL, finished_at = NULL, "
                "heartbeat_at = 0, available_at = ?, updated_at = ?, "
                "max_attempts = ? WHERE id = ?",
                (now, _iso(now), budget, str(job_id)),
            )
            row = conn.execute(
                "SELECT * FROM platform_jobs WHERE id = ?", (str(job_id),)
            ).fetchone()
        record = self._row(row)
        self._audit(
            actor=access.principal_id,
            action="job.retry",
            resource=record.id,
            outcome="success",
            detail={"attempts": record.attempts, "max_attempts": record.max_attempts},
        )
        JOB_EVENTS.inc(
            {"event": "retry", "status": "queued", "kind": record.kind}
        )
        return record

    # -- worker primitives -------------------------------------------------
    def heartbeat(self, job_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE platform_jobs SET heartbeat_at = ?, updated_at = ? "
                "WHERE id = ? AND status = 'running'",
                (self._now(), self._now_iso(), str(job_id)),
            )

    def cancel_requested(self, job_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cancel_requested FROM platform_jobs WHERE id = ?",
                (str(job_id),),
            ).fetchone()
        return bool(row and row["cancel_requested"])

    def set_progress(self, job_id: str, message: str) -> None:
        text = str(message or "").strip()[:300]
        with self._connect() as conn:
            conn.execute(
                "UPDATE platform_jobs SET progress = ?, updated_at = ? "
                "WHERE id = ? AND status = 'running'",
                (text, self._now_iso(), str(job_id)),
            )

    def _claim_next(self, worker_id: str = "") -> Optional[JobRecord]:
        now = self._now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM platform_jobs WHERE status = 'queued' "
                "AND available_at <= ? ORDER BY created_at ASC LIMIT 1",
                (now,),
            ).fetchone()
            if row is None:
                return None
            updated = conn.execute(
                "UPDATE platform_jobs SET status = 'running', "
                "attempts = attempts + 1, worker_id = ?, heartbeat_at = ?, "
                "started_at = COALESCE(started_at, ?), updated_at = ? "
                "WHERE id = ? AND status = 'queued'",
                (
                    str(worker_id or "")[:64],
                    now,
                    _iso(now),
                    _iso(now),
                    str(row["id"]),
                ),
            )
            if updated.rowcount != 1:
                return None
            claimed = conn.execute(
                "SELECT * FROM platform_jobs WHERE id = ?", (str(row["id"]),)
            ).fetchone()
        return self._row(claimed)

    def run_pending(
        self, *, limit: Optional[int] = None, worker_id: str = "inline"
    ) -> List[JobRecord]:
        """Execute queued jobs synchronously; returns final records."""

        executed: List[JobRecord] = []
        budget = None if limit is None else max(0, int(limit))
        while budget is None or len(executed) < budget:
            record = self._claim_next(worker_id)
            if record is None:
                break
            executed.append(self._execute(record))
        return executed

    def _execute(self, record: JobRecord) -> JobRecord:
        with self._lock:
            handler = self._handlers.get(record.kind)
        context = JobContext(self, record)
        result: Any = {}
        status = "succeeded"
        error = ""
        try:
            if handler is None:
                raise JobError(f"no handler registered for job kind {record.kind!r}")
            result = handler(dict(record.payload), context)
            if not isinstance(result, Mapping):
                result = {"value": result}
            if self.cancel_requested(record.id):
                status = "cancelled"
                error = "job cancellation requested"
        except JobCancelled as exc:
            status = "cancelled"
            error = str(exc) or "job cancellation requested"
        except JobTransientError as exc:
            error = self._error_text(exc)
            if record.attempts < record.max_attempts:
                status = "queued"
                available_at = self._now() + exc.retry_in
                self._finish(
                    record,
                    status=status,
                    result={},
                    error=error,
                    progress=record.progress,
                    available_at=available_at,
                )
                self._audit(
                    actor=record.requested_by,
                    action="job.run",
                    resource=record.id,
                    outcome="retry",
                    detail={"attempt": record.attempts, "error": error},
                )
                with self._connect() as conn:
                    row = conn.execute(
                        "SELECT * FROM platform_jobs WHERE id = ?",
                        (record.id,),
                    ).fetchone()
                JOB_EVENTS.inc(
                    {"event": "run", "status": "retry", "kind": record.kind}
                )
                return self._row(row)
            status = "failed"
        except Exception as exc:  # noqa: BLE001 - jobs must record sanitized failures
            status = "failed"
            error = self._error_text(exc)
        result_text = ""
        if status in {"succeeded", "cancelled"}:
            try:
                result_text = _json_text(
                    result, limit=MAX_RESULT_BYTES, field_name="result"
                )
            except JobValidationError as exc:
                status = "failed"
                error = self._error_text(exc)
        progress = "" if status in FINAL_STATUSES else record.progress
        self._finish(
            record,
            status=status,
            result_text=result_text,
            error=error,
            progress=progress,
            available_at=self._now(),
        )
        self._audit(
            actor=record.requested_by,
            action="job.run",
            resource=record.id,
            outcome=status,
            detail={
                "kind": record.kind,
                "attempt": record.attempts,
                "error": error,
            },
        )
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM platform_jobs WHERE id = ?", (record.id,)
            ).fetchone()
        JOB_EVENTS.inc(
            {"event": "run", "status": status, "kind": record.kind}
        )
        return self._row(row)

    def _finish(
        self,
        record: JobRecord,
        *,
        status: str,
        result: Any = None,
        result_text: str = "",
        error: str = "",
        progress: str = "",
        available_at: float,
    ) -> None:
        now = self._now()
        finished_at = _iso(now) if status in FINAL_STATUSES else None
        result_payload = (
            result_text
            if result_text
            else (_json_text(result, limit=MAX_RESULT_BYTES, field_name="result")
                  if result is not None and status in FINAL_STATUSES
                  else "")
        )
        with self._connect() as conn:
            conn.execute(
                "UPDATE platform_jobs SET status = ?, result = ?, error = ?, "
                "progress = ?, updated_at = ?, finished_at = ?, "
                "available_at = ?, worker_id = CASE WHEN ? = 'queued' "
                "THEN '' ELSE worker_id END WHERE id = ?",
                (
                    status,
                    result_payload,
                    error[:MAX_ERROR_CHARS],
                    str(progress or "")[:300],
                    _iso(now),
                    finished_at,
                    float(available_at),
                    status,
                    record.id,
                ),
            )

    @staticmethod
    def _error_text(exc: BaseException) -> str:
        message = str(exc).replace("\n", " ").strip()
        return f"{type(exc).__name__}: {message[:MAX_ERROR_CHARS]}"

    def recover_stale(
        self, *, stale_after_seconds: Optional[float] = None
    ) -> List[JobRecord]:
        """Mark running jobs whose worker stopped heartbeating as interrupted."""

        threshold = (
            self.stale_after_seconds
            if stale_after_seconds is None
            else max(1.0, float(stale_after_seconds))
        )
        cutoff = self._now() - threshold
        now_iso = self._now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT * FROM platform_jobs WHERE status = 'running' "
                "AND heartbeat_at < ?",
                (cutoff,),
            ).fetchall()
            for row in rows:
                conn.execute(
                    "UPDATE platform_jobs SET status = 'interrupted', "
                    "error = ?, finished_at = ?, updated_at = ?, worker_id = '' "
                    "WHERE id = ? AND status = 'running'",
                    (
                        "JobTransientError: worker heartbeat was lost; retry "
                        "after verifying side effects",
                        now_iso,
                        now_iso,
                        str(row["id"]),
                    ),
                )
                self._audit(
                    actor="system:jobs",
                    action="job.recover",
                    resource=str(row["id"]),
                    outcome="interrupted",
                    detail={"last_heartbeat": float(row["heartbeat_at"] or 0)},
                )
                JOB_EVENTS.inc(
                    {"event": "recover", "status": "interrupted", "kind": str(row["kind"])}
                )
            if not rows:
                return []
            recovered = conn.execute(
                "SELECT * FROM platform_jobs WHERE status = 'interrupted' "
                "AND updated_at = ?",
                (now_iso,),
            ).fetchall()
        return [self._row(row) for row in recovered]

    # -- background worker -------------------------------------------------
    def start_worker(self, *, name: str = "nexus-jobs") -> bool:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return False
            self._stop.clear()

            def loop() -> None:
                while not self._stop.is_set():
                    try:
                        executed = self.run_pending(
                            limit=1, worker_id=name
                        )
                    except Exception:  # pragma: no cover - worker must survive
                        executed = []
                    if not executed:
                        self._stop.wait(self.poll_seconds)

            worker = threading.Thread(
                target=loop, name=name, daemon=True
            )
            self._worker = worker
            worker.start()
            JOBS_WORKER.set(1)
            return True

    def stop_worker(self, *, timeout: float = 5.0) -> bool:
        with self._lock:
            worker = self._worker
            self._worker = None
        if worker is None:
            return False
        self._stop.set()
        worker.join(timeout=max(0.1, float(timeout)))
        alive = worker.is_alive()
        JOBS_WORKER.set(1 if alive else 0)
        return not alive

    def worker_status(self) -> Dict[str, Any]:
        with self._lock:
            alive = bool(self._worker and self._worker.is_alive())
            name = self._worker.name if self._worker else ""
        return {"running": alive, "name": name, "poll_seconds": self.poll_seconds}
