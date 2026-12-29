"""Evaluation Lab: measure answer and retrieval quality on your own cases."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Optional

from ...platform.evaluation import AnswerCase, evaluate_answers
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
from ..documents import (
    dataset_expected_terms,
    evaluate_retrieval,
    parse_dataset_items,
    retrieve_chunks,
)
from ..errors import PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "evaluation"

MODES = ("answers", "retrieval", "both")

LAB_FIELDS = [
    field(
        "mode",
        "Evaluation mode",
        "select",
        "both",
        options=options(
            [
                ("answers", "Answer quality"),
                ("retrieval", "Retrieval quality"),
                ("both", "Answer and retrieval quality"),
            ]
        ),
        help_text="Which quality measurements to compute.",
    ),
    field(
        "dataset_id",
        "Saved dataset",
        "dataset",
        "",
        help_text=(
            "Optional saved dataset of {input, expected, context} cases. Leave empty "
            "to paste cases or use the labelled synthetic sample."
        ),
    ),
    field(
        "document_ids",
        "Documents for retrieval",
        "documents",
        [],
        help_text=(
            "Optional uploaded documents used to retrieve context when a case has no "
            "context of its own."
        ),
    ),
    field(
        "cases",
        "Test cases (optional JSON or 'question | expected answer' lines)",
        "textarea",
        "",
        placeholder='[{"input": "question", "expected": "answer", "context": "optional context"}]',
        help_text=(
            "Paste your own cases. If empty, a saved dataset or the clearly labelled "
            "synthetic sample is used."
        ),
    ),
    field(
        "top_k",
        "Retrieval top-k",
        "number",
        5,
        minimum=1,
        maximum=10,
        step=1,
        help_text="Top-k cutoff for retrieval evaluation.",
    ),
    field(
        "min_score",
        "Minimum passing score",
        "number",
        0.5,
        minimum=0.0,
        maximum=1.0,
        step=0.05,
        help_text="Threshold used to flag failing cases in the summary.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="Evaluation Lab",
    tagline="Measure answer and retrieval quality",
    description=(
        "Measure faithfulness, relevance, expected-term coverage, hallucination "
        "risk, and retrieval quality for your own test cases, saved dataset, or "
        "uploaded documents."
    ),
    icon="check",
    objectives=[
        "Measure answer quality with deterministic, reproducible metrics.",
        "Measure retrieval quality (hit rate, recall@k, MRR) on your own questions.",
        "Inspect per-case failures instead of a single aggregate score.",
    ],
    concepts=[
        {
            "title": "Answer quality",
            "body": (
                "Faithfulness checks that answer words are supported by the context, "
                "relevance checks overlap with the question, and expected coverage "
                "checks required concepts."
            ),
        },
        {
            "title": "Retrieval quality",
            "body": (
                "Retrieval evaluation checks whether returned chunks contain the "
                "expected answer terms at rank k and computes recall and MRR."
            ),
        },
        {
            "title": "Per-case evidence",
            "body": (
                "Every case keeps its question, expected answer, context, metrics, "
                "and failure reasons so aggregate numbers stay explainable."
            ),
        },
    ],
    evidence_guide=[
        "Actual: deterministic metric computation over your cases and local retrieval.",
        "Offline deterministic: dense retrieval uses hash embeddings, not neural embeddings.",
        "Labelled: the built-in sample cases are synthetic and used only when you provide nothing.",
    ],
    capabilities=[
        "User-defined inline cases, saved datasets, and uploaded documents",
        "Faithfulness, relevance, expected coverage, hallucination risk",
        "Retrieval hit rate, recall@k, and MRR",
        "Per-case pass/fail table with failure reasons",
    ],
    notes=[
        "Metrics are deterministic lexical proxies, not an LLM judge.",
        "Context is retrieved from selected documents when a case has no context.",
        "The built-in sample dataset is clearly labelled synthetic.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "both",
            "label": "Answer + retrieval",
            "description": "Evaluate both answer quality and retrieval quality.",
            "config": {},
        },
        {
            "id": "answers-only",
            "label": "Answers only",
            "description": "Only evaluate answer quality metrics.",
            "config": {"mode": "answers"},
        },
        {
            "id": "retrieval-only",
            "label": "Retrieval only",
            "description": "Only evaluate retrieval hit rate and recall.",
            "config": {"mode": "retrieval"},
        },
    ],
)


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "mode": as_choice(merged.get("mode"), "mode", MODES),
        "dataset_id": as_dataset_id(merged.get("dataset_id")),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "cases": as_str(
            merged.get("cases"), "cases", min_len=0, max_len=20_000
        ),
        "top_k": as_int(merged.get("top_k"), "top_k", minimum=1, maximum=10),
        "min_score": as_float(
            merged.get("min_score"), "min_score", minimum=0.0, maximum=1.0
        ),
    }


def _resolve_inputs(
    access: Any, cfg: Mapping[str, Any], documents: Any
) -> Dict[str, Any]:
    if documents is None:
        raise PlaygroundValidationError(
            "Document service is unavailable for evaluation inputs."
        )
    source = "builtin_sample"
    synthetic = True
    dataset_info: Optional[Dict[str, Any]] = None
    chunks: List[Dict[str, Any]] = []
    documents_meta: List[Dict[str, Any]] = []
    if cfg["cases"].strip():
        items = parse_dataset_items(cfg["cases"])
        source = "inline_cases"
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
    if not items:
        raise PlaygroundValidationError("No evaluation cases were found.")
    return {
        "items": items,
        "chunks": chunks,
        "documents": documents_meta,
        "dataset": dataset_info,
        "source": source,
        "synthetic": synthetic,
    }


def run(
    config: Mapping[str, Any],
    *,
    access: Any,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del platform, project_root
    cfg = normalize_config(config)
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    resolved = _resolve_inputs(access, cfg, documents)
    items = resolved["items"]
    chunks = resolved["chunks"]
    if resolved["synthetic"]:
        warnings.append(
            "No cases, dataset, or documents were supplied; using the clearly "
            "labelled built-in synthetic sample."
        )
    trace.append(
        trace_step(
            "resolve_evaluation_inputs",
            duration_ms=elapsed_ms(started),
            summary=(
                f"{len(items)} case(s), {len(chunks)} chunk(s), "
                f"{len(resolved['documents'])} document(s); source={resolved['source']}"
            ),
            evidence_kind="actual",
        )
    )

    prepared: List[Dict[str, Any]] = []
    for item in items:
        question = str(item.get("input") or item.get("question") or "")
        context_text = str(item.get("context") or "").strip()
        if not context_text and chunks:
            hits = retrieve_chunks(
                chunks, question, strategy="hybrid", top_k=int(cfg["top_k"])
            )
            context_text = "\n".join(
                str(hit.get("content") or "") for hit in hits[:3]
            )
        prepared.append(
            {
                "input": question,
                "expected": str(
                    item.get("expected") or item.get("expected_answer") or ""
                ),
                "answer": str(item.get("answer") or "").strip(),
                "context": context_text,
                "expected_terms": dataset_expected_terms(item),
            }
        )

    answer_section: Optional[Dict[str, Any]] = None
    if cfg["mode"] in {"answers", "both"}:
        answer_started = time.perf_counter()
        answer_cases = [
            AnswerCase(
                question=case["input"],
                answer=case["answer"] or case["expected"],
                context=case["context"],
                expected_terms=tuple(case["expected_terms"]),
            )
            for case in prepared
        ]
        report = evaluate_answers(answer_cases)
        per_case = list(report.get("per_case") or [])
        rows: List[Dict[str, Any]] = []
        failures: List[Dict[str, Any]] = []
        for index, case in enumerate(prepared):
            row = dict(per_case[index] if index < len(per_case) else {})
            composite = round4(
                (
                    float(row.get("faithfulness") or 0.0)
                    + float(row.get("relevance") or 0.0)
                    + float(row.get("expected_coverage") or 0.0)
                )
                / 3.0
            )
            reasons: List[str] = []
            if str(row.get("hallucination_risk") or "") in {"high", "medium"}:
                reasons.append(
                    f"hallucination_risk_{row.get('hallucination_risk')}"
                )
            if composite < float(cfg["min_score"]):
                reasons.append("below_min_score")
            entry = {
                "index": index + 1,
                "question": case["input"],
                "expected": case["expected"],
                "answer_used": case["answer"] or case["expected"],
                "context_provided": bool(case["context"]),
                **row,
                "composite_score": composite,
                "passed": not reasons,
                "failure_reasons": reasons,
            }
            rows.append(entry)
            if reasons:
                failures.append(
                    {
                        "index": index + 1,
                        "question": case["input"],
                        "reasons": reasons,
                    }
                )
        answer_section = {
            "available": True,
            "metrics": dict(report.get("metrics") or {}),
            "risk_counts": dict(report.get("hallucination_risk") or {}),
            "cases": rows,
            "failures": failures,
            "passed_cases": len(rows) - len(failures),
            "case_count": len(rows),
            "duration_ms": elapsed_ms(answer_started),
        }
        trace.append(
            trace_step(
                "evaluate_answer_quality",
                duration_ms=answer_section["duration_ms"],
                summary=(
                    f"{len(rows)} case(s): faithfulness="
                    f"{answer_section['metrics'].get('faithfulness', 0.0)}, "
                    f"relevance={answer_section['metrics'].get('relevance', 0.0)}, "
                    f"{len(failures)} failure(s)"
                ),
                evidence_kind="actual",
            )
        )

    retrieval_section: Optional[Dict[str, Any]] = None
    if cfg["mode"] in {"retrieval", "both"}:
        if not chunks:
            warnings.append(
                "Retrieval evaluation needs documents or context; only answer metrics "
                "were computed for cases without documents."
            )
        else:
            retrieval_started = time.perf_counter()
            summary = evaluate_retrieval(
                chunks, prepared, strategy="hybrid", top_k=int(cfg["top_k"])
            )
            rows = list(summary.get("cases_detail") or [])
            failures = [
                {
                    "index": row.get("index"),
                    "question": row.get("question"),
                    "reasons": (
                        (["no_hits"] if int(row.get("retrieved_count") or 0) == 0 else [])
                        + (
                            ["expected_terms_missing"]
                            if row.get("missing_terms")
                            else []
                        )
                    ),
                    "missing_terms": row.get("missing_terms") or [],
                }
                for row in rows
                if int(row.get("retrieved_count") or 0) == 0
                or row.get("missing_terms")
                or row.get("hit") is False
            ]
            retrieval_section = {
                "available": True,
                "strategy": "hybrid",
                "top_k": int(cfg["top_k"]),
                "metrics": {
                    "cases": int(summary.get("cases") or 0),
                    "hits": int(summary.get("hits") or 0),
                    "hit_rate": round4(summary.get("hit_rate") or 0.0),
                    "recall_at_k": round4(summary.get("recall_at_k") or 0.0),
                    "mrr": round4(summary.get("mrr") or 0.0),
                    "expected_terms_total": int(
                        summary.get("expected_terms_total") or 0
                    ),
                    "expected_terms_found": int(
                        summary.get("expected_terms_found") or 0
                    ),
                },
                "cases": rows,
                "failures": failures,
                "failures_count": len(failures),
                "duration_ms": elapsed_ms(retrieval_started),
                "note": (
                    "Dense component uses offline hash embeddings inside the hybrid retriever."
                ),
            }
            trace.append(
                trace_step(
                    "evaluate_retrieval_quality",
                    duration_ms=retrieval_section["duration_ms"],
                    summary=(
                        f"{len(rows)} case(s): hit_rate="
                        f"{retrieval_section['metrics']['hit_rate']}, "
                        f"recall@k={retrieval_section['metrics']['recall_at_k']}, "
                        f"MRR={retrieval_section['metrics']['mrr']}"
                    ),
                    evidence_kind="actual",
                )
            )

    checks = []
    if answer_section is not None:
        checks.extend(
            [
                {
                    "name": "answer_cases_evaluated",
                    "passed": answer_section["case_count"] > 0,
                    "detail": f"{answer_section['case_count']} case(s) evaluated.",
                },
                {
                    "name": "answer_faithfulness_measured",
                    "passed": "faithfulness" in answer_section["metrics"],
                    "detail": (
                        f"Faithfulness={answer_section['metrics'].get('faithfulness')}."
                    ),
                },
            ]
        )
    if retrieval_section is not None:
        checks.extend(
            [
                {
                    "name": "retrieval_cases_evaluated",
                    "passed": retrieval_section["metrics"]["cases"] > 0,
                    "detail": (
                        f"{retrieval_section['metrics']['cases']} case(s) evaluated."
                    ),
                },
                {
                    "name": "retrieval_has_hits",
                    "passed": retrieval_section["metrics"]["hit_rate"] > 0.0,
                    "detail": (
                        f"Hit rate={retrieval_section['metrics']['hit_rate']}."
                    ),
                },
            ]
        )
    if not checks:
        checks.append(
            {
                "name": "evaluation_executed",
                "passed": True,
                "detail": "Evaluation executed.",
            }
        )
    evaluation = evaluation_result(
        checks,
        summary=(
            f"Evaluated {len(prepared)} case(s) from {resolved['source']}."
        ),
    )

    metrics: Dict[str, Any] = {
        "cases": len(prepared),
        "latency_ms": elapsed_ms(started),
    }
    primary_key = "faithfulness"
    primary_value: Any = 0.0
    primary_label = "Answer faithfulness"
    if answer_section is not None:
        metrics.update(
            {
                f"answer_{key}": value
                for key, value in answer_section["metrics"].items()
            }
        )
        metrics["answer_failures"] = len(answer_section["failures"])
        primary_value = answer_section["metrics"].get("faithfulness", 0.0)
    if retrieval_section is not None:
        metrics.update(
            {
                f"retrieval_{key}": value
                for key, value in retrieval_section["metrics"].items()
                if key in {"cases", "hits", "hit_rate", "recall_at_k", "mrr"}
            }
        )
        metrics["retrieval_failures"] = retrieval_section["failures_count"]
        if answer_section is None:
            primary_key = "retrieval_hit_rate"
            primary_label = "Retrieval hit rate"
            primary_value = retrieval_section["metrics"]["hit_rate"]

    result_payload = {
        "mode": cfg["mode"],
        "input_source": resolved["source"],
        "synthetic": resolved["synthetic"],
        "dataset": resolved["dataset"],
        "documents": resolved["documents"],
        "answers": answer_section,
        "retrieval": retrieval_section,
        "cases": [
            {
                "index": index + 1,
                "question": case["input"],
                "expected": case["expected"],
                "context_used": case["context"][:300],
                "expected_terms": case["expected_terms"],
            }
            for index, case in enumerate(prepared)
        ],
        "label": (
            "Actual deterministic evaluation over your cases, dataset, or "
            "documents; hash embeddings are offline deterministic."
        ),
    }
    evidence_items = [
        evidence(
            "actual",
            "Local evaluation metrics",
            (
                f"{len(prepared)} case(s) evaluated from {resolved['source']}."
            ),
            source="support_agent.platform.evaluation",
        ),
    ]
    if retrieval_section is not None:
        evidence_items.append(
            evidence(
                "actual",
                "Local retrieval evaluation",
                (
                    f"{retrieval_section['metrics']['cases']} retrieval case(s): "
                    f"hit_rate={retrieval_section['metrics']['hit_rate']}, "
                    f"MRR={retrieval_section['metrics']['mrr']}."
                ),
                source="playground.documents",
            )
        )
    if resolved["synthetic"]:
        evidence_items.append(
            evidence(
                "simulated",
                "Built-in synthetic sample cases",
                (
                    "No user cases, dataset, or documents were supplied; the "
                    "clearly labelled synthetic sample was used."
                ),
                source="playground.documents",
            )
        )
    trace.append(
        trace_step(
            "evaluate_checks",
            duration_ms=0.0,
            summary=evaluation["summary"],
            evidence_kind="actual",
        )
    )
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"Evaluated {len(prepared)} case(s) from {resolved['source']}; "
            f"{len(checks)} evaluation checks passed."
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
                "mode": cfg["mode"],
                "input_source": resolved["source"],
                "dataset_id": cfg["dataset_id"],
                "document_ids": list(cfg["document_ids"]),
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
