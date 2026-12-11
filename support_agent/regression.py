"""Fixed-dataset regression harness for prompt/configuration changes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from .improvement import record_regression_run
from .observability import (
    TurnTimer,
    new_request_id,
    new_turn_id,
    usage_totals,
)
from .prompts import PROMPT_VERSION
from .state import carry_state
from .tracing import run_config

DEFAULT_DATASET = Path(__file__).resolve().parent.parent / "eval_dataset.json"


class RegressionCase(BaseModel):
    id: str
    description: str = ""
    turns: List[str] = Field(default_factory=list)
    expect_tools: List[str] = Field(default_factory=list)
    forbid_tools: List[str] = Field(default_factory=list)
    expect_final_contains: List[str] = Field(default_factory=list)
    expect_final_not_contains: List[str] = Field(default_factory=list)
    expect_status: Optional[str] = None
    expect_evaluation_pass: Optional[bool] = None


def load_dataset(path: Optional[Path] = None) -> List[RegressionCase]:
    dataset_path = Path(path) if path else DEFAULT_DATASET
    payload = json.loads(dataset_path.read_text(encoding="utf-8"))
    raw_cases = payload.get("cases", payload) if isinstance(payload, dict) else payload
    return [RegressionCase(**case) for case in raw_cases]


def run_agent_case(
    agent: Any,
    case: RegressionCase,
    *,
    config: Optional[dict] = None,
) -> Dict[str, Any]:
    """Execute scripted turns against a compiled agent."""

    state: Dict[str, Any] = {"messages": []}
    result: Dict[str, Any] = {}
    usage = UsageMetadataCallbackHandler()
    timer = TurnTimer()
    request_id = new_request_id()
    for turn in case.turns:
        state["messages"] = list(state.get("messages") or []) + [
            HumanMessage(content=turn)
        ]
        base_config = config or run_config(
            run_name=f"regression-{case.id}",
            dataset_case=case.id,
            request_id=request_id,
            turn_id=new_turn_id(),
            callbacks=[usage],
        )
        if "callbacks" not in base_config:
            base_config = {**base_config, "callbacks": [usage]}
        result = agent.invoke(state, config=base_config)
        state = carry_state(result)

    tool_results = result.get("tool_results") or []
    tool_names = [result.get("tool") for result in tool_results]
    return {
        "case_id": case.id,
        "final_response": result.get("final_response") or "",
        "tool_names": tool_names,
        "evaluation": result.get("evaluation") or {},
        "execution_status": result.get("execution_status") or "",
        "correction_attempts": result.get("correction_attempts") or 0,
        "latency_ms": timer.elapsed_ms,
        "tokens": usage_totals(usage.usage_metadata),
        "state": result,
    }


def evaluate_case(case: RegressionCase, outcome: Dict[str, Any]) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    tool_names = outcome.get("tool_names") or []
    for tool in case.expect_tools:
        checks.append(
            {"check": f"tool_used:{tool}", "passed": tool in tool_names}
        )
    for tool in case.forbid_tools:
        checks.append(
            {"check": f"tool_not_used:{tool}", "passed": tool not in tool_names}
        )

    final_text = (outcome.get("final_response") or "").casefold()
    for substring in case.expect_final_contains:
        checks.append(
            {
                "check": f"final_contains:{substring}",
                "passed": substring.casefold() in final_text,
            }
        )
    for substring in case.expect_final_not_contains:
        checks.append(
            {
                "check": f"final_excludes:{substring}",
                "passed": substring.casefold() not in final_text,
            }
        )

    if case.expect_status is not None:
        checks.append(
            {
                "check": f"status:{case.expect_status}",
                "passed": outcome.get("execution_status") == case.expect_status,
            }
        )
    if case.expect_evaluation_pass is not None:
        checks.append(
            {
                "check": f"evaluation_pass:{case.expect_evaluation_pass}",
                "passed": bool(outcome.get("evaluation", {}).get("passed"))
                == case.expect_evaluation_pass,
            }
        )

    passed = all(check["passed"] for check in checks)
    return {
        "case_id": case.id,
        "description": case.description,
        "passed": passed,
        "checks": checks,
        "score": outcome.get("evaluation", {}).get("score"),
        "correction_attempts": outcome.get("correction_attempts", 0),
        "latency_ms": int(outcome.get("latency_ms") or 0),
        "tokens": outcome.get("tokens") or {},
        "final_response": outcome.get("final_response"),
    }


def run_regression_suite(
    cases: Sequence[RegressionCase],
    runner: Callable[[RegressionCase], Dict[str, Any]],
    *,
    dataset_name: str = "eval_dataset.json",
    config_version: str = PROMPT_VERSION,
    persist: bool = True,
) -> Dict[str, Any]:
    """Run cases and optionally persist the results for rollback decisions."""

    details: List[Dict[str, Any]] = []
    for case in cases:
        outcome = runner(case)
        details.append(evaluate_case(case, outcome))

    total = len(details)
    passed = sum(1 for detail in details if detail["passed"])
    total_latency_ms = sum(int(detail.get("latency_ms") or 0) for detail in details)
    token_totals = {
        field: sum(
            int((detail.get("tokens") or {}).get(field) or 0)
            for detail in details
        )
        for field in ("input_tokens", "output_tokens", "total_tokens")
    }
    summary = {
        "dataset": dataset_name,
        "config_version": config_version,
        "total": total,
        "passed": passed,
        "pass_rate": (passed / total) if total else 0.0,
        "total_latency_ms": total_latency_ms,
        "avg_latency_ms": round(total_latency_ms / total) if total else 0,
        "tokens": token_totals,
        "cases": details,
    }
    if persist:
        try:
            record_regression_run(
                dataset_name, config_version, total, passed, details
            )
        except Exception:
            # Regression output is still useful if analytics storage is offline.
            pass
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the fixed evaluation dataset against the live agent."
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument(
        "--config-version",
        default=PROMPT_VERSION,
        help="Label for the candidate prompt/configuration under test.",
    )
    parser.add_argument("--no-persist", action="store_true")
    parser.add_argument(
        "--json-out",
        type=Path,
        help="Write the full result JSON (including per-case checks) to this path.",
    )
    args = parser.parse_args(argv)

    cases = load_dataset(args.dataset)

    # Imported lazily so tests and offline report commands do not need an API key.
    from tech_support_agent import agent

    summary = run_regression_suite(
        cases,
        lambda case: run_agent_case(agent, case),
        dataset_name=str(args.dataset),
        config_version=args.config_version,
        persist=not args.no_persist,
    )
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(summary, indent=2, default=str),
            encoding="utf-8",
        )
    print(
        json.dumps(
            {
                key: value
                for key, value in summary.items()
                if key != "cases"
            },
            indent=2,
        )
    )
    for case in summary["cases"]:
        status = "PASS" if case["passed"] else "FAIL"
        tokens = case.get("tokens") or {}
        print(
            f"[{status}] {case['case_id']} score={case['score']} "
            f"latency={case.get('latency_ms', 0)}ms "
            f"tokens={tokens.get('total_tokens', 0)}"
        )
        for check in case["checks"]:
            if not check["passed"]:
                print(f"    failed: {check['check']}")
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
