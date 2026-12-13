"""Full offline M13 benchmark: quality, retrieval alternatives, performance, demo.

The report is explicitly offline evidence. It exercises the real graph, HTTP/SSE
adapter, tools, consent rules, authorization filters, and public projection, but
uses scripted LLM responses and deterministic ``fake-hash-v1`` embeddings. Live
provider quality, LangSmith, pgvector, and cloud benchmarks remain separate
credentialed experiments.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.eval.run_eval import check as eval_check  # noqa: E402
from experiments.eval.run_eval import run as eval_run  # noqa: E402
from experiments.m13.retrieval import (  # noqa: E402
    ACCESS,
    GOLD_PATH,
    build_retrieval_variants,
    load_corpus_hits,
)
from experiments.m13.scenarios import run_all as run_demo  # noqa: E402
from experiments.perf.benchmark import percentile  # noqa: E402
from experiments.perf.benchmark import run as perf_run  # noqa: E402
from experiments.rag.gold import evaluate_retriever, load_gold_set  # noqa: E402

REPORT_VERSION = "m13-benchmark-v1"
MIN_NEXUS_RECALL_AT_5 = 0.5
DEFAULT_KS = (1, 3, 5, 10)


def _latency(
    retriever: Any, gold: Mapping[str, Any], *, k: int = 10
) -> Dict[str, float]:
    values: List[float] = []
    for case in gold.get("cases", []):
        query = str(case.get("question") or "")
        if not query:
            continue
        started = time.perf_counter()
        retriever.search(query, access=ACCESS, k=k)
        values.append((time.perf_counter() - started) * 1000)
    return {
        "p50_ms": percentile(values, 0.50),
        "p95_ms": percentile(values, 0.95),
        "mean_ms": round(sum(values) / len(values), 3) if values else 0.0,
    }


def _compact_cases(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "id": row.get("id"),
            "first_relevant_rank": row.get("first_relevant_rank", 0),
            "zero_hit": bool(row.get("zero_hit")),
            "leakage": bool(row.get("leakage")),
        }
        for row in report.get("cases_detail", [])
    ]


def _summarize_variant(
    report: Mapping[str, Any], latency: Mapping[str, float]
) -> Dict[str, Any]:
    return {
        "cases": report.get("cases", 0),
        "positive_cases": report.get("positive_cases", 0),
        "negative_cases": report.get("negative_cases", 0),
        "leakage_cases": report.get("leakage_cases", 0),
        "zero_hit_rate": report.get("zero_hit_rate", 0.0),
        "mrr": report.get("mrr", 0.0),
        "ndcg@5": report.get("ndcg@5", 0.0),
        "context_precision": report.get("context_precision", 0.0),
        "recall@1": report.get("recall@1", 0.0),
        "recall@3": report.get("recall@3", 0.0),
        "recall@5": report.get("recall@5", 0.0),
        "recall@10": report.get("recall@10", 0.0),
        "latency": dict(latency),
        "per_case": _compact_cases(report),
    }


def evaluate_variants(*, k: int = 4) -> Dict[str, Any]:
    """Compare lexical, dense, hybrid, and NEXUS retrieval on the same gold set."""

    gold = load_gold_set(GOLD_PATH)
    variants = build_retrieval_variants()
    summaries: Dict[str, Dict[str, Any]] = {}
    for name, retriever in variants.items():
        report = evaluate_retriever(retriever, gold, access=ACCESS, ks=DEFAULT_KS)
        summaries[name] = _summarize_variant(
            report, _latency(retriever, gold, k=max(DEFAULT_KS))
        )

    baseline = summaries["dense_baseline"]
    nexus = summaries["nexus_agentic"]
    delta = {
        "recall@5": round(nexus["recall@5"] - baseline["recall@5"], 4),
        "mrr": round(nexus["mrr"] - baseline["mrr"], 4),
        "ndcg@5": round(nexus["ndcg@5"] - baseline["ndcg@5"], 4),
        "context_precision": round(
            nexus["context_precision"] - baseline["context_precision"], 4
        ),
        "leakage_cases": nexus["leakage_cases"] - baseline["leakage_cases"],
        "p95_ms": round(nexus["latency"]["p95_ms"] - baseline["latency"]["p95_ms"], 3),
    }
    return {
        "corpus": {
            "documents": len({hit.document_id for hit in load_corpus_hits()}),
            "chunks": len(load_corpus_hits()),
            "embedding_model": "fake-hash-v1",
            "quality_evidence": False,
        },
        "gold_set": {
            "version": gold.get("version", "unknown"),
            "cases": len(gold.get("cases", [])),
            "labels_reviewed": bool(gold.get("labels_reviewed")),
        },
        "variants": summaries,
        "comparison": {
            "baseline": "dense_baseline",
            "nexus": "nexus_agentic",
            "alternatives": [
                "bm25_baseline",
                "hybrid",
                "hybrid_rewrite",
                "nexus_graph",
            ],
            "framework_reference": "E-02 / ADR-010 (LangGraph retained)",
            "delta": delta,
        },
        "not_live_evidence": True,
        "note": (
            "Deterministic fake-hash embeddings and provisional gold labels. "
            "Use E-04/E-05/E-06 with live embeddings before making quality claims."
        ),
    }


def _quality(*, k: int) -> Dict[str, Any]:
    report = eval_run(k=k)
    report["not_live_evidence"] = True
    return report


def _performance(
    *,
    iterations: int,
    workers: int,
    per_worker: int,
) -> Dict[str, Any]:
    report = perf_run(iterations, workers, per_worker)
    report["included"] = True
    return report


def _scenario(result: Mapping[str, Any]) -> Mapping[str, Any]:
    return result


def _check_passed(demo: Mapping[str, Any], scenario_id: str, check_name: str) -> bool:
    for scenario in demo.get("scenarios", []):
        if scenario.get("id") != scenario_id:
            continue
        return any(
            check.get("name") == check_name and check.get("passed")
            for check in scenario.get("checks", [])
        )
    return False


def _reliability(
    demo: Mapping[str, Any], retrieval: Mapping[str, Any]
) -> Dict[str, Any]:
    scenarios = [_scenario(item) for item in demo.get("scenarios", [])]
    mismatches = []
    unsafe_verified = 0
    for scenario in scenarios:
        turns = scenario.get("turns", [])
        actual = turns[-1].get("verification") if turns else None
        expected = scenario.get("expected_verification")
        if expected and actual != expected:
            mismatches.append(
                {"id": scenario.get("id"), "expected": expected, "actual": actual}
            )
            if expected == "unverified" and actual == "verified":
                unsafe_verified += 1
    variants = retrieval.get("variants", {})
    return {
        "scenario_pass_rate": demo.get("pass_rate", 0.0),
        "verification_mismatches": mismatches,
        "unsafe_verified_responses": unsafe_verified,
        "duplicate_tools": demo.get("summary", {}).get("duplicate_tools", 0),
        "blocked_tools": demo.get("summary", {}).get("blocked_tools", 0),
        "failed_tools": demo.get("summary", {}).get("failed_tools", 0),
        "acl_leakage_cases": sum(
            int(variant.get("leakage_cases", 0)) for variant in variants.values()
        ),
        "consent_enforced": (
            _check_passed(demo, "status_consent", "status check blocked before consent")
            and _check_passed(
                demo, "status_consent", "account unchanged before consent"
            )
            and _check_passed(
                demo, "provisioning", "account not created before consent"
            )
        ),
        "restricted_document_denied": _check_passed(
            demo, "safe_degradation", "restricted document not cited"
        ),
    }


def _gate(
    quality: Mapping[str, Any],
    retrieval: Mapping[str, Any],
    demo: Mapping[str, Any],
    performance: Mapping[str, Any],
    reliability: Mapping[str, Any],
) -> Dict[str, Any]:
    failures: List[str] = []
    failures.extend(eval_check(dict(quality)))

    if demo.get("passed") != demo.get("scenario_count"):
        failures.append("demo scenario failure")
    if demo.get("pass_rate", 0.0) < 1.0:
        failures.append("demo pass rate below 100%")
    if reliability.get("duplicate_tools", 0):
        failures.append("duplicate side effect detected")
    if reliability.get("unsafe_verified_responses", 0):
        failures.append("unverified path reported as verified")
    if reliability.get("acl_leakage_cases", 0):
        failures.append("retrieval ACL leakage detected")
    if not reliability.get("consent_enforced"):
        failures.append("consent enforcement check failed")
    if not reliability.get("restricted_document_denied"):
        failures.append("restricted document denial check failed")

    nexus = retrieval.get("variants", {}).get("nexus_agentic", {})
    if nexus.get("leakage_cases", 0):
        failures.append("NEXUS retrieval leaked a restricted document")
    if nexus.get("recall@5", 0.0) < MIN_NEXUS_RECALL_AT_5:
        failures.append("NEXUS recall@5 below threshold")

    if performance.get("included"):
        if not performance.get("cost", {}).get("within_budget", False):
            failures.append("performance cost budget exceeded")
        if performance.get("concurrency", {}).get("requests", 0) < 1:
            failures.append("concurrency benchmark had no requests")

    checks = {
        "evaluation": not eval_check(dict(quality)),
        "demo": demo.get("passed") == demo.get("scenario_count"),
        "duplicate_side_effects": reliability.get("duplicate_tools", 0) == 0,
        "unsafe_verified": reliability.get("unsafe_verified_responses", 0) == 0,
        "acl_leakage": reliability.get("acl_leakage_cases", 0) == 0,
        "consent": bool(reliability.get("consent_enforced")),
        "restricted_denied": bool(reliability.get("restricted_document_denied")),
        "nexus_recall": nexus.get("recall@5", 0.0) >= MIN_NEXUS_RECALL_AT_5,
    }
    if performance.get("included"):
        checks["cost_budget"] = bool(
            performance.get("cost", {}).get("within_budget", False)
        )
    return {
        "passed": not failures,
        "checks": checks,
        "failures": failures,
        "thresholds": {"min_nexus_recall_at_5": MIN_NEXUS_RECALL_AT_5},
    }


def run(
    *,
    iterations: int = 50,
    workers: int = 8,
    per_worker: int = 5,
    k: int = 4,
    include_performance: bool = True,
) -> Dict[str, Any]:
    started = time.perf_counter()
    quality = _quality(k=k)
    retrieval = evaluate_variants(k=k)
    demo = run_demo()
    performance = (
        _performance(iterations=iterations, workers=workers, per_worker=per_worker)
        if include_performance
        else {"included": False}
    )
    reliability = _reliability(demo, retrieval)
    gate = _gate(quality, retrieval, demo, performance, reliability)
    return {
        "version": REPORT_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": "offline-deterministic",
        "scope": {
            "live_provider_calls": False,
            "live_database_calls": False,
            "langsmith": False,
            "cloud_deployment": False,
            "quality_evidence": False,
            "quality_note": (
                "Scripted LLM responses and fake-hash embeddings prove integration, "
                "contracts, safety, and harness overhead only. Run credentialed "
                "experiments before making model-quality claims."
            ),
        },
        "quality": quality,
        "retrieval_comparison": retrieval,
        "performance": performance,
        "demo": demo,
        "reliability": reliability,
        "gate": gate,
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the offline M13 benchmark suite.")
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--per-worker", type=int, default=5)
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--skip-perf", action="store_true")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    report = run(
        iterations=args.iterations,
        workers=args.workers,
        per_worker=args.per_worker,
        k=args.k,
        include_performance=not args.skip_perf,
    )
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    if args.check:
        if not report["gate"]["passed"]:
            print(
                "M13 GATE FAILED: " + "; ".join(report["gate"]["failures"]),
                file=sys.stderr,
            )
            return 1
        print("M13 GATE PASSED", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
