"""Typed tool contract, execution policy, and error taxonomy.

The production graph keeps its existing permission and idempotency rules. This
module adds a small, testable execution layer around each tool call:

* read-only tools may be retried once on transient failures;
* side-effect tools are never retried automatically;
* every call records its error category, attempt count, and duration.

The durable idempotency ledger still lives in graph state; M7 will move it into
the checkpointer/database. The in-process policy here is intentionally additive
so existing graph behavior is preserved.
"""

from __future__ import annotations

import concurrent.futures
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field

from .rag.access import (
    AccessContextError,
    RetrievalAuthorizationError,
    RetrievalConfigurationError,
    RetrievalError,
    RetrievalPermanentError,
    RetrievalProgrammingError,
    RetrievalSchemaError,
    RetrievalTimeoutError,
    RetrievalTransientError,
    RetrievalValidationError,
)


class ToolKind(str, Enum):
    READ_ONLY = "read_only"
    SIDE_EFFECT = "side_effect"


class ErrorCategory(str, Enum):
    VALIDATION = "validation"
    PERMISSION = "permission"
    NOT_FOUND = "not_found"
    DUPLICATE = "duplicate"
    TIMEOUT = "timeout"
    TRANSIENT = "transient"
    INTERNAL = "internal"
    UNKNOWN = "unknown"


RETRYABLE_CATEGORIES = frozenset(
    {ErrorCategory.TIMEOUT, ErrorCategory.TRANSIENT}
)


@dataclass(frozen=True)
class ToolPolicy:
    """Execution policy for one tool."""

    name: str
    kind: ToolKind
    timeout_seconds: float = 8.0
    max_retries: int = 0
    requires_consent: bool = False
    description: str = ""

    @property
    def retryable(self) -> bool:
        return self.max_retries > 0


SIDE_EFFECT_TOOL_NAMES = {
    "create_support_ticket",
    "check_vpn_user",
    "update_ticket",
    "provision_vpn_user",
}

# Business consent is enforced by the graph guard; this table documents which
# side effects require a prior explicit consent turn.
_CONSENT_TOOLS = {"check_vpn_user", "provision_vpn_user"}


def tool_policy(tool_name: str) -> ToolPolicy:
    """Return the execution policy for a known or custom tool."""

    if tool_name in SIDE_EFFECT_TOOL_NAMES:
        return ToolPolicy(
            name=tool_name,
            kind=ToolKind.SIDE_EFFECT,
            timeout_seconds=20.0,
            max_retries=0,
            requires_consent=tool_name in _CONSENT_TOOLS,
        )
    if tool_name == "search_vpn_knowledge_base":
        return ToolPolicy(
            name=tool_name,
            kind=ToolKind.READ_ONLY,
            timeout_seconds=8.0,
            max_retries=1,
        )
    # Injected test/custom tools keep the old single-attempt behavior unless a
    # caller supplies an explicit policy.
    return ToolPolicy(
        name=tool_name,
        kind=ToolKind.READ_ONLY,
        timeout_seconds=8.0,
        max_retries=0,
    )


def classify_exception(exc: BaseException) -> ErrorCategory:
    """Map an exception to a stable, user-safe error category."""

    # Retrieval failures have a dedicated taxonomy. Authorization and access
    # context failures are permission errors; invalid requests are validation
    # errors. None of them may be retried automatically.
    if isinstance(exc, (AccessContextError, RetrievalAuthorizationError)):
        return ErrorCategory.PERMISSION
    if isinstance(exc, RetrievalTimeoutError):
        return ErrorCategory.TIMEOUT
    if isinstance(exc, RetrievalTransientError):
        return ErrorCategory.TRANSIENT
    if isinstance(exc, RetrievalValidationError):
        return ErrorCategory.VALIDATION
    if isinstance(exc, RetrievalPermanentError):
        return ErrorCategory.PERMISSION
    if isinstance(
        exc,
        (
            RetrievalConfigurationError,
            RetrievalSchemaError,
            RetrievalProgrammingError,
        ),
    ):
        return ErrorCategory.INTERNAL
    if isinstance(exc, RetrievalError):
        return ErrorCategory.INTERNAL

    if isinstance(exc, (TimeoutError, concurrent.futures.TimeoutError)):
        return ErrorCategory.TIMEOUT
    if isinstance(exc, PermissionError):
        return ErrorCategory.PERMISSION
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return ErrorCategory.VALIDATION
    if isinstance(exc, FileNotFoundError):
        return ErrorCategory.NOT_FOUND

    message = f"{type(exc).__name__}: {exc}".casefold()
    if any(token in message for token in ("not found", "no ticket", "unknown tool")):
        return ErrorCategory.NOT_FOUND
    if any(
        token in message
        for token in (
            "timeout",
            "timed out",
            "rate limit",
            "429",
            "temporar",
            "unavailable",
            "connection reset",
            "connection refused",
            "try again",
        )
    ):
        return ErrorCategory.TRANSIENT
    if any(token in message for token in ("permission", "forbidden", "unauthorized")):
        return ErrorCategory.PERMISSION
    return ErrorCategory.INTERNAL


