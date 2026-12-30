"""FastAPI + SSE adapter for the autonomous VPN support agent.

This module intentionally contains no agent logic. It invokes the same compiled
LangGraph runnable as the CLI, carries conversation state between turns with
``carry_state()``, and translates LangGraph node updates into small UI events.

Run the real app with ``python web_app.py``. Tests can inject a scripted graph
through :class:`AgentRuntime` and call :func:`create_app`.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field

from .activity import activity_from_timeline
from .agent_config import (
    KNOWLEDGE_FALLBACKS,
    KNOWLEDGE_SOURCES,
    RESPONSE_FORMATS,
    RESPONSE_LENGTHS,
    SUPPORTED_PROVIDERS,
    TOOL_CATALOG,
    AgentConfigError,
    profile_presets,
)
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
from .platform.deployment import is_non_local_environment
from .platform.jobs import (
    JobConflict,
    JobNotFound,
    JobValidationError,
)
from .platform.metrics import (
    AUTH_EVENTS,
    HTTP_DURATION,
    HTTP_IN_FLIGHT,
    HTTP_REQUESTS,
    METRICS,
    span,
    telemetry_status,
)
from .platform.metrics import record_error as record_metric_error
from .platform.oidc import OIDCAuth, OIDCError
from .platform.providers import (
    ProviderBudgetExceeded,
    ProviderConfigurationError,
    ProviderError,
    ProviderUnavailable,
)
from .platform.services import PlatformServices
from .platform.sessions import SessionAccessError, create_session_store
from .playground.routes import register_playground_routes
from .playground.service import PlaygroundService
from .prompts import prompt_set_for_profile
from .public_payloads import (
    CONTENT_CHARS,
    CONTRACT_VERSION,
    PublicContext,
    project_approval_request,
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
    RetrievalError,
    ensure_retrieval_access,
    with_access,
)
from .state import carry_state
from .studio.service import StudioService, register_studio_routes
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

INTERNAL_ERROR_MESSAGE = (
    "I could not complete this request because the agent hit an internal "
    "error. Please try again."
)


def _classify_turn_error(exc: BaseException) -> tuple[str, str, str]:
    """Return ``(category, user_message, issue)`` for a failed chat turn.

    The category is stable and safe to log; the user-facing message never
    contains the provider response, credentials, or the raw exception text.
    """

    if isinstance(exc, ProviderConfigurationError):
        return (
            "provider_configuration",
            "The AI provider is not configured correctly for this request. "
            "An administrator needs to check the provider settings.",
            "The AI provider is not configured correctly.",
        )
    if isinstance(exc, ProviderBudgetExceeded):
        return (
            "provider_budget",
            "The AI provider usage budget for this deployment is exhausted. "
            "An administrator needs to raise the limit before retrying.",
            "The AI provider budget is exhausted.",
        )
    if isinstance(exc, ProviderUnavailable):
        return (
            "provider_unavailable",
            "The AI provider is temporarily unavailable. Please try again "
            "in a moment.",
            "The AI provider is temporarily unavailable.",
        )
    if isinstance(exc, ProviderError):
        return (
            "provider_error",
            "The AI provider could not complete this request. Please try "
            "again in a moment.",
            "The AI provider failed to process the request.",
        )
    if isinstance(exc, AccessContextError):
        return (
            "access_context",
            "Your session could not be authorized for this request. Please "
            "sign in again and retry.",
            "The retrieval access context is missing or invalid.",
        )
    if isinstance(exc, RetrievalError):
        return (
            "retrieval_error",
            "The knowledge base could not be searched for this request. "
            "Please try again.",
            "The knowledge-base retrieval failed.",
        )
    module = type(exc).__module__ or ""
    if module.startswith(("psycopg", "sqlite3", "asyncpg")):
        return (
            "storage_error",
            "The agent's saved conversation state could not be read. Please "
            "start a new chat.",
            "The durable execution storage failed.",
        )
    return (
        "internal_error",
        INTERNAL_ERROR_MESSAGE,
        "The agent encountered an internal error.",
    )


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
    checkpointer: Any = None
    checkpointed: bool = False
    environment: str = "development"
    agent_kb: Any = None
    agent_config: Any = None
    agent_factory: Optional[Callable[[Any, bool], Any]] = None
    _demo_agent: Any = field(default=None, init=False, repr=False)
    _demo_lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False
    )
    _agent_cache: Dict[tuple, Any] = field(default_factory=dict, init=False, repr=False)
    _agent_lock: threading.Lock = field(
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

    def get_agent_context(self, demo_mode: bool) -> tuple[Any, Dict[str, Any]]:
        """Return the agent for the active configuration plus trace metadata.

        A configuration change only affects later requests: an in-flight turn
        keeps the compiled graph it already received.
        """

        if self.agent_config is None or self.agent_factory is None:
            return self.get_agent(demo_mode), {}
        active = self.agent_config.active()
        key = (int(active.version), bool(demo_mode))
        with self._agent_lock:
            agent = self._agent_cache.get(key)
            if agent is None:
                agent = self.agent_factory(active, bool(demo_mode))
                self._agent_cache[key] = agent
                for stale in sorted(self._agent_cache, key=lambda item: item[0])[:-4]:
                    self._agent_cache.pop(stale, None)
        return agent, {
            "agent_config_version": int(active.version),
            "agent_profile_id": active.profile.profile_id,
            "agent_name": active.profile.name,
            "agent_model": str(getattr(active.profile, "model", "") or ""),
            "prompt_version": f"agent-config.v{active.version}",
        }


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

    durable = False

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

    def list_sessions(
        self, access_fingerprint: str, limit: int = 50
    ) -> List[ChatSession]:
        fingerprint = str(access_fingerprint or "").strip()
        if not fingerprint:
            return []
        limit = max(1, min(200, int(limit)))
        with self._lock:
            self._prune_locked()
            sessions = [
                session
                for session in self._sessions.values()
                if session.access_fingerprint == fingerprint
            ]
        sessions.sort(key=lambda session: session.updated_at, reverse=True)
        return sessions[:limit]

    def save(self, session: ChatSession) -> None:
        """Compatibility hook; in-memory sessions are already mutated in place."""

        session.updated_at = time.time()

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


class KnowledgeUploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content: Optional[str] = Field(default=None, max_length=2_000_000)
    content_base64: Optional[str] = Field(default=None, max_length=4_000_000)


class AgentConfigUpdateRequest(BaseModel):
    profile: Dict[str, Any] = Field(default_factory=dict)
    note: str = Field(default="", max_length=400)


class AgentConfigRollbackRequest(BaseModel):
    version: int = Field(ge=1)
    note: str = Field(default="", max_length=400)


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str = Field(default="", max_length=500)


class ResumeRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    approval_id: str = Field(min_length=1, max_length=128)
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str = Field(default="", max_length=500)


class MemorySearchRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=20)


class OrchestrateRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=8000)
    agent: str = Field(default="", max_length=64)
    specialists: List[str] = Field(default_factory=list, max_length=4)


class JobSubmitRequest(BaseModel):
    kind: str = Field(min_length=1, max_length=64)
    payload: Dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(default="", max_length=128)
    max_attempts: int = Field(default=3, ge=1, le=20)


class JobRetryRequest(BaseModel):
    max_attempts: Optional[int] = Field(default=None, ge=1, le=20)


class LLMCompleteRequest(BaseModel):
    task: str = Field(default="chat", min_length=1, max_length=40)
    messages: List[Dict[str, str]] = Field(min_length=1, max_length=50)
    cache_scope: str = Field(default="", max_length=200)
    max_tokens: int = Field(default=512, ge=1, le=8192)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)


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


def _last_human_text(messages: Any) -> str:
    for message in reversed(list(messages or [])):
        if isinstance(message, HumanMessage) or getattr(message, "type", "") == "human":
            content = getattr(message, "content", "")
            return content if isinstance(content, str) else str(content or "")
    return ""


def _stream_turn(
    runtime: AgentRuntime,
    session: ChatSession,
    message: str,
    demo_mode: bool,
    access: RetrievalAccess,
    *,
    request_id: Optional[str] = None,
    turn_id: Optional[str] = None,
    store: Any = None,
    resume: Optional[Dict[str, Any]] = None,
    trace: Any = None,
):
    request_id = request_id or new_request_id()
    turn_id = turn_id or new_turn_id()
    timer = TurnTimer()
    if not session.lock.acquire(blocking=False):
        error_message = "The agent is still processing the previous message."
        if trace is not None:
            try:
                trace.finish(status="busy", error_type="session_busy")
            except Exception:
                pass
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

    def finish_trace(status: str, **kwargs: Any) -> None:
        if trace is None:
            return
        try:
            if getattr(trace, "finished", False):
                return
            trace.finish(status, **kwargs)
        except Exception:
            pass

    trace_callbacks: List[Any] = [usage]
    if trace is not None:
        try:
            handler = getattr(trace, "callback_handler", None)
            if handler is not None:
                trace_callbacks.append(handler)
        except Exception:
            pass

    recorder = TurnRecorder(
        demo_mode=demo_mode,
        max_correction_attempts=runtime.max_correction_attempts,
        evaluation_threshold=runtime.evaluation_threshold,
        request_id=request_id,
        turn_id=turn_id,
    )
    if trace is not None:
        try:
            recorder.assistant["trace_id"] = str(
                getattr(trace, "trace_id", "") or ""
            )
        except Exception:
            pass
    turn_records: List[Dict[str, Any]] = []
    graph_done = False
    graph_stage_id = ""
    graph_update_count = 0

    def stage_call(method: str, *args: Any, **kwargs: Any) -> Any:
        if trace is None:
            return ""
        try:
            fn = getattr(trace, method, None)
            if not callable(fn):
                return ""
            return fn(*args, **kwargs)
        except Exception:
            return ""

    stage_call(
        "record_stage",
        "message_received",
        output_summary=(
            f"Chat message accepted in {'demo' if demo_mode else 'live'} mode "
            f"for session {session.id} ({len(message or '')} chars)."
        ),
        metadata={
            "session_id": session.id,
            "request_id": request_id,
            "turn_id": turn_id,
            "demo_mode": bool(demo_mode),
            "resumed": resume is not None,
            "message_chars": len(message or ""),
        },
    )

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

        history_stage_id = stage_call(
            "begin_stage",
            "history_load",
            input_summary=(
                f"Session {session.id} history and graph state for this turn."
            ),
            metadata={
                "session_id": session.id,
                "history_turns": len(session.history),
                "resuming": resume is not None,
            },
        )
        agent, agent_metadata = runtime.get_agent_context(demo_mode)
        checkpointed = getattr(agent, "checkpointer", None) is not None
        config = with_access(
            run_config(
                run_name="vpn-support-web",
                session_id=session.id,
                request_id=request_id,
                turn_id=turn_id,
                demo_mode=demo_mode,
                callbacks=trace_callbacks,
                **agent_metadata,
            ),
            access,
        )
        configurable = dict(config.get("configurable") or {})
        configurable["session_id"] = session.id
        if checkpointed:
            configurable["thread_id"] = session.id
        config["configurable"] = configurable  # type: ignore[index]

        state = dict(session.state or {"messages": []})
        prior_messages = len(state.get("messages") or [])
        if resume is not None:
            if not checkpointed:
                raise RuntimeError(
                    "This conversation cannot resume because it has no checkpoint."
                )
            from langgraph.types import Command

            graph_input: Any = Command(resume=resume)
            user_text = message or _last_human_text(state.get("messages") or [])
        else:
            if checkpointed:
                graph_input = {"messages": [HumanMessage(content=message)]}
            else:
                state["messages"] = list(state.get("messages") or []) + [
                    HumanMessage(content=message)
                ]
                graph_input = state
            user_text = message

        stage_call(
            "end_stage",
            history_stage_id,
            status="success",
            output_summary=(
                f"Loaded {prior_messages} prior state message(s), "
                f"{len(session.history)} persisted turn(s); "
                f"checkpointed={checkpointed}, resumed={resume is not None}."
            ),
            metadata={
                "prior_state_messages": prior_messages,
                "history_turns": len(session.history),
                "checkpointed": bool(checkpointed),
                "state_keys": sorted(str(key) for key in state.keys()),
            },
        )

        if trace is not None:
            try:
                trace.record_user_query(user_text)
            except Exception:
                pass

        last_values: Dict[str, Any] = state
        interrupt_payload: Optional[Dict[str, Any]] = None
        graph_stage_id = stage_call(
            "begin_stage",
            "graph_execution",
            input_summary=(
                f"LangGraph run for turn {turn_id} using model "
                f"{runtime.model_name or 'unknown'}"
                + (" (demo mode)." if demo_mode else ".")
            ),
            metadata={
                "model": str(getattr(runtime, "model_name", "") or ""),
                "demo_mode": bool(demo_mode),
                "checkpointed": bool(checkpointed),
                "resumed": resume is not None,
                **agent_metadata,
            },
        )
        for mode, chunk in agent.stream(
            graph_input,
            config=config,
            stream_mode=["updates", "values"],
        ):
            if mode == "values":
                last_values = chunk
                continue
            if mode != "updates" or not isinstance(chunk, dict):
                continue
            for node, update in chunk.items():
                if node == "__interrupt__":
                    interrupts = update if isinstance(update, (tuple, list)) else [update]
                    for item in interrupts:
                        value = getattr(item, "value", item)
                        if isinstance(value, dict) and value.get("type") == "approval_required":
                            interrupt_payload = value
                    continue
                if not isinstance(update, dict):
                    continue
                graph_update_count += 1
                if trace is not None:
                    try:
                        trace.record_node_update(node, update)
                    except Exception:
                        pass
                if node == "tools":
                    turn_records.extend(update.get("tool_results") or [])
                for event_type, payload in recorder.handle(node, update):
                    yield _sse(event_type, payload)

        stage_call(
            "end_stage",
            graph_stage_id,
            status="success",
            output_summary=(
                f"Graph completed {graph_update_count} node update(s)"
                + (
                    "; interrupted for human approval."
                    if interrupt_payload is not None
                    else "."
                )
            ),
            metadata={
                "node_updates": graph_update_count,
                "interrupted": interrupt_payload is not None,
            },
        )

        if interrupt_payload is not None:
            approvals = list(interrupt_payload.get("approvals") or [])
            labels = ", ".join(
                str(item.get("tool") or "sensitive tool") for item in approvals
            ) or "a sensitive action"
            recorder.assistant.update(
                {
                    "content": (
                        f"Approval required before running {labels}. "
                        "An administrator must approve this exact action, then "
                        "the conversation can resume."
                    ),
                    "pending": False,
                    "verification": "pending",
                    "verification_label": "Approval required",
                    "execution_status": "awaiting_approval",
                    "approvals": approvals,
                    "issues": [],
                    "feedback": "",
                    "completed_at": _now_iso(),
                }
            )
            recorder.close_running("success")
            recorder._add_timeline(
                "approval",
                "Human approval required",
                f"{len(approvals)} sensitive action(s) waiting",
                status="pending",
                kind="status",
            )
            public_assistant = project_assistant(
                recorder.assistant, recorder.public_context
            )
            pending_payload = dict(interrupt_payload)
            pending_payload["user"] = user_text
            session.state = carry_state(last_values)
            session.state["pending_approval"] = pending_payload
            session.demo_mode = demo_mode
            session.updated_at = time.time()
            if store is not None:
                store.save(session)
            log_turn_event(
                request_id=request_id,
                turn_id=turn_id,
                session_id=session.id,
                status="awaiting_approval",
                latency_ms=timer.elapsed_ms,
                model=runtime.model_name,
                tool_calls=len(turn_records),
                tokens=usage_totals(usage.usage_metadata),
                error=None,
            )
            stage_call(
                "record_stage",
                "response_delivery",
                status="pending",
                label="Response awaiting approval",
                output_summary=(
                    f"Approval required before {len(approvals)} sensitive "
                    "action(s); approval request delivered to the client."
                ),
                metadata={
                    "approval_count": len(approvals),
                    "trace_id": str(getattr(trace, "trace_id", "") or ""),
                },
            )
            finish_trace(
                "awaiting_approval",
                assistant=public_assistant,
                usage=usage_totals(usage.usage_metadata),
                approval_required=True,
            )
            yield _sse(
                "approval_required",
                {
                    "session_id": session.id,
                    "request_id": request_id,
                    "turn_id": turn_id,
                    "trace_id": str(getattr(trace, "trace_id", "") or ""),
                    "approval": project_approval_request(pending_payload),
                    "assistant": public_assistant,
                    "current_status": "Approval required",
                },
            )
            graph_done = True
            return

        assistant = recorder.finalize(last_values)
        session.state = carry_state(last_values)
        session.state.pop("pending_approval", None)
        session.demo_mode = demo_mode
        session.updated_at = time.time()
        if resume is not None and not user_text:
            user_text = _last_human_text(last_values.get("messages") or [])
        # Only the projected public assistant record is persisted in the
        # user-visible history. Internal graph state stays in session.state.
        session.history.append(
            project_history_turn(
                {
                    "id": assistant["id"],
                    "user": user_text or "Sensitive action approval",
                    "assistant": assistant,
                    "created_at": assistant["created_at"],
                },
                recorder.public_context,
            )
        )
        if store is not None:
            store.save(session)
        graph_done = True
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
        stage_call(
            "record_stage",
            "response_delivery",
            output_summary=(
                f"Delivered final response ({len(str(assistant.get('content') or ''))} "
                f"chars, verification={assistant.get('verification') or 'unknown'}, "
                f"execution_status={assistant.get('execution_status') or 'unknown'})."
            ),
            metadata={
                "verification": assistant.get("verification"),
                "score": assistant.get("score"),
                "execution_status": assistant.get("execution_status"),
                "citations": len(assistant.get("citations") or []),
                "trace_id": str(getattr(trace, "trace_id", "") or ""),
            },
        )
        finish_trace(
            (
                "success"
                if assistant.get("verification") == "verified"
                else "completed"
            ),
            assistant=assistant,
            usage=usage_totals(usage.usage_metadata),
        )
        yield _sse(
            "final",
            {
                "assistant": assistant,
                "session_id": session.id,
                "request_id": request_id,
                "turn_id": turn_id,
                "trace_id": str(getattr(trace, "trace_id", "") or ""),
                "activity": activity_from_timeline(
                    assistant["timeline"],
                    request_id=request_id,
                    turn_id=turn_id,
                ),
            },
        )

    except Exception as exc:  # integration failure path
        category, user_message, issue = _classify_turn_error(exc)
        trace_id = str(getattr(trace, "trace_id", "") or "")
        # Detailed stack traces stay in the secure backend log. The client
        # receives only the category-specific, secret-free message below.
        LOGGER.exception(
            "Chat turn failed: session=%s request_id=%s turn_id=%s trace_id=%s "
            "category=%s error=%s",
            session.id,
            request_id,
            turn_id,
            trace_id or "-",
            category,
            type(exc).__name__,
        )
        assistant = recorder.assistant
        assistant.update(
            {
                "content": user_message,
                "pending": False,
                "verification": "failed",
                "verification_label": "Failed",
                "execution_status": "error",
                "issues": [issue],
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
            error=f"{category}: {type(exc).__name__}",
        )
        public_assistant = project_assistant(
            recorder.assistant, recorder.public_context
        )
        # Keep the failed turn inspectable in Agent Inspector: the trace is
        # finished with an explicit error status and a category-tagged stage.
        stage_call(
            "record_stage",
            "error",
            status="failed",
            label="Agent execution error",
            output_summary=f"{category}: {type(exc).__name__}",
            errors=[f"{category}: {type(exc).__name__}"],
            metadata={
                "trace_id": trace_id,
                "request_id": request_id,
                "turn_id": turn_id,
                "error_category": category,
                "exception_type": type(exc).__name__,
            },
        )
        stage_call(
            "end_stage",
            graph_stage_id,
            status="failed",
            output_summary=(
                f"Graph stopped after {graph_update_count} node update(s) "
                f"with {type(exc).__name__} ({category})."
            ),
            errors=[f"{category}: {type(exc).__name__}"],
            metadata={"node_updates": graph_update_count, "error_category": category},
        )
        stage_call(
            "record_stage",
            "response_delivery",
            status="failed",
            output_summary=(
                "Delivered a category-specific error response to the client."
            ),
            errors=[category],
            metadata={"trace_id": trace_id},
        )
        finish_trace(
            "error",
            assistant=public_assistant,
            usage=usage_totals(usage.usage_metadata),
            error_type=type(exc).__name__,
        )
        yield _sse(
            "error",
            {
                "message": public_assistant["content"],
                "assistant": public_assistant,
                "request_id": request_id,
                "turn_id": turn_id,
                "trace_id": trace_id,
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
        finish_trace("cancelled")
        session.updated_at = time.time()
        if store is not None and not graph_done:
            try:
                store.save(session)
            except Exception:  # pragma: no cover - persistence must not mask errors
                LOGGER.warning("Could not persist failed session state")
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
    oidc_auth: Optional[OIDCAuth] = None,
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE,
    session_backend: Optional[str] = None,
    durable_sessions: Optional[bool] = None,
    session_store: Any = None,
) -> FastAPI:
    """Create the FastAPI app.

    ``runtime`` is injectable so tests can pass a scripted LangGraph graph while
    the production entry point passes the real Gemini/FAISS-backed agent.

    ``access_resolver`` is the trusted authentication boundary. It receives the
    raw request (for example after upstream middleware has authenticated a
    user) and must return a :class:`RetrievalAccess`. When it is absent, the
    explicit ``runtime.access_context`` is used. If neither supplies a valid
    context, session and chat endpoints fail closed with HTTP 401.

    ``oidc_auth`` enables the built-in OpenID Connect authorization-code flow.
    When present it is the *only* authentication source: the resolver and
    ``runtime.access_context`` are ignored, so a deployment can never silently
    fall back to a local identity after OIDC was configured.

    ``durable_sessions`` enables the SQLite session store. The production entry
    point enables it together with a checkpoint saver so consent, history and
    interrupted workflows survive a restart.
    """

    web_dir = Path(web_dir) if web_dir is not None else WEB_DIR
    selected_backend = session_backend
    if durable_sessions is not None:
        selected_backend = "durable" if durable_sessions else "memory"
    checkpointer = runtime.checkpointer or getattr(
        runtime.production_agent, "checkpointer", None
    )
    if not runtime.checkpointed and checkpointer is not None:
        runtime.checkpointed = True
    store = session_store or create_session_store(
        backend=selected_backend,
        checkpointer=checkpointer,
    )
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
    studio = StudioService(
        runtime=runtime,
        store=store,
        checkpointer=checkpointer,
        agent_rag=getattr(getattr(runtime, "agent_kb", None), "lab", None),
    )
    app.state.studio = studio
    app.state.traces = studio.traces
    playground = PlaygroundService(
        runtime=runtime,
        platform=getattr(runtime, "platform", None),
    )
    app.state.playground = playground

    def _shutdown_studio_sessions() -> None:
        try:
            playground.shutdown()
        except Exception:  # noqa: BLE001 - shutdown must stay best effort
            pass
        for lab in (
            getattr(studio, "rag", None),
            getattr(studio, "agent_rag", None),
        ):
            uploads = getattr(lab, "uploads", None)
            clear = getattr(uploads, "clear", None)
            if callable(clear):
                try:
                    clear()
                except Exception:  # noqa: BLE001 - shutdown must stay best effort
                    pass

    app.router.on_shutdown.append(_shutdown_studio_sessions)

    @app.middleware("http")
    async def observe_http(request: Request, call_next: Any) -> Any:
        HTTP_IN_FLIGHT.inc()
        started = time.perf_counter()
        status = 500
        method = request.method
        try:
            with span(
                "http.request",
                {
                    "http.method": method,
                    "http.target": request.url.path,
                },
            ):
                response = await call_next(request)
            status = int(getattr(response, "status_code", 200))
            if (
                method != "GET"
                and getattr(runtime, "agent_kb", None) is not None
                and (
                    request.url.path.startswith("/api/knowledge")
                    or request.url.path.startswith("/api/studio/inspector")
                )
            ):
                # The agent document scope is the only durable state for
                # inspector mutations; RAG Studio keeps its own storage.
                try:
                    runtime.agent_kb.persist()
                except Exception:  # pragma: no cover - never mask the response
                    LOGGER.warning("Could not persist the agent knowledge base")
            return response
        except Exception as exc:  # noqa: BLE001 - record then re-raise
            status = 500
            record_metric_error("http", exc)
            raise
        finally:
            route = request.scope.get("route")
            path = str(getattr(route, "path", "") or "<unmatched>")
            HTTP_REQUESTS.inc({"method": method, "path": path, "status": status})
            HTTP_DURATION.observe(
                time.perf_counter() - started,
                {"method": method, "path": path},
            )
            HTTP_IN_FLIGHT.inc(amount=-1)

    def resolve_access(http_request: Request) -> RetrievalAccess:
        try:
            if oidc_auth is not None:
                # OIDC is the sole identity source once configured. The local
                # resolver/runtime context is intentionally not consulted.
                return oidc_auth.resolve_access_from_request(http_request)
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

    def audit_auth(
        *,
        action: str,
        outcome: str,
        actor: str,
        detail: Dict[str, Any],
    ) -> None:
        AUTH_EVENTS.inc({"action": action, "outcome": outcome})
        if runtime.platform is None:
            return
        try:
            runtime.platform.audit.record(
                actor=actor or "anonymous",
                action=action,
                resource="oidc" if oidc_auth is not None else "local",
                outcome=outcome,
                detail=detail,
            )
        except Exception:  # pragma: no cover - audit must not block auth
            LOGGER.warning("Could not record authentication audit event")

    def enforce_rate_limit(access: RetrievalAccess) -> None:
        allowed, retry_after = limiter.check(access.fingerprint())
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please retry shortly.",
                headers={"Retry-After": str(retry_after)},
            )

    def begin_studio_trace(
        access: RetrievalAccess,
        *,
        session_id: str,
        request_id: str,
        turn_id: str,
        surface: str = "chat",
    ) -> Any:
        try:
            return studio.begin_chat_trace(
                access,
                session_id=session_id,
                request_id=request_id,
                turn_id=turn_id,
                surface=surface,
            )
        except Exception:  # pragma: no cover - observability must not block chat
            LOGGER.warning("Could not start Studio trace recorder")
            return None

    register_studio_routes(
        app,
        studio,
        resolve_access=resolve_access,
        enforce_rate_limit=enforce_rate_limit,
    )
    register_playground_routes(
        app,
        playground,
        resolve_access=resolve_access,
        enforce_rate_limit=enforce_rate_limit,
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
            "checkpointed": bool(runtime.checkpointed),
            "sessions": type(store).__name__,
            "auth": (
                "oidc"
                if oidc_auth is not None
                else ("trusted-resolver" if access_resolver is not None else "local")
            ),
            "auth_enabled": oidc_auth is not None,
            "telemetry": telemetry_status(),
            "jobs_worker": bool(
                runtime.platform is not None
                and runtime.platform.jobs is not None
                and runtime.platform.jobs.worker_status()["running"]
            ),
            "mcp_servers": (
                len(runtime.platform.mcp.clients)
                if runtime.platform is not None and runtime.platform.mcp is not None
                else 0
            ),
        }

    @app.get("/api/ready")
    def ready() -> Dict[str, Any]:
        from .platform.checkpoint import checkpoint_status

        checkpoint = checkpoint_status(checkpointer)
        non_local = is_non_local_environment({"NEXUS_ENV": runtime.environment})
        checks = {
            "agent": runtime.production_agent is not None,
            "sessions": app.state.store is not None,
            "platform": runtime.platform is not None,
        }
        if non_local:
            checks["auth"] = oidc_auth is not None
            checks["durable_sessions"] = bool(
                getattr(app.state.store, "durable", False)
            )
            checks["durable_checkpoint"] = bool(checkpoint.get("durable"))
        status = "ready" if all(checks.values()) else "degraded"
        return {
            "status": status,
            "environment": runtime.environment,
            "checks": checks,
            "checkpoint": checkpoint,
            "jobs": (
                {
                    "worker": runtime.platform.jobs.worker_status(),
                    "kinds": runtime.platform.jobs.kinds(),
                }
                if runtime.platform is not None
                and runtime.platform.jobs is not None
                else {"worker": {"running": False}, "kinds": []}
            ),
            "telemetry": telemetry_status(),
            "mcp": (
                runtime.platform.mcp.status()
                if runtime.platform is not None and runtime.platform.mcp is not None
                else {"configured": False, "tool_count": 0, "errors": {}}
            ),
            "contract_version": CONTRACT_VERSION,
        }

    @app.get("/health", include_in_schema=False)
    def health_alias() -> Dict[str, Any]:
        return health()

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics(http_request: Request) -> PlainTextResponse:
        token = str(os.getenv("NEXUS_METRICS_TOKEN") or "").strip()
        if token:
            supplied = str(
                http_request.headers.get("x-metrics-token")
                or http_request.headers.get("authorization")
                or ""
            ).strip()
            if supplied.lower().startswith("bearer "):
                supplied = supplied[7:].strip()
            if not hmac.compare_digest(token, supplied):
                raise HTTPException(
                    status_code=401, detail="Metrics authentication required."
                )
        return PlainTextResponse(
            METRICS.render(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    # -- authentication ---------------------------------------------------
    @app.get("/api/auth/config")
    def auth_config() -> Dict[str, Any]:
        """Public login metadata for the UI (never includes secrets)."""

        return {
            "enabled": oidc_auth is not None,
            "mode": (
                "oidc"
                if oidc_auth is not None
                else ("trusted-resolver" if access_resolver is not None else "local")
            ),
            "login_url": "/auth/login" if oidc_auth is not None else "",
        }

    @app.get("/api/auth/me")
    def auth_me(http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        return {
            "authenticated": True,
            "auth": "oidc" if oidc_auth is not None else "local",
            "tenant_id": access.tenant_id,
            "principal_id": access.principal_id,
            "acl_tags": list(access.acl_tags),
            "is_admin": "admin" in set(access.acl_tags),
        }

    @app.get("/auth/login", include_in_schema=False)
    def auth_login(http_request: Request) -> Any:
        if oidc_auth is None:
            raise HTTPException(
                status_code=404, detail="OIDC authentication is not configured."
            )
        next_path = str(http_request.query_params.get("next") or "/")
        try:
            start = oidc_auth.begin_login(next_path=next_path)
        except Exception as exc:  # noqa: BLE001 - fail closed on any IdP failure
            LOGGER.warning("OIDC login start failed: %s", type(exc).__name__)
            audit_auth(
                action="auth.login.start",
                outcome="failed",
                actor="anonymous",
                detail={"error_type": type(exc).__name__},
            )
            raise HTTPException(
                status_code=503,
                detail="Authentication provider is unavailable.",
            ) from exc
        response = RedirectResponse(start.authorization_url, status_code=302)
        oidc_auth.set_state_cookie(response, start.state_cookie)
        return response

    @app.get("/auth/callback", include_in_schema=False)
    def auth_callback(http_request: Request) -> Any:
        if oidc_auth is None:
            raise HTTPException(
                status_code=404, detail="OIDC authentication is not configured."
            )
        error = str(http_request.query_params.get("error") or "")
        code = str(http_request.query_params.get("code") or "")
        state = str(http_request.query_params.get("state") or "")
        state_cookie = str(
            http_request.cookies.get(oidc_auth.settings.state_cookie_name) or ""
        )
        if error:
            failure = f"provider_{error[:40]}"
        else:
            failure = "login_failed"
        try:
            if error:
                raise OIDCError("identity provider rejected the login")
            result = oidc_auth.complete_login(
                code=code, state=state, state_cookie=state_cookie
            )
        except Exception as exc:  # noqa: BLE001 - fail closed on any IdP failure
            LOGGER.warning("OIDC callback failed: %s", type(exc).__name__)
            audit_auth(
                action="auth.login",
                outcome="failed",
                actor="anonymous",
                detail={"error_type": type(exc).__name__},
            )
            response = RedirectResponse(
                f"/?auth_error={failure}", status_code=303
            )
            oidc_auth.clear_state_cookie(response)
            return response
        next_path = result.next_path
        if not (next_path.startswith("/") and not next_path.startswith("//")):
            next_path = "/"
        audit_auth(
            action="auth.login",
            outcome="success",
            actor=result.access.principal_id,
            detail={
                "tenant_id": result.access.tenant_id,
                "acl_tags": list(result.access.acl_tags),
            },
        )
        response = RedirectResponse(next_path, status_code=303)
        oidc_auth.set_session_cookie(response, result.session_cookie)
        oidc_auth.clear_state_cookie(response)
        return response

    @app.post("/auth/logout")
    def auth_logout() -> JSONResponse:
        if oidc_auth is None:
            raise HTTPException(
                status_code=404, detail="OIDC authentication is not configured."
            )
        audit_auth(
            action="auth.logout",
            outcome="success",
            actor="",
            detail={},
        )
        response = JSONResponse(
            {
                "logged_out": True,
                "logout_url": oidc_auth.end_session_url(),
            }
        )
        oidc_auth.clear_session_cookie(response)
        return response

    @app.get("/auth/logout", include_in_schema=False)
    def auth_logout_redirect() -> Any:
        if oidc_auth is None:
            raise HTTPException(
                status_code=404, detail="OIDC authentication is not configured."
            )
        audit_auth(
            action="auth.logout",
            outcome="success",
            actor="",
            detail={},
        )
        response = RedirectResponse(
            oidc_auth.end_session_url() or "/", status_code=303
        )
        oidc_auth.clear_session_cookie(response)
        return response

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
            "checkpointed": bool(runtime.checkpointed),
            "is_admin": "admin" in set(access.acl_tags),
            "pending_approval": _json_safe(
                project_approval_request(
                    (session.state or {}).get("pending_approval") or {}
                )
            ),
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

    # ------------------------------------------------------------------
    # Agent knowledge base (owned by the VPN Support Agent, not RAG Studio)
    # ------------------------------------------------------------------
    def agent_kb_or_503() -> Any:
        knowledge_base = getattr(runtime, "agent_kb", None)
        if knowledge_base is None:
            raise HTTPException(
                status_code=503,
                detail="The agent knowledge base is not configured.",
            )
        return knowledge_base

    @app.get("/api/knowledge/documents")
    def knowledge_documents(http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        knowledge_base = agent_kb_or_503()
        return {
            "available": True,
            "scope": "agent_knowledge_base",
            "isolated_from_rag_studio": True,
            "documents": _json_safe(knowledge_base.list_documents(access)),
            "summary": _json_safe(knowledge_base.summary()),
        }

    @app.post("/api/knowledge/documents")
    def knowledge_upload(
        payload: KnowledgeUploadRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        knowledge_base = agent_kb_or_503()
        if payload.content is None and payload.content_base64 is None:
            raise HTTPException(
                status_code=422, detail="content or content_base64 is required."
            )
        return _json_safe(
            knowledge_base.upload(
                access,
                filename=payload.filename,
                content=payload.content,
                content_base64=payload.content_base64,
            )
        )

    @app.delete("/api/knowledge/documents/{document_id}")
    def knowledge_delete(
        document_id: str,
        http_request: Request,
        confirm: bool = Query(default=False),
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        knowledge_base = agent_kb_or_503()
        return _json_safe(
            knowledge_base.delete_document(
                access, document_id, confirm=confirm
            )
        )

    # ------------------------------------------------------------------
    # Agent configuration (profiles, instructions, versions)
    # ------------------------------------------------------------------
    def agent_config_or_503() -> Any:
        configuration = getattr(runtime, "agent_config", None)
        if configuration is None:
            raise HTTPException(
                status_code=503,
                detail="Agent configuration is not available on this runtime.",
            )
        return configuration

    def require_config_admin(access: RetrievalAccess) -> None:
        if "admin" not in set(access.acl_tags):
            raise HTTPException(
                status_code=403,
                detail="Administrator role required to change the agent configuration.",
            )

    @app.get("/api/agent/config")
    def agent_config(http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        configuration = agent_config_or_503()
        active = configuration.active()
        return {
            "available": True,
            "active": active.to_dict(),
            "can_edit": "admin" in set(access.acl_tags),
            "catalog": {
                "tools": [dict(item) for item in TOOL_CATALOG],
                "knowledge_sources": [dict(item) for item in KNOWLEDGE_SOURCES],
                "supported_providers": list(SUPPORTED_PROVIDERS),
                "response_lengths": list(RESPONSE_LENGTHS),
                "response_formats": list(RESPONSE_FORMATS),
                "knowledge_fallbacks": list(KNOWLEDGE_FALLBACKS),
                "model_configured": bool(os.getenv("GEMINI_API_KEY")),
            },
            "presets": profile_presets(),
            "note": (
                "Instructions and behaviour are editable. Platform security, "
                "authorization, and tool guard rules are not."
            ),
        }

    @app.get("/api/agent/config/history")
    def agent_config_history(
        http_request: Request,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        configuration = agent_config_or_503()
        return {
            "available": True,
            "can_edit": "admin" in set(access.acl_tags),
            "versions": configuration.history(limit=limit),
        }

    @app.get("/api/agent/config/preview")
    def agent_config_preview(
        http_request: Request,
        version: Optional[int] = Query(default=None, ge=1),
    ) -> Dict[str, Any]:
        resolve_access(http_request)
        configuration = agent_config_or_503()
        try:
            record = (
                configuration.get(version)
                if version is not None
                else configuration.active()
            )
        except AgentConfigError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        prompts = prompt_set_for_profile(
            record.profile, config_version=record.version
        )
        return {
            "available": True,
            "version": record.version,
            "profile_id": record.profile.profile_id,
            "agent_name": record.profile.name,
            "prompt_version": prompts.prompt_version,
            "configured_instructions": record.profile.system_instructions,
            "business_rules": prompts.business_rules,
            "planner": prompts.planner,
            "executor_template": prompts.executor,
            "judge": prompts.judge,
            "note": (
                "Templates are assembled with runtime context (goal, plan, "
                "tool results) at execution time. Execution traces show the "
                "final request actually sent to the model."
            ),
        }

    @app.get("/api/agent/config/{version}")
    def agent_config_version(version: int, http_request: Request) -> Dict[str, Any]:
        resolve_access(http_request)
        configuration = agent_config_or_503()
        try:
            record = configuration.get(version)
        except AgentConfigError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"available": True, "version": record.to_dict()}

    @app.post("/api/agent/config")
    def agent_config_save(
        payload: AgentConfigUpdateRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_config_admin(access)
        configuration = agent_config_or_503()
        try:
            saved = configuration.save(
                payload.profile,
                actor=access.principal_id,
                note=payload.note,
                base=configuration.active().profile,
            )
        except AgentConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        LOGGER.info(
            "Agent configuration saved as version %s by %s",
            saved.version,
            access.principal_id,
        )
        return {
            "available": True,
            "saved": saved.to_dict(),
            "active": configuration.active().to_dict(),
            "note": "The new configuration applies to subsequent requests.",
        }

    @app.post("/api/agent/config/rollback")
    def agent_config_rollback(
        payload: AgentConfigRollbackRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_config_admin(access)
        configuration = agent_config_or_503()
        try:
            saved = configuration.rollback(
                payload.version,
                actor=access.principal_id,
                note=payload.note,
            )
        except AgentConfigError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "available": True,
            "saved": saved.to_dict(),
            "active": configuration.active().to_dict(),
        }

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
        if runtime.platform is not None:
            decision = runtime.platform.guardrails.inspect(message)
            if not decision.allowed:
                LOGGER.warning(
                    "Blocked chat input by guardrails: %s", ",".join(decision.reasons)
                )
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "This message was blocked by the safety guardrails. "
                        "Rephrase the VPN support question and try again."
                    ),
                )
        session = session_for(
            session_id=request.session_id,
            demo_mode=request.demo_mode,
            access=access,
        )
        demo_mode = session.demo_mode
        session.demo_mode = demo_mode
        request_id = new_request_id()
        turn_id = new_turn_id()
        trace = begin_studio_trace(
            access,
            session_id=session.id,
            request_id=request_id,
            turn_id=turn_id,
        )
        try:
            if trace is not None:
                trace.record_stage(
                    "validation",
                    output_summary=(
                        "Message, authentication, rate limit, and input "
                        "guardrails validated before graph execution."
                    ),
                    metadata={
                        "message_chars": len(message),
                        "guardrails_checked": runtime.platform is not None,
                        "demo_mode": bool(demo_mode),
                        "session_id": session.id,
                    },
                )
        except Exception:
            pass
        return StreamingResponse(
            _stream_turn(
                runtime,
                session,
                message,
                demo_mode,
                access,
                request_id=request_id,
                turn_id=turn_id,
                store=store,
                trace=trace,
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

    @app.post("/api/chat/resume")
    def chat_resume(
        request: ResumeRequest, http_request: Request
    ) -> StreamingResponse:
        """Resume a graph interrupted for human approval.

        Only an administrator may decide and resume. The graph re-verifies the
        approval record against the exact tool and arguments before executing
        the side effect.
        """

        access = resolve_access(http_request)
        enforce_rate_limit(access)
        require_admin(access)
        services = platform_or_503()
        try:
            approval = services.approvals.get(
                request.approval_id, tenant_id=access.tenant_id
            )
        except ApprovalNotFound as exc:
            raise HTTPException(status_code=404, detail="Approval not found.") from exc
        graph_key = f"graph:{request.session_id}:"
        if not approval.idempotency_key.startswith(graph_key):
            raise HTTPException(
                status_code=403,
                detail="This approval does not belong to the requested session.",
            )
        session = store.get(request.session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        if (
            session.access_fingerprint
            and session.access_fingerprint != access.fingerprint()
        ):
            raise HTTPException(
                status_code=403,
                detail="This session belongs to a different access context.",
            )
        try:
            if approval.status == "pending":
                if request.decision == "approve":
                    services.approvals.approve(
                        approval.id,
                        decided_by=access.principal_id,
                        reason=request.reason,
                        tenant_id=access.tenant_id,
                    )
                else:
                    services.approvals.reject(
                        approval.id,
                        decided_by=access.principal_id,
                        reason=request.reason,
                        tenant_id=access.tenant_id,
                    )
            elif approval.status != (
                "approved" if request.decision == "approve" else "rejected"
            ):
                raise ApprovalError(
                    f"approval is already {approval.status}; it cannot be resumed "
                    f"as {request.decision}"
                )
        except ApprovalError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        services.audit.record(
            actor=access.principal_id,
            action=f"chat.resume.{request.decision}",
            resource=approval.id,
            outcome=approval.status,
            detail={"tool": approval.tool, "session_id": request.session_id},
        )
        pending = services.approvals.list_for_session(
            request.session_id,
            status="pending",
            limit=50,
            tenant_id=access.tenant_id,
        )
        decisions = []
        for item in pending:
            decision = request.decision if item.id == approval.id else "reject"
            decisions.append(
                {
                    "approval_id": item.id,
                    "decision": decision,
                    "reason": (
                        request.reason
                        if item.id == approval.id
                        else "Not approved in this resume request."
                    ),
                }
            )
        if not any(item["approval_id"] == approval.id for item in decisions):
            decisions.append(
                {
                    "approval_id": approval.id,
                    "decision": request.decision,
                    "reason": request.reason,
                }
            )
        request_id = new_request_id()
        turn_id = new_turn_id()
        trace = begin_studio_trace(
            access,
            session_id=session.id,
            request_id=request_id,
            turn_id=turn_id,
        )
        return StreamingResponse(
            _stream_turn(
                runtime,
                session,
                "",
                session.demo_mode,
                access,
                request_id=request_id,
                turn_id=turn_id,
                store=store,
                resume={"decisions": decisions},
                trace=trace,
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

    def jobs_or_503() -> Any:
        services = platform_or_503()
        if services.jobs is None:
            raise HTTPException(
                status_code=503, detail="Background jobs are not configured."
            )
        return services.jobs

    @app.get("/api/platform/catalog")
    def platform_catalog(http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        services = platform_or_503()
        catalog = services.capabilities(tenant_id=access.tenant_id)
        catalog["contract_version"] = CONTRACT_VERSION
        catalog["mcp"] = {
            "protocol_version": "2024-11-05",
            "server": "nexus-tools",
            "endpoint": "/api/platform/mcp",
            "external": (
                services.mcp.status()
                if services.mcp is not None
                else {"configured": False, "tool_count": 0, "errors": {}}
            ),
        }
        catalog["access"] = {
            "is_admin": "admin" in set(access.acl_tags),
        }
        return _json_safe(catalog)

    @app.post("/api/platform/orchestrate")
    def platform_orchestrate(
        request: OrchestrateRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        services = platform_or_503()
        if services.orchestrator is None:
            raise HTTPException(
                status_code=503, detail="Specialist orchestration is not configured."
            )
        if request.agent and request.agent not in services.orchestrator.agents:
            raise HTTPException(status_code=404, detail="Specialist not found.")
        session = store.get(request.session_id)
        if (
            session is not None
            and session.access_fingerprint
            and session.access_fingerprint != access.fingerprint()
        ):
            raise HTTPException(
                status_code=403,
                detail="This session belongs to a different access context.",
            )
        run = services.consult(
            request.message,
            access=access,
            session_id=request.session_id,
            specialists=request.specialists,
            agent=request.agent,
        )
        services.audit.record(
            actor=access.principal_id,
            action="agent.consult.http",
            resource=run.agent or "unrouted",
            outcome="success" if not run.failures else "partial",
            detail={
                "session_id": request.session_id,
                "delegated_to": list(run.delegated_to),
                "failures": len(run.failures),
            },
        )
        return _json_safe(run.public())

    @app.get("/api/platform/evaluation")
    def platform_evaluation(http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        services = platform_or_503()
        return _json_safe(services.evaluation_report())

    @app.post("/api/platform/llm/complete")
    def platform_llm_complete(
        request: LLMCompleteRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        require_admin(access)
        services = platform_or_503()
        if services.llm is None:
            raise HTTPException(
                status_code=503, detail="LLM execution is not configured."
            )
        messages = [
            {
                "role": str(message.get("role") or "user")[:20],
                "content": str(message.get("content") or ""),
            }
            for message in request.messages
        ]
        try:
            result = services.complete_llm(
                request.task,
                messages,
                access=access,
                cache_scope=request.cache_scope,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )
        except ProviderBudgetExceeded as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except ProviderConfigurationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ProviderUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return _json_safe(result)

    # -- durable background jobs ------------------------------------------
    @app.get("/api/platform/jobs")
    def platform_jobs(
        http_request: Request,
        status: Optional[str] = None,
        kind: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_admin(access)
        jobs = jobs_or_503()
        try:
            items = jobs.list(access, status=status, kind=kind, limit=limit)
        except JobValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _json_safe(
            {
                "items": [job.public() for job in items],
                "summary": jobs.summary(access),
                "kinds": jobs.kinds(),
            }
        )

    @app.post("/api/platform/jobs", status_code=202)
    def submit_platform_job(
        request: JobSubmitRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        require_admin(access)
        jobs = jobs_or_503()
        try:
            job = jobs.submit(
                request.kind,
                request.payload,
                access=access,
                idempotency_key=request.idempotency_key,
                max_attempts=request.max_attempts,
            )
        except JobValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _json_safe(job.public())

    @app.get("/api/platform/jobs/{job_id}")
    def get_platform_job(job_id: str, http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_admin(access)
        jobs = jobs_or_503()
        try:
            job = jobs.get(job_id, access)
        except JobNotFound as exc:
            raise HTTPException(status_code=404, detail="Job not found.") from exc
        return _json_safe(job.public())

    @app.post("/api/platform/jobs/{job_id}/cancel")
    def cancel_platform_job(job_id: str, http_request: Request) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_admin(access)
        jobs = jobs_or_503()
        try:
            job = jobs.cancel(job_id, access)
        except JobNotFound as exc:
            raise HTTPException(status_code=404, detail="Job not found.") from exc
        except JobConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _json_safe(job.public())

    @app.post("/api/platform/jobs/{job_id}/retry")
    def retry_platform_job(
        job_id: str,
        http_request: Request,
        request: Optional[JobRetryRequest] = None,
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_admin(access)
        jobs = jobs_or_503()
        try:
            job = jobs.retry(
                job_id,
                access,
                max_attempts=request.max_attempts if request else None,
            )
        except JobNotFound as exc:
            raise HTTPException(status_code=404, detail="Job not found.") from exc
        except JobConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _json_safe(job.public())

    @app.get("/api/platform/approvals")
    def platform_approvals(
        http_request: Request, status: Optional[str] = None, limit: int = 50
    ) -> Dict[str, Any]:
        access = resolve_access(http_request)
        require_admin(access)
        services = platform_or_503()
        approvals = services.approvals.list(
            status=status, limit=limit, tenant_id=access.tenant_id
        )
        return _json_safe(
            {
                "items": [approval.public() for approval in approvals],
                "summary": services.approvals.summary(tenant_id=access.tenant_id),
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
                    approval_id,
                    decided_by=access.principal_id,
                    reason=request.reason,
                    tenant_id=access.tenant_id,
                )
            else:
                approval = services.approvals.reject(
                    approval_id,
                    decided_by=access.principal_id,
                    reason=request.reason,
                    tenant_id=access.tenant_id,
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
