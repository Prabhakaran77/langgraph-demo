"""Evaluation history and the basic continuous-improvement pipeline.

The pipeline only writes observations, suggestions and regression results. It
never edits prompts or production code. Proposed changes require a human
approval plus a regression run against the fixed dataset.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .db import connect, db_connection
from .prompts import PROMPT_VERSION

LOGGER = logging.getLogger(__name__)

IMPROVEMENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS evaluation_history (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at             TEXT NOT NULL,
    turn_id                INTEGER,
    user_goal              TEXT,
    score                  INTEGER,
    passed                 INTEGER,
    issues                 TEXT,
    evaluation_reason      TEXT,
    correction_suggestions TEXT,
    dimensions             TEXT,
    correction_attempts    INTEGER,
    tool_calls             TEXT,
    tool_failures          TEXT,
    retrieval_used         INTEGER,
    prompt_version         TEXT,
    plan                   TEXT,
    final_response         TEXT
);

CREATE TABLE IF NOT EXISTS tool_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    turn_id     INTEGER,
    tool_name   TEXT NOT NULL,
    success     INTEGER NOT NULL,
    error       TEXT
);

CREATE TABLE IF NOT EXISTS improvement_suggestions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    category    TEXT NOT NULL,
    suggestion  TEXT NOT NULL,
    evidence    TEXT,
    status      TEXT NOT NULL DEFAULT 'proposed',
    UNIQUE(category, suggestion)
);

CREATE TABLE IF NOT EXISTS prompt_versions (
    version     TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    config_json TEXT,
    status      TEXT NOT NULL DEFAULT 'active',
    notes       TEXT
);

CREATE TABLE IF NOT EXISTS regression_runs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at     TEXT NOT NULL,
    dataset        TEXT,
    config_version TEXT,
    total          INTEGER,
    passed         INTEGER,
    pass_rate      REAL,
    details        TEXT
);
"""

