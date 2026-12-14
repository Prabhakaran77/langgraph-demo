"""Preserved tool behaviour, consent enforcement and duplicate prevention."""

from __future__ import annotations

import re
import sqlite3

from langchain_core.messages import AIMessage, HumanMessage

from support_agent.graph import build_agent
from support_agent.tools import (
    check_vpn_user,
    create_support_ticket,
    provision_vpn_user,
    update_ticket,
)
from support_agent.tracing import run_config
from tests.conftest import (
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    run_turn,
    tool_call,
)


def test_existing_tools_still_work_and_are_idempotent(temp_db):
    created = create_support_ticket.invoke(
        {
            "employee_name": "Alice Johnson",
            "issue_type": "VPN connection failure",
            "description": "Cannot connect from home.",
        }
    )
    ticket_id = re.search(r"T-\d+", created).group(0)
    assert "Status: open" in created

    updated = update_ticket.invoke(
        {
            "ticket_id": ticket_id,
            "status": "resolved",
            "description": "User confirmed the connection is working.",
        }
    )
    assert "status: resolved" in updated

    first_check = check_vpn_user.invoke({"employee_name": "Bob Smith"})
    second_check = check_vpn_user.invoke({"employee_name": "Bob Smith"})
    assert "was_reactivated=True" in first_check
    assert "was_reactivated=False" in second_check
    assert "vpn_access=True" in second_check

    first_provision = provision_vpn_user.invoke({"employee_name": "Charlie Brown"})
    second_provision = provision_vpn_user.invoke({"employee_name": "Charlie Brown"})
    assert "user_already_existed=False" in first_provision
    assert "user_already_existed=True" in second_provision

    conn = sqlite3.connect(temp_db)
    ticket = conn.execute(
        "SELECT status, description FROM tickets WHERE ticket_id = ?", (ticket_id,)
    ).fetchone()
    assert ticket[0] == "resolved"
    assert ticket[1].count("[UPDATE") == 1
    assert conn.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = 'Bob Smith'"
    ).fetchone()[0] == "active"
    assert conn.execute(
        "SELECT COUNT(*) FROM vpn_user_access WHERE employee_name = 'Charlie Brown'"
    ).fetchone()[0] == 1
    conn.close()


def test_placeholder_name_is_blocked_before_ticket_creation(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                tasks=[
                    {
                        "step": 1,
                        "description": "Create a ticket for the employee.",
                        "tool_hint": "create_support_ticket",
                    }
                ]
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "employee",
                    "issue_type": "VPN connection failure",
                    "description": "VPN is down.",
                },
            ),
            "I need your real name before I can create a support ticket.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(90)])

    graph = build_agent(executor, planner, judge, support_tools)
    result = graph.invoke(
        {"messages": [HumanMessage(content="Please create a ticket for me. VPN is down.")]},
        config=run_config(run_name="test-placeholder"),
    )

    assert result["tool_results"][0]["blocked"] is True
    assert result["tool_results"][0]["success"] is False
    assert "placeholder" in result["tool_results"][0]["result"].lower()
    assert result["pending_consent_action"] == ""
    assert "name" in result["final_response"].lower()
    assert result["execution_status"] == "completed"

    conn = sqlite3.connect(temp_db)
    assert conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0
    conn.close()


def test_status_check_requires_affirmative_consent_in_a_later_turn(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [
            plan_response(goal="Create a ticket", requires_tools=True),
            plan_response(goal="Check VPN status", requires_tools=True),
            plan_response(goal="Check VPN status after consent", requires_tools=True),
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
                "c1",
            ),
            "I created a ticket. Would you like me to check your VPN status?",
            tool_call("check_vpn_user", {"employee_name": "Bob Smith"}, "c2"),
            "Please confirm that you want me to check your VPN status.",
            tool_call("check_vpn_user", {"employee_name": "Bob Smith"}, "c3"),
            "Your VPN access was inactive and I reactivated it. Please try connecting again.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(90),
            evaluation_response(90),
            evaluation_response(91),
        ]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    state = {"messages": []}

    first, state = run_turn(
        graph, state, "My name is Bob Smith. My VPN stopped working."
    )
    assert first["pending_consent_action"] == "check_vpn_user"
    assert first["pending_consent_turn"] == 1

    conn = sqlite3.connect(temp_db)
    assert conn.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = 'Bob Smith'"
    ).fetchone()[0] == "inactive"
    conn.close()

    # Consent is pending, but this user message is not an affirmative response.
    second, state = run_turn(graph, state, "What is my VPN status?")
    assert second["tool_results"][-1]["blocked"] is True
    assert "consent" in second["tool_results"][-1]["result"].lower()

    conn = sqlite3.connect(temp_db)
    assert conn.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = 'Bob Smith'"
    ).fetchone()[0] == "inactive"
    conn.close()

    third, _ = run_turn(graph, state, "Yes, please check my VPN status.")
    check_results = [
        record
        for record in third["tool_results"]
        if record["tool"] == "check_vpn_user" and record["turn_id"] == 3
    ]
    assert len(check_results) == 1
    assert check_results[0]["success"] is True
    assert "was_reactivated=True" in check_results[0]["result"]
    assert third["pending_consent_action"] == ""

    conn = sqlite3.connect(temp_db)
    assert conn.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = 'Bob Smith'"
    ).fetchone()[0] == "active"
    conn.close()


