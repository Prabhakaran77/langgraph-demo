"""Regression tests for evaluator consistency and the ticket-request lifecycle."""

from __future__ import annotations

import re
import sqlite3

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from support_agent.graph import build_agent
from support_agent.tracing import run_config
from tests.conftest import (
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    run_turn,
    tool_call,
)


def _ticket_plan() -> dict:
    return plan_response(
        goal="Create a support ticket",
        tasks=[
            {
                "step": 1,
                "description": "Create a support ticket for the employee.",
                "tool_hint": "create_support_ticket",
            }
        ],
        requires_tools=True,
    )


def _invoke(graph, text: str):
    return graph.invoke(
        {"messages": [HumanMessage(content=text)]},
        config=run_config(run_name="test-ticket-regression"),
    )


def _replace_ticket_tool(support_tools, replacement):
    return [
        tool_item
        for tool_item in support_tools
        if getattr(tool_item, "name", "") != "create_support_ticket"
    ] + [replacement]


def test_score_100_passes_when_all_criteria_are_satisfied(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        ["Your VPN connection is working; no support ticket is needed."]
    )
    # Deliberately contradictory judge flag: the graph must keep score/passed
    # logically consistent when there are no deterministic blockers.
    judge = ScriptedStructuredLLM([evaluation_response(100, passed=False)])

    graph = build_agent(
        executor,
        planner,
        judge,
        support_tools,
        max_correction_attempts=0,
    )
    result = _invoke(graph, "My VPN is working now.")

    assert result["evaluation_score"] == 100
    assert result["evaluation"]["judge_passed"] is False
    assert result["evaluation"]["passed"] is True
    assert result["execution_status"] == "completed"


def test_score_100_cannot_override_an_empty_draft(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM([""])
    judge = ScriptedStructuredLLM([evaluation_response(100, passed=True)])

    graph = build_agent(
        executor,
        planner,
        judge,
        support_tools,
        max_correction_attempts=0,
    )
    result = _invoke(graph, "Please help with my VPN.")

    assert result["evaluation_score"] == 100
    assert result["evaluation"]["passed"] is False
    assert result["execution_status"] == "escalated"
    assert any(
        "no user-facing response" in issue.lower()
        for issue in result["evaluation"]["issues"]
    )


def test_ticket_tool_failure_preserves_pending_request(temp_db, support_tools):
    @tool
    def create_support_ticket(
        employee_name: str, issue_type: str, description: str
    ) -> str:
        """Simulate a ticket backend failure."""

        raise RuntimeError("ticket database is locked")

    tools = _replace_ticket_tool(support_tools, create_support_ticket)
    planner = ScriptedStructuredLLM([_ticket_plan()])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "Cannot connect from home.",
                },
                "ticket-fail-1",
            ),
            "I couldn't create the support ticket. I'm escalating this to IT.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(50, issues=["Ticket creation failed."])]
    )

    graph = build_agent(
        executor,
        planner,
        judge,
        tools,
        max_correction_attempts=0,
    )
    result = _invoke(graph, "My name is Alice Johnson and my VPN is down.")

    assert result["tool_results"][0]["success"] is False
    failure = result["tool_failures"][0]
    assert failure["tool"] == "create_support_ticket"
    assert failure["failure_reason"] == "RuntimeError: ticket database is locked"
    assert failure["args"]["employee_name"] == "Alice Johnson"

    pending = result["pending_ticket_request"]
    assert pending["last_error"] == "RuntimeError: ticket database is locked"
    assert pending["missing_fields"] == []
    assert pending["attempts"] == 1
    assert result["active_tickets"] == {}
    assert "ticket database is locked" in result["final_response"]
    assert "has been created" not in result["final_response"].lower()


def test_missing_placeholder_identity_asks_for_name_without_false_claim(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([_ticket_plan()])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Test User",
                    "issue_type": "VPN connection failure",
                    "description": "VPN is down.",
                },
                "ticket-placeholder-1",
            ),
            "I need your real full name before I can create a support ticket. "
            "Please provide it.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(90)])

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(
        graph, "My name is Test User. Please create a ticket; my VPN is down."
    )

    assert result["tool_results"][0]["blocked"] is True
    assert result["tool_results"][0]["success"] is False
    assert "placeholder" in result["tool_results"][0]["result"].lower()

    pending = result["pending_ticket_request"]
    assert any("employee_name" in field for field in pending["missing_fields"])
    assert result["active_tickets"] == {}
    assert result["execution_status"] == "completed"
    final = result["final_response"].lower()
    assert "name" in final
    assert "employee id" not in final
    assert "has been created" not in final

    conn = sqlite3.connect(temp_db)
    assert conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0
    conn.close()


class TicketEchoChatLLM:
    """Executor that reports the real ticket ID returned by the tool."""

    def __init__(self):
        self.calls = 0

    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, messages, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "Cannot connect from home.",
                },
                "ticket-success-1",
            )

        ticket_id = None
        for message in reversed(messages):
            if isinstance(message, ToolMessage) and message.name == (
                "create_support_ticket"
            ):
                match = re.search(r"T-\d+", str(message.content))
                if match:
                    ticket_id = match.group(0)
                    break
        assert ticket_id is not None
        return AIMessage(
            content=(
                f"Your support ticket {ticket_id} has been created. "
                "Would you like me to check your VPN status?"
            )
        )