DIMENSION_FIELDS = (
    "factual_correctness",
    "relevance",
    "rag_grounding",
    "tool_selection",
    "instruction_compliance",
    "response_completeness",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_improvement_schema(conn: Optional[sqlite3.Connection] = None) -> None:
    owns_connection = conn is None
    if conn is None:
        conn = connect()
    try:
        conn.executescript(IMPROVEMENT_SCHEMA)
        conn.commit()
    finally:
        if owns_connection:
            conn.close()


def _current_records(records: Optional[List[dict]], turn_id: int) -> List[dict]:
    return [record for record in (records or []) if record.get("turn_id") == turn_id]


def record_evaluation(state: dict, evaluation: dict) -> None:
    """Persist one judge result, including the evidence used for the decision."""

    turn_id = int(state.get("current_turn") or 0)
    tool_results = _current_records(state.get("tool_results"), turn_id)
    tool_failures = _current_records(state.get("tool_failures"), turn_id)
    retrieval_used = any(
        result.get("tool") == "search_vpn_knowledge_base" and result.get("success")
        for result in tool_results
    )
    dimensions = {
        field: evaluation.get(field)
        for field in DIMENSION_FIELDS
        if evaluation.get(field) is not None
    }

    with db_connection() as conn:
        ensure_improvement_schema(conn)
        conn.execute(
            """
            INSERT INTO evaluation_history (
                created_at, turn_id, user_goal, score, passed, issues,
                evaluation_reason, correction_suggestions, dimensions,
                correction_attempts, tool_calls, tool_failures, retrieval_used,
                prompt_version, plan, final_response
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _now(),
                turn_id,
                state.get("user_goal") or "",
                int(evaluation.get("score") or 0),
                1 if evaluation.get("passed") else 0,
                json.dumps(evaluation.get("issues") or []),
                evaluation.get("evaluation_reason") or "",
                json.dumps(evaluation.get("correction_suggestions") or []),
                json.dumps(dimensions),
                int(state.get("correction_attempts") or 0),
                json.dumps(
                    [
                        {
                            "tool": result.get("tool"),
                            "args": result.get("args"),
                            "success": result.get("success"),
                            "blocked": result.get("blocked"),
                            "skipped_duplicate": result.get("skipped_duplicate"),
                        }
                        for result in tool_results
                    ]
                ),
                json.dumps(tool_failures),
                1 if retrieval_used else 0,
                evaluation.get("prompt_version") or PROMPT_VERSION,
                json.dumps(state.get("execution_plan") or []),
                state.get("draft_response") or state.get("final_response") or "",
            ),
        )


def record_tool_event(
    tool_name: str,
    *,
    success: bool,
    error: str = "",
    turn_id: int = 0,
) -> None:
    with db_connection() as conn:
        ensure_improvement_schema(conn)
        conn.execute(
            """
            INSERT INTO tool_events (created_at, turn_id, tool_name, success, error)
            VALUES (?, ?, ?, ?, ?)
            """,
            (_now(), int(turn_id or 0), tool_name, 1 if success else 0, error),
        )


def register_prompt_version(
    version: str = PROMPT_VERSION,
    config: Optional[dict] = None,
    notes: str = "",
) -> None:
    with db_connection() as conn:
        ensure_improvement_schema(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO prompt_versions
                (version, created_at, config_json, status, notes)
            VALUES (?, ?, ?, 'active', ?)
            """,
            (version, _now(), json.dumps(config or {}, sort_keys=True), notes),
        )


def record_regression_run(
    dataset: str,
    config_version: str,
    total: int,
    passed: int,
    details: List[dict],
) -> None:
    pass_rate = (passed / total) if total else 0.0
    with db_connection() as conn:
        ensure_improvement_schema(conn)
        conn.execute(
            """
            INSERT INTO regression_runs
                (created_at, dataset, config_version, total, passed, pass_rate, details)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _now(),
                dataset,
                config_version,
                total,
                passed,
                pass_rate,
                json.dumps(details, default=str),
            ),
        )


def set_suggestion_status(suggestion_id: int, status: str) -> None:
    if status not in {"proposed", "approved", "rejected", "regressed"}:
        raise ValueError(f"Unsupported suggestion status: {status}")
    with db_connection() as conn:
        ensure_improvement_schema(conn)
        conn.execute(
            "UPDATE improvement_suggestions SET status = ? WHERE id = ?",
            (status, suggestion_id),
        )


def _save_suggestion(category: str, suggestion: str, evidence: str) -> None:
    with db_connection() as conn:
        ensure_improvement_schema(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO improvement_suggestions
                (created_at, category, suggestion, evidence, status)
            VALUES (?, ?, ?, ?, 'proposed')
            """,
            (_now(), category, suggestion, evidence),
        )


def _load_recent_evaluations(limit: int) -> List[dict]:
    with db_connection() as conn:
        ensure_improvement_schema(conn)
        rows = conn.execute(
            "SELECT * FROM evaluation_history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


def _tool_failure_stats() -> List[dict]:
    with db_connection() as conn:
        ensure_improvement_schema(conn)
        rows = conn.execute(
            """
            SELECT tool_name,
                   COUNT(*) AS calls,
                   SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failures
            FROM tool_events
            GROUP BY tool_name
            ORDER BY failures DESC, calls DESC
            """
        ).fetchall()
    return [
        {
            "tool": row["tool_name"],
            "calls": row["calls"],
            "failures": row["failures"] or 0,
            "failure_rate": (row["failures"] or 0) / row["calls"] if row["calls"] else 0,
        }
        for row in rows
    ]


def generate_improvement_report(limit: int = 200) -> Dict[str, Any]:
    """Analyse stored history and persist human-reviewable suggestions."""

    rows = _load_recent_evaluations(limit)
    total = len(rows)
    scores = [int(row.get("score") or 0) for row in rows]
    average_score = sum(scores) / total if total else 0.0
    pass_rate = (
        sum(1 for row in rows if row.get("passed")) / total if total else 0.0
    )

    issue_counter: Counter = Counter()
    issue_examples: Dict[str, List[str]] = {}
    dimension_values: Dict[str, List[int]] = {field: [] for field in DIMENSION_FIELDS}
    weak_retrieval: List[dict] = []

    for row in rows:
        try:
            issues = json.loads(row.get("issues") or "[]")
        except (TypeError, ValueError):
            issues = []
        for issue in issues:
            key = str(issue).strip().rstrip(".")
            if not key:
                continue
            issue_counter[key] += 1
            issue_examples.setdefault(key, [])
            if row.get("user_goal") and len(issue_examples[key]) < 3:
                issue_examples[key].append(row["user_goal"])

        try:
            dimensions = json.loads(row.get("dimensions") or "{}")
        except (TypeError, ValueError):
            dimensions = {}
        for field in DIMENSION_FIELDS:
            if isinstance(dimensions.get(field), (int, float)):
                dimension_values[field].append(int(dimensions[field]))

        grounding = dimensions.get("rag_grounding")
        low_grounding = isinstance(grounding, (int, float)) and grounding < 80
        missing_or_weak_retrieval = (
            not row.get("retrieval_used") and int(row.get("score") or 0) < 80
        )
        if (low_grounding or missing_or_weak_retrieval) and len(weak_retrieval) < 10:
            weak_retrieval.append(
                {
                    "user_goal": row.get("user_goal") or "(unknown)",
                    "score": row.get("score"),
                    "rag_grounding": grounding,
                    "issues": issues,
                    "created_at": row.get("created_at"),
                }
            )

    recurring_issues = [
        {
            "issue": issue,
            "occurrences": count,
            "example_goals": issue_examples.get(issue, []),
        }
        for issue, count in issue_counter.most_common(10)
        if count >= 2
    ]

    dimension_averages = {
        field: (sum(values) / len(values) if values else None)
        for field, values in dimension_values.items()
    }
    tool_stats = _tool_failure_stats()

    suggestions: List[dict] = []
    for item in recurring_issues:
        suggestions.append(
            {
                "category": "recurring_issue",
                "suggestion": f"Add an evaluation-driven fix or FAQ for: {item['issue']}",
                "evidence": f"{item['occurrences']} occurrences across recent evaluations.",
            }
        )
    for stat in tool_stats:
        if stat["failures"]:
            suggestions.append(
                {
                    "category": "tool_reliability",
                    "suggestion": (
                        f"Review executor instructions and validation for tool "
                        f"'{stat['tool']}' ({stat['failures']}/{stat['calls']} failed)."
                    ),
                    "evidence": f"Failure rate {stat['failure_rate']:.0%}.",
                }
            )
    if weak_retrieval:
        suggestions.append(
            {
                "category": "retrieval_quality",
                "suggestion": (
                    "Review knowledge-base coverage/chunking and add regression cases "
                    "for the weak retrieval topics listed in the report."
                ),
                "evidence": f"{len(weak_retrieval)} recent low-grounding evaluations.",
            }
        )
    if total and average_score < 80:
        suggestions.append(
            {
                "category": "prompt_quality",
                "suggestion": (
                    "Compare a candidate prompt/configuration against the fixed "
                    "evaluation dataset before approval; roll back if pass rate drops."
                ),
                "evidence": f"Average score {average_score:.1f} is below 80.",
            }
        )
    if not total:
        suggestions.append(
            {
                "category": "data_collection",
                "suggestion": "Run representative support conversations to populate evaluation history.",
                "evidence": "No evaluations stored yet.",
            }
        )

    for item in suggestions:
        _save_suggestion(item["category"], item["suggestion"], item["evidence"])

    return {
        "generated_at": _now(),
        "evaluations_analysed": total,
        "average_score": round(average_score, 2),
        "pass_rate": round(pass_rate, 4),
        "recurring_issues": recurring_issues,
        "dimension_averages": dimension_averages,
        "tool_failure_stats": tool_stats,
        "weak_retrieval_examples": weak_retrieval,
        "suggestions": suggestions,
        "prompt_version": PROMPT_VERSION,
    }


def report_to_markdown(report: Dict[str, Any]) -> str:
    lines = [
        "# VPN Support Agent — Improvement Report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Prompt version: {report['prompt_version']}",
        f"- Evaluations analysed: {report['evaluations_analysed']}",
        f"- Average score: {report['average_score']}",
        f"- Pass rate: {report['pass_rate']:.1%}",
        "",
        "## Recurring issues",
    ]
    if report["recurring_issues"]:
        for item in report["recurring_issues"]:
            lines.append(
                f"- **{item['occurrences']}×** {item['issue']} "
                f"(examples: {', '.join(item['example_goals']) or 'n/a'})"
            )
    else:
        lines.append("- No recurring issues detected.")

    lines.extend(["", "## Tool reliability"])
    if report["tool_failure_stats"]:
        for stat in report["tool_failure_stats"]:
            lines.append(
                f"- `{stat['tool']}`: {stat['failures']}/{stat['calls']} failures "
                f"({stat['failure_rate']:.0%})"
            )
    else:
        lines.append("- No tool events recorded.")

    lines.extend(["", "## Weak retrieval examples"])
    if report["weak_retrieval_examples"]:
        for item in report["weak_retrieval_examples"]:
            lines.append(
                f"- {item['user_goal']} (score={item['score']}, "
                f"rag_grounding={item['rag_grounding']})"
            )
    else:
        lines.append("- None detected.")

    lines.extend(["", "## Proposed improvements (require approval)"])
    if report["suggestions"]:
        for item in report["suggestions"]:
            lines.append(
                f"- **[{item['category']}]** {item['suggestion']} — {item['evidence']}"
            )
    else:
        lines.append("- No suggestions generated.")

    lines.extend(
        [
            "",
            "> Suggestions are stored with status `proposed`. Do not change production "
            "prompts or configuration until a candidate has passed the fixed regression "
            "dataset and been explicitly approved.",
        ]
    )
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv(
            Path(__file__).resolve().parent.parent / ".env", override=True
        )
    except ImportError:  # pragma: no cover - python-dotenv is a project dependency
        pass

    parser = argparse.ArgumentParser(description="Generate the self-improvement report.")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--approve", type=int, help="Mark a suggestion as approved.")
    parser.add_argument("--reject", type=int, help="Mark a suggestion as rejected.")
    args = parser.parse_args(argv)

    if args.approve is not None:
        set_suggestion_status(args.approve, "approved")
        print(f"Suggestion {args.approve} marked approved (requires regression testing).")
        return 0
    if args.reject is not None:
        set_suggestion_status(args.reject, "rejected")
        print(f"Suggestion {args.reject} marked rejected.")
        return 0

    report = generate_improvement_report(limit=args.limit)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(report_to_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
