"""Planning, execution and evaluation integration tests with mocked LLMs."""

from __future__ import annotations

import sqlite3

from langchain_core.messages import HumanMessage

from support_agent.graph import build_agent
from support_agent.rag.access import with_access
from support_agent.tracing import run_config
from tests.conftest import (
    TEST_ACCESS,
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)


def test_planner_executes_rag_tool_then_passes_evaluation(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                goal="Explain Windows VPN installation",
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the VPN guide for Windows installation.",
                        "tool_hint": "search_vpn_knowledge_base",
                    },
                    {
                        "step": 2,
                        "description": "Summarise the installation steps.",
                        "tool_hint": None,
                    },
                ],
                requires_tools=True,
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call("search_vpn_knowledge_base", {"query": "Windows install"}),
            "Download the Acme VPN client, sign in, approve MFA, and restart the client.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(92)])

    graph = build_agent(executor, planner, judge, support_tools)
    result = graph.invoke(
        {"messages": [HumanMessage(content="How do I install the VPN on Windows?")]},
        config=with_access(
            run_config(run_name="test-planning"), TEST_ACCESS
        ),
    )

    assert result["user_goal"] == "Explain Windows VPN installation"
    assert len(result["execution_plan"]) == 2
    assert result["tool_results"][0]["tool"] == "search_vpn_knowledge_base"
    assert result["tool_results"][0]["success"] is True
    assert result["retrieved_context"][0]["content"].startswith("VPN installation")
    assert result["evaluation_score"] == 92
    assert result["evaluation"]["passed"] is True
    assert result["execution_status"] == "completed"
    assert "Download the Acme VPN client" in result["final_response"]
    assert planner.calls == 1
    assert executor.calls == 2
    assert judge.calls == 1

    conn = sqlite3.connect(temp_db)
    assert conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0
    conn.close()


def test_threshold_overrides_judge_pass_flag_and_escalates(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM(
        [plan_response(requires_tools=False, tasks=[{"step": 1, "description": "Answer directly."}])]
    )
    executor = ScriptedChatLLM(["Here is a partially correct answer."])
    # The judge says passed=True, but 79 is below the configured threshold of 80.
    judge = ScriptedStructuredLLM([evaluation_response(79, passed=True)])

    graph = build_agent(
        executor,
        planner,
        judge,
        support_tools,
        evaluation_threshold=80,
        max_correction_attempts=0,
    )
    result = graph.invoke(
        {"messages": [HumanMessage(content="Can you help with my VPN?")]},
        config=run_config(run_name="test-threshold"),
    )

    assert result["evaluation_score"] == 79
    assert result["evaluation"]["passed"] is False
    assert result["execution_status"] == "escalated"
    assert "wasn't able to fully verify" in result["final_response"]
    assert judge.calls == 1


def test_judge_failure_never_passes_unverified_response(temp_db, support_tools):
    planner = ScriptedStructuredLLM(
        [plan_response(requires_tools=False, tasks=[{"step": 1, "description": "Answer."}])]
    )
    executor = ScriptedChatLLM(["The VPN client can be installed from the company portal."])
    judge = ScriptedStructuredLLM([RuntimeError("judge unavailable")])

    graph = build_agent(executor, planner, judge, support_tools)
    result = graph.invoke(
        {"messages": [HumanMessage(content="Where do I get the client?")]},
        config=run_config(run_name="test-judge-fallback"),
    )

    evaluation = result["evaluation"]
    assert evaluation["judge_fallback"] is True
    assert evaluation["verification_status"] == "unavailable"
    assert evaluation["score"] == 0
    assert evaluation["passed"] is False
    assert result["execution_status"] == "unverified"
    assert "couldn't verify" in result["final_response"].lower()
    # The judge outage must not trigger pointless correction retries.
    assert result["correction_attempts"] == 0
    assert executor.calls == 1
    assert judge.calls == 1
