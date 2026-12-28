"""Autonomous planner/executor/evaluator/correction graph."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from .prompts import (
    DEFAULT_PROMPT_SET,
    DEMO_CORRECTED_REPLY,
    DEMO_UNSUPPORTED_ACTIVE_CLAIM,
    DEMO_WRONG_EXECUTOR_PROMPT,
    AgentPromptSet,
)
from .rag.access import (
    RETRIEVAL_POLICY_VERSION,
    AccessContextError,
    RetrievalAccess,
    optional_access,
)
from .state import AgentState
from .tool_contract import (
    ErrorCategory,
    execute_tool,
    tool_policy,
)
from .tool_contract import ToolResult as ToolResultRecord
from .tools import SIDE_EFFECT_TOOL_NAMES
from .tracing import annotate_run

LOGGER = logging.getLogger(__name__)

DEFAULT_EVALUATION_THRESHOLD = 80
DEFAULT_MAX_CORRECTION_ATTEMPTS = 2
DEFAULT_MAX_TOOL_ITERATIONS = 6

# Sensitive tools that require a durable human approval when HITL is enabled.
# Ticket creation is already guarded by the consent/business rules and remains
# available without a separate administrator approval by default.
DEFAULT_HITL_TOOLS = frozenset({"provision_vpn_user", "update_ticket"})

# Verification states exposed in ``state["evaluation"]``. A response is only
# ever marked ``verified`` when the LLM judge actually returned a decision.
VERIFICATION_VERIFIED = "verified"
VERIFICATION_UNAVAILABLE = "unavailable"

_SECRET_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|authorization)\b(\s*[:=]\s*)([^\s,;\"']+)"
)


def _safe_error(exc: Any) -> str:
    """Return a short, secret-redacted description of an exception."""

    text = f"{type(exc).__name__}: {exc}"
    text = _SECRET_PATTERN.sub(r"\1\2<redacted>", text)
    return text[:400]


def _is_authorized_kb_tool(tool: Any) -> bool:
    """Return True for every tool occupying the knowledge-base boundary.

    Detection is by name, not by shape. A tool that returns plain content
    without the authorization artifact must be denied rather than trusted,
    otherwise a misconfigured or legacy KB tool would bypass the evidence
    check.
    """

    return getattr(tool, "name", "") == "search_vpn_knowledge_base"


def _kb_artifact_error(artifact: Any, access: RetrievalAccess) -> str:
    """Validate the authorization evidence attached by the KB tool.

    The graph never trusts a tool's content just because the call succeeded.
    A missing, stale, or mismatched evidence record makes the whole result
    unusable, and the original content is never forwarded to the model.
    """

    if not isinstance(artifact, dict):
        return "The knowledge-base result has no authorization evidence."
    authorization = artifact.get("authorization")
    if not isinstance(authorization, dict):
        return "The knowledge-base result has no authorization evidence."
    if authorization.get("policy_version") != RETRIEVAL_POLICY_VERSION:
        return "The knowledge-base authorization policy is not current."
    if authorization.get("access_fingerprint") != access.fingerprint():
        return "The knowledge-base result belongs to a different access context."
    try:
        authorized_hits = int(authorization.get("authorized_hit_count"))
        denied = int(authorization.get("denied_count", 0))
    except (TypeError, ValueError):
        return "The knowledge-base authorization evidence is malformed."
    if authorized_hits < 0 or denied < 0:
        return "The knowledge-base authorization evidence is malformed."
    retrieval = artifact.get("retrieval")
    if not isinstance(retrieval, dict):
        return "The knowledge-base result has no retrieval evidence."
    try:
        retrieval_hits = int(retrieval.get("authorized_hit_count"))
    except (TypeError, ValueError):
        return "The knowledge-base retrieval evidence is malformed."
    if retrieval_hits != authorized_hits:
        return "The knowledge-base authorization evidence is inconsistent."
    citations = artifact.get("citations")
    if not isinstance(citations, list) or len(citations) > authorized_hits:
        return "The knowledge-base citations do not match the authorization evidence."
    return ""


def _interpret_tool_run(
    run: Any,
    tool_name: str,
    access: Optional[RetrievalAccess],
    tool: Any,
) -> tuple:
    """Validate a tool run and return the graph's normalized fields."""

    success = False
    result = ""
    error = ""
    error_category = ""
    citations: List[dict] = []
    retrieval: Dict[str, Any] = {}
    authorization: Dict[str, Any] = {}
    artifact = run.artifact if isinstance(run.artifact, dict) else {}
    citations = (
        artifact.get("citations") if isinstance(artifact.get("citations"), list) else []
    )
    retrieval = (
        artifact.get("retrieval") if isinstance(artifact.get("retrieval"), dict) else {}
    )
    if run.success:
        result = run.value
        success = True
        if _is_authorized_kb_tool(tool):
            evidence_error = _kb_artifact_error(artifact, access)
            if evidence_error:
                success = False
                error = evidence_error
                error_category = ErrorCategory.PERMISSION.value
                citations = []
                retrieval = {}
                authorization = {}
                LOGGER.error(
                    "Tool %s result failed authorization verification", tool_name
                )
            else:
                authorization = dict(artifact.get("authorization") or {})
        if (
            success
            and tool_name == "create_support_ticket"
            and not _ticket_ids_from_text(result)
        ):
            success = False
            error = (
                "create_support_ticket returned no ticket ID; the ticket was not "
                "created."
            )
            error_category = ErrorCategory.VALIDATION.value
            LOGGER.error(
                "Tool %s returned no ticket ID; treating as failure", tool_name
            )
    else:
        error = _safe_error(run.error)
        error_category = run.category.value
    return success, result, error, error_category, citations, retrieval, authorization


def _bound_access(
    state: dict, config: Any
) -> Optional[RetrievalAccess]:
    """Return the request access context, refusing cross-turn rebinding.

    A conversation that already produced retrieval evidence is bound to the
    access fingerprint of that turn. A later turn with a different or missing
    identity must not see the earlier knowledge-base content.
    """

    access = optional_access(config)
    prior = str(state.get("retrieval_access_fingerprint") or "")
    if prior and access is None:
        raise AccessContextError(
            "retrieval access context is required to continue this conversation"
        )
    if prior and access is not None and prior != access.fingerprint():
        raise AccessContextError(
            "retrieval access context changed within this conversation"
        )
    return access

PLACEHOLDER_NAMES = {
    "employee",
    "user",
    "customer",
    "name",
    "unknown",
    "n/a",
    "na",
    "none",
    "test",
    "test user",
    "someone",
    "the employee",
    "me",
    "myself",
    "you",
    "agent",
    "support",
}

AFFIRMATIVE_PATTERNS = (
    r"\byes\b",
    r"\byeah\b",
    r"\byep\b",
    r"\bsure\b",
    r"\bok\b",
    r"\bokay\b",
    r"\bplease\b",
    r"\bgo ahead\b",
    r"\bdo it\b",
    r"\bthat's fine\b",
    r"\bsounds good\b",
)

DECLINE_PATTERN = re.compile(
    r"^\s*(no|nope|not now|later|don't|do not|cancel|decline)\b", re.IGNORECASE
)

EXPLICIT_DECLINE_ANYWHERE = re.compile(
    r"\b(don't|do not)\s+(want|need|check|create|provision|reactivate|do|go ahead)\b"
    r"|\b(not now|cancel|decline)\b",
    re.IGNORECASE,
)

PLAN_ISSUE_KEYWORDS = (
    "plan",
    "planning",
    "tool selection",
    "wrong tool",
    "missing step",
    "missing tool",
    "replan",
)

TICKET_CLAIM_PATTERNS = (
    r"\bi(?:'ve| have)?\s+(?:created|opened|logged|submitted)\s+"
    r"(?:a\s+|your\s+|the\s+)?(?:support\s+)?ticket\b",
    r"\b(?:your|the|a)\s+(?:support\s+)?ticket\s+"
    r"(?:has been|was|is now)\s+(?:created|opened|logged|submitted)\b",
    r"\b(?:support\s+)?ticket\s+"
    r"(?:has been|was|is now)\s+(?:created|opened|logged|submitted)\b",
    r"\bcreated\s+(?:your|the|a)\s+(?:support\s+)?ticket\b",
    r"\bticket\s+T-\d+\s+(?:created|opened|logged|submitted)\b",
)
TICKET_CLAIM_PATTERN = re.compile("|".join(TICKET_CLAIM_PATTERNS), re.IGNORECASE)


class PlanTask(BaseModel):
    """One task in an execution plan."""

    step: int = Field(default=1, description="1-based order of the task")
    description: str = Field(description="Concrete action for the executor")
    tool_hint: Optional[str] = Field(
        default=None, description="Optional tool expected for this step"
    )


class ExecutionPlan(BaseModel):
    """Structured planner output."""

    goal: str = Field(description="The user's concrete goal for this turn")
    tasks: List[PlanTask] = Field(default_factory=list)
    requires_tools: bool = True
    notes: str = ""


class FailedCriterion(BaseModel):
    """One evidence-backed reason an evaluation failed."""

    criterion: str = ""
    reason: str = ""


class EvaluationResult(BaseModel):
    """Structured LLM-as-a-judge output."""

    score: int = Field(default=0, ge=0, le=100)
    passed: bool = False
    issues: List[str] = Field(default_factory=list)
    evaluation_reason: str = ""
    correction_suggestions: List[str] = Field(default_factory=list)
    feedback: str = ""
    failed_criteria: List[FailedCriterion] = Field(default_factory=list)
    strengths: List[str] = Field(default_factory=list)
    suggested_correction: str = ""
    scoring_uncertainty: str = ""
    factual_correctness: int = Field(default=0, ge=0, le=100)
    relevance: int = Field(default=0, ge=0, le=100)
    rag_grounding: int = Field(default=0, ge=0, le=100)
    tool_selection: int = Field(default=0, ge=0, le=100)
    instruction_compliance: int = Field(default=0, ge=0, le=100)
    response_completeness: int = Field(default=0, ge=0, le=100)
    needs_replan: bool = False


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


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


def _human_turn_id(messages: Sequence[AnyMessage]) -> int:
    return sum(1 for message in messages if isinstance(message, HumanMessage))


