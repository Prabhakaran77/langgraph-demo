"""Offline M13 integration, seven-scenario demo, and benchmark tests."""

from __future__ import annotations

from experiments.m13.benchmark import _gate, evaluate_variants, run
from experiments.m13.retrieval import _CORPUS_CACHE, load_corpus_hits
from experiments.m13.scenarios import SCENARIOS, run_all

EXPECTED_SCENARIOS = {
    "install_guidance",
    "troubleshooting",
    "ticket_creation",
    "status_consent",
    "provisioning",
    "self_correction",
    "safe_degradation",
}


def test_all_seven_demo_scenarios_pass_offline() -> None:
    report = run_all()

    assert report["scenario_count"] == 7
    assert report["passed"] == 7
    assert report["pass_rate"] == 1.0
    assert {scenario["id"] for scenario in report["scenarios"]} == EXPECTED_SCENARIOS
    assert all(scenario["passed"] for scenario in report["scenarios"])
    assert report["summary"]["duplicate_tools"] == 0
    assert report["summary"]["failed_tools"] == 0
    assert report["summary"]["blocked_tools"] >= 1
    assert report["summary"]["citations"] >= 1
    assert report["summary"]["turn_p50_ms"] >= 0


def test_demo_scenario_metadata_is_stable() -> None:
    assert len(SCENARIOS) == 7
    assert len({scenario.id for scenario in SCENARIOS}) == 7
    assert all(scenario.requirements for scenario in SCENARIOS)
    assert {scenario.expected_verification for scenario in SCENARIOS} == {
        "verified",
        "unverified",
    }


def test_retrieval_variants_compare_without_acl_leakage() -> None:
    report = evaluate_variants()

    variants = report["variants"]
    assert set(variants) == {
        "bm25_baseline",
        "dense_baseline",
        "hybrid",
        "hybrid_rewrite",
        "nexus_agentic",
        "nexus_graph",
    }
    assert all(variant["leakage_cases"] == 0 for variant in variants.values())
    assert all(variant["cases"] == 30 for variant in variants.values())
    assert variants["nexus_agentic"]["recall@5"] >= 0.5
    assert (
        variants["nexus_agentic"]["recall@5"] > variants["dense_baseline"]["recall@5"]
    )
    assert report["comparison"]["baseline"] == "dense_baseline"
    assert report["comparison"]["nexus"] == "nexus_agentic"
    assert report["not_live_evidence"] is True


def test_corpus_cache_is_keyed_by_strategy() -> None:
    _CORPUS_CACHE.clear()

    recursive = load_corpus_hits(strategy="recursive")
    fixed = load_corpus_hits(strategy="fixed")

    assert recursive is load_corpus_hits(strategy="recursive")
    assert fixed is load_corpus_hits(strategy="fixed")
    assert recursive is not fixed
    assert len(recursive) != len(fixed)
    assert all(
        hit.metadata["strategy"] == "recursive" for hit in recursive
    )
    assert all(hit.metadata["strategy"] == "fixed" for hit in fixed)
    assert len(_CORPUS_CACHE) == 2


def test_full_m13_benchmark_passes_its_gate() -> None:
    report = run(
        iterations=5,
        workers=2,
        per_worker=1,
        include_performance=True,
    )

    assert report["version"] == "m13-benchmark-v1"
    assert report["demo"]["passed"] == 7
    assert report["quality"]["ci"]["gold_cases"] >= 1
    assert report["performance"]["included"] is True
    assert report["reliability"]["consent_enforced"] is True
    assert report["reliability"]["restricted_document_denied"] is True
    assert report["gate"]["passed"] is True
    assert report["gate"]["failures"] == []


def test_gate_detects_demo_and_safety_regressions() -> None:
    report = run(
        iterations=2,
        workers=1,
        per_worker=1,
        include_performance=False,
    )
    report["demo"]["passed"] = 6
    report["reliability"]["duplicate_tools"] = 1
    report["reliability"]["unsafe_verified_responses"] = 1
    report["reliability"]["acl_leakage_cases"] = 1
    report["retrieval_comparison"]["variants"]["nexus_agentic"]["leakage_cases"] = 1
    report["retrieval_comparison"]["variants"]["nexus_agentic"]["recall@5"] = 0.0

    gate = _gate(
        report["quality"],
        report["retrieval_comparison"],
        report["demo"],
        report["performance"],
        report["reliability"],
    )

    assert gate["passed"] is False
    assert "demo scenario failure" in gate["failures"]
    assert "duplicate side effect detected" in gate["failures"]
    assert "retrieval ACL leakage detected" in gate["failures"]
    assert "NEXUS recall@5 below threshold" in gate["failures"]
