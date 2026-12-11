"""Run the M2 framework-parity contract and write a machine-readable report.

LangGraph runs in the project venv. Optional frameworks run in isolated venvs:

    python experiments/frameworks/run_parity.py \
      --external pydantic_ai=/tmp/nexus-frameworks/pydantic/bin/python \
      --external llama_index=/tmp/nexus-frameworks/llama/bin/python \
      --json-out reports/m2_framework_parity_2026-12-11.json

The runner measures runtime after imports, counts implementation LOC, validates
every case against the shared contract, and records failures verbatim.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.frameworks.task_contract import (  # noqa: E402
    CASES,
    TaskResult,
    count_code_lines,
    validate_result,
)

FRAMEWORKS: Dict[str, Dict[str, Any]] = {
    "langgraph": {
        "label": "LangGraph",
        "module": "experiments.frameworks.langgraph_parity",
        "script": "experiments/frameworks/langgraph_parity.py",
        "python": sys.executable,
        "setup_note": "Already installed as the production baseline.",
    },
    "pydantic_ai": {
        "label": "Pydantic AI",
        "module": "experiments.frameworks.pydantic_ai_parity",
        "script": "experiments/frameworks/pydantic_ai_parity.py",
        "python": None,
        "setup_note": "Isolated venv: pydantic-ai-slim==2.80.0.",
    },
    "llama_index": {
        "label": "LlamaIndex Workflows",
        "module": "experiments.frameworks.llama_index_parity",
        "script": "experiments/frameworks/llama_index_parity.py",
        "python": None,
        "setup_note": "Isolated venv: llama-index-core==0.14.26.",
    },
}

SENTINEL = "__PARITY_JSON__"


def _run_framework(name: str, python: str) -> Dict[str, Any]:
    spec = FRAMEWORKS[name]
    code = (
        "import json, time\n"
        f"from {spec['module']} import run_all\n"
        "start = time.perf_counter()\n"
        "results = run_all()\n"
        "elapsed = (time.perf_counter() - start) * 1000\n"
        f"print('{SENTINEL}' + json.dumps({{"
        "'runtime_ms': elapsed, "
        "'results': [result.model_dump() for result in results]"
        "}))\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(PROJECT_ROOT),
        "PYDANTIC_AI_NO_BANNER": "1",
    }
    started = time.perf_counter()
    proc = subprocess.run(
        [python, "-c", code],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    wall_ms = round((time.perf_counter() - started) * 1000)
    stdout = proc.stdout
    payload: Optional[Dict[str, Any]] = None
    for line in stdout.splitlines():
        if line.startswith(SENTINEL):
            payload = json.loads(line[len(SENTINEL):])
            break
    if proc.returncode != 0 or payload is None:
        return {
            "framework": name,
            "label": spec["label"],
            "status": "error",
            "runtime_ms": None,
            "wall_ms": wall_ms,
            "loc": count_code_lines(PROJECT_ROOT / spec["script"]),
            "cases": [],
            "failures": [
                f"exit={proc.returncode}",
                (proc.stderr or stdout).strip()[-1000:],
            ],
        }

    case_by_id = {case["case_id"]: case for case in CASES}
    cases: List[Dict[str, Any]] = []
    failures: List[str] = []
    for raw in payload["results"]:
        result = TaskResult.model_validate(raw)
        case = case_by_id[result.case_id]
        case_failures = validate_result(result, case)
        cases.append(
            {
                "case_id": result.case_id,
                "passed": not case_failures,
                "next_action": result.next_action,
                "citations": [citation.source for citation in result.citations],
                "events": result.events,
                "failures": case_failures,
            }
        )
        failures.extend(f"{result.case_id}: {failure}" for failure in case_failures)

    return {
        "framework": name,
        "label": spec["label"],
        "status": "passed" if not failures else "failed",
        "runtime_ms": round(payload["runtime_ms"], 2),
        "wall_ms": wall_ms,
        "loc": count_code_lines(PROJECT_ROOT / spec["script"]),
        "setup_note": spec["setup_note"],
        "cases": cases,
        "failures": failures,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run M2 framework parity.")
    parser.add_argument(
        "--external",
        action="append",
        default=[],
        metavar="NAME=PYTHON",
        help="Interpreter for an optional framework, e.g. pydantic_ai=/tmp/v/bin/python",
    )
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args(argv)

    interpreters = {name: spec["python"] for name, spec in FRAMEWORKS.items()}
    for item in args.external:
        name, _, python = item.partition("=")
        if name not in FRAMEWORKS:
            parser.error(f"unknown framework: {name}")
        interpreters[name] = python

    implementations: List[Dict[str, Any]] = []
    for name in FRAMEWORKS:
        python = interpreters[name]
        if not python:
            implementations.append(
                {
                    "framework": name,
                    "label": FRAMEWORKS[name]["label"],
                    "status": "not_run",
                    "runtime_ms": None,
                    "wall_ms": None,
                    "loc": count_code_lines(PROJECT_ROOT / FRAMEWORKS[name]["script"]),
                    "setup_note": FRAMEWORKS[name]["setup_note"],
                    "cases": [],
                    "failures": ["no interpreter supplied"],
                }
            )
            continue
        implementations.append(_run_framework(name, python))

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "contract_version": "m2-v1",
        "cases": CASES,
        "implementations": implementations,
        "passed": sum(1 for item in implementations if item["status"] == "passed"),
        "runnable": sum(
            1 for item in implementations if item["status"] in {"passed", "failed"}
        ),
    }
    text = json.dumps(report, indent=2, default=str)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text, encoding="utf-8")
    print(text)
    return 0 if all(
        item["status"] == "passed"
        for item in implementations
        if item["status"] != "not_run"
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
