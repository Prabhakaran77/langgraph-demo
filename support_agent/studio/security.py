"""Security & guardrails inspection with admin-gated governance surfaces."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from ..platform.guardrails import GuardrailPipeline
from ..rag.access import RetrievalAccess

ADMIN_REASON = "Administrator role required."


def _empty_governance(admin_only: bool, reason: str) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"available": False, "items": []}
    if admin_only:
        payload["admin_only"] = True
    payload["reason"] = reason
    return payload


def _permission_matrix(
    platform: Any, access: RetrievalAccess
) -> List[Dict[str, Any]]:
    registry = getattr(platform, "registry", None) if platform is not None else None
    if registry is None:
        return []
    try:
        specs = registry.public()
    except Exception:  # noqa: BLE001 - matrix degrades to empty
        return []
    caller_tags = set(access.acl_tags)
    matrix: List[Dict[str, Any]] = []
    for spec in specs:
        if not isinstance(spec, Mapping):
            continue
        required = [
            str(tag) for tag in (spec.get("required_tags") or ()) if str(tag)
        ]
        allowed = not required or bool(set(required).intersection(caller_tags))
        matrix.append(
            {
                "name": str(spec.get("name") or ""),
                "risk": str(spec.get("risk") or "read"),
                "required_tags": required,
                "requires_approval": bool(spec.get("requires_approval")),
                "caller_allowed": allowed,
            }
        )
    return matrix


def inspect_security(runtime: Any, access: RetrievalAccess) -> Dict[str, Any]:
    platform = getattr(runtime, "platform", None)
    guardrails = (
        getattr(platform, "guardrails", None)
        if platform is not None
        else None
    )
    if guardrails is None:
        guardrails = GuardrailPipeline()
    policy = guardrails.public_policy()
    is_admin = "admin" in set(access.acl_tags)
    matrix = _permission_matrix(platform, access)

    if not is_admin:
        unavailable = _empty_governance(True, ADMIN_REASON)
        approvals = dict(unavailable, summary=None, count=0)
        audit = dict(unavailable, summary=None, count=0)
        jobs = dict(unavailable, summary=None, count=0)
    elif platform is None:
        unavailable = _empty_governance(False, "Platform services are not configured.")
        approvals = dict(unavailable, summary=None, count=0)
        audit = dict(unavailable, summary=None, count=0)
        jobs = dict(unavailable, summary=None, count=0)
    else:
        approvals_mgr = getattr(platform, "approvals", None)
        if approvals_mgr is not None:
            items = [
                item.public()
                for item in approvals_mgr.list(
                    limit=50, tenant_id=access.tenant_id
                )
            ]
            approvals = {
                "available": True,
                "items": items,
                "count": len(items),
                "summary": approvals_mgr.summary(tenant_id=access.tenant_id),
            }
        else:
            approvals = dict(
                _empty_governance(False, "Approval manager is not configured."),
                summary=None,
                count=0,
            )
        audit_log = getattr(platform, "audit", None)
        if audit_log is not None:
            items = [event.public() for event in audit_log.list(limit=50)]
            audit = {
                "available": True,
                "items": items,
                "count": len(items),
                "summary": audit_log.summary(),
            }
        else:
            audit = dict(
                _empty_governance(False, "Audit log is not configured."),
                summary=None,
                count=0,
            )
        jobs_mgr = getattr(platform, "jobs", None)
        if jobs_mgr is not None:
            items = [
                item.public()
                for item in jobs_mgr.list(access, limit=50)
            ]
            jobs = {
                "available": True,
                "items": items,
                "count": len(items),
                "summary": jobs_mgr.summary(access),
                "kinds": jobs_mgr.kinds(),
            }
        else:
            jobs = dict(
                _empty_governance(False, "Job manager is not configured."),
                summary=None,
                count=0,
            )

    return {
        "available": True,
        "reason": "",
        "is_admin": is_admin,
        "guardrails": policy,
        "permission_matrix": matrix,
        "approvals": approvals,
        "audit": audit,
        "jobs": jobs,
        "note": (
            "Guardrail policy and caller permission matrix are live; approval "
            "queue, audit trail, and job details are administrator-only."
        ),
    }


def inspect_text(runtime: Any, text: str) -> Dict[str, Any]:
    platform = getattr(runtime, "platform", None)
    guardrails = (
        getattr(platform, "guardrails", None)
        if platform is not None
        else None
    )
    if guardrails is None:
        guardrails = GuardrailPipeline()
    result = guardrails.inspect(text)
    public = result.public()
    # GuardrailResult.public returns only allowed/risk/reasons/redacted flag.
    return {
        "available": True,
        "allowed": bool(public["allowed"]),
        "risk": str(public["risk"]),
        "reasons": list(public["reasons"]),
        "redacted": bool(public["redacted"]),
        "length": len(text),
        "process_local": True,
        "note": "Text is evaluated in memory and never persisted by Studio.",
    }
