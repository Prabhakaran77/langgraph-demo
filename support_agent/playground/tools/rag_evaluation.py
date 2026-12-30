"""RAG Evaluation Playground: Recall@K, MRR, nDCG and gold-set benchmarks.

The module is completely independent from the chat/corpus stack. It runs the
existing BM25 retrieval implementation over an independent sample knowledge
base (or caller-owned Playground documents) and evaluates the returned document
ranking with the existing ``support_agent.platform.evaluation`` metric
functions. No scores are fabricated: every metric comes from the actual ranked
document ids.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from ...platform.evaluation import (
    RetrievalCase,
    dcg,
    evaluate_retrieval,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)
from ...rag.access import DocumentAccess, RetrievalAccess, ensure_retrieval_access
from ...rag.advanced import BM25Index
from ...rag.models import RetrievalHit
from ..common import (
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
from ..documents import chunks_for_documents
from ..errors import PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "rag-evaluation"

DEFAULT_QUERY = "What are the benefits of hybrid search?"
DEFAULT_EXPECTED_DOCUMENTS = [
    "Hybrid Search Overview",
    "BM25 and Dense Retrieval Comparison",
    "Reciprocal Rank Fusion Explained",
]
DEFAULT_TOP_K = 3
MAX_TOP_K = 10
STAGE_ORDER = [
    "user_query",
    "knowledge_base_retrieval",
    "ranked_documents",
    "gold_set_comparison",
    "metric_calculation",
    "evaluation_results",
]

SAMPLE_DOCUMENTS: Tuple[Dict[str, str], ...] = (
    {
        "id": "doc-hybrid-search-overview",
        "title": "Hybrid Search Overview",
        "filename": "hybrid-search-overview.md",
        "content": (
            "# Hybrid Search Overview\n\n"
            "Hybrid search combines sparse lexical retrieval (BM25) with dense "
            "vector retrieval. Benefits of hybrid search include higher recall on "
            "short or ambiguous queries, resilience when one retriever misses a "
            "document, and balanced precision by fusing the two candidate lists. "
            "Reciprocal Rank Fusion (RRF) is a common way to merge the rankings."
        ),
    },
    {
        "id": "doc-bm25-dense-comparison",
        "title": "BM25 and Dense Retrieval Comparison",
        "filename": "bm25-dense-comparison.md",
        "content": (
            "# BM25 and Dense Retrieval Comparison\n\n"
            "BM25 is a sparse lexical ranking function using term frequency, "
            "inverse document frequency, and document length normalization. Dense "
            "retrieval embeds queries and documents into vectors and ranks them by "
            "cosine similarity. BM25 handles exact terms, identifiers, and rare "
            "tokens well. Dense retrieval handles synonyms and paraphrases. Hybrid "
            "search combines both strengths, which is a key benefit."
        ),
    },
    {
        "id": "doc-rrf-explained",
        "title": "Reciprocal Rank Fusion Explained",
        "filename": "reciprocal-rank-fusion.md",
        "content": (
            "# Reciprocal Rank Fusion Explained\n\n"
            "Reciprocal Rank Fusion (RRF) merges multiple ranked lists without "
            "calibrating their scores. Each document receives sum(1 / (k + rank)) "
            "across the lists, commonly with k = 60. RRF is widely used to combine "
            "hybrid search results from BM25 and dense retrieval."
        ),
    },
    {
        "id": "doc-dense-retrieval",
        "title": "Dense Retrieval Basics",
        "filename": "dense-retrieval-basics.md",
        "content": (
            "# Dense Retrieval Basics\n\n"
            "Dense retrieval maps queries and passages into embeddings. Documents "
            "whose embeddings are close to the query embedding are retrieved using "
            "cosine similarity or dot product. Embeddings capture semantic meaning "
            "and synonyms, but exact identifiers can be harder to match."
        ),
    },
    {
        "id": "doc-evaluation-metrics",
        "title": "Retrieval Evaluation Metrics Guide",
        "filename": "retrieval-evaluation-metrics.md",
        "content": (
            "# Retrieval Evaluation Metrics Guide\n\n"
            "Recall@K measures the fraction of relevant documents found in the "
            "top K results. MRR (mean reciprocal rank) focuses on how high the "
            "first relevant document appears. nDCG (normalized discounted "
            "cumulative gain) rewards placing relevant documents near the top of "
            "the ranking. A gold set lists the expected relevant documents for "
            "each test query, and a retrieval benchmark averages these metrics "
            "across multiple test queries."
        ),
    },
)

SAMPLE_BENCHMARK_CASES: Tuple[Dict[str, Any], ...] = (
    {
        "query": "What are the benefits of hybrid search?",
        "expected_documents": list(DEFAULT_EXPECTED_DOCUMENTS),
    },
    {
        "query": "How does BM25 compare with dense retrieval?",
        "expected_documents": [
            "BM25 and Dense Retrieval Comparison",
            "Hybrid Search Overview",
        ],
    },
    {
        "query": "Explain reciprocal rank fusion",
        "expected_documents": ["Reciprocal Rank Fusion Explained"],
    },
    {
        "query": "How is retrieval quality evaluated?",
        "expected_documents": [
            "Retrieval Evaluation Metrics Guide",
            "Hybrid Search Overview",
        ],
    },
)

LAB_FIELDS = [
    field(
        "mode",
        "Evaluation mode",
        "select",
        "single",
        options=options(
            [
                ("single", "Single query evaluation"),
                ("benchmark", "Benchmark multiple queries"),
            ]
        ),
        help_text="Evaluate one query or a benchmark dataset of multiple test queries.",
    ),
    field(
        "query",
        "Query",
        "textarea",
        DEFAULT_QUERY,
        help_text="Question to retrieve for in single-query mode.",
    ),
    field(
        "expected_documents",
        "Expected relevant documents (Gold Set)",
        "textarea",
        "\n".join(DEFAULT_EXPECTED_DOCUMENTS),
        help_text="One expected document title per line or comma-separated.",
    ),
    field(
        "top_k",
        "Top-K results",
        "number",
        DEFAULT_TOP_K,
        minimum=1,
        maximum=MAX_TOP_K,
        step=1,
        help_text="Cutoff used for Recall@K and nDCG@K.",
    ),
    field(
        "document_ids",
        "Knowledge base documents",
        "documents",
        [],
        help_text="Optional uploaded documents. Empty uses the built-in sample knowledge base.",
    ),
    field(
        "expected_document_ids",
        "Expected document IDs (Gold Set)",
        "documents",
        [],
        help_text=(
            "Explicit Gold Set references by document id. Use this for uploaded "
            "documents instead of relying on typed names."
        ),
    ),
    field(
        "dataset_id",
        "Saved benchmark dataset",
        "dataset",
        "",
        help_text="Optional saved dataset for benchmark mode. Empty uses the built-in benchmark set.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="RAG Evaluation",
    tagline="Measure Recall@K, MRR, and nDCG on retrieval results",
    description=(
        "Run retrieval for a query and compare ranked results against expected "
        "relevant documents. Understand Recall@K, MRR, and nDCG with actual "
        "execution results, then evaluate multiple queries in benchmark mode."
    ),
    icon="check",
    objectives=[
        "Understand whether the relevant documents were retrieved.",
        "Measure Recall@K, MRR, and nDCG from actual ranked document ids.",
        "Compare retrieved documents against a Gold Set.",
        "Run the same evaluation across multiple queries in benchmark mode.",
    ],
    concepts=[
        {
            "title": "Recall@K",
            "body": (
                "Recall@K answers: how many of the relevant documents were retrieved "
                "within the top K results?"
            ),
        },
        {
            "title": "MRR",
            "body": (
                "Mean Reciprocal Rank answers: how high did the first relevant "
                "document appear in the ranked list?"
            ),
        },
        {
            "title": "nDCG",
            "body": (
                "Normalized discounted cumulative gain rewards relevant documents at "
                "higher ranks and normalizes by the ideal ranking."
            ),
        },
        {
            "title": "Gold-set benchmark",
            "body": (
                "A gold set lists the expected relevant documents for each test "
                "query. Benchmark mode averages the metrics across all queries."
            ),
        },
    ],
    evidence_guide=[
        "Actual: BM25 retrieval over the sample or caller-owned documents under the caller's access context.",
        "Actual: Recall@K, reciprocal rank (MRR), and nDCG@K computed with the existing platform.evaluation functions.",
        "Simulated: the built-in sample knowledge base and benchmark queries are clearly labelled synthetic examples.",
    ],
    capabilities=[
        "Interactive single-query evaluation pipeline",
        "Recall@K, MRR, nDCG@K with per-metric calculation details",
        "Gold-set comparison and missing relevant documents",
        "Multi-query benchmark mode with average metrics",
    ],
    notes=[
        "Metrics are computed from the actual ranked document ids returned by BM25 retrieval.",
        "The built-in sample knowledge base is synthetic and clearly labelled.",
        "The built-in sample knowledge base is independent from any chat agent or external corpus.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "single-hybrid",
            "label": "Hybrid search query",
            "description": "Evaluate the default hybrid-search question.",
            "config": {},
        },
        {
            "id": "benchmark",
            "label": "Benchmark mode",
            "description": "Evaluate multiple queries and average their metrics.",
            "config": {"mode": "benchmark"},
        },
    ],
)

_WORD_SPLIT = re.compile(r"[\n,;]+")


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "mode": as_choice(merged.get("mode"), "mode", ("single", "benchmark")),
        "query": as_str(merged.get("query"), "query", min_len=2, max_len=4000),
        "expected_documents": as_str(
            merged.get("expected_documents"),
            "expected_documents",
            min_len=0,
            max_len=4000,
        ),
        "expected_document_ids": as_document_ids(
            merged.get("expected_document_ids")
        ),
        "top_k": as_int(
            merged.get("top_k"), "top_k", minimum=1, maximum=MAX_TOP_K
        ),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "dataset_id": as_dataset_id(merged.get("dataset_id")),
    }


def _normalize_reference(value: Any) -> str:
    text = str(value or "").strip().replace("\\", "/")
    if "/" in text:
        text = text.rsplit("/", 1)[-1]
    return " ".join(text.split()).casefold()


def _reference_stem(value: Any) -> str:
    normalized = _normalize_reference(value)
    if "." in normalized:
        normalized = normalized.rsplit(".", 1)[0]
    return " ".join(
        normalized.replace("_", " ").replace("-", " ").split()
    )


def _parse_expected(text: Any) -> List[str]:
    labels: List[str] = []
    seen: set[str] = set()
    for part in _WORD_SPLIT.split(str(text or "")):
        cleaned = part.strip()
        normalized = _normalize_reference(cleaned)
        if cleaned and normalized not in seen:
            seen.add(normalized)
            labels.append(cleaned)
    return labels


def _match_reference_to_document(
    reference: str, catalog: Sequence[Mapping[str, Any]]
) -> Tuple[str, List[Mapping[str, Any]]]:
    lowered = _normalize_reference(reference)
    if not lowered:
        return "unmatched", []
    exact_id = [
        doc
        for doc in catalog
        if _normalize_reference(doc.get("id")) == lowered
    ]
    if exact_id:
        return "document_id", exact_id
    exact_filename = [
        doc
        for doc in catalog
        if _normalize_reference(doc.get("filename")) == lowered
    ]
    if exact_filename:
        return "filename", exact_filename
    exact_title = [
        doc
        for doc in catalog
        if _normalize_reference(doc.get("title")) == lowered
    ]
    if exact_title:
        return "title", exact_title
    stem = _reference_stem(reference)
    if stem:
        stem_matches = [
            doc
            for doc in catalog
            if _reference_stem(doc.get("filename")) == stem
            or _reference_stem(doc.get("title")) == stem
        ]
        if stem_matches:
            return "normalized_name", stem_matches
    return "unmatched", []


def _resolve_expected_references(
    expected_ids: Sequence[str],
    expected_labels: Sequence[str],
    catalog: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Resolve explicit Gold Set references without content-inferred relevance."""

    raw: List[Tuple[str, str]] = []
    for doc_id in expected_ids:
        raw.append(("document_id", str(doc_id)))
    seen_labels: set[str] = set()
    duplicate_labels: List[str] = []
    for label in expected_labels:
        normalized = _normalize_reference(label)
        if not normalized:
            continue
        if normalized in seen_labels:
            duplicate_labels.append(str(label))
            continue
        seen_labels.add(normalized)
        raw.append(("label", str(label)))

    rows: List[Dict[str, Any]] = []
    merged: List[Dict[str, Any]] = []
    by_document: Dict[str, Dict[str, Any]] = {}
    duplicates_merged = 0
    for kind, reference in raw:
        if kind == "document_id":
            matches = [
                doc
                for doc in catalog
                if str(doc.get("id") or "") == reference
            ]
            method = "document_id"
        else:
            method, matches = _match_reference_to_document(reference, catalog)
        if len(matches) > 1:
            row = {
                "label": reference,
                "input_kind": kind,
                "document_id": f"gold:{reference}",
                "title": reference,
                "filename": "",
                "matched_to_corpus": False,
                "ambiguous": True,
                "match_method": "ambiguous",
                "match_explanation": (
                    "Matches multiple documents in the selected knowledge base: "
                    + ", ".join(
                        f"{doc.get('title') or doc.get('id')} ({doc.get('id')})"
                        for doc in matches
                    )
                    + ". Use the upload checkbox or an exact filename/document id."
                ),
                "candidate_document_ids": [
                    str(doc.get("id") or "") for doc in matches
                ],
                "aliases": [reference],
            }
            rows.append(row)
            continue
        if len(matches) == 1:
            doc = matches[0]
            row = {
                "label": reference,
                "input_kind": kind,
                "document_id": str(doc.get("id") or ""),
                "title": str(doc.get("title") or reference),
                "filename": str(doc.get("filename") or ""),
                "matched_to_corpus": True,
                "ambiguous": False,
                "match_method": method,
                "match_explanation": (
                    f"Matched by exact {method.replace('_', ' ')}."
                    if method in {"document_id", "filename", "title"}
                    else "Matched by normalized filename/title after ignoring case, extension, spaces, underscores, and hyphens."
                ),
                "candidate_document_ids": [str(doc.get("id") or "")],
                "aliases": [reference],
            }
            if row["document_id"] in by_document:
                existing = by_document[row["document_id"]]
                existing.setdefault("aliases", []).append(reference)
                duplicates_merged += 1
            else:
                by_document[row["document_id"]] = row
                merged.append(row)
            continue
        rows.append(
            {
                "label": reference,
                "input_kind": kind,
                "document_id": f"gold:{reference}",
                "title": reference,
                "filename": "",
                "matched_to_corpus": False,
                "ambiguous": False,
                "match_method": "unmatched",
                "match_explanation": (
                    "No document in the selected knowledge base matches this "
                    "reference by document id, filename, title, or normalized "
                    "filename/title."
                ),
                "candidate_document_ids": [],
                "aliases": [reference],
            }
        )
    all_rows = merged + rows
    return {
        "rows": all_rows,
        "matched_count": len(merged),
        "unmatched_count": sum(
            1
            for row in all_rows
            if not row["matched_to_corpus"] and not row["ambiguous"]
        ),
        "ambiguous_count": sum(1 for row in all_rows if row["ambiguous"]),
        "duplicate_labels_ignored": duplicate_labels,
        "duplicate_matches_merged": duplicates_merged,
        "note": (
            "Gold Set relevance is explicit: a retrieved document is relevant only "
            "when its document id matches a Gold Set reference (by document id, "
            "filename, title, or normalized filename/title). Text similarity is never "
            "used to infer relevance."
        ),
    }


