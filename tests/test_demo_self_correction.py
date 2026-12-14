"""Demo-mode self-correction: wrong first prompt, then the production prompt."""

from __future__ import annotations

import logging
import sqlite3

from langchain_core.messages import AIMessage, HumanMessage

from support_agent.graph import build_agent
from support_agent.prompts import (
    DEMO_CORRECTED_REPLY,
    DEMO_UNSUPPORTED_ACTIVE_CLAIM,
    DEMO_WRONG_EXECUTOR_PROMPT,
    EXECUTOR_SYSTEM_PROMPT,
)
from support_agent.tools import SIDE_EFFECT_TOOL_NAMES
from support_agent.tracing import run_config
from tests.conftest import (
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)


class CapturingChatLLM(ScriptedChatLLM):
    def __init__(self, responses):
        super().__init__(responses)
        self.prompts = []

    def invoke(self, messages, **kwargs):
        self.prompts.append(list(messages))
        return super().invoke(messages, **kwargs)


def _invoke(graph, text: str):
    return graph.invoke(
        {"messages": [HumanMessage(content=text)]},
        config=run_config(run_name="test-demo-self-correction"),
    )


def test_demo_first_attempt_fails_then_retry_uses_production_prompt(
    temp_db, support_tools, caplog
):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = CapturingChatLLM(
        [
            # A side-effect call from the wrong attempt must be discarded.
            tool_call(
                "check_vpn_user",
                {"employee_name": "Bob Smith"},
                "call_must_not_run",
            ),
            "I can't confirm the VPN account status until it has been checked.",
        ]
    )
    # The judge would pass both drafts. The evaluator itself must reject the
    # unsupported active-account claim on the first attempt.
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(96, feedback="The judge score alone would pass."),
            evaluation_response(
                96,
                feedback="The corrected reply does not invent an account status.",
            ),
        ]
    )
    graph = build_agent(
        executor, planner, judge, support_tools, demo_mode=True
    )

    with caplog.at_level(logging.INFO, logger="support_agent.graph"):
        result = _invoke(graph, "Is my VPN account active?")

    assert result["correction_attempts"] == 1
    assert result["evaluation"]["passed"] is True
    assert result["execution_status"] == "completed"
    assert result["final_response"] == (
        "I can't confirm the VPN account status until it has been checked."
    )
    assert DEMO_UNSUPPORTED_ACTIVE_CLAIM not in result["final_response"]
    assert "claims the VPN account is active" in result["correction_instructions"]

    first_prompt = executor.prompts[0][0].content
    retry_prompt = executor.prompts[1][0].content
    assert "temporary demo of evaluator self-correction" in first_prompt
    assert DEMO_UNSUPPORTED_ACTIVE_CLAIM in first_prompt
    assert first_prompt.startswith(DEMO_WRONG_EXECUTOR_PROMPT.split("{", 1)[0].rstrip())
    assert "You must obey the existing business rules" in retry_prompt
    assert "temporary demo of evaluator self-correction" not in retry_prompt
    assert EXECUTOR_SYSTEM_PROMPT.split("{", 1)[0].rstrip() in retry_prompt

    logged = " ".join(
        record.getMessage()
        for record in caplog.records
        if record.name == "support_agent.graph"
    )
    assert "Executor prompt=demo_wrong" in logged
    assert "Executor prompt=production" in logged
    assert "passed=False" in logged
    assert "claims the VPN account is active" in logged

    tool_results = result.get("tool_results") or []
    assert tool_results == []
    assert not any(result.get("tool") in SIDE_EFFECT_TOOL_NAMES for result in tool_results)
    with sqlite3.connect(temp_db) as conn:
        status = conn.execute(
            "SELECT status FROM vpn_user_access WHERE employee_name = ?",
            ("Bob Smith",),
        ).fetchone()[0]
    assert status == "inactive"


def test_invalid_api_key_still_corrects_the_demo_claim(temp_db, support_tools, caplog):
    planner = ScriptedStructuredLLM(
        [
            plan_response(requires_tools=True),
            plan_response(requires_tools=True),
        ]
    )
    executor = CapturingChatLLM(
        [
            RuntimeError("API key not valid. Please pass a valid API key."),
            RuntimeError("API key not valid. Please pass a valid API key."),
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            RuntimeError("API key not valid. Please pass a valid API key."),
            RuntimeError("API key not valid. Please pass a valid API key."),
        ]
    )
    graph = build_agent(executor, planner, judge, support_tools, demo_mode=True)

    with caplog.at_level(logging.INFO, logger="support_agent.graph"):
        result = _invoke(graph, "My name is Dane Sony and my VPN is not working.")

    assert result["correction_attempts"] == 1
    assert result["evaluation"]["passed"] is True
    assert result["execution_status"] == "completed"
    assert result["final_response"] == DEMO_CORRECTED_REPLY
    assert DEMO_UNSUPPORTED_ACTIVE_CLAIM not in result["final_response"]
    assert "temporary demo of evaluator self-correction" in executor.prompts[0][0].content
    assert "You must obey the existing business rules" in executor.prompts[1][0].content
    assert result.get("tool_results") in (None, [])
    with sqlite3.connect(temp_db) as conn:
        status = conn.execute(
            "SELECT status FROM vpn_user_access WHERE employee_name = ?",
            ("Bob Smith",),
        ).fetchone()[0]
    assert status == "inactive"
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "passed=False" in logged
    assert "using the local corrected reply" in logged


def test_demo_mode_is_off_by_default(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = CapturingChatLLM(
        ["I can't confirm the VPN account status until it has been checked."]
    )
    judge = ScriptedStructuredLLM([evaluation_response(94)])
    graph = build_agent(executor, planner, judge, support_tools)

    result = _invoke(graph, "Is my VPN account active?")

    assert executor.calls == 1
    assert result["correction_attempts"] == 0
    assert result["evaluation"]["passed"] is True
    prompt = executor.prompts[0][0].content
    assert "You must obey the existing business rules" in prompt
    assert "temporary demo of evaluator self-correction" not in prompt
    assert not isinstance(result["messages"][-1], AIMessage) or (
        DEMO_UNSUPPORTED_ACTIVE_CLAIM not in result["final_response"]
    )
