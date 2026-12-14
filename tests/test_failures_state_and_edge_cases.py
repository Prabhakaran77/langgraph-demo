"""Failure handling, state propagation and edge-case coverage."""

from __future__ import annotations

import json
import sqlite3

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

from support_agent.graph import _safe_error, build_agent
from support_agent.rag.access import with_access
from support_agent.state import PERSISTENT_TURN_KEYS, carry_state
from support_agent.tracing import run_config
from tests.conftest import (
    TEST_ACCESS,
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    run_turn,
    tool_call,
)


@tool
def flaky_lookup(query: str) -> str:
    """A deliberately failing lookup tool used to exercise error handling."""

    raise RuntimeError("vector backend unavailable")


class CapturingStructuredLLM(ScriptedStructuredLLM):
    """Structured LLM that records the prompts it receives."""

    def __init__(self, responses):
        super().__init__(responses)
        self.last_messages = []

    def invoke(self, messages, **kwargs):
        self.last_messages = list(messages)
        return super().invoke(messages, **kwargs)


def _invoke(graph, text: str):
    return graph.invoke(
        {"messages": [HumanMessage(content=text)]},
        config=with_access(
            run_config(run_name="test-edge-case"), TEST_ACCESS
        ),
    )


def test_planner_malformed_output_uses_fallback_and_handles_empty_request(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(["this is not valid json"])
    executor = ScriptedChatLLM(
        ["Please share your VPN client and the exact error message so I can help."]
    )
    judge = ScriptedStructuredLLM([evaluation_response(90)])

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph, "")

    assert result["plan_status"] == "fallback"
    assert result["execution_plan"]
    assert result["execution_status"] == "completed"
    assert result["evaluation"]["passed"] is True
    assert planner.calls == 1
    assert executor.calls == 1


def test_invalid_user_request_is_answered_gracefully(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        ["I can help with VPN setup and troubleshooting. What seems to be wrong?"]
    )
    judge = ScriptedStructuredLLM([evaluation_response(88)])

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph, "asdf")

    assert result["execution_status"] == "completed"
    assert "VPN" in result["final_response"]


def test_malformed_judge_output_is_marked_unverified(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(["Try reconnecting to the VPN."])
    judge = ScriptedStructuredLLM(["not a valid evaluation object"])

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph, "My VPN is broken.")

    assert result["evaluation"]["judge_fallback"] is True
    assert result["evaluation"]["verification_status"] == "unavailable"
    assert result["execution_status"] == "unverified"
    assert result["evaluation"]["passed"] is False


def test_executor_api_errors_retry_then_escalate(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        [
            RuntimeError("upstream timeout"),
            RuntimeError("upstream timeout"),
            RuntimeError("upstream timeout"),
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(40), evaluation_response(40), evaluation_response(40)]
    )

    graph = build_agent(
        executor, planner, judge, support_tools, max_correction_attempts=2
    )
    result = _invoke(graph, "Please fix my VPN.")

    assert executor.calls == 3
    assert result["correction_attempts"] == 2
    assert result["execution_status"] == "escalated"
    assert result["error"].startswith("RuntimeError")
    assert "escalating" in result["final_response"].lower()


def test_tool_failure_is_reported_and_correction_can_recover(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                tasks=[
                    {
                        "step": 1,
                        "description": "Look up the VPN guide.",
                        "tool_hint": "flaky_lookup",
                    }
                ],
                requires_tools=True,
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call("flaky_lookup", {"query": "vpn install"}),
            "I couldn't retrieve the guide, so I'm escalating this lookup.",
            "I still couldn't retrieve the guide; I've escalated the details to IT.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                50,
                issues=[
                    "The tool failed and the answer did not clearly escalate the failure."
                ],
            ),
            evaluation_response(90),
        ]
    )

    graph = build_agent(
        executor, planner, judge, [flaky_lookup, *support_tools]
    )
    result = _invoke(graph, "Please look up the VPN installation guide.")

    lookup = result["tool_results"][0]
    assert lookup["tool"] == "flaky_lookup"
    assert lookup["success"] is False
    assert lookup["result"].startswith("ERROR:")
    assert result["tool_failures"][0]["tool"] == "flaky_lookup"
    assert result["correction_attempts"] == 1
    assert result["execution_status"] == "completed"


