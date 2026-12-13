"""Extended LangGraph state for the autonomous support agent."""

from __future__ import annotations

import operator
from typing import Annotated, Any, Dict, List, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


def merge_dicts(left: Dict[str, Any], right: Dict[str, Any]) -> Dict[str, Any]:
    """Merge operation dictionaries without dropping previous entries."""

    return {**(left or {}), **(right or {})}


class AgentState(TypedDict, total=False):
    """State shared by planner, executor, evaluator and correction nodes.

    ``messages`` and the audit-style collections use reducers so nodes can
    return only their own deltas. Fields are optional (``total=False``) so the
    graph can be invoked with just a new user message.
    """

    # Conversation and planning
    messages: Annotated[List[AnyMessage], add_messages]
    user_goal: str
    execution_plan: List[dict]
    plan_summary: str
    plan_requires_tools: bool
    plan_status: str  # "planned" or "fallback"
    current_step: int
    current_turn: int

    # Execution evidence
    tool_results: Annotated[List[dict], operator.add]
    retrieved_context: Annotated[List[dict], operator.add]
    tool_failures: Annotated[List[dict], operator.add]
    draft_response: str
    final_response: str

    # Evaluation and correction
    evaluation: dict
    evaluation_score: int
    evaluation_feedback: List[str]
    best_response: str
    best_score: int
    correction_attempts: int
    correction_instructions: str
    correction_target: str
    replan_count: int
    executor_iterations: int
    execution_status: str

    # Side-effect safety / business rules
    completed_operations: Annotated[Dict[str, dict], merge_dicts]
    pending_consent_action: str
    pending_consent_turn: int
    pending_ticket_request: dict
    active_tickets: Annotated[Dict[str, str], merge_dicts]
    correction_ticket_attempt_count: int

    # Human-in-the-loop approval bindings (call id -> decision record)
    approval_decisions: Annotated[Dict[str, dict], merge_dicts]

    # Diagnostics
    error: str
    retrieval_access_fingerprint: str


PERSISTENT_TURN_KEYS = (
    "messages",
    "tool_results",
    "retrieved_context",
    "completed_operations",
    "pending_consent_action",
    "pending_consent_turn",
    "pending_ticket_request",
    "active_tickets",
    "current_turn",
    "tool_failures",
    "retrieval_access_fingerprint",
    "approval_decisions",
)


def carry_state(state: Dict[str, Any]) -> Dict[str, Any]:
    """Return the subset of graph state needed for the next conversation turn.

    Ephemeral evaluation fields are deliberately reset by the planner on a new
    user turn; audit and consent fields must survive between turns.
    """

    return {key: state[key] for key in PERSISTENT_TURN_KEYS if key in state}
