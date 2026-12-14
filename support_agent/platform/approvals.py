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
    idempotency_key TEXT NOT NULL DEFAULT '',
    tenant_id       TEXT NOT NULL DEFAULT ''
);
"""

APPROVAL_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_platform_approvals_status
    ON platform_approvals(status, created_at);
CREATE INDEX IF NOT EXISTS idx_platform_approvals_tenant
    ON platform_approvals(tenant_id, status, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_platform_approvals_idem_tenant
    ON platform_approvals(idempotency_key, tenant_id)
    WHERE idempotency_key != '';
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
            self._migrate(conn)

    @staticmethod
    def _migrate(conn: Any) -> None:
        """Add the tenant column to databases created before tenant scoping.

        Existing rows receive an empty tenant. They are intentionally invisible
        to tenant-scoped callers and remain available only to legacy unscoped
        reads, so a rollout cannot expose one tenant's pending approvals to
        another. Operators can reconcile or expire them explicitly.
        """

        columns = {
            str(row[1]) for row in conn.execute("PRAGMA table_info(platform_approvals)")
        }
        if "tenant_id" not in columns:
            conn.execute(
                "ALTER TABLE platform_approvals "
                "ADD COLUMN tenant_id TEXT NOT NULL DEFAULT ''"
            )
        # Replace the pre-tenant unique index; the composite index allows the
        # same idempotency key for different tenants while still preventing
        # duplicates inside one tenant.
        conn.execute("DROP INDEX IF EXISTS idx_platform_approvals_idem")
        conn.executescript(APPROVAL_INDEXES)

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
            tenant_id=str(row["tenant_id"] or ""),
        )

    def request(
        self,
        *,
        tool: str,
        args: Mapping[str, Any],
        requester: str,
        reason: str,
        idempotency_key: str = "",
        tenant_id: str = "",
    ) -> ApprovalRequest:
        if not str(tool or "").strip():
            raise ValueError("tool is required")
        normalized_tenant = str(tenant_id or "")[:120]
        if idempotency_key:
            with db_connection(self.db_path) as conn:
                row = conn.execute(
                    "SELECT * FROM platform_approvals "
                    "WHERE idempotency_key = ? AND tenant_id = ?",
                    (str(idempotency_key)[:200], normalized_tenant),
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
            tenant_id=normalized_tenant,
        )
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO platform_approvals "
                "(id, tool, args, requester, reason, status, created_at, "
                "decided_at, decided_by, decision_reason, idempotency_key, "
                "tenant_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    request.tenant_id,
                ),
            )
        return request

    def get(
        self, approval_id: str, *, tenant_id: Optional[str] = None
    ) -> ApprovalRequest:
        query = "SELECT * FROM platform_approvals WHERE id = ?"
        params: tuple = (str(approval_id),)
        if tenant_id is not None:
            query += " AND tenant_id = ?"
            params += (str(tenant_id)[:120],)
        with db_connection(self.db_path) as conn:
            row = conn.execute(query, params).fetchone()
        if row is None:
            raise ApprovalNotFound("approval not found")
        return self._row(row)

    def list(
        self,
        *,
        status: Optional[str] = None,
        limit: int = 50,
        tenant_id: Optional[str] = None,
    ) -> List[ApprovalRequest]:
        limit = max(1, min(200, int(limit)))
        clauses: List[str] = []
        params: List[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(str(status))
        if tenant_id is not None:
            clauses.append("tenant_id = ?")
            params.append(str(tenant_id)[:120])
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM platform_approvals"
                + where
                + " ORDER BY created_at DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [self._row(row) for row in rows]

    def list_for_session(
        self,
        session_id: str,
        *,
        status: Optional[str] = None,
        limit: int = 50,
        tenant_id: Optional[str] = None,
    ) -> List[ApprovalRequest]:
        """Return graph approvals for one durable chat thread.

        Graph approvals use an idempotency key prefixed with the thread id, so
        this query does not need an extra column or migration.
        """

        prefix = f"graph:{str(session_id)}:%"
        limit = max(1, min(200, int(limit)))
        clauses = ["idempotency_key LIKE ?"]
        params: List[Any] = [prefix]
        if status:
            clauses.append("status = ?")
            params.append(str(status))
        if tenant_id is not None:
            clauses.append("tenant_id = ?")
            params.append(str(tenant_id)[:120])
        params.append(limit)
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM platform_approvals WHERE "
                + " AND ".join(clauses)
                + " ORDER BY created_at ASC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [self._row(row) for row in rows]

    def _decide(
        self,
        approval_id: str,
        *,
        status: str,
        decided_by: str,
        reason: str,
        tenant_id: Optional[str] = None,
    ) -> ApprovalRequest:
        current = self.get(approval_id, tenant_id=tenant_id)
        if current.status != "pending":
            raise ApprovalConflict(f"approval is already {current.status}")
        query = (
            "UPDATE platform_approvals SET status = ?, decided_at = ?, "
            "decided_by = ?, decision_reason = ? "
            "WHERE id = ? AND status = 'pending'"
        )
        params: tuple = (
            status,
            utc_now(),
            str(decided_by or "unknown")[:120],
            str(reason or "")[:500],
            str(approval_id),
        )
        if tenant_id is not None:
            query += " AND tenant_id = ?"
            params += (str(tenant_id)[:120],)
        with db_connection(self.db_path) as conn:
            conn.execute(query, params)
        return self.get(approval_id, tenant_id=tenant_id)

    def approve(
        self,
        approval_id: str,
        *,
        decided_by: str,
        reason: str = "",
        tenant_id: Optional[str] = None,
    ) -> ApprovalRequest:
        return self._decide(
            approval_id,
            status="approved",
            decided_by=decided_by,
            reason=reason,
            tenant_id=tenant_id,
        )

    def reject(
        self,
        approval_id: str,
        *,
        decided_by: str,
        reason: str = "",
        tenant_id: Optional[str] = None,
    ) -> ApprovalRequest:
        return self._decide(
            approval_id,
            status="rejected",
            decided_by=decided_by,
            reason=reason,
            tenant_id=tenant_id,
        )

    def verify(
        self,
        approval_id: str,
        *,
        tool: str,
        args: Mapping[str, Any],
        tenant_id: Optional[str] = None,
    ) -> ApprovalRequest:
        if not approval_id:
            raise ApprovalNotFound("approval is required for this tool")
        approval = self.get(approval_id, tenant_id=tenant_id)
        if approval.status != "approved":
            raise ApprovalConflict(f"approval is {approval.status}, not approved")
        if approval.tool != tool:
            raise ApprovalConflict("approval does not match the requested tool")
        if dict(approval.args) != dict(args):
            raise ApprovalConflict("approval does not match the requested arguments")
        return approval

    def summary(self, *, tenant_id: Optional[str] = None) -> Dict[str, Any]:
        query = (
            "SELECT status, COUNT(*) AS count FROM platform_approvals"
        )
        params: tuple = ()
        if tenant_id is not None:
            query += " WHERE tenant_id = ?"
            params = (str(tenant_id)[:120],)
        query += " GROUP BY status"
        with db_connection(self.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
        counts = {row["status"]: int(row["count"]) for row in rows}
        return {
            "total": sum(counts.values()),
            "pending": counts.get("pending", 0),
            "approved": counts.get("approved", 0),
            "rejected": counts.get("rejected", 0),
        }
