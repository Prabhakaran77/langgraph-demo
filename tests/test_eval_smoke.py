"""Tests for the offline evaluation smoke and release-gate script."""

from __future__ import annotations

from experiments.eval.run_eval import check, main, run


def test_evaluation_smoke_produces_report() -> None:
    report = run(k=4)
    assert report["gold_version"] == "rag-gold-v1"
    assert report["retrieval"]["cases"] >= 1
    assert report["answers"]["cases"] >= 1
    assert report["ci"]["min_faithfulness"] > 0


def test_evaluation_gate_passes_offline_answer_cases() -> None:
    assert check(run()) == []


def test_evaluation_gate_detects_regressions() -> None:
    report = run()
    report["answers"]["metrics"]["faithfulness"] = 0.0
    report["contamination"]["contaminated"] = True
    failures = check(report)
    assert "answer faithfulness below threshold" in failures
    assert "evaluation dataset overlaps the corpus" in failures


def test_evaluation_main_check_exit_code(capsys) -> None:
    assert main(["--check"]) == 0
    assert "EVAL GATE PASSED" in capsys.readouterr().err
