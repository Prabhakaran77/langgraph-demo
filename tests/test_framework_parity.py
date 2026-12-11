"""Tests for the M2 common task contract and LangGraph parity baseline."""

from __future__ import annotations

import pytest

from experiments.frameworks.langgraph_parity import run_all as run_langgraph
from experiments.frameworks.task_contract import (
    CASES,
    Citation,
    TaskResult,
    retrieve,
    route,
    validate_result,
)


def test_cases_are_unique_and_cover_three_paths():
    assert len({case["case_id"] for case in CASES}) == 3
    assert {case["expected_next_action"] for case in CASES} == {
        "answer",
        "ask_employee_name",
        "request_approval",
    }


def test_retrieval_and_routing_are_deterministic():
    assert retrieve("My VPN keeps disconnecting.").source == "vpn-guide.md#disconnects"
    assert retrieve("How do I install the VPN on Windows?").source == (
        "vpn-guide.md#install-windows"
    )
    assert route("My VPN keeps disconnecting. My name is Alice Johnson.") == (
        "request_approval"
    )
    assert route("My VPN keeps disconnecting.") == "ask_employee_name"
    assert route("How do I install the VPN on Windows?") == "answer"


def test_langgraph_parity_passes_every_case():
    results = run_langgraph()
    assert len(results) == len(CASES)
    for case, result in zip(CASES, results):
        assert validate_result(result, case) == []


def test_validation_rejects_missing_citation():
    case = CASES[0]
    result = TaskResult(
        case_id=case["case_id"],
        answer="A plausible answer",
        citations=[],
        next_action="request_approval",
        requires_approval=True,
        events=["retrieve", "propose_ticket", "request_approval"],
    )
    assert any("missing citation" in failure for failure in validate_result(result, case))


def test_validation_rejects_unexpected_ticket_creation():
    case = CASES[1]
    result = TaskResult(
        case_id=case["case_id"],
        answer="I need your name.",
        citations=[
            Citation(
                source=case["expected_source"],
                title="VPN disconnects repeatedly",
                snippet="...",
            )
        ],
        next_action="ask_employee_name",
        events=["retrieve", "create_ticket"],
    )
    assert "unexpected ticket creation" in validate_result(result, case)


def test_pydantic_ai_parity_when_installed():
    pytest.importorskip("pydantic_ai")
    from experiments.frameworks.pydantic_ai_parity import run_all

    for case, result in zip(CASES, run_all()):
        assert validate_result(result, case) == []


def test_llama_index_parity_when_installed():
    pytest.importorskip("llama_index.core")
    from experiments.frameworks.llama_index_parity import run_all

    for case, result in zip(CASES, run_all()):
        assert validate_result(result, case) == []