def test_replanning_after_tool_execution_failure(temp_db, support_tools):
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                goal="Use the lookup tool",
                tasks=[
                    {
                        "step": 1,
                        "description": "Use the lookup tool.",
                        "tool_hint": "flaky_lookup",
                    }
                ],
                requires_tools=True,
            ),
            plan_response(
                goal="Answer safely without the unavailable tool",
                tasks=[
                    {
                        "step": 1,
                        "description": "Give a safe answer and escalate the failed lookup.",
                        "tool_hint": None,
                    }
                ],
                requires_tools=False,
            ),
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call("flaky_lookup", {"query": "vpn"}),
            "I couldn't look that up.",
            "Here is a safe answer and I've escalated the failed lookup to IT.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                45,
                issues=[
                    "The plan selected an unavailable tool and the execution failed."
                ],
                needs_replan=True,
            ),
            evaluation_response(91),
        ]
    )

    graph = build_agent(
        executor, planner, judge, [flaky_lookup, *support_tools]
    )
    result = _invoke(graph, "Look this up for me.")

    assert planner.calls == 2
    assert result["replan_count"] == 1
    assert result["correction_target"] == "planner"
    assert result["execution_status"] == "completed"
    assert result["evaluation"]["passed"] is True


def test_missing_tool_result_triggers_executor_correction(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the VPN guide before answering.",
                        "tool_hint": "search_vpn_knowledge_base",
                    }
                ],
                requires_tools=True,
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            "The VPN client is available from the company portal.",
            tool_call("search_vpn_knowledge_base", {"query": "install"}),
            "Download the client, sign in, approve MFA, and restart the client.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                55,
                issues=[
                    "The answer lacks knowledge-base grounding and no tool result was available."
                ],
            ),
            evaluation_response(90),
        ]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph, "How do I install the VPN client?")

    assert result["correction_attempts"] == 1
    assert result["correction_target"] == "executor"
    assert result["tool_results"][0]["tool"] == "search_vpn_knowledge_base"
    assert result["tool_results"][0]["success"] is True
    assert result["execution_status"] == "completed"


def test_multiple_tool_rounds_in_one_turn(temp_db, support_tools):
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the guide.",
                        "tool_hint": "search_vpn_knowledge_base",
                    },
                    {
                        "step": 2,
                        "description": "Create a ticket for the employee.",
                        "tool_hint": "create_support_ticket",
                    },
                ]
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call("search_vpn_knowledge_base", {"query": "disconnect"}),
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN disconnects",
                    "description": "VPN keeps disconnecting.",
                },
                "c2",
            ),
            "I created a ticket and will help you troubleshoot the disconnects.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(90)])

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(
        graph,
        "My name is Alice Johnson and my VPN keeps disconnecting. Search the guide first.",
    )

    assert executor.calls == 3
    assert [record["tool"] for record in result["tool_results"]] == [
        "search_vpn_knowledge_base",
        "create_support_ticket",
    ]
    assert all(record["success"] for record in result["tool_results"])
    assert result["execution_status"] == "completed"


def test_consent_decline_clears_pending_action(temp_db, support_tools):
    planner = ScriptedStructuredLLM(
        [
            plan_response(goal="Create a ticket", requires_tools=True),
            plan_response(goal="Respect the decline", requires_tools=False),
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Bob Smith",
                    "issue_type": "VPN connection failure",
                    "description": "VPN stopped working.",
                },
                "decline-1",
            ),
            "I created a ticket. Would you like me to check your VPN status?",
            "Understood. I'll leave the ticket open for the IT team.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(90), evaluation_response(90)]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    state = {"messages": []}

    first, state = run_turn(
        graph, state, "My name is Bob Smith. My VPN stopped working."
    )
    assert first["pending_consent_action"] == "check_vpn_user"

    second, state = run_turn(graph, state, "No, don't check my VPN status.")
    assert second["pending_consent_action"] == ""
    assert not any(
        record["tool"] == "check_vpn_user" and record["turn_id"] == 2
        for record in second["tool_results"]
    )
    assert second["execution_status"] == "completed"

    conn = sqlite3.connect(temp_db)
    assert (
        conn.execute(
            "SELECT status FROM vpn_user_access WHERE employee_name = 'Bob Smith'"
        ).fetchone()[0]
        == "inactive"
    )
    conn.close()


