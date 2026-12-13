"""Offline evaluation smoke run for CI and local use.

Produces the M9 report consumed by the platform console and CI. Exits non-zero
only for answer-quality or dataset-hygiene regressions that do not require a
live retrieval backend.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from support_agent.platform.services import build_platform_services  # noqa: E402

MIN_FAITHFULNESS = 0.5


def run(*, k: int = 4) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        services = build_platform_services(db_path=Path(tmp) / "eval.db")
        report = services.evaluation_report(k=k)
    report["ci"] = {
        "min_faithfulness": MIN_FAITHFULNESS,
        "answer_cases": report["answers"]["cases"],
        "gold_cases": report["retrieval"]["cases"],
    }
    return report


def check(report: dict) -> list[str]:
    failures: list[str] = []
    if report["answers"]["cases"] < 1:
        failures.append("no answer evaluation cases")
    if report["retrieval"]["cases"] < 1:
        failures.append("no retrieval evaluation cases")
    if report["answers"]["metrics"].get("faithfulness", 0.0) < MIN_FAITHFULNESS:
        failures.append("answer faithfulness below threshold")
    if report["contamination"]["contaminated"]:
        failures.append("evaluation dataset overlaps the corpus")
    if report["answers"]["hallucination_risk"]["high"] > 1:
        failures.append("too many high-risk hallucination cases")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the offline evaluation smoke.")
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    report = run(k=args.k)
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    if args.check:
        failures = check(report)
        if failures:
            print("EVAL GATE FAILED: " + "; ".join(failures), file=sys.stderr)
            return 1
        print("EVAL GATE PASSED", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