def test_successful_ticket_response_includes_ticket_id(temp_db, support_tools):
    planner = ScriptedStructuredLLM([_ticket_plan()])
    executor = TicketEchoChatLLM()
    judge = ScriptedStructuredLLM([evaluation_response(95)])

    graph = build_agent(executor, planner, judge, support_tools)
    result = _invoke(graph, "My name is Alice Johnson and my VPN is down.")

    create_record = result["tool_results"][0]
    assert create_record["tool"] == "create_support_ticket"
    assert create_record["success"] is True
    ticket_id = re.search(r"T-\d+", create_record["result"]).group(0)
    assert result["active_tickets"]["alice johnson"] == ticket_id
    assert result["pending_ticket_request"] == {}
    assert ticket_id in result["final_response"]
    assert "created" in result["final_response"].lower()
    assert result["execution_status"] == "completed"

    conn = sqlite3.connect(temp_db)
    assert conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 1
    conn.close()


def test_no_tool_correction_escalates_with_actual_failure_reason(
    temp_db, support_tools
):
    @tool
    def create_support_ticket(
        employee_name: str, issue_type: str, description: str
    ) -> str:
        """Simulate a ticket backend failure."""

        raise RuntimeError("ticket database is locked")

    tools = _replace_ticket_tool(support_tools, create_support_ticket)
    planner = ScriptedStructuredLLM([_ticket_plan()])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "Cannot connect from home.",
                },
                "ticket-fail-2",
            ),
            "I'm sorry, I couldn't create the ticket.",
            "I'm sorry, I still couldn't create the ticket.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(50, issues=["Ticket creation failed."]),
            evaluation_response(50, issues=["Ticket is still not created."]),
        ]
    )

    graph = build_agent(
        executor,
        planner,
        judge,
        tools,
        max_correction_attempts=2,
    )
    result = _invoke(graph, "My name is Alice Johnson and my VPN is down.")

    assert result["correction_attempts"] == 1
    assert result["correction_target"] == "executor"
    assert executor.calls == 3
    assert result["execution_status"] == "escalated"
    assert "ticket database is locked" in result["final_response"]
    assert "has been created" not in result["final_response"].lower()


def test_ticket_failure_can_recover_with_a_meaningful_retry(temp_db, support_tools):
    attempts = {"count": 0}

    @tool
    def create_support_ticket(
        employee_name: str, issue_type: str, description: str
    ) -> str:
        """Fail once, then succeed with a stable ticket ID."""

        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("temporary ticket lock")
        return (
            "Support ticket T-654321 has been created for Alice Johnson. "
            "Issue type: VPN connection failure. Status: open."
        )

    tools = _replace_ticket_tool(support_tools, create_support_ticket)
    planner = ScriptedStructuredLLM([_ticket_plan()])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "Cannot connect from home.",
                },
                "ticket-retry-1",
            ),
            "I couldn't create the support ticket yet; I'll retry.",
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "Cannot connect from home.",
                },
                "ticket-retry-2",
            ),
            "Your support ticket T-654321 has been created. "
            "Would you like me to check your VPN status?",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(50, issues=["Ticket creation failed."]),
            evaluation_response(95),
        ]
    )

    graph = build_agent(executor, planner, judge, tools)
    result = _invoke(graph, "My name is Alice Johnson and my VPN is down.")

    create_records = [
        record
        for record in result["tool_results"]
        if record["tool"] == "create_support_ticket"
    ]
    assert len(create_records) == 2
    assert create_records[0]["success"] is False
    assert create_records[1]["success"] is True
    assert result["correction_attempts"] == 1
    assert result["active_tickets"]["alice johnson"] == "T-654321"
    assert result["pending_ticket_request"] == {}
    assert result["execution_status"] == "completed"
    assert "T-654321" in result["final_response"]


def test_bad_replan_cannot_drop_a_pending_ticket_request(temp_db, support_tools):
    planner = ScriptedStructuredLLM(
        [
            _ticket_plan(),
            plan_response(
                goal="Answer without creating the ticket",
                tasks=[{"step": 1, "description": "Just reply to the user."}],
                requires_tools=False,
            ),
            _ticket_plan(),
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Test User",
                    "issue_type": "VPN connection failure",
                    "description": "VPN is down.",
                },
                "ticket-drop-1",
            ),
            "I need your real full name before I can create a support ticket.",
            "Thanks, Alice. I've noted your details.",
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "VPN is down.",
                },
                "ticket-drop-2",
            ),
            "Your support ticket has been created. "
            "Would you like me to check your VPN status?",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(90),
            evaluation_response(100, passed=False),
            evaluation_response(95),
        ]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    state = {"messages": []}

    first, state = run_turn(
        graph,
        state,
        "My name is Test User. Please create a ticket; my VPN is down.",
    )
    assert first["pending_ticket_request"]

    second, state = run_turn(graph, state, "My real name is Alice Johnson.")

    assert planner.calls == 3
    assert second["correction_attempts"] == 1
    assert second["pending_ticket_request"] == {}
    assert "alice johnson" in second["active_tickets"]
    assert second["execution_status"] == "completed"
    assert "created" in second["final_response"].lower()