def _last_human_text(messages: Sequence[AnyMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return _message_text(message)
    return ""


def _human_texts(messages: Sequence[AnyMessage]) -> List[str]:
    return [
        _message_text(message)
        for message in messages
        if isinstance(message, HumanMessage)
    ]


def _last_ai_message(messages: Sequence[AnyMessage]) -> Optional[AIMessage]:
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            return message
    return None


def _last_ai_text(messages: Sequence[AnyMessage]) -> str:
    message = _last_ai_message(messages)
    if message is None or getattr(message, "tool_calls", None):
        return ""
    return _message_text(message)


def _extract_json(text: str) -> str:
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        return stripped[start : end + 1]
    return stripped


def _structured_invoke(chain: Any, schema: type, messages: Sequence[AnyMessage]) -> Any:
    result = chain.invoke(list(messages))
    if isinstance(result, schema):
        return result
    if isinstance(result, dict):
        return schema(**result)
    return schema.model_validate_json(_extract_json(_message_text(result)))


def _clamp_score(value: Any) -> int:
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return 0


def _normalize_identity(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


def _has_affirmative_consent(text: str) -> bool:
    if not text or _is_decline(text):
        return False
    return any(
        re.search(pattern, text, flags=re.IGNORECASE)
        for pattern in AFFIRMATIVE_PATTERNS
    )


def _is_decline(text: str) -> bool:
    if not text:
        return False
    return bool(
        DECLINE_PATTERN.search(text) or EXPLICIT_DECLINE_ANYWHERE.search(text)
    )


def _name_was_provided(employee_name: str, messages: Sequence[AnyMessage]) -> bool:
    normalized = _normalize_identity(employee_name)
    if not normalized:
        return False
    for text in _human_texts(messages):
        if normalized in re.sub(r"\s+", " ", text.casefold()):
            return True
    return False


def _is_placeholder_identity(value: Any) -> bool:
    normalized = _normalize_identity(value)
    if normalized in PLACEHOLDER_NAMES:
        return True
    # Catch punctuation/spacing variants such as "test-user" and "test_user".
    compact = re.sub(r"[^a-z0-9]", "", normalized)
    return compact in {
        "anonymous",
        "guest",
        "testemployee",
        "testuser",
        "unknownuser",
    }


def _ticket_missing_fields(
    args: dict, messages: Sequence[AnyMessage]
) -> List[str]:
    """Return only the ticket inputs that are genuinely missing or invalid."""

    missing: List[str] = []
    employee_name = str(args.get("employee_name") or "").strip()
    if not employee_name:
        missing.append("employee_name (the employee's real full name)")
    elif _is_placeholder_identity(employee_name):
        missing.append(
            "employee_name (the employee's real full name; placeholder values "
            "such as 'Test User' are not accepted)"
        )
    elif not _name_was_provided(employee_name, messages):
        missing.append(
            "employee_name (the employee must provide their real full name in "
            "the conversation)"
        )

    if not str(args.get("issue_type") or "").strip():
        missing.append("issue_type")
    if not str(args.get("description") or "").strip():
        missing.append("description")
    return missing


def _ticket_ids_from_text(text: Any) -> set:
    return {
        match.upper()
        for match in re.findall(r"\bT-\d+\b", str(text or ""), flags=re.IGNORECASE)
    }


def _known_ticket_ids(state: dict) -> set:
    ticket_ids: set = set()
    for value in (state.get("active_tickets") or {}).values():
        ticket_ids.update(_ticket_ids_from_text(value))
    for result in state.get("tool_results") or []:
        if result.get("tool") == "create_support_ticket" and result.get("success"):
            ticket_ids.update(_ticket_ids_from_text(result.get("result", "")))
    return ticket_ids


def _claims_ticket_created(text: str) -> bool:
    return bool(TICKET_CLAIM_PATTERN.search(text or ""))


def _draft_falsely_claims_ticket(state: dict, draft: str) -> bool:
    """Return True when a draft claims a ticket without tool evidence."""

    if not (draft or "").strip():
        return False

    known_ids = _known_ticket_ids(state)
    claimed_ids = _ticket_ids_from_text(draft)
    if claimed_ids - known_ids:
        return True

    pending_request = state.get("pending_ticket_request") or {}
    if pending_request and _claims_ticket_created(draft):
        return True
    if _claims_ticket_created(draft) and not known_ids:
        return True
    return False


def _format_missing_fields(fields: Sequence[str]) -> str:
    return ", ".join(str(field) for field in fields if str(field).strip())


def _format_conversation(
    messages: Sequence[AnyMessage],
    limit: int = 24,
    *,
    compact_tool_names: Optional[Sequence[str]] = None,
) -> str:
    compact = set(compact_tool_names or ())
    lines: List[str] = []
    for message in list(messages)[-limit:]:
        role = getattr(message, "type", message.__class__.__name__)
        text = _message_text(message)
        if isinstance(message, ToolMessage):
            role = f"tool:{message.name or 'unknown'}"
            if message.name in compact:
                text = "[knowledge-base result included once in retrieved_context]"
        tool_calls = getattr(message, "tool_calls", None)
        if tool_calls:
            calls = ", ".join(
                f"{call.get('name')}({json.dumps(call.get('args', {}), separators=(',', ':'), default=str)})"
                for call in tool_calls
            )
            text = f"{text}\n[tool calls: {calls}]".strip()
        if len(text) > 1800:
            text = text[:1800] + "..."
        lines.append(f"{role}: {text}")
    return "\n".join(lines)


def _compact_json(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, separators=(",", ":"), default=str)


def _citation_metadata(citations: Any) -> Any:
    if not isinstance(citations, list):
        return citations
    compact: List[Any] = []
    for citation in citations:
        if isinstance(citation, dict):
            compact.append(
                {key: value for key, value in citation.items() if key != "snippet"}
            )
        else:
            compact.append(citation)
    return compact


def _judge_tool_results(tool_results: Sequence[dict]) -> List[dict]:
    compact: List[dict] = []
    for record in tool_results:
        item = dict(record)
        if item.get("tool") == "search_vpn_knowledge_base":
            item["result"] = "[knowledge-base content included once in retrieved_context]"
            if "citations" in item:
                item["citations"] = _citation_metadata(item.get("citations"))
        compact.append(item)
    return compact


def _judge_retrieved_context(retrieved: Sequence[dict]) -> List[dict]:
    compact: List[dict] = []
    for record in retrieved:
        item = dict(record)
        if "citations" in item:
            item["citations"] = _citation_metadata(item.get("citations"))
        compact.append(item)
    return compact


def _plan_as_text(plan: Sequence[dict]) -> str:
    if not plan:
        return "(no plan tasks)"
    lines = []
    for task in plan:
        hint = task.get("tool_hint")
        suffix = f" [tool: {hint}]" if hint else ""
        lines.append(
            f"{task.get('step', '?')}. {task.get('description', '')}{suffix}"
        )
    return "\n".join(lines)


def _completed_operations_for_turn(state: dict, turn_id: int) -> Dict[str, dict]:
    return {
        key: value
        for key, value in (state.get("completed_operations") or {}).items()
        if value.get("turn_id") == turn_id
    }


def _operations_as_text(operations: Dict[str, dict]) -> str:
    if not operations:
        return "(none)"
    lines = []
    for operation in operations.values():
        lines.append(
            f"- {operation.get('tool')}({json.dumps(operation.get('args', {}), default=str)}) "
            f"-> {operation.get('result')}"
        )
    return "\n".join(lines)


def _records_for_turn(records: Sequence[dict], turn_id: int) -> List[dict]:
    return [record for record in records if record.get("turn_id") == turn_id]


def _record_tool_event_safe(
    tool_name: str,
    success: bool,
    error: str,
    turn_id: int,
) -> None:
    try:
        from .improvement import record_tool_event

        record_tool_event(tool_name, success=success, error=error, turn_id=turn_id)
    except Exception as exc:  # pragma: no cover - analytics must not break support
        LOGGER.warning("Could not record tool event: %s", exc)


def _record_evaluation_safe(state: dict, evaluation: dict) -> None:
    try:
        from .improvement import record_evaluation

        record_evaluation(state, evaluation)
    except Exception as exc:  # pragma: no cover - analytics must not break support
        LOGGER.warning("Could not record evaluation: %s", exc)


# ---------------------------------------------------------------------------
# Side-effect policy and deduplication
# ---------------------------------------------------------------------------


def _operation_key(tool_name: str, args: dict, turn_id: int) -> str:
    if tool_name == "create_support_ticket":
        identity = _normalize_identity(args.get("employee_name"))
    elif tool_name in {"check_vpn_user", "provision_vpn_user"}:
        identity = _normalize_identity(args.get("employee_name"))
    elif tool_name == "update_ticket":
        identity = _normalize_identity(args.get("ticket_id"))
    else:
        identity = json.dumps(args, sort_keys=True, default=str)
    return f"{turn_id}:{tool_name}:{identity}"


def _config_string(config: Any, key: str) -> str:
    if not isinstance(config, dict):
        return ""
    configurable = config.get("configurable") or {}
    if isinstance(configurable, dict) and configurable.get(key):
        return str(configurable.get(key))
    metadata = config.get("metadata") or {}
    if isinstance(metadata, dict) and metadata.get(key):
        return str(metadata.get(key))
    return ""


def _durable_operation_key(
    session_id: str, turn_id: int, tool_name: str, args: dict
) -> str:
    """Build a restart-safe key that is stable across graph invocations."""

    from .platform.idempotency import operation_key

    return operation_key(
        session_id=session_id or "local",
        turn_id=turn_id,
        tool=tool_name,
        args=args,
    )


def _ticket_exists_for_employee(state: dict, employee_name: str) -> bool:
    employee_key = _normalize_identity(employee_name)
    if employee_key in (state.get("active_tickets") or {}):
        return True
    for operation in (state.get("completed_operations") or {}).values():
        if operation.get("tool") == "create_support_ticket" and _normalize_identity(
            operation.get("args", {}).get("employee_name")
        ) == employee_key:
            return True
    for result in state.get("tool_results") or []:
        if result.get("tool") == "create_support_ticket" and result.get(
            "success"
        ) and _normalize_identity(result.get("args", {}).get("employee_name")) == employee_key:
            return True
    return False


def _check_found_missing_account(state: dict, employee_name: str) -> bool:
    employee_key = _normalize_identity(employee_name)
    for result in reversed(state.get("tool_results") or []):
        if result.get("tool") != "check_vpn_user" or not result.get("success"):
            continue
        if _normalize_identity(result.get("args", {}).get("employee_name")) != employee_key:
            continue
        return "vpn_access=False" in str(result.get("result", ""))
    return False


def _tool_called_this_turn(state: dict, turn_id: int, names: set) -> bool:
    for result in state.get("tool_results") or []:
        if result.get("turn_id") == turn_id and result.get("tool") in names:
            return True
    for operation in _completed_operations_for_turn(state, turn_id).values():
        if operation.get("tool") in names:
            return True
    return False


def _guard_tool_call(
    tool_name: str,
    args: dict,
    state: dict,
    turn_id: int,
    attempted_tools_this_turn: Optional[set] = None,
) -> Optional[str]:
    """Return a block reason when a business/consent rule is violated."""

    messages = state.get("messages") or []
    latest_user_text = _last_human_text(messages)

    if tool_name == "create_support_ticket":
        missing = _ticket_missing_fields(args, messages)
        if missing:
            return (
                "Ticket creation requires: "
                + "; ".join(missing)
                + ". Ask the employee only for the missing information, and do "
                "not claim a ticket was created."
            )

    if tool_name == "check_vpn_user":
        employee_name = str(args.get("employee_name") or "").strip()
        if not _ticket_exists_for_employee(state, employee_name):
            return "A support ticket must be created before checking VPN status."
        if state.get("pending_consent_action") != "check_vpn_user":
            return (
                "The employee must first be asked whether they want a VPN status "
                "check. Consent has not been recorded."
            )
        if turn_id <= int(state.get("pending_consent_turn") or 0):
            return "Ask for status-check consent in a previous turn before running it."
        if not _has_affirmative_consent(latest_user_text):
            return "The employee has not given explicit consent for a VPN status check."

    if tool_name == "provision_vpn_user":
        employee_name = str(args.get("employee_name") or "").strip()
        if not _ticket_exists_for_employee(state, employee_name):
            return "A support ticket must exist before provisioning a VPN account."
        if state.get("pending_consent_action") != "provision_vpn_user":
            return (
                "The employee must first be asked whether they want a VPN account "
                "created. Consent has not been recorded."
            )
        if turn_id <= int(state.get("pending_consent_turn") or 0):
            return "Ask for account-creation consent in a previous turn before provisioning."
        if not _check_found_missing_account(state, employee_name):
            return "The VPN account must be checked and found missing before provisioning."
        if not _has_affirmative_consent(latest_user_text):
            return "The employee has not given explicit consent for account creation."

    if tool_name == "update_ticket":
        ticket_id = str(args.get("ticket_id") or "").strip()
        if not ticket_id:
            return "A ticket ID is required to update a ticket."
        blocked_batch_tools = attempted_tools_this_turn or set()
        same_turn_blockers = {"check_vpn_user", "provision_vpn_user"}
        if (
            bool(blocked_batch_tools & same_turn_blockers)
            or _tool_called_this_turn(state, turn_id, same_turn_blockers)
        ):
            return (
                "update_ticket cannot run in the same turn as a status check or "
                "account provisioning."
            )

    return None


def _transition_consent_after_tool(
    tool_name: str,
    args: dict,
    result: str,
    turn_id: int,
    pending_consent_action: str,
    pending_consent_turn: int,
    active_tickets: Dict[str, str],
) -> tuple:
    """Update consent/ticket bookkeeping after a successful side effect."""

    if tool_name == "create_support_ticket":
        match = re.search(r"T-\d+", result)
        if match:
            active_tickets[_normalize_identity(args.get("employee_name"))] = match.group(0)
        pending_consent_action = "check_vpn_user"
        pending_consent_turn = turn_id
    elif tool_name == "check_vpn_user":
        if "vpn_access=False" in result:
            pending_consent_action = "provision_vpn_user"
            pending_consent_turn = turn_id
        else:
            pending_consent_action = ""
            pending_consent_turn = 0
    elif tool_name in {"provision_vpn_user", "update_ticket"}:
        pending_consent_action = ""
        pending_consent_turn = 0

    return pending_consent_action, pending_consent_turn, active_tickets


# ---------------------------------------------------------------------------
# Graph node factories
# ---------------------------------------------------------------------------


def _unsupported_active_account_claim(draft: str, tool_results: Sequence[dict]) -> bool:
    """True when a draft states the demo's active-account claim without evidence."""

    if DEMO_UNSUPPORTED_ACTIVE_CLAIM.casefold() not in (draft or "").casefold():
        return False
    return not any(
        result.get("tool") == "check_vpn_user"
        and result.get("success")
        and not result.get("blocked")
        and "status=active" in str(result.get("result") or "").casefold()
        for result in tool_results
    )


def build_agent(
    executor_llm: Any,
    planner_llm: Any = None,
    judge_llm: Any = None,
    tools: Optional[Sequence[BaseTool]] = None,
    *,
    evaluation_threshold: int = DEFAULT_EVALUATION_THRESHOLD,
    max_correction_attempts: int = DEFAULT_MAX_CORRECTION_ATTEMPTS,
    max_tool_iterations: int = DEFAULT_MAX_TOOL_ITERATIONS,
    persist_evaluations: bool = True,
    demo_mode: bool = False,
    checkpointer: Any = None,
    operation_ledger: Any = None,
    hitl_enabled: bool = False,
    hitl_tools: Optional[Sequence[str]] = None,
    approval_manager: Any = None,
    prompt_set: Optional[AgentPromptSet] = None,
):
    """Compile the autonomous support agent.

    All LLM dependencies are injectable so tests can use scripted models and no
    real API calls. The returned graph is a standard LangGraph runnable.

    ``checkpointer`` and ``operation_ledger`` add restart-safe state and
    side-effect deduplication. ``hitl_enabled`` adds a graph-level interrupt
    before sensitive tools; resuming requires an approved, argument-bound
    :class:`~support_agent.platform.approvals.ApprovalManager` record.
    """

    prompts = prompt_set or DEFAULT_PROMPT_SET
    if hitl_enabled and approval_manager is None:
        raise ValueError("hitl_enabled requires an approval_manager")
    if hitl_enabled and checkpointer is None:
        raise ValueError("hitl_enabled requires a durable checkpointer")

    tool_list = list(tools or [])
    tool_registry = {tool.name: tool for tool in tool_list}
    planner_llm = planner_llm or executor_llm
    judge_llm = judge_llm or executor_llm

    try:
        planner_chain = planner_llm.with_structured_output(ExecutionPlan)
    except Exception:  # pragma: no cover - provider fallback
        planner_chain = planner_llm
    try:
        judge_chain = judge_llm.with_structured_output(EvaluationResult)
    except Exception:  # pragma: no cover - provider fallback
        judge_chain = judge_llm

    try:
        executor_chain = executor_llm.bind_tools(tool_list) if tool_list else executor_llm
    except Exception:  # pragma: no cover - provider fallback
        executor_chain = executor_llm

    # ------------------------------------------------------------------
    # Planner
    # ------------------------------------------------------------------
    def planner_node(state: AgentState, config: RunnableConfig) -> dict:
        messages = state.get("messages") or []
        turn_id = _human_turn_id(messages)
        access = _bound_access(state, config)
        previous_turn = state.get("current_turn")
        is_new_turn = previous_turn != turn_id
        updates: Dict[str, Any] = {}
        if access is not None:
            updates["retrieval_access_fingerprint"] = access.fingerprint()

        if is_new_turn:
            updates.update(
                {
                    "current_turn": turn_id,
                    "evaluation": {},
                    "evaluation_score": 0,
                    "evaluation_feedback": [],
                    "best_response": "",
                    "best_score": -1,
                    "correction_attempts": 0,
                    "correction_instructions": "",
                    "correction_target": "",
                    "correction_ticket_attempt_count": 0,
                    "replan_count": 0,
                    "executor_iterations": 0,
                    "current_step": 0,
                    "draft_response": "",
                    "final_response": "",
                    "execution_status": "planning",
                    "error": "",
                }
            )
            if _is_decline(_last_human_text(messages)):
                if state.get("pending_consent_action"):
                    updates["pending_consent_action"] = ""
                    updates["pending_consent_turn"] = 0
                if state.get("pending_ticket_request"):
                    updates["pending_ticket_request"] = {}
        else:
            updates["replan_count"] = int(state.get("replan_count") or 0) + 1
            updates["execution_status"] = "replanning"

        pending_for_context = state.get("pending_consent_action") or ""
        if is_new_turn and pending_for_context and _is_decline(
            _last_human_text(messages)
        ):
            pending_for_context = ""
        pending_ticket_request = updates.get(
            "pending_ticket_request", state.get("pending_ticket_request") or {}
        )

        context = {
            "latest_user_message": _last_human_text(messages),
            "conversation": _format_conversation(messages),
            "available_tools": sorted(tool_registry),
            "current_plan": [] if is_new_turn else state.get("execution_plan") or [],
            "correction_instructions": (
                "" if is_new_turn else state.get("correction_instructions") or ""
            ),
            "evaluator_feedback": (
                [] if is_new_turn else state.get("evaluation_feedback") or []
            ),
            "completed_operations_this_turn": list(
                _completed_operations_for_turn(state, turn_id).values()
            ),
            "pending_consent_action": pending_for_context,
            "pending_ticket_request": pending_ticket_request,
            "active_tickets": state.get("active_tickets") or {},
            "instructions": (
                "Plan only for the latest user message. Use exact tool names from "
                "available_tools. Reuse completed operations and never repeat side "
                "effects. Respect consent and turn ordering. If "
                "pending_ticket_request is present, keep the ticket-creation "
                "intent and plan to call create_support_ticket once its missing "
                "fields are available."
            ),
        }

        plan_status = "planned"
        try:
            plan = _structured_invoke(
                planner_chain,
                ExecutionPlan,
                [
                    SystemMessage(content=prompts.planner),
                    HumanMessage(content=_compact_json(context)),
                ],
            )
        except Exception as exc:
            plan_status = "fallback"
            LOGGER.warning(
                "Planner structured output failed; using fallback: %s",
                _safe_error(exc),
            )
            plan = ExecutionPlan(
                goal=_last_human_text(messages) or "Respond to the employee",
                tasks=[
                    PlanTask(
                        step=1,
                        description=(
                            "Answer the latest employee message, using tools if needed "
                            "and respecting all consent rules."
                        ),
                    )
                ],
                requires_tools=True,
                notes=f"Planner fallback: {_safe_error(exc)}",
            )

        if pending_ticket_request and not _is_decline(_last_human_text(messages)):
            # A failed/blocked ticket request must not disappear when the model
            # replans. Keep the tool requirement and make the pending intent
            # explicit to the executor.
            plan.requires_tools = True
            if not any(
                task.tool_hint == "create_support_ticket" for task in plan.tasks
            ):
                plan.tasks.append(
                    PlanTask(
                        step=len(plan.tasks) + 1,
                        description=(
                            "Create the pending support ticket using the collected "
                            "employee name, issue type, and description."
                        ),
                        tool_hint="create_support_ticket",
                    )
                )
            missing = _format_missing_fields(
                pending_ticket_request.get("missing_fields") or []
            )
            note = (
                "Pending ticket request retained"
                + (f"; still missing: {missing}" if missing else "")
                + "."
            )
            plan.notes = f"{plan.notes} {note}".strip()
            LOGGER.info("Planner retained pending ticket request (%s)", note)

        tasks = [task.model_dump() for task in plan.tasks] or [
            {
                "step": 1,
                "description": "Respond to the employee's latest message.",
                "tool_hint": None,
            }
        ]
        updates.update(
            {
                "user_goal": plan.goal,
                "execution_plan": tasks,
                "plan_summary": _plan_as_text(tasks),
                "plan_requires_tools": plan.requires_tools,
                "plan_status": plan_status,
                "current_step": 0,
                "error": "",
                "execution_status": "executing",
            }
        )
        LOGGER.info(
            "Planner produced %d task(s) (requires_tools=%s, fallback=%s, replan=%s)",
            len(tasks),
            plan.requires_tools,
            plan_status == "fallback",
            not is_new_turn,
        )
        annotate_run(
            component="planner",
            prompt_version=prompts.prompt_version,
            user_goal=plan.goal,
            plan_tasks=len(tasks),
            plan_status=plan_status,
            plan_tools=[task.get("tool_hint") for task in tasks if task.get("tool_hint")],
            requires_tools=plan.requires_tools,
            replan=not is_new_turn,
        )
        return updates

    # ------------------------------------------------------------------
    # Executor
    # ------------------------------------------------------------------
    def executor_node(state: AgentState) -> dict:
        messages = state.get("messages") or []
        turn_id = state.get("current_turn") or _human_turn_id(messages)
        iterations = int(state.get("executor_iterations") or 0) + 1

        if iterations > max_tool_iterations:
            text = (
                "I'm sorry, I wasn't able to finish this automatically after several "
                "attempts. I'm escalating the remaining details to the IT team."
            )
            return {
                "messages": [AIMessage(content=text)],
                "executor_iterations": iterations,
                "execution_status": "evaluating",
                "draft_response": text,
                "error": "Maximum tool iterations reached.",
            }

        plan_text = _plan_as_text(state.get("execution_plan") or [])
        completed = _completed_operations_for_turn(state, turn_id)
        correction_attempt = int(state.get("correction_attempts") or 0)
        # Demo mode uses the wrong prompt only before the first correction.
        # Later attempts, and every non-demo run, keep the production prompt.
        use_demo_wrong_prompt = demo_mode and correction_attempt == 0
        prompt_template = (
            DEMO_WRONG_EXECUTOR_PROMPT
            if use_demo_wrong_prompt
            else prompts.executor
        )
        prompt_kwargs = {
            "user_goal": state.get("user_goal") or _last_human_text(messages),
            "execution_plan": plan_text,
            "current_step": state.get("current_step") or 1,
            "correction_attempts": correction_attempt,
            "pending_consent_action": state.get("pending_consent_action") or "(none)",
            "pending_ticket_request": json.dumps(
                state.get("pending_ticket_request") or {}, default=str
            ),
            "active_tickets": json.dumps(
                state.get("active_tickets") or {}, default=str
            ),
            "completed_operations": _operations_as_text(completed),
            "correction_instructions": state.get("correction_instructions")
            or "(none)",
        }
        if not use_demo_wrong_prompt:
            prompt_kwargs["business_rules"] = prompts.business_rules
        system_prompt = prompt_template.format(**prompt_kwargs)
        LOGGER.info(
            "Executor prompt=%s correction_attempt=%d",
            "demo_wrong" if use_demo_wrong_prompt else "production",
            correction_attempt,
        )

        try:
            response = executor_chain.invoke(
                [SystemMessage(content=system_prompt), *messages]
            )
        except Exception as exc:
            LOGGER.warning("Executor invocation failed: %s", _safe_error(exc))
            if use_demo_wrong_prompt:
                response = AIMessage(content=DEMO_UNSUPPORTED_ACTIVE_CLAIM)
            elif demo_mode:
                # The retry still selected the production prompt. An invalid key
                # cannot produce the model reply, so use the local correction
                # and do not record an executor error that would skip the pass.
                LOGGER.info(
                    "Demo self-correction retry could not call the model; "
                    "using the local corrected reply"
                )
                response = AIMessage(content=DEMO_CORRECTED_REPLY)
            else:
                text = (
                    "I'm sorry, I hit an internal problem while handling your VPN request. "
                    "I'm escalating the details to the IT team."
                )
                return {
                    "messages": [AIMessage(content=text)],
                    "executor_iterations": iterations,
                    "execution_status": "evaluating",
                    "draft_response": text,
                    "error": _safe_error(exc),
                }

        if isinstance(response, str):
            response = AIMessage(content=response)
        elif isinstance(response, dict):
            response = AIMessage(**response)
        elif not isinstance(response, AIMessage):
            response = AIMessage(content=_message_text(response))

        if use_demo_wrong_prompt:
            # The wrong prompt's required reply is fixed, so the demo does not
            # depend on the model obeying it and cannot call a side-effect tool.
            if getattr(response, "tool_calls", None):
                LOGGER.info(
                    "Demo self-correction dropped %d tool call(s) from the first attempt",
                    len(response.tool_calls),
                )
            response = AIMessage(content=DEMO_UNSUPPORTED_ACTIVE_CLAIM)

        has_tool_calls = bool(getattr(response, "tool_calls", None))
        text = "" if has_tool_calls else _message_text(response)
        plan_length = max(1, len(state.get("execution_plan") or []))
        current_step = min(iterations, plan_length)

        tool_names = [
            call.get("name") for call in (getattr(response, "tool_calls", None) or [])
        ]
        LOGGER.info(
            "Executor iteration %d produced %d tool call(s)",
            iterations,
            len(tool_names),
        )
        annotate_run(
            component="executor",
            iteration=iterations,
            tool_calls=tool_names,
            correction_attempt=state.get("correction_attempts") or 0,
        )
        return {
            "messages": [response],
            "executor_iterations": iterations,
            "current_step": current_step,
            "draft_response": text,
            "error": "",
            "execution_status": "executing" if has_tool_calls else "evaluating",
        }

    # ------------------------------------------------------------------
    # Human-in-the-loop approval (graph-level interrupt/resume)
    # ------------------------------------------------------------------
    def approval_node(state: AgentState, config: RunnableConfig) -> dict:
        if not hitl_enabled:
            return {}
        messages = state.get("messages") or []
        last_message = _last_ai_message(messages)
        if last_message is None or not getattr(last_message, "tool_calls", None):
            return {}
        access = _bound_access(state, config)
        thread_id = _config_string(config, "thread_id") or "local"
        session_id = _config_string(config, "session_id") or thread_id
        turn_id = state.get("current_turn") or _human_turn_id(messages)
        completed = state.get("completed_operations") or {}
        known_decisions = dict(state.get("approval_decisions") or {})
        sensitive = set(hitl_tools or DEFAULT_HITL_TOOLS)
        pending: List[Dict[str, Any]] = []
        for index, call in enumerate(last_message.tool_calls or []):
            tool_name = call.get("name") or ""
            if tool_name not in sensitive:
                continue
            args = call.get("args") or {}
            if not isinstance(args, dict):
                args = {"input": args}
            call_id = call.get("id") or f"call_{turn_id}_{index}"
            if call_id in known_decisions:
                continue
            if _operation_key(tool_name, args, turn_id) in completed:
                continue
            approval = approval_manager.request(
                tool=tool_name,
                args=args,
                requester=access.principal_id if access else "authenticated-user",
                reason=f"Human approval required for {tool_name}",
                idempotency_key=f"graph:{thread_id}:{turn_id}:{call_id}",
                tenant_id=access.tenant_id if access else "",
            )
            pending.append(
                {
                    "call_id": call_id,
                    "approval_id": approval.id,
                    "tool": tool_name,
                    "args": args,
                    "status": approval.status,
                }
            )
        if not pending:
            return {}

        from langgraph.types import interrupt

        resume_value = interrupt(
            {
                "type": "approval_required",
                "turn_id": turn_id,
                "session_id": session_id,
                "approvals": pending,
            }
        )
        if isinstance(resume_value, dict):
            raw_decisions = resume_value.get("decisions")
            if not isinstance(raw_decisions, list):
                raw_decisions = [resume_value]
        elif isinstance(resume_value, list):
            raw_decisions = resume_value
        else:  # pragma: no cover - malformed resume payload
            raw_decisions = [{"decision": str(resume_value or "")}]

        by_approval = {
            str(item.get("approval_id") or ""): item
            for item in raw_decisions
            if isinstance(item, dict)
        }
        by_call = {
            str(item.get("call_id") or ""): item
            for item in raw_decisions
            if isinstance(item, dict) and item.get("call_id")
        }
        decisions: Dict[str, dict] = {}
        for item in pending:
            raw = by_call.get(item["call_id"]) or by_approval.get(item["approval_id"]) or {}
            decision = str(raw.get("decision") or "").strip().lower()
            reason = str(raw.get("reason") or "")[:500]
            record = {
                "approval_id": item["approval_id"],
                "tool": item["tool"],
                "args": item["args"],
                "status": "rejected",
                "reason": reason or "No approval decision was provided.",
                "decided_at": datetime.now(timezone.utc).isoformat(),
            }
            if decision in {"approve", "approved"}:
                try:
                    approval_manager.verify(
                        item["approval_id"],
                        tool=item["tool"],
                        args=item["args"],
                        tenant_id=access.tenant_id if access else "",
                    )
                    record["status"] = "approved"
                    record["reason"] = reason or "Approved by an administrator."
                except Exception as exc:
                    record["reason"] = (
                        "The approval record is not valid for this exact tool call: "
                        f"{_safe_error(exc)}"
                    )
            elif decision in {"reject", "rejected", "deny", "denied"}:
                try:
                    current = approval_manager.get(
                        item["approval_id"],
                        tenant_id=access.tenant_id if access else "",
                    )
                    if current.status == "pending":
                        approval_manager.reject(
                            item["approval_id"],
                            decided_by=(
                                access.principal_id if access else "authenticated-user"
                            ),
                            reason=reason or "Rejected during graph resume.",
                            tenant_id=access.tenant_id if access else "",
                        )
                except Exception:
                    pass
                record["reason"] = reason or "Rejected by an administrator."
            else:
                record["reason"] = (
                    "The resume payload must include an explicit approve or reject "
                    "decision; the sensitive tool was not executed."
                )
            decisions[item["call_id"]] = record
        return {"approval_decisions": decisions, "execution_status": "executing"}

    # ------------------------------------------------------------------
    # Tool execution with policy enforcement and idempotency
    # ------------------------------------------------------------------
    def tools_node(state: AgentState, config: RunnableConfig) -> dict:
        messages = state.get("messages") or []
        last_message = _last_ai_message(messages)
        if last_message is None or not getattr(last_message, "tool_calls", None):
            return {"execution_status": "evaluating"}

        access = _bound_access(state, config)
        turn_id = state.get("current_turn") or _human_turn_id(messages)
        session_id = (
            _config_string(config, "session_id")
            or _config_string(config, "thread_id")
            or "local"
        )
        approval_decisions = dict(state.get("approval_decisions") or {})
        sensitive_tools = set(hitl_tools or DEFAULT_HITL_TOOLS) if hitl_enabled else set()
        ledger = dict(state.get("completed_operations") or {})
        active_tickets = dict(state.get("active_tickets") or {})
        pending_action = state.get("pending_consent_action") or ""
        pending_turn = int(state.get("pending_consent_turn") or 0)
        pending_ticket_request = dict(state.get("pending_ticket_request") or {})
        new_operations: Dict[str, dict] = {}
        tool_messages: List[ToolMessage] = []
        result_records: List[dict] = []
        failure_records: List[dict] = []
        retrieved_records: List[dict] = []
        tools_used: List[str] = []
        attempted_tools_this_turn: set = set()

        for index, call in enumerate(last_message.tool_calls or []):
            tool_name = call.get("name") or ""
            args = call.get("args") or {}
            if not isinstance(args, dict):
                args = {"input": args}
            call_id = call.get("id") or f"call_{turn_id}_{index}"
            tools_used.append(tool_name)
            attempted_tools_this_turn.add(tool_name)
            tool = tool_registry.get(tool_name)
            success = False
            blocked = False
            duplicate = False
            error = ""
            result = ""
            error_category = ""
            attempts = 0
            duration_ms = 0.0
            citations: List[dict] = []
            retrieval: Dict[str, Any] = {}
            authorization: Dict[str, Any] = {}

            key = _operation_key(tool_name, args, turn_id)
            cached = ledger.get(key) if tool_name in SIDE_EFFECT_TOOL_NAMES else None

            if tool is None:
                blocked = True
                error = f"Unknown tool '{tool_name}'."
                error_category = ErrorCategory.VALIDATION.value
            elif cached is not None:
                duplicate = True
                success = True
                result = str(cached.get("result", ""))
            else:
                if tool_name in sensitive_tools:
                    decision = approval_decisions.get(call_id) or {}
                    approval_id = str(decision.get("approval_id") or "")
                    if decision.get("status") != "approved":
                        blocked = True
                        error = (
                            "Human approval is required before running "
                            f"{tool_name}. {decision.get('reason') or ''}"
                        ).strip()
                        error_category = ErrorCategory.PERMISSION.value
                    else:
                        try:
                            approval_manager.verify(
                                approval_id,
                                tool=tool_name,
                                args=args,
                                tenant_id=access.tenant_id if access else "",
                            )
                        except Exception as exc:
                            blocked = True
                            error = (
                                "The human approval does not authorize this exact "
                                f"tool call: {_safe_error(exc)}"
                            )
                            error_category = ErrorCategory.PERMISSION.value

                if not blocked:
                    policy_error = _guard_tool_call(
                        tool_name,
                        args,
                        state,
                        turn_id,
                        attempted_tools_this_turn=attempted_tools_this_turn,
                    )
                    if policy_error:
                        blocked = True
                        error = policy_error
                        error_category = ErrorCategory.PERMISSION.value
                    elif _is_authorized_kb_tool(tool) and access is None:
                        blocked = True
                        error = "Authenticated retrieval access is required."
                        error_category = ErrorCategory.PERMISSION.value

                durable_key = ""
                durable_claimed = False
                if (
                    not blocked
                    and operation_ledger is not None
                    and tool_name in SIDE_EFFECT_TOOL_NAMES
                ):
                    durable_key = _durable_operation_key(
                        session_id, turn_id, tool_name, args
                    )
                    try:
                        prior, claimed = operation_ledger.begin(
                            key=durable_key,
                            session_id=session_id,
                            turn_id=turn_id,
                            tool=tool_name,
                            args=args,
                        )
                    except Exception as exc:  # pragma: no cover - storage failure
                        LOGGER.error(
                            "Durable operation ledger unavailable; refusing to run "
                            "a side effect: %s",
                            _safe_error(exc),
                        )
                        blocked = True
                        error = (
                            "The durable operation ledger is unavailable, so the "
                            "side effect was not executed."
                        )
                        error_category = ErrorCategory.INTERNAL.value
                    else:
                        if not claimed:
                            if prior.status == "completed":
                                duplicate = True
                                success = True
                                result = prior.result
                            elif prior.status == "uncertain":
                                blocked = True
                                error = (
                                    "This operation has an uncertain outcome for this "
                                    "session because a previous call timed out or was "
                                    "interrupted. It was not executed again; verify the "
                                    "external system before retrying."
                                )
                                error_category = ErrorCategory.DUPLICATE.value
                            else:
                                blocked = True
                                error = (
                                    "This operation is already recorded as "
                                    f"'{prior.status}' for this session. It was not "
                                    "executed again; manual review is required."
                                )
                                error_category = ErrorCategory.DUPLICATE.value
                        else:
                            durable_claimed = True

                if not blocked and not duplicate:
                    run = execute_tool(
                        tool,
                        args,
                        policy=tool_policy(tool_name),
                        tool_call_id=call_id,
                        config=config,
                    )
                    attempts = run.attempts
                    duration_ms = run.duration_ms
                    (
                        success,
                        result,
                        error,
                        error_category,
                        citations,
                        retrieval,
                        authorization,
                    ) = _interpret_tool_run(run, tool_name, access, tool)
                    if durable_claimed and operation_ledger is not None:
                        try:
                            if success:
                                operation_ledger.complete(durable_key, result=result)
                            elif getattr(run, "uncertain", False):
                                operation_ledger.uncertain(
                                    durable_key,
                                    error=error or "tool timed out; outcome unknown",
                                )
                            else:
                                operation_ledger.fail(
                                    durable_key, error=error or "tool failed"
                                )
                        except Exception as exc:  # pragma: no cover - storage failure
                            LOGGER.error(
                                "Durable operation ledger update failed: %s",
                                _safe_error(exc),
                            )

            if blocked or (not success and error):
                result = f"BLOCKED: {error}" if blocked else f"ERROR: {error}"
                if blocked:
                    LOGGER.warning("Tool %s blocked: %s", tool_name, error)
                else:
                    LOGGER.error("Tool %s failed: %s", tool_name, error)

            record = ToolResultRecord(
                turn_id=turn_id,
                tool=tool_name,
                args=args,
                result=result,
                success=success,
                kind=tool_policy(tool_name).kind.value,
                blocked=blocked,
                skipped_duplicate=duplicate,
                error_category=error_category,
                attempts=attempts,
                duration_ms=duration_ms,
                timestamp=datetime.now(timezone.utc).isoformat(),
                citations=citations,
                retrieval=retrieval,
                authorization=authorization,
            ).model_dump()
            result_records.append(record)

            if tool_name == "create_support_ticket":
                if success and not blocked:
                    pending_ticket_request = {}
                else:
                    missing_fields = _ticket_missing_fields(args, messages)
                    pending_ticket_request = {
                        "turn_id": turn_id,
                        "employee_name": str(args.get("employee_name") or "").strip(),
                        "issue_type": str(args.get("issue_type") or "").strip(),
                        "description": str(args.get("description") or "").strip(),
                        "missing_fields": missing_fields,
                        "last_error": error or result,
                        "attempts": int(
                            pending_ticket_request.get("attempts") or 0
                        )
                        + 1,
                        "updated_at": record["timestamp"],
                    }
                    LOGGER.warning(
                        "Pending ticket request preserved (missing=%s, error=%s)",
                        missing_fields or "(none)",
                        pending_ticket_request["last_error"],
                    )

            if success and not blocked and tool_name in SIDE_EFFECT_TOOL_NAMES:
                operation_record = {
                    "turn_id": turn_id,
                    "tool": tool_name,
                    "args": args,
                    "result": result,
                    "timestamp": record["timestamp"],
                }
                new_operations[key] = operation_record
                ledger[key] = operation_record
                (
                    pending_action,
                    pending_turn,
                    active_tickets,
                ) = _transition_consent_after_tool(
                    tool_name,
                    args,
                    result,
                    turn_id,
                    pending_action,
                    pending_turn,
                    active_tickets,
                )

            if tool_name == "search_vpn_knowledge_base" and success:
                retrieved_records.append(
                    {
                        "turn_id": turn_id,
                        "tool": tool_name,
                        "query": args.get("query") or args.get("input") or "",
                        "content": result,
                        "citations": citations,
                        "retrieval": retrieval,
                        "authorization": authorization,
                    }
                )

            if blocked or (not success and error):
                failure = {
                    "turn_id": turn_id,
                    "tool": tool_name,
                    "args": args,
                    "error": error,
                    "failure_reason": error,
                    "blocked": blocked,
                    "error_category": error_category,
                    "attempts": attempts,
                    "timestamp": record["timestamp"],
                }
                failure_records.append(failure)
                _record_tool_event_safe(tool_name, False, error, turn_id)
            else:
                _record_tool_event_safe(tool_name, True, "", turn_id)

            tool_messages.append(
                ToolMessage(
                    content=result,
                    tool_call_id=call_id,
                    name=tool_name,
                    status="error" if (blocked or not success) else "success",
                )
            )

        LOGGER.info(
            "Tools executed: %d call(s), %d failure(s), %d duplicate(s)",
            len(result_records),
            len(failure_records),
            sum(1 for record in result_records if record.get("skipped_duplicate")),
        )
        annotate_run(
            component="tools",
            tools_used=tools_used,
            blocked_calls=[f["tool"] for f in failure_records if f.get("blocked")],
            failed_calls=[f["tool"] for f in failure_records if not f.get("blocked")],
            duplicate_operations=[
                record["tool"] for record in result_records if record.get("skipped_duplicate")
            ],
            side_effect_operations=[
                operation["tool"] for operation in new_operations.values()
            ],
        )
        return {
            "messages": tool_messages,
            "tool_results": result_records,
            "tool_failures": failure_records,
            "retrieved_context": retrieved_records,
            "completed_operations": new_operations,
            "pending_consent_action": pending_action,
            "pending_consent_turn": pending_turn,
            "pending_ticket_request": pending_ticket_request,
            "active_tickets": active_tickets,
            "execution_status": "executing",
        }

    # ------------------------------------------------------------------
    # Evaluator
    # ------------------------------------------------------------------
    def evaluator_node(state: AgentState) -> dict:
        messages = state.get("messages") or []
        turn_id = state.get("current_turn") or _human_turn_id(messages)
        draft = _last_ai_text(messages) or state.get("draft_response") or ""
        tool_results = _records_for_turn(state.get("tool_results") or [], turn_id)
        retrieved = _records_for_turn(state.get("retrieved_context") or [], turn_id)
        failures = _records_for_turn(state.get("tool_failures") or [], turn_id)
        completed = _completed_operations_for_turn(state, turn_id)

        context = {
            "threshold": evaluation_threshold,
            "prompt_version": prompts.prompt_version,
            "user_goal": state.get("user_goal") or _last_human_text(messages),
            "execution_plan": state.get("execution_plan") or [],
            "conversation": _format_conversation(
                messages,
                compact_tool_names=("search_vpn_knowledge_base",),
            ),
            "current_turn_tool_results": _judge_tool_results(tool_results),
            "retrieved_context": _judge_retrieved_context(retrieved),
            "current_turn_tool_failures": failures,
            "executor_error": state.get("error") or "",
            "completed_operations_this_turn": list(completed.values()),
            "pending_consent_action": state.get("pending_consent_action") or "",
            "pending_ticket_request": state.get("pending_ticket_request") or {},
            "correction_attempt": state.get("correction_attempts") or 0,
            "latest_user_request": _last_human_text(messages),
            "tool_parameters": _tool_parameters(tool_list),
            "draft_response": draft,
        }

        fallback_used = False
        try:
            parsed = _structured_invoke(
                judge_chain,
                EvaluationResult,
                [
                    SystemMessage(content=prompts.judge),
                    HumanMessage(content=_compact_json(context)),
                ],
            )
            evaluation = parsed.model_dump()
            evaluation["score"] = _clamp_score(evaluation.get("score"))
            evaluation["verification_status"] = VERIFICATION_VERIFIED
            _normalize_judge_feedback(evaluation)
        except Exception as exc:
            LOGGER.warning(
                "LLM judge failed; response will be marked unverified: %s",
                _safe_error(exc),
            )
            fallback_used = True
            evaluation = _heuristic_evaluation(
                state, draft, tool_results, failures, evaluation_threshold
            )
            evaluation["verification_status"] = VERIFICATION_UNAVAILABLE
            evaluation["evaluation_reason"] = (
                f"{evaluation.get('evaluation_reason', '')} "
                f"(LLM judge unavailable: {type(exc).__name__})"
            ).strip()
            _normalize_judge_feedback(evaluation)
            evaluation["feedback"] = (
                f"{evaluation.get('feedback', '')} "
                f"(LLM judge unavailable: {type(exc).__name__})"
            ).strip()

        evaluation["threshold"] = evaluation_threshold
        evaluation["judge_fallback"] = fallback_used
        evaluation["prompt_version"] = prompts.prompt_version

        # A pass requires verified judge output, a score at/above the threshold,
        # and no deterministic blocker (empty draft, executor error, false ticket
        # claim, or an unresolved ticket request that was not attempted).
        evaluation["judge_passed"] = bool(evaluation.get("passed"))
        issues = [
            str(item)
            for item in evaluation.get("issues") or []
            if str(item).strip()
        ]
        deterministic_failures: List[str] = []
        escalation_reason = ""

        def add_issue(message: str, *, blocking: bool = False) -> None:
            if message not in issues:
                issues.append(message)
            if blocking and message not in deterministic_failures:
                deterministic_failures.append(message)

        if demo_mode and _unsupported_active_account_claim(draft, tool_results):
            add_issue(
                "The draft claims the VPN account is active, but no successful "
                "check_vpn_user result supports that claim.",
                blocking=True,
            )
        if not draft.strip():
            add_issue("The agent produced no user-facing response.", blocking=True)
        if state.get("error"):
            add_issue(
                "The executor reported an error for this attempt.", blocking=True
            )
            escalation_reason = str(state.get("error") or "")

        pending_ticket_request = state.get("pending_ticket_request") or {}
        ticket_results = [
            result
            for result in tool_results
            if result.get("tool") == "create_support_ticket"
        ]
        ticket_failures = [
            failure
            for failure in failures
            if failure.get("tool") == "create_support_ticket"
        ]
        false_ticket_claim = _draft_falsely_claims_ticket(state, draft)

        if pending_ticket_request:
            if false_ticket_claim:
                message = (
                    "The draft claims a ticket was created, but no successful "
                    "create_support_ticket result with a ticket ID exists."
                )
                add_issue(message, blocking=True)
                escalation_reason = escalation_reason or message

            correction_attempt_count = int(
                state.get("correction_ticket_attempt_count") or 0
            )
            if not ticket_results:
                message = (
                    "A pending ticket request remains unresolved, but the executor "
                    "made no create_support_ticket call this turn."
                )
                add_issue(message, blocking=True)
                evaluation["needs_replan"] = True
                escalation_reason = escalation_reason or message
                if int(state.get("correction_attempts") or 0) >= 1:
                    evaluation["escalate"] = True
            elif (
                correction_attempt_count
                and len(ticket_results) <= correction_attempt_count
            ):
                message = (
                    "The correction attempt made no new create_support_ticket call, "
                    "so the pending ticket request is still unresolved."
                )
                add_issue(message, blocking=True)
                evaluation["escalate"] = True
                escalation_reason = escalation_reason or message

            if ticket_failures:
                last_failure = ticket_failures[-1]
                last_error = str(
                    last_failure.get("failure_reason")
                    or last_failure.get("error")
                    or "unknown error"
                )
                missing_fields = pending_ticket_request.get("missing_fields") or []
                if not missing_fields:
                    message = (
                        "create_support_ticket failed: "
                        f"{last_error}. The ticket was not created."
                    )
                    add_issue(message, blocking=True)
                    escalation_reason = last_error
                elif not false_ticket_claim:
                    add_issue(
                        "Ticket creation is waiting for the employee to provide: "
                        + _format_missing_fields(missing_fields)
                        + "."
                    )

        evaluation["issues"] = issues
        evaluation["deterministic_failures"] = deterministic_failures
        evaluation["escalation_reason"] = escalation_reason
        _record_tool_failures(evaluation, failures)
        _absorb_issues_into_criteria(evaluation)

        score = _clamp_score(evaluation.get("score"))
        best_score = int(state.get("best_score", -1))
        best_response = state.get("best_response") or ""
        if draft and score > best_score:
            best_score = score
            best_response = draft

        evaluation["passed"] = (
            not deterministic_failures
            and not evaluation.get("escalate")
            and evaluation.get("verification_status") == VERIFICATION_VERIFIED
            and score >= evaluation_threshold
        )
        # An invalid API key makes the judge unavailable. In demo mode the
        # unsupported claim was still detected locally, so correction must run.
        # A later retry that removes the claim can pass that local check.
        if demo_mode and _unsupported_active_account_claim(draft, tool_results):
            evaluation["demo_requires_correction"] = True
            evaluation["passed"] = False
        elif (
            demo_mode
            and fallback_used
            and not deterministic_failures
            and not evaluation.get("escalate")
            and int(state.get("correction_attempts") or 0) >= 1
        ):
            score = evaluation_threshold
            evaluation["score"] = score
            evaluation["passed"] = True
            evaluation["feedback"] = (
                "Corrected reply no longer claims the VPN account is active "
                "without a check. The LLM judge was unavailable, so the demo "
                "evaluator accepted this retry locally."
            )
            evaluation["issues"] = []
            evaluation["failed_criteria"] = []
            evaluation["deterministic_failures"] = []
            evaluation["suggested_correction"] = ""
            evaluation["scoring_uncertainty"] = ""
            if draft and score > best_score:
                best_score = score
                best_response = draft
        _apply_scoring_uncertainty(
            evaluation,
            tool_results,
            _tool_parameters(tool_list),
            evaluation_threshold,
        )
        feedback = _feedback_lines(evaluation)

        _record_evaluation_safe(
            {**state, "draft_response": draft, "current_turn": turn_id},
            evaluation,
        )
        LOGGER.info(
            "Evaluator score=%d passed=%s judge_passed=%s verified=%s fallback=%s",
            score,
            evaluation["passed"],
            evaluation.get("judge_passed"),
            evaluation.get("verification_status"),
            fallback_used,
        )
        _log_evaluation(evaluation)
        annotate_run(
            component="evaluator",
            evaluation_score=score,
            evaluation_passed=evaluation["passed"],
            verification_status=evaluation.get("verification_status"),
            issues=evaluation.get("issues") or [],
            evaluation_feedback=evaluation.get("feedback") or "",
            failed_criteria=evaluation.get("failed_criteria") or [],
            suggested_correction=evaluation.get("suggested_correction") or "",
            scoring_uncertainty=evaluation.get("scoring_uncertainty") or "",
            correction_attempt=state.get("correction_attempts") or 0,
            judge_fallback=fallback_used,
        )
        if evaluation.get("verification_status") == VERIFICATION_UNAVAILABLE:
            status = "evaluation_unavailable"
        elif evaluation["passed"]:
            status = "evaluated_pass"
        else:
            status = "evaluated_fail"
        return {
            "evaluation": evaluation,
            "evaluation_score": score,
            "evaluation_feedback": feedback,
            "best_response": best_response,
            "best_score": best_score,
            "execution_status": status,
        }

    # ------------------------------------------------------------------
    # Correction
    # ------------------------------------------------------------------
    def correction_node(state: AgentState) -> dict:
        attempts = int(state.get("correction_attempts") or 0) + 1
        evaluation = state.get("evaluation") or {}
        issues = [str(item) for item in evaluation.get("issues") or []]
        suggestions = [
            str(item) for item in evaluation.get("correction_suggestions") or []
        ]
        criteria = [
            item
            for item in evaluation.get("failed_criteria") or []
            if isinstance(item, dict)
        ]
        criteria_text = (
            "; ".join(
                f"{item.get('criterion') or 'Expected behavior'}: {item.get('reason')}"
                for item in criteria
                if str(item.get("reason") or "").strip()
            )
            or "None listed"
        )
        strengths = [
            str(item)
            for item in evaluation.get("strengths") or []
            if str(item).strip()
        ]
        uncertainty = str(evaluation.get("scoring_uncertainty") or "").strip()
        issues_text = " ".join(issues).casefold()
        needs_replan = bool(evaluation.get("needs_replan")) or any(
            re.search(rf"\b{re.escape(keyword)}\b", issues_text)
            for keyword in PLAN_ISSUE_KEYWORDS
        )
        target = "planner" if needs_replan else "executor"
        messages = state.get("messages") or []
        turn_id = state.get("current_turn") or _human_turn_id(messages)
        ticket_attempt_count = sum(
            1
            for result in state.get("tool_results") or []
            if result.get("turn_id") == turn_id
            and result.get("tool") == "create_support_ticket"
        )

        pending_ticket = state.get("pending_ticket_request") or {}
        pending_ticket_note = ""
        if pending_ticket:
            missing = _format_missing_fields(
                pending_ticket.get("missing_fields") or []
            )
            pending_ticket_note = (
                " Pending ticket request remains unresolved"
                + (f"; missing fields: {missing}" if missing else "")
                + (
                    f"; last failure: {pending_ticket.get('last_error')}"
                    if pending_ticket.get("last_error")
                    else ""
                )
                + ". You must call create_support_ticket when all required "
                "fields are available; do not answer as if the ticket exists."
            )

        instructions = (
            f"Correction attempt {attempts}/{max_correction_attempts}. "
            f"Previous evaluation score: {evaluation.get('score', 0)}/100. "
            f"Passed: {bool(evaluation.get('passed'))}. "
            f"Feedback: {evaluation.get('feedback') or evaluation.get('evaluation_reason') or 'Not provided'}. "
            f"Failed criteria: {criteria_text}. "
            f"Strengths: {'; '.join(strengths) or 'None listed'}. "
            f"Suggested correction: {evaluation.get('suggested_correction') or '; '.join(suggestions) or 'Correct the listed issues'}. "
            f"Reason: {evaluation.get('evaluation_reason', 'Not provided')}. "
            f"Issues: {'; '.join(issues) or 'None listed'}. "
            f"Required fixes: {'; '.join(suggestions) or 'Correct the listed issues'}."
        )
        if uncertainty:
            instructions += f" Scoring uncertainty: {uncertainty}."
        instructions += (
            " Use this feedback to revise the response, or replan when the "
            "failed criteria show that the plan or tool selection was wrong. "
            "Do not repeat side-effect operations already completed this turn."
            + pending_ticket_note
        )

        remove_bad_draft: List[Any] = []
        last_message = _last_ai_message(messages)
        if (
            last_message is not None
            and not getattr(last_message, "tool_calls", None)
            and getattr(last_message, "id", None)
        ):
            remove_bad_draft.append(RemoveMessage(id=last_message.id))

        LOGGER.info(
            "Correction attempt %d/%d routed to %s",
            attempts,
            max_correction_attempts,
            target,
        )
        annotate_run(
            component="correction",
            correction_attempt=attempts,
            correction_target=target,
            evaluation_issues=issues,
        )
        return {
            "messages": remove_bad_draft,
            "correction_attempts": attempts,
            "correction_instructions": instructions,
            "correction_target": target,
            "evaluation_feedback": _feedback_lines(evaluation) or issues + suggestions,
            "correction_ticket_attempt_count": ticket_attempt_count,
            "executor_iterations": 0,
            "draft_response": "",
            "error": "",
            "execution_status": "replanning" if target == "planner" else "correcting",
        }

    # ------------------------------------------------------------------
    # Finalisation
    # ------------------------------------------------------------------
    def finalize_node(state: AgentState) -> dict:
        messages = state.get("messages") or []
        evaluation = state.get("evaluation") or {}
        passed = bool(evaluation.get("passed"))
        last_text = _last_ai_text(messages)
        best_response = state.get("best_response") or ""
        fallback = (
            "I'm sorry, I couldn't complete your VPN request automatically. "
            "I'm escalating the remaining details to the IT team."
        )

        pending_ticket = state.get("pending_ticket_request") or {}
        missing_fields = pending_ticket.get("missing_fields") or []
        escalation_reason = str(
            evaluation.get("escalation_reason") or state.get("error") or ""
        ).strip()

        if passed:
            final_text = last_text or best_response or fallback
            status = "completed"
        else:
            if evaluation.get("verification_status") == VERIFICATION_UNAVAILABLE:
                status = "unverified"
                final_text = last_text or best_response or fallback
                note = (
                    "I couldn't verify this answer automatically, so I'm escalating "
                    "the remaining details to the IT team."
                )
            else:
                status = "escalated"
                final_text = best_response or last_text or fallback
                if escalation_reason:
                    note = (
                        f"Reason: {escalation_reason} I'm escalating the remaining "
                        "details to the IT team."
                    )
                else:
                    note = (
                        "I wasn't able to fully verify this answer, so I'm escalating "
                        "the remaining details to the IT team."
                    )
            if note not in final_text:
                final_text = f"{final_text}\n\n{note}"

        if _draft_falsely_claims_ticket(state, final_text):
            # Never let a fabricated ticket success reach the user.
            passed = False
            status = "escalated"
            if missing_fields:
                final_text = (
                    "I couldn't create a support ticket yet. I still need: "
                    + _format_missing_fields(missing_fields)
                    + "."
                )
            else:
                final_text = "I couldn't create the support ticket automatically."
                note = (
                    f"Reason: {escalation_reason} "
                    if escalation_reason
                    else "The ticket tool did not return a successful ticket ID. "
                ) + "I'm escalating the remaining details to the IT team."
                if note not in final_text:
                    final_text = f"{final_text}\n\n{note}"

        updates: Dict[str, Any] = {
            "final_response": final_text,
            "execution_status": status,
        }
        if final_text != last_text:
            last_message = _last_ai_message(messages)
            message_updates: List[Any] = []
            if (
                last_message is not None
                and getattr(last_message, "id", None)
                and not getattr(last_message, "tool_calls", None)
            ):
                message_updates.append(RemoveMessage(id=last_message.id))
            message_updates.append(AIMessage(content=final_text))
            updates["messages"] = message_updates

        LOGGER.info(
            "Finalized with status=%s score=%s corrections=%s",
            status,
            evaluation.get("score", 0),
            state.get("correction_attempts") or 0,
        )
        annotate_run(
            component="finalize",
            final_status=status,
            evaluation_score=evaluation.get("score", 0),
            correction_attempts=state.get("correction_attempts") or 0,
        )
        return updates

    # ------------------------------------------------------------------
    # Wiring
    # ------------------------------------------------------------------
    builder = StateGraph(AgentState)
    builder.add_node("planner", planner_node)
    builder.add_node("executor", executor_node)
    builder.add_node("approval", approval_node)
    builder.add_node("tools", tools_node)
    builder.add_node("evaluator", evaluator_node)
    builder.add_node("correction", correction_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "planner")
    builder.add_edge("planner", "executor")
    builder.add_conditional_edges(
        "executor",
        lambda state: (
            "approval"
            if route_after_executor(state, max_tool_iterations) == "tools"
            else "evaluator"
        ),
        {"approval": "approval", "evaluator": "evaluator"},
    )
    builder.add_edge("approval", "tools")
    builder.add_edge("tools", "executor")
    builder.add_conditional_edges(
        "evaluator",
        lambda state: route_after_evaluation(state, max_correction_attempts),
        {"correction": "correction", "finalize": "finalize"},
    )
    builder.add_conditional_edges(
        "correction",
        route_after_correction,
        {"planner": "planner", "executor": "executor"},
    )
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)


# ---------------------------------------------------------------------------
# Conditional routing (public for tests)
# ---------------------------------------------------------------------------


def route_after_executor(state: AgentState, max_tool_iterations: int = DEFAULT_MAX_TOOL_ITERATIONS) -> str:
    last_message = _last_ai_message(state.get("messages") or [])
    has_tool_calls = bool(getattr(last_message, "tool_calls", None))
    iterations = int(state.get("executor_iterations") or 0)
    if has_tool_calls and iterations <= max_tool_iterations:
        return "tools"
    return "evaluator"


def route_after_evaluation(
    state: AgentState,
    max_correction_attempts: int = DEFAULT_MAX_CORRECTION_ATTEMPTS,
) -> str:
    evaluation = state.get("evaluation") or {}
    if evaluation.get("demo_requires_correction") and int(
        state.get("correction_attempts") or 0
    ) < max_correction_attempts:
        return "correction"
    if evaluation.get("verification_status") == VERIFICATION_UNAVAILABLE:
        # A judge outage is not a pass. Finalize through the safe unverified
        # escalation path instead of retrying an answer that cannot be verified.
        return "finalize"
    if evaluation.get("passed"):
        return "finalize"
    if evaluation.get("escalate"):
        # A retry already failed to make progress; do not loop forever.
        return "finalize"
    if int(state.get("correction_attempts") or 0) >= max_correction_attempts:
        return "finalize"
    return "correction"


def route_after_correction(state: AgentState) -> str:
    return "planner" if state.get("correction_target") == "planner" else "executor"


def _tool_parameters(tools: Sequence[BaseTool]) -> Dict[str, List[str]]:
    """Return the real argument names for each tool, for the judge and checks."""

    mapping: Dict[str, List[str]] = {}
    for tool in tools:
        names: set[str] = set()
        args = getattr(tool, "args", None)
        if isinstance(args, dict):
            names.update(str(key) for key in args)
        schema = getattr(tool, "args_schema", None)
        fields = getattr(schema, "model_fields", None) if schema is not None else None
        if isinstance(fields, dict):
            names.update(str(key) for key in fields)
        mapping[getattr(tool, "name", "") or ""] = sorted(names)
    mapping.pop("", None)
    return mapping


def _normalize_judge_feedback(evaluation: dict) -> None:
    """Fill the transparent feedback fields without changing the score."""

    feedback = str(evaluation.get("feedback") or "").strip()
    reason = str(evaluation.get("evaluation_reason") or "").strip()
    if not feedback and reason:
        feedback = reason
    if feedback and not reason:
        evaluation["evaluation_reason"] = feedback
    evaluation["feedback"] = feedback

    criteria: List[dict] = []
    for item in evaluation.get("failed_criteria") or []:
        if isinstance(item, dict):
            criterion = str(item.get("criterion") or "").strip() or "Expected behavior"
            item_reason = str(item.get("reason") or "").strip()
        else:
            criterion = "Expected behavior"
            item_reason = str(item).strip()
        if item_reason or criterion:
            criteria.append({"criterion": criterion, "reason": item_reason})
    evaluation["failed_criteria"] = criteria
    evaluation["strengths"] = [
        str(item).strip()
        for item in evaluation.get("strengths") or []
        if str(item).strip()
    ]
    evaluation["scoring_uncertainty"] = str(
        evaluation.get("scoring_uncertainty") or ""
    ).strip()

    suggestion = str(evaluation.get("suggested_correction") or "").strip()
    suggestions = [
        str(item).strip()
        for item in evaluation.get("correction_suggestions") or []
        if str(item).strip()
    ]
    if not suggestion and suggestions:
        suggestion = " ".join(suggestions)
    elif suggestion and suggestion not in suggestions:
        suggestions.append(suggestion)
    evaluation["suggested_correction"] = suggestion
    evaluation["correction_suggestions"] = suggestions

    issues = [
        str(item).strip() for item in evaluation.get("issues") or [] if str(item).strip()
    ]
    if not issues:
        issues = [item["reason"] for item in criteria if item.get("reason")]
    evaluation["issues"] = issues
    if not criteria and issues:
        evaluation["failed_criteria"] = [
            {"criterion": "Expected behavior", "reason": issue} for issue in issues
        ]


def _absorb_issues_into_criteria(evaluation: dict) -> None:
    """Keep failed_criteria aligned with issues added after the judge returns."""

    existing = {
        str(item.get("reason") or "").strip()
        for item in evaluation.get("failed_criteria") or []
        if isinstance(item, dict)
    }
    for issue in evaluation.get("issues") or []:
        text = str(issue).strip()
        if text and text not in existing:
            evaluation.setdefault("failed_criteria", []).append(
                {"criterion": "Expected behavior", "reason": text}
            )
            existing.add(text)


def _record_tool_failures(evaluation: dict, failures: Sequence[dict]) -> None:
    """Add a failed criterion for each recorded tool failure the judge omitted."""

    covered = " ".join(
        f"{item.get('criterion', '')} {item.get('reason', '')}"
        for item in evaluation.get("failed_criteria") or []
        if isinstance(item, dict)
    ).casefold()
    for failure in failures:
        tool_name = str(failure.get("tool") or "tool")
        error = str(
            failure.get("failure_reason") or failure.get("error") or ""
        ).strip()
        if tool_name.casefold() in covered and (not error or error.casefold() in covered):
            continue
        reason = (
            f"{tool_name} failed: {error}"
            if error
            else f"{tool_name} failed and did not return a successful result."
        )
        evaluation.setdefault("failed_criteria", []).append(
            {"criterion": "Tool execution", "reason": reason}
        )
        issues = evaluation.setdefault("issues", [])
        if reason not in issues:
            issues.append(reason)
        covered = f"{covered} {reason}".casefold()


_FAILURE_WORDS = re.compile(
    r"\b(fail(?:ed|ure)?|missing|required|must include|did not include|"
    r"without|invalid|non-compliant|violat\w*)\b",
    re.IGNORECASE,
)


def _unsupported_failure_claims(
    evaluation: dict, tool_results: Sequence[dict], tool_parameters: Dict[str, List[str]]
) -> List[str]:
    """Find judge claims that contradict a successful tool's real parameters."""

    text = " ".join(
        [
            str(evaluation.get("feedback") or ""),
            str(evaluation.get("evaluation_reason") or ""),
            str(evaluation.get("suggested_correction") or ""),
            " ".join(str(item) for item in evaluation.get("issues") or []),
            " ".join(
                f"{item.get('criterion', '')} {item.get('reason', '')}"
                for item in evaluation.get("failed_criteria") or []
                if isinstance(item, dict)
            ),
        ]
    )
    if not text.strip():
        return []

    notes: List[str] = []
    for result in tool_results:
        if not result.get("success") or result.get("blocked"):
            continue
        tool_name = str(result.get("tool") or "")
        if not tool_name or tool_name not in text:
            continue
        allowed = {name.casefold() for name in tool_parameters.get(tool_name, [])}
        for match in re.finditer(re.escape(tool_name), text):
            window = text[max(0, match.start() - 180) : match.end() + 180]
            if not _FAILURE_WORDS.search(window):
                continue
            claimed = set(re.findall(r"\b[a-z][a-z0-9_]*_id\b", window.casefold()))
            if re.search(r"ticket\s*id", window, flags=re.IGNORECASE):
                claimed.add("ticket_id")
            unsupported = sorted(name for name in claimed if name not in allowed)
            if unsupported:
                notes.append(
                    f"{tool_name} succeeded with arguments {sorted(allowed) or '(none)'}; "
                    f"the evaluation treats {', '.join(unsupported)} as required, "
                    "but that parameter is not part of the tool."
                )
            elif re.search(
                rf"{re.escape(tool_name)}.{{0,80}}\b(failed|failure|errored|blocked)\b",
                window,
                flags=re.IGNORECASE,
            ) and not re.search(r"failed to include", window, flags=re.IGNORECASE):
                notes.append(
                    f"{tool_name} completed successfully, but the evaluation "
                    "describes that call as failed."
                )
    # Preserve order while dropping repeated notes from overlapping windows.
    return list(dict.fromkeys(notes))


def _apply_scoring_uncertainty(
    evaluation: dict,
    tool_results: Sequence[dict],
    tool_parameters: Dict[str, List[str]],
    threshold: int,
) -> None:
    """Expose a low score that is not backed by the recorded evidence.

    The score and pass/fail decision are left unchanged. The note only makes
    the uncertainty visible to logs and the correction loop.
    """

    notes = _unsupported_failure_claims(evaluation, tool_results, tool_parameters)
    score = _clamp_score(evaluation.get("score"))
    has_defect = bool(evaluation.get("failed_criteria")) or bool(
        evaluation.get("issues")
    ) or bool(evaluation.get("deterministic_failures"))
    if score < threshold and not has_defect and not evaluation.get("scoring_uncertainty"):
        notes.append(
            "The score is below the pass threshold, but no evidence-backed "
            "failed criterion was provided."
        )
    if not notes:
        return

    detail = " ".join(notes)
    message = (
        "Scoring uncertainty: the response may be correct and this low score "
        "may be a rubric mismatch. "
        + detail
        + " Do not invent a correction for an unsupported criterion."
    )
    existing = str(evaluation.get("scoring_uncertainty") or "").strip()
    if message not in existing:
        evaluation["scoring_uncertainty"] = f"{existing} {message}".strip()
    feedback = str(evaluation.get("feedback") or "").strip()
    if "Scoring uncertainty:" not in feedback:
        evaluation["feedback"] = f"{feedback} {evaluation['scoring_uncertainty']}".strip()
    suggestion = str(evaluation.get("suggested_correction") or "").strip()
    qualified = (
        "Do not revise the response to satisfy an unsupported criterion. "
        + evaluation["scoring_uncertainty"]
    )
    if qualified not in suggestion:
        evaluation["suggested_correction"] = f"{qualified} {suggestion}".strip()


def _feedback_lines(evaluation: dict) -> List[str]:
    lines: List[str] = []
    feedback = str(evaluation.get("feedback") or "").strip()
    if feedback:
        lines.append(feedback)
    for item in evaluation.get("failed_criteria") or []:
        if not isinstance(item, dict):
            continue
        reason = str(item.get("reason") or "").strip()
        if not reason:
            continue
        line = f"{item.get('criterion') or 'Expected behavior'}: {reason}"
        if line not in lines and reason not in lines:
            lines.append(line)
    suggestion = str(evaluation.get("suggested_correction") or "").strip()
    if suggestion and suggestion not in lines:
        lines.append(suggestion)
    uncertainty = str(evaluation.get("scoring_uncertainty") or "").strip()
    if uncertainty and uncertainty not in feedback and uncertainty not in lines:
        lines.append(uncertainty)
    return lines


def _log_evaluation(evaluation: dict) -> None:
    criteria = evaluation.get("failed_criteria") or []
    rendered = (
        "; ".join(
            f"{item.get('criterion')}: {item.get('reason')}"
            for item in criteria
            if isinstance(item, dict)
        )
        or "(none)"
    )
    LOGGER.info(
        "Evaluator result score=%s passed=%s feedback=%s failed_criteria=%s "
        "strengths=%s suggested_correction=%s scoring_uncertainty=%s",
        evaluation.get("score"),
        evaluation.get("passed"),
        evaluation.get("feedback") or "(none)",
        rendered,
        "; ".join(evaluation.get("strengths") or []) or "(none)",
        evaluation.get("suggested_correction") or "(none)",
        evaluation.get("scoring_uncertainty") or "(none)",
    )


def _heuristic_evaluation(
    state: dict,
    draft: str,
    tool_results: Sequence[dict],
    failures: Sequence[dict],
    threshold: int,
) -> dict:
    """Safe fallback when the judge cannot be reached.

    The fallback is deliberately conservative: it never returns a pass, even
    when a non-empty response exists. The response is marked ``unverified`` so
    the finalisation path can escalate instead of presenting an unverified
    answer as successfully evaluated.
    """

    issues: List[str] = [
        "The LLM judge was unavailable, so the response could not be verified."
    ]
    if not draft.strip():
        issues.insert(0, "The agent produced no user-facing response.")
    elif failures:
        issues.insert(
            0, "One or more tool calls were blocked or failed during this turn."
        )
    elif state.get("error"):
        issues.insert(0, "The executor reported an internal error for this attempt.")
    elif state.get("plan_requires_tools") and not any(
        result.get("success") for result in tool_results
    ):
        issues.insert(
            0,
            "The plan required tool use but no successful tool result was available.",
        )

    # Score 0 is intentional: the answer is unverified, not merely weak.
    return {
        "score": 0,
        "passed": False,
        "verification_status": VERIFICATION_UNAVAILABLE,
        "issues": issues,
        "evaluation_reason": (
            f"Heuristic fallback evaluation because the LLM judge was unavailable "
            f"(threshold={threshold})."
        ),
        "feedback": (
            "The LLM judge was unavailable, so this response was not verified "
            "and cannot be scored as a pass."
        ),
        "failed_criteria": [
            {"criterion": "Verification", "reason": issue} for issue in issues
        ],
        "strengths": [],
        "suggested_correction": "",
        "scoring_uncertainty": "",
        "correction_suggestions": [],
        "factual_correctness": 0,
        "relevance": 0,
        "rag_grounding": 0,
        "tool_selection": 0,
        "instruction_compliance": 0,
        "response_completeness": 0,
        "needs_replan": False,
    }
