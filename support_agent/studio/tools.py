"""Tool registry catalog with caller permission state and trace usage."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from ..rag.access import RetrievalAccess
from .traces import TraceStore


def _caller_allowed(required_tags: Any, access: RetrievalAccess) -> bool:
    required = {
        str(tag) for tag in (required_tags or ()) if str(tag).strip()
    }
    if not required:
        return True
    # Matches ToolRegistry.call: any matching caller tag grants access.
    return bool(required.intersection(set(access.acl_tags)))


def _trace_tool_usage(
    traces: TraceStore, access: RetrievalAccess
) -> Dict[str, Any]:
    by_tool: Dict[str, Dict[str, Any]] = {}
    total = 0
    trace_count = 0
    for trace in traces.all_for_access(access.fingerprint()):
        trace_count += 1
        for span in trace.get("spans") or []:
            if span.get("kind") != "tool":
                continue
            name = str(span.get("name") or "tool")[:100]
            entry = by_tool.setdefault(
                name,
                {
                    "calls": 0,
                    "success": 0,
                    "failed": 0,
                    "blocked": 0,
                    "total_duration_ms": 0.0,
                    "last_seen": "",
                },
            )
            entry["calls"] += 1
            total += 1
            status = str(span.get("status") or "")
            if status == "success":
                entry["success"] += 1
            elif status == "blocked":
                entry["blocked"] += 1
            else:
                entry["failed"] += 1
            try:
                entry["total_duration_ms"] += max(
                    0.0, float(span.get("duration_ms") or 0.0)
                )
            except (TypeError, ValueError):
                pass
            started = str(trace.get("started_at") or "")
            if started > entry["last_seen"]:
                entry["last_seen"] = started
    for entry in by_tool.values():
        calls = max(1, int(entry["calls"]))
        entry["total_duration_ms"] = round(entry["total_duration_ms"], 2)
        entry["avg_duration_ms"] = round(entry["total_duration_ms"] / calls, 2)
        entry["success_rate"] = round(entry["success"] / calls, 4)
    return {
        "available": True,
        "by_tool": by_tool,
        "total_calls": total,
        "trace_count": trace_count,
        "process_local": True,
        "note": (
            "Usage is derived from this process's access-scoped execution "
            "traces."
        ),
    }


def inspect_tools(
    runtime: Any, traces: TraceStore, access: RetrievalAccess
) -> Dict[str, Any]:
    platform = getattr(runtime, "platform", None)
    registry = getattr(platform, "registry", None) if platform is not None else None
    usage = _trace_tool_usage(traces, access)
    if registry is None:
        return {
            "available": False,
            "reason": "Platform tool registry is not configured on this runtime.",
            "tools": [],
            "tool_count": 0,
            "caller": {
                "principal_id": access.principal_id,
                "tenant_id": access.tenant_id,
                "allowed_count": 0,
            },
            "usage": usage,
        }
    try:
        specs = registry.public()
    except Exception as exc:  # noqa: BLE001 - report failure safely
        return {
            "available": False,
            "reason": f"Tool registry inspection failed ({type(exc).__name__}).",
            "tools": [],
            "tool_count": 0,
            "caller": {
                "principal_id": access.principal_id,
                "tenant_id": access.tenant_id,
                "allowed_count": 0,
            },
            "usage": usage,
        }
    tools: List[Dict[str, Any]] = []
    for spec in specs:
        if not isinstance(spec, Mapping):
            continue
        item = dict(spec)
        allowed = _caller_allowed(item.get("required_tags"), access)
        item["caller_allowed"] = allowed
        item["usage"] = usage["by_tool"].get(
            str(item.get("name") or ""),
            {
                "calls": 0,
                "success": 0,
                "failed": 0,
                "blocked": 0,
                "total_duration_ms": 0.0,
                "avg_duration_ms": 0.0,
                "success_rate": 0.0,
                "last_seen": "",
            },
        )
        tools.append(item)
    return {
        "available": True,
        "reason": "",
        "tools": tools,
        "tool_count": len(tools),
        "approval_required_count": sum(
            1 for item in tools if item.get("requires_approval")
        ),
        "caller": {
            "principal_id": access.principal_id,
            "tenant_id": access.tenant_id,
            "allowed_count": sum(
                1 for item in tools if item.get("caller_allowed")
            ),
        },
        "usage": usage,
        "note": (
            "Tool registry entries are live; caller_allowed mirrors the "
            "registry ACL check for the resolved access context."
        ),
    }
