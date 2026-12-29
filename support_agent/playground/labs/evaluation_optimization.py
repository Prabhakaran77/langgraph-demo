"""Lab 4 - LLM Evaluation & Optimization.

Runs deterministic answer-quality strategy comparisons over the repository's
answer fixture and/or the provisional retrieval gold set, applies configurable
release-gate thresholds, and explains per-case failures with suggestions.
The strategy perturbations are deterministic teaching transforms, not live LLM
outputs; metrics are actually computed locally with platform.evaluation.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from ...db import PROJECT_ROOT
from ...platform.evaluation import AnswerCase, evaluate_answers, release_gate
from ...rag.access import RetrievalAccess, ensure_retrieval_access
from ..common import (
    as_choice,
    as_float,
    as_int,
    elapsed_ms,
    envelope,
    evaluation_result,
    evidence,
    field,
    options,
    reject_unknown,
    round4,
    trace_step,
)
from ..errors import PlaygroundUnavailableError, PlaygroundValidationError
from .rag_engineering import STRATEGIES as RETRIEVAL_STRATEGIES
from .rag_engineering import (
    _load_variants,
    _run_gold,
)

LAB_ID = "evaluation-optimization"

ANSWER_SCOPES = ("answers", "retrieval", "both")
ANSWER_STRATEGIES = ("reference", "concise", "extractive", "embellished")

LAB_FIELDS = [
    field(
        "dataset_scope",
        "Evaluation dataset",
        "select",
        "both",
        options=options(
            [
                ("answers", "Answer-quality fixture (5 cases)"),
                ("retrieval", "Retrieval gold set (30 provisional cases)"),
                ("both", "Both answer and retrieval datasets"),
            ]
        ),
        help_text=(
            "Answer cases are transformed by deterministic strategies; retrieval "
            "cases run the repository's local offline retrievers."
        ),
    ),
    field(
        "baseline_strategy",
        "Baseline answer strategy",
        "select",
        "concise",
        options=options(
            [
                ("reference", "Reference fixture answer"),
                ("concise", "Concise truncation (first 8 words)"),
                ("extractive", "Extractive context sentence"),
                ("embellished", "Embellished with unsupported claims"),
            ]
        ),
        help_text="Deterministic baseline transformation applied to each answer fixture case.",
    ),
    field(
        "candidate_strategy",
        "Candidate answer strategy",
        "select",
        "extractive",
        options=options(
            [
                ("reference", "Reference fixture answer"),
                ("concise", "Concise truncation (first 8 words)"),
                ("extractive", "Extractive context sentence"),
                ("embellished", "Embellished with unsupported claims"),
            ]
        ),
        help_text="Deterministic candidate transformation compared against the baseline.",
    ),
    field(
        "retrieval_baseline",
        "Baseline retriever",
        "select",
        "dense_baseline",
        options=options(
            [
                ("bm25_baseline", "BM25 lexical baseline"),
                ("dense_baseline", "Dense hash baseline (offline fake embeddings)"),
                ("hybrid", "Hybrid dense + BM25 with reranking"),
                ("hybrid_rewrite", "Hybrid with synonym rewrite"),
                ("nexus_agentic", "NEXUS agentic pipeline"),
                ("nexus_graph", "NEXUS graph pipeline"),
            ]
        ),
        help_text="Retriever evaluated as the baseline on the provisional gold set.",
    ),
    field(
        "retrieval_candidate",
        "Candidate retriever",
        "select",
        "hybrid",
        options=options(
            [
                ("bm25_baseline", "BM25 lexical baseline"),
                ("dense_baseline", "Dense hash baseline (offline fake embeddings)"),
                ("hybrid", "Hybrid dense + BM25 with reranking"),
                ("hybrid_rewrite", "Hybrid with synonym rewrite"),
                ("nexus_agentic", "NEXUS agentic pipeline"),
                ("nexus_graph", "NEXUS graph pipeline"),
            ]
        ),
        help_text="Retriever evaluated as the candidate on the provisional gold set.",
    ),
    field(
        "min_faithfulness",
        "Minimum faithfulness",
        "number",
        0.7,
        minimum=0.0,
        maximum=1.0,
        step=0.05,
        help_text="Release gate requires answer faithfulness at or above this threshold.",
    ),
    field(
        "max_high_risk_ratio",
        "Maximum high-risk ratio",
        "number",
        0.0,
        minimum=0.0,
        maximum=1.0,
        step=0.05,
        help_text="Release gate rejects the candidate when high hallucination-risk cases exceed this ratio.",
    ),
    field(
        "min_recall",
        "Minimum Recall@5",
        "number",
        0.65,
        minimum=0.0,
        maximum=1.0,
        step=0.05,
        help_text="Release gate requires retrieval Recall@5 at or above this threshold when retrieval data runs.",
    ),
    field(
        "top_k",
        "Retrieval cutoff",
        "number",
        5,
        minimum=1,
        maximum=10,
        step=1,
        help_text="Top-k cutoff for retrieval gold-set evaluation.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = {
    "id": LAB_ID,
    "label": "LLM Evaluation & Optimization",
    "tagline": "Measure quality, gate releases, and target fixes",
    "description": (
        "Compare baseline and candidate answer/retrieval strategies with "
        "deterministic local evaluators, configurable release gates, per-case "
        "failure inspection, and concrete optimization suggestions."
    ),
    "icon": "check",
    "step_labels": [
        "Learn",
        "Configure",
        "Execute",
        "Visualize",
        "Compare",
        "Evaluate",
        "Debug",
        "Save",
    ],
    "learn": {
        "objectives": [
            "Distinguish faithfulness, relevance, expected-term coverage, and hallucination risk.",
            "Compare baseline and candidate strategies on paired per-case metrics.",
            "Apply release gates that encode explicit quality thresholds.",
            "Turn failed cases into targeted optimization actions.",
        ],
        "concepts": [
            {
                "title": "Answer quality metrics",
                "body": (
                    "Faithfulness measures whether answer content is supported by "
                    "the supplied context, relevance measures alignment with the "
                    "question, and expected coverage checks required terms. These "
                    "deterministic lexical proxies are reproducible teaching signals, "
                    "not an LLM judge."
                ),
            },
            {
                "title": "Release gates",
                "body": (
                    "A gate converts metrics into a pass/fail decision with explicit "
                    "thresholds. Raising minimum faithfulness or lowering the allowed "
                    "high-risk ratio makes a gate stricter; retrieval recall is "
                    "checked when the retrieval gold set is included."
                ),
            },
            {
                "title": "Optimization loop",
                "body": (
                    "Inspect failed cases, identify whether the cause is unsupported "
                    "wording, missing expected concepts, relevance drift, or retrieval "
                    "misses, then change one configuration knob and re-run the comparison."
                ),
            },
        ],
        "evidence_guide": [
            "Actual: metric computation by platform.evaluation and local gold-set evaluation.",
            "Simulated: baseline/candidate answer text produced by deterministic teaching transforms.",
            "Offline deterministic: dense/hybrid retrievers use FakeEmbeddingProvider hash vectors, not neural embeddings.",
        ],
    },
    "config_fields": LAB_FIELDS,
    "default_config": LAB_DEFAULTS,
    "presets": [
        {
            "id": "release-check",
            "label": "Release gate check",
            "description": "Compare extractive answers and hybrid retrieval against baseline thresholds.",
            "config": {},
        },
        {
            "id": "answer-regression",
            "label": "Catch a hallucination regression",
            "description": "Baseline reference answers versus embellished candidate answers.",
            "config": {
                "dataset_scope": "answers",
                "baseline_strategy": "reference",
                "candidate_strategy": "embellished",
            },
        },
        {
            "id": "extractive-vs-concise",
            "label": "Extractive vs concise",
            "description": "Answer-only comparison of concise truncation and extractive selection.",
            "config": {
                "dataset_scope": "answers",
                "baseline_strategy": "concise",
                "candidate_strategy": "extractive",
            },
        },
        {
            "id": "retrieval-only",
            "label": "Retrieval benchmark only",
            "description": "Compare dense hash baseline with the agentic NEXUS pipeline.",
            "config": {
                "dataset_scope": "retrieval",
                "retrieval_baseline": "dense_baseline",
                "retrieval_candidate": "nexus_agentic",
            },
        },
    ],
    "capabilities": [
        "Deterministic answer strategy transformations and metric evaluation",
        "Platform release_gate with configurable thresholds",
        "Retrieval gold-set evaluation via experiments.rag.gold",
        "Per-case failure taxonomy and optimization suggestions",
    ],
    "notes": [
        "Answer strategies are deterministic teaching transforms over fixture answers, not generations from a live model.",
        "The 5-case answer fixture and 30-case retrieval gold set are provisional fixtures; labels_reviewed is false for retrieval.",
        "Dense/hybrid retrieval uses FakeEmbeddingProvider hash vectors and is not semantic-quality evidence.",
    ],
}

_STOPWORDS = {
    "the",
    "a",
    "an",
    "to",
    "of",
    "on",
    "for",
    "is",
    "do",
    "i",
    "my",
    "what",
    "how",
    "and",
    "or",
    "in",
    "if",
    "it",
    "after",
}
_WORD_RE = re.compile(r"[a-z0-9]+")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    retrieval_baseline = as_choice(
        merged.get("retrieval_baseline"),
        "retrieval_baseline",
        RETRIEVAL_STRATEGIES,
    )
    retrieval_candidate = as_choice(
        merged.get("retrieval_candidate"),
        "retrieval_candidate",
        RETRIEVAL_STRATEGIES,
    )
    scope = as_choice(merged.get("dataset_scope"), "dataset_scope", ANSWER_SCOPES)
    return {
        "dataset_scope": scope,
        "baseline_strategy": as_choice(
            merged.get("baseline_strategy"), "baseline_strategy", ANSWER_STRATEGIES
        ),
        "candidate_strategy": as_choice(
            merged.get("candidate_strategy"), "candidate_strategy", ANSWER_STRATEGIES
        ),
        "retrieval_baseline": retrieval_baseline,
        "retrieval_candidate": retrieval_candidate,
        "min_faithfulness": as_float(
            merged.get("min_faithfulness"),
            "min_faithfulness",
            minimum=0.0,
            maximum=1.0,
        ),
        "max_high_risk_ratio": as_float(
            merged.get("max_high_risk_ratio"),
            "max_high_risk_ratio",
            minimum=0.0,
            maximum=1.0,
        ),
        "min_recall": as_float(
            merged.get("min_recall"), "min_recall", minimum=0.0, maximum=1.0
        ),
        "top_k": as_int(merged.get("top_k"), "top_k", minimum=1, maximum=10),
    }


def _strategy_answer(case: Mapping[str, Any], strategy: str) -> str:
    answer = str(case.get("answer") or "").strip()
    context = str(case.get("context") or "").strip()
    question = str(case.get("question") or "").strip()
    if strategy == "reference":
        return answer
    if strategy == "concise":
        first = _SENTENCE_RE.split(answer)[0] if answer else ""
        return " ".join(first.split()[:8])
    if strategy == "extractive":
        sentences = [part.strip() for part in _SENTENCE_RE.split(context) if part.strip()]
        if not sentences:
            return ""
        query_terms = set(_WORD_RE.findall(question.casefold())) - _STOPWORDS
        best = max(
            sentences,
            key=lambda sentence: len(
                query_terms & set(_WORD_RE.findall(sentence.casefold()))
            ),
        )
        return best
    if strategy == "embellished":
        return (
            answer
            + " This always works for every employee and requires no verification."
        ).strip()
    raise PlaygroundValidationError(f"unsupported answer strategy: {strategy}")


def _load_answer_cases(root: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    path = root / "experiments" / "eval" / "answer_cases_v1.json"
    if not path.exists():
        raise PlaygroundUnavailableError(
            "Answer evaluation fixture is missing from the repository."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PlaygroundUnavailableError(
            f"Answer evaluation fixture could not be read ({type(exc).__name__})."
        ) from exc
    raw_cases = payload.get("cases") if isinstance(payload, Mapping) else None
    cases = [dict(item) for item in (raw_cases or []) if isinstance(item, Mapping)]
    if not cases:
        raise PlaygroundUnavailableError(
            "Answer evaluation fixture contains no usable cases."
        )
    return dict(payload), cases


def _evaluate_answer_strategy(
    cases: Sequence[Mapping[str, Any]], strategy: str
) -> Dict[str, Any]:
    answer_cases = [
        AnswerCase(
            question=str(case.get("question") or ""),
            answer=_strategy_answer(case, strategy),
            context=str(case.get("context") or ""),
            expected_terms=tuple(
                str(term) for term in (case.get("expected_terms") or [])
            ),
        )
        for case in cases
    ]
    report = evaluate_answers(answer_cases)
    transformed = [_strategy_answer(case, strategy) for case in cases]
    risks = dict(report.get("hallucination_risk") or {})
    case_count = max(1, int(report.get("cases") or 0))
    return {
        "strategy": strategy,
        "report": report,
        "answers": transformed,
        "high_risk_ratio": round4(float(risks.get("high", 0)) / case_count),
        "risk_counts": risks,
    }


def _suggestions_for(
    *,
    risk: str,
    metrics: Mapping[str, Any],
    expected_terms: Sequence[str],
) -> List[str]:
    suggestions: List[str] = []
    if risk in {"high", "medium"}:
        suggestions.append(
            "Remove unsupported wording or ground every claim in the supplied context."
        )
    if float(metrics.get("faithfulness") or 0.0) < 0.7:
        suggestions.append(
            "Keep answer claims aligned with sentences that actually appear in the context."
        )
    if float(metrics.get("expected_coverage") or 0.0) < 0.5:
        missing = [
            term
            for term in expected_terms
            if term.casefold()
            not in set(_WORD_RE.findall(str(metrics.get("answer", "")).casefold()))
        ]
        suggestions.append(
            "Cover the required expected concepts"
            + (f" (missing: {', '.join(missing[:4])})" if missing else "")
            + "."
        )
    if float(metrics.get("relevance") or 0.0) < 0.25:
        suggestions.append(
            "Answer the question directly and reuse the question's key intent terms."
        )
    if not suggestions:
        suggestions.append("No change required; candidate case passed all checks.")
    return suggestions


def _answer_section(
    cases: Sequence[Mapping[str, Any]],
    baseline_strategy: str,
    candidate_strategy: str,
    *,
    min_faithfulness: float,
) -> Dict[str, Any]:
    baseline = _evaluate_answer_strategy(cases, baseline_strategy)
    candidate = _evaluate_answer_strategy(cases, candidate_strategy)
    base_metrics = dict(baseline["report"].get("metrics") or {})
    cand_metrics = dict(candidate["report"].get("metrics") or {})
    deltas = {
        key: round4(float(cand_metrics.get(key, 0.0)) - float(base_metrics.get(key, 0.0)))
        for key in ("faithfulness", "relevance", "expected_coverage")
    }
    case_rows: List[Dict[str, Any]] = []
    failures: List[Dict[str, Any]] = []
    base_cases = list(baseline["report"].get("per_case") or [])
    cand_cases = list(candidate["report"].get("per_case") or [])
    for index, raw in enumerate(cases):
        base_row = dict(base_cases[index] if index < len(base_cases) else {})
        cand_row = dict(cand_cases[index] if index < len(cand_cases) else {})
        risk = str(cand_row.get("hallucination_risk") or "unknown")
        reasons: List[str] = []
        if risk in {"high", "medium"}:
            reasons.append(f"hallucination_risk_{risk}")
        if float(cand_row.get("faithfulness") or 0.0) < min_faithfulness:
            reasons.append("faithfulness_below_gate")
        if float(cand_row.get("expected_coverage") or 0.0) < 0.5:
            reasons.append("low_expected_coverage")
        if float(cand_row.get("relevance") or 0.0) < 0.25:
            reasons.append("low_relevance")
        if float(cand_row.get("faithfulness") or 0.0) < float(
            base_row.get("faithfulness") or 0.0
        ) - 0.05:
            reasons.append("regressed_vs_baseline")
        expected_terms = [str(term) for term in (raw.get("expected_terms") or [])]
        suggestion_input = {**cand_row, "answer": candidate["answers"][index]}
        suggestions = _suggestions_for(
            risk=risk,
            metrics=suggestion_input,
            expected_terms=expected_terms,
        )
        row = {
            "index": index + 1,
            "question": str(raw.get("question") or ""),
            "expected_terms": expected_terms,
            "baseline_answer": baseline["answers"][index],
            "candidate_answer": candidate["answers"][index],
            "baseline": base_row,
            "candidate": cand_row,
            "failure_reasons": reasons,
            "passed": not reasons,
            "suggestions": suggestions,
        }
        case_rows.append(row)
        if reasons:
            failures.append(
                {
                    "case": index + 1,
                    "question": row["question"],
                    "reasons": reasons,
                    "risk": risk,
                    "suggestions": suggestions,
                }
            )
    return {
        "baseline": {
            "strategy": baseline_strategy,
            "metrics": base_metrics,
            "risk_counts": baseline["risk_counts"],
            "high_risk_ratio": baseline["high_risk_ratio"],
            "answers": baseline["answers"],
            "per_case": base_cases,
        },
        "candidate": {
            "strategy": candidate_strategy,
            "metrics": cand_metrics,
            "risk_counts": candidate["risk_counts"],
            "high_risk_ratio": candidate["high_risk_ratio"],
            "answers": candidate["answers"],
            "per_case": cand_cases,
        },
        "deltas": deltas,
        "cases": case_rows,
        "failures": failures,
        "passed_cases": sum(1 for row in case_rows if row["passed"]),
        "case_count": len(case_rows),
    }


def _retrieval_metrics(summary: Mapping[str, Any]) -> Dict[str, Any]:
    def pick(*keys: str) -> Any:
        for key in keys:
            if key in summary and summary[key] is not None:
                return summary[key]
        return 0.0

    return {
        "recall_at_1": round4(pick("recall_at_1", "recall@1")),
        "recall_at_3": round4(pick("recall_at_3", "recall@3")),
        "recall_at_5": round4(pick("recall_at_5", "recall@5")),
        "mrr": round4(pick("mrr")),
        "ndcg_at_5": round4(pick("ndcg_at_5", "ndcg@5")),
        "context_precision": round4(pick("context_precision")),
        "leakage_cases": int(pick("leakage_cases")),
        "zero_hit_rate": round4(pick("zero_hit_rate")),
        "cases": int(pick("cases")),
    }


def _retrieval_section(
    *,
    root: Path,
    access: RetrievalAccess,
    baseline_name: str,
    candidate_name: str,
    top_k: int,
) -> Dict[str, Any]:
    from experiments.rag.gold import load_gold_set

    gold_path = root / "experiments" / "rag" / "gold_set_v1.json"
    if not gold_path.exists():
        raise PlaygroundUnavailableError(
            "Retrieval gold set is missing from the repository."
        )
    _, variants = _load_variants(root, "recursive")
    gold = load_gold_set(gold_path)
    baseline_started = time.perf_counter()
    baseline_raw = _run_gold(variants[baseline_name], gold, access, root=root)
    baseline_ms = elapsed_ms(baseline_started)
    candidate_started = time.perf_counter()
    candidate_raw = _run_gold(variants[candidate_name], gold, access, root=root)
    candidate_ms = elapsed_ms(candidate_started)
    base_metrics = _retrieval_metrics(baseline_raw["metrics"])
    cand_metrics = _retrieval_metrics(candidate_raw["metrics"])
    deltas = {
        key: (
            round4(float(cand_metrics[key]) - float(base_metrics[key]))
            if key != "leakage_cases"
            else int(cand_metrics[key]) - int(base_metrics[key])
        )
        for key in (
            "recall_at_1",
            "recall_at_3",
            "recall_at_5",
            "mrr",
            "ndcg_at_5",
            "context_precision",
            "leakage_cases",
            "zero_hit_rate",
        )
    }
    failures: List[Dict[str, Any]] = []
    case_rows: List[Dict[str, Any]] = []
    base_cases = list(baseline_raw.get("cases_detail") or [])
    cand_cases = list(candidate_raw.get("cases_detail") or [])
    candidate_case_map = {
        str(item.get("id") or index): item
        for index, item in enumerate(cand_cases)
    }
    suggestions: List[str] = []
    for index, base_row in enumerate(base_cases):
        case_id = str(base_row.get("id") or index)
        cand_row = candidate_case_map.get(case_id, cand_cases[index] if index < len(cand_cases) else {})
        reasons: List[str] = []
        if cand_row.get("leakage"):
            reasons.append("leakage")
        if cand_row.get("zero_hit") and not base_row.get("zero_hit"):
            reasons.append("new_zero_hit")
        if not cand_row.get("first_relevant_rank"):
            reasons.append("relevant_not_retrieved")
        row = {
            "id": case_id,
            "question": str(base_row.get("question") or ""),
            "baseline_first_relevant_rank": base_row.get("first_relevant_rank"),
            "candidate_first_relevant_rank": cand_row.get("first_relevant_rank"),
            "candidate_leakage": bool(cand_row.get("leakage")),
            "candidate_zero_hit": bool(cand_row.get("zero_hit")),
            "failure_reasons": reasons,
        }
        case_rows.append(row)
        if reasons:
            item = {
                "id": case_id,
                "question": row["question"],
                "reasons": reasons,
                "suggestions": [
                    "Tune chunking, query expansion, or reranking for this query."
                ],
            }
            failures.append(item)
    if float(cand_metrics["recall_at_5"]) < float(base_metrics["recall_at_5"]):
        suggestions.append(
            "Candidate retrieval recall regressed; inspect duplicate/irrelevant hits and rerank thresholds."
        )
    if int(cand_metrics["leakage_cases"]) > 0:
        suggestions.append(
            "Leakage cases must be fixed before release; enforce ACL filtering on every candidate."
        )
    if float(cand_metrics["zero_hit_rate"]) > float(base_metrics["zero_hit_rate"]):
        suggestions.append(
            "Reduce zero-hit cases with query normalization or chunk-level metadata filters."
        )
    if not suggestions:
        suggestions.append(
            "Retrieval metrics meet the baseline; keep monitoring per-case misses and provisional labels."
        )
    return {
        "dataset": {
            "version": str(gold.get("version") or ""),
            "dataset_id": str(gold.get("dataset_id") or ""),
            "status": str(gold.get("status") or ""),
            "labels_reviewed": bool(gold.get("labels_reviewed")),
            "case_count": len(gold.get("cases") or []),
        },
        "top_k": top_k,
        "authorized_forbidden_cases": int(
            baseline_raw.get("authorized_forbidden_cases") or 0
        )
        + int(candidate_raw.get("authorized_forbidden_cases") or 0),
        "baseline": {
            "strategy": baseline_name,
            "backend": baseline_raw.get("backend", ""),
            "metrics": base_metrics,
            "duration_ms": baseline_ms,
        },
        "candidate": {
            "strategy": candidate_name,
            "backend": candidate_raw.get("backend", ""),
            "metrics": cand_metrics,
            "duration_ms": candidate_ms,
        },
        "deltas": deltas,
        "cases": case_rows[:40],
        "failures": failures[:20],
        "failures_count": len(failures),
        "suggestions": suggestions,
    }


def run(
    config: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    platform: Any = None,
    project_root: Any = None,
) -> Dict[str, Any]:
    del platform  # evaluation lab is fully offline/deterministic
    access = ensure_retrieval_access(access)
    cfg = normalize_config(config)
    root = Path(project_root) if project_root is not None else PROJECT_ROOT
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []
    scope = cfg["dataset_scope"]

    answer_section: Dict[str, Any] | None = None
    if scope in {"answers", "both"}:
        load_started = time.perf_counter()
        metadata, cases = _load_answer_cases(root)
        load_ms = elapsed_ms(load_started)
        trace.append(
            trace_step(
                "load_answer_fixture",
                duration_ms=load_ms,
                summary=f"Loaded {len(cases)} answer evaluation case(s), version {metadata.get('version', '')}",
                evidence_kind="actual",
            )
        )
        answer_started = time.perf_counter()
        answer_section = _answer_section(
            cases,
            cfg["baseline_strategy"],
            cfg["candidate_strategy"],
            min_faithfulness=cfg["min_faithfulness"],
        )
        answer_ms = elapsed_ms(answer_started)
        trace.append(
            trace_step(
                "evaluate_answer_strategies",
                duration_ms=answer_ms,
                summary=(
                    f"{cfg['baseline_strategy']} faithfulness "
                    f"{answer_section['baseline']['metrics'].get('faithfulness', 0)} vs "
                    f"{cfg['candidate_strategy']} "
                    f"{answer_section['candidate']['metrics'].get('faithfulness', 0)}; "
                    f"{len(answer_section['failures'])} failing case(s)"
                ),
                evidence_kind="actual",
            )
        )
        trace.append(
            trace_step(
                "apply_answer_strategy_transforms",
                duration_ms=0.0,
                summary="Deterministic teaching transforms simulated baseline and candidate answer text",
                evidence_kind="simulated",
            )
        )
        if cfg["baseline_strategy"] == cfg["candidate_strategy"]:
            warnings.append(
                "Baseline and candidate answer strategies are identical; deltas will be zero."
            )

    retrieval_section: Dict[str, Any] | None = None
    if scope in {"retrieval", "both"}:
        retrieval_started = time.perf_counter()
        retrieval_section = _retrieval_section(
            root=root,
            access=access,
            baseline_name=cfg["retrieval_baseline"],
            candidate_name=cfg["retrieval_candidate"],
            top_k=cfg["top_k"],
        )
        retrieval_ms = elapsed_ms(retrieval_started)
        trace.append(
            trace_step(
                "evaluate_retrieval_gold_set",
                duration_ms=retrieval_ms,
                summary=(
                    f"{cfg['retrieval_candidate']} Recall@5 "
                    f"{retrieval_section['candidate']['metrics']['recall_at_5']} vs "
                    f"{cfg['retrieval_baseline']} "
                    f"{retrieval_section['baseline']['metrics']['recall_at_5']}; "
                    f"{retrieval_section['failures_count']} failing case(s)"
                ),
                evidence_kind="actual",
            )
        )
        if cfg["retrieval_baseline"] == cfg["retrieval_candidate"]:
            warnings.append(
                "Baseline and candidate retrievers are identical; deltas will be zero."
            )
        if not retrieval_section["dataset"]["labels_reviewed"]:
            warnings.append(
                "Retrieval gold-set labels are provisional (labels_reviewed=false)."
            )
        if retrieval_section["candidate"]["metrics"]["leakage_cases"] > 0:
            warnings.append("Candidate retrieval returned forbidden documents in at least one case.")
        if int(retrieval_section.get("authorized_forbidden_cases") or 0):
            warnings.append(
                f"{retrieval_section['authorized_forbidden_cases']} retrieval gold-set ACL "
                "negative hit(s) were documents authorized for your access tags; those hits "
                "are not counted as leakage."
            )

    gate_summary: Dict[str, Any] = {}
    if answer_section:
        gate_summary["faithfulness"] = answer_section["candidate"]["metrics"].get(
            "faithfulness", 0.0
        )
        gate_summary["high_risk_ratio"] = answer_section["candidate"][
            "high_risk_ratio"
        ]
    else:
        # Answer data not selected: gates on answer thresholds are not applicable.
        gate_summary["faithfulness"] = 1.0
        gate_summary["high_risk_ratio"] = 0.0
    if retrieval_section:
        gate_summary["recall"] = retrieval_section["candidate"]["metrics"].get(
            "recall_at_5", 0.0
        )
    gate = release_gate(
        gate_summary,
        min_recall=cfg["min_recall"],
        min_faithfulness=cfg["min_faithfulness"],
        max_high_risk_ratio=cfg["max_high_risk_ratio"],
    )
    gate_checks = [
        {
            "name": "gate_faithfulness",
            "passed": bool(gate["checks"].get("faithfulness", False)),
            "detail": (
                f"Candidate faithfulness {gate_summary['faithfulness']} "
                f"(threshold {cfg['min_faithfulness']})."
            ),
        },
        {
            "name": "gate_hallucination_risk",
            "passed": bool(gate["checks"].get("hallucination", False)),
            "detail": (
                f"High-risk ratio {gate_summary['high_risk_ratio']} "
                f"(max {cfg['max_high_risk_ratio']})."
            ),
        },
    ]
    if "recall" in gate["checks"]:
        gate_checks.append(
            {
                "name": "gate_retrieval_recall",
                "passed": bool(gate["checks"]["recall"]),
                "detail": (
                    f"Candidate Recall@5 {gate_summary['recall']} "
                    f"(threshold {cfg['min_recall']})."
                ),
            }
        )
    gate_checks.extend(
        [
            {
                "name": "candidate_answers_evaluated",
                "passed": bool(answer_section is not None),
                "detail": (
                    "Answer strategies evaluated on all fixture cases."
                    if answer_section
                    else "Answer dataset not selected."
                ),
            },
            {
                "name": "no_candidate_leakage",
                "passed": (
                    retrieval_section["candidate"]["metrics"]["leakage_cases"] == 0
                    if retrieval_section
                    else True
                ),
                "detail": (
                    f"{retrieval_section['candidate']['metrics']['leakage_cases']} leakage case(s)."
                    if retrieval_section
                    else "Retrieval dataset not selected."
                ),
            },
        ]
    )
    # Do not require optional dataset checks that were skipped by scope.
    applicable_checks = [
        check
        for check in gate_checks
        if not (
            check["name"] == "candidate_answers_evaluated"
            and answer_section is None
        )
    ]
    evaluation = evaluation_result(
        applicable_checks,
        summary=(
            "Release gate "
            + ("passed" if gate["passed"] else "failed")
            + f"; {len(answer_section['failures']) if answer_section else 0} answer failure(s)"
            + (
                f", {retrieval_section['failures_count']} retrieval failure(s)"
                if retrieval_section
                else ""
            )
            + "."
        ),
    )
    evaluation["passed"] = bool(gate["passed"])
    trace.append(
        trace_step(
            "apply_release_gate",
            duration_ms=0.0,
            summary=(
                f"Release gate {'passed' if gate['passed'] else 'failed'}: "
                + ", ".join(
                    f"{key}={'pass' if value else 'fail'}"
                    for key, value in gate["checks"].items()
                )
            ),
            evidence_kind="actual",
        )
    )

    metrics: Dict[str, Any] = {
        "gate_passed": bool(gate["passed"]),
        "baseline_high_risk_ratio": (
            answer_section["baseline"]["high_risk_ratio"] if answer_section else 0.0
        ),
        "candidate_high_risk_ratio": (
            answer_section["candidate"]["high_risk_ratio"] if answer_section else 0.0
        ),
        "latency_ms": elapsed_ms(started),
    }
    if answer_section:
        metrics.update(
            {
                "baseline_faithfulness": answer_section["baseline"]["metrics"]["faithfulness"],
                "candidate_faithfulness": answer_section["candidate"]["metrics"]["faithfulness"],
                "baseline_relevance": answer_section["baseline"]["metrics"]["relevance"],
                "candidate_relevance": answer_section["candidate"]["metrics"]["relevance"],
                "baseline_expected_coverage": answer_section["baseline"]["metrics"][
                    "expected_coverage"
                ],
                "candidate_expected_coverage": answer_section["candidate"]["metrics"][
                    "expected_coverage"
                ],
                "answer_faithfulness_delta": answer_section["deltas"]["faithfulness"],
                "answer_relevance_delta": answer_section["deltas"]["relevance"],
                "answer_coverage_delta": answer_section["deltas"]["expected_coverage"],
                "answer_failures": len(answer_section["failures"]),
                "answer_cases_passed": answer_section["passed_cases"],
                "answer_cases": answer_section["case_count"],
            }
        )
    if retrieval_section:
        base_metrics = retrieval_section["baseline"]["metrics"]
        cand_metrics = retrieval_section["candidate"]["metrics"]
        metrics.update(
            {
                "baseline_recall_at_5": base_metrics["recall_at_5"],
                "candidate_recall_at_5": cand_metrics["recall_at_5"],
                "baseline_mrr": base_metrics["mrr"],
                "candidate_mrr": cand_metrics["mrr"],
                "baseline_ndcg_at_5": base_metrics["ndcg_at_5"],
                "candidate_ndcg_at_5": cand_metrics["ndcg_at_5"],
                "candidate_leakage_cases": cand_metrics["leakage_cases"],
                "candidate_zero_hit_rate": cand_metrics["zero_hit_rate"],
                "retrieval_recall_delta": retrieval_section["deltas"]["recall_at_5"],
                "retrieval_failures": retrieval_section["failures_count"],
            }
        )

    result_payload = {
        "dataset_scope": scope,
        "thresholds": {
            "min_faithfulness": cfg["min_faithfulness"],
            "max_high_risk_ratio": cfg["max_high_risk_ratio"],
            "min_recall": cfg["min_recall"],
            "top_k": cfg["top_k"],
        },
        "release_gate": {
            "passed": bool(gate["passed"]),
            "checks": gate["checks"],
            "summary": gate_summary,
        },
        "answers": answer_section,
        "retrieval": retrieval_section,
        "suggestions": (
            (
                [
                    suggestion
                    for failure in answer_section["failures"]
                    for suggestion in failure["suggestions"]
                ]
            )
            if answer_section
            else []
        )
        + (retrieval_section["suggestions"] if retrieval_section else []),
        "label": (
            "Actual local evaluation metrics; answer strategies are deterministic "
            "teaching transforms, and dense/hybrid retrieval uses offline hash embeddings."
        ),
    }
    # De-duplicate repeated suggestions while preserving order.
    result_payload["suggestions"] = list(dict.fromkeys(result_payload["suggestions"]))[:12]

    if answer_section:
        primary_key = "candidate_faithfulness"
        primary_label = "Candidate answer faithfulness"
        primary_value = metrics[primary_key]
    else:
        primary_key = "candidate_recall_at_5"
        primary_label = "Candidate Recall@5 (provisional gold set)"
        primary_value = metrics[primary_key]

    evidence_items = [
        evidence(
            "actual",
            "Local deterministic evaluation metrics",
            (
                "Faithfulness, relevance, expected-term coverage, and risk buckets "
                "computed by platform.evaluation.evaluate_answers."
            ),
            source="platform.evaluation",
        ),
        evidence(
            "simulated",
            "Deterministic answer strategy transforms",
            (
                "Baseline/candidate answer text is generated by rule-based transforms "
                "over fixture cases, not by a live LLM."
            ),
            source="playground.evaluation_optimization",
        ),
    ]
    if retrieval_section:
        evidence_items.append(
            evidence(
                "actual",
                "Local retrieval gold-set evaluation",
                (
                    f"Evaluated {retrieval_section['dataset']['case_count']} provisional "
                    "cases under the caller's access policy; dense/hybrid vectors are "
                    "FakeEmbeddingProvider hash vectors."
                ),
                source="experiments.rag.gold",
            )
        )

    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"Release gate {'passed' if gate['passed'] else 'failed'} for scope "
            f"{scope}"
            + (
                f"; answer faithfulness {metrics['baseline_faithfulness']} -> "
                f"{metrics['candidate_faithfulness']}"
                if answer_section
                else ""
            )
            + (
                f"; retrieval Recall@5 {metrics['baseline_recall_at_5']} -> "
                f"{metrics['candidate_recall_at_5']}"
                if retrieval_section
                else ""
            )
            + "."
        ),
        metrics=metrics,
        primary_metric={
            "key": primary_key,
            "label": primary_label,
            "value": primary_value,
            "unit": "",
            "evidence": "actual",
        },
        result=result_payload,
        evaluation=evaluation,
        evidence_items=evidence_items,
        trace=trace,
        debug={
            "warnings": warnings,
            "errors": [],
            "notes": list(LAB_META["notes"]),
            "details": {
                "gate_checks": gate["checks"],
                "baseline_strategy": cfg["baseline_strategy"],
                "candidate_strategy": cfg["candidate_strategy"],
                "retrieval_baseline": cfg["retrieval_baseline"],
                "retrieval_candidate": cfg["retrieval_candidate"],
                "dataset_scope": scope,
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
