"""Lab 2 - RAG Engineering.

Runs local retrieval experiments over user-uploaded documents (or the clearly
labelled built-in synthetic sample). It compares chunking strategies, sparse
BM25, dense hash embeddings, hybrid fusion, and reranking, and evaluates
retrieval against user-provided datasets or the synthetic sample dataset.
"""

from __future__ import annotations

import math
import threading
import time
import uuid
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...rag.access import (
    RETRIEVAL_POLICY_VERSION,
    DocumentAccess,
    RetrievalAccess,
    authorize_document,
    ensure_retrieval_access,
)
from ...rag.models import RetrievalHit, RetrievalResult
from ...rag.reranking import (
    RERANK_STRATEGIES,
    RerankingRetriever,
    RerankStrategyUnavailable,
    build_configured_reranker,
    build_reranker,
    require_strategy_available,
)
from ...rag.settings import RagSettings
from ...session_context import normalize_session_id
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
    now_iso,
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
from ..errors import PlaygroundNotFoundError, PlaygroundValidationError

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
        "rerank_strategy",
        "Reranking strategy",
        "select",
        "lexical",
        options=options(
            [
                ("lexical", "Lexical"),
                ("cross_encoder", "Cross-Encoder"),
                ("llm", "LLM"),
            ]
        ),
        help_text=(
            "Strategy used to reorder the retrieved candidates. Unavailable "
            "strategies fall back to lexical reranking with an explicit label."
        ),
    ),
    field(
        "simulate_poor_initial_ranking",
        "Simulate Poor Initial Ranking",
        "toggle",
        False,
        help_text=(
            "Intentionally disrupt the initial result order to demonstrate how "
            "reranking improves relevance."
        ),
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
    "label": "Reranking",
    "tagline": "Compare reranking strategies on your documents",
    "description": (
        "Upload your own documents (or use the labelled synthetic sample), run "
        "initial retrieval, apply Lexical, Cross-Encoder, or LLM reranking, and "
        "compare the initial and final rankings."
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


class _ChunkRetriever:
    """SearchRetriever over caller-resolved Studio chunks.

    It converts the independent document chunks to the shared ``RetrievalHit``
    contract so the existing ``RerankingRetriever`` can rerank them while
    applying its normal authorization and fallback handling.
    """

    def __init__(
        self,
        chunks: Sequence[Mapping[str, Any]],
        strategy: str,
        *,
        simulate_poor_initial_ranking: bool = False,
    ) -> None:
        self.chunks = [dict(chunk) for chunk in chunks]
        self.strategy = strategy
        self.simulate_poor_initial_ranking = bool(simulate_poor_initial_ranking)
        self.backend = f"studio-{strategy}"
        self.last_backend = self.backend
        self.last_original_hits: tuple[RetrievalHit, ...] = ()

    def search(
        self, query: str, *, access: RetrievalAccess, k: int = 4
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        raw_hits = retrieve_chunks(
            self.chunks, query, strategy=self.strategy, top_k=max(1, int(k))
        )
        document_access = DocumentAccess(
            tenant_id=access.tenant_id, acl_tags=tuple(access.acl_tags)
        )
        hits = []
        for rank, raw in enumerate(raw_hits, start=1):
            hits.append(
                RetrievalHit(
                    chunk_id=str(raw.get("chunk_id") or f"chunk-{rank}"),
                    document_id=str(raw.get("document_id") or "document"),
                    title=str(
                        raw.get("document_title") or raw.get("title") or "Document"
                    ),
                    version="1",
                    content=str(raw.get("content") or ""),
                    document_access=document_access,
                    page=raw.get("page"),
                    section=str(raw.get("section") or ""),
                    score=(
                        float(raw["score"])
                        if raw.get("score") is not None
                        else None
                    ),
                    rank=rank,
                    metadata={
                        "source": str(raw.get("document_title") or ""),
                        "filename": str(raw.get("document_filename") or ""),
                    },
                    backend=self.strategy,
                )
            )
        actual_hits = tuple(hits)
        self.last_original_hits = actual_hits
        if self.simulate_poor_initial_ranking and len(actual_hits) > 1:
            permuted = []
            for new_rank, hit in enumerate(reversed(actual_hits), start=1):
                metadata = dict(hit.metadata or {})
                metadata["original_rank"] = int(hit.rank or 0)
                metadata["demo_perturbed"] = True
                permuted.append(replace(hit, rank=new_rank, metadata=metadata))
            hits = permuted
        self.last_backend = self.backend
        return RetrievalResult(
            hits=tuple(hits),
            backend=self.backend,
            requested_k=max(1, int(k)),
            candidate_count=len(self.chunks),
            denied_count=0,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


def _retrieval_order_payload(
    hits: Sequence[RetrievalHit],
) -> List[Dict[str, Any]]:
    return [
        {
            "rank": int(hit.rank or index),
            "chunk_id": str(hit.chunk_id or ""),
            "document_id": str(hit.document_id or ""),
            "title": str(hit.title or ""),
            "filename": str((hit.metadata or {}).get("filename") or ""),
            "page": hit.page,
            "section": str(hit.section or ""),
            "score": (
                round(float(hit.score), 6) if hit.score is not None else None
            ),
            "snippet": " ".join(str(hit.content or "").split())[:240],
        }
        for index, hit in enumerate(hits, start=1)
    ]


def _rank_record_key(record: Mapping[str, Any]) -> str:
    chunk_id = str(record.get("chunk_id") or "").strip()
    if chunk_id:
        return chunk_id
    return "|".join(
        [
            str(record.get("document_id") or ""),
            str(record.get("section") or ""),
            str(record.get("title") or ""),
        ]
    )


def _rank_change_summary(
    before: Sequence[Mapping[str, Any]],
    after: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    initial = {
        _rank_record_key(record): int(record.get("rank") or index)
        for index, record in enumerate(before, start=1)
    }
    final = {
        _rank_record_key(record): int(record.get("rank") or index)
        for index, record in enumerate(after, start=1)
    }
    moved_up: List[str] = []
    moved_down: List[str] = []
    unchanged: List[str] = []
    dropped: List[str] = []
    for key, initial_rank in initial.items():
        final_rank = final.get(key)
        if final_rank is None:
            dropped.append(key)
        elif final_rank < initial_rank:
            moved_up.append(key)
        elif final_rank > initial_rank:
            moved_down.append(key)
        else:
            unchanged.append(key)
    added = [key for key in final if key not in initial]
    return {
        "before_count": len(before),
        "after_count": len(after),
        "moved_up": moved_up,
        "moved_down": moved_down,
        "unchanged": unchanged,
        "dropped": dropped,
        "added": added,
        "changed_count": len(moved_up) + len(moved_down) + len(dropped) + len(added),
        "reordered": bool(moved_up or moved_down),
        "same_candidate_set": sorted(initial) == sorted(final),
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
        "rerank_strategy": as_choice(
            merged.get("rerank_strategy"), "rerank_strategy", RERANK_STRATEGIES
        ),
        "simulate_poor_initial_ranking": as_bool(
            merged.get("simulate_poor_initial_ranking"),
            "simulate_poor_initial_ranking",
        ),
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

    rerank_started = time.perf_counter()
    initial_strategy = _STRATEGY_ALIASES.get(cfg["strategy"], cfg["strategy"])
    rerank_strategy = cfg["rerank_strategy"]
    rerank_settings = RagSettings(rerank_strategy=rerank_strategy)
    base_retriever = _ChunkRetriever(
        chunks,
        initial_strategy,
        simulate_poor_initial_ranking=bool(cfg["simulate_poor_initial_ranking"]),
    )
    rerank_retriever = RerankingRetriever(
        base_retriever,
        build_reranker(rerank_settings),
        retrieval_top_k=int(cfg["top_k"]),
        rerank_top_n=int(cfg["top_k"]),
        strategy=rerank_strategy,
    )
    reranked_result = rerank_retriever.search(
        cfg["query"], access=access, k=int(cfg["top_k"])
    )
    rerank_meta = dict(reranked_result.rerank or {})
    before_records = list(rerank_meta.get("before") or [])
    after_records = list(rerank_meta.get("after") or [])
    original_retrieval_order = _retrieval_order_payload(
        base_retriever.last_original_hits
    )
    rank_changes = _rank_change_summary(before_records, after_records)
    rerank_fallback = bool(rerank_meta.get("fallback_used"))
    rerank_proxy = bool(rerank_meta.get("proxy"))
    rerank_payload: Dict[str, Any] = {
        "available": True,
        "enabled": True,
        "initial_order_simulated": bool(
            cfg["simulate_poor_initial_ranking"]
        ),
        "demo_permutation": (
            "reverse"
            if cfg["simulate_poor_initial_ranking"]
            and len(original_retrieval_order) > 1
            else "none"
        ),
        "original_retrieval_order": original_retrieval_order,
        "strategy": str(rerank_meta.get("strategy") or rerank_strategy),
        "reranker": str(rerank_meta.get("reranker") or ""),
        "model_name": str(
            rerank_meta.get("model_name") or rerank_meta.get("model") or ""
        ),
        "fallback_used": rerank_fallback,
        "fallback_reason": str(rerank_meta.get("fallback_reason") or ""),
        "fallback_reranker": str(rerank_meta.get("fallback_reranker") or ""),
        "proxy": rerank_proxy,
        "retrieval_top_k": int(rerank_meta.get("retrieval_top_k") or cfg["top_k"]),
        "rerank_top_n": int(rerank_meta.get("rerank_top_n") or cfg["top_k"]),
        "candidate_count": int(
            rerank_meta.get("candidate_count") or len(before_records)
        ),
        "output_count": int(rerank_meta.get("output_count") or len(after_records)),
        "reordered": bool(rerank_meta.get("reordered")),
        "rank_changes": rank_changes,
        "before": before_records,
        "after": after_records,
        "latency_ms": float(rerank_meta.get("latency_ms") or 0.0),
        "label": (
            f"Actual {rerank_strategy} reranking over the retrieved candidate set"
            + (
                "; the requested strategy was unavailable and the labelled lexical fallback ran."
                if rerank_fallback or rerank_proxy
                else "."
            )
        ),
    }
    trace.append(
        trace_step(
            "rerank_candidates",
            duration_ms=elapsed_ms(rerank_started),
            summary=(
                f"{rerank_strategy} reranking: {len(before_records)} candidate(s) -> "
                f"{len(after_records)} result(s), "
                f"{rank_changes['changed_count']} rank change(s)"
                + (" (fallback used)" if rerank_fallback or rerank_proxy else "")
            ),
            evidence_kind="actual",
        )
    )
    if rerank_fallback or rerank_proxy:
        warnings.append(
            f"Requested {rerank_strategy} reranker was unavailable; the deterministic "
            "lexical fallback produced the final ordering."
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
        "rerank_candidates": len(before_records),
        "rerank_outputs": len(after_records),
        "rerank_rank_changes": int(rank_changes["changed_count"]),
        "rerank_reordered": bool(rank_changes["reordered"]),
        "rerank_fallback": bool(rerank_fallback or rerank_proxy),
        "rerank_latency_ms": round4(rerank_payload["latency_ms"]),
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
    evidence_items.append(
        evidence(
            "actual",
            f"Reranking strategy: {rerank_strategy}",
            (
                f"Reordered {len(before_records)} retrieved candidate(s) into "
                f"{len(after_records)} result(s); "
                f"{rank_changes['changed_count']} rank change(s)."
                + (
                    " A labelled lexical fallback was used."
                    if rerank_fallback or rerank_proxy
                    else ""
                )
            ),
            source="support_agent.rag.reranking",
        )
    )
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
        "rerank": rerank_payload,
        "available_strategies": list(STRATEGIES),
        "available_rerank_strategies": list(RERANK_STRATEGIES),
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
            "rerank_strategy": cfg["rerank_strategy"],
            "simulate_poor_initial_ranking": bool(
                cfg["simulate_poor_initial_ranking"]
            ),
            "rerank_fallback": bool(rerank_fallback or rerank_proxy),
            "rank_changes": rank_changes,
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
            + (
                f"; {rerank_strategy} reranking changed "
                f"{rank_changes['changed_count']} rank(s)"
                if rank_changes["changed_count"]
                else f"; {rerank_strategy} reranking kept the order"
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


def _require_strategy_available(
    strategy: str, platform: Any = None
) -> Dict[str, Any]:
    try:
        return require_strategy_available(strategy, platform)
    except RerankStrategyUnavailable as exc:
        raise PlaygroundValidationError(str(exc)) from exc


class _StoredCandidateRetriever:
    """Return the exact candidate hits produced by the Search action.

    This retriever never calls the underlying retrieval pipeline. It exists so
    the Run Reranking action can pass the same authorized candidate set to the
    existing ``RerankingRetriever`` without retrieving again.
    """

    def __init__(
        self, hits: Sequence[RetrievalHit], *, backend: str = "studio-retained-candidates"
    ) -> None:
        self.hits = tuple(hits)
        self.backend = backend
        self.last_backend = backend

    def search(
        self, query: str, *, access: RetrievalAccess, k: int = 4
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        authorized = [
            hit
            for hit in self.hits
            if getattr(hit, "document_access", None) is not None
            and authorize_document(hit.document_access, access).allowed
        ]
        requested = max(1, int(k))
        return RetrievalResult(
            hits=tuple(authorized[:requested]),
            backend=self.backend,
            requested_k=requested,
            candidate_count=len(self.hits),
            denied_count=len(self.hits) - len(authorized),
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


class RetrievalSessionStore:
    """Bounded, access-scoped in-memory store of Search action candidates."""

    def __init__(self, *, ttl_seconds: int = 3600, max_sessions: int = 200) -> None:
        self.ttl_seconds = int(ttl_seconds)
        self.max_sessions = int(max_sessions)
        self._lock = threading.Lock()
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def _prune_locked(self, now: float) -> None:
        expired = [
            key
            for key, record in self._sessions.items()
            if float(record.get("expires_at") or 0.0) <= now
        ]
        for key in expired:
            self._sessions.pop(key, None)
        while len(self._sessions) > self.max_sessions:
            oldest = min(
                self._sessions.items(),
                key=lambda item: float(item[1].get("created_at") or 0.0),
            )[0]
            self._sessions.pop(oldest, None)

    def save(
        self,
        access: RetrievalAccess,
        payload: Mapping[str, Any],
        hits: Sequence[RetrievalHit],
        *,
        session_id: str = "",
    ) -> str:
        access = ensure_retrieval_access(access)
        token = f"pg_ret_{uuid.uuid4().hex}"
        now = time.time()
        record = {
            "retrieval_id": token,
            "access_fingerprint": access.fingerprint(),
            "browser_session_id": normalize_session_id(session_id),
            "created_at": now,
            "expires_at": now + self.ttl_seconds,
            "payload": dict(payload),
            "hits": tuple(hits),
        }
        with self._lock:
            self._prune_locked(now)
            self._sessions[token] = record
        return token

    def get(
        self,
        access: RetrievalAccess,
        retrieval_id: str,
        *,
        session_id: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        token = str(retrieval_id or "").strip()
        expected_session = normalize_session_id(session_id)
        now = time.time()
        with self._lock:
            record = self._sessions.get(token)
            if (
                record is None
                or record.get("access_fingerprint") != access.fingerprint()
                or record.get("browser_session_id") != expected_session
            ):
                raise PlaygroundNotFoundError("Retrieval session not found.")
            if float(record.get("expires_at") or 0.0) <= now:
                self._sessions.pop(token, None)
                raise PlaygroundNotFoundError("Retrieval session expired.")
            return record

    def delete(
        self,
        access: RetrievalAccess,
        retrieval_id: str,
        *,
        session_id: str = "",
    ) -> bool:
        access = ensure_retrieval_access(access)
        token = str(retrieval_id or "").strip()
        expected_session = normalize_session_id(session_id)
        with self._lock:
            record = self._sessions.get(token)
            if (
                record is None
                or record.get("access_fingerprint") != access.fingerprint()
                or record.get("browser_session_id") != expected_session
            ):
                return False
            self._sessions.pop(token, None)
            return True


def retrieve_candidates(
    config: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    documents: Any = None,
) -> Tuple[Dict[str, Any], List[RetrievalHit]]:
    """Run only the initial retrieval stage for the Reranking Demo."""

    access = ensure_retrieval_access(access)
    cfg = normalize_config(config)
    documents = ensure_document_service(documents)
    context = documents.resolve_context(
        access,
        document_ids=cfg["document_ids"],
        dataset_id=cfg["dataset_id"],
        chunk_strategy=cfg["chunk_strategy"],
        chunk_size=cfg["chunk_size"],
        chunk_overlap=cfg["chunk_overlap"],
        include_samples_when_empty=True,
    )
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
    initial_strategy = _STRATEGY_ALIASES.get(cfg["strategy"], cfg["strategy"])
    base_retriever = _ChunkRetriever(
        chunks,
        initial_strategy,
        simulate_poor_initial_ranking=bool(
            cfg["simulate_poor_initial_ranking"]
        ),
    )
    retrieval_started = time.perf_counter()
    retrieved = base_retriever.search(
        cfg["query"], access=access, k=int(cfg["top_k"])
    )
    retrieval_ms = elapsed_ms(retrieval_started)
    original_order = _retrieval_order_payload(base_retriever.last_original_hits)
    initial_results = _retrieval_order_payload(retrieved.hits)
    initial_order_simulated = bool(cfg["simulate_poor_initial_ranking"])
    demo_permutation = (
        "reverse"
        if initial_order_simulated and len(original_order) > 1
        else "none"
    )
    payload: Dict[str, Any] = {
        "available": True,
        "action": "retrieve",
        "query": cfg["query"],
        "strategy": initial_strategy,
        "input_source": context["source"],
        "synthetic": context["source"] == "builtin_sample",
        "documents": documents_meta,
        "initial_order_simulated": initial_order_simulated,
        "demo_permutation": demo_permutation,
        "original_retrieval_order": original_order,
        "initial_results": initial_results,
        "result_count": len(initial_results),
        "chunks_available": len(chunks),
        "retrieval_latency_ms": retrieval_ms,
        "retrieved_at": now_iso(),
    }
    return payload, list(retrieved.hits)


def rerank_candidates(
    session: Mapping[str, Any],
    *,
    rerank_strategy: Any,
    access: RetrievalAccess,
    platform: Any = None,
) -> Dict[str, Any]:
    """Rerank the exact Search action candidate set without retrieving again."""

    access = ensure_retrieval_access(access)
    clean_strategy = as_choice(
        rerank_strategy, "rerank_strategy", RERANK_STRATEGIES
    )
    _require_strategy_available(clean_strategy, platform)
    hits = list(session.get("hits") or [])
    payload = dict(session.get("payload") or {})
    query = str(payload.get("query") or "")
    initial_order_simulated = bool(payload.get("initial_order_simulated"))
    demo_permutation = str(payload.get("demo_permutation") or "none")
    original_order = list(payload.get("original_retrieval_order") or [])
    rerank_started = time.perf_counter()
    reranker = build_configured_reranker(clean_strategy, platform)
    stored_retriever = _StoredCandidateRetriever(hits)
    candidate_count = max(1, len(hits))
    rerank_retriever = RerankingRetriever(
        stored_retriever,
        reranker,
        retrieval_top_k=candidate_count,
        rerank_top_n=candidate_count,
        strategy=clean_strategy,
    )
    reranked_result = rerank_retriever.search(
        query, access=access, k=candidate_count
    )
    rerank_meta = dict(reranked_result.rerank or {})
    before_records = list(rerank_meta.get("before") or [])
    after_records = list(rerank_meta.get("after") or [])
    rank_changes = _rank_change_summary(before_records, after_records)
    rerank_fallback = bool(rerank_meta.get("fallback_used"))
    rerank_proxy = bool(rerank_meta.get("proxy"))
    latency_ms = elapsed_ms(rerank_started)
    return {
        "available": True,
        "action": "rerank",
        "retrieval_id": str(session.get("retrieval_id") or ""),
        "query": query,
        "strategy": str(rerank_meta.get("strategy") or clean_strategy),
        "reranker": str(rerank_meta.get("reranker") or ""),
        "model_name": str(
            rerank_meta.get("model_name") or rerank_meta.get("model") or ""
        ),
        "fallback_used": rerank_fallback,
        "fallback_reason": str(rerank_meta.get("fallback_reason") or ""),
        "fallback_reranker": str(rerank_meta.get("fallback_reranker") or ""),
        "proxy": rerank_proxy,
        "retrieval_top_k": int(
            rerank_meta.get("retrieval_top_k") or candidate_count
        ),
        "rerank_top_n": int(rerank_meta.get("rerank_top_n") or candidate_count),
        "candidate_count": int(
            rerank_meta.get("candidate_count") or len(before_records)
        ),
        "output_count": int(rerank_meta.get("output_count") or len(after_records)),
        "reordered": bool(rerank_meta.get("reordered")),
        "initial_order_simulated": initial_order_simulated,
        "demo_permutation": demo_permutation,
        "original_retrieval_order": original_order,
        "before": before_records,
        "after": after_records,
        "rank_changes": rank_changes,
        "latency_ms": latency_ms,
        "label": (
            f"Actual {clean_strategy} reranking over the exact retrieved candidate set"
            + (
                "; the requested strategy was unavailable and the labelled lexical fallback ran."
                if rerank_fallback or rerank_proxy
                else "."
            )
        ),
    }
