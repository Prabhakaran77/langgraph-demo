"""Bounded, access-scoped execution traces for the AI Agent Studio.

The trace store is process-local and intentionally bounded.  It records only
operational metadata: node/LLM/tool span names, timing, statuses, counts,
sanitized error types, and aggregated facts.  Raw prompts, messages, tool
arguments, tool outputs, credentials, and raw exception text are never stored.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from langchain_core.callbacks import BaseCallbackHandler

MAX_TRACES = 250
MAX_SPANS_PER_TRACE = 300
MAX_STATE_KEYS = 20
MAX_CITATION_RECORDS = 25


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
                "spans": spans,
                "process_local": True,
            }

    def summary_for(self, record: TraceRecord) -> Dict[str, Any]:
        payload = self.snapshot(record)
        payload.pop("spans", None)
        return payload

    def _ordered_records(self) -> List[TraceRecord]:
        with self._lock:
            return sorted(
                self._records.values(),
                key=lambda item: item.data.get("_sequence", 0),
                reverse=True,
            )

    def list_for_access(
        self, access_fingerprint: str, limit: int = 50
    ) -> List[Dict[str, Any]]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return []
        limit = max(1, min(200, int(limit)))
        results: List[Dict[str, Any]] = []
        for record in self._ordered_records():
            with record.lock:
                if record.data.get("access_fingerprint") != fingerprint:
                    continue
            results.append(self.summary_for(record))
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

    def count_for_access(self, access_fingerprint: str) -> int:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return 0
        count = 0
        with self._lock:
            records = list(self._records.values())
        for record in records:
            with record.lock:
                if record.data.get("access_fingerprint") == fingerprint:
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
    ) -> None:
        self._store = store
        self._started = time.perf_counter()
        self._finished = False
        self._sequence = store.next_sequence()
        self._spans_by_run: Dict[str, str] = {}
        self._span_starts: Dict[str, float] = {}
        self._callback_nodes: set = set()
        self._seen_state_keys: set = set()
        self._last_node = ""
        self._canonical_tools = False
        self._callback_tokens = {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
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
        except Exception:
            pass

    def on_llm_end(self, run_id: Any, tokens: Mapping[str, Any]) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                span_id = self._spans_by_run.pop(str(run_id), None)
                if span_id:
                    span = self._find_span(span_id)
                    if span is not None:
                        self._complete_span(span, status="success")
                parsed = _tokens_from_mapping(tokens)
                for key in ("input_tokens", "output_tokens", "total_tokens"):
                    self._callback_tokens[key] += parsed[key]
        except Exception:
            pass

    def on_llm_error(self, run_id: Any, error: Any) -> None:
        try:
            with self._record.lock:
                if self._finished:
                    return
                span_id = self._spans_by_run.pop(str(run_id), None)
                if not span_id:
                    return
                span = self._find_span(span_id)
                if span is not None:
                    self._complete_span(
                        span, status="failed", error_type=self._error_name(error)
                    )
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
                if node_name not in self._callback_nodes:
                    span = self._span("node", node_name, source="node_update")
                    if span is not None:
                        span["attributes"]["route_from"] = (
                            self._last_node or "start"
                        )
                        if state_changes:
                            span["attributes"]["state_changes"] = state_changes
                        self._complete_span(span, status="success", duration_ms=0.0)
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
                self._refresh_counts()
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
            prompt_list = (
                list(prompts)
                if isinstance(prompts, Sequence)
                and not isinstance(prompts, (str, bytes))
                else []
            )
            self._recorder.on_llm_start(
                run_id,
                self._model_name(serialized, kwargs),
                prompt_count=len(prompt_list),
                prompt_chars=sum(len(str(item)) for item in prompt_list),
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
                self._recorder.on_llm_end(run_id, self._llm_tokens(response))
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
