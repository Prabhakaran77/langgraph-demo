"""Bounded, access-scoped execution traces for the AI Agent Studio.

The trace store is process-local and intentionally bounded. Span summaries keep
operational metadata: node/LLM/tool names, timing, statuses, counts, sanitized
error types, and aggregated facts. Trace detail additionally carries a bounded,
redacted debug capture for the same caller: query text, retrieval chunks,
assembled context, provider-visible prompts and responses, evaluation attempts,
corrections, and the final answer mapping. Credentials and hidden reasoning are
never captured.
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from langchain_core.callbacks import BaseCallbackHandler

MAX_TRACES = 250
MAX_SPANS_PER_TRACE = 300
MAX_STAGES_PER_TRACE = 80
MAX_ROUTING_DECISIONS = 80
MAX_STATE_KEYS = 20
MAX_CITATION_RECORDS = 25
MAX_CAPTURE_MESSAGE = 6000
MAX_CAPTURE_MESSAGES = 40
MAX_CAPTURE_LLM_CALLS = 24
MAX_CAPTURE_CHUNK = 4000
MAX_CAPTURE_CHUNKS = 40
MAX_CAPTURE_ATTEMPTS = 12
MAX_CAPTURE_TEXT_BUDGET = 300_000
REDACTED = "[redacted]"


def _value_shape(value: Any) -> Dict[str, Any]:
    """Describe a state value without storing it."""

    if value is None:
        return {"kind": "none", "size": 0}
    if isinstance(value, str):
        return {"kind": "str", "size": len(value)}
    if isinstance(value, bytes):
        return {"kind": "bytes", "size": len(value)}
    if isinstance(value, Mapping):
        return {"kind": "dict", "size": len(value)}
    if isinstance(value, Sequence):
        return {"kind": "list", "size": len(value)}
    return {"kind": type(value).__name__, "size": 0}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def _safe_label(value: Any, limit: int = 100) -> str:
    text = str(value or "").strip()
    return text[:limit]


def _tokens_from_mapping(value: Any) -> Dict[str, int]:
    if not isinstance(value, Mapping):
        return {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    input_tokens = _safe_int(
        value.get("input_tokens", value.get("prompt_tokens", 0))
    )
    output_tokens = _safe_int(
        value.get("output_tokens", value.get("completion_tokens", 0))
    )
    total_tokens = _safe_int(
        value.get("total_tokens", input_tokens + output_tokens)
    )
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": max(total_tokens, input_tokens + output_tokens),
    }


_SECRET_ENV_NAMES = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENAI_API_KEY",
    "EMBEDDING_API_KEY",
    "LANGCHAIN_API_KEY",
    "NEXUS_SESSION_SECRET",
    "POSTGRES_PASSWORD",
)
_SECRET_PATTERNS = (
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\bsk-[0-9A-Za-z_\-]{12,}\b"),
    re.compile(r"\bAQ\.[0-9A-Za-z._\-]{20,}\b"),
    re.compile(r"(?i)\bbearer\s+[0-9A-Za-z._\-]{8,}"),
    re.compile(
        r"(?i)\b(api[_-]?key|secret|password|access[_-]?token|refresh[_-]?token)"
        r"\b\s*[:=]\s*['\"]?[0-9A-Za-z._\-]{8,}"
    ),
)


def _redact_secrets(value: Any) -> str:
    """Remove credentials from captured text without exposing their values."""

    text = str(value or "")
    for name in _SECRET_ENV_NAMES:
        secret = os.getenv(name)
        if secret and len(secret) >= 8:
            text = text.replace(secret, REDACTED)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


def _bounded_capture(value: Any, limit: int = MAX_CAPTURE_MESSAGE) -> str:
    text = _redact_secrets(value)
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…[truncated {len(text) - limit} characters]"


def _safe_metadata(value: Any, depth: int = 0) -> Dict[str, Any]:
    """Return a bounded, redacted JSON-safe mapping for stage/decision facts."""

    if not isinstance(value, Mapping) or depth > 3:
        return {}
    cleaned: Dict[str, Any] = {}
    for key, item in list(value.items())[:24]:
        name = str(key)[:60]
        if not name:
            continue
        if item is None or isinstance(item, (bool, int)):
            cleaned[name] = item
        elif isinstance(item, float):
            if item == item and item not in (float("inf"), float("-inf")):
                cleaned[name] = round(item, 6)
        elif isinstance(item, str):
            cleaned[name] = _bounded_capture(item, 400)
        elif isinstance(item, Mapping) and depth < 2:
            nested = _safe_metadata(item, depth + 1)
            if nested:
                cleaned[name] = nested
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes)):
            values: List[Any] = []
            for entry in list(item)[:16]:
                if entry is None or isinstance(entry, (bool, int, float)):
                    values.append(entry)
                elif isinstance(entry, str):
                    values.append(_bounded_capture(entry, 200))
                elif isinstance(entry, Mapping) and depth < 2:
                    nested = _safe_metadata(entry, depth + 1)
                    if nested:
                        values.append(nested)
            cleaned[name] = values
    return cleaned


_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(password|passcode|secret|token|api[_-]?key|authorization|cookie|"
    r"credential|private[_-]?key|session[_-]?key|otp|pin|ssn|credit[_-]?card)"
)


def _sanitize_value(value: Any, *, depth: int = 0, limit: int = 400) -> Any:
    """Recursively redact sensitive keys and bound arbitrary tool values."""

    if depth > 3:
        return "[truncated]"
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if value == value and value not in (float("inf"), float("-inf")):
            return round(value, 6)
        return None
    if isinstance(value, str):
        return _bounded_capture(value, limit)
    if isinstance(value, Mapping):
        cleaned: Dict[str, Any] = {}
        for key, item in list(value.items())[:24]:
            name = str(key)[:80]
            if not name:
                continue
            if _SENSITIVE_KEY_RE.search(name):
                cleaned[name] = REDACTED
            else:
                cleaned[name] = _sanitize_value(
                    item, depth=depth + 1, limit=limit
                )
        return cleaned
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [
            _sanitize_value(item, depth=depth + 1, limit=limit)
            for item in list(value)[:24]
        ]
    return _bounded_capture(str(value), limit)


def _sanitize_tool_args(args: Any) -> Dict[str, Any]:
    if not isinstance(args, Mapping):
        return {}
    sanitized = _sanitize_value(dict(args), limit=300)
    return sanitized if isinstance(sanitized, dict) else {}


def _prompt_role_label(role: str) -> str:
    lowered = str(role or "").strip().lower()
    if lowered in {"system", "developer"}:
        return lowered
    if lowered in {"human", "user"}:
        return "user"
    if lowered in {"ai", "assistant"}:
        return "assistant"
    if lowered in {"tool", "function", "toolmessage"}:
        return "tool"
    if lowered == "prompt" or lowered.startswith("prompt["):
        return "prompt"
    return lowered or "message"


def _prompt_sections(messages: Any) -> List[Dict[str, Any]]:
    sections: List[Dict[str, Any]] = []
    if not isinstance(messages, Sequence) or isinstance(messages, (str, bytes)):
        return sections
    for index, message in enumerate(list(messages)):
        if not isinstance(message, Mapping):
            continue
        role = _prompt_role_label(str(message.get("role") or ""))
        content = str(message.get("content") or "")
        section: Dict[str, Any] = {
            "index": index,
            "role": role,
            "label": f"{role} message #{index + 1}",
            "content": content,
            "chars": len(content),
            "tokens": None,
            "token_note": "Per-section token counts are not reported by the provider.",
            "source": "provider_request_capture",
            "reconstructed": False,
        }
        if message.get("tool_calls"):
            section["tool_calls"] = copy.deepcopy(message.get("tool_calls"))
        sections.append(section)
    return sections


def _derive_prompt_inspector(debug: Mapping[str, Any]) -> Dict[str, Any]:
    calls_raw = (
        ((debug.get("llm") or {}).get("calls"))
        if isinstance(debug, Mapping)
        else None
    )
    calls: List[Dict[str, Any]] = []
    if isinstance(calls_raw, Sequence) and not isinstance(calls_raw, (str, bytes)):
        for call in list(calls_raw)[:MAX_CAPTURE_LLM_CALLS]:
            if not isinstance(call, Mapping):
                continue
            sections = _prompt_sections(call.get("messages"))
            calls.append(
                {
                    "id": call.get("id"),
                    "node": call.get("node"),
                    "attempt": call.get("attempt"),
                    "model": call.get("model"),
                    "provider": call.get("provider"),
                    "status": call.get("status"),
                    "latency_ms": call.get("latency_ms"),
                    "parameters": copy.deepcopy(call.get("parameters") or {}),
                    "sections": sections,
                    "message_count": len(sections),
                    "total_chars": sum(item["chars"] for item in sections),
                    "response": call.get("response") or "",
                    "tool_calls": copy.deepcopy(call.get("tool_calls") or []),
                    "usage": copy.deepcopy(call.get("usage") or {}),
                    "error_type": call.get("error_type"),
                    "source": "langchain_callback_provider_request",
                    "reconstructed": False,
                }
            )
    context_runs = (
        ((debug.get("context") or {}).get("runs"))
        if isinstance(debug, Mapping)
        else None
    )
    context_sections: List[Dict[str, Any]] = []
    if isinstance(context_runs, Sequence) and not isinstance(
        context_runs, (str, bytes)
    ):
        for index, item in enumerate(list(context_runs)[: MAX_CAPTURE_ATTEMPTS * 2]):
            if not isinstance(item, Mapping):
                continue
            combined = str(item.get("combined") or "")
            context_sections.append(
                {
                    "index": index,
                    "label": f"Retrieved/tool context run #{index + 1}",
                    "role": "retrieved_context",
                    "content": combined,
                    "chars": len(combined),
                    "tokens": None,
                    "source": "tool_result_context_assembly",
                    "reconstructed": False,
                    "retrieval_run_ids": list(
                        item.get("retrieval_run_ids") or []
                    ),
                }
            )
    return {
        "available": bool(calls),
        "reason": (
            "" if calls else "No LLM callback request was captured for this trace."
        ),
        "calls": calls,
        "context_sections": context_sections,
        "tool_definitions_captured": False,
        "tool_definitions_note": (
            "Only the tool count reported by the callback is captured; full "
            "tool JSON schemas were not available in the callback metadata."
        ),
        "not_captured": [
            "Hidden chain-of-thought and private model reasoning.",
            "Tokenizer-level per-section token counts.",
            "Exact provider-side prompt mutation or hidden system injection.",
        ],
    }


def _derive_token_inspector(
    data: Mapping[str, Any], debug: Mapping[str, Any]
) -> Dict[str, Any]:
    totals = _tokens_from_mapping(data.get("token_totals"))
    calls_raw = (
        ((debug.get("llm") or {}).get("calls"))
        if isinstance(debug, Mapping)
        else None
    )
    calls: List[Dict[str, Any]] = []
    if isinstance(calls_raw, Sequence) and not isinstance(calls_raw, (str, bytes)):
        for call in list(calls_raw)[:MAX_CAPTURE_LLM_CALLS]:
            if not isinstance(call, Mapping):
                continue
            usage = _tokens_from_mapping(call.get("usage"))
            calls.append(
                {
                    "id": call.get("id"),
                    "node": call.get("node"),
                    "model": call.get("model"),
                    "provider": call.get("provider"),
                    "input_tokens": usage["input_tokens"],
                    "output_tokens": usage["output_tokens"],
                    "total_tokens": usage["total_tokens"],
                    "usage_reported": any(usage.values()),
                    "latency_ms": call.get("latency_ms"),
                    "status": call.get("status"),
                }
            )
    context_raw = (
        ((debug.get("context") or {}).get("runs"))
        if isinstance(debug, Mapping)
        else None
    )
    context_runs: List[Dict[str, Any]] = []
    if isinstance(context_raw, Sequence) and not isinstance(
        context_raw, (str, bytes)
    ):
        for item in list(context_raw)[: MAX_CAPTURE_ATTEMPTS * 2]:
            if not isinstance(item, Mapping):
                continue
            context_runs.append(
                {
                    "id": item.get("id"),
                    "attempt": item.get("attempt"),
                    "chars": item.get("chars"),
                    "input_tokens": item.get("input_tokens"),
                    "llm_call_id": item.get("llm_call_id"),
                    "context_window": item.get("context_window"),
                    "truncation": item.get("truncation"),
                    "deduplication": item.get("deduplication"),
                }
            )
    window = data.get("context_window")
    context_limit = int(window) if isinstance(window, int) and window > 0 else None
    remaining = (
        max(0, context_limit - totals["input_tokens"])
        if context_limit is not None and totals["input_tokens"] > 0
        else None
    )
    return {
        "usage_available": any(totals.values()),
        "totals": totals,
        "calls": calls,
        "context_runs": context_runs,
        "context_limit": context_limit,
        "context_window_source": (
            "configured_model_spec" if context_limit is not None else "unavailable"
        ),
        "remaining_context_tokens": remaining,
        "tokenizer": {
            "exact_token_ids": False,
            "reason": (
                "The runtime receives aggregate usage metadata only; exact "
                "token IDs and the provider tokenizer are not exposed."
            ),
        },
        "truncation": {
            "decisions": [],
            "captured": False,
            "reason": (
                "Provider-side truncation decisions are not reported; context "
                "runs without provider metadata are labeled unknown."
            ),
        },
        "not_captured": [
            "System/history/retrieval-output per-section token split unless "
            "explicitly reported by the provider.",
            "Exact token IDs and tokenizer vocabulary.",
            "Provider context-window size unless a matching model spec is configured.",
        ],
    }


def _derive_graph_path(data: Mapping[str, Any]) -> Dict[str, Any]:
    spans = data.get("spans") or []
    node_spans = [
        span
        for span in spans
        if isinstance(span, Mapping) and span.get("kind") == "node"
    ]
    node_spans = sorted(
        node_spans,
        key=lambda span: str(span.get("started_at") or ""),
    )
    executed: List[Dict[str, Any]] = []
    transitions: List[Dict[str, Any]] = []
    for span in node_spans:
        attrs = (
            span.get("attributes")
            if isinstance(span.get("attributes"), Mapping)
            else {}
        )
        route_from = str(attrs.get("route_from") or "")
        node_id = str(span.get("name") or "")
        if not node_id:
            continue
        entry = {
            "node": node_id,
            "status": span.get("status") or "unknown",
            "route_from": route_from or None,
            "started_at": span.get("started_at"),
            "ended_at": span.get("ended_at"),
            "duration_ms": span.get("duration_ms"),
            "source": span.get("source"),
            "conditional": route_from in {"executor", "evaluator", "correction"},
            "state_changes": copy.deepcopy(attrs.get("state_changes") or {}),
        }
        executed.append(entry)
        if route_from and route_from != "start":
            transitions.append(
                {
                    "source": route_from,
                    "target": node_id,
                    "conditional": entry["conditional"],
                    "status": entry["status"],
                    "occurred_at": span.get("started_at"),
                }
            )
    return {
        "available": bool(executed),
        "executed_nodes": executed,
        "transitions": transitions,
        "executed_node_names": [item["node"] for item in executed],
        "failed_nodes": [
            item["node"] for item in executed if item["status"] == "failed"
        ],
        "note": (
            "Executed path comes from real node callback/update spans; graph "
            "topology is read from the compiled LangGraph on /api/studio/workflow."
        ),
    }


def _derive_cost(data: Mapping[str, Any]) -> Dict[str, Any]:
    totals = _tokens_from_mapping(data.get("token_totals"))
    pricing = data.get("pricing")
    if not isinstance(pricing, Mapping):
        return {
            "available": False,
            "estimated": True,
            "amount_usd": None,
            "reason": (
                "No matching model pricing metadata is configured for this "
                "runtime, so cost cannot be estimated."
            ),
        }
    input_price = pricing.get("input_cost_per_1k")
    output_price = pricing.get("output_cost_per_1k")
    if not any(totals.values()) or input_price is None or output_price is None:
        return {
            "available": False,
            "estimated": True,
            "amount_usd": None,
            "reason": (
                "Actual token usage or configured pricing metadata is missing."
            ),
        }
    try:
        amount = (
            totals["input_tokens"] * float(input_price)
            + totals["output_tokens"] * float(output_price)
        ) / 1000.0
        return {
            "available": True,
            "estimated": True,
            "amount_usd": round(amount, 6),
            "input_cost_per_1k": float(input_price),
            "output_cost_per_1k": float(output_price),
            "pricing_source": str(
                pricing.get("source") or "configured_model_spec"
            ),
            "reason": (
                "Estimated from actual reported token usage multiplied by the "
                "configured per-1k model prices. Not a provider invoice."
            ),
        }
    except (TypeError, ValueError):
        return {
            "available": False,
            "estimated": True,
            "amount_usd": None,
            "reason": "Configured pricing metadata is malformed.",
        }


def _message_text(content: Any) -> str:
    """Flatten text content blocks; never inspect reasoning channels."""

    if isinstance(content, str):
        return content
    if isinstance(content, Sequence) and not isinstance(content, (str, bytes)):
        parts: List[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, Mapping):
                block_type = str(block.get("type") or "")
                if block_type in {"text", "input_text", "output_text"} and isinstance(
                    block.get("text"), str
                ):
                    parts.append(str(block["text"]))
                elif block_type in {"image", "image_url", "audio", "video"}:
                    parts.append(f"[{block_type} omitted]")
                elif isinstance(block.get("text"), str):
                    parts.append(str(block["text"]))
        return "\n".join(parts)
    return str(content or "")


def _tool_call_records(tool_calls: Any) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    if not isinstance(tool_calls, Sequence) or isinstance(tool_calls, (str, bytes)):
        return records
    for call in list(tool_calls)[:12]:
        if not isinstance(call, Mapping):
            continue
        args = call.get("args")
        records.append(
            {
                "name": _safe_label(call.get("name") or "tool", 80),
                "id": _safe_label(call.get("id") or "", 80),
                "args": _bounded_capture(
                    json.dumps(args, default=str) if args is not None else "",
                    2000,
                ),
            }
        )
    return records


def _message_record(message: Any) -> Dict[str, Any]:
    role = str(
        getattr(message, "type", "") or getattr(message, "role", "") or "message"
    )
    record: Dict[str, Any] = {
        "role": _safe_label(role, 30),
        "content": _bounded_capture(
            _message_text(getattr(message, "content", "")), MAX_CAPTURE_MESSAGE
        ),
    }
    calls = _tool_call_records(getattr(message, "tool_calls", None))
    if calls:
        record["tool_calls"] = calls
    return record


class TraceRecord:
    """Thread-safe container for one trace."""

    def __init__(self, payload: Dict[str, Any]) -> None:
        self.lock = threading.RLock()
        self.data = payload


class TraceStore:
    """Process-local bounded store of access-scoped trace records."""

    def __init__(self, max_traces: int = MAX_TRACES) -> None:
        self.max_traces = max(1, min(1000, int(max_traces)))
        self._records: "OrderedDict[str, TraceRecord]" = OrderedDict()
        self._lock = threading.RLock()
        self._sequence = 0

    def next_sequence(self) -> int:
        with self._lock:
            self._sequence += 1
            return self._sequence

    def add(self, record: TraceRecord) -> None:
        with self._lock:
            self._records[record.data["trace_id"]] = record
            while len(self._records) > self.max_traces:
                self._records.popitem(last=False)

    def snapshot(self, record: TraceRecord) -> Dict[str, Any]:
        with record.lock:
            data = record.data
            spans = [
                {
                    "id": str(span.get("id") or ""),
                    "kind": str(span.get("kind") or ""),
                    "name": str(span.get("name") or ""),
                    "source": str(span.get("source") or ""),
                    "status": str(span.get("status") or ""),
                    "started_at": span.get("started_at"),
                    "ended_at": span.get("ended_at"),
                    "duration_ms": round(
                        _safe_float(span.get("duration_ms")), 2
                    ),
                    "error_type": span.get("error_type"),
                    "attributes": dict(span.get("attributes") or {}),
                }
                for span in data.get("spans") or []
            ]
            debug = copy.deepcopy(data.get("debug") or {})
            prompt = _derive_prompt_inspector(debug)
            tokens = _derive_token_inspector(data, debug)
            graph_path = _derive_graph_path(data)
            cost = _derive_cost(data)
            return {
                "trace_id": data["trace_id"],
                "session_id": data.get("session_id", ""),
                "request_id": data.get("request_id", ""),
                "turn_id": data.get("turn_id", ""),
                "surface": data.get("surface", "chat"),
                "model": data.get("model", ""),
                "status": data.get("status", "running"),
                "started_at": data.get("started_at"),
                "finished_at": data.get("finished_at"),
                "duration_ms": data.get("duration_ms"),
                "node_count": int(data.get("node_count") or 0),
                "llm_calls": int(data.get("llm_calls") or 0),
                "tool_calls": int(data.get("tool_calls") or 0),
                "span_count": len(spans),
                "token_totals": dict(data.get("token_totals") or {}),
                "verification": data.get("verification"),
                "score": data.get("score"),
                "best_score": data.get("best_score"),
                "threshold": data.get("threshold"),
                "execution_status": data.get("execution_status"),
                "correction_attempts": int(data.get("correction_attempts") or 0),
                "citations": int(data.get("citations") or 0),
                "approval_required": bool(data.get("approval_required")),
                "error_type": data.get("error_type"),
                "debug": debug,
                "spans": spans,
                "stages": copy.deepcopy(list(data.get("stages") or [])),
                "stage_count": len(data.get("stages") or []),
                "routing": copy.deepcopy(dict(data.get("routing") or {})),
                "tools": copy.deepcopy(list(data.get("tools") or [])),
                "tool_count_detail": len(data.get("tools") or []),
                "prompt": copy.deepcopy(prompt),
                "tokens": copy.deepcopy(tokens),
                "graph_path": copy.deepcopy(graph_path),
                "cost": copy.deepcopy(cost),
                "process_local": True,
            }

    def summary_for(self, record: TraceRecord) -> Dict[str, Any]:
        payload = self.snapshot(record)
        payload.pop("spans", None)
        payload.pop("debug", None)
        payload.pop("stages", None)
        payload.pop("routing", None)
        payload.pop("tools", None)
        payload.pop("prompt", None)
        payload.pop("tokens", None)
        payload.pop("graph_path", None)
        payload.pop("cost", None)
        return payload

    def _ordered_records(self) -> List[TraceRecord]:
        with self._lock:
            return sorted(
                self._records.values(),
                key=lambda item: item.data.get("_sequence", 0),
                reverse=True,
            )

    def list_for_access(
        self,
        access_fingerprint: str,
        limit: int = 50,
        *,
        session_id: str = "",
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return []
        limit = max(1, min(200, int(limit)))
        offset = max(0, int(offset))
        wanted_session = str(session_id or "").strip()
        results: List[Dict[str, Any]] = []
        matched = 0
        for record in self._ordered_records():
            with record.lock:
                if record.data.get("access_fingerprint") != fingerprint:
                    continue
                if wanted_session and record.data.get("session_id") != wanted_session:
                    continue
            if matched < offset:
                matched += 1
                continue
            results.append(self.summary_for(record))
            matched += 1
            if len(results) >= limit:
                break
        return results

    def get_for_access(
        self, trace_id: str, access_fingerprint: str
    ) -> Optional[Dict[str, Any]]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return None
        with self._lock:
            record = self._records.get(str(trace_id))
        if record is None:
            return None
        with record.lock:
            if record.data.get("access_fingerprint") != fingerprint:
                return None
        return self.snapshot(record)

    def all_for_access(self, access_fingerprint: str) -> List[Dict[str, Any]]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return []
        details: List[Dict[str, Any]] = []
        for record in self._ordered_records():
            with record.lock:
                if record.data.get("access_fingerprint") != fingerprint:
                    continue
            details.append(self.snapshot(record))
        return details

    def count_for_access(
        self, access_fingerprint: str, *, session_id: str = ""
    ) -> int:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return 0
        wanted_session = str(session_id or "").strip()
        count = 0
        with self._lock:
            records = list(self._records.values())
        for record in records:
            with record.lock:
                if record.data.get("access_fingerprint") != fingerprint:
                    continue
                if wanted_session and record.data.get("session_id") != wanted_session:
                    continue
                count += 1
        return count

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "backend": "process-memory",
                "capacity": self.max_traces,
                "stored": len(self._records),
                "process_local": True,
            }


class TraceRecorder:
    """Collect allowlisted trace facts for one chat or Studio turn."""

    def __init__(
        self,
        store: TraceStore,
        *,
        access_fingerprint: str,
        session_id: str = "",
        request_id: str = "",
        turn_id: str = "",
        model: str = "",
        surface: str = "chat",
        tool_descriptions: Optional[Mapping[str, str]] = None,
        pricing: Optional[Mapping[str, Any]] = None,
        context_window: Optional[int] = None,
    ) -> None:
        self._store = store
        self._tool_descriptions: Dict[str, str] = {}
        if isinstance(tool_descriptions, Mapping):
            for key, value in list(tool_descriptions.items())[:100]:
                name = _safe_label(key, 100)
                if name and isinstance(value, str) and value.strip():
                    self._tool_descriptions[name] = value.strip()[:400]
        clean_pricing: Optional[Dict[str, Any]] = None
        if isinstance(pricing, Mapping) and (
            pricing.get("input_cost_per_1k") is not None
            or pricing.get("output_cost_per_1k") is not None
        ):
            clean_pricing = {
                "input_cost_per_1k": pricing.get("input_cost_per_1k"),
                "output_cost_per_1k": pricing.get("output_cost_per_1k"),
                "source": _safe_label(pricing.get("source") or "", 80),
            }
        self._context_window = (
            int(context_window)
            if isinstance(context_window, int) and context_window > 0
            else None
        )
        self._started = time.perf_counter()
        self._finished = False
        self._sequence = store.next_sequence()
        self._spans_by_run: Dict[str, str] = {}
        self._span_starts: Dict[str, float] = {}
        self._stage_starts: Dict[str, float] = {}
        self._stage_by_run: Dict[str, str] = {}
        self._callback_nodes: set = set()
        self._seen_state_keys: set = set()
        self._last_node = ""
        self._canonical_tools = False
        self._callback_tokens = {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
        }
        self._capture_budget = MAX_CAPTURE_TEXT_BUDGET
        self._llm_calls_by_run: Dict[str, int] = {}
        self._pending_draft = ""
        self._pending_draft_meta: Dict[str, Any] = {}
        self._pending_correction: Optional[Dict[str, Any]] = None
        self._awaiting_correction_retrieval = False
        self._pending_new_chunk_ids: List[str] = []
        self._debug_payload: Dict[str, Any] = {
            "query": {
                "original": "",
                "retrieval_queries": [],
                "transformations": [],
                "plan": None,
                "not_captured": [
                    "Internal query rewriting not returned by this retriever.",
                ],
            },
            "retrieval": {
                "runs": [],
                "not_captured": [
                    "Per-chunk filtering identities and reasons "
                    "(the retriever reports aggregate counts only).",
                ],
            },
            "reranking": {
                "records": [],
                "not_captured": [
                    "Before/after rerank scores when the retriever does not "
                    "report them.",
                ],
            },
            "context": {"runs": []},
            "llm": {"calls": []},
            "attempts": [],
            "corrections": [],
            "final": {
                "response": "",
                "citations": [],
                "claim_map": [],
                "score": None,
                "best_score": None,
                "threshold": None,
                "verification": None,
                "execution_status": None,
                "duration_ms": None,
            },
            "not_captured": [
                "Hidden chain-of-thought (never captured by design).",
                "Context-window size and truncation (not exposed by the provider).",
                "Reranking internals when the retriever does not report them.",
            ],
        }
        self._record = TraceRecord(
            {
                "trace_id": f"tr_{uuid.uuid4().hex}",
                "access_fingerprint": str(access_fingerprint or ""),
                "session_id": _safe_label(session_id, 64),
                "request_id": _safe_label(request_id, 96),
                "turn_id": _safe_label(turn_id, 96),
                "surface": _safe_label(surface, 24) or "chat",
                "model": _safe_label(model, 80),
                "status": "running",
                "started_at": _now_iso(),
                "finished_at": None,
                "duration_ms": None,
                "spans": [],
                "token_totals": {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                },
                "node_count": 0,
                "llm_calls": 0,
                "tool_calls": 0,
                "verification": None,
                "score": None,
                "best_score": None,
                "threshold": None,
                "execution_status": None,
                "correction_attempts": 0,
                "citations": 0,
                "approval_required": False,
                "error_type": None,
                "debug": self._debug_payload,
                "pricing": clean_pricing,
                "context_window": self._context_window,
                "tools": [],
                "stages": [],
                "routing": {
                    "decisions": [],
                    "not_captured": [
                        "Hidden chain-of-thought or private model reasoning is "
                        "never captured. Decision reasons only include explicit "
                        "structured outputs, graph edges, or tool metadata.",
                    ],
                },
                "_sequence": self._sequence,
            }
        )
        store.add(self._record)
        self._handler = _TraceCallbackHandler(self)

    @property
    def trace_id(self) -> str:
        return str(self._record.data["trace_id"])

    @property
    def finished(self) -> bool:
        return self._finished

    @property
    def callback_handler(self) -> BaseCallbackHandler:
        return self._handler

    # -- lifecycle stages & routing decisions -----------------------------
    def begin_stage(
        self,
        stage: str,
        *,
        label: str = "",
        input_summary: str = "",
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> str:
        """Start a real lifecycle stage and return its identifier."""

        try:
            with self._record.lock:
                if self._finished:
                    return ""
                stages = self._record.data["stages"]
                if len(stages) >= MAX_STAGES_PER_TRACE:
                    return ""
                stage_id = f"st_{uuid.uuid4().hex[:12]}"
                entry = {
                    "id": stage_id,
                    "stage": _safe_label(stage, 60) or "stage",
                    "label": _safe_label(label, 100)
                    or _safe_label(stage, 100).replace("_", " ").title(),
                    "status": "running",
                    "started_at": _now_iso(),
                    "ended_at": None,
                    "duration_ms": None,
                    "input_summary": _bounded_capture(input_summary, 600),
                    "output_summary": "",
                    "metadata": _safe_metadata(metadata),
                    "errors": [],
                    "retries": 0,
                }
                stages.append(entry)
                self._stage_starts[stage_id] = time.perf_counter()
                return stage_id
        except Exception:
            pass
        return ""

    def end_stage(
        self,
        stage_id: str,
        *,
        status: str = "success",
        output_summary: str = "",
        metadata: Optional[Mapping[str, Any]] = None,
        errors: Optional[Sequence[Any]] = None,
        retries: Optional[int] = None,
    ) -> None:
        try:
            if not stage_id:
                return
            with self._record.lock:
                entry = next(
                    (
                        item
                        for item in self._record.data.get("stages", [])
                        if item.get("id") == stage_id
                    ),
                    None,
                )
                if entry is None:
                    return
                started = self._stage_starts.pop(stage_id, None)
                entry["status"] = _safe_label(status, 24) or "success"
                entry["ended_at"] = _now_iso()
                if started is not None:
                    entry["duration_ms"] = round(
                        (time.perf_counter() - started) * 1000, 2
                    )
                if output_summary:
                    entry["output_summary"] = _bounded_capture(output_summary, 800)
                if metadata:
                    entry["metadata"] = {
                        **dict(entry.get("metadata") or {}),
                        **_safe_metadata(metadata),
                    }
                if errors:
                    entry["errors"] = [
                        _bounded_capture(item, 300)
                        for item in list(errors)[:8]
                        if str(item or "").strip()
                    ]
                if retries is not None:
                    entry["retries"] = max(0, int(retries))
        except Exception:
            pass

    def record_stage(
        self,
        stage: str,
        *,
        status: str = "success",
        label: str = "",
        input_summary: str = "",
        output_summary: str = "",
        metadata: Optional[Mapping[str, Any]] = None,
        errors: Optional[Sequence[Any]] = None,
        retries: int = 0,
        duration_ms: float = 0.0,
    ) -> None:
        """Record an instantaneous, already-completed lifecycle stage."""

        try:
            with self._record.lock:
                if self._finished:
                    return
                stages = self._record.data["stages"]
                if len(stages) >= MAX_STAGES_PER_TRACE:
                    return
                stages.append(
                    {
                        "id": f"st_{uuid.uuid4().hex[:12]}",
                        "stage": _safe_label(stage, 60) or "stage",
                        "label": _safe_label(label, 100)
                        or _safe_label(stage, 100).replace("_", " ").title(),
                        "status": _safe_label(status, 24) or "success",
                        "started_at": _now_iso(),
                        "ended_at": _now_iso(),
                        "duration_ms": round(max(0.0, float(duration_ms or 0.0)), 2),
                        "input_summary": _bounded_capture(input_summary, 600),
                        "output_summary": _bounded_capture(output_summary, 800),
                        "metadata": _safe_metadata(metadata),
                        "errors": [
                            _bounded_capture(item, 300)
                            for item in list(errors or [])[:8]
                            if str(item or "").strip()
                        ],
                        "retries": max(0, int(retries or 0)),
                    }
                )
        except Exception:
            pass

    def record_routing_decision(
        self,
        *,
        source: str,
        decision: str,
        selected: Optional[Sequence[str]] = None,
        reason: str = "",
        reason_available: Optional[bool] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                routing = self._record.data.setdefault(
                    "routing", {"decisions": [], "not_captured": []}
                )
                decisions = routing.setdefault("decisions", [])
                if len(decisions) >= MAX_ROUTING_DECISIONS:
                    return
                clean_reason = _bounded_capture(reason, 1200)
                decisions.append(
                    {
                        "id": f"rt_{uuid.uuid4().hex[:10]}",
                        "at": _now_iso(),
                        "source": _safe_label(source, 60),
                        "decision": _safe_label(decision, 60),
                        "selected": [
                            _safe_label(item, 80)
                            for item in list(selected or [])[:12]
                            if str(item or "").strip()
                        ],
                        "reason": clean_reason,
                        "reason_available": (
                            bool(clean_reason)
                            if reason_available is None
                            else bool(reason_available)
                        ),
                        "metadata": _safe_metadata(metadata),
                    }
                )
        except Exception:
            pass

    # -- internal helpers -------------------------------------------------
    def _span(self, kind: str, name: str, *, source: str) -> Optional[Dict[str, Any]]:
        data = self._record.data
        spans = data["spans"]
        if len(spans) >= MAX_SPANS_PER_TRACE:
            return None
        span = {
            "id": f"sp_{uuid.uuid4().hex[:12]}",
            "kind": _safe_label(kind, 20),
            "name": _safe_label(name, 100) or _safe_label(kind, 20),
            "source": _safe_label(source, 20),
            "status": "running",
            "started_at": _now_iso(),
            "ended_at": None,
            "duration_ms": 0.0,
            "error_type": None,
            "attributes": {},
        }
        spans.append(span)
        self._span_starts[span["id"]] = time.perf_counter()
        return span

    def _find_span(self, span_id: str) -> Optional[Dict[str, Any]]:
        for span in self._record.data["spans"]:
            if span["id"] == span_id:
                return span
        return None

    def _complete_span(
        self,
        span: Dict[str, Any],
        *,
        status: str,
        error_type: Optional[str] = None,
        duration_ms: Optional[float] = None,
    ) -> None:
        started = self._span_starts.pop(span["id"], None)
        if duration_ms is not None:
            span["duration_ms"] = round(_safe_float(duration_ms), 2)
        elif started is not None:
            span["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
        span["status"] = _safe_label(status, 24) or "success"
        span["ended_at"] = _now_iso()
        if error_type:
            span["error_type"] = _safe_label(error_type, 80)
        self._refresh_counts()

    def _refresh_counts(self) -> None:
        spans = self._record.data["spans"]
        self._record.data["node_count"] = sum(
            1 for span in spans if span["kind"] == "node"
        )
        self._record.data["llm_calls"] = sum(
            1 for span in spans if span["kind"] == "llm"
        )
        self._record.data["tool_calls"] = sum(
            1 for span in spans if span["kind"] == "tool"
        )

    @staticmethod
    def _error_name(error: Any) -> str:
        if isinstance(error, BaseException):
            return type(error).__name__
        return type(error).__name__ if error is not None else "Error"

    # -- rich debug capture ----------------------------------------------
    def _debug(self) -> Dict[str, Any]:
        return self._record.data["debug"]

    def _spend_capture(self, value: Any, limit: int) -> str:
        text = _bounded_capture(value, limit)
        if self._capture_budget <= 0:
            return "[capture limit reached]"
        allowed = min(len(text), self._capture_budget)
        self._capture_budget -= allowed
        if allowed < len(text):
            return text[:allowed] + "\n…[capture limit reached]"
        return text

    def record_user_query(self, text: str) -> None:
        try:
            with self._record.lock:
                query = self._debug()["query"]
                if not query.get("original") and str(text or "").strip():
                    query["original"] = self._spend_capture(text, 4000)
        except Exception:
            pass

    def _capture_messages(
        self,
        messages: Optional[Sequence[Any]] = None,
        prompts: Optional[Sequence[Any]] = None,
    ) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        if messages:
            for message in list(messages)[:MAX_CAPTURE_MESSAGES]:
                record = _message_record(message)
                record["content"] = self._spend_capture(
                    record.get("content") or "", MAX_CAPTURE_MESSAGE
                )
                records.append(record)
        elif prompts:
            for index, prompt in enumerate(list(prompts)[:MAX_CAPTURE_MESSAGES]):
                records.append(
                    {
                        "role": "prompt" if index == 0 else f"prompt[{index}]",
                        "content": self._spend_capture(
                            prompt, MAX_CAPTURE_MESSAGE
                        ),
                    }
                )
        return records

    @staticmethod
    def _capture_parameters(parameters: Any) -> Dict[str, Any]:
        if not isinstance(parameters, Mapping):
            return {}
        captured: Dict[str, Any] = {}
        for key in (
            "temperature",
            "top_p",
            "top_k",
            "max_output_tokens",
            "max_tokens",
            "candidate_count",
            "stop",
            "seed",
        ):
            value = parameters.get(key)
            if isinstance(value, (str, int, float, bool)) and str(value) != "":
                captured[key] = value
        return captured

    def _capture_plan(self, update: Mapping[str, Any]) -> None:
        plan = update.get("execution_plan")
        if not isinstance(plan, Sequence) or isinstance(plan, (str, bytes)):
            return
        tasks: List[Dict[str, Any]] = []
        for task in list(plan)[:12]:
            if not isinstance(task, Mapping):
                continue
            tasks.append(
                {
                    "step": task.get("step"),
                    "description": _bounded_capture(
                        task.get("description") or "", 500
                    ),
                    "tool_hint": _safe_label(task.get("tool_hint") or "", 60),
                }
            )
        self._debug()["query"]["plan"] = {
            "goal": _bounded_capture(update.get("user_goal") or "", 1000),
            "summary": _bounded_capture(update.get("plan_summary") or "", 2000),
            "status": _safe_label(update.get("plan_status") or "", 40),
            "requires_tools": update.get("plan_requires_tools"),
            "tasks": tasks,
        }

    def _capture_executor(self, update: Mapping[str, Any]) -> None:
        messages = update.get("messages")
        ai_text = ""
        tool_calls: List[Dict[str, Any]] = []
        if isinstance(messages, Sequence) and not isinstance(
            messages, (str, bytes)
        ):
            for message in reversed(list(messages)):
                role = str(getattr(message, "type", "") or "")
                if role in {"ai", "assistant"}:
                    ai_text = _message_text(getattr(message, "content", ""))
                    tool_calls = _tool_call_records(
                        getattr(message, "tool_calls", None)
                    )
                    break
        response = str(update.get("draft_response") or "") or ai_text
        self._pending_draft = self._spend_capture(response, 12000)
        self._pending_draft_meta = {
            "tool_calls": tool_calls,
            "error": _bounded_capture(update.get("error") or "", 1000),
            "executor_iterations": update.get("executor_iterations"),
        }
        if self._pending_correction is not None:
            self._pending_correction["next_response"] = self._pending_draft
            self._pending_correction = None

    def _parse_context_chunks(
        self,
        content: str,
        citations: Sequence[Any],
        *,
        backend: str,
    ) -> List[Dict[str, Any]]:
        chunks: List[Dict[str, Any]] = []
        if not content:
            return chunks
        pattern = re.compile(r"(?m)^\[S(\d+)\]\s*(.*)$")
        matches = list(pattern.finditer(content))
        for index, match in enumerate(matches):
            if len(chunks) >= MAX_CAPTURE_CHUNKS:
                break
            marker = int(match.group(1))
            start = match.end()
            end = (
                matches[index + 1].start()
                if index + 1 < len(matches)
                else len(content)
            )
            text = content[start:end].strip()
            citation = (
                citations[marker - 1]
                if 0 <= marker - 1 < len(citations)
                and isinstance(citations[marker - 1], Mapping)
                else {}
            )
            score = citation.get("score")
            score_value = (
                float(score) if isinstance(score, (int, float)) else None
            )
            selection = f"Authorized hit #{marker} returned by {backend or 'the retriever'}"
            if score_value is not None:
                selection += f" with score {score_value:.4f}"
            chunks.append(
                {
                    "marker": f"S{marker}",
                    "rank": marker,
                    "document_id": str(citation.get("document_id") or ""),
                    "title": str(
                        citation.get("title")
                        or match.group(2).split(" — ")[0].strip()
                    ),
                    "version": str(citation.get("version") or ""),
                    "page": citation.get("page"),
                    "section": str(citation.get("section") or ""),
                    "chunk_id": str(citation.get("chunk_id") or ""),
                    "score": score_value,
                    "backend": backend,
                    "rerank_score": None,
                    "rank_before": None,
                    "rank_after": marker,
                    "content": self._spend_capture(text, MAX_CAPTURE_CHUNK),
                    "content_truncated": len(text) > MAX_CAPTURE_CHUNK,
                    "selection": selection,
                }
            )
        return chunks

    def _capture_tools(self, update: Mapping[str, Any]) -> None:
        debug = self._debug()
        attempt = len(debug["attempts"])
        retrieved = [
            item
            for item in (update.get("retrieved_context") or [])
            if isinstance(item, Mapping)
        ]
        tool_results = [
            item
            for item in (update.get("tool_results") or [])
            if isinstance(item, Mapping)
            and item.get("tool") == "search_vpn_knowledge_base"
        ]
        sources: List[Mapping[str, Any]] = retrieved
        if not sources:
            sources = [
                {
                    "query": (item.get("args") or {}).get("query", ""),
                    "content": item.get("result") or "",
                    "citations": item.get("citations") or [],
                    "retrieval": item.get("retrieval") or {},
                    "authorization": item.get("authorization") or {},
                }
                for item in tool_results
            ]
        if not sources:
            return
        run_ids: List[str] = []
        chunk_ids: List[str] = []
        for record in sources:
            retrieval = (
                dict(record.get("retrieval") or {})
                if isinstance(record.get("retrieval"), Mapping)
                else {}
            )
            citations = (
                list(record.get("citations") or [])
                if isinstance(record.get("citations"), Sequence)
                and not isinstance(record.get("citations"), (str, bytes))
                else []
            )
            query = str(record.get("query") or "").strip()
            backend = str(retrieval.get("backend") or "")
            run_id = f"ret-{len(debug['retrieval']['runs']) + 1}"
            chunks = self._parse_context_chunks(
                str(record.get("content") or ""), citations, backend=backend
            )
            chunk_ids.extend(
                chunk["chunk_id"] for chunk in chunks if chunk["chunk_id"]
            )
            run = {
                "id": run_id,
                "attempt": attempt,
                "query": _bounded_capture(query, 2000),
                "backend": backend,
                "latency_ms": retrieval.get("latency_ms"),
                "hit_count": retrieval.get("hit_count"),
                "candidate_count": retrieval.get("candidate_count"),
                "denied_count": retrieval.get("denied_count"),
                "top_score": retrieval.get("top_score"),
                "policy_version": retrieval.get("policy_version"),
                "fallback_used": retrieval.get("fallback_used"),
                "authorization": (
                    dict(record.get("authorization") or {})
                    if isinstance(record.get("authorization"), Mapping)
                    else {}
                ),
                "chunks": chunks,
                "chunks_truncated": len(chunks) >= MAX_CAPTURE_CHUNKS,
                "citations": [
                    {
                        "document_id": str(item.get("document_id") or ""),
                        "title": str(item.get("title") or ""),
                        "version": str(item.get("version") or ""),
                        "page": item.get("page"),
                        "section": str(item.get("section") or ""),
                        "chunk_id": str(item.get("chunk_id") or ""),
                        "score": item.get("score"),
                        "snippet": self._spend_capture(
                            item.get("snippet") or "", 1000
                        ),
                    }
                    for item in citations[:MAX_CITATION_RECORDS]
                    if isinstance(item, Mapping)
                ],
                "filtered": {
                    "candidate_count": retrieval.get("candidate_count"),
                    "denied_count": retrieval.get("denied_count"),
                    "note": (
                        "Per-chunk filtering identities and reasons are not "
                        "exposed by the retriever."
                    ),
                },
            }
            if len(debug["retrieval"]["runs"]) < MAX_CAPTURE_ATTEMPTS * 4:
                debug["retrieval"]["runs"].append(run)
            run_ids.append(run_id)
            if query and query not in debug["query"]["retrieval_queries"]:
                debug["query"]["retrieval_queries"].append(
                    _bounded_capture(query, 1000)
                )
            transformation = {
                "stage": "retrieval",
                "run_id": run_id,
                "query": _bounded_capture(query, 2000),
                "backend": backend,
                "rewritten_query": retrieval.get("rewritten_query"),
                "subqueries": retrieval.get("subqueries"),
            }
            iterative = retrieval.get("iterative")
            if isinstance(iterative, Mapping):
                transformation["iterative_queries"] = iterative.get("queries")
                transformation["stopping_reason"] = iterative.get(
                    "stopping_reason"
                )
            debug["query"]["transformations"].append(transformation)
            rerank = retrieval.get("rerank")
            if (
                isinstance(rerank, Mapping)
                and len(debug["reranking"]["records"]) < MAX_CAPTURE_ATTEMPTS * 4
            ):
                def _order_records(value: Any) -> List[Dict[str, Any]]:
                    if not isinstance(value, Sequence) or isinstance(
                        value, (str, bytes)
                    ):
                        return []
                    records: List[Dict[str, Any]] = []
                    for item in list(value)[:MAX_CITATION_RECORDS]:
                        if not isinstance(item, Mapping):
                            continue
                        records.append(
                            {
                                "chunk_id": str(item.get("chunk_id") or ""),
                                "document_id": str(
                                    item.get("document_id") or ""
                                ),
                                "title": str(item.get("title") or ""),
                                "page": item.get("page"),
                                "section": str(item.get("section") or ""),
                                "source": str(item.get("source") or ""),
                                "rank": item.get("rank"),
                                "score": item.get("score"),
                                "backend": str(item.get("backend") or ""),
                            }
                        )
                    return records

                debug["reranking"]["records"].append(
                    {
                        "id": (
                            "rerank-"
                            f"{len(debug['reranking']['records']) + 1}"
                        ),
                        "run_id": run_id,
                        "strategy": _safe_label(rerank.get("strategy"), 60),
                        "reranker": _safe_label(rerank.get("reranker"), 60),
                        "model": _safe_label(
                            rerank.get("model") or rerank.get("model_name"), 100
                        ),
                        "retrieval_top_k": rerank.get("retrieval_top_k"),
                        "rerank_top_n": rerank.get("rerank_top_n"),
                        "candidate_count": rerank.get("candidate_count"),
                        "output_count": rerank.get("output_count"),
                        "reordered": bool(rerank.get("reordered")),
                        "fallback_used": bool(rerank.get("fallback_used")),
                        "fallback_reason": str(
                            rerank.get("fallback_reason") or ""
                        )[:200],
                        "fallback_reranker": str(
                            rerank.get("fallback_reranker") or ""
                        )[:60],
                        "proxy": bool(rerank.get("proxy")),
                        "latency_ms": rerank.get("latency_ms"),
                        "before": _order_records(rerank.get("before")),
                        "after": _order_records(rerank.get("after")),
                    }
                )

        combined = "\n\n".join(str(item.get("content") or "") for item in sources)
        if len(debug["context"]["runs"]) < MAX_CAPTURE_ATTEMPTS * 2:
            debug["context"]["runs"].append(
                {
                    "id": f"ctx-{len(debug['context']['runs']) + 1}",
                    "attempt": attempt,
                    "retrieval_run_ids": run_ids,
                    "combined": self._spend_capture(combined, 20000),
                    "chars": len(combined),
                    "input_tokens": None,
                    "llm_call_id": None,
                    "context_window": "Not captured",
                    "truncation": "Not captured",
                    "deduplication": "Not captured",
                }
            )
        latest_run = debug["retrieval"]["runs"][-1] if debug["retrieval"]["runs"] else {}
        self.record_stage(
            "retrieval_decision",
            output_summary=(
                f"Knowledge-base retrieval executed for query "
                f"\u201c{str(latest_run.get('query') or '')[:180]}\u201d "
                f"(backend={latest_run.get('backend') or 'not reported'}, "
                f"hits={latest_run.get('hit_count')}, "
                f"candidates={latest_run.get('candidate_count')}, "
                f"denied={latest_run.get('denied_count')})."
            ),
            metadata={
                "run_id": latest_run.get("id"),
                "attempt": attempt,
                "backend": latest_run.get("backend"),
                "hit_count": latest_run.get("hit_count"),
                "candidate_count": latest_run.get("candidate_count"),
                "denied_count": latest_run.get("denied_count"),
                "top_score": latest_run.get("top_score"),
                "policy_version": latest_run.get("policy_version"),
                "fallback_used": latest_run.get("fallback_used"),
            },
        )
        transformations = [
            item
            for item in debug["query"]["transformations"]
            if item.get("rewritten_query")
            or item.get("subqueries")
            or item.get("iterative_queries")
        ]
        if transformations:
            latest_transform = transformations[-1]
            self.record_stage(
                "query_transform",
                output_summary=(
                    "Retriever applied query transformation: "
                    + (
                        f"rewritten={str(latest_transform.get('rewritten_query'))[:200]}; "
                        if latest_transform.get("rewritten_query")
                        else ""
                    )
                    + (
                        "subqueries="
                        + ", ".join(
                            str(item)[:100]
                            for item in (latest_transform.get("subqueries") or [])[:6]
                        )
                        if latest_transform.get("subqueries")
                        else ""
                    )
                ).strip(),
                metadata={
                    "backend": latest_transform.get("backend"),
                    "rewritten_query_available": bool(
                        latest_transform.get("rewritten_query")
                    ),
                    "subquery_count": len(
                        latest_transform.get("subqueries") or []
                    ),
                    "iterative_queries_available": bool(
                        latest_transform.get("iterative_queries")
                    ),
                },
            )
        self.record_stage(
            "context_assembly",
            status="success",
            output_summary=(
                f"Assembled {len(sources)} tool/retrieval source record(s) into "
                f"{len(combined)} characters of context for the executor; "
                "provider context-window/truncation details were not reported."
            ),
            metadata={
                "attempt": attempt,
                "retrieval_run_ids": run_ids,
                "chunk_count": len(chunk_ids),
                "chars": len(combined),
                "deduplication": "Not reported by the runtime",
                "truncation": "Not reported by the runtime",
            },
        )
        if self._awaiting_correction_retrieval and debug["corrections"]:
            correction = debug["corrections"][-1]
            correction["retrieval_repeated"] = True
            correction["new_chunk_ids"].extend(chunk_ids)
            self._pending_new_chunk_ids.extend(chunk_ids)

    @staticmethod
    def _evaluation_record(evaluation: Mapping[str, Any]) -> Dict[str, Any]:
        dimensions = evaluation.get("dimensions")
        failed = evaluation.get("failed_criteria")
        return {
            "score": _safe_int(evaluation.get("score")),
            "passed": bool(evaluation.get("passed")),
            "threshold": evaluation.get("threshold"),
            "verification_status": _safe_label(
                evaluation.get("verification_status") or "", 40
            ),
            "judge_passed": evaluation.get("judge_passed"),
            "judge_fallback": bool(evaluation.get("judge_fallback")),
            "needs_replan": bool(evaluation.get("needs_replan")),
            "issues": [
                _bounded_capture(item, 800)
                for item in (evaluation.get("issues") or [])[:20]
            ],
            "feedback": _bounded_capture(
                evaluation.get("feedback") or "", 4000
            ),
            "evaluation_reason": _bounded_capture(
                evaluation.get("evaluation_reason") or "", 2000
            ),
            "suggested_correction": _bounded_capture(
                evaluation.get("suggested_correction") or "", 2000
            ),
            "dimensions": (
                {
                    str(key): value
                    for key, value in dimensions.items()
                    if isinstance(value, (int, float))
                }
                if isinstance(dimensions, Mapping)
                else {}
            ),
            "failed_criteria": [
                {
                    "criterion": _bounded_capture(
                        item.get("criterion") or "", 300
                    ),
                    "reason": _bounded_capture(item.get("reason") or "", 800),
                }
                for item in (failed if isinstance(failed, list) else [])[:12]
                if isinstance(item, Mapping)
            ],
            "strengths": [
                _bounded_capture(item, 500)
                for item in (evaluation.get("strengths") or [])[:10]
            ],
            "scoring_uncertainty": _bounded_capture(
                evaluation.get("scoring_uncertainty") or "", 1000
            ),
        }

    def _capture_evaluation(self, update: Mapping[str, Any]) -> None:
        evaluation = update.get("evaluation")
        if not isinstance(evaluation, Mapping):
            return
        debug = self._debug()
        index = len(debug["attempts"])
        if index >= MAX_CAPTURE_ATTEMPTS:
            return
        record = self._evaluation_record(evaluation)
        previous_correction = (
            debug["corrections"][-1] if debug["corrections"] else None
        )
        retrieval_repeated = bool(
            previous_correction
            and previous_correction.get("retrieval_repeated")
            and previous_correction.get("after_attempt_index") == index - 1
        )
        attempt = {
            "index": index,
            "label": f"Attempt {index + 1}",
            "status": "accepted" if record["passed"] else "rejected",
            "response_evaluated": self._pending_draft,
            "model": self._pending_draft_meta.get("model") or "",
            "model_id": self._pending_draft_meta.get("model_id") or "",
            "dimensions": self._pending_draft_meta.get("dimensions"),
            "executor_error": self._pending_draft_meta.get("error") or "",
            "evaluation": record,
            "best_response": _bounded_capture(
                update.get("best_response") or "", 12000
            ),
            "best_score": update.get("best_score"),
            "retrieval_run_ids": [
                run["id"]
                for run in debug["retrieval"]["runs"]
                if run.get("attempt") == index
            ],
            "new_chunk_ids": list(self._pending_new_chunk_ids),
            "retrieval_repeated": retrieval_repeated,
            "retry_triggered": False,
            "correction_summary": None,
            "next_response": "",
        }
        debug["attempts"].append(attempt)
        if previous_correction is not None:
            previous_correction["next_evaluation_index"] = index
        self._pending_new_chunk_ids = []
        self._awaiting_correction_retrieval = False

    def _capture_correction(self, update: Mapping[str, Any]) -> None:
        debug = self._debug()
        feedback = update.get("evaluation_feedback")
        if isinstance(feedback, Sequence) and not isinstance(feedback, (str, bytes)):
            feedback_text = "\n".join(str(item) for item in feedback)
        else:
            feedback_text = str(feedback or "")
        previous = debug["attempts"][-1] if debug["attempts"] else None
        record = {
            "attempt": int(update.get("correction_attempts") or 0),
            "after_attempt_index": (len(debug["attempts"]) - 1) if previous else None,
            "target": _safe_label(update.get("correction_target") or "", 40),
            "feedback": self._spend_capture(feedback_text, 8000),
            "instructions": self._spend_capture(
                update.get("correction_instructions") or "", 12000
            ),
            "previous_response": (
                previous.get("response_evaluated") if previous else ""
            ),
            "previous_score": (
                previous.get("evaluation", {}).get("score") if previous else None
            ),
            "previous_issues": (
                list(previous.get("evaluation", {}).get("issues") or [])
                if previous
                else []
            ),
            "next_response": "",
            "retrieval_repeated": False,
            "new_chunk_ids": [],
            "execution_status": _safe_label(
                update.get("execution_status") or "", 40
            ),
        }
        if len(debug["corrections"]) < MAX_CAPTURE_ATTEMPTS:
            debug["corrections"].append(record)
        if previous is not None:
            previous["retry_triggered"] = True
            previous["correction_summary"] = {
                "attempt": record["attempt"],
                "target": record["target"],
            }
        self._pending_correction = record
        self._awaiting_correction_retrieval = True
        self._pending_new_chunk_ids = []

    def _capture_finalize(self, update: Mapping[str, Any]) -> None:
        final = self._debug()["final"]
        final["response"] = self._spend_capture(
            update.get("final_response") or "", 12000
        )
        final["execution_status"] = _safe_label(
            update.get("execution_status") or "", 40
        )

    def _capture_routing(self, node: str, update: Mapping[str, Any]) -> None:
        """Record routing facts explicitly present in node updates or spans."""

        if node == "planner":
            plan = self._debug()["query"].get("plan") or {}
            tasks = plan.get("tasks") if isinstance(plan, Mapping) else []
            hints = sorted(
                {
                    str(task.get("tool_hint") or "").strip()
                    for task in (tasks or [])
                    if isinstance(task, Mapping)
                    and str(task.get("tool_hint") or "").strip()
                }
            )
            summary = str(plan.get("summary") or "").strip()
            self.record_routing_decision(
                source="planner_llm_structured_output",
                decision="plan_created",
                selected=hints,
                reason=summary,
                reason_available=bool(summary),
                metadata={
                    "requires_tools": plan.get("requires_tools"),
                    "plan_status": plan.get("status"),
                    "task_count": len(tasks or []),
                    "tool_hints": hints,
                    "graph_edge": "planner->executor",
                },
            )
            self.record_stage(
                "routing_decision",
                output_summary=(
                    f"Planner selected requires_tools={plan.get('requires_tools')} "
                    f"with {len(tasks or [])} task(s)"
                    + (f"; tool hints: {', '.join(hints)}" if hints else "")
                    + "; next node: executor."
                ),
                metadata={
                    "source": "planner_llm_structured_output",
                    "requires_tools": plan.get("requires_tools"),
                    "tool_hints": hints,
                    "task_count": len(tasks or []),
                    "reason_available": bool(summary),
                },
            )
            return
        if node == "executor":
            ai_tool_calls: List[Dict[str, Any]] = []
            messages = update.get("messages")
            if isinstance(messages, Sequence) and not isinstance(
                messages, (str, bytes)
            ):
                for message in reversed(list(messages)):
                    role = str(getattr(message, "type", "") or "")
                    if role in {"ai", "assistant"}:
                        ai_tool_calls = _tool_call_records(
                            getattr(message, "tool_calls", None)
                        )
                        break
            names = sorted(
                {
                    str(call.get("name") or "")
                    for call in ai_tool_calls
                    if call.get("name")
                }
            )
            status = _safe_label(update.get("execution_status") or "", 40)
            if names:
                self.record_routing_decision(
                    source="executor_llm_tool_call",
                    decision="tools_requested",
                    selected=names,
                    reason="",
                    reason_available=False,
                    metadata={
                        "execution_status": status,
                        "tool_call_count": len(ai_tool_calls),
                        "graph_edge": "executor->approval_or_tools_or_evaluator",
                    },
                )
            elif status:
                self.record_routing_decision(
                    source="executor_llm_response",
                    decision="respond_to_user",
                    selected=[],
                    reason="",
                    reason_available=False,
                    metadata={
                        "execution_status": status,
                        "graph_edge": "executor->evaluator",
                    },
                )
            return
        if node == "tools":
            records = update.get("tool_results")
            if not isinstance(records, Sequence) or isinstance(
                records, (str, bytes)
            ):
                return
            for record in list(records)[:25]:
                if not isinstance(record, Mapping):
                    continue
                tool_name = _safe_label(record.get("tool") or "tool", 80)
                retrieval = record.get("retrieval")
                facts = self._tool_facts(record)
                blocked = bool(record.get("blocked"))
                success = bool(record.get("success")) and not blocked
                self.record_routing_decision(
                    source="model_tool_call",
                    decision="tool_executed",
                    selected=[tool_name],
                    reason="",
                    reason_available=False,
                    metadata={
                        "outcome": (
                            "blocked"
                            if blocked
                            else ("success" if success else "failed")
                        ),
                        "duration_ms": record.get("duration_ms"),
                        "arg_keys": facts.get("arg_keys"),
                        "attempts": facts.get("attempts"),
                        "error_category": _safe_label(
                            record.get("error_category") or "", 60
                        ),
                        "graph_edge": "executor->approval->tools->executor",
                    },
                )
                if isinstance(retrieval, Mapping) or tool_name == (
                    "search_vpn_knowledge_base"
                ):
                    retrieval_map = (
                        dict(retrieval) if isinstance(retrieval, Mapping) else {}
                    )
                    hit_count = retrieval_map.get("hit_count")
                    self.record_routing_decision(
                        source="retrieval_tool_metadata",
                        decision="retrieval_executed",
                        selected=[tool_name],
                        reason="",
                        reason_available=False,
                        metadata={
                            "backend": retrieval_map.get("backend"),
                            "k": retrieval_map.get("k"),
                            "hit_count": hit_count,
                            "zero_hit": retrieval_map.get("zero_hit"),
                            "top_score": retrieval_map.get("top_score"),
                            "candidate_count": retrieval_map.get("candidate_count"),
                            "denied_count": retrieval_map.get("denied_count"),
                            "policy_version": retrieval_map.get("policy_version"),
                        },
                    )
            return
        if node == "evaluator":
            evaluation = update.get("evaluation")
            if not isinstance(evaluation, Mapping):
                return
            passed = bool(evaluation.get("passed"))
            reason = _bounded_capture(
                evaluation.get("evaluation_reason")
                or evaluation.get("feedback")
                or "",
                1000,
            )
            self.record_routing_decision(
                source="evaluator_llm_and_rules",
                decision="evaluation_passed" if passed else "evaluation_failed",
                selected=[],
                reason=reason,
                reason_available=bool(reason),
                metadata={
                    "score": evaluation.get("score"),
                    "passed": passed,
                    "verification_status": evaluation.get("verification_status"),
                    "needs_replan": bool(evaluation.get("needs_replan")),
                    "judge_fallback": bool(evaluation.get("judge_fallback")),
                    "graph_edge": (
                        "evaluator->finalize"
                        if passed
                        else "evaluator->correction"
                    ),
                },
            )
            return
        if node == "correction":
            target = _safe_label(update.get("correction_target") or "", 40)
            self.record_routing_decision(
                source="langgraph_conditional_edge",
                decision="correction_retry",
                selected=[target] if target else [],
                reason="",
                reason_available=False,
                metadata={
                    "correction_attempt": update.get("correction_attempts"),
                    "target": target,
                    "graph_edge": f"correction->{target or 'executor'}",
                },
            )
            return
        if node == "finalize":
            self.record_routing_decision(
                source="langgraph_edge",
                decision="finalize",
                selected=["finalize"],
                reason="",
                reason_available=False,
                metadata={
                    "execution_status": update.get("execution_status"),
                    "graph_edge": "finalize->end",
                },
            )

    def _capture_node_update(
        self,
        node: str,
        update: Mapping[str, Any],
    ) -> None:
        if node == "planner":
            self._capture_plan(update)
        elif node == "executor":
            self._capture_executor(update)
        elif node == "tools":
            self._capture_tools(update)
        elif node == "evaluator":
            self._capture_evaluation(update)
        elif node == "correction":
            self._capture_correction(update)
        elif node == "finalize":
            self._capture_finalize(update)
        self._capture_routing(node, update)
        if node == "evaluator" and isinstance(update.get("evaluation"), Mapping):
            evaluation = update["evaluation"]
            self.record_stage(
                "evaluation",
                status=(
                    "success" if evaluation.get("passed") else "failed"
                ),
                output_summary=(
                    f"Evaluator score={evaluation.get('score')} "
                    f"passed={bool(evaluation.get('passed'))} "
                    f"verification={evaluation.get('verification_status') or 'unknown'}."
                ),
                metadata={
                    "score": evaluation.get("score"),
                    "passed": bool(evaluation.get("passed")),
                    "verification_status": evaluation.get("verification_status"),
                    "needs_replan": bool(evaluation.get("needs_replan")),
                    "judge_fallback": bool(evaluation.get("judge_fallback")),
                },
            )
        elif node == "correction":
            target = _safe_label(update.get("correction_target") or "", 40)
            self.record_stage(
                "correction_retry",
                output_summary=(
                    f"Correction attempt {update.get('correction_attempts')} "
                    f"routed to {target or 'executor'}."
                ),
                metadata={
                    "attempt": update.get("correction_attempts"),
                    "target": target,
                    "execution_status": update.get("execution_status"),
                },
                retries=max(0, int(update.get("correction_attempts") or 1) - 1),
            )
        elif node == "finalize":
            self.record_stage(
                "response_generation",
                output_summary=(
                    f"Finalized response ({len(str(update.get('final_response') or ''))} "
                    f"chars, execution_status={update.get('execution_status') or 'unknown'})."
                ),
                metadata={"execution_status": update.get("execution_status")},
            )

    # -- callback entry points --------------------------------------------
    def on_node_start(self, node: str, run_id: Any) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                node_name = _safe_label(node, 80)
                if not node_name:
                    return
                self._callback_nodes.add(node_name)
                span = self._span("node", node_name, source="callback")
                if span is not None:
                    span["attributes"]["route_from"] = self._last_node or "start"
                    self._spans_by_run[str(run_id)] = span["id"]
                self._last_node = node_name
        except Exception:
            pass

    def on_node_end(self, run_id: Any, *, error_type: Optional[str] = None) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                span_id = self._spans_by_run.pop(str(run_id), None)
                if not span_id:
                    return
                span = self._find_span(span_id)
                if span is None:
                    return
                self._complete_span(
                    span,
                    status="failed" if error_type else "success",
                    error_type=error_type,
                )
        except Exception:
            pass

    def on_llm_start(
        self,
        run_id: Any,
        model: str = "",
        *,
        prompt_count: int = 0,
        prompt_chars: int = 0,
        roles: Optional[Sequence[Any]] = None,
        tool_count: Optional[int] = None,
        messages: Optional[Sequence[Any]] = None,
        prompts: Optional[Sequence[Any]] = None,
        parameters: Optional[Mapping[str, Any]] = None,
        provider: str = "",
        node: str = "",
    ) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                span = self._span(
                    "llm", model or "llm-call", source="callback"
                )
                if span is None:
                    return
                attributes = span["attributes"]
                if model:
                    attributes["model"] = _safe_label(model, 80)
                if prompt_count:
                    attributes["prompt_count"] = _safe_int(prompt_count)
                if prompt_chars:
                    attributes["prompt_chars"] = _safe_int(prompt_chars)
                if roles:
                    attributes["roles"] = [
                        _safe_label(role, 20)
                        for role in list(roles)[:12]
                        if str(role or "").strip()
                    ]
                if tool_count is not None:
                    attributes["tool_count"] = _safe_int(tool_count)
                self._spans_by_run[str(run_id)] = span["id"]
                self._stage_by_run[str(run_id)] = self.begin_stage(
                    "llm_invocation",
                    label=f"LLM invocation: {model or provider or 'model'}",
                    input_summary=(
                        f"{prompt_count} message(s), {prompt_chars} prompt "
                        f"character(s), node={_safe_label(node, 60) or 'unknown'}"
                    ),
                    metadata={
                        "model": _safe_label(model, 100),
                        "provider": _safe_label(provider, 60),
                        "node": _safe_label(node, 60),
                        "prompt_count": _safe_int(prompt_count),
                        "prompt_chars": _safe_int(prompt_chars),
                        "tool_count": (
                            _safe_int(tool_count)
                            if tool_count is not None
                            else None
                        ),
                    },
                )
                self.record_stage(
                    "prompt_construction",
                    output_summary=(
                        f"Provider request assembled with {prompt_count} "
                        f"message(s) and {prompt_chars} character(s)"
                        + (
                            f"; {tool_count} tool definition(s) declared"
                            if tool_count is not None
                            else ""
                        )
                        + "."
                    ),
                    metadata={
                        "model": _safe_label(model, 100),
                        "provider": _safe_label(provider, 60),
                        "node": _safe_label(node, 60),
                        "prompt_count": _safe_int(prompt_count),
                        "prompt_chars": _safe_int(prompt_chars),
                        "roles": [
                            _safe_label(role, 20)
                            for role in list(roles or [])[:12]
                            if str(role or "").strip()
                        ],
                        "tool_count": tool_count,
                        "section_split_tokens": "Not reported per section",
                    },
                )

                calls = self._debug()["llm"]["calls"]
                if len(calls) < MAX_CAPTURE_LLM_CALLS:
                    calls.append(
                        {
                            "id": f"llm_{uuid.uuid4().hex[:10]}",
                            "node": _safe_label(node, 60) or "Not captured",
                            "attempt": len(self._debug()["attempts"]),
                            "model": _safe_label(model, 100),
                            "provider": _safe_label(provider, 60)
                            or "Not captured",
                            "messages": self._capture_messages(
                                messages, prompts
                            ),
                            "parameters": self._capture_parameters(parameters),
                            "response": "",
                            "tool_calls": [],
                            "generation_count": 0,
                            "usage": {
                                "input_tokens": 0,
                                "output_tokens": 0,
                                "total_tokens": 0,
                            },
                            "latency_ms": None,
                            "status": "running",
                            "error_type": None,
                        }
                    )
                    self._llm_calls_by_run[str(run_id)] = len(calls) - 1
        except Exception:
            pass

    def on_llm_end(
        self,
        run_id: Any,
        tokens: Mapping[str, Any],
        *,
        response: Any = None,
    ) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                span_id = self._spans_by_run.pop(str(run_id), None)
                span = self._find_span(span_id) if span_id else None
                if span is not None:
                    self._complete_span(span, status="success")
                parsed = _tokens_from_mapping(tokens)
                llm_stage_id = self._stage_by_run.pop(str(run_id), "")
                if llm_stage_id:
                    self.end_stage(
                        llm_stage_id,
                        status="success",
                        output_summary=(
                            f"LLM call completed: input={parsed['input_tokens']} "
                            f"tokens, output={parsed['output_tokens']} tokens, "
                            f"total={parsed['total_tokens']} tokens."
                        ),
                        metadata={
                            "usage": parsed,
                            "usage_reported": any(parsed.values()),
                            "latency_ms": (
                                span.get("duration_ms") if span else None
                            ),
                        },
                    )
                for key in ("input_tokens", "output_tokens", "total_tokens"):
                    self._callback_tokens[key] += parsed[key]
                call_index = self._llm_calls_by_run.pop(str(run_id), None)
                if call_index is None:
                    return
                calls = self._debug()["llm"]["calls"]
                if call_index >= len(calls):
                    return
                call = calls[call_index]
                call["status"] = "success"
                call["usage"] = parsed
                if span is not None:
                    call["latency_ms"] = span["duration_ms"]
                text = ""
                tool_calls: List[Dict[str, Any]] = []
                generation_count = 0
                generations = getattr(response, "generations", None)
                if (
                    isinstance(generations, Sequence)
                    and not isinstance(generations, (str, bytes))
                    and generations
                ):
                    generation_count = len(generations)
                    first = generations[0]
                    if isinstance(first, Sequence) and first:
                        item = first[0]
                        message = getattr(item, "message", None)
                        if message is not None:
                            text = _message_text(
                                getattr(message, "content", "")
                            )
                            tool_calls = _tool_call_records(
                                getattr(message, "tool_calls", None)
                            )
                        else:
                            text = str(getattr(item, "text", "") or "")
                call["response"] = self._spend_capture(text, 12000)
                call["tool_calls"] = tool_calls
                call["generation_count"] = generation_count
                if call.get("node") == "executor":
                    self._pending_draft_meta["model"] = call.get("model") or ""
                    self._pending_draft_meta["provider"] = (
                        call.get("provider") or ""
                    )
                if call.get("node") in {"executor", "Not captured"}:
                    for context_run in self._debug()["context"]["runs"]:
                        if (
                            context_run.get("attempt") == call.get("attempt")
                            and context_run.get("input_tokens") is None
                        ):
                            context_run["input_tokens"] = parsed["input_tokens"]
                            context_run["llm_call_id"] = call["id"]
                            break
        except Exception:
            pass

    def on_llm_error(self, run_id: Any, error: Any) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                span_id = self._spans_by_run.pop(str(run_id), None)
                if span_id:
                    span = self._find_span(span_id)
                    if span is not None:
                        self._complete_span(
                            span, status="failed", error_type=self._error_name(error)
                        )
                llm_stage_id = self._stage_by_run.pop(str(run_id), "")
                if llm_stage_id:
                    self.end_stage(
                        llm_stage_id,
                        status="failed",
                        output_summary="LLM invocation failed before completion.",
                        errors=[self._error_name(error)],
                    )
                call_index = self._llm_calls_by_run.pop(str(run_id), None)
                if call_index is not None:
                    calls = self._debug()["llm"]["calls"]
                    if call_index < len(calls):
                        calls[call_index]["status"] = "failed"
                        calls[call_index]["error_type"] = self._error_name(error)
        except Exception:
            pass

    def on_tool_start(self, run_id: Any, tool: str) -> None:
        try:
            with self._record.lock:
                if self._finished or self._canonical_tools:
                    return
                span = self._span("tool", tool or "tool", source="callback")
                if span is not None:
                    self._spans_by_run[str(run_id)] = span["id"]
        except Exception:
            pass

    def on_tool_end(
        self, run_id: Any, *, status: str = "success", error_type: Optional[str] = None
    ) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                span_id = self._spans_by_run.pop(str(run_id), None)
                if not span_id:
                    return
                span = self._find_span(span_id)
                if span is not None:
                    span["attributes"]["success"] = status == "success"
                    span["attributes"]["blocked"] = status == "blocked"
                    if error_type:
                        span["attributes"]["error_category"] = _safe_label(
                            error_type, 60
                        )
                    self._complete_span(
                        span, status=status, error_type=error_type
                    )
        except Exception:
            pass

    # -- streamed node updates --------------------------------------------
    def _state_changes(self, update: Mapping[str, Any]) -> Dict[str, Any]:
        """Describe changed state keys without storing their values."""

        changes: Dict[str, Any] = {}
        for key, value in list(update.items())[:MAX_STATE_KEYS]:
            name = _safe_label(key, 60)
            if not name:
                continue
            shape = _value_shape(value)
            if name not in self._seen_state_keys:
                change = "added"
                self._seen_state_keys.add(name)
            elif shape["kind"] == "none" or (
                shape["kind"] in {"list", "dict"} and shape["size"] == 0
            ):
                change = "cleared"
            else:
                change = "updated"
            changes[name] = {"change": change, **shape}
        return changes

    @staticmethod
    def _tool_facts(record: Mapping[str, Any]) -> Dict[str, Any]:
        """Allowlisted tool/retrieval metadata; never text or argument values."""

        facts: Dict[str, Any] = {}
        args = record.get("args")
        if isinstance(args, Mapping):
            facts["arg_keys"] = sorted(
                str(key)[:60] for key in list(args)[:20]
            )
        result = record.get("result")
        if isinstance(result, str):
            facts["result_chars"] = len(result)
        attempts = record.get("attempts")
        if isinstance(attempts, int):
            facts["attempts"] = attempts
        retrieval = record.get("retrieval")
        if isinstance(retrieval, Mapping):
            for key in (
                "backend",
                "k",
                "hit_count",
                "zero_hit",
                "top_score",
                "policy_version",
                "authorized_hit_count",
                "candidate_count",
                "denied_count",
                "fallback_used",
                "primary_error_category",
            ):
                value = retrieval.get(key)
                if isinstance(value, (str, int, float, bool)) and str(value) != "":
                    facts[key] = value
        authorization = record.get("authorization")
        if isinstance(authorization, Mapping):
            for key in (
                "policy_version",
                "authorized_hit_count",
                "denied_count",
            ):
                value = authorization.get(key)
                if isinstance(value, (str, int)) and str(value) != "":
                    facts[key] = value
        citations = record.get("citations")
        if isinstance(citations, Sequence) and not isinstance(
            citations, (str, bytes)
        ):
            facts["citation_count"] = len(citations)
            facts["citations"] = [
                {
                    key: item.get(key)
                    for key in (
                        "document_id",
                        "title",
                        "page",
                        "section",
                        "chunk_id",
                        "score",
                    )
                    if isinstance(item.get(key), (str, int, float))
                    and str(item.get(key)) != ""
                }
                for item in list(citations)[:MAX_CITATION_RECORDS]
                if isinstance(item, Mapping)
            ]
        return facts

    def record_node_update(self, node: str, update: Mapping[str, Any]) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                node_name = _safe_label(node, 80)
                if not node_name or node_name == "__interrupt__":
                    return
                state_changes = (
                    self._state_changes(update)
                    if isinstance(update, Mapping)
                    else {}
                )
                if node_name == "tools":
                    records = update.get("tool_results") if isinstance(update, Mapping) else None
                    if isinstance(records, Sequence) and not isinstance(
                        records, (str, bytes)
                    ) and records:
                        self._canonical_tools = True
                        # Canonical knowledge-graph tool records replace any
                        # callback fallback spans so tools are never double-counted.
                        self._record.data["spans"] = [
                            span
                            for span in self._record.data["spans"]
                            if not (
                                span["kind"] == "tool"
                                and span["source"] == "callback"
                            )
                        ]
                        for record in list(records)[:25]:
                            if not isinstance(record, Mapping):
                                continue
                            tool_name = _safe_label(
                                record.get("tool") or "tool", 100
                            )
                            blocked = bool(record.get("blocked"))
                            success = bool(record.get("success")) and not blocked
                            status = (
                                "blocked"
                                if blocked
                                else ("success" if success else "failed")
                            )
                            error_category = _safe_label(
                                record.get("error_category") or "", 60
                            )
                            span = self._span(
                                "tool", tool_name, source="node_update"
                            )
                            if span is None:
                                continue
                            span["attributes"] = {
                                "success": status == "success",
                                "blocked": blocked,
                                **self._tool_facts(record),
                            }
                            if error_category:
                                span["attributes"]["error_category"] = error_category
                            self._complete_span(
                                span,
                                status=status,
                                duration_ms=_safe_float(record.get("duration_ms")),
                            )
                            result = record.get("result")
                            output_text = (
                                result
                                if isinstance(result, str)
                                else (
                                    json.dumps(result, default=str)
                                    if result is not None
                                    else ""
                                )
                            )
                            attempts_value = record.get("attempts")
                            attempts = (
                                max(0, int(attempts_value))
                                if isinstance(attempts_value, int)
                                else 0
                            )
                            tool_entry = {
                                "id": f"tool_{uuid.uuid4().hex[:10]}",
                                "name": tool_name,
                                "description": self._tool_descriptions.get(
                                    tool_name, ""
                                ),
                                "status": status,
                                "success": status == "success",
                                "blocked": blocked,
                                "started_at": span.get("started_at"),
                                "ended_at": span.get("ended_at"),
                                "duration_ms": span.get("duration_ms"),
                                "args": _sanitize_tool_args(record.get("args")),
                                "args_redacted": any(
                                    isinstance(value, str) and value == REDACTED
                                    for value in _sanitize_tool_args(
                                        record.get("args")
                                    ).values()
                                ),
                                "output": _bounded_capture(output_text, 1200),
                                "output_chars": len(output_text),
                                "output_truncated": len(output_text) > 1200,
                                "errors": (
                                    [error_category] if error_category else []
                                ),
                                "error_category": error_category or None,
                                "attempts": attempts,
                                "retries": max(0, attempts - 1) if attempts else 0,
                                "retrieval": copy.deepcopy(
                                    record.get("retrieval")
                                    if isinstance(
                                        record.get("retrieval"), Mapping
                                    )
                                    else {}
                                ),
                                "citations": copy.deepcopy(
                                    self._tool_facts(record).get("citations") or []
                                ),
                                "source": "graph_tools_node_update",
                            }
                            self._record.data.setdefault("tools", []).append(
                                tool_entry
                            )
                            self.record_stage(
                                "tool_call",
                                status=(
                                    "failed" if status == "failed" else "success"
                                ),
                                label=f"Tool call: {tool_name}",
                                input_summary=(
                                    "Argument keys: "
                                    + (
                                        ", ".join(
                                            sorted(
                                                str(key)
                                                for key in (
                                                    record.get("args") or {}
                                                ).keys()
                                            )[:12]
                                        )
                                        if isinstance(record.get("args"), Mapping)
                                        else "not reported"
                                    )
                                ),
                                output_summary=(
                                    f"{tool_name} {status} in "
                                    f"{span.get('duration_ms')} ms; "
                                    f"output_chars={len(output_text)}"
                                    + (
                                        f"; error={error_category}"
                                        if error_category
                                        else ""
                                    )
                                ),
                                metadata={
                                    "tool": tool_name,
                                    "attempts": attempts,
                                    "citation_count": len(
                                        tool_entry.get("citations") or []
                                    ),
                                    "retrieval": tool_entry.get("retrieval"),
                                },
                                errors=[error_category] if error_category else None,
                                retries=max(0, attempts - 1) if attempts else 0,
                                duration_ms=_safe_float(record.get("duration_ms")),
                            )
                if node_name not in self._callback_nodes:
                    span = self._span("node", node_name, source="node_update")
                    if span is not None:
                        span["attributes"]["route_from"] = (
                            self._last_node or "start"
                        )
                        if state_changes:
                            span["attributes"]["state_changes"] = state_changes
                        self._complete_span(span, status="success", duration_ms=0.0)
                self._capture_node_update(node_name, update)
                changed_keys = sorted(str(key) for key in state_changes.keys())
                node_route = self._last_node or "start"
                self.record_stage(
                    "graph_node",
                    label=f"LangGraph node: {node_name}",
                    output_summary=(
                        f"Executed node {node_name} (from {node_route}); "
                        "state keys touched: "
                        + (", ".join(changed_keys) if changed_keys else "none")
                    ),
                    metadata={
                        "node": node_name,
                        "route_from": node_route,
                        "state_changes": state_changes,
                    },
                )
                self._last_node = node_name
        except Exception:
            pass

    # -- completion -------------------------------------------------------
    def _apply_assistant_facts(self, assistant: Mapping[str, Any]) -> None:
        data = self._record.data
        for key in ("verification", "execution_status"):
            value = assistant.get(key)
            if isinstance(value, str) and value.strip():
                data[key] = _safe_label(value, 40)
        for key in ("score", "best_score", "threshold", "correction_attempts"):
            value = assistant.get(key)
            if value is not None:
                try:
                    data[key] = int(value)
                except (TypeError, ValueError):
                    pass
        citations = assistant.get("citations")
        if isinstance(citations, Sequence) and not isinstance(
            citations, (str, bytes)
        ):
            data["citations"] = len(citations)
        if assistant.get("approvals"):
            data["approval_required"] = True

    def finish(
        self,
        status: str = "success",
        *,
        assistant: Optional[Mapping[str, Any]] = None,
        usage: Optional[Mapping[str, Any]] = None,
        error_type: Optional[str] = None,
        approval_required: bool = False,
    ) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                self._finished = True
                data = self._record.data
                data["status"] = _safe_label(status, 32) or "success"
                data["duration_ms"] = round(
                    (time.perf_counter() - self._started) * 1000, 2
                )
                data["finished_at"] = _now_iso()
                if error_type:
                    data["error_type"] = _safe_label(error_type, 80)
                if assistant:
                    self._apply_assistant_facts(assistant)
                if approval_required:
                    data["approval_required"] = True
                tokens = _tokens_from_mapping(usage)
                if not any(tokens.values()) and any(self._callback_tokens.values()):
                    tokens = dict(self._callback_tokens)
                data["token_totals"] = tokens
                # Close any span still running when the turn ended.
                close_status = (
                    "failed"
                    if data["status"] in {"failed", "error", "busy"}
                    else (
                        "cancelled"
                        if data["status"] in {"cancelled", "aborted"}
                        else "success"
                    )
                )
                now = time.perf_counter()
                for span in data["spans"]:
                    if span["status"] != "running":
                        continue
                    started = self._span_starts.pop(span["id"], None)
                    span["status"] = close_status
                    span["ended_at"] = _now_iso()
                    if started is not None:
                        span["duration_ms"] = round((now - started) * 1000, 2)
                    if data.get("error_type"):
                        span["error_type"] = data["error_type"]
                for stage in data.get("stages") or []:
                    if stage.get("status") != "running":
                        continue
                    started = self._stage_starts.pop(stage.get("id", ""), None)
                    stage["status"] = close_status
                    stage["ended_at"] = _now_iso()
                    if started is not None:
                        stage["duration_ms"] = round((now - started) * 1000, 2)
                    if data.get("error_type") and not stage.get("errors"):
                        stage["errors"] = [str(data["error_type"])[:300]]
                self._refresh_counts()
                debug = data.get("debug") or {}
                final = debug.get("final") or {}
                if assistant:
                    if not final.get("response"):
                        final["response"] = self._spend_capture(
                            assistant.get("content") or "", 12000
                        )
                    for key in ("score", "best_score", "threshold"):
                        final[key] = assistant.get(key)
                    for key in ("verification", "execution_status"):
                        final[key] = assistant.get(key)
                    citations = assistant.get("citations")
                    citation_list = (
                        list(citations)
                        if isinstance(citations, Sequence)
                        and not isinstance(citations, (str, bytes))
                        else []
                    )
                    final["citations"] = [
                        {
                            "document_id": str(item.get("document_id") or ""),
                            "title": str(item.get("title") or ""),
                            "version": str(item.get("version") or ""),
                            "page": item.get("page"),
                            "section": str(item.get("section") or ""),
                            "chunk_id": str(item.get("chunk_id") or ""),
                            "score": item.get("score"),
                            "snippet": _bounded_capture(
                                item.get("snippet") or "", 1000
                            ),
                        }
                        for item in citation_list[:MAX_CITATION_RECORDS]
                        if isinstance(item, Mapping)
                    ]
                    markers: Dict[int, Dict[str, Any]] = {}
                    for match in re.finditer(
                        r"\[S(\d+)\]", str(final.get("response") or "")
                    ):
                        number = int(match.group(1))
                        entry = markers.setdefault(
                            number,
                            {
                                "marker": f"S{number}",
                                "citation_index": number,
                                "occurrences": 0,
                                "resolved": 1 <= number <= len(citation_list),
                            },
                        )
                        entry["occurrences"] += 1
                        if entry["resolved"]:
                            citation = citation_list[number - 1]
                            for key in (
                                "document_id",
                                "title",
                                "chunk_id",
                                "page",
                                "section",
                            ):
                                if isinstance(citation, Mapping):
                                    entry[key] = citation.get(key)
                    final["claim_map"] = [
                        markers[key] for key in sorted(markers)
                    ]
                final["duration_ms"] = data["duration_ms"]
        except Exception:
            pass


class _TraceCallbackHandler(BaseCallbackHandler):
    """LangChain callback adapter that forwards only allowlisted facts."""

    raise_error = False

    def __init__(self, recorder: TraceRecorder) -> None:
        super().__init__()
        self._recorder = recorder

    # Chain callbacks are used only to identify LangGraph node spans.
    def on_chain_start(
        self,
        serialized: Any,
        inputs: Any,
        *,
        run_id: Any = None,
        metadata: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if not isinstance(metadata, Mapping):
                return
            node = metadata.get("langgraph_node")
            if isinstance(node, str) and node.strip() and run_id is not None:
                self._recorder.on_node_start(node, run_id)
        except Exception:
            pass

    def on_chain_end(
        self,
        outputs: Any,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is not None:
                self._recorder.on_node_end(run_id)
        except Exception:
            pass

    def on_chain_error(
        self,
        error: BaseException,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is not None:
                self._recorder.on_node_end(
                    run_id, error_type=type(error).__name__
                )
        except Exception:
            pass

    @staticmethod
    def _model_name(serialized: Any, kwargs: Mapping[str, Any]) -> str:
        invocation = kwargs.get("invocation_params")
        if isinstance(invocation, Mapping):
            for key in ("model", "model_name"):
                value = invocation.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()[:80]
        if isinstance(serialized, Mapping):
            for key in ("name", "id"):
                value = serialized.get(key)
                if isinstance(value, str) and value.strip():
                    return value.split(":")[0].strip()[:80]
            identifier = serialized.get("id")
            if isinstance(identifier, Sequence) and identifier:
                last = str(identifier[-1])
                if last.strip():
                    return last.strip()[:80]
        return ""

    def on_llm_start(
        self,
        serialized: Any,
        prompts: Any,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is None:
                return
            if isinstance(prompts, str):
                prompt_list = [prompts]
            elif isinstance(prompts, Sequence):
                prompt_list = list(prompts)
            else:
                prompt_list = []
            metadata = kwargs.get("metadata")
            metadata = metadata if isinstance(metadata, Mapping) else {}
            invocation = kwargs.get("invocation_params")
            self._recorder.on_llm_start(
                run_id,
                self._model_name(serialized, kwargs),
                prompt_count=len(prompt_list),
                prompt_chars=sum(len(str(item)) for item in prompt_list),
                prompts=prompt_list,
                parameters=(
                    invocation if isinstance(invocation, Mapping) else None
                ),
                provider=str(metadata.get("ls_provider") or ""),
                node=str(metadata.get("langgraph_node") or ""),
            )
        except Exception:
            pass

    def on_chat_model_start(
        self,
        serialized: Any,
        messages: Any,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is None:
                return
            flattened = [
                item
                for batch in (messages or [])
                if isinstance(batch, Sequence) and not isinstance(batch, (str, bytes))
                for item in batch
            ]
            invocation = kwargs.get("invocation_params")
            tool_count: Optional[int] = None
            if isinstance(invocation, Mapping):
                tools = invocation.get("tools")
                if isinstance(tools, Sequence) and not isinstance(
                    tools, (str, bytes)
                ):
                    tool_count = len(tools)
            metadata = kwargs.get("metadata")
            metadata = metadata if isinstance(metadata, Mapping) else {}
            self._recorder.on_llm_start(
                run_id,
                self._model_name(serialized, kwargs),
                prompt_count=len(flattened),
                prompt_chars=sum(
                    len(str(getattr(item, "content", "") or ""))
                    for item in flattened
                ),
                roles=[
                    str(getattr(item, "type", "") or "") for item in flattened
                ],
                tool_count=tool_count,
                messages=flattened,
                parameters=(
                    invocation if isinstance(invocation, Mapping) else None
                ),
                provider=str(metadata.get("ls_provider") or ""),
                node=str(metadata.get("langgraph_node") or ""),
            )
        except Exception:
            pass

    @staticmethod
    def _llm_tokens(response: Any) -> Dict[str, int]:
        llm_output = getattr(response, "llm_output", None)
        if isinstance(llm_output, Mapping):
            for key in ("token_usage", "usage", "usage_metadata"):
                parsed = _tokens_from_mapping(llm_output.get(key))
                if any(parsed.values()):
                    return parsed
        generations = getattr(response, "generations", None)
        if isinstance(generations, Sequence) and generations:
            first_generation = generations[0]
            if isinstance(first_generation, Sequence) and first_generation:
                item = first_generation[0]
                message = getattr(item, "message", None)
                usage_metadata = getattr(message, "usage_metadata", None)
                if isinstance(usage_metadata, Mapping):
                    return _tokens_from_mapping(usage_metadata)
        return _tokens_from_mapping(None)

    def on_llm_end(
        self,
        response: Any,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is not None:
                self._recorder.on_llm_end(
                    run_id, self._llm_tokens(response), response=response
                )
        except Exception:
            pass

    def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is not None:
                self._recorder.on_llm_error(run_id, error)
        except Exception:
            pass

    @staticmethod
    def _tool_name(serialized: Any, kwargs: Mapping[str, Any]) -> str:
        name = kwargs.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()[:100]
        if isinstance(serialized, Mapping):
            value = serialized.get("name")
            if isinstance(value, str) and value.strip():
                return value.strip()[:100]
        return "tool"

    def on_tool_start(
        self,
        serialized: Any,
        input_str: Any,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is not None:
                self._recorder.on_tool_start(
                    run_id, self._tool_name(serialized, kwargs)
                )
        except Exception:
            pass

    def on_tool_end(
        self,
        output: Any,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is not None:
                self._recorder.on_tool_end(run_id, status="success")
        except Exception:
            pass

    def on_tool_error(
        self,
        error: BaseException,
        *,
        run_id: Any = None,
        **kwargs: Any,
    ) -> None:
        try:
            if run_id is not None:
                self._recorder.on_tool_end(
                    run_id,
                    status="failed",
                    error_type=type(error).__name__,
                )
        except Exception:
            pass
