"""Human-in-the-loop approval workflow with durable state."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from ..db import db_connection
from .models import ApprovalRequest, utc_now

APPROVAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS platform_approvals (
    id              TEXT PRIMARY KEY,
    tool            TEXT NOT NULL,
    args            TEXT NOT NULL,
    requester       TEXT NOT NULL,
    reason          TEXT NOT NULL,
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    decided_at      TEXT,
    decided_by      TEXT,
    decision_reason TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_platform_approvals_status
    ON platform_approvals(status, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_platform_approvals_idem
    ON platform_approvals(idempotency_key) WHERE idempotency_key != '';
"""


class ApprovalError(RuntimeError):
    code = "approval_error"


class ApprovalNotFound(ApprovalError):
    code = "approval_not_found"


class ApprovalConflict(ApprovalError):
    code = "approval_conflict"


class ApprovalManager:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path) if db_path is not None else None
        with db_connection(self.db_path) as conn:
            conn.executescript(APPROVAL_SCHEMA)

    def _row(self, row: Any) -> ApprovalRequest:
        return ApprovalRequest(
            id=row["id"],
            tool=row["tool"],
            args=json.loads(row["args"] or "{}"),
            requester=row["requester"],
            reason=row["reason"],
            status=row["status"],
            created_at=row["created_at"],
            decided_at=row["decided_at"],
            decided_by=row["decided_by"],
            decision_reason=row["decision_reason"],
            idempotency_key=row["idempotency_key"],
        )

    def request(
        self,
        *,
        tool: str,
        args: Mapping[str, Any],
        requester: str,
        reason: str,
        idempotency_key: str = "",
    ) -> ApprovalRequest:
        if not str(tool or "").strip():
            raise ValueError("tool is required")
        if idempotency_key:
            with db_connection(self.db_path) as conn:
                row = conn.execute(
                    "SELECT * FROM platform_approvals WHERE idempotency_key = ?",
                    (str(idempotency_key)[:200],),
                ).fetchone()
            if row is not None:
                return self._row(row)
        request = ApprovalRequest(
            id=uuid.uuid4().hex,
            tool=str(tool)[:120],
            args=dict(args or {}),
            requester=str(requester or "anonymous")[:120],
            reason=str(reason or "Sensitive action")[:500],
            status="pending",
            created_at=utc_now(),
            idempotency_key=str(idempotency_key or "")[:200],
        )
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO platform_approvals "
                "(id, tool, args, requester, reason, status, created_at, "
                "decided_at, decided_by, decision_reason, idempotency_key) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    request.id,
                    request.tool,
                    json.dumps(request.args, sort_keys=True),
                    request.requester,
                    request.reason,
                    request.status,
                    request.created_at,
                    None,
                    None,
                    "",
                    request.idempotency_key,
                ),
            )
        return request

    def get(self, approval_id: str) -> ApprovalRequest:
        with db_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM platform_approvals WHERE id = ?",
                (str(approval_id),),
            ).fetchone()
        if row is None:
            raise ApprovalNotFound("approval not found")
        return self._row(row)

    def list(self, *, status: Optional[str] = None, limit: int = 50) -> List[ApprovalRequest]:
        limit = max(1, min(200, int(limit)))
        with db_connection(self.db_path) as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM platform_approvals WHERE status = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (str(status), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM platform_approvals "
                    "ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row(row) for row in rows]

    def list_for_session(
        self, session_id: str, *, status: Optional[str] = None, limit: int = 50
    ) -> List[ApprovalRequest]:
        """Return graph approvals for one durable chat thread.

        Graph approvals use an idempotency key prefixed with the thread id, so
        this query does not need an extra column or migration.
        """

        prefix = f"graph:{str(session_id)}:%"
        limit = max(1, min(200, int(limit)))
        with db_connection(self.db_path) as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM platform_approvals WHERE idempotency_key LIKE ? "
                    "AND status = ? ORDER BY created_at ASC LIMIT ?",
                    (prefix, str(status), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM platform_approvals WHERE idempotency_key LIKE ? "
                    "ORDER BY created_at ASC LIMIT ?",
                    (prefix, limit),
                ).fetchall()
        return [self._row(row) for row in rows]

    def _decide(
        self,
        approval_id: str,
        *,
        status: str,
        decided_by: str,
        reason: str,
    ) -> ApprovalRequest:
        current = self.get(approval_id)
        if current.status != "pending":
            raise ApprovalConflict(f"approval is already {current.status}")
        with db_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE platform_approvals SET status = ?, decided_at = ?, "
                "decided_by = ?, decision_reason = ? WHERE id = ? AND status = 'pending'",
                (
                    status,
                    utc_now(),
                    str(decided_by or "unknown")[:120],
                    str(reason or "")[:500],
                    str(approval_id),
                ),
            )
        return self.get(approval_id)

    def approve(
        self, approval_id: str, *, decided_by: str, reason: str = ""
    ) -> ApprovalRequest:
        return self._decide(
            approval_id, status="approved", decided_by=decided_by, reason=reason
        )

    def reject(
        self, approval_id: str, *, decided_by: str, reason: str = ""
    ) -> ApprovalRequest:
        return self._decide(
            approval_id, status="rejected", decided_by=decided_by, reason=reason
        )

    def verify(
        self, approval_id: str, *, tool: str, args: Mapping[str, Any]
    ) -> ApprovalRequest:
        if not approval_id:
            raise ApprovalNotFound("approval is required for this tool")
        approval = self.get(approval_id)
        if approval.status != "approved":
            raise ApprovalConflict(f"approval is {approval.status}, not approved")
        if approval.tool != tool:
            raise ApprovalConflict("approval does not match the requested tool")
        if dict(approval.args) != dict(args):
            raise ApprovalConflict("approval does not match the requested arguments")
        return approval

    def summary(self) -> Dict[str, Any]:
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS count FROM platform_approvals "
                "GROUP BY status"
            ).fetchall()
        counts = {row["status"]: int(row["count"]) for row in rows}
        return {
            "total": sum(counts.values()),
            "pending": counts.get("pending", 0),
            "approved": counts.get("approved", 0),
            "rejected": counts.get("rejected", 0),
        }
