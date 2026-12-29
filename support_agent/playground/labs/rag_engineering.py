"""Lab 2 - RAG Engineering.

Runs the repository's real offline retrieval variants and gold-set evaluator
over the approved manifest corpus under the caller's access context. Dense and
hybrid variants use the deterministic FakeEmbeddingProvider hash vectors; the
result is labelled as local deterministic execution, not semantic quality.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from ...db import PROJECT_ROOT
from ...rag.access import (
    DocumentAccess,
    RetrievalAccess,
    authorize_document,
    ensure_retrieval_access,
)
from ...rag.models import RetrievalHit
from ..common import (
    as_bool,
    as_choice,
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
from ..errors import PlaygroundValidationError

LAB_ID = "rag-engineering"

STRATEGIES = (
    "bm25_baseline",
    "dense_baseline",
    "hybrid",
    "hybrid_rewrite",
    "nexus_agentic",
    "nexus_graph",
)
COMPARE_STRATEGIES = ("none",) + STRATEGIES
CHUNK_STRATEGIES = ("recursive", "fixed", "heading")

LAB_FIELDS = [
    field(
        "query",
        "Retrieval query",
        "textarea",
        "How do I install the VPN client on a Windows laptop?",
        help_text="Question sent to the selected retriever under your access context.",
    ),
    field(
        "strategy",
        "Retrieval strategy",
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
        help_text="All variants use the local deterministic corpus and enforce tenant/ACL policy.",
    ),
    field(
        "compare_strategy",
        "Compare against",
        "select",
        "bm25_baseline",
        options=options(
            [("none", "No comparison")] + [(item, item) for item in STRATEGIES]
        ),
        help_text="Optionally run a second strategy on the same query and gold set.",
    ),
    field(
        "top_k",
        "Top-k results",
        "number",
        5,
        minimum=1,
        maximum=10,
        step=1,
        help_text="Number of authorized hits returned for the query.",
    ),
    field(
        "chunk_strategy",
        "Corpus chunk strategy",
        "select",
        "recursive",
        options=options(
            [
                ("recursive", "Recursive splitting"),
                ("fixed", "Fixed windows"),
                ("heading", "Heading-aware blocks"),
            ]
        ),
        help_text="How the local manifest corpus is chunked before retrieval.",
    ),
    field(
        "evaluate_gold",
        "Evaluate on gold set",
        "toggle",
        True,
        help_text="Run the 30-case provisional gold set and report Recall@k, MRR, nDCG, and leakage.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = {
    "id": LAB_ID,
    "label": "RAG Engineering",
    "tagline": "Compare retrieval architectures on a real corpus",
    "description": (
        "Run BM25, offline dense-hash, hybrid, agentic, and graph retrieval "
        "variants over the local corpus. Inspect ranked hits, measure gold-set "
        "quality, compare strategies, and debug leakage or zero-hit cases."
    ),
    "icon": "book",
    "step_labels": ["Learn", "Configure", "Execute", "Visualize", "Compare", "Evaluate", "Debug", "Save"],
    "learn": {
        "objectives": [
            "Compare lexical BM25 with offline dense and hybrid retrieval.",
            "Interpret Recall@k, MRR, nDCG, context precision, and leakage cases.",
            "See how tenant and ACL authorization filters candidate documents.",
            "Recognise why deterministic hash embeddings are not semantic quality evidence.",
        ],
        "concepts": [
            {
                "title": "Lexical vs dense retrieval",
                "body": (
                    "BM25 ranks documents by weighted term overlap. Dense retrieval "
                    "compares vectors; in this offline lab the vectors come from "
                    "FakeEmbeddingProvider hashed features, so they exercise the "
                    "pipeline without measuring semantic embedding quality."
                ),
            },
            {
                "title": "Hybrid retrieval and reranking",
                "body": (
                    "Hybrid pipelines combine lexical and dense candidates, often "
                    "using reciprocal-rank fusion, then apply local reranking or "
                    "query decomposition. The repository's M13 variants are reused "
                    "unchanged."
                ),
            },
            {
                "title": "Gold-set evaluation",
                "body": (
                    "Each gold case lists expected document/section labels and "
                    "forbidden documents. Metrics are computed only over hits "
                    "authorized for your access context. The 30-case gold set is "
                    "provisional and labels_reviewed is false."
                ),
            },
        ],
        "evidence_guide": [
            "Actual: execution of local retrievers, access checks, latency, and gold-set metrics.",
            "Offline deterministic: dense/hybrid vectors use FakeEmbeddingProvider hash vectors, not a neural embedding model.",
            "No live provider or neural cross-encoder is called by this lab.",
        ],
    },
    "config_fields": LAB_FIELDS,
    "default_config": LAB_DEFAULTS,
    "presets": [
        {
            "id": "hybrid-baseline",
            "label": "Hybrid vs BM25",
            "description": "Compare the hybrid pipeline with the lexical baseline.",
            "config": {},
        },
        {
            "id": "bm25-only",
            "label": "Lexical baseline",
            "description": "Run BM25 and compare with the agentic pipeline.",
            "config": {"strategy": "bm25_baseline", "compare_strategy": "nexus_agentic"},
        },
        {
            "id": "agentic",
            "label": "Agentic pipeline",
            "description": "Hybrid, decomposition, compression, and local reranking.",
            "config": {"strategy": "nexus_agentic", "compare_strategy": "hybrid"},
        },
        {
            "id": "fast-query",
            "label": "Query only (no gold eval)",
            "description": "Skip the 30-case evaluation for a quick retrieval inspection.",
            "config": {"evaluate_gold": False, "compare_strategy": "none"},
        },
    ],
    "capabilities": [
        "Reuses manifest corpus loader and chunking strategies",
        "BM25, dense-hash, hybrid, agentic, and graph retrievers",
        "Gold-set evaluation via experiments.rag.gold.evaluate_retriever",
        "Caller-scoped tenant/ACL retrieval policy",
    ],
    "notes": [
        "Dense and hybrid variants use FakeEmbeddingProvider (hash vectors, 1536 dims) and are not semantic-quality evidence.",
        "The 30-case gold set is provisional (labels_reviewed=false).",
        "Retrieval runs under the caller's tenant/ACL access; other tenants or tags may legitimately see zero hits.",
        "A gold-set ACL negative hit counts as leakage only when the returned document is not authorized for the caller's ACL tags (for example, an admin caller may legitimately retrieve the admin runbook).",
    ],
}

_VARIANTS_LOCK = threading.Lock()
_VARIANTS_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}
_DOCUMENT_ACCESS_LOCK = threading.Lock()
_DOCUMENT_ACCESS_CACHE: Dict[str, Dict[str, DocumentAccess]] = {}


def _document_access_map(project_root: Path) -> Dict[str, DocumentAccess]:
    """Return manifest document ACL metadata keyed by document id."""

    from ...rag.manifest import load_manifest

    manifest_path = project_root / "corpus" / "manifest.yaml"
    key = str(manifest_path.resolve())
    cached = _DOCUMENT_ACCESS_CACHE.get(key)
    if cached is not None:
        return cached
    with _DOCUMENT_ACCESS_LOCK:
        cached = _DOCUMENT_ACCESS_CACHE.get(key)
        if cached is not None:
            return cached
        manifest = load_manifest(manifest_path)
        mapping = {
            document.id: DocumentAccess(
                tenant_id=document.tenant_id, acl_tags=document.acl_tags
            )
            for document in manifest.documents
        }
        _DOCUMENT_ACCESS_CACHE[key] = mapping
        return mapping


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "query": as_str(merged.get("query"), "query", min_len=2, max_len=2000),
        "strategy": as_choice(merged.get("strategy"), "strategy", STRATEGIES),
        "compare_strategy": as_choice(
            merged.get("compare_strategy"), "compare_strategy", COMPARE_STRATEGIES
        ),
        "top_k": as_int(merged.get("top_k"), "top_k", minimum=1, maximum=10),
        "chunk_strategy": as_choice(
            merged.get("chunk_strategy"), "chunk_strategy", CHUNK_STRATEGIES
        ),
        "evaluate_gold": as_bool(merged.get("evaluate_gold"), "evaluate_gold"),
    }


def _load_variants(project_root: Path, chunk_strategy: str) -> Tuple[List[RetrievalHit], Dict[str, Any]]:
    from experiments.m13.retrieval import build_retrieval_variants, load_corpus_hits

    manifest = project_root / "corpus" / "manifest.yaml"
    key = (str(manifest.resolve()), chunk_strategy)
    cached = _VARIANTS_CACHE.get(key)
    if cached is not None:
        return cached["hits"], cached["variants"]
    with _VARIANTS_LOCK:
        cached = _VARIANTS_CACHE.get(key)
        if cached is not None:
            return cached["hits"], cached["variants"]
        hits = list(load_corpus_hits(manifest, strategy=chunk_strategy))
        variants = build_retrieval_variants(hits)
        _VARIANTS_CACHE[key] = {"hits": hits, "variants": variants}
        return hits, variants


def _serialize_hits(hits: Sequence[RetrievalHit]) -> List[Dict[str, Any]]:
    payload: List[Dict[str, Any]] = []
    for hit in hits:
        payload.append(
            {
                "rank": int(hit.rank or 0),
                "chunk_id": hit.chunk_id,
                "document_id": hit.document_id,
                "title": hit.title,
                "version": hit.version,
                "section": hit.section,
                "page": hit.page,
                "score": round4(hit.score) if hit.score is not None else None,
                "backend": hit.backend,
                "snippet": " ".join(hit.content.split())[:360],
                "length_chars": len(hit.content or ""),
            }
        )
    return payload


def _gold_metrics(summary: Mapping[str, Any]) -> Dict[str, Any]:
    metrics = {
        "cases": int(summary.get("cases") or 0),
        "positive_cases": int(summary.get("positive_cases") or 0),
        "negative_cases": int(summary.get("negative_cases") or 0),
        "leakage_cases": int(summary.get("leakage_cases") or 0),
        "authorized_forbidden_cases": int(
            summary.get("authorized_forbidden_cases") or 0
        ),
        "zero_hit_rate": round4(summary.get("zero_hit_rate") or 0.0),
        "mrr": round4(summary.get("mrr") or 0.0),
        "ndcg_at_5": round4(summary.get("ndcg@5") or 0.0),
        "context_precision": round4(summary.get("context_precision") or 0.0),
    }
    for key in ("recall@1", "recall@3", "recall@5"):
        metrics[key.replace("@", "_at_")] = round4(summary.get(key) or 0.0)
    return metrics


def _run_gold(
    retriever: Any,
    gold: Mapping[str, Any],
    access: RetrievalAccess,
    *,
    root: Path | None = None,
) -> Dict[str, Any]:
    from experiments.rag.gold import evaluate_retriever

    summary = evaluate_retriever(retriever, gold, access=access, ks=(1, 3, 5))
    rows = [dict(row) for row in summary.get("cases_detail") or []]
    document_access = _document_access_map(root or PROJECT_ROOT)
    authorized_cases = 0
    authorized_documents: set[str] = set()
    for row in rows:
        gold_forbidden = [str(item) for item in row.get("forbidden_hit_ids") or []]
        row["authorized_forbidden_hit_ids"] = []
        row["authorized_forbidden_document_ids"] = []
        if not gold_forbidden:
            continue
        doc_by_chunk = {
            str(hit.get("chunk_id") or ""): str(hit.get("document_id") or "")
            for hit in row.get("top_hits") or []
            if isinstance(hit, Mapping)
        }
        unauthorized: List[str] = []
        authorized: List[str] = []
        authorized_docs: set[str] = set()
        for chunk_id in gold_forbidden:
            document_id = doc_by_chunk.get(chunk_id, "")
            policy = document_access.get(document_id)
            if policy is not None and authorize_document(policy, access).allowed:
                authorized.append(chunk_id)
                authorized_docs.add(document_id)
            else:
                unauthorized.append(chunk_id)
        if authorized:
            row["gold_forbidden_hit_ids"] = gold_forbidden
            row["forbidden_hit_ids"] = unauthorized
            row["authorized_forbidden_hit_ids"] = authorized
            row["authorized_forbidden_document_ids"] = sorted(authorized_docs)
            row["leakage"] = bool(unauthorized)
            authorized_documents.update(authorized_docs)
            if not unauthorized:
                authorized_cases += 1
    summary["leakage_cases"] = sum(1 for row in rows if row.get("leakage"))
    summary["authorized_forbidden_cases"] = authorized_cases
    summary["authorized_forbidden_document_ids"] = sorted(authorized_documents)
    summary["cases_detail"] = rows
    return {
        "metrics": _gold_metrics(summary),
        "cases_detail": rows,
        "backend": str(summary.get("backend") or ""),
        "authorized_forbidden_cases": authorized_cases,
        "authorized_forbidden_document_ids": sorted(authorized_documents),
    }


def _extract_failures(
    cases_detail: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    failures: List[Dict[str, Any]] = []
    for row in cases_detail:
        reasons: List[str] = []
        if row.get("leakage"):
            reasons.append("forbidden_document_returned")
        if row.get("zero_hit"):
            reasons.append("zero_hits")
        if "first_relevant_rank" in row and not row.get("first_relevant_rank"):
            reasons.append("relevant_not_retrieved")
        if reasons:
            failures.append(
                {
                    "id": row.get("id"),
                    "question": row.get("question"),
                    "reasons": reasons,
                    "first_relevant_rank": row.get("first_relevant_rank"),
                    "forbidden_hit_ids": row.get("forbidden_hit_ids") or [],
                }
            )
    return failures[:12]


def run(
    config: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    platform: Any = None,
    project_root: Any = None,
) -> Dict[str, Any]:
    del platform  # no live calls in this lab
    access = ensure_retrieval_access(access)
    cfg = normalize_config(config)
    root = Path(project_root) if project_root is not None else PROJECT_ROOT
    total_started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    load_started = time.perf_counter()
    hits, variants = _load_variants(root, cfg["chunk_strategy"])
    load_ms = elapsed_ms(load_started)
    trace.append(
        trace_step(
            "load_corpus_and_build_retrievers",
            duration_ms=load_ms,
            summary=(
                f"{len(hits)} chunk(s) from manifest; {len(variants)} strategy variant(s) ready"
            ),
            input_summary={"chunk_strategy": cfg["chunk_strategy"]},
            evidence_kind="actual",
        )
    )

    retriever = variants[cfg["strategy"]]
    query_started = time.perf_counter()
    result = retriever.search(cfg["query"], access=access, k=cfg["top_k"])
    query_ms = elapsed_ms(query_started)
    serialized_hits = _serialize_hits(result.hits)
    trace.append(
        trace_step(
            "retrieve_authorized_hits",
            duration_ms=query_ms,
            summary=(
                f"{len(result.hits)} authorized hit(s), {result.denied_count} denied "
                f"for caller policy"
            ),
            input_summary={"query": cfg["query"], "top_k": cfg["top_k"]},
            output_summary=[hit.chunk_id for hit in result.hits],
            evidence_kind="actual",
        )
    )
    if result.denied_count:
        warnings.append(
            f"{result.denied_count} corpus chunk(s) were denied by the caller's tenant/ACL policy."
        )
    if not result.hits:
        warnings.append(
            "No authorized hits were returned. Check the query or whether your access tags match the corpus."
        )

    gold_payload: Dict[str, Any] | None = None
    failures: List[Dict[str, Any]] = []
    if cfg["evaluate_gold"]:
        gold_started = time.perf_counter()
        from experiments.rag.gold import load_gold_set

        gold_path = root / "experiments" / "rag" / "gold_set_v1.json"
        gold = load_gold_set(gold_path)
        gold_result = _run_gold(retriever, gold, access, root=root)
        gold_ms = elapsed_ms(gold_started)
        gold_payload = {
            "available": True,
            "version": str(gold.get("version") or ""),
            "dataset_id": str(gold.get("dataset_id") or ""),
            "status": str(gold.get("status") or ""),
            "labels_reviewed": bool(gold.get("labels_reviewed")),
            "ks": [1, 3, 5],
            **gold_result,
        }
        failures = _extract_failures(gold_result["cases_detail"])
        trace.append(
            trace_step(
                "evaluate_gold_set",
                duration_ms=gold_ms,
                summary=(
                    f"Recall@5={gold_result['metrics']['recall_at_5']}, "
                    f"MRR={gold_result['metrics']['mrr']}, "
                    f"leakage={gold_result['metrics']['leakage_cases']} case(s)"
                ),
                evidence_kind="actual",
            )
        )
        if not bool(gold.get("labels_reviewed")):
            warnings.append(
                "Gold-set labels are provisional (labels_reviewed=false); treat quality metrics accordingly."
            )
        if int(gold_result.get("authorized_forbidden_cases") or 0):
            warnings.append(
                f"{gold_result['authorized_forbidden_cases']} gold-set ACL negative case(s) "
                "returned a document authorized for your access tags; those hits are not "
                "counted as leakage."
            )
    else:
        trace.append(
            trace_step(
                "evaluate_gold_set",
                status="warn",
                duration_ms=0.0,
                summary="Skipped by configuration",
            )
        )

    comparison: Dict[str, Any] | None = None
    compare_strategy = cfg["compare_strategy"]
    if compare_strategy != "none" and compare_strategy != cfg["strategy"]:
        compare_retriever = variants[compare_strategy]
        compare_started = time.perf_counter()
        compare_result = compare_retriever.search(
            cfg["query"], access=access, k=cfg["top_k"]
        )
        compare_query_ms = elapsed_ms(compare_started)
        comparison = {
            "strategy": compare_strategy,
            "backend": str(getattr(compare_retriever, "backend", compare_strategy)),
            "query_latency_ms": compare_query_ms,
            "hits": _serialize_hits(compare_result.hits),
            "hit_count": len(compare_result.hits),
            "denied_count": int(compare_result.denied_count),
            "gold": None,
            "metric_deltas": {},
        }
        if cfg["evaluate_gold"]:
            compare_gold_started = time.perf_counter()
            compare_gold_result = _run_gold(
                compare_retriever,
                gold,
                access,
                root=root,
            )
            comparison["gold_latency_ms"] = elapsed_ms(compare_gold_started)
            comparison["gold"] = {
                "available": True,
                "metrics": compare_gold_result["metrics"],
                "backend": compare_gold_result["backend"],
            }
            base_metrics = (gold_payload or {}).get("metrics") or {}
            for key, value in compare_gold_result["metrics"].items():
                if isinstance(value, (int, float)) and key in base_metrics:
                    comparison["metric_deltas"][key] = round4(
                        float(base_metrics[key]) - float(value)
                    )
        trace.append(
            trace_step(
                "compare_strategy",
                duration_ms=(
                    compare_query_ms + float(comparison.get("gold_latency_ms") or 0.0)
                ),
                summary=(
                    f"Compared {cfg['strategy']} against {compare_strategy}"
                    + (
                        f" (Recall@5 delta {comparison['metric_deltas'].get('recall_at_5', 0)})"
                        if comparison["metric_deltas"]
                        else ""
                    )
                ),
                evidence_kind="actual",
            )
        )

    metrics: Dict[str, Any] = {
        "hit_count": len(result.hits),
        "denied_count": int(result.denied_count),
        "candidate_count": int(result.candidate_count),
        "query_latency_ms": query_ms,
        "load_ms": load_ms,
        "latency_ms": elapsed_ms(total_started),
    }
    if gold_payload:
        metrics.update(gold_payload["metrics"])
    if comparison:
        metrics["compare_query_latency_ms"] = comparison["query_latency_ms"]
        if comparison.get("gold"):
            for key, value in comparison["gold"]["metrics"].items():
                if key in {
                    "recall_at_1",
                    "recall_at_3",
                    "recall_at_5",
                    "mrr",
                    "ndcg_at_5",
                    "context_precision",
                    "leakage_cases",
                }:
                    metrics[f"compare_{key}"] = value

    checks: List[Dict[str, Any]] = [
        {
            "name": "query_returned_hits",
            "passed": len(result.hits) > 0,
            "detail": f"{len(result.hits)} authorized hit(s) returned.",
        },
        {
            "name": "no_forbidden_document_leakage",
            "passed": (
                int(gold_payload["metrics"]["leakage_cases"]) == 0
                if gold_payload
                else True
            ),
            "detail": (
                f"{gold_payload['metrics']['leakage_cases']} leakage case(s)."
                if gold_payload
                else "Gold evaluation skipped."
            ),
        },
    ]
    if gold_payload:
        checks.extend(
            [
                {
                    "name": "gold_recall_at_5_at_least_0_5",
                    "passed": float(gold_payload["metrics"]["recall_at_5"]) >= 0.5,
                    "detail": f"Recall@5 = {gold_payload['metrics']['recall_at_5']}.",
                },
                {
                    "name": "gold_has_no_zero_hit_cases",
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
                    f"Recall@5 delta vs {compare_strategy}: {delta} "
                    "(positive favours the selected strategy)."
                ),
            }
        )
    evaluation = evaluation_result(
        checks,
        summary="Runs retrieval and measures local, deterministic metrics under the caller's access context.",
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
                f"Query latency {query_ms} ms over {len(hits)} corpus chunk(s); "
                f"authorization denied {result.denied_count} candidate(s)."
            ),
            source="experiments.m13.retrieval",
        ),
        evidence(
            "actual",
            "Offline deterministic dense/hash representations",
            (
                "Dense and hybrid variants use FakeEmbeddingProvider hash vectors; "
                "they exercise real retrieval code but do not measure semantic embedding quality."
            ),
            source="FakeEmbeddingProvider",
        ),
    ]
    if gold_payload:
        evidence_items.append(
            evidence(
                "actual",
                "Gold-set evaluation (provisional labels)",
                (
                    f"{gold_payload['metrics']['cases']} case(s), labels_reviewed="
                    f"{gold_payload['labels_reviewed']}, leakage={gold_payload['metrics']['leakage_cases']}."
                ),
                source="experiments.rag.gold",
            )
        )

    primary_key = "recall_at_5" if gold_payload else "hit_count"
    primary_value = metrics.get(primary_key, 0.0)
    primary_label = "Recall@5 (offline gold set)" if gold_payload else "Authorized hits"
    primary_unit = "" if gold_payload else "hits"

    result_payload = {
        "query": cfg["query"],
        "strategy": cfg["strategy"],
        "backend": str(result.backend or getattr(retriever, "backend", cfg["strategy"])),
        "top_k": cfg["top_k"],
        "chunk_strategy": cfg["chunk_strategy"],
        "hits": serialized_hits,
        "hit_count": len(serialized_hits),
        "denied_count": int(result.denied_count),
        "candidate_count": int(result.candidate_count),
        "query_latency_ms": query_ms,
        "corpus": {
            "chunk_count": len(hits),
            "document_count": len({hit.document_id for hit in hits}),
            "chunk_strategy": cfg["chunk_strategy"],
            "manifest": "corpus/manifest.yaml",
        },
        "available_strategies": list(STRATEGIES),
        "gold_evaluation": gold_payload,
        "comparison": comparison,
        "failures": failures,
        "label": "Actual local retrieval over caller-authorized corpus; dense vectors are offline hash embeddings.",
    }
    if gold_payload:
        result_payload["gold_evaluation"] = {
            key: value
            for key, value in gold_payload.items()
            if key != "cases_detail"
        }
        result_payload["gold_cases"] = gold_payload["cases_detail"]
    debug_info = {
        "warnings": warnings,
        "errors": [],
        "notes": list(LAB_META["notes"]),
        "details": {
            "access_scope": "caller_access_fingerprint",
            "denied_candidates": int(result.denied_count),
            "candidate_count": int(result.candidate_count),
            "failures_sample": failures,
        },
    }
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"{cfg['strategy']} returned {len(serialized_hits)} hit(s) in {query_ms} ms"
            + (
                f"; gold Recall@5 {gold_payload['metrics']['recall_at_5']}"
                if gold_payload
                else ""
            )
            + (
                f"; compared with {compare_strategy}"
                if comparison
                else ""
            )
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
