"""Self-correction, best-response selection and retry-limit tests."""

from __future__ import annotations

from langchain_core.messages import HumanMessage

from support_agent.graph import build_agent
from support_agent.tracing import run_config
from tests.conftest import (
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
)


def _invoke(graph, text="Please fix my VPN problem."):
    return graph.invoke(
        {"messages": [HumanMessage(content=text)]},
        config=run_config(run_name="test-correction"),
    )


def test_failed_evaluation_triggers_executor_correction_then_passes(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        [
            "Try restarting your computer.",  # deliberately incomplete
            "Please restart the VPN client, then reconnect and confirm whether it works.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                55,
                issues=["The answer is incomplete and does not ask the user to confirm the result."],
                suggestions=["Give actionable VPN troubleshooting steps and ask for confirmation."],
            ),
            evaluation_response(91),
        ]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph)

    assert result["correction_attempts"] == 1
    assert executor.calls == 2
    assert judge.calls == 2
    assert result["evaluation_score"] == 91
    assert result["evaluation"]["passed"] is True
    assert result["execution_status"] == "completed"
    assert "restart the VPN client" in result["final_response"]
    assert "Try restarting your computer" not in result["final_response"]
    assert "Correction attempt 1/2" in result["correction_instructions"]


def test_planning_issue_routes_correction_through_planner(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [
            plan_response(goal="Answer without checking", requires_tools=False),
            plan_response(
                goal="Search the guide before answering",
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the VPN guide.",
                        "tool_hint": "search_vpn_knowledge_base",
                    }
                ],
                requires_tools=True,
            ),
        ]
    )
    executor = ScriptedChatLLM(
        [
            "Install it from the portal.",
            "Download the client from the portal, then sign in and approve MFA.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                50,
                issues=["The plan is missing the required knowledge-base search step."],
                suggestions=["Replan with a knowledge-base search before answering."],
                needs_replan=True,
            ),
            evaluation_response(90),
        ]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph, "How do I install the VPN client?")

    assert planner.calls == 2
    assert result["replan_count"] == 1
    assert result["correction_target"] == "planner"
    assert result["user_goal"] == "Search the guide before answering"
    assert result["evaluation"]["passed"] is True


def test_judge_outage_after_correction_finalizes_unverified(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        [
            "Short answer.",
            "Better answer that the judge could not check.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(50, issues=["Incomplete."]),
            RuntimeError("judge unavailable"),
        ]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph)

    assert result["correction_attempts"] == 1
    assert result["evaluation"]["judge_fallback"] is True
    assert result["evaluation"]["verification_status"] == "unavailable"
    assert result["execution_status"] == "unverified"
    assert "Better answer that the judge could not check" in result["final_response"]
    assert "couldn't verify" in result["final_response"].lower()


def test_retry_limit_returns_best_response_and_escalates(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        [
            "Attempt one provides a short answer.",
            "Attempt two provides the most complete answer with troubleshooting steps.",
            "Attempt three provides a weaker answer.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(50, issues=["Incomplete."]),
            evaluation_response(60, issues=["Still missing details."]),
            evaluation_response(40, issues=["Regressed."]),
        ]
    )

    graph = build_agent(
        executor,
        planner,
        judge,
        support_tools,
        max_correction_attempts=2,
    )
    result = _invoke(graph)

    assert result["correction_attempts"] == 2
    assert executor.calls == 3
    assert judge.calls == 3
    assert result["evaluation_score"] == 40
    assert result["best_score"] == 60
    assert result["execution_status"] == "escalated"
    assert "Attempt two provides the most complete answer" in result["final_response"]
    assert "escalating the remaining details" in result["final_response"]
    # Only one final answer is appended after discarding the weaker draft.
    assert result["messages"][-1].content == result["final_response"]
