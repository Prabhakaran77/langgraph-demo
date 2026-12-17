"""Cost & performance analytics from caller traces and admin platform data."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..platform.metrics import METRICS, telemetry_status
from ..rag.access import RetrievalAccess
from .traces import TraceStore

ADMIN_REASON = "Administrator role required."


def _percentile(sorted_values: Sequence[float], percentile: float) -> Optional[float]:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return round(float(sorted_values[0]), 2)
    rank = max(0.0, min(100.0, float(percentile))) / 100.0 * (
        len(sorted_values) - 1
    )
    lower = int(math.floor(rank))
    upper = int(math.ceil(rank))
    if lower == upper:
        return round(float(sorted_values[lower]), 2)
    fraction = rank - lower
    value = sorted_values[lower] * (1 - fraction) + sorted_values[upper] * fraction
    return round(float(value), 2)


def _latency_stats(values: Sequence[float]) -> Dict[str, Any]:
    cleaned = sorted(float(value) for value in values if value is not None)
    if not cleaned:
        return {
            "samples": 0,
            "avg_ms": None,
            "p50_ms": None,
            "p95_ms": None,
            "min_ms": None,
            "max_ms": None,
        }
    return {
        "samples": len(cleaned),
        "avg_ms": round(sum(cleaned) / len(cleaned), 2),
        "p50_ms": _percentile(cleaned, 50),
        "p95_ms": _percentile(cleaned, 95),
        "min_ms": round(cleaned[0], 2),
        "max_ms": round(cleaned[-1], 2),
    }


def _group_span_stats(
    traces: Sequence[Mapping[str, Any]],
    *,
    kind: str,
    key: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    groups: Dict[str, List[float]] = {}
    counts: Dict[str, int] = {}
    for trace in traces:
        for span in trace.get("spans") or []:
            if not isinstance(span, Mapping) or span.get("kind") != kind:
                continue
            if key:
                attributes = span.get("attributes")
                label = (
                    str(attributes.get(key) or "").strip()
                    if isinstance(attributes, Mapping)
                    else ""
                )
            else:
                label = str(span.get("name") or "").strip()
            label = label[:80] or "unknown"
            counts[label] = counts.get(label, 0) + 1
            try:
                groups.setdefault(label, []).append(
                    max(0.0, float(span.get("duration_ms") or 0.0))
                )
            except (TypeError, ValueError):
                pass
    result: Dict[str, Dict[str, Any]] = {}
    for label in sorted(set(counts) | set(groups)):
        stats = _latency_stats(groups.get(label, []))
        result[label] = {"calls": counts.get(label, 0), **stats}
    return result


def _caller_trace_metrics(
    traces: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    statuses: Dict[str, int] = {}
    errors_by_type: Dict[str, int] = {}
    durations: List[float] = []
    token_totals = {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
    }
    node_count = 0
    llm_calls = 0
    tool_calls = 0
    tool_stats: Dict[str, Dict[str, int]] = {}
    tool_durations: Dict[str, List[float]] = {}
    for trace in traces:
        status = str(trace.get("status") or "unknown")
        statuses[status] = statuses.get(status, 0) + 1
        error_type = trace.get("error_type")
        if isinstance(error_type, str) and error_type.strip():
            errors_by_type[error_type] = errors_by_type.get(error_type, 0) + 1
        duration = trace.get("duration_ms")
        if isinstance(duration, (int, float)) and duration is not None:
            durations.append(float(duration))
        tokens = trace.get("token_totals")
        if isinstance(tokens, Mapping):
            for key in token_totals:
                try:
                    token_totals[key] += int(tokens.get(key) or 0)
                except (TypeError, ValueError):
                    pass
        node_count += int(trace.get("node_count") or 0)
        llm_calls += int(trace.get("llm_calls") or 0)
        tool_calls += int(trace.get("tool_calls") or 0)
        for span in trace.get("spans") or []:
            if not isinstance(span, Mapping):
                continue
            if span.get("kind") == "tool":
                name = str(span.get("name") or "tool")[:100]
                bucket = tool_stats.setdefault(
                    name, {"calls": 0, "success": 0, "failed": 0, "blocked": 0}
                )
                bucket["calls"] += 1
                status_value = str(span.get("status") or "")
                if status_value == "success":
                    bucket["success"] += 1
                elif status_value == "blocked":
                    bucket["blocked"] += 1
                else:
                    bucket["failed"] += 1
                try:
                    tool_durations.setdefault(name, []).append(
                        max(0.0, float(span.get("duration_ms") or 0.0))
                    )
                except (TypeError, ValueError):
                    pass
    for name, bucket in tool_stats.items():
        values = tool_durations.get(name, [])
        bucket["avg_duration_ms"] = (
            round(sum(values) / len(values), 2) if values else 0.0
        )
    trace_count = len(traces)
    error_count = statuses.get("error", 0)
    return {
        "trace_count": trace_count,
        "statuses": statuses,
        "error_count": error_count,
        "error_rate": (
            round(error_count / trace_count, 4) if trace_count else 0.0
        ),
        "duration": _latency_stats(durations),
        "latency_by_node": _group_span_stats(traces, kind="node"),
        "latency_by_model": _group_span_stats(
            traces, kind="llm", key="model"
        ),
        "token_totals": token_totals,
        "node_count": node_count,
        "llm_calls": llm_calls,
        "tool_calls": tool_calls,
        "tool_usage": tool_stats,
        "errors_by_type": errors_by_type,
        "evaluations": {
            "verified": sum(
                1 for trace in traces if trace.get("verification") == "verified"
            ),
            "failed": sum(
                1
                for trace in traces
                if trace.get("verification")
                in {"failed", "unverified"}
            ),
            "awaiting_approval": sum(
                1 for trace in traces if trace.get("approval_required")
            ),
        },
        "corrections": sum(
            int(trace.get("correction_attempts") or 0) for trace in traces
        ),
    }


def _admin_box(
    is_admin: bool, platform_available: bool, admin_only_reason: str
) -> Dict[str, Any]:
    if not is_admin:
        return {
            "available": False,
            "admin_only": True,
            "reason": admin_only_reason,
        }
    if not platform_available:
        return {
            "available": False,
            "admin_only": True,
            "reason": "Platform services are not configured.",
        }
    return {"available": True, "admin_only": True}


def inspect_analytics(
    runtime: Any, traces: TraceStore, access: RetrievalAccess
) -> Dict[str, Any]:
    platform = getattr(runtime, "platform", None)
    is_admin = "admin" in set(access.acl_tags)
    trace_list = traces.all_for_access(access.fingerprint())
    metrics = _caller_trace_metrics(trace_list)

    usage_box = _admin_box(is_admin, platform is not None, ADMIN_REASON)
    costs_box = _admin_box(is_admin, platform is not None, ADMIN_REASON)
    llm_box = _admin_box(is_admin, platform is not None, ADMIN_REASON)
    metrics_box = _admin_box(is_admin, platform is not None, ADMIN_REASON)
    if is_admin and platform is not None:
        usage_box["summary"] = platform.usage.summary()
        costs_box["summary"] = platform.costs.summary()
        executor = getattr(platform, "llm", None)
        if executor is not None:
            state = executor.public()
            llm_box["cache"] = state.get("cache")
            llm_box["budget"] = state.get("budget")
            llm_box["cache_enabled"] = state.get("cache_enabled")
            llm_box["routing"] = state.get("routing")
            llm_box["safe_optimization"] = state.get("safe_optimization")
        else:
            llm_box.update(
                {
                    "available": False,
                    "reason": "LLM executor is not configured.",
                }
            )
        metrics_box["snapshot"] = METRICS.snapshot()
        jobs = getattr(platform, "jobs", None)
        if jobs is not None:
            metrics_box["jobs"] = jobs.summary(access)

    return {
        "available": True,
        "reason": "",
        "scope": "access_fingerprint",
        "is_admin": is_admin,
        "caller": metrics,
        "trace_store": traces.stats(),
        "platform_usage": usage_box,
        "platform_costs": costs_box,
        "platform_llm": llm_box,
        "platform_metrics": metrics_box,
        "telemetry": telemetry_status(),
        "process_local": True,
        "note": (
            "Caller metrics are computed from this process's access-scoped "
            "traces. Platform usage/costs/metrics are process-wide and "
            "administrator-only; no simulated numbers are included."
        ),
    }