def _sample_corpus(access: RetrievalAccess) -> Tuple[List[Dict[str, Any]], List[RetrievalHit]]:
    document_access = DocumentAccess(
        tenant_id=access.tenant_id, acl_tags=tuple(access.acl_tags)
    )
    catalog: List[Dict[str, Any]] = []
    hits: List[RetrievalHit] = []
    for index, item in enumerate(SAMPLE_DOCUMENTS, start=1):
        catalog.append(
            {
                "id": item["id"],
                "title": item["title"],
                "filename": item["filename"],
                "synthetic": True,
            }
        )
        hits.append(
            RetrievalHit(
                chunk_id=f"{item['id']}#chunk-1",
                document_id=item["id"],
                title=item["title"],
                version="1",
                content=item["content"],
                document_access=document_access,
                section="Document",
                score=None,
                rank=index,
                metadata={
                    "source": item["title"],
                    "filename": item["filename"],
                },
                backend="sample-corpus",
            )
        )
    return catalog, hits


def _user_document_corpus(
    access: RetrievalAccess, documents: Any, document_ids: Sequence[str]
) -> Tuple[List[Dict[str, Any]], List[RetrievalHit]]:
    documents = ensure_document_service(documents)
    context = documents.resolve_context(
        access,
        document_ids=document_ids,
        include_samples_when_empty=False,
    )
    catalog = [
        {
            "id": doc["id"],
            "title": doc["title"] or doc["filename"] or "Unnamed document",
            "filename": doc["filename"] or "",
            "synthetic": bool(doc.get("synthetic")),
        }
        for doc in context["documents"]
    ]
    chunks = chunks_for_documents(
        context["documents"],
        strategy="recursive",
        chunk_size=360,
        chunk_overlap=40,
        preferred=context["chunks"],
    )
    titles = {item["id"]: item["title"] for item in catalog}
    document_access = DocumentAccess(
        tenant_id=access.tenant_id, acl_tags=tuple(access.acl_tags)
    )
    hits: List[RetrievalHit] = []
    for index, chunk in enumerate(chunks, start=1):
        document_id = str(chunk.get("document_id") or "document")
        hits.append(
            RetrievalHit(
                chunk_id=str(chunk.get("chunk_id") or f"chunk-{index}"),
                document_id=document_id,
                title=str(titles.get(document_id) or "Unnamed document"),
                version="1",
                content=str(chunk.get("content") or ""),
                document_access=document_access,
                page=chunk.get("page"),
                section=str(chunk.get("section") or ""),
                metadata={
                    "source": str(
                        chunk.get("document_filename")
                        or titles.get(document_id)
                        or ""
                    ),
                    "filename": str(chunk.get("document_filename") or ""),
                },
                backend="user-documents",
            )
        )
    return catalog, hits