class ToolResult(BaseModel):
    """Public, machine-readable result for one tool invocation."""

    turn_id: int = 0
    tool: str
    args: Dict[str, Any] = Field(default_factory=dict)
    result: str = ""
    success: bool
    kind: str = ToolKind.READ_ONLY.value
    blocked: bool = False
    skipped_duplicate: bool = False
    error_category: str = ""
    attempts: int = 0
    duration_ms: float = 0.0
    timestamp: str = ""
    timestamp_utc: str = ""
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    retrieval: Dict[str, Any] = Field(default_factory=dict)
    authorization: Dict[str, Any] = Field(default_factory=dict)


@dataclass
class ToolRun:
    """Internal outcome of a policy-controlled tool execution."""

    value: str = ""
    success: bool = False
    error: Optional[BaseException] = None
    category: ErrorCategory = ErrorCategory.UNKNOWN
    attempts: int = 0
    timed_out: bool = False
    uncertain: bool = False
    duration_ms: float = 0.0
    kind: ToolKind = ToolKind.READ_ONLY
    artifact: Any = None


def _split_tool_output(value: Any) -> tuple[str, Any]:
    """Return human-readable content plus an optional tool artifact."""

    if isinstance(value, tuple) and len(value) == 2:
        content, artifact = value
    elif hasattr(value, "content") and hasattr(value, "artifact"):
        content, artifact = value.content, value.artifact
    else:
        content, artifact = value, None
    if content is None:
        content = ""
    return str(content), artifact


def _invoke_once(
    tool: Any,
    args: Dict[str, Any],
    timeout: float,
    tool_call_id: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Any:
    def call() -> Any:
        runner = getattr(tool, "run", None)
        if callable(runner):
            kwargs: Dict[str, Any] = {}
            if tool_call_id:
                kwargs["tool_call_id"] = tool_call_id
            if config is not None:
                kwargs["config"] = config
            return runner(args, **kwargs)
        if config is not None:
            return tool.invoke(args, config=config)
        return tool.invoke(args)

    if timeout <= 0:
        return call()

    # A timed-out tool may still be running.  The thread is a daemon so a hung
    # side effect cannot block process shutdown, and the caller records the
    # operation as uncertain instead of retrying it.
    outcome: Dict[str, Any] = {}

    def target() -> None:
        try:
            outcome["value"] = call()
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            outcome["error"] = exc

    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TimeoutError(
            f"tool exceeded the {timeout:g}s execution budget"
        )
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


def execute_tool(
    tool: Any,
    args: Dict[str, Any],
    *,
    policy: Optional[ToolPolicy] = None,
    tool_call_id: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> ToolRun:
    """Execute a tool under its policy and classify any failure.

    ``config`` carries the trusted request context (including retrieval access)
    into the tool. Identity is never accepted from the model-provided ``args``.
    """

    policy = policy or tool_policy(getattr(tool, "name", "tool"))
    started = time.perf_counter()
    last_error: Optional[BaseException] = None
    category = ErrorCategory.UNKNOWN
    timed_out = False

    for attempt in range(1, policy.max_retries + 2):
        try:
            value = _invoke_once(
                tool,
                args,
                policy.timeout_seconds,
                tool_call_id=tool_call_id,
                config=config,
            )
            content, artifact = _split_tool_output(value)
            return ToolRun(
                value=content,
                success=True,
                category=ErrorCategory.UNKNOWN,
                attempts=attempt,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                kind=policy.kind,
                artifact=artifact,
            )
        except BaseException as exc:  # noqa: BLE001 - classify all tool failures
            last_error = exc
            category = classify_exception(exc)
            timed_out = category is ErrorCategory.TIMEOUT
            if category not in RETRYABLE_CATEGORIES or attempt > policy.max_retries:
                break
            # A side-effecting call is never retried, even if a caller supplied
            # an overly permissive policy. The original call may still be
            # running or may already have changed the external system.
            if policy.kind is ToolKind.SIDE_EFFECT:
                break

    return ToolRun(
        success=False,
        error=last_error,
        category=category,
        attempts=min(policy.max_retries + 1, attempt),
        timed_out=timed_out,
        uncertain=timed_out and policy.kind is ToolKind.SIDE_EFFECT,
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
        kind=policy.kind,
    )


def validate_tool_results(records: Sequence[Dict[str, Any]]) -> list[ToolResult]:
    """Validate raw graph tool records against the public schema."""

    return [ToolResult.model_validate(record) for record in records]
