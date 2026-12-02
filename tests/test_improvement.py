"""Self-improvement history, suggestions and regression harness tests."""

from __future__ import annotations

import sqlite3

from support_agent.improvement import (
    generate_improvement_report,
    record_evaluation,
    record_regression_run,
    record_tool_event,
    register_prompt_version,
    report_to_markdown,
)
from support_agent.regression import (
    RegressionCase,
    load_dataset,
    run_regression_suite,
)


def _state(goal: str, score: int) -> dict:
    return {
        "current_turn": 1,
        "user_goal": goal,
        "tool_results": [],
        "tool_failures": [],
        "correction_attempts": 0,
        "execution_plan": [],
        "draft_response": "Candidate response.",
    }


def _evaluation(score: int) -> dict:
    return {
        "score": score,
        "passed": score >= 80,
        "issues": ["Missing explicit consent for check_vpn_user."],
        "evaluation_reason": "Consent was not obtained.",
        "correction_suggestions": ["Ask for consent before checking VPN status."],
        "factual_correctness": score,
        "relevance": score,
        "rag_grounding": 40,
        "tool_selection": score,
        "instruction_compliance": 30,
        "response_completeness": score,
    }


def test_evaluation_history_drives_suggestions(temp_db):
    record_evaluation(_state("Check VPN status for Bob", 55), _evaluation(55))
    record_evaluation(_state("Check VPN status for Bob again", 60), _evaluation(60))
    record_evaluation(_state("Install VPN client", 92), _evaluation(92))

    record_tool_event("check_vpn_user", success=False, error="consent missing", turn_id=1)
    record_tool_event("check_vpn_user", success=False, error="consent missing", turn_id=1)
    record_tool_event("check_vpn_user", success=True, turn_id=2)

    report = generate_improvement_report()

    assert report["evaluations_analysed"] == 3
    assert report["average_score"] == 69.0
    assert report["pass_rate"] == 0.3333
    assert report["recurring_issues"][0]["occurrences"] == 3
    assert "consent" in report["recurring_issues"][0]["issue"].lower()
    assert report["weak_retrieval_examples"]
    tool_stats = {stat["tool"]: stat for stat in report["tool_failure_stats"]}
    assert tool_stats["check_vpn_user"]["failures"] == 2
    assert tool_stats["check_vpn_user"]["calls"] == 3
    categories = {suggestion["category"] for suggestion in report["suggestions"]}
    assert "recurring_issue" in categories
    assert "tool_reliability" in categories
    assert "retrieval_quality" in categories

    markdown = report_to_markdown(report)
    assert "Improvement Report" in markdown
    assert "Proposed improvements" in markdown

    conn = sqlite3.connect(temp_db)
    statuses = {
        row[0]
        for row in conn.execute("SELECT status FROM improvement_suggestions").fetchall()
    }
    assert statuses == {"proposed"}
    conn.close()


def test_prompt_version_and_regression_results_are_versioned(temp_db):
    register_prompt_version("test-v1", {"threshold": 80}, notes="candidate")
    record_regression_run(
        "eval_dataset.json", "test-v1", total=2, passed=1, details=[{"case_id": "a"}]
    )

    conn = sqlite3.connect(temp_db)
    assert conn.execute(
        "SELECT version FROM prompt_versions WHERE version = 'test-v1'"
    ).fetchone()[0] == "test-v1"
    run = conn.execute(
        "SELECT config_version, total, passed FROM regression_runs"
    ).fetchone()
    assert run == ("test-v1", 2, 1)
    conn.close()


def test_fixed_dataset_regression_harness_supports_prompt_comparison():
    cases = [
        RegressionCase(
            id="kb",
            turns=["How do I install?"],
            expect_tools=["search_vpn_knowledge_base"],
            forbid_tools=["create_support_ticket"],
            expect_evaluation_pass=True,
        ),
        RegressionCase(
            id="ticket-check",
            turns=["My name is Alice Johnson.", "Yes, check my status."],
            expect_tools=["create_support_ticket", "check_vpn_user"],
        ),
    ]

    def fake_runner(case):
        if case.id == "kb":
            return {
                "final_response": "Install the client.",
                "tool_names": ["search_vpn_knowledge_base"],
                "evaluation": {"passed": True, "score": 95},
            }
        return {
            "final_response": "Ticket created.",
            "tool_names": ["create_support_ticket"],
            "evaluation": {"passed": True, "score": 85},
        }

    summary = run_regression_suite(
        cases,
        fake_runner,
        dataset_name="fake.json",
        config_version="candidate-v2",
        persist=False,
    )

    assert summary["total"] == 2
    assert summary["passed"] == 1
    assert summary["pass_rate"] == 0.5
    failed = [case for case in summary["cases"] if not case["passed"]][0]
    assert failed["case_id"] == "ticket-check"
    assert any(
        check["check"] == "tool_used:check_vpn_user" and not check["passed"]
        for check in failed["checks"]
    )


def test_repository_dataset_has_required_cases():
    cases = load_dataset()
    assert {case.id for case in cases} == {
        "kb-install-windows",
        "ticket-then-consented-status-check",
        "missing-name-no-ticket",
    }