def _resolve_corpus(
    access: RetrievalAccess, cfg: Mapping[str, Any], documents: Any
) -> Dict[str, Any]:
    if cfg["document_ids"]:
        catalog, hits = _user_document_corpus(
            access, documents, cfg["document_ids"]
        )
        source = "user_documents"
    else:
        catalog, hits = _sample_corpus(access)
        source = "builtin_sample"
    if not catalog or not hits:
        raise PlaygroundValidationError(
            "No knowledge base documents are available for evaluation."
        )
    return {
        "source": source,
        "synthetic": source == "builtin_sample",
        "documents": catalog,
        "document_ids": [item["id"] for item in catalog],
        "hits": hits,
    }


def _retrieve_documents(
    query: str,
    corpus_hits: Sequence[RetrievalHit],
    *,
    access: RetrievalAccess,
    top_k: int,
) -> List[RetrievalHit]:
    """Retrieve top documents while preserving the existing BM25 ranking."""

    candidate_k = max(top_k, min(20, top_k * 4))
    index = BM25Index(corpus_hits)
    raw = index.search(query, access=access, k=candidate_k)
    selected: List[RetrievalHit] = []
    seen_documents: set[str] = set()
    for hit in raw:
        if hit.document_id in seen_documents:
            continue
        seen_documents.add(hit.document_id)
        selected.append(hit)
        if len(selected) >= top_k:
            break
    return selected


