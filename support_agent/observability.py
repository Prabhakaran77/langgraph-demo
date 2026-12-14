"""Structured request/turn correlation and usage telemetry.

Every CLI and HTTP turn gets a ``request_id`` and ``turn_id``. The helpers in
this module keep the emitted log shape stable so traces, logs, and evaluation
records can be joined without parsing prose.

The module is deliberately dependency-free (apart from the standard library) so
it can be imported by the CLI, the web adapter, and tests without creating a
circular import.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Dict, Iterable, Mapping, Optional

LOGGER = logging.getLogger("nexus.observability")

USAGE_FIELDS = ("input_tokens", "output_tokens", "total_tokens")


def new_request_id() -> str:
    """Return a process-unique request identifier."""

    return f"req_{uuid.uuid4().hex}"


def new_turn_id() -> str:
    """Return a process-unique conversation-turn identifier."""

    return f"turn_{uuid.uuid4().hex}"


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def usage_totals(
    usage_metadata: Optional[Mapping[str, Mapping[str, Any]]],
) -> Dict[str, int]:
    """Aggregate per-model usage metadata into one token summary.

    ``UsageMetadataCallbackHandler`` reports a mapping keyed by model name. The
    same vocabulary (input/output/total) is preserved so log consumers do not
    need model-specific parsing.
    """

    totals = {field: 0 for field in USAGE_FIELDS}
    for usage in (usage_metadata or {}).values():
        if not isinstance(usage, Mapping):
            continue
        for field in USAGE_FIELDS:
            totals[field] += _as_int(usage.get(field))
    return totals


class TurnTimer:
    """Small monotonic timer used to report turn latency."""

    def __init__(self) -> None:
        self._started = time.perf_counter()

    @property
    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._started) * 1000)


def log_turn_event(
    *,
    request_id: str,
    turn_id: str,
    status: str,
    latency_ms: int,
    session_id: Optional[str] = None,
    model: Optional[str] = None,
    tool_calls: int = 0,
    score: Optional[int] = None,
    tokens: Optional[Mapping[str, Any]] = None,
    error: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Emit one JSON log record for a completed or failed turn.

    Returns the record so callers/tests can inspect it without parsing logs.
    """

    token_summary = usage_totals(tokens) if tokens else {field: 0 for field in USAGE_FIELDS}
    payload: Dict[str, Any] = {
        "event": "turn_completed",
        "request_id": request_id,
        "turn_id": turn_id,
        "session_id": session_id,
        "status": status,
        "latency_ms": int(max(0, latency_ms)),
        "model": model,
        "tool_calls": int(max(0, tool_calls)),
        "score": int(score) if score is not None else None,
        **token_summary,
    }
    if error:
        payload["error"] = str(error)[:400]
    if metadata:
        payload["metadata"] = dict(metadata)
    LOGGER.info(json.dumps(payload, default=str, sort_keys=True))
    return payload


def summarize_tool_records(records: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    """Count tool outcomes for the compact turn log."""

    records = list(records or [])
    return {
        "calls": len(records),
        "failures": sum(1 for record in records if not record.get("success")),
        "blocked": sum(1 for record in records if record.get("blocked")),
        "duplicates": sum(
            1 for record in records if record.get("skipped_duplicate")
        ),
    }