def test_carry_state_keeps_turn_context_and_drops_ephemeral_fields():
    state = {
        key: {} for key in PERSISTENT_TURN_KEYS
    }
    state.update(
        {
            "messages": [HumanMessage(content="hello")],
            "current_turn": 3,
            "pending_consent_action": "check_vpn_user",
            "pending_consent_turn": 2,
            "evaluation": {"score": 10},
            "evaluation_score": 10,
            "evaluation_feedback": ["bad"],
            "best_response": "draft",
            "best_score": 10,
            "execution_plan": [{"step": 1}],
            "correction_attempts": 1,
            "draft_response": "draft",
            "final_response": "final",
            "execution_status": "evaluated_fail",
            "error": "boom",
        }
    )

    carried = carry_state(state)

    assert set(carried) == set(PERSISTENT_TURN_KEYS)
    assert carried["current_turn"] == 3
    assert carried["pending_consent_action"] == "check_vpn_user"
    for ephemeral in (
        "evaluation",
        "evaluation_score",
        "evaluation_feedback",
        "best_response",
        "best_score",
        "execution_plan",
        "correction_attempts",
        "draft_response",
        "final_response",
        "execution_status",
        "error",
    ):
        assert ephemeral not in carried


def test_turn_context_requires_explicit_carry_between_invocations(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [plan_response(requires_tools=False) for _ in range(3)]
    )
    executor = ScriptedChatLLM(["First answer.", "Second answer.", "Third answer."])
    judge = ScriptedStructuredLLM(
        [evaluation_response(90), evaluation_response(90), evaluation_response(90)]
    )
    graph = build_agent(executor, planner, judge, support_tools)
    config = run_config(run_name="test-state-persistence")

    first = graph.invoke(
        {"messages": [HumanMessage(content="First turn")]}, config=config
    )
    assert first["current_turn"] == 1

    # No checkpointer and no explicit carry: the second invocation starts a new
    # in-process conversation, so the turn counter restarts.
    second = graph.invoke(
        {"messages": [HumanMessage(content="Second turn without carry")]},
        config=config,
    )
    assert second["current_turn"] == 1
    assert len(second["messages"]) == 2

    carried = carry_state(first)
    carried["messages"] = list(carried["messages"]) + [
        HumanMessage(content="Third turn with carry")
    ]
    third = graph.invoke(carried, config=config)
    assert third["current_turn"] == 2
    assert len(third["messages"]) == 4


def test_error_descriptions_redact_secret_like_values():
    message = _safe_error(
        RuntimeError("request failed api_key=sk-secret-value token: abc123")
    )
    assert "sk-secret-value" not in message
    assert "abc123" not in message
    assert "<redacted>" in message


def test_evaluator_receives_execution_evidence(temp_db, support_tools):
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the VPN guide.",
                        "tool_hint": "search_vpn_knowledge_base",
                    }
                ]
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call("search_vpn_knowledge_base", {"query": "windows install"}),
            "Download the client, sign in, approve MFA, and restart the client.",
        ]
    )
    judge = CapturingStructuredLLM([evaluation_response(92)])

    graph = build_agent(executor, planner, judge, support_tools)
    _invoke(graph, "How do I install the VPN on Windows?")

    assert judge.last_messages
    context = judge.last_messages[-1].content
    payload = json.loads(context)
    assert payload["current_turn_tool_results"][0]["tool"] == "search_vpn_knowledge_base"
    assert payload["retrieved_context"][0]["tool"] == "search_vpn_knowledge_base"
    assert "draft_response" in payload
    assert payload["execution_plan"]