def test_account_provisioning_requires_missing_check_and_consent(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [
            plan_response(goal="Create a ticket", requires_tools=True),
            plan_response(goal="Check for an existing account", requires_tools=True),
            plan_response(goal="Provision the VPN account", requires_tools=True),
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Charlie Brown",
                    "issue_type": "VPN connection failure",
                    "description": "VPN is down.",
                },
                "p1",
            ),
            "I created a ticket. Would you like me to check your VPN status?",
            tool_call("check_vpn_user", {"employee_name": "Charlie Brown"}, "p2"),
            "I don't see you in the VPN system. Would you like me to create an account?",
            tool_call(
                "provision_vpn_user", {"employee_name": "Charlie Brown"}, "p3"
            ),
            "Your VPN account has been created. Please try connecting again.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(90),
            evaluation_response(90),
            evaluation_response(92),
        ]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    state = {"messages": []}

    _, state = run_turn(
        graph, state, "My name is Charlie Brown and my VPN is not working."
    )
    second, state = run_turn(graph, state, "Yes, please check my VPN status.")
    assert second["pending_consent_action"] == "provision_vpn_user"
    assert "vpn_access=False" in second["tool_results"][-1]["result"]

    conn = sqlite3.connect(temp_db)
    assert conn.execute(
        "SELECT COUNT(*) FROM vpn_user_access WHERE employee_name = 'Charlie Brown'"
    ).fetchone()[0] == 0
    conn.close()

    third, _ = run_turn(
        graph, state, "Yes, please create a VPN account for me."
    )
    provision_records = [
        record
        for record in third["tool_results"]
        if record["tool"] == "provision_vpn_user"
    ]
    assert len(provision_records) == 1
    assert provision_records[0]["success"] is True
    assert "user_already_existed=False" in provision_records[0]["result"]
    assert third["pending_consent_action"] == ""

    conn = sqlite3.connect(temp_db)
    assert conn.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = 'Charlie Brown'"
    ).fetchone()[0] == "active"
    conn.close()


def test_duplicate_ticket_creation_is_skipped_during_correction(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([plan_response(goal="Create a ticket")])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "Cannot connect.",
                },
                "create-1",
            ),
            "A ticket has been created.",
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "Cannot connect - retry with more detail.",
                },
                "create-2",
            ),
            "Ticket created. Would you like me to check your VPN status?",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                55,
                issues=["The response did not ask for status-check consent."],
                suggestions=["Ask the employee whether they want a status check."],
            ),
            evaluation_response(90),
        ]
    )

    graph = build_agent(executor, planner, judge, support_tools)
    result = graph.invoke(
        {
            "messages": [
                HumanMessage(
                    content="My name is Alice Johnson and my VPN will not connect."
                )
            ]
        },
        config=run_config(run_name="test-duplicate-ticket"),
    )

    create_records = [
        record
        for record in result["tool_results"]
        if record["tool"] == "create_support_ticket"
    ]
    assert len(create_records) == 2
    assert create_records[0]["skipped_duplicate"] is False
    assert create_records[1]["skipped_duplicate"] is True
    assert result["correction_attempts"] == 1
    assert result["execution_status"] == "completed"

    conn = sqlite3.connect(temp_db)
    assert conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 1
    conn.close()


def test_duplicate_ticket_update_appends_only_one_note(temp_db, support_tools):
    created = create_support_ticket.invoke(
        {
            "employee_name": "Alice Johnson",
            "issue_type": "VPN connection failure",
            "description": "Cannot connect.",
        }
    )
    ticket_id = re.search(r"T-\d+", created).group(0)

    planner = ScriptedStructuredLLM([plan_response(goal="Close the resolved ticket")])
    executor = ScriptedChatLLM(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "update_ticket",
                        "args": {
                            "ticket_id": ticket_id,
                            "status": "resolved",
                            "description": "User confirmed the fix.",
                        },
                        "id": "update-1",
                        "type": "tool_call",
                    },
                    {
                        "name": "update_ticket",
                        "args": {
                            "ticket_id": ticket_id,
                            "status": "resolved",
                            "description": "User confirmed the fix - duplicate retry.",
                        },
                        "id": "update-2",
                        "type": "tool_call",
                    },
                ],
            ),
            f"Ticket {ticket_id} was updated to resolved.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(92)])

    graph = build_agent(executor, planner, judge, support_tools)
    result = graph.invoke(
        {"messages": [HumanMessage(content="It is fixed now, please close my ticket.")]},
        config=run_config(run_name="test-duplicate-update"),
    )

    update_records = [
        record for record in result["tool_results"] if record["tool"] == "update_ticket"
    ]
    assert len(update_records) == 2
    assert update_records[1]["skipped_duplicate"] is True

    conn = sqlite3.connect(temp_db)
    description = conn.execute(
        "SELECT description FROM tickets WHERE ticket_id = ?", (ticket_id,)
    ).fetchone()[0]
    assert description.count("[UPDATE") == 1
    conn.close()
