"""Durable audit log with PII-safe detail serialization."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from ..db import db_connection
from .guardrails import PIIDetector
from .models import AuditEvent, utc_now

AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS platform_audit (
    id         TEXT PRIMARY KEY,
    actor      TEXT NOT NULL,
    action     TEXT NOT NULL,
    resource   TEXT NOT NULL,
    outcome    TEXT NOT NULL,
    detail     TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_platform_audit_created
    ON platform_audit(created_at);
"""


def _safe_detail(value: Any, redactor: PIIDetector) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _safe_detail(item, redactor) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_detail(item, redactor) for item in value]
    if isinstance(value, str):
        return redactor.redact(value)[0]
    return value


class AuditLog:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path) if db_path is not None else None
        self.redactor = PIIDetector()
        with db_connection(self.db_path) as conn:
            conn.executescript(AUDIT_SCHEMA)

    def record(
        self,
        *,
        actor: str,
        action: str,
        resource: str,
        outcome: str,
        detail: Optional[Mapping[str, Any]] = None,
    ) -> AuditEvent:
        event = AuditEvent(
            id=uuid.uuid4().hex,
            actor=str(actor or "anonymous")[:120],
            action=str(action or "unknown")[:120],
            resource=str(resource or "")[:200],
            outcome=str(outcome or "unknown")[:40],
            detail=_safe_detail(dict(detail or {}), self.redactor),
            created_at=utc_now(),
        )
        with db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO platform_audit "
                "(id, actor, action, resource, outcome, detail, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    event.id,
                    event.actor,
                    event.action,
                    event.resource,
                    event.outcome,
                    json.dumps(event.detail, sort_keys=True),
                    event.created_at,
                ),
            )
        return event

    def list(self, *, limit: int = 50) -> List[AuditEvent]:
        limit = max(1, min(500, int(limit)))
        with db_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM platform_audit ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            AuditEvent(
                id=row["id"],
                actor=row["actor"],
                action=row["action"],
                resource=row["resource"],
                outcome=row["outcome"],
                detail=json.loads(row["detail"] or "{}"),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def summary(self) -> Dict[str, Any]:
        with db_connection(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM platform_audit").fetchone()[0]
            outcomes = conn.execute(
                "SELECT outcome, COUNT(*) AS count FROM platform_audit "
                "GROUP BY outcome ORDER BY count DESC"
            ).fetchall()
        return {
            "total": int(total),
            "outcomes": {row["outcome"]: int(row["count"]) for row in outcomes},
        }