def _retrieved_payload(
    hits: Sequence[RetrievalHit], expected_rows: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    relevant_ids = {str(row["document_id"]) for row in expected_rows}
    labels_by_id: Dict[str, List[str]] = {}
    for row in expected_rows:
        doc_id = str(row["document_id"])
        labels = [
            str(item)
            for item in (row.get("aliases") or [row.get("label") or ""])
            if str(item)
        ]
        labels_by_id.setdefault(doc_id, []).extend(labels)
    no_gold = not expected_rows
    payload: List[Dict[str, Any]] = []
    for rank, hit in enumerate(hits, start=1):
        document_id = str(hit.document_id or "")
        is_relevant = document_id in relevant_ids
        labels = list(dict.fromkeys(labels_by_id.get(document_id, [])))
        if is_relevant:
            reason = "Listed in the Gold Set" + (
                f" as: {', '.join(labels)}." if labels else "."
            )
        elif no_gold:
            reason = "No Gold Set documents were provided."
        else:
            reason = "Not listed in the Gold Set."
        payload.append(
            {
                "rank": rank,
                "chunk_id": hit.chunk_id,
                "document_id": document_id,
                "title": hit.title,
                "filename": str((hit.metadata or {}).get("filename") or ""),
                "section": hit.section or "",
                "page": hit.page,
                "score": round4(hit.score) if hit.score is not None else None,
                "snippet": " ".join(str(hit.content or "").split())[:260],
                "relevant": is_relevant,
                "relevance_reason": reason,
                "gold_set_labels": labels,
                "match_level": "document",
                "backend": hit.backend,
            }
        )
    return payload


def _evaluate_case(
    *,
    query: str,
    expected_rows: Sequence[Mapping[str, Any]],
    retrieved_hits: Sequence[RetrievalHit],
    top_k: int,
) -> Dict[str, Any]:
    relevant_ids = [str(row["document_id"]) for row in expected_rows]
    retrieved_payload = _retrieved_payload(retrieved_hits, expected_rows)
    retrieved_ids = [str(item["document_id"]) for item in retrieved_payload]

    evaluation = evaluate_retrieval(
        [
            RetrievalCase(
                query=query,
                relevant_ids=tuple(relevant_ids),
                retrieved_ids=tuple(retrieved_ids),
            )
        ],
        k=top_k,
    )
    per_case = evaluation["per_case"][0]
    metrics = {
        "recall_at_k": per_case["recall"],
        "mrr": per_case["mrr"],
        "ndcg_at_k": per_case["ndcg"],
        "precision_at_k": per_case["precision"],
        "k": top_k,
    }

    relevant_set = set(relevant_ids)
    top_retrieved = retrieved_ids[:top_k]
    matched_ids = [item for item in relevant_ids if item in set(top_retrieved)]
    recall_value = recall_at_k(relevant_ids, retrieved_ids, top_k)
    first_relevant_rank = next(
        (
            position
            for position, item in enumerate(retrieved_ids, start=1)
            if item in relevant_set
        ),
        None,
    )
    mrr_value = reciprocal_rank(relevant_ids, retrieved_ids)
    gains = [
        1.0 if item in relevant_set else 0.0 for item in retrieved_ids[:top_k]
    ]
    dcg_value = round4(dcg(gains))
    ideal_gains = [1.0] * min(len(relevant_ids), top_k)
    idcg_value = round4(dcg(ideal_gains))
    ndcg_value = ndcg_at_k(relevant_ids, retrieved_ids, top_k)

    rank_by_id = {
        doc_id: rank for rank, doc_id in enumerate(retrieved_ids, start=1)
    }
    gold_rows: List[Dict[str, Any]] = []
    for row in expected_rows:
        doc_id = str(row["document_id"])
        rank = rank_by_id.get(doc_id)
        if not row.get("matched_to_corpus"):
            ambiguous = bool(row.get("ambiguous"))
            status = "ambiguous" if ambiguous else "unmatched"
            status_label = (
                "Ambiguous Gold Set reference"
                if ambiguous
                else "Unmatched Gold Set reference"
            )
            missing_reason = str(row.get("match_explanation") or "")
            found = False
        elif rank is not None:
            status = "found"
            status_label = f"Found at rank #{rank}"
            missing_reason = ""
            found = True
        else:
            status = "not_retrieved"
            status_label = "Not retrieved in Top-K"
            missing_reason = (
                f"“{row.get('title') or doc_id}” exists in the selected knowledge "
                f"base but is not in the top {top_k} retrieved results."
            )
            found = False
        gold_rows.append(
            {
                **dict(row),
                "found": found,
                "retrieved_rank": rank,
                "status": status,
                "status_label": status_label,
                "missing_reason": missing_reason,
            }
        )
    found_rows = [row for row in gold_rows if row["status"] == "found"]
    missing_rows = [row for row in gold_rows if row["status"] == "not_retrieved"]
    unmatched_rows = [
        row for row in gold_rows if row["status"] in {"unmatched", "ambiguous"}
    ]
    unmatched_count = len(unmatched_rows)
    ambiguous_count = sum(
        1 for row in unmatched_rows if row["status"] == "ambiguous"
    )
    aspect = {
        "note": (
            "Relevance is document-level and comes only from explicit Gold Set "
            "references. Retrieval selects at most the best-ranked chunk per document "
            "id, and every retrieved document's relevant flag uses the same "
            "resolved Gold Set ids as the metrics."
        ),
        "document_level": True,
        "chunk_level_retrieval": True,
    }

    calculations = {
        "recall_at_k": {
            "formula": "|relevant ∩ retrieved@K| / |relevant|",
            "k": top_k,
            "relevant_document_ids": relevant_ids,
            "retrieved_top_k_ids": top_retrieved,
            "matched_relevant_ids": matched_ids,
            "numerator": len(matched_ids),
            "denominator": len(relevant_ids),
            "value": recall_value,
            "substitution": (
                f"{len(matched_ids)} / {len(relevant_ids)} = {recall_value}"
                if relevant_ids
                else "No expected relevant documents → 0.0"
            ),
        },
        "mrr": {
            "formula": "1 / rank of first relevant document",
            "first_relevant_rank": first_relevant_rank,
            "substitution": (
                f"1 / {first_relevant_rank} = {mrr_value}"
                if first_relevant_rank
                else "No relevant document was retrieved → 0.0"
            ),
            "value": mrr_value,
        },
        "ndcg_at_k": {
            "formula": "DCG@K / IDCG@K, DCG = Σ (2^rel - 1) / log2(rank + 1)",
            "k": top_k,
            "gains_in_retrieved_order": gains,
            "dcg": dcg_value,
            "ideal_gains": ideal_gains,
            "idcg": idcg_value,
            "substitution": (
                f"{dcg_value} / {idcg_value} = {ndcg_value}"
                if idcg_value > 0
                else "No expected relevant documents → 0.0"
            ),
            "value": ndcg_value,
        },
        "precision_at_k": {
            "formula": "|relevant ∩ retrieved@K| / |retrieved@K|",
            "value": per_case["precision"],
        },
    }

    if not relevant_ids:
        summaries = {
            "recall_at_k": "No Gold Set documents were provided, so Recall@K is 0.",
            "mrr": "No Gold Set documents were provided, so MRR is 0.",
            "ndcg_at_k": "No Gold Set documents were provided, so nDCG@K is 0.",
        }
    else:
        recall_summary = (
            f"Found {len(matched_ids)} of {len(relevant_ids)} expected relevant "
            f"document(s) in the top {top_k}."
        )
        if unmatched_count:
            recall_summary += (
                f" {unmatched_count} Gold Set reference(s) did not match any "
                "document in the selected knowledge base."
            )
        summaries = {
            "recall_at_k": recall_summary,
            "mrr": (
                f"The first relevant document appeared at rank {first_relevant_rank}."
                if first_relevant_rank
                else "No relevant document appeared in the retrieved results."
            ),
            "ndcg_at_k": (
                f"Ranking quality is {ndcg_value}: relevant documents placed higher "
                "produce a score closer to 1.0."
            ),
        }

    all_zero = (
        recall_value == 0.0 and mrr_value == 0.0 and ndcg_value == 0.0
    )
    zero_score_explanation = ""
    if all_zero:
        if not expected_rows:
            zero_score_explanation = (
                "No Gold Set documents were provided. Metrics need at least one "
                "explicit expected relevant document."
            )
        elif not retrieved_payload:
            zero_score_explanation = (
                "Retrieval returned no documents for this query, so no relevant "
                "document could be found."
            )
        elif ambiguous_count:
            zero_score_explanation = (
                f"{ambiguous_count} Gold Set reference(s) match multiple documents "
                "in the selected knowledge base. Select a specific uploaded document "
                "or use its exact filename/document id."
            )
        elif unmatched_count == len(expected_rows):
            zero_score_explanation = (
                f"None of the {unmatched_count} Gold Set reference(s) match the "
                "selected knowledge base. Select expected documents from the uploaded "
                "documents or use exact filenames/titles."
            )
        elif unmatched_count:
            zero_score_explanation = (
                f"{unmatched_count} Gold Set reference(s) do not match the selected "
                f"knowledge base, and the remaining expected documents were not "
                f"retrieved in the top {top_k}."
            )
        else:
            zero_score_explanation = (
                f"None of the expected relevant documents appeared in the top "
                f"{top_k} retrieved results."
            )

    return {
        "query": query,
        "top_k": top_k,
        "expected_documents": [dict(row) for row in expected_rows],
        "expected_document_ids": relevant_ids,
        "retrieved": retrieved_payload,
        "retrieved_ids": retrieved_ids,
        "retrieved_count": len(retrieved_payload),
        "gold_set": {
            "rows": gold_rows,
            "found_count": len(found_rows),
            "missing_count": len(missing_rows),
            "unmatched_count": unmatched_count,
            "ambiguous_count": ambiguous_count,
            "found": [dict(row) for row in found_rows],
            "missing": [dict(row) for row in missing_rows],
            "unmatched": [dict(row) for row in unmatched_rows],
            "expected_count": len(gold_rows),
            "note": aspect["note"],
        },
        "relevance_method": aspect,
        "zero_score_explanation": zero_score_explanation,
        "metrics": metrics,
        "summaries": summaries,
        "calculations": calculations,
        "case_report": {
            "cases": evaluation["cases"],
            "k": evaluation["k"],
            "metrics": evaluation["metrics"],
            "per_case": evaluation["per_case"],
        },
    }


def _stage(
    stage_id: str,
    name: str,
    purpose: str,
    *,
    status: str,
    duration_ms: float,
    input_data: Any,
    processing: Any,
    output: Any,
) -> Dict[str, Any]:
    return {
        "id": stage_id,
        "name": name,
        "purpose": purpose,
        "status": status,
        "duration_ms": round4(duration_ms),
        "input": input_data,
        "processing": processing,
        "output": output,
    }


def _load_benchmark_cases(
    cfg: Mapping[str, Any], documents: Any, access: RetrievalAccess
) -> Tuple[str, List[Dict[str, Any]]]:
    if cfg["dataset_id"]:
        documents = ensure_document_service(documents)
        dataset = documents.store.get_dataset(access, str(cfg["dataset_id"]))
        if dataset is None:
            raise PlaygroundValidationError("Selected benchmark dataset was not found.")
        cases: List[Dict[str, Any]] = []
        for item in dataset.get("items") or []:
            query = str(item.get("input") or item.get("question") or "").strip()
            if not query:
                continue
            metadata = item.get("metadata") if isinstance(item.get("metadata"), Mapping) else {}
            expected: List[str] = []
            if metadata.get("document_id"):
                expected.append(str(metadata["document_id"]))
            expected.extend(_parse_expected(item.get("expected") or ""))
            if metadata.get("expected_terms") and not expected:
                expected.extend(
                    str(term) for term in metadata.get("expected_terms") or []
                )
            cases.append({"query": query, "expected_documents": expected})
        if not cases:
            raise PlaygroundValidationError(
                "The selected benchmark dataset contains no usable cases."
            )
        return "saved_dataset", cases
    return (
        "builtin_benchmark_dataset",
        [dict(item) for item in SAMPLE_BENCHMARK_CASES],
    )


def run(
    config: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del platform, project_root
    access = ensure_retrieval_access(access)
    cfg = normalize_config(config)
    top_k = int(cfg["top_k"])
    mode = cfg["mode"]
    started = time.perf_counter()
    warnings: List[str] = []
    trace: List[Dict[str, Any]] = []
    stages: List[Dict[str, Any]] = []

    # 1. User Query --------------------------------------------------------
    user_started = time.perf_counter()
    corpus = _resolve_corpus(access, cfg, documents)
    if corpus["synthetic"]:
        warnings.append(
            "No knowledge base documents were selected; using the clearly "
            "labelled built-in sample knowledge base."
        )
    if mode == "benchmark":
        dataset_source, benchmark_cases = _load_benchmark_cases(
            cfg, documents, access
        )
        user_output = {
            "mode": "benchmark",
            "query_count": len(benchmark_cases),
            "dataset_source": dataset_source,
            "top_k": top_k,
        }
        user_summary = (
            f"Benchmark mode with {len(benchmark_cases)} test query/queries."
        )
    else:
        expected_labels = _parse_expected(cfg["expected_documents"])
        user_output = {
            "mode": "single",
            "query": cfg["query"],
            "expected_documents": expected_labels,
            "expected_document_ids": list(cfg["expected_document_ids"]),
            "top_k": top_k,
        }
        user_summary = f"Query received: “{cfg['query']}”"
    user_ms = elapsed_ms(user_started)
    stages.append(
        _stage(
            "user_query",
            "User Query",
            "Capture the query (or benchmark cases) and the Gold Set to evaluate against.",
            status="completed",
            duration_ms=user_ms,
            input_data={
                "mode": mode,
                "query": cfg["query"],
                "top_k": top_k,
                "document_ids": list(cfg["document_ids"]),
                "dataset_id": cfg["dataset_id"],
            },
            processing={
                "operation": "Validated configuration and resolved the independent sample or caller-owned knowledge base.",
                "corpus_source": corpus["source"],
            },
            output={**user_output, "knowledge_base_source": corpus["source"]},
        )
    )
    trace.append(
        trace_step(
            "user_query",
            duration_ms=user_ms,
            summary=user_summary,
            input_summary={"mode": mode, "top_k": top_k},
            output_summary={"knowledge_base_source": corpus["source"]},
            evidence_kind="actual",
        )
    )

    # 2. Knowledge Base Retrieval ----------------------------------------
    retrieval_started = time.perf_counter()
    case_results: List[Dict[str, Any]] = []
    retrieval_summaries: List[Dict[str, Any]] = []
    if mode == "benchmark":
        for case in benchmark_cases:
            query = str(case["query"])
            expected_labels = list(case.get("expected_documents") or [])
            expected_resolution = _resolve_expected_references(
                [], expected_labels, corpus["documents"]
            )
            expected_rows = list(expected_resolution["rows"])
            hits = _retrieve_documents(
                query, corpus["hits"], access=access, top_k=top_k
            )
            case_results.append(
                {
                    "query": query,
                    "expected_rows": expected_rows,
                    "expected_resolution": expected_resolution,
                    "hits": hits,
                }
            )
            retrieval_summaries.append(
                {
                    "query": query,
                    "retrieved_count": len(hits),
                    "retrieved_titles": [hit.title for hit in hits],
                }
            )
    else:
        expected_resolution = _resolve_expected_references(
            cfg["expected_document_ids"], expected_labels, corpus["documents"]
        )
        expected_rows = list(expected_resolution["rows"])
        hits = _retrieve_documents(
            cfg["query"], corpus["hits"], access=access, top_k=top_k
        )
        case_results.append(
            {
                "query": cfg["query"],
                "expected_rows": expected_rows,
                "expected_resolution": expected_resolution,
                "hits": hits,
            }
        )
        retrieval_summaries.append(
            {
                "query": cfg["query"],
                "retrieved_count": len(hits),
                "retrieved_titles": [hit.title for hit in hits],
            }
        )
    retrieval_ms = elapsed_ms(retrieval_started)
    stages.append(
        _stage(
            "knowledge_base_retrieval",
            "Knowledge Base Retrieval",
            "Run the existing BM25 retrieval implementation for each query over authorized documents.",
            status="completed",
            duration_ms=retrieval_ms,
            input_data={
                "queries": [case["query"] for case in case_results],
                "top_k": top_k,
            },
            processing={
                "operation": "support_agent.rag.advanced.BM25Index.search()",
                "knowledge_base_source": corpus["source"],
                "authorization": "Hits are filtered by the caller's RetrievalAccess inside BM25Index.search().",
                "corpus_documents": len(corpus["documents"]),
                "corpus_chunks": len(corpus["hits"]),
            },
            output={
                "per_query": retrieval_summaries,
                "total_retrieved": sum(
                    item["retrieved_count"] for item in retrieval_summaries
                ),
            },
        )
    )
    trace.append(
        trace_step(
            "knowledge_base_retrieval",
            duration_ms=retrieval_ms,
            summary=(
                f"BM25 retrieval executed for {len(case_results)} query/queries over "
                f"{len(corpus['documents'])} document(s)."
            ),
            evidence_kind="actual",
        )
    )

    # 3. Ranked Documents -------------------------------------------------
    ranked_started = time.perf_counter()
    ranked_cases: List[Dict[str, Any]] = []
    for case in case_results:
        ranked_payload = _retrieved_payload(case["hits"], case["expected_rows"])
        ranked_cases.append(
            {
                "query": case["query"],
                "retrieved": ranked_payload,
                "retrieved_count": len(ranked_payload),
            }
        )
    ranked_ms = elapsed_ms(ranked_started)
    stages.append(
        _stage(
            "ranked_documents",
            "Ranked Documents",
            "Present the retrieved documents in the exact order returned by retrieval.",
            status="completed",
            duration_ms=ranked_ms,
            input_data={"cases": len(case_results)},
            processing={
                "operation": "Preserve retrieval rank, score, title, filename, and snippet.",
                "deduplication": "At most one best-ranked chunk per document id.",
            },
            output={"cases": ranked_cases},
        )
    )
    trace.append(
        trace_step(
            "ranked_documents",
            duration_ms=ranked_ms,
            summary=f"Prepared ranked document lists for {len(ranked_cases)} query/queries.",
            evidence_kind="actual",
        )
    )

    # 4. Gold Set Comparison ---------------------------------------------
    gold_started = time.perf_counter()
    gold_outputs: List[Dict[str, Any]] = []
    for index, case in enumerate(case_results):
        retrieved_docs = _retrieved_payload(case["hits"], case["expected_rows"])
        retrieved_ids = [str(item["document_id"]) for item in retrieved_docs]
        rank_by_id = {doc_id: rank for rank, doc_id in enumerate(retrieved_ids, start=1)}
        rows = []
        for row in case["expected_rows"]:
            doc_id = str(row["document_id"])
            rank = rank_by_id.get(doc_id)
            if not row.get("matched_to_corpus"):
                status = "ambiguous" if row.get("ambiguous") else "unmatched"
                status_label = (
                    "Ambiguous Gold Set reference"
                    if row.get("ambiguous")
                    else "Unmatched Gold Set reference"
                )
            elif rank is not None:
                status = "found"
                status_label = f"Found at rank #{rank}"
            else:
                status = "not_retrieved"
                status_label = "Not retrieved in Top-K"
            rows.append(
                {
                    **dict(row),
                    "found": status == "found",
                    "retrieved_rank": rank,
                    "status": status,
                    "status_label": status_label,
                }
            )
        gold_outputs.append(
            {
                "query": case["query"],
                "expected_count": len(rows),
                "found_count": sum(1 for row in rows if row["status"] == "found"),
                "missing_count": sum(1 for row in rows if row["status"] == "not_retrieved"),
                "unmatched_count": sum(
                    1 for row in rows if row["status"] in {"unmatched", "ambiguous"}
                ),
                "rows": rows,
                "resolution": case.get("expected_resolution") or {},
            }
        )
    gold_ms = elapsed_ms(gold_started)
    stages.append(
        _stage(
            "gold_set_comparison",
            "Gold Set Comparison",
            "Match retrieved documents against the expected relevant documents (Gold Set).",
            status="completed",
            duration_ms=gold_ms,
            input_data={"cases": len(case_results)},
            processing={
                "operation": "Compare expected document titles/ids with ranked retrieved document ids.",
                "gold_set_source": (
                    "dataset"
                    if mode == "benchmark" and cfg["dataset_id"]
                    else "builtin_benchmark_dataset"
                    if mode == "benchmark"
                    else "query_expected_documents"
                ),
            },
            output={"cases": gold_outputs},
        )
    )
    trace.append(
        trace_step(
            "gold_set_comparison",
            duration_ms=gold_ms,
            summary=(
                f"Compared {sum(item['expected_count'] for item in gold_outputs)} "
                "expected document reference(s) against retrieved rankings."
            ),
            evidence_kind="actual",
        )
    )

    # 5. Metric Calculation ----------------------------------------------
    metrics_started = time.perf_counter()
    evaluated_cases: List[Dict[str, Any]] = []
    for case in case_results:
        evaluated_cases.append(
            _evaluate_case(
                query=case["query"],
                expected_rows=case["expected_rows"],
                retrieved_hits=case["hits"],
                top_k=top_k,
            )
        )
    aggregate_metrics: Dict[str, Any] = {}
    if evaluated_cases:
        aggregate_metrics = {
            "average_recall_at_k": round4(
                sum(item["metrics"]["recall_at_k"] for item in evaluated_cases)
                / len(evaluated_cases)
            ),
            "average_mrr": round4(
                sum(item["metrics"]["mrr"] for item in evaluated_cases)
                / len(evaluated_cases)
            ),
            "average_ndcg_at_k": round4(
                sum(item["metrics"]["ndcg_at_k"] for item in evaluated_cases)
                / len(evaluated_cases)
            ),
            "average_precision_at_k": round4(
                sum(item["metrics"]["precision_at_k"] for item in evaluated_cases)
                / len(evaluated_cases)
            ),
        }
    metrics_ms = elapsed_ms(metrics_started)
    stages.append(
        _stage(
            "metric_calculation",
            "Metric Calculation",
            "Calculate Recall@K, MRR, and nDCG@K from the actual retrieved ranking and Gold Set.",
            status="completed",
            duration_ms=metrics_ms,
            input_data={"cases": len(evaluated_cases), "k": top_k},
            processing={
                "operation": "support_agent.platform.evaluation metrics: recall_at_k, reciprocal_rank, ndcg_at_k.",
                "formulas": {
                    "recall_at_k": "|relevant ∩ retrieved@K| / |relevant|",
                    "mrr": "1 / rank of first relevant document",
                    "ndcg_at_k": "DCG@K / IDCG@K, DCG = Σ (2^rel - 1) / log2(rank + 1)",
                },
            },
            output={
                "aggregate": aggregate_metrics,
                "per_query_metrics": [
                    {
                        "query": item["query"],
                        "metrics": item["metrics"],
                    }
                    for item in evaluated_cases
                ],
            },
        )
    )
    trace.append(
        trace_step(
            "metric_calculation",
            duration_ms=metrics_ms,
            summary=(
                "Calculated Recall@K, MRR, and nDCG@K for "
                f"{len(evaluated_cases)} query/queries at K={top_k}."
            ),
            evidence_kind="actual",
        )
    )

    # 6. Evaluation Results ----------------------------------------------
    results_started = time.perf_counter()
    single = evaluated_cases[0] if mode == "single" and evaluated_cases else None
    benchmark = None
    if mode == "benchmark":
        benchmark = {
            "mode": "benchmark",
            "test_query_count": len(evaluated_cases),
            "successful_evaluations": len(evaluated_cases),
            "queries_with_relevant_hits": sum(
                1
                for item in evaluated_cases
                if item["gold_set"]["found_count"] > 0
            ),
            "k": top_k,
            "dataset_source": dataset_source,
            "average_metrics": aggregate_metrics,
            "cases": evaluated_cases,
            "comparison_note": (
                "The playground supports comparing this run with the previous "
                "benchmark run in the same browser session."
            ),
        }
    evaluation_ms = elapsed_ms(results_started)
    stages.append(
        _stage(
            "evaluation_results",
            "Evaluation Results",
            "Present the metric values, ranking, and Gold Set outcome.",
            status="completed",
            duration_ms=evaluation_ms,
            input_data={
                "mode": mode,
                "evaluated_cases": len(evaluated_cases),
            },
            processing={
                "operation": "Assemble single-query or benchmark result cards.",
                "answer_generated": False,
            },
            output={
                "metrics": (
                    single["metrics"]
                    if single is not None
                    else aggregate_metrics
                ),
                "cases_evaluated": len(evaluated_cases),
            },
        )
    )
    trace.append(
        trace_step(
            "evaluation_results",
            duration_ms=evaluation_ms,
            summary=(
                f"Prepared {mode} evaluation results for "
                f"{len(evaluated_cases)} query/queries."
            ),
            evidence_kind="actual",
        )
    )

    checks = [
        {
            "name": "retrieval_executed",
            "passed": all(
                item["retrieved_count"] >= 0 for item in retrieval_summaries
            ),
            "detail": f"Retrieval ran for {len(retrieval_summaries)} query/queries.",
        },
        {
            "name": "metrics_calculated",
            "passed": bool(evaluated_cases),
            "detail": f"{len(evaluated_cases)} case(s) evaluated.",
        },
        {
            "name": "gold_set_compared",
            "passed": all(
                item["gold_set"]["expected_count"] >= 0
                for item in evaluated_cases
            ),
            "detail": "Expected relevant documents were compared for every case.",
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"Evaluated {len(evaluated_cases)} query/queries at K={top_k} with "
            f"Recall@K={aggregate_metrics.get('average_recall_at_k', 0.0)}, "
            f"MRR={aggregate_metrics.get('average_mrr', 0.0)}, "
            f"nDCG@K={aggregate_metrics.get('average_ndcg_at_k', 0.0)}."
        ),
    )

    metrics: Dict[str, Any] = {
        "mode": mode,
        "top_k": top_k,
        "corpus_documents": len(corpus["documents"]),
        "corpus_chunks": len(corpus["hits"]),
        "cases": len(evaluated_cases),
        "latency_ms": elapsed_ms(started),
    }
    if single is not None:
        metrics.update(
            {
                "recall_at_k": single["metrics"]["recall_at_k"],
                "mrr": single["metrics"]["mrr"],
                "ndcg_at_k": single["metrics"]["ndcg_at_k"],
                "precision_at_k": single["metrics"]["precision_at_k"],
                "retrieved_count": single["retrieved_count"],
                "relevant_found": single["gold_set"]["found_count"],
                "relevant_expected": single["gold_set"]["expected_count"],
            }
        )
        primary_key = "recall_at_k"
        primary_label = "Recall@K"
        primary_value = single["metrics"]["recall_at_k"]
    else:
        metrics.update(
            {
                "benchmark_queries": len(evaluated_cases),
                "benchmark_successful": len(evaluated_cases),
                "average_recall_at_k": aggregate_metrics.get(
                    "average_recall_at_k", 0.0
                ),
                "average_mrr": aggregate_metrics.get("average_mrr", 0.0),
                "average_ndcg_at_k": aggregate_metrics.get(
                    "average_ndcg_at_k", 0.0
                ),
            }
        )
        primary_key = "average_recall_at_k"
        primary_label = "Average Recall@K"
        primary_value = aggregate_metrics.get("average_recall_at_k", 0.0)

    result_payload = {
        "mode": mode,
        "query": cfg["query"],
        "top_k": top_k,
        "knowledge_base": {
            "source": corpus["source"],
            "synthetic": corpus["synthetic"],
            "document_count": len(corpus["documents"]),
            "documents": corpus["documents"],
        },
        "single": single,
        "benchmark": benchmark,
        "pipeline": {
            "stage_order": STAGE_ORDER,
            "stages": stages,
        },
        "label": (
            "Actual BM25 retrieval over the independent sample or caller-owned "
            "documents; metrics computed with support_agent.platform.evaluation."
        ),
    }
    evidence_items = [
        evidence(
            "actual",
            "BM25 retrieval over knowledge base",
            (
                f"{len(corpus['documents'])} document(s) available; "
                f"{sum(item['retrieved_count'] for item in retrieval_summaries)} "
                "ranked document result(s) retrieved across cases."
            ),
            source="support_agent.rag.advanced.BM25Index",
        ),
        evidence(
            "actual",
            "Recall@K, MRR, and nDCG@K calculation",
            (
                f"{len(evaluated_cases)} case(s) evaluated at K={top_k}; "
                f"average Recall@K={aggregate_metrics.get('average_recall_at_k', 0.0)}, "
                f"MRR={aggregate_metrics.get('average_mrr', 0.0)}, "
                f"nDCG@K={aggregate_metrics.get('average_ndcg_at_k', 0.0)}."
            ),
            source="support_agent.platform.evaluation",
        ),
    ]
    if corpus["synthetic"]:
        evidence_items.append(
            evidence(
                "simulated",
                "Built-in sample knowledge base and benchmark dataset",
                (
                    "No uploaded knowledge base documents were selected; the "
                    "clearly labelled synthetic sample documents were used."
                ),
                source="support_agent.playground.tools.rag_evaluation",
            )
        )
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"{mode} retrieval evaluation: {len(evaluated_cases)} query/queries, "
            f"K={top_k}, average Recall@K={aggregate_metrics.get('average_recall_at_k', 0.0)}, "
            f"MRR={aggregate_metrics.get('average_mrr', 0.0)}, "
            f"nDCG@K={aggregate_metrics.get('average_ndcg_at_k', 0.0)}."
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
                "mode": mode,
                "top_k": top_k,
                "document_ids": list(cfg["document_ids"]),
                "dataset_id": cfg["dataset_id"],
                "knowledge_base_source": corpus["source"],
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
