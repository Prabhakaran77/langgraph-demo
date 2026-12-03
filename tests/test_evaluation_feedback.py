"""Transparent evaluator feedback and correction-loop tests.

The low-score case feeds a scripted judge. It does not assert that the live
model returns any particular score or failure reason.
"""

from __future__ import annotations

import logging

from langchain_core.messages import AIMessage, HumanMessage

from support_agent.graph import build_agent
from support_agent.tracing import run_config
from tests.conftest import (
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)
from tests.test_failures_state_and_edge_cases import flaky_lookup


class CapturingChatLLM(ScriptedChatLLM):
    """Records executor prompts so tests can see correction feedback."""

    def __init__(self, responses):
        super().__init__(responses)
        self.prompts = []

    def invoke(self, messages, **kwargs):
        self.prompts.append(list(messages))
        return super().invoke(messages, **kwargs)


def _invoke(graph, messages):
    return graph.invoke(
        {"messages": messages} if isinstance(messages, list) else {"messages": [HumanMessage(content=messages)]},
        config=run_config(run_name="test-evaluation-feedback"),
    )


def _evaluation_logs(caplog):
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "support_agent.graph" and "Evaluator result" in record.getMessage()
    ]


def test_correct_response_passes_with_visible_feedback(temp_db, support_tools, caplog):
    planner = ScriptedStructuredLLM(
        [plan_response(goal="Explain the VPN install steps", requires_tools=False)]
    )
    executor = ScriptedChatLLM(
        ["Download the Acme VPN client, sign in, approve MFA, and restart it."]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                94,
                feedback=(
                    "The draft gives the installation steps the user asked for "
                    "and does not invent account details."
                ),
                strengths=["Answered the installation request directly."],
                reason="The installation answer is complete.",
            )
        ]
    )
    graph = build_agent(executor, planner, judge, support_tools)

    with caplog.at_level(logging.INFO, logger="support_agent.graph"):
        result = _invoke(graph, "How do I install the VPN client?")

    evaluation = result["evaluation"]
    assert evaluation["passed"] is True
    assert evaluation["score"] == 94
    assert "installation steps" in evaluation["feedback"]
    assert evaluation["strengths"] == ["Answered the installation request directly."]
    assert evaluation["failed_criteria"] == []
    assert result["execution_status"] == "completed"

    logged = " ".join(_evaluation_logs(caplog))
    assert "score=94" in logged
    assert "passed=True" in logged
    assert "installation steps" in logged
    assert "Answered the installation request directly." in logged


def test_incorrect_response_fails_with_a_specific_reason(
    temp_db, support_tools, caplog
):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = CapturingChatLLM(
        [
            "Try restarting your computer.",
            "Restart the VPN client, reconnect, and tell me whether it works.",
        ]
    )
    failure_reason = (
        "The draft tells the user to restart the computer and never gives "
        "the VPN client steps they asked for."
    )
    correction = "Give the VPN client restart steps and ask the user to confirm."
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                48,
                feedback=failure_reason,
                failed_criteria=[
                    {
                        "criterion": "Response completeness",
                        "reason": failure_reason,
                    }
                ],
                strengths=["The draft stayed on the VPN topic."],
                suggested_correction=correction,
                reason=failure_reason,
            ),
            evaluation_response(92),
        ]
    )
    graph = build_agent(executor, planner, judge, support_tools)

    with caplog.at_level(logging.INFO, logger="support_agent.graph"):
        result = _invoke(graph, "How do I fix my VPN connection?")

    assert result["correction_attempts"] == 1
    assert result["evaluation"]["passed"] is True
    instructions = result["correction_instructions"]
    assert failure_reason in instructions
    assert "Response completeness" in instructions
    assert correction in instructions
    assert "Feedback:" in instructions
    assert executor.prompts[1][0].content == instructions or failure_reason in executor.prompts[1][0].content

    logged = " ".join(_evaluation_logs(caplog))
    assert "score=48" in logged
    assert "passed=False" in logged
    assert failure_reason in logged
    assert correction in logged


