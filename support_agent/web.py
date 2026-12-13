"""FastAPI + SSE adapter for the autonomous VPN support agent.

This module intentionally contains no agent logic. It invokes the same compiled
LangGraph runnable as the CLI, carries conversation state between turns with
``carry_state()``, and translates LangGraph node updates into small UI events.

Run the real app with ``python web_app.py``. Tests can inject a scripted graph
through :class:`AgentRuntime` and call :func:`create_app`.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field

from .activity import activity_from_timeline
from .graph import DEFAULT_EVALUATION_THRESHOLD, DEFAULT_MAX_CORRECTION_ATTEMPTS
from .observability import (
    TurnTimer,
    log_turn_event,
    new_request_id,
    new_turn_id,
    summarize_tool_records,
    usage_totals,
)
from .platform.approvals import ApprovalError, ApprovalNotFound
from .platform.services import PlatformServices
from .public_payloads import (
    CONTENT_CHARS,
    CONTRACT_VERSION,
    PublicContext,
    project_assistant,
    project_citations,
    project_evaluation,
    project_history,
    project_history_turn,
    project_plan,
    project_timeline,
    project_tool,
    project_tool_timeline,
    protect_text,
)
from .rag.access import (
    AccessContextError,
    RetrievalAccess,
    ensure_retrieval_access,
    with_access,
)
from .state import carry_state
from .tracing import run_config

LOGGER = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
SESSION_TTL_SECONDS = 6 * 60 * 60
MAX_SESSIONS = 200
DEFAULT_RATE_LIMIT_PER_MINUTE = 120

DEFAULT_EXAMPLES = [
    "My VPN stopped working. My name is Bob Smith.",
    "How do I install the VPN on Windows?",
    "Is my VPN account active?",
    "I was told my VPN account does not exist. Can you help?",
]


# ---------------------------------------------------------------------------
# Runtime and session storage
# ---------------------------------------------------------------------------


@dataclass
class AgentRuntime:
    """The compiled graphs and display metadata used by the web app."""

    production_agent: Any
    demo_agent_factory: Optional[Callable[[], Any]] = None
    model_name: str = "Gemini"
    tracing_enabled: bool = False
    max_correction_attempts: int = DEFAULT_MAX_CORRECTION_ATTEMPTS
    evaluation_threshold: int = DEFAULT_EVALUATION_THRESHOLD
    access_context: Optional[RetrievalAccess] = None
    platform: Optional[PlatformServices] = None
    _demo_agent: Any = field(default=None, init=False, repr=False)
    _demo_lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False
    )

    def get_agent(self, demo_mode: bool) -> Any:
        if not demo_mode:
            return self.production_agent
        if self.demo_agent_factory is None:
            raise RuntimeError("Demo self-correction mode is not configured.")
        with self._demo_lock:
            if self._demo_agent is None:
                self._demo_agent = self.demo_agent_factory()
            return self._demo_agent


class SessionAccessError(RuntimeError):
    """Raised when a session is used with a different access context."""


class RateLimiter:
    """Small in-memory fixed-window limiter keyed by access fingerprint.

    A single process is the deployment unit for the demo. Production should use
    a shared store (Redis) so limits survive restarts and scale horizontally.
    """

    def __init__(self, *, limit: int, window_seconds: float = 60.0):
        self.limit = max(0, int(limit))
        self.window_seconds = max(1.0, float(window_seconds))
        self._windows: Dict[str, Tuple[float, int]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> Tuple[bool, int]:
        if self.limit == 0:
            return True, 0
        now = time.monotonic()
        with self._lock:
            started, count = self._windows.get(key, (now, 0))
            if now - started >= self.window_seconds:
                started, count = now, 0
            count += 1
            self._windows[key] = (started, count)
            if len(self._windows) > 4096:
                self._windows = {
                    name: value
                    for name, value in self._windows.items()
                    if now - value[0] < self.window_seconds
                }
        if count > self.limit:
            retry_after = max(1, int(self.window_seconds - (now - started)))
            return False, retry_after
        return True, 0


@dataclass
class ChatSession:
    id: str
    demo_mode: bool = False
    access_fingerprint: str = ""
    state: Dict[str, Any] = field(default_factory=lambda: {"messages": []})
    history: List[dict] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)


class SessionStore:
    """Small in-memory session store.

    The existing CLI has no checkpointer either; this keeps the same lifetime
    model (process-local conversation state) while allowing the browser to
    refresh and retrieve its display history.
    """

    def __init__(
        self,
        ttl_seconds: int = SESSION_TTL_SECONDS,
        max_sessions: int = MAX_SESSIONS,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self._sessions: Dict[str, ChatSession] = {}
        self._lock = threading.Lock()

    def _prune_locked(self) -> None:
        now = time.time()
        expired = [
            session_id
            for session_id, session in self._sessions.items()
            if now - session.updated_at > self.ttl_seconds
        ]
        for session_id in expired:
            self._sessions.pop(session_id, None)
        if len(self._sessions) > self.max_sessions:
            oldest = sorted(
                self._sessions.values(), key=lambda session: session.updated_at
            )[: len(self._sessions) - self.max_sessions]
            for session in oldest:
                self._sessions.pop(session.id, None)

    def get_or_create(
        self,
        session_id: Optional[str] = None,
        demo_mode: Optional[bool] = None,
        default_demo_mode: bool = False,
        *,
        access_fingerprint: str = "",
    ) -> ChatSession:
        with self._lock:
            self._prune_locked()
            if session_id and session_id in self._sessions:
                session = self._sessions[session_id]
                if (
                    access_fingerprint
                    and session.access_fingerprint
                    and session.access_fingerprint != access_fingerprint
                ):
                    raise SessionAccessError(
                        "session access context does not match"
                    )
                if access_fingerprint and not session.access_fingerprint:
                    session.access_fingerprint = access_fingerprint
                if demo_mode is not None:
                    session.demo_mode = bool(demo_mode)
                session.updated_at = time.time()
                return session

            new_id = session_id or uuid.uuid4().hex
            session = ChatSession(
                id=new_id,
                demo_mode=bool(
                    default_demo_mode if demo_mode is None else demo_mode
                ),
                access_fingerprint=access_fingerprint,
            )
            self._sessions[new_id] = session
            return session

    def get(self, session_id: str) -> Optional[ChatSession]:
        with self._lock:
            self._prune_locked()
            session = self._sessions.get(session_id)
            if session is not None:
                session.updated_at = time.time()
            return session

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class SessionRequest(BaseModel):
    session_id: Optional[str] = Field(default=None, max_length=64)
    demo_mode: Optional[bool] = None


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=8000)
    demo_mode: Optional[bool] = None


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str = Field(default="", max_length=500)


class MemorySearchRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=20)


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_safe(value: Any) -> Any:
    """Round-trip through JSON so every SSE payload is serialisable."""

    return json.loads(json.dumps(value, default=str))


def _message_text(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(part for part in parts if part)
    return str(content or "")


def _last_ai_text(state: Dict[str, Any]) -> str:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, AIMessage) and not getattr(message, "tool_calls", None):
            return _message_text(message)
    return ""


def _sse(event: str, data: Dict[str, Any]) -> str:
    payload = json.dumps(
        _json_safe({**data, "contract_version": CONTRACT_VERSION}),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"event: {event}\ndata: {payload}\n\n"


# ---------------------------------------------------------------------------
# Turn recorder: LangGraph updates -> stable UI timeline
# ---------------------------------------------------------------------------


class TurnRecorder:
    """Build the public assistant record for one turn while nodes stream in."""

    def __init__(
        self,
        demo_mode: bool,
        max_correction_attempts: int,
        evaluation_threshold: int,
        *,
        request_id: str = "",
        turn_id: str = "",
    ) -> None:
        self.max_correction_attempts = max_correction_attempts
        self.evaluation_threshold = evaluation_threshold
        self.request_id = request_id
        self.turn_id = turn_id
        self.public_context = PublicContext(
            request_id=request_id, turn_id=turn_id
        )
        self._counter = 0
        self._evaluating_entry_id: Optional[str] = None
        self.citations: List[Dict[str, Any]] = []
        self._citation_keys: set = set()
        self.current_status = ""
        self.assistant: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "role": "assistant",
            "request_id": request_id,
            "turn_id": turn_id,
            "content": "",
            "pending": True,
            "verification": "pending",
            "verification_label": "In progress",
            "score": None,
            "best_score": None,
            "threshold": evaluation_threshold,
            "execution_status": "",
            "issues": [],
            "feedback": "",
            "timeline": [],
            "tools": [],
            "plan": None,
            "evaluations": [],
            "corrections": [],
            "correction_attempts": 0,
            "citations": [],
            "demo_mode": demo_mode,
            "created_at": _now_iso(),
            "completed_at": None,
        }

    def _next_id(self) -> str:
        self._counter += 1
        return f"tl-{self._counter}"

    def _add_citations(self, citations: List[Dict[str, Any]]) -> None:
        for citation in project_citations(citations, self.public_context):
            chunk_id = str(citation.get("chunk_id") or "")
            key = chunk_id or (
                f"{citation.get('document_id')}|{citation.get('page')}|"
                f"{citation.get('section')}"
            )
            if key in self._citation_keys:
                continue
            self._citation_keys.add(key)
            self.citations.append(citation)
        self.assistant["citations"] = list(self.citations)

    def _add_timeline(
        self,
        phase: str,
        label: str,
        detail: str = "",
        *,
        status: str = "running",
        kind: str = "status",
        **extra: Any,
    ) -> Dict[str, Any]:
        entry = {
            "id": self._next_id(),
            "phase": phase,
            "label": label,
            "detail": detail,
            "status": status,
            "kind": kind,
            **extra,
        }
        self.assistant["timeline"].append(entry)
        self.current_status = label
        return entry

    def _update_entry(self, entry_id: str, **updates: Any) -> Optional[dict]:
        for entry in self.assistant["timeline"]:
            if entry.get("id") == entry_id:
                entry.update(updates)
                return entry
        return None

    def _finish_running(
        self,
        phase: str,
        *,
        status: str = "success",
        detail: Optional[str] = None,
    ) -> Optional[dict]:
        for entry in reversed(self.assistant["timeline"]):
            if entry.get("phase") == phase and entry.get("status") == "running":
                entry["status"] = status
                if detail is not None:
                    entry["detail"] = detail
                return entry
        return None

    def activity(self) -> List[Dict[str, Any]]:
        """Return the public, versioned activity contract for this turn."""

        return activity_from_timeline(
            project_timeline(self.assistant["timeline"], self.public_context),
            request_id=self.request_id,
            turn_id=self.turn_id,
        )

    def _event(self, event_type: str, **data: Any) -> Tuple[str, Dict[str, Any]]:
        return event_type, {
            **data,
            "contract_version": CONTRACT_VERSION,
            "request_id": self.request_id,
            "turn_id": self.turn_id,
            "timeline": project_timeline(
                self.assistant["timeline"], self.public_context
            ),
            "activity": self.activity(),
            "current_status": self.current_status,
        }

    def close_running(self, status: str) -> None:
        """Close timeline rows left running by an early exit or error."""

        for entry in self.assistant["timeline"]:
            if entry.get("status") == "running":
                entry["status"] = status

    def start(self) -> None:
        self._add_timeline(
            "planning",
            "Planning",
            "Building a plan for your request",
            status="running",
        )

    def handle(
        self, node: str, update: Dict[str, Any]
    ) -> List[Tuple[str, Dict[str, Any]]]:
        events: List[Tuple[str, Dict[str, Any]]] = []

        if node == "planner":
            replan = int(update.get("replan_count") or 0) > 0
            if replan:
                self._add_timeline(
                    "replanning",
                    "Replanning",
                    "Revising the plan after evaluation feedback",
                    status="running",
                )
            plan = project_plan(update, self.public_context)
            self.assistant["plan"] = plan
            task_count = len(plan["tasks"])
            detail = (
                f"{task_count} step plan ready"
                if task_count
                else "Plan ready"
            )
            if plan["status"] == "fallback":
                detail += " · fallback"
            self._finish_running("replanning", detail=detail)
            self._finish_running("planning", detail=detail)
            self.current_status = "Plan ready"
            events.append(self._event("plan", plan=plan))

        elif node == "executor":
            if update.get("execution_status") == "executing":
                # Tool-specific rows are emitted by the tools node.
                self.current_status = "Executing plan"
                events.append(self._event("status"))
            else:
                entry = self._add_timeline(
                    "evaluating",
                    "Evaluating Response",
                    "Checking the draft against the plan and evidence",
                    status="running",
                    kind="evaluation",
                )
                self._evaluating_entry_id = entry["id"]
                events.append(self._event("status"))

        elif node == "tools":
            for index, record in enumerate(update.get("tool_results") or []):
                tool_name = str(record.get("tool") or "")
                if tool_name == "search_vpn_knowledge_base":
                    self.public_context.note_sensitive(record.get("result"))
                timeline_entry = project_tool_timeline(
                    record, index, self.public_context
                )
                self._add_timeline(
                    timeline_entry["phase"],
                    timeline_entry["label"],
                    timeline_entry["detail"],
                    status=timeline_entry["status"],
                    kind=timeline_entry["kind"],
                    tool=timeline_entry["tool"],
                )
                public_tool = project_tool(record, index, self.public_context)
                self.assistant["tools"].append(public_tool)
                self._add_citations(public_tool.get("citations") or [])
                events.append(self._event("tool", tool=public_tool))

        elif node == "evaluator":
            evaluation = update.get("evaluation") or {}
            score = int(
                update.get("evaluation_score")
                or evaluation.get("score")
                or 0
            )
            threshold = int(
                evaluation.get("threshold") or self.evaluation_threshold
            )
            passed = bool(evaluation.get("passed"))
            verification_status = str(
                evaluation.get("verification_status") or "unknown"
            )
            attempt = int(self.assistant.get("correction_attempts") or 0)
            public_eval = project_evaluation(
                evaluation, score, threshold, attempt, self.public_context
            )
            self.assistant["evaluations"].append(public_eval)
            self.assistant["score"] = score
            self.assistant["threshold"] = threshold

            detail = f"Score {score}/{threshold}"
            if verification_status == "unavailable":
                detail += " · judge unavailable"
            if self._evaluating_entry_id:
                self._update_entry(
                    self._evaluating_entry_id,
                    status="passed" if passed else "failed",
                    detail=detail,
                )
                self._evaluating_entry_id = None
            else:
                self._add_timeline(
                    "evaluating",
                    "Evaluating Response",
                    detail,
                    status="passed" if passed else "failed",
                    kind="evaluation",
                )
            # The retry completed if a new evaluation now exists.
            self._finish_running(
                "correcting", status="success", detail="Retry evaluated"
            )
            self.current_status = (
                "Evaluation passed" if passed else "Evaluation failed"
            )
            events.append(self._event("evaluation", evaluation=public_eval))

        elif node == "correction":
            attempt = int(
                update.get("correction_attempts")
                or len(self.assistant["corrections"]) + 1
            )
            target = str(update.get("correction_target") or "executor")
            last_evaluation = (
                self.assistant["evaluations"][-1]
                if self.assistant["evaluations"]
                else {}
            )
            issues = [
                str(item)
                for item in last_evaluation.get("issues") or []
                if str(item).strip()
            ]
            detail = (
                f"Attempt {attempt}/{self.max_correction_attempts} · "
                + ("Replanning" if target == "planner" else "Revising the answer")
            )
            self._add_timeline(
                "correcting",
                "Correcting Response",
                detail,
                status="running",
                kind="correction",
                attempt=attempt,
            )
            correction = {
                "attempt": attempt,
                "max_attempts": self.max_correction_attempts,
                "target": target,
                "issues": issues,
                "reason": "The evaluator rejected the previous draft.",
            }
            self.assistant["corrections"].append(correction)
            self.assistant["correction_attempts"] = attempt
            self.current_status = (
                f"Correcting response (attempt "
                f"{attempt}/{self.max_correction_attempts})"
            )
            events.append(self._event("correction", correction=correction))

        return events

    def finalize(self, state: Dict[str, Any]) -> Dict[str, Any]:
        evaluation = state.get("evaluation") or {}
        score = int(
            state.get("evaluation_score") or evaluation.get("score") or 0
        )
        best_score_raw = state.get("best_score")
        best_score = int(best_score_raw) if best_score_raw is not None else -1
        threshold = int(
            evaluation.get("threshold") or self.evaluation_threshold
        )
        execution_status = str(state.get("execution_status") or "")
        verification_status = str(
            evaluation.get("verification_status") or ""
        )

        if execution_status == "completed" and verification_status == "verified":
            verification, label = "verified", "Verified"
        elif execution_status == "unverified" or verification_status == "unavailable":
            verification, label = "unverified", "Unverified"
        else:
            verification, label = "failed", "Failed"

        for record in state.get("tool_results") or []:
            if isinstance(record, dict):
                self.public_context.note_blocked(record.get("tool"))
            if (
                isinstance(record, dict)
                and record.get("tool") == "search_vpn_knowledge_base"
            ):
                self.public_context.note_sensitive(record.get("result"))
        for record in state.get("retrieved_context") or []:
            if isinstance(record, dict):
                self.public_context.note_sensitive(record.get("content"))

        final_text = protect_text(
            state.get("final_response") or _last_ai_text(state) or "",
            self.public_context,
            max_chars=CONTENT_CHARS,
            collapse=False,
        )
        if not final_text:
            final_text = (
                "I could not complete this request. Please try again or ask "
                "the IT team to review it."
            )
            verification, label = "failed", "Failed"

        public_eval = project_evaluation(
            evaluation,
            score,
            threshold,
            int(state.get("correction_attempts") or 0),
            self.public_context,
        )
        self.assistant.update(
            {
                "content": final_text,
                "pending": False,
                "verification": verification,
                "verification_label": label,
                "score": score,
                "best_score": best_score,
                "threshold": threshold,
                "execution_status": execution_status,
                "issues": public_eval["issues"],
                "feedback": public_eval["feedback"],
                "evaluation": public_eval,
                "correction_attempts": int(
                    state.get("correction_attempts") or 0
                ),
                "citations": list(self.citations),
                "completed_at": _now_iso(),
            }
        )
        if not self.assistant["evaluations"]:
            self.assistant["evaluations"].append(self.assistant["evaluation"])

        if verification == "unverified":
            detail = "LLM judge unavailable"
        elif verification == "failed" and best_score >= 0 and best_score != score:
            detail = f"Best attempt {best_score}/{threshold}"
        else:
            detail = f"Score {score}/{threshold}"
        self.close_running("success" if verification == "verified" else "failed")
        self._add_timeline(
            "complete",
            label,
            detail,
            status=verification,
            kind="verification",
        )
        self.current_status = label
        self.assistant = project_assistant(
            self.assistant, self.public_context
        )
        return self.assistant


# ---------------------------------------------------------------------------
# SSE turn generator
# ---------------------------------------------------------------------------


def _stream_turn(
    runtime: AgentRuntime,
    session: ChatSession,
    message: str,
    demo_mode: bool,
    access: RetrievalAccess,
    *,
    request_id: Optional[str] = None,
    turn_id: Optional[str] = None,
):
    request_id = request_id or new_request_id()
    turn_id = turn_id or new_turn_id()
    timer = TurnTimer()
    if not session.lock.acquire(blocking=False):
        error_message = "The agent is still processing the previous message."
        log_turn_event(
            request_id=request_id,
            turn_id=turn_id,
            session_id=session.id,
            status="busy",
            latency_ms=timer.elapsed_ms,
            model=runtime.model_name,
            error=error_message,
        )
        yield _sse(
            "error",
            {
                "message": error_message,
                "request_id": request_id,
                "turn_id": turn_id,
            },
        )
        return

    usage = UsageMetadataCallbackHandler()
    recorder = TurnRecorder(
        demo_mode=demo_mode,
        max_correction_attempts=runtime.max_correction_attempts,
        evaluation_threshold=runtime.evaluation_threshold,
        request_id=request_id,
        turn_id=turn_id,
    )
    turn_records: List[Dict[str, Any]] = []

    try:
        yield _sse(
            "assistant_start",
            {
                "assistant": project_assistant(
                    recorder.assistant, recorder.public_context
                ),
                "activity": recorder.activity(),
                "request_id": request_id,
                "turn_id": turn_id,
            },
        )
        recorder.start()
        yield _sse(
            "status",
            {
                "request_id": request_id,
                "turn_id": turn_id,
                "timeline": project_timeline(
                    recorder.assistant["timeline"], recorder.public_context
                ),
                "activity": recorder.activity(),
                "current_status": recorder.current_status,
            },
        )

        state = dict(session.state or {"messages": []})
        state["messages"] = list(state.get("messages") or []) + [
            HumanMessage(content=message)
        ]
        agent = runtime.get_agent(demo_mode)
        config = with_access(
            run_config(
                run_name="vpn-support-web",
                session_id=session.id,
                request_id=request_id,
                turn_id=turn_id,
                demo_mode=demo_mode,
                callbacks=[usage],
            ),
            access,
        )

        last_values: Dict[str, Any] = state
        for mode, chunk in agent.stream(
            state,
            config=config,
            stream_mode=["updates", "values"],
        ):
            if mode == "values":
                last_values = chunk
                continue
            if mode != "updates" or not isinstance(chunk, dict):
                continue
            for node, update in chunk.items():
                if not isinstance(update, dict):
                    continue
                if node == "tools":
                    turn_records.extend(update.get("tool_results") or [])
                for event_type, payload in recorder.handle(node, update):
                    yield _sse(event_type, payload)

        assistant = recorder.finalize(last_values)
        session.state = carry_state(last_values)
        session.demo_mode = demo_mode
        session.updated_at = time.time()
        # Only the projected public assistant record is persisted in the
        # user-visible history. Internal graph state stays in session.state.
        session.history.append(
            project_history_turn(
                {
                    "id": assistant["id"],
                    "user": message,
                    "assistant": assistant,
                    "created_at": assistant["created_at"],
                },
                recorder.public_context,
            )
        )
        tool_stats = summarize_tool_records(turn_records)
        log_turn_event(
            request_id=request_id,
            turn_id=turn_id,
            session_id=session.id,
            status=str(assistant.get("verification") or "unknown"),
            latency_ms=timer.elapsed_ms,
            model=runtime.model_name,
            tool_calls=tool_stats["calls"],
            score=assistant.get("score"),
            tokens=usage_totals(usage.usage_metadata),
            error=(
                "turn did not verify"
                if assistant.get("verification") != "verified"
                else None
            ),
            metadata={"tool_stats": tool_stats},
        )
        yield _sse(
            "final",
            {
                "assistant": assistant,
                "session_id": session.id,
                "request_id": request_id,
                "turn_id": turn_id,
                "activity": activity_from_timeline(
                    assistant["timeline"],
                    request_id=request_id,
                    turn_id=turn_id,
                ),
            },
        )

    except Exception as exc:  # pragma: no cover - integration failure path
        LOGGER.warning(
            "Chat turn failed for session %s: %s",
            session.id,
            type(exc).__name__,
        )
        assistant = recorder.assistant
        assistant.update(
            {
                "content": (
                    "I could not complete this request because the agent hit "
                    "an internal error. Please try again."
                ),
                "pending": False,
                "verification": "failed",
                "verification_label": "Failed",
                "execution_status": "error",
                "issues": ["The agent encountered an internal error."],
                "feedback": "",
                "completed_at": _now_iso(),
            }
        )
        recorder.close_running("failed")
        recorder._add_timeline(
            "error",
            "Agent error",
            "The request could not be completed",
            status="failed",
            kind="status",
        )
        log_turn_event(
            request_id=request_id,
            turn_id=turn_id,
            session_id=session.id,
            status="error",
            latency_ms=timer.elapsed_ms,
            model=runtime.model_name,
            tool_calls=len(turn_records),
            tokens=usage_totals(usage.usage_metadata),
            error=f"{type(exc).__name__}: {exc}",
        )
        public_assistant = project_assistant(
            recorder.assistant, recorder.public_context
        )
        yield _sse(
            "error",
            {
                "message": public_assistant["content"],
                "assistant": public_assistant,
                "request_id": request_id,
                "turn_id": turn_id,
                "timeline": public_assistant["timeline"],
                "activity": activity_from_timeline(
                    public_assistant["timeline"],
                    request_id=request_id,
                    turn_id=turn_id,
                ),
                "current_status": public_assistant["verification_label"],
            },
        )
    finally:
        session.updated_at = time.time()
        session.lock.release()


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


def create_app(
    runtime: AgentRuntime,
    *,
    web_dir: Optional[Path] = None,
    default_demo_mode: bool = False,
    examples: Optional[List[str]] = None,
    access_resolver: Optional[Callable[[Request], Any]] = None,
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE,
) -> FastAPI:
    """Create the FastAPI app.

    ``runtime`` is injectable so tests can pass a scripted LangGraph graph while
    the production entry point passes the real Gemini/FAISS-backed agent.

    ``access_resolver`` is the trusted authentication boundary. It receives the
    raw request (for example after upstream middleware has authenticated a
    user) and must return a :class:`RetrievalAccess`. When it is absent, the
    explicit ``runtime.access_context`` is used. If neither supplies a valid
    context, session and chat endpoints fail closed with HTTP 401.
    """

    web_dir = Path(web_dir) if web_dir is not None else WEB_DIR
    store = SessionStore()
    limiter = RateLimiter(limit=rate_limit_per_minute)

    app = FastAPI(
        title="Acme VPN Support Agent",
        version="1.0.0",
        description=(
            "Chat UI and SSE adapter for the existing LangGraph planner / "
            "executor / evaluator / correction agent."
        ),
    )
    app.state.store = store
    app.state.runtime = runtime

    def resolve_access(http_request: Request) -> RetrievalAccess:
        try:
            value = (
                access_resolver(http_request)
                if access_resolver is not None
                else runtime.access_context
            )
            return ensure_retrieval_access(value)
        except AccessContextError as exc:
            raise HTTPException(
                status_code=401, detail="Authentication required."
            ) from exc

    def enforce_rate_limit(access: RetrievalAccess) -> None:
        allowed, retry_after = limiter.check(access.fingerprint())
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please retry shortly.",
                headers={"Retry-After": str(retry_after)},
            )

    def session_for(
        *,
        session_id: Optional[str],
        demo_mode: Optional[bool],
        access: RetrievalAccess,
    ) -> ChatSession:
        try:
            return store.get_or_create(
                session_id,
                demo_mode,
                default_demo_mode=default_demo_mode,
                access_fingerprint=access.fingerprint(),
            )
        except SessionAccessError as exc:
            raise HTTPException(
                status_code=403,
                detail="This session belongs to a different access context.",
            ) from exc

    if web_dir.exists():
        app.mount(
            "/static",
            StaticFiles(directory=str(web_dir)),
            name="static",
        )

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        index_file = web_dir / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=500, detail="UI files not found.")
        return FileResponse(index_file)

    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "model": runtime.model_name,
            "tracing": runtime.tracing_enabled,
            "demo_available": runtime.demo_agent_factory is not None,
            "platform_available": runtime.platform is not None,
            "max_correction_attempts": runtime.max_correction_attempts,
            "contract_version": CONTRACT_VERSION,
        }

    @app.get("/api/ready")
    def ready() -> Dict[str, Any]:
        checks = {
            "agent": runtime.production_agent is not None,
            "sessions": app.state.store is not None,
            "platform": runtime.platform is not None,
        }
        status = "ready" if all(checks.values()) else "degraded"
        return {"status": status, "checks": checks, "contract_version": CONTRACT_VERSION}

    @app.get("/health", include_in_schema=False)
    def health_alias() -> Dict[str, Any]:
        return health()

    @app.post("/api/session")
    def create_session(
        request: SessionRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        session = session_for(
            session_id=request.session_id,
            demo_mode=request.demo_mode,
            access=access,
        )
        return {
            "session_id": session.id,
            "history": _json_safe(project_history(session.history)),
            "demo_mode": session.demo_mode,
            "model": runtime.model_name,
            "max_correction_attempts": runtime.max_correction_attempts,
            "examples": examples or DEFAULT_EXAMPLES,
            "contract_version": CONTRACT_VERSION,
        }

    @app.delete("/api/session/{session_id}")
    def delete_session(
        session_id: str, http_request: Request
    ) -> Dict[str, bool]:
        access = resolve_access(http_request)
        session = store.get(session_id)
        if (
            session is not None
            and session.access_fingerprint
            and session.access_fingerprint != access.fingerprint()
        ):
            raise HTTPException(
                status_code=403,
                detail="This session belongs to a different access context.",
            )
        return {"deleted": store.delete(session_id)}

    @app.post("/api/chat")
    def chat(
        request: ChatRequest, http_request: Request
    ) -> StreamingResponse:
        message = request.message.strip()
        if not message:
            raise HTTPException(
                status_code=422, detail="Message cannot be empty."
            )
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        session = session_for(
            session_id=request.session_id,
            demo_mode=request.demo_mode,
            access=access,
        )
        demo_mode = session.demo_mode
        session.demo_mode = demo_mode
        request_id = new_request_id()
        turn_id = new_turn_id()
        return StreamingResponse(
            _stream_turn(
                runtime,
                session,
                message,
                demo_mode,
                access,
                request_id=request_id,
                turn_id=turn_id,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "X-Request-ID": request_id,
                "X-Turn-ID": turn_id,
            },
        )

    # ------------------------------------------------------------------
    # Platform catalog, approvals, audit, memory, MCP (M5-M12)
    # ------------------------------------------------------------------

    def platform_or_503() -> PlatformServices:
        if runtime.platform is None:
            raise HTTPException(
                status_code=503, detail="Platform services are not configured."
            )
        return runtime.platform

    def require_admin(access: RetrievalAccess) -> None:
        if "admin" not in set(access.acl_tags):
            raise HTTPException(
                status_code=403, detail="Administrator role required."
            )

    @app.get("/api/platform/catalog")
    def platform_catalog(http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        services = platform_or_503()
        catalog = services.capabilities()
        catalog["contract_version"] = CONTRACT_VERSION
        catalog["mcp"] = {
            "protocol_version": "2024-11-05",
            "server": "nexus-tools",
            "endpoint": "/api/platform/mcp",
        }
        catalog["access"] = {
            "is_admin": "admin" in set(access.acl_tags),
        }
        return _json_safe(catalog)

    @app.get("/api/platform/evaluation")
    def platform_evaluation(http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        services = platform_or_503()
        return _json_safe(services.evaluation_report())

    @app.get("/api/platform/approvals")
    def platform_approvals(
        http_request: Request, status: Optional[str] = None, limit: int = 50
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_admin(access)
        services = platform_or_503()
        approvals = services.approvals.list(status=status, limit=limit)
        return _json_safe(
            {
                "items": [approval.public() for approval in approvals],
                "summary": services.approvals.summary(),
            }
        )

    @app.post("/api/platform/approvals/{approval_id}")
    def decide_approval(
        approval_id: str,
        request: ApprovalDecisionRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        require_admin(access)
        services = platform_or_503()
        try:
            if request.decision == "approve":
                approval = services.approvals.approve(
                    approval_id, decided_by=access.principal_id, reason=request.reason
                )
            else:
                approval = services.approvals.reject(
                    approval_id, decided_by=access.principal_id, reason=request.reason
                )
        except ApprovalNotFound as exc:
            raise HTTPException(status_code=404, detail="Approval not found.") from exc
        except ApprovalError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        services.audit.record(
            actor=access.principal_id,
            action=f"approval.{request.decision}",
            resource=approval.id,
            outcome=approval.status,
            detail={"tool": approval.tool},
        )
        return _json_safe(approval.public())

    @app.get("/api/platform/audit")
    def platform_audit(
        http_request: Request, limit: int = 50
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_admin(access)
        services = platform_or_503()
        return _json_safe(
            {
                "items": [event.public() for event in services.audit.list(limit=limit)],
                "summary": services.audit.summary(),
            }
        )

    @app.post("/api/platform/memory/search")
    def platform_memory_search(
        request: MemorySearchRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        services = platform_or_503()
        records = services.memory.search(
            request.query,
            session_id=request.session_id,
            access=access,
            k=request.k,
        )
        return _json_safe(
            {"items": [record.public() for record in records], "count": len(records)}
        )

    @app.post("/api/platform/mcp")
    def platform_mcp(
        request: Dict[str, Any], http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        services = platform_or_503()
        return _json_safe(services.mcp_server(access).handle(request))

    return app
