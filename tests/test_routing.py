"""Conditional graph routing unit tests."""

from __future__ import annotations

from langchain_core.messages import AIMessage

from support_agent.graph import (
    _has_affirmative_consent,
    route_after_correction,
    route_after_evaluation,
    route_after_executor,
)
from tests.conftest import tool_call


def test_route_after_executor_goes_to_tools_for_tool_calls():
    state = {
        "messages": [tool_call("check_vpn_user", {"employee_name": "Alice Johnson"})],
        "executor_iterations": 1,
    }
    assert route_after_executor(state) == "tools"


def test_route_after_executor_stops_tool_loop_at_limit():
    state = {
        "messages": [tool_call("check_vpn_user", {"employee_name": "Alice Johnson"})],
        "executor_iterations": 7,
    }
    assert route_after_executor(state, max_tool_iterations=6) == "evaluator"


def test_route_after_executor_goes_to_evaluator_without_tool_calls():
    state = {"messages": [AIMessage(content="Final answer")], "executor_iterations": 1}
    assert route_after_executor(state) == "evaluator"


def test_route_after_evaluation_pass_and_failure_paths():
    assert route_after_evaluation({"evaluation": {"passed": True}}) == "finalize"
    assert (
        route_after_evaluation(
            {"evaluation": {"passed": False}, "correction_attempts": 0}
        )
        == "correction"
    )
    assert (
        route_after_evaluation(
            {"evaluation": {"passed": False}, "correction_attempts": 2},
            max_correction_attempts=2,
        )
        == "finalize"
    )


def test_route_after_evaluation_unverified_goes_straight_to_finalize():
    state = {
        "evaluation": {
            "passed": False,
            "verification_status": "unavailable",
        },
        "correction_attempts": 0,
    }
    assert route_after_evaluation(state) == "finalize"


def test_route_after_correction_targets_replan_or_reexecute():
    assert route_after_correction({"correction_target": "planner"}) == "planner"
    assert route_after_correction({"correction_target": "executor"}) == "executor"
    assert route_after_correction({}) == "executor"


def test_affirmative_consent_rejects_negated_requests():
    assert _has_affirmative_consent("Yes, please check my status.") is True
    assert _has_affirmative_consent("Sure, go ahead.") is True
    assert _has_affirmative_consent("Please don't check my status.") is False
    assert _has_affirmative_consent("No, do not create an account.") is False
    assert _has_affirmative_consent("I have no access and the VPN is down.") is False