def test_tool_failure_is_identified_from_the_recorded_error(
    temp_db, support_tools, caplog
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
                ]
            )
        ]
    )
    executor = CapturingChatLLM(
        [
            tool_call("flaky_lookup", {"query": "vpn install"}),
            "I looked that up for you.",
            "The VPN guide lookup failed, so I am escalating it to IT.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                40,
                feedback="The lookup did not produce an answer.",
                reason="The lookup did not produce an answer.",
            ),
            evaluation_response(90),
        ]
    )
    graph = build_agent(executor, planner, judge, [flaky_lookup, *support_tools])

    with caplog.at_level(logging.INFO, logger="support_agent.graph"):
        result = _invoke(graph, "Please look up the VPN installation guide.")

    assert result["tool_failures"][0]["tool"] == "flaky_lookup"
    assert "vector backend unavailable" in result["correction_instructions"]
    assert "Tool execution" in result["correction_instructions"]
    assert "vector backend unavailable" in executor.prompts[-1][0].content

    logged = " ".join(_evaluation_logs(caplog))
    assert "flaky_lookup failed" in logged
    assert "vector backend unavailable" in logged
    assert "passed=False" in logged


def test_evaluator_feedback_reaches_the_correction_loop(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = CapturingChatLLM(
        [
            "Restart the computer.",
            "Restart the VPN client and tell me if the connection works.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                52,
                feedback="The answer is incomplete for a VPN outage.",
                failed_criteria=[
                    {
                        "criterion": "Expected behavior",
                        "reason": "It does not ask the user to retry the VPN client.",
                    }
                ],
                suggested_correction="Tell the user to restart the VPN client and confirm.",
                reason="The answer is incomplete for a VPN outage.",
            ),
            evaluation_response(91),
        ]
    )
    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph, "My VPN stopped working.")

    correction_prompt = executor.prompts[1][0].content
    assert "The answer is incomplete for a VPN outage." in correction_prompt
    assert "It does not ask the user to retry the VPN client." in correction_prompt
    assert "Tell the user to restart the VPN client and confirm." in correction_prompt
    assert result["correction_attempts"] == 1
    assert result["final_response"].startswith("Restart the VPN client")


def test_low_score_on_a_valid_tool_call_exposes_a_possible_false_negative(
    temp_db, support_tools, caplog
):
    """A scripted judge rejects a successful call for a parameter the tool lacks.

    The score is left unchanged. The evaluation must say the low score may be
    a rubric mismatch instead of inventing a correction the agent should apply.
    """

    planner = ScriptedStructuredLLM(
        [
            plan_response(
                goal="Check the VPN account status",
                tasks=[
                    {
                        "step": 1,
                        "description": "Check the VPN account.",
                        "tool_hint": "check_vpn_user",
                    }
                ],
            )
        ]
    )
    executor = CapturingChatLLM(
        [
            tool_call(
                "check_vpn_user",
                {"employee_name": "Bob Smith"},
                "call_check",
            ),
            (
                "I checked Bob Smith's VPN account. It was inactive and I "
                "reactivated it. Please try connecting again."
            ),
            "Please try the VPN connection again and tell me if it works.",
        ]
    )
    invented_reason = (
        "check_vpn_user failed to include the required ticket_id even though "
        "the call returned a status."
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                65,
                passed=False,
                feedback=invented_reason,
                failed_criteria=[
                    {"criterion": "Tool arguments", "reason": invented_reason}
                ],
                suggested_correction="Call check_vpn_user again with ticket_id set.",
                reason=invented_reason,
            ),
            evaluation_response(90),
        ]
    )
    graph = build_agent(
        executor, planner, judge, support_tools, max_correction_attempts=1
    )
    state = {
        "messages": [
            HumanMessage(content="My VPN is down. My name is Bob Smith."),
            AIMessage(content="I opened ticket T-100001. May I check your VPN status?"),
            HumanMessage(content="Yes, please check it."),
        ],
        "pending_consent_action": "check_vpn_user",
        "pending_consent_turn": 1,
        "active_tickets": {"bob smith": "T-100001"},
        "current_turn": 1,
    }

    with caplog.at_level(logging.INFO, logger="support_agent.graph"):
        result = graph.invoke(state, config=run_config(run_name="test-false-negative"))

    assert result["tool_results"][0]["tool"] == "check_vpn_user"
    assert result["tool_results"][0]["success"] is True
    assert result["tool_results"][0]["args"] == {"employee_name": "Bob Smith"}

    first_log = next(
        message
        for message in _evaluation_logs(caplog)
        if "score=65" in message and "passed=False" in message
    )
    assert "Scoring uncertainty" in first_log
    assert "rubric mismatch" in first_log
    assert "ticket_id" in first_log
    assert "employee_name" in first_log

    correction_prompt = executor.prompts[-1][0].content
    assert "Scoring uncertainty" in correction_prompt
    assert "rubric mismatch" in correction_prompt
    assert "Do not revise the response to satisfy an unsupported criterion." in correction_prompt
    assert "score=65" not in result["final_response"]
