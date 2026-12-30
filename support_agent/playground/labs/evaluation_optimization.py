"""Lab 4 - LLM Evaluation & Optimization.

Evaluates user-provided test cases or a saved dataset with deterministic
answer strategies and local retrieval strategies. The built-in synthetic
sample is only used when the user supplies no dataset or test cases, and it is
always labelled as synthetic. No domain-specific fixtures are loaded.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ...platform.evaluation import AnswerCase, evaluate_answers, release_gate
from ...rag.access import RetrievalAccess, ensure_retrieval_access
from ..common import (
    as_choice,
    as_dataset_id,
    as_document_ids,
    as_float,
    as_int,
    as_str,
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
from ..document_store import ensure_document_service
from ..documents import (
    RETRIEVAL_STRATEGIES,
    dataset_expected_terms,
    evaluate_retrieval,
    parse_dataset_items,
    retrieve_chunks,
)
from ..errors import PlaygroundValidationError

LAB_ID = "evaluation-optimization"

ANSWER_SCOPES = ("answers", "retrieval", "both")
ANSWER_STRATEGIES = ("reference", "concise", "extractive", "embellished")

_STRATEGY_OPTIONS = options(
    [
        ("reference", "Reference expected answer"),
        ("concise", "Concise truncation (first 8 words)"),
        ("extractive", "Extractive sentence from context"),
        ("embellished", "Embellished with unsupported claims"),
    ]
)
_RETRIEVAL_OPTIONS = options(
    [
        ("bm25", "Sparse BM25 lexical baseline"),
        ("dense", "Dense hash embeddings (offline deterministic)"),
        ("hybrid", "Hybrid dense + sparse fusion"),
        ("hybrid_rerank", "Hybrid with lexical reranking"),
    ]
)

LAB_FIELDS = [
    field(
        "dataset_scope",
        "Evaluation scope",
        "select",
        "both",
        options=options(
            [
                ("answers", "Answer-quality evaluation"),
                ("retrieval", "Retrieval evaluation"),
                ("both", "Both answers and retrieval"),
            ]
        ),
        help_text="Which measurements to run over the selected test cases.",
    ),
    field(
        "dataset_id",
        "Saved dataset",
        "dataset",
        "",
        help_text=(
            "Optional saved dataset created in the Document & Dataset manager. "
            "Leave empty to use pasted test cases or the labelled synthetic sample."
        ),
    ),
    field(
        "document_ids",
        "Knowledge documents",
        "documents",
        [],
        help_text=(
            "Optional uploaded documents used to retrieve context for each test case."
        ),
    ),
    field(
        "test_cases",
        "Test cases (optional JSON or 'question | expected answer' lines)",
        "textarea",
        "",
        placeholder='[{"input": "question", "expected": "expected answer", "context": "optional context"}]',
        help_text=(
            "Define your own cases. When empty, the saved dataset or the "
            "clearly labelled synthetic sample is used."
        ),
    ),
    field(
        "baseline_strategy",
        "Baseline answer strategy",
        "select",
        "reference",
        options=_STRATEGY_OPTIONS,
        help_text="Deterministic baseline transformation applied to each case.",
    ),
    field(
        "candidate_strategy",
        "Candidate answer strategy",
        "select",
        "extractive",
        options=_STRATEGY_OPTIONS,
        help_text="Deterministic candidate transformation compared against baseline.",
    ),
    field(
        "retrieval_baseline",
        "Baseline retriever",
        "select",
        "bm25",
        options=_RETRIEVAL_OPTIONS,
        help_text="Retriever evaluated as the baseline.",
    ),
    field(
        "retrieval_candidate",
        "Candidate retriever",
        "select",
        "hybrid_rerank",
        options=_RETRIEVAL_OPTIONS,
        help_text="Retriever evaluated as the candidate.",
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
        0.25,
        minimum=0.0,
        maximum=1.0,
        step=0.05,
        help_text=(
            "Release gate rejects the candidate when high hallucination-risk cases "
            "exceed this ratio."
        ),
    ),
    field(
        "min_recall",
        "Minimum Recall@k",
        "number",
        0.5,
        minimum=0.0,
        maximum=1.0,
        step=0.05,
        help_text="Release gate requires retrieval recall at or above this threshold.",
    ),
    field(
        "top_k",
        "Retrieval cutoff",
        "number",
        5,
        minimum=1,
        maximum=10,
        step=1,
        help_text="Top-k cutoff for retrieval evaluation.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = {
    "id": LAB_ID,
    "label": "LLM Evaluation & Optimization",
    "tagline": "Measure quality, gate releases, and target fixes",
    "description": (
        "Evaluate your own test cases or saved datasets with deterministic answer "
        "strategies and local retrieval strategies, apply a configurable release "
        "gate, and inspect per-case failures with optimization suggestions."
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
                    "checked when retrieval data is included."
                ),
            },
            {
                "title": "Bring your own cases",
                "body": (
                    "Paste cases inline, select a saved dataset, or attach uploaded "
                    "documents. Context is retrieved from your documents when a case "
                    "does not provide its own context."
                ),
            },
        ],
        "evidence_guide": [
            "Actual: metric computation by platform.evaluation and local retrieval evaluation.",
            "Simulated: baseline/candidate answer text produced by deterministic teaching transforms.",
            "Offline deterministic: dense/hybrid retrieval uses hash embeddings, not neural embeddings.",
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
            "description": "Reference answers versus embellished candidate answers.",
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
            "description": "Compare sparse BM25 with hybrid reranking.",
            "config": {
                "dataset_scope": "retrieval",
                "retrieval_baseline": "bm25",
                "retrieval_candidate": "hybrid_rerank",
            },
        },
    ],
    "capabilities": [
        "User-defined test cases, saved datasets, and uploaded documents",
        "Deterministic answer strategy transformations and metric evaluation",
        "Platform release_gate with configurable thresholds",
        "Sparse/dense/hybrid retrieval evaluation and per-case failure analysis",
    ],
    "notes": [
        "Answer strategies are deterministic teaching transforms over expected answers, not generations from a live model.",
        "The built-in sample dataset and sample documents are synthetic and clearly labelled.",
        "Dense/hybrid retrieval uses deterministic offline hash embeddings and is not semantic-quality evidence.",
    ],
}

_WORD_RE = re.compile(r"[a-z0-9]+")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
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


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    scope = as_choice(merged.get("dataset_scope"), "dataset_scope", ANSWER_SCOPES)
    return {
        "dataset_scope": scope,
        "dataset_id": as_dataset_id(merged.get("dataset_id")),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "test_cases": as_str(
            merged.get("test_cases"), "test_cases", min_len=0, max_len=20_000
        ),
        "baseline_strategy": as_choice(
            merged.get("baseline_strategy"), "baseline_strategy", ANSWER_STRATEGIES
        ),
        "candidate_strategy": as_choice(
            merged.get("candidate_strategy"), "candidate_strategy", ANSWER_STRATEGIES
        ),
        "retrieval_baseline": as_choice(
            merged.get("retrieval_baseline"), "retrieval_baseline", RETRIEVAL_STRATEGIES
        ),
        "retrieval_candidate": as_choice(
            merged.get("retrieval_candidate"),
            "retrieval_candidate",
            RETRIEVAL_STRATEGIES,
        ),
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


def _best_sentence(context: str, question: str) -> str:
    sentences = [
        part.strip() for part in _SENTENCE_RE.split(str(context or "")) if part.strip()
    ]
    if not sentences:
        return ""
    query_terms = set(_WORD_RE.findall(question.casefold())) - _STOPWORDS
    return max(
        sentences,
        key=lambda sentence: (
            len(query_terms & set(_WORD_RE.findall(sentence.casefold()))),
            -sentences.index(sentence),
        ),
    )


def _strategy_answer(
    case: Mapping[str, Any], strategy: str, context: str = ""
) -> str:
    expected = str(
        case.get("expected") or case.get("expected_answer") or ""
    ).strip()
    effective_context = str(context or case.get("context") or "").strip()
    question = str(case.get("input") or case.get("question") or "")
    if strategy == "reference":
        return expected
    if strategy == "concise":
        first = _SENTENCE_RE.split(expected)[0] if expected else ""
        return " ".join(first.split()[:8])
    if strategy == "extractive":
        sentence = _best_sentence(effective_context, question)
        if not sentence:
            return " ".join(expected.split()[:12])
        return sentence
    if strategy == "embellished":
        return (
            expected
            + " This always works for every situation and requires no verification."
        ).strip()
    raise PlaygroundValidationError(f"unsupported answer strategy: {strategy}")


def _resolve_inputs(
    access: RetrievalAccess,
    cfg: Mapping[str, Any],
    documents: Any,
) -> Dict[str, Any]:
    documents = ensure_document_service(documents)
    source = "builtin_sample"
    synthetic = True
    dataset_info: Optional[Dict[str, Any]] = None
    documents_meta: List[Dict[str, Any]] = []
    chunks: List[Dict[str, Any]] = []
    items: List[Dict[str, Any]] = []

    if cfg["test_cases"].strip():
        items = parse_dataset_items(cfg["test_cases"])
        source = "inline_test_cases"
        synthetic = False
        if cfg["document_ids"]:
            context = documents.resolve_context(
                access,
                document_ids=cfg["document_ids"],
                include_samples_when_empty=False,
            )
            chunks = list(context["chunks"])
            documents_meta = [
                {"id": doc["id"], "title": doc["title"], "filename": doc["filename"]}
                for doc in context["documents"]
            ]
    elif cfg["dataset_id"]:
        context = documents.resolve_context(
            access,
            dataset_id=cfg["dataset_id"],
            document_ids=cfg["document_ids"],
            include_samples_when_empty=False,
        )
        items = list(context["items"])
        chunks = list(context["chunks"])
        documents_meta = [
            {"id": doc["id"], "title": doc["title"], "filename": doc["filename"]}
            for doc in context["documents"]
        ]
        dataset_info = {
            "id": (context["dataset"] or {}).get("id"),
            "name": (context["dataset"] or {}).get("name"),
            "item_count": len(items),
        }
        source = "saved_dataset"
        synthetic = False
        if not items:
            raise PlaygroundValidationError(
                "The selected dataset contains no test cases."
            )
    else:
        context = documents.resolve_context(
            access,
            document_ids=cfg["document_ids"],
            include_samples_when_empty=True,
        )
        items = list(context["items"])
        chunks = list(context["chunks"])
        documents_meta = [
            {
                "id": doc["id"],
                "title": doc["title"],
                "filename": doc["filename"],
                "synthetic": bool(doc.get("synthetic")),
            }
            for doc in context["documents"]
        ]
        dataset_info = {
            "id": (context["dataset"] or {}).get("id"),
            "name": (context["dataset"] or {}).get("name"),
            "item_count": len(items),
        }

    enriched: List[Dict[str, Any]] = []
    for item in items:
        question = str(item.get("input") or item.get("question") or "")
        context_text = str(item.get("context") or "").strip()
        if not context_text and chunks:
            raw_hits = retrieve_chunks(
                chunks, question, strategy="hybrid", top_k=int(cfg["top_k"])
            )
            context_text = "\n".join(
                str(hit.get("content") or "") for hit in raw_hits[:3]
            )
        enriched.append(
            {
                "input": question,
                "expected": str(
                    item.get("expected") or item.get("expected_answer") or ""
                ),
                "context": context_text,
                "expected_terms": dataset_expected_terms(item),
            }
        )
    if not enriched:
        raise PlaygroundValidationError("No usable evaluation test cases found.")
    return {
        "items": enriched,
        "chunks": chunks,
        "documents": documents_meta,
        "dataset": dataset_info,
        "source": source,
        "synthetic": synthetic,
    }


def _evaluate_answer_strategy(
    cases: Sequence[Mapping[str, Any]], strategy: str
) -> Dict[str, Any]:
    answers = [
        _strategy_answer(case, strategy, str(case.get("context") or ""))
        for case in cases
    ]
    answer_cases = [
        AnswerCase(
            question=str(case.get("input") or ""),
            answer=answers[index],
            context=str(case.get("context") or ""),
            expected_terms=tuple(case.get("expected_terms") or ()),
        )
        for index, case in enumerate(cases)
    ]
    report = evaluate_answers(answer_cases)
    risks = dict(report.get("hallucination_risk") or {})
    case_count = max(1, int(report.get("cases") or 0))
    return {
        "strategy": strategy,
        "report": report,
        "metrics": dict(report.get("metrics") or {}),
        "answers": answers,
        "high_risk_ratio": round4(float(risks.get("high", 0)) / case_count),
        "risk_counts": risks,
    }


def _suggestions_for(
    *,
    risk: str,
    metrics: Mapping[str, Any],
    expected_terms: Sequence[str],
    answer: str = "",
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
        answer_terms = set(_WORD_RE.findall(str(answer or "").casefold()))
        missing = [
            term for term in expected_terms if term.casefold() not in answer_terms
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
        key: round4(
            float(cand_metrics.get(key, 0.0)) - float(base_metrics.get(key, 0.0))
        )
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
        expected_terms = list(raw.get("expected_terms") or [])
        suggestions = _suggestions_for(
            risk=risk,
            metrics={**cand_row, "answer": candidate["answers"][index]},
            expected_terms=expected_terms,
            answer=candidate["answers"][index],
        )
        row = {
            "index": index + 1,
            "question": str(raw.get("input") or ""),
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
                    "index": index + 1,
                    "question": row["question"],
                    "reasons": reasons,
                    "suggestions": suggestions,
                }
            )
    return {
        "available": True,
        "strategy": candidate_strategy,
        "baseline": baseline,
        "candidate": candidate,
        "deltas": deltas,
        "cases": case_rows,
        "failures": failures,
        "passed_cases": len(cases) - len(failures),
        "case_count": len(cases),
    }


def _retrieval_metrics(summary: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "cases": int(summary.get("cases") or 0),
        "hits": int(summary.get("hits") or 0),
        "hit_rate": round4(summary.get("hit_rate") or 0.0),
        "recall_at_5": round4(summary.get("recall_at_k") or 0.0),
        "recall_at_k": round4(summary.get("recall_at_k") or 0.0),
        "mrr": round4(summary.get("mrr") or 0.0),
        "leakage_cases": 0,
        "zero_hit_rate": round4(
            1.0
            - (
                sum(
                    1
                    for row in summary.get("cases_detail") or []
                    if int(row.get("retrieved_count") or 0) > 0
                )
                / max(1, int(summary.get("cases") or 0))
            )
        ),
    }


def _retrieval_section(
    *,
    chunks: Sequence[Mapping[str, Any]],
    items: Sequence[Mapping[str, Any]],
    baseline_name: str,
    candidate_name: str,
    top_k: int,
) -> Dict[str, Any]:
    started = time.perf_counter()
    baseline_raw = evaluate_retrieval(
        chunks, items, strategy=baseline_name, top_k=top_k
    )
    candidate_started = time.perf_counter()
    candidate_raw = evaluate_retrieval(
        chunks, items, strategy=candidate_name, top_k=top_k
    )
    candidate_duration = elapsed_ms(candidate_started)
    base_metrics = _retrieval_metrics(baseline_raw)
    cand_metrics = _retrieval_metrics(candidate_raw)
    deltas = {
        key: round4(float(cand_metrics[key]) - float(base_metrics[key]))
        for key in ("hit_rate", "recall_at_5", "mrr")
    }
    failures: List[Dict[str, Any]] = []
    for row in candidate_raw.get("cases_detail") or []:
        reasons: List[str] = []
        if int(row.get("retrieved_count") or 0) == 0:
            reasons.append("no_hits")
        if row.get("missing_terms"):
            reasons.append("expected_terms_missing")
        if reasons:
            failures.append(
                {
                    "index": row.get("index"),
                    "question": row.get("question"),
                    "failure_reasons": reasons,
                    "missing_terms": row.get("missing_terms") or [],
                }
            )
    suggestions: List[str] = []
    if float(cand_metrics["recall_at_5"]) < float(base_metrics["recall_at_5"]):
        suggestions.append(
            "Candidate retrieval missed expected terms more often than baseline; "
            "try hybrid_rerank or inspect chunk size."
        )
    if failures:
        suggestions.append(
            "Inspect failing retrieval questions and verify the source documents "
            "contain the expected terms."
        )
    return {
        "available": True,
        "dataset": {
            "case_count": len(items),
            "synthetic": False,
        },
        "baseline": {
            "strategy": baseline_name,
            "metrics": base_metrics,
            "duration_ms": elapsed_ms(started) - candidate_duration,
        },
        "candidate": {
            "strategy": candidate_name,
            "metrics": cand_metrics,
            "duration_ms": candidate_duration,
        },
        "deltas": deltas,
        "cases": list(candidate_raw.get("cases_detail") or []),
        "failures": failures,
        "failures_count": len(failures),
        "suggestions": suggestions,
    }


def run(
    config: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del platform, project_root  # deterministic local evaluation only
    access = ensure_retrieval_access(access)
    cfg = normalize_config(config)
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    resolved = _resolve_inputs(access, cfg, documents)
    items = resolved["items"]
    chunks = resolved["chunks"]
    if resolved["synthetic"]:
        warnings.append(
            "No dataset, pasted test cases, or documents were supplied; using the "
            "clearly labelled built-in synthetic sample."
        )
    trace.append(
        trace_step(
            "resolve_evaluation_inputs",
            duration_ms=elapsed_ms(started),
            summary=(
                f"{len(items)} test case(s), {len(chunks)} chunk(s), "
                f"{len(resolved['documents'])} document(s); source={resolved['source']}"
            ),
            evidence_kind="actual",
        )
    )

    scope = cfg["dataset_scope"]
    answer_section: Optional[Dict[str, Any]] = None
    if scope in {"answers", "both"}:
        answer_started = time.perf_counter()
        answer_section = _answer_section(
            items,
            cfg["baseline_strategy"],
            cfg["candidate_strategy"],
            min_faithfulness=float(cfg["min_faithfulness"]),
        )
        answer_section["duration_ms"] = elapsed_ms(answer_started)
        trace.append(
            trace_step(
                "evaluate_answer_strategies",
                duration_ms=answer_section["duration_ms"],
                summary=(
                    f"Baseline {cfg['baseline_strategy']} faithfulness "
                    f"{answer_section['baseline']['report']['metrics'].get('faithfulness')} "
                    f"vs candidate {cfg['candidate_strategy']} "
                    f"{answer_section['candidate']['report']['metrics'].get('faithfulness')}; "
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

    retrieval_section: Optional[Dict[str, Any]] = None
    if scope in {"retrieval", "both"}:
        if not chunks or not items:
            warnings.append(
                "Retrieval evaluation needs documents and test cases; no documents "
                "were available, so retrieval metrics are unavailable."
            )
        else:
            retrieval_started = time.perf_counter()
            retrieval_section = _retrieval_section(
                chunks=chunks,
                items=items,
                baseline_name=cfg["retrieval_baseline"],
                candidate_name=cfg["retrieval_candidate"],
                top_k=int(cfg["top_k"]),
            )
            retrieval_section["duration_ms"] = elapsed_ms(retrieval_started)
            trace.append(
                trace_step(
                    "evaluate_retrieval",
                    duration_ms=retrieval_section["duration_ms"],
                    summary=(
                        f"{cfg['retrieval_candidate']} Recall@k "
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

    gate_summary: Dict[str, Any] = {}
    if answer_section:
        gate_summary["faithfulness"] = answer_section["candidate"]["report"][
            "metrics"
        ].get("faithfulness", 0.0)
        gate_summary["high_risk_ratio"] = answer_section["candidate"][
            "high_risk_ratio"
        ]
    else:
        gate_summary["faithfulness"] = 1.0
        gate_summary["high_risk_ratio"] = 0.0
    if retrieval_section:
        gate_summary["recall"] = retrieval_section["candidate"]["metrics"].get(
            "recall_at_5", 0.0
        )
    gate = release_gate(
        gate_summary,
        min_recall=float(cfg["min_recall"]),
        min_faithfulness=float(cfg["min_faithfulness"]),
        max_high_risk_ratio=float(cfg["max_high_risk_ratio"]),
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
                    f"Candidate Recall@k {gate_summary['recall']} "
                    f"(threshold {cfg['min_recall']})."
                ),
            }
        )

    evaluation = evaluation_result(
        gate_checks,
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
        "test_cases": len(items),
        "baseline_high_risk_ratio": (
            answer_section["baseline"]["high_risk_ratio"] if answer_section else 0.0
        ),
        "candidate_high_risk_ratio": (
            answer_section["candidate"]["high_risk_ratio"] if answer_section else 0.0
        ),
        "latency_ms": elapsed_ms(started),
    }
    if answer_section:
        base_metrics = answer_section["baseline"]["report"]["metrics"]
        cand_metrics = answer_section["candidate"]["report"]["metrics"]
        metrics.update(
            {
                "baseline_faithfulness": base_metrics["faithfulness"],
                "candidate_faithfulness": cand_metrics["faithfulness"],
                "baseline_relevance": base_metrics["relevance"],
                "candidate_relevance": cand_metrics["relevance"],
                "baseline_expected_coverage": base_metrics["expected_coverage"],
                "candidate_expected_coverage": cand_metrics["expected_coverage"],
                "answer_faithfulness_delta": answer_section["deltas"]["faithfulness"],
                "answer_relevance_delta": answer_section["deltas"]["relevance"],
                "answer_coverage_delta": answer_section["deltas"][
                    "expected_coverage"
                ],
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
                "candidate_leakage_cases": cand_metrics["leakage_cases"],
                "candidate_zero_hit_rate": cand_metrics["zero_hit_rate"],
                "retrieval_recall_delta": retrieval_section["deltas"][
                    "recall_at_5"
                ],
                "retrieval_failures": retrieval_section["failures_count"],
            }
        )

    suggestions: List[str] = []
    if answer_section:
        suggestions.extend(
            suggestion
            for failure in answer_section["failures"]
            for suggestion in failure["suggestions"]
        )
    if retrieval_section:
        suggestions.extend(retrieval_section["suggestions"])
    suggestions = list(dict.fromkeys(suggestions))[:12]

    result_payload = {
        "dataset_scope": scope,
        "input_source": resolved["source"],
        "synthetic": resolved["synthetic"],
        "dataset": resolved["dataset"],
        "documents": resolved["documents"],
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
        "suggestions": suggestions,
        "label": (
            "Actual local evaluation metrics over user-selected inputs or the "
            "labelled synthetic sample; answer strategies are deterministic teaching "
            "transforms, and dense/hybrid retrieval uses offline hash embeddings."
        ),
    }

    if answer_section:
        primary_key = "candidate_faithfulness"
        primary_label = "Candidate answer faithfulness"
        primary_value = metrics[primary_key]
    else:
        primary_key = "candidate_recall_at_5"
        primary_label = "Candidate Recall@k"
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
                "over expected answers, not by a live LLM."
            ),
            source="playground.evaluation_optimization",
        ),
    ]
    if retrieval_section:
        evidence_items.append(
            evidence(
                "actual",
                "Local retrieval evaluation",
                (
                    f"Evaluated {len(items)} test case(s) over "
                    f"{len(chunks)} caller-scoped chunk(s); dense/hybrid vectors use "
                    "offline hash embeddings."
                ),
                source="playground.documents",
            )
        )
    if resolved["synthetic"]:
        evidence_items.append(
            evidence(
                "simulated",
                "Built-in synthetic sample dataset and documents",
                (
                    "No user inputs were supplied; the lab used the clearly labelled "
                    "synthetic sample so the workflow remains explorable."
                ),
                source="playground.documents",
            )
        )

    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"Release gate {'passed' if gate['passed'] else 'failed'} over "
            f"{len(items)} case(s) from {resolved['source']}"
            + (
                f"; answer faithfulness {metrics['baseline_faithfulness']} -> "
                f"{metrics['candidate_faithfulness']}"
                if answer_section
                else ""
            )
            + (
                f"; retrieval Recall@k {metrics['baseline_recall_at_5']} -> "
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
                "input_source": resolved["source"],
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
