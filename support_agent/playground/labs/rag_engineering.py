"""Lab 2 - RAG Engineering.

Runs local retrieval experiments over user-uploaded documents (or the clearly
labelled built-in synthetic sample). It compares chunking strategies, sparse
BM25, dense hash embeddings, hybrid fusion, and reranking, and evaluates
retrieval against user-provided datasets or the synthetic sample dataset.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ...rag.access import (
    RetrievalAccess,
    authorize_document,
    ensure_retrieval_access,
)
from ..common import (
    as_bool,
    as_choice,
    as_dataset_id,
    as_document_ids,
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
    CHUNKING_STRATEGIES,
    chunks_for_documents,
    evaluate_retrieval,
    normalize_retrieval_strategy,
    retrieve_chunks,
    serialize_chunk,
)
from ..errors import PlaygroundValidationError

LAB_ID = "rag-engineering"

STRATEGIES = (
    "bm25_baseline",
    "dense_baseline",
    "hybrid",
    "hybrid_rerank",
)
COMPARE_STRATEGIES = ("none",) + STRATEGIES
CHUNK_STRATEGIES = CHUNKING_STRATEGIES
_STRATEGY_ALIASES = {
    "bm25_baseline": "bm25",
    "dense_baseline": "dense",
    "hybrid": "hybrid",
    "hybrid_rerank": "hybrid_rerank",
    "hybrid_rewrite": "hybrid_rerank",
    "nexus_agentic": "hybrid_rerank",
    "nexus_graph": "hybrid_rerank",
}

LAB_FIELDS = [
    field(
        "query",
        "Retrieval query",
        "textarea",
        "How do I change billing settings?",
        help_text=(
            "Question sent to the selected retriever over your documents or the "
            "labelled synthetic sample."
        ),
    ),
    field(
        "document_ids",
        "Documents",
        "documents",
        [],
        help_text=(
            "Optional uploaded documents to retrieve from. Leave empty to use the "
            "clearly labelled built-in synthetic sample."
        ),
    ),
    field(
        "dataset_id",
        "Evaluation dataset",
        "dataset",
        "",
        help_text=(
            "Optional saved dataset of questions and expected answers. The sample "
            "dataset is used only when no dataset or documents are selected."
        ),
    ),
    field(
        "strategy",
        "Retrieval strategy",
        "select",
        "hybrid",
        options=options(
            [
                ("bm25_baseline", "Sparse BM25 baseline"),
                ("dense_baseline", "Dense hash embeddings (offline deterministic)"),
                ("hybrid", "Hybrid dense + BM25 fusion"),
                ("hybrid_rerank", "Hybrid with lexical reranking"),
            ]
        ),
        help_text="All variants run locally over your documents.",
    ),
    field(
        "compare_strategy",
        "Compare against",
        "select",
        "bm25_baseline",
        options=options(
            [("none", "No comparison")] + [(item, item) for item in STRATEGIES]
        ),
        help_text="Optionally run a second strategy on the same chunks and dataset.",
    ),
    field(
        "top_k",
        "Top-k results",
        "number",
        5,
        minimum=1,
        maximum=10,
        step=1,
        help_text="Number of ranked hits returned for the query.",
    ),
    field(
        "chunk_strategy",
        "Chunking strategy",
        "select",
        "recursive",
        options=options(
            [
                ("recursive", "Recursive paragraph/sentence packing"),
                ("fixed", "Fixed sliding windows"),
                ("heading", "Heading/section blocks"),
            ]
        ),
        help_text="How documents are split into chunks before retrieval.",
    ),
    field(
        "chunk_size",
        "Chunk size (characters)",
        "number",
        800,
        minimum=100,
        maximum=8000,
        step=100,
        help_text="Target maximum characters per chunk.",
    ),
    field(
        "chunk_overlap",
        "Chunk overlap (characters)",
        "number",
        120,
        minimum=0,
        maximum=4000,
        step=20,
        help_text="Characters shared between adjacent chunks.",
    ),
    field(
        "compare_chunking",
        "Compare all chunking strategies",
        "toggle",
        True,
        help_text="Measure chunk counts and processing time for recursive, fixed, and heading chunking.",
    ),
    field(
        "evaluate_gold",
        "Evaluate retrieval",
        "toggle",
        True,
        help_text="Measure retrieval recall and MRR over the dataset cases.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = {
    "id": LAB_ID,
    "label": "RAG Engineering",
    "tagline": "Compare retrieval architectures on your documents",
    "description": (
        "Upload your own documents (or explore the labelled synthetic sample), "
        "compare chunking strategies, run sparse, dense, hybrid, and reranked "
        "retrieval, inspect ranked chunks with scores, and evaluate against your "
        "dataset."
    ),
    "icon": "book",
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
            "Compare sparse BM25 with dense hash embeddings and hybrid retrieval.",
            "See how chunk size, overlap, and chunking strategy change the evidence.",
            "Interpret recall@k, MRR, and hit rate on your own test questions.",
            "Recognise why deterministic hash embeddings are not semantic quality evidence.",
        ],
        "concepts": [
            {
                "title": "Sparse vs dense retrieval",
                "body": (
                    "BM25 ranks chunks by weighted term overlap. Dense retrieval "
                    "compares vectors; in this offline lab the vectors come from "
                    "deterministic hashed features, so they exercise the pipeline "
                    "without measuring neural embedding quality."
                ),
            },
            {
                "title": "Hybrid retrieval and reranking",
                "body": (
                    "Hybrid retrieval combines lexical and dense rankings, and "
                    "hybrid_rerank adds an explicit lexical/phrase overlap bonus to "
                    "the final score. Every hit retains its rank and score."
                ),
            },
            {
                "title": "Bring your own data",
                "body": (
                    "Upload PDF, DOCX, TXT, MD, or HTML documents and optionally "
                    "create a dataset with questions and expected answers. The built-in "
                    "sample is synthetic and used only when you select nothing."
                ),
            },
        ],
        "evidence_guide": [
            "Actual: execution of local chunking and retrieval over your documents, latency, and evaluation metrics.",
            "Offline deterministic: dense/hybrid vectors use hash embeddings, not a neural embedding model.",
            "No live provider or neural cross-encoder is called by this lab.",
        ],
    },
    "config_fields": LAB_FIELDS,
    "default_config": LAB_DEFAULTS,
    "presets": [
        {
            "id": "hybrid-baseline",
            "label": "Hybrid vs BM25",
            "description": "Compare hybrid retrieval with the sparse baseline.",
            "config": {},
        },
        {
            "id": "bm25-only",
            "label": "Sparse baseline",
            "description": "Run BM25 and compare with hybrid reranking.",
            "config": {"strategy": "bm25_baseline", "compare_strategy": "hybrid_rerank"},
        },
        {
            "id": "chunk-size-small",
            "label": "Small chunks",
            "description": "Smaller chunks with overlap for tighter evidence.",
            "config": {"chunk_size": 400, "chunk_overlap": 80},
        },
        {
            "id": "fast-query",
            "label": "Query only (no evaluation)",
            "description": "Skip chunking comparison and dataset evaluation for a quick look.",
            "config": {"evaluate_gold": False, "compare_chunking": False},
        },
    ],
    "capabilities": [
        "Independent upload pipeline: PDF, DOCX, TXT, MD, HTML",
        "Chunking strategy comparison: recursive, fixed, heading",
        "Sparse BM25, dense hash embeddings, hybrid, and reranked retrieval",
        "User-dataset retrieval evaluation with per-case failures",
    ],
    "notes": [
        "Dense and hybrid variants use deterministic offline hash embeddings and are not semantic-quality evidence.",
        "Uploaded documents are scoped to your access context; other callers cannot read or query them.",
        "When no documents or dataset are selected, a clearly labelled synthetic sample is used.",
    ],
}


def _normalize_strategy_name(value: Any, name: str) -> str:
    text = str(value or "").strip()
    if text == "nexus_agentic" or text == "nexus_graph" or text == "hybrid_rewrite":
        return "hybrid_rerank"
    if text in STRATEGIES:
        return text
    normalized = normalize_retrieval_strategy(text)
    if normalized == "bm25":
        return "bm25_baseline"
    if normalized == "dense":
        return "dense_baseline"
    return normalized


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    chunk_size = as_int(
        merged.get("chunk_size"), "chunk_size", minimum=100, maximum=8000
    )
    chunk_overlap = as_int(
        merged.get("chunk_overlap"), "chunk_overlap", minimum=0, maximum=4000
    )
    if chunk_overlap >= chunk_size:
        raise PlaygroundValidationError(
            "chunk_overlap must be smaller than chunk_size."
        )
    return {
        "query": as_str(merged.get("query"), "query", min_len=2, max_len=2000),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "dataset_id": as_dataset_id(merged.get("dataset_id")),
        "strategy": _normalize_strategy_name(merged.get("strategy"), "strategy"),
        "compare_strategy": (
            "none"
            if str(merged.get("compare_strategy")) == "none"
            else _normalize_strategy_name(
                merged.get("compare_strategy"), "compare_strategy"
            )
        ),
        "top_k": as_int(merged.get("top_k"), "top_k", minimum=1, maximum=10),
        "chunk_strategy": as_choice(
            merged.get("chunk_strategy"), "chunk_strategy", CHUNK_STRATEGIES
        ),
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "compare_chunking": as_bool(
            merged.get("compare_chunking"), "compare_chunking"
        ),
        "evaluate_gold": as_bool(merged.get("evaluate_gold"), "evaluate_gold"),
    }


def _metrics_from_summary(summary: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "cases": int(summary.get("cases") or 0),
        "hits": int(summary.get("hits") or 0),
        "hit_rate": round4(summary.get("hit_rate") or 0.0),
        "recall_at_5": round4(summary.get("recall_at_k") or 0.0),
        "recall_at_k": round4(summary.get("recall_at_k") or 0.0),
        "mrr": round4(summary.get("mrr") or 0.0),
        "leakage_cases": int(summary.get("leakage_cases") or 0),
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
        "expected_terms_total": int(summary.get("expected_terms_total") or 0),
        "expected_terms_found": int(summary.get("expected_terms_found") or 0),
    }


def _run_gold(
    retriever: Any,
    gold: Mapping[str, Any],
    access: RetrievalAccess,
    *,
    root: Any = None,
) -> Dict[str, Any]:
    """Generic ACL-aware retrieval evaluation helper.

    It never loads a domain fixture. A forbidden hit is counted as leakage only
    when the returned document is not authorized for the caller; authorized
    forbidden hits are reported separately.
    """

    del root
    cutoffs = (1, 3, 5)
    max_k = max(cutoffs)
    cases = list(gold.get("cases") or [])
    rows: List[Dict[str, Any]] = []
    authorized_cases = 0
    authorized_documents: set[str] = set()
    positives = 0
    summary_mrr = 0.0
    summary_ndcg = 0.0
    summary_precision = 0.0
    recall_totals = {cutoff: 0.0 for cutoff in cutoffs}

    def matches(hit: Any, label: Mapping[str, Any]) -> bool:
        if str(getattr(hit, "document_id", "")) != str(
            label.get("document_id") or ""
        ):
            return False
        section = str(label.get("section") or "").strip().casefold()
        if section and section not in str(getattr(hit, "section", "")).casefold():
            return False
        page = label.get("page")
        if page is not None and getattr(hit, "page", None) != page:
            return False
        return True

    for case in cases:
        if not isinstance(case, Mapping):
            continue
        question = str(case.get("question") or "")
        result = retriever.search(question, access=access, k=max_k)
        hits = list(result.hits)
        forbidden_docs = {
            str(item) for item in (case.get("forbidden_document_ids") or [])
        }
        forbidden_hits = [
            hit for hit in hits if str(hit.document_id) in forbidden_docs
        ]
        unauthorized: List[str] = []
        authorized: List[str] = []
        authorized_docs: set[str] = set()
        for hit in forbidden_hits:
            policy = getattr(hit, "document_access", None)
            if policy is not None and authorize_document(policy, access).allowed:
                authorized.append(str(hit.chunk_id))
                authorized_docs.add(str(hit.document_id))
            else:
                unauthorized.append(str(hit.chunk_id))
        if authorized:
            authorized_cases += 1
            authorized_documents.update(authorized_docs)
        row: Dict[str, Any] = {
            "id": case.get("id"),
            "question": question,
            "backend": str(getattr(result, "backend", "")),
            "hit_count": len(hits),
            "zero_hit": not hits,
            "leakage": bool(unauthorized),
            "forbidden_hit_ids": unauthorized,
            "gold_forbidden_hit_ids": [str(hit.chunk_id) for hit in forbidden_hits],
            "authorized_forbidden_hit_ids": authorized,
            "authorized_forbidden_document_ids": sorted(authorized_docs),
            "top_hits": [
                {
                    "chunk_id": hit.chunk_id,
                    "document_id": hit.document_id,
                    "section": hit.section,
                    "page": hit.page,
                    "score": hit.score,
                }
                for hit in hits
            ],
        }
        expected = [
            label for label in (case.get("expected") or []) if isinstance(label, Mapping)
        ]
        if expected:
            positives += 1
            first_rank = 0
            for rank, hit in enumerate(hits, start=1):
                if any(matches(hit, label) for label in expected):
                    first_rank = rank
                    break
            if first_rank:
                summary_mrr += 1.0 / first_rank
            for cutoff in cutoffs:
                if 0 < first_rank <= cutoff:
                    recall_totals[cutoff] += 1.0
            flags = [
                1.0
                if any(matches(hit, label) for label in expected)
                else 0.0
                for hit in hits[:5]
            ]
            dcg = sum(
                flag / math.log2(index + 2)
                for index, flag in enumerate(flags)
            )
            ideal_count = min(len(expected), len(flags))
            ideal = sum(
                1.0 / math.log2(index + 2) for index in range(ideal_count)
            )
            summary_ndcg += dcg / ideal if ideal else 0.0
            relevant = sum(1 for hit in hits[:5] if any(matches(hit, label) for label in expected))
            summary_precision += relevant / len(hits[:5]) if hits[:5] else 0.0
            row["first_relevant_rank"] = first_rank
            row["reciprocal_rank"] = round4(1.0 / first_rank) if first_rank else 0.0
            for cutoff in cutoffs:
                row[f"recall@{cutoff}"] = (
                    1.0 if 0 < first_rank <= cutoff else 0.0
                )
        rows.append(row)

    leakage_cases = sum(1 for row in rows if row.get("leakage"))
    metrics: Dict[str, Any] = {
        "cases": len(rows),
        "positive_cases": positives,
        "negative_cases": len(rows) - positives,
        "leakage_cases": leakage_cases,
        "authorized_forbidden_cases": authorized_cases,
        "authorized_forbidden_document_ids": sorted(authorized_documents),
        "hits": sum(1 for row in rows if not row.get("zero_hit")),
        "hit_rate": round4(
            sum(1 for row in rows if not row.get("zero_hit")) / len(rows)
        )
        if rows
        else 0.0,
        "zero_hit_rate": round4(
            sum(1 for row in rows if row.get("zero_hit")) / len(rows)
        )
        if rows
        else 0.0,
        "mrr": round4(summary_mrr / positives) if positives else 0.0,
        "ndcg_at_5": round4(summary_ndcg / positives) if positives else 0.0,
        "context_precision": round4(summary_precision / positives)
        if positives
        else 0.0,
        "recall_at_5": round4(recall_totals[5] / positives) if positives else 0.0,
        "recall_at_k": round4(recall_totals[5] / positives) if positives else 0.0,
    }
    for cutoff in cutoffs:
        metrics[f"recall_at_{cutoff}"] = (
            round4(recall_totals[cutoff] / positives) if positives else 0.0
        )
    return {
        "metrics": metrics,
        "cases_detail": rows,
        "backend": str(getattr(retriever, "backend", "")),
        "authorized_forbidden_cases": authorized_cases,
        "authorized_forbidden_document_ids": sorted(authorized_documents),
    }


def _extract_failures(
    cases_detail: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    failures: List[Dict[str, Any]] = []
    for row in cases_detail:
        reasons: List[str] = []
        if row.get("missing_terms"):
            reasons.append("expected_terms_missing")
        if int(row.get("retrieved_count") or 0) == 0:
            reasons.append("zero_hits")
        if row.get("hit") is False:
            reasons.append("case_not_hit")
        if reasons:
            failures.append(
                {
                    "id": row.get("index"),
                    "question": row.get("question"),
                    "reasons": reasons,
                    "missing_terms": row.get("missing_terms") or [],
                }
            )
    return failures[:20]


def run(
    config: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del platform, project_root  # deterministic local retrieval only
    access = ensure_retrieval_access(access)
    cfg = normalize_config(config)
    total_started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    documents = ensure_document_service(documents)

    load_started = time.perf_counter()
    context = documents.resolve_context(
        access,
        document_ids=cfg["document_ids"],
        dataset_id=cfg["dataset_id"],
        chunk_strategy=cfg["chunk_strategy"],
        chunk_size=cfg["chunk_size"],
        chunk_overlap=cfg["chunk_overlap"],
        include_samples_when_empty=True,
    )
    if context["source"] == "builtin_sample":
        warnings.append(
            "No documents or dataset selected; using the clearly labelled built-in "
            "synthetic sample."
        )
    documents_meta = [
        {
            "id": doc["id"],
            "filename": doc["filename"],
            "title": doc["title"],
            "version": doc.get("version"),
            "synthetic": bool(doc.get("synthetic")),
            "source": context["source"],
        }
        for doc in context["documents"]
    ]
    trace.append(
        trace_step(
            "resolve_documents",
            duration_ms=elapsed_ms(load_started),
            summary=(
                f"{len(documents_meta)} document(s) resolved "
                f"({context['source']}); {len(context['chunks'])} stored chunk(s)"
            ),
            evidence_kind="actual",
        )
    )

    chunk_started = time.perf_counter()
    chunks = chunks_for_documents(
        context["documents"],
        strategy=cfg["chunk_strategy"],
        chunk_size=cfg["chunk_size"],
        chunk_overlap=cfg["chunk_overlap"],
        preferred=context["chunks"],
    )
    if not chunks:
        raise PlaygroundValidationError(
            "The selected documents produced no usable chunks."
        )
    trace.append(
        trace_step(
            "chunk_documents",
            duration_ms=elapsed_ms(chunk_started),
            summary=(
                f"{len(chunks)} chunk(s) from {len(context['documents'])} "
                f"document(s) using {cfg['chunk_strategy']} "
                f"({cfg['chunk_size']}/{cfg['chunk_overlap']})"
            ),
            evidence_kind="actual",
        )
    )

    chunking_comparison: Dict[str, Any] = {}
    if cfg["compare_chunking"]:
        for strategy in CHUNK_STRATEGIES:
            started = time.perf_counter()
            candidate_chunks = chunks_for_documents(
                context["documents"],
                strategy=strategy,
                chunk_size=cfg["chunk_size"],
                chunk_overlap=min(cfg["chunk_overlap"], cfg["chunk_size"] - 1),
                preferred=None,
            )
            chunking_comparison[strategy] = {
                "strategy": strategy,
                "chunk_count": len(candidate_chunks),
                "avg_chunk_chars": round4(
                    sum(len(str(chunk.get("content") or "")) for chunk in candidate_chunks)
                    / max(1, len(candidate_chunks))
                ),
                "duration_ms": elapsed_ms(started),
            }
        trace.append(
            trace_step(
                "compare_chunking_strategies",
                duration_ms=sum(
                    float(row["duration_ms"])
                    for row in chunking_comparison.values()
                ),
                summary=(
                    "Chunk counts: "
                    + ", ".join(
                        f"{name}={row['chunk_count']}"
                        for name, row in chunking_comparison.items()
                    )
                ),
                evidence_kind="actual",
            )
        )

    query_started = time.perf_counter()
    strategy = _STRATEGY_ALIASES.get(cfg["strategy"], cfg["strategy"])
    raw_hits = retrieve_chunks(
        chunks, cfg["query"], strategy=strategy, top_k=cfg["top_k"]
    )
    hits = [serialize_chunk(hit) for hit in raw_hits]
    query_ms = elapsed_ms(query_started)
    trace.append(
        trace_step(
            "retrieve_chunks",
            duration_ms=query_ms,
            summary=(
                f"{len(hits)} hit(s) with strategy {strategy} "
                f"over {len(chunks)} chunk(s)"
            ),
            input_summary={"query": cfg["query"], "top_k": cfg["top_k"]},
            output_summary=[hit["chunk_id"] for hit in hits],
            evidence_kind="actual",
        )
    )
    if not hits:
        warnings.append(
            "No chunks matched the query. Try a different query or check the selected documents."
        )

    items = list(context["items"])
    evaluation_available = bool(cfg["evaluate_gold"] and items)
    if cfg["evaluate_gold"] and not items:
        warnings.append(
            "No evaluation questions were found. Create a dataset with questions and expected answers to evaluate retrieval."
        )
    gold_payload: Optional[Dict[str, Any]] = None
    failures: List[Dict[str, Any]] = []
    if evaluation_available:
        eval_started = time.perf_counter()
        summary = evaluate_retrieval(
            chunks, items, strategy=strategy, top_k=cfg["top_k"]
        )
        gold_payload = {
            "available": True,
            "version": "1",
            "dataset_id": str(
                (context["dataset"] or {}).get("id") or "synthetic-sample"
            ),
            "status": "synthetic" if context["synthetic"] or context["source"] == "builtin_sample" else "user_provided",
            "labels_reviewed": not (
                context["synthetic"] or context["source"] == "builtin_sample"
            ),
            "metrics": _metrics_from_summary(summary),
            "cases_detail": summary.get("cases_detail") or [],
            "backend": strategy,
        }
        failures = _extract_failures(gold_payload["cases_detail"])
        trace.append(
            trace_step(
                "evaluate_retrieval",
                duration_ms=elapsed_ms(eval_started),
                summary=(
                    f"{gold_payload['metrics']['cases']} case(s); "
                    f"Recall@k={gold_payload['metrics']['recall_at_5']}, "
                    f"MRR={gold_payload['metrics']['mrr']}, "
                    f"hit_rate={gold_payload['metrics']['hit_rate']}"
                ),
                evidence_kind="actual",
            )
        )
    else:
        trace.append(
            trace_step(
                "evaluate_retrieval",
                status="warn",
                duration_ms=0.0,
                summary="Skipped or unavailable (no dataset questions).",
            )
        )

    comparison: Optional[Dict[str, Any]] = None
    compare_name = cfg["compare_strategy"]
    if compare_name != "none" and compare_name != cfg["strategy"]:
        compare_started = time.perf_counter()
        compare_strategy = _STRATEGY_ALIASES.get(compare_name, compare_name)
        compare_hits = [
            serialize_chunk(hit)
            for hit in retrieve_chunks(
                chunks, cfg["query"], strategy=compare_strategy, top_k=cfg["top_k"]
            )
        ]
        compare_query_ms = elapsed_ms(compare_started)
        compare_gold: Optional[Dict[str, Any]] = None
        metric_deltas: Dict[str, float] = {}
        if evaluation_available:
            compare_summary = evaluate_retrieval(
                chunks, items, strategy=compare_strategy, top_k=cfg["top_k"]
            )
            compare_metrics = _metrics_from_summary(compare_summary)
            compare_gold = {"available": True, "metrics": compare_metrics}
            base_metrics = (gold_payload or {}).get("metrics") or {}
            for key in ("hit_rate", "recall_at_5", "mrr"):
                metric_deltas[key] = round4(
                    float(base_metrics.get(key) or 0.0)
                    - float(compare_metrics.get(key) or 0.0)
                )
        comparison = {
            "strategy": compare_name,
            "backend": compare_strategy,
            "query_latency_ms": compare_query_ms,
            "hits": compare_hits,
            "hit_count": len(compare_hits),
            "denied_count": 0,
            "gold": compare_gold,
            "metric_deltas": metric_deltas,
        }
        trace.append(
            trace_step(
                "compare_strategy",
                duration_ms=compare_query_ms,
                summary=(
                    f"Compared {cfg['strategy']} against {compare_name}"
                    + (
                        f" (Recall delta {metric_deltas.get('recall_at_5', 0)})"
                        if metric_deltas
                        else ""
                    )
                ),
                evidence_kind="actual",
            )
        )

    metrics: Dict[str, Any] = {
        "hit_count": len(hits),
        "candidate_count": len(chunks),
        "denied_count": 0,
        "query_latency_ms": query_ms,
        "load_ms": elapsed_ms(load_started),
        "latency_ms": elapsed_ms(total_started),
        "documents": len(documents_meta),
        "chunks": len(chunks),
        "chunk_strategy_count": len(chunking_comparison),
    }
    if gold_payload:
        metrics.update(gold_payload["metrics"])
    if comparison:
        metrics["compare_query_latency_ms"] = comparison["query_latency_ms"]
        if comparison.get("gold"):
            for key, value in comparison["gold"]["metrics"].items():
                if key in {"recall_at_5", "mrr", "hit_rate"}:
                    metrics[f"compare_{key}"] = value

    checks: List[Dict[str, Any]] = [
        {
            "name": "query_returned_hits",
            "passed": len(hits) > 0,
            "detail": f"{len(hits)} chunk(s) returned.",
        },
        {
            "name": "documents_provided_chunks",
            "passed": len(chunks) > 0,
            "detail": f"{len(chunks)} chunk(s) prepared from {len(documents_meta)} document(s).",
        },
    ]
    if gold_payload:
        checks.extend(
            [
                {
                    "name": "evaluation_recall_at_k_at_least_0_5",
                    "passed": float(gold_payload["metrics"]["recall_at_5"]) >= 0.5,
                    "detail": f"Recall@k = {gold_payload['metrics']['recall_at_5']}.",
                },
                {
                    "name": "evaluation_has_no_zero_hit_cases",
                    "passed": float(gold_payload["metrics"]["zero_hit_rate"]) == 0.0,
                    "detail": f"Zero-hit rate = {gold_payload['metrics']['zero_hit_rate']}.",
                },
            ]
        )
    if comparison and comparison.get("metric_deltas"):
        delta = float(comparison["metric_deltas"].get("recall_at_5", 0.0))
        checks.append(
            {
                "name": "selected_strategy_matches_or_beats_comparison",
                "passed": delta >= 0.0,
                "detail": (
                    f"Recall@k delta vs {compare_name}: {delta} "
                    "(positive favours the selected strategy)."
                ),
            }
        )
    evaluation = evaluation_result(
        checks,
        summary=(
            "Runs local chunking and retrieval over caller-scoped documents and "
            "measures deterministic metrics."
        ),
    )
    trace.append(
        trace_step(
            "evaluate_checks",
            duration_ms=0.0,
            summary=evaluation["summary"],
            evidence_kind="actual",
        )
    )

    evidence_items = [
        evidence(
            "actual",
            f"Local {cfg['strategy']} retrieval execution",
            (
                f"Query latency {query_ms} ms over {len(chunks)} chunk(s) from "
                f"{len(documents_meta)} document(s)."
            ),
            source="playground.documents",
        ),
        evidence(
            "actual",
            "Offline deterministic dense/hash representations",
            (
                "Dense and hybrid variants use deterministic hash embeddings; "
                "they exercise real retrieval code but do not measure semantic embedding quality."
            ),
            source="FakeEmbeddingProvider",
        ),
    ]
    if gold_payload:
        evidence_items.append(
            evidence(
                "actual",
                "Dataset retrieval evaluation",
                (
                    f"{gold_payload['metrics']['cases']} case(s) from "
                    f"{gold_payload['dataset_id']}; "
                    f"labels_reviewed={gold_payload['labels_reviewed']}."
                ),
                source="playground.documents.evaluate_retrieval",
            )
        )
    if context["source"] == "builtin_sample":
        evidence_items.append(
            evidence(
                "simulated",
                "Built-in synthetic sample documents",
                (
                    "No user documents were selected; the lab used the clearly "
                    "labelled synthetic sample so every workflow remains executable."
                ),
                source="playground.documents",
            )
        )

    primary_key = "recall_at_5" if gold_payload else "hit_count"
    primary_value = metrics.get(primary_key, 0.0)
    primary_label = "Recall@k (evaluation dataset)" if gold_payload else "Hits returned"
    primary_unit = "" if gold_payload else "hits"

    result_payload = {
        "query": cfg["query"],
        "strategy": cfg["strategy"],
        "backend": strategy,
        "top_k": cfg["top_k"],
        "chunk_strategy": cfg["chunk_strategy"],
        "chunk_size": cfg["chunk_size"],
        "chunk_overlap": cfg["chunk_overlap"],
        "hits": hits,
        "hit_count": len(hits),
        "denied_count": 0,
        "candidate_count": len(chunks),
        "query_latency_ms": query_ms,
        "documents": documents_meta,
        "input_source": context["source"],
        "synthetic": context["source"] == "builtin_sample",
        "corpus": {
            "chunk_count": len(chunks),
            "document_count": len(documents_meta),
            "chunk_strategy": cfg["chunk_strategy"],
            "source": context["source"],
        },
        "chunking_comparison": chunking_comparison,
        "available_strategies": list(STRATEGIES),
        "gold_evaluation": (
            {
                key: value
                for key, value in gold_payload.items()
                if key != "cases_detail"
            }
            if gold_payload
            else {"available": False}
        ),
        "gold_cases": gold_payload["cases_detail"] if gold_payload else [],
        "comparison": comparison,
        "failures": failures,
        "label": (
            "Actual local retrieval over caller-owned documents or the labelled "
            "synthetic sample; dense vectors are offline hash embeddings."
        ),
    }
    debug_info = {
        "warnings": warnings,
        "errors": [],
        "notes": list(LAB_META["notes"]),
        "details": {
            "access_scope": "caller_access_fingerprint",
            "document_ids": list(cfg["document_ids"]),
            "dataset_id": cfg["dataset_id"],
            "failures_sample": failures[:5],
        },
    }
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"{cfg['strategy']} returned {len(hits)} hit(s) in {query_ms} ms"
            + (
                f"; evaluation Recall@k "
                f"{gold_payload['metrics']['recall_at_5']}"
                if gold_payload
                else ""
            )
            + (f"; compared with {compare_name}" if comparison else "")
            + "."
        ),
        metrics=metrics,
        primary_metric={
            "key": primary_key,
            "label": primary_label,
            "value": primary_value,
            "unit": primary_unit,
            "evidence": "actual",
        },
        result=result_payload,
        evaluation=evaluation,
        evidence_items=evidence_items,
        trace=trace,
        debug=debug_info,
        duration_ms=elapsed_ms(total_started),
        note=LAB_META["notes"][0],
    )
