"""RAG Studio: upload, chunk, embed, and retrieve from your own documents."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping

from ..common import (
    as_bool,
    as_choice,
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
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    RETRIEVAL_STRATEGIES,
    chunks_for_documents,
    retrieve_chunks,
    serialize_chunk,
)
from ..errors import PlaygroundValidationError
from ._shared import document_summaries, tool_meta

LAB_ID = "rag"

LAB_FIELDS = [
    field(
        "query",
        "Query",
        "textarea",
        "How do I change billing settings?",
        help_text="Question to retrieve from the selected documents.",
    ),
    field(
        "document_ids",
        "Documents",
        "documents",
        [],
        help_text=(
            "Uploaded documents to chunk and retrieve from. Leave empty to use the "
            "clearly labelled built-in synthetic sample."
        ),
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
        help_text="How documents are split into chunks before embedding.",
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
        "retrieval_strategy",
        "Retrieval strategy",
        "select",
        "hybrid",
        options=options(
            [
                ("bm25", "Sparse BM25"),
                ("dense", "Dense hash embeddings"),
                ("hybrid", "Hybrid dense + sparse fusion"),
                ("hybrid_rerank", "Hybrid with lexical reranking"),
            ]
        ),
        help_text="How chunks are ranked for the query.",
    ),
    field(
        "top_k",
        "Top-k results",
        "number",
        5,
        minimum=1,
        maximum=10,
        step=1,
        help_text="Number of ranked chunks to return.",
    ),
    field(
        "show_chunks",
        "Include chunk previews",
        "toggle",
        True,
        help_text="Include the first chunks in the result payload.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="RAG Studio",
    tagline="Upload, chunk, embed, retrieve",
    description=(
        "Bring your own PDF, DOCX, TXT, MD, or HTML documents, inspect how they "
        "are chunked and embedded, and retrieve the best matching chunks with "
        "explicit scores and evidence."
    ),
    icon="book",
    objectives=[
        "See how chunking settings change the number and size of retrieval units.",
        "Inspect dense versus sparse versus hybrid retrieval scores per chunk.",
        "Verify that retrieval is restricted to your own uploaded documents.",
    ],
    concepts=[
        {
            "title": "Document pipeline",
            "body": (
                "Uploads are validated, extracted, cleaned, chunked, enriched with "
                "metadata, embedded, and indexed independently from any chat agent."
            ),
        },
        {
            "title": "Retrieval modes",
            "body": (
                "BM25 ranks by weighted term overlap, dense retrieval ranks by "
                "cosine similarity over deterministic hash embeddings, and hybrid "
                "combines both rankings."
            ),
        },
        {
            "title": "Evidence",
            "body": (
                "Every hit shows the source document, section, rank, and score so "
                "you can trace the evidence back to a chunk."
            ),
        },
    ],
    evidence_guide=[
        "Actual: local extraction, chunking, embedding, and retrieval over your documents.",
        "Offline deterministic: embeddings are hashed bag-of-words features (fake-hash-v1), not neural embeddings.",
        "Simulated: the built-in synthetic sample is only used when no document is selected.",
    ],
    capabilities=[
        "Independent uploads: PDF, DOCX, TXT, MD, HTML",
        "Configurable chunking and retrieval strategy",
        "Per-chunk scores, sections, and source document attribution",
        "Caller-scoped document persistence",
    ],
    notes=[
        "Dense/hybrid retrieval uses deterministic offline hash embeddings and is not semantic-quality evidence.",
        "The built-in sample documents are synthetic and clearly labelled.",
        "Other callers cannot read, query, or delete your documents.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "hybrid-default",
            "label": "Hybrid retrieval",
            "description": "Recursive 800/120 chunks with hybrid ranking.",
            "config": {},
        },
        {
            "id": "small-chunks",
            "label": "Small chunks",
            "description": "Smaller chunks improve lexical precision.",
            "config": {"chunk_size": 400, "chunk_overlap": 80},
        },
        {
            "id": "bm25",
            "label": "Sparse BM25",
            "description": "Lexical retrieval baseline.",
            "config": {"retrieval_strategy": "bm25"},
        },
    ],
)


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
        "query": as_str(merged.get("query"), "query", min_len=1, max_len=2000),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "chunk_strategy": as_choice(
            merged.get("chunk_strategy"), "chunk_strategy", CHUNKING_STRATEGIES
        ),
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "retrieval_strategy": as_choice(
            merged.get("retrieval_strategy"),
            "retrieval_strategy",
            RETRIEVAL_STRATEGIES,
        ),
        "top_k": as_int(merged.get("top_k"), "top_k", minimum=1, maximum=10),
        "show_chunks": as_bool(merged.get("show_chunks"), "show_chunks"),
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
    documents = ensure_document_service(documents)
    cfg = normalize_config(config)
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    resolve_started = time.perf_counter()
    context = documents.resolve_context(
        access,
        document_ids=cfg["document_ids"],
        chunk_strategy=cfg["chunk_strategy"],
        chunk_size=cfg["chunk_size"],
        chunk_overlap=cfg["chunk_overlap"],
        include_samples_when_empty=True,
    )
    if context["source"] == "builtin_sample":
        warnings.append(
            "No document selected; using the clearly labelled built-in synthetic sample."
        )
    trace.append(
        trace_step(
            "resolve_documents",
            duration_ms=elapsed_ms(resolve_started),
            summary=(
                f"{len(context['documents'])} document(s) resolved "
                f"({context['source']})"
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
    chunk_ms = elapsed_ms(chunk_started)
    trace.append(
        trace_step(
            "chunk_documents",
            duration_ms=chunk_ms,
            summary=(
                f"{len(chunks)} chunk(s) using {cfg['chunk_strategy']} "
                f"({cfg['chunk_size']}/{cfg['chunk_overlap']})"
            ),
            evidence_kind="actual",
        )
    )

    retrieve_started = time.perf_counter()
    raw_hits = retrieve_chunks(
        chunks,
        cfg["query"],
        strategy=cfg["retrieval_strategy"],
        top_k=cfg["top_k"],
    )
    hits = [serialize_chunk(hit) for hit in raw_hits]
    retrieve_ms = elapsed_ms(retrieve_started)
    trace.append(
        trace_step(
            "retrieve_chunks",
            duration_ms=retrieve_ms,
            summary=(
                f"{len(hits)} hit(s) with {cfg['retrieval_strategy']} "
                f"over {len(chunks)} chunk(s)"
            ),
            evidence_kind="actual",
        )
    )
    if not hits:
        warnings.append("No chunk matched the query. Try a different query or document.")

    chunk_previews = [
        {
            "chunk_id": str(chunk.get("chunk_id") or ""),
            "ordinal": int(chunk.get("ordinal") or 0),
            "section": str(chunk.get("section") or ""),
            "char_count": len(str(chunk.get("content") or "")),
            "content": " ".join(str(chunk.get("content") or "").split())[:400],
        }
        for chunk in chunks[:8]
    ]
    doc_summaries = document_summaries(context["documents"])
    avg_chars = round4(
        sum(len(str(chunk.get("content") or "")) for chunk in chunks)
        / max(1, len(chunks))
    )
    metrics = {
        "documents": len(doc_summaries),
        "chunk_count": len(chunks),
        "avg_chunk_chars": avg_chars,
        "hit_count": len(hits),
        "top_score": round4(hits[0]["score"]) if hits else 0.0,
        "query_latency_ms": retrieve_ms,
        "chunking_ms": chunk_ms,
        "latency_ms": elapsed_ms(started),
    }
    checks = [
        {
            "name": "documents_resolved",
            "passed": len(doc_summaries) > 0,
            "detail": (
                f"{len(doc_summaries)} {context['source']} document(s)."
            ),
        },
        {
            "name": "chunks_created",
            "passed": len(chunks) > 0,
            "detail": f"{len(chunks)} chunk(s) created.",
        },
        {
            "name": "query_returned_hits",
            "passed": len(hits) > 0,
            "detail": f"{len(hits)} hit(s) returned.",
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary="Chunked, embedded, and retrieved from caller-owned documents.",
    )
    trace.append(
        trace_step(
            "evaluate_checks",
            duration_ms=0.0,
            summary=evaluation["summary"],
            evidence_kind="actual",
        )
    )

    result_payload = {
        "query": cfg["query"],
        "input_source": context["source"],
        "synthetic": context["source"] == "builtin_sample",
        "documents": doc_summaries,
        "chunking": {
            "strategy": cfg["chunk_strategy"],
            "chunk_size": cfg["chunk_size"],
            "chunk_overlap": cfg["chunk_overlap"],
            "chunk_count": len(chunks),
            "avg_chunk_chars": avg_chars,
            "previews": chunk_previews if cfg["show_chunks"] else [],
        },
        "embedding": {
            "provider": "offline",
            "model": EMBEDDING_MODEL,
            "dimensions": EMBEDDING_DIMENSIONS,
            "label": (
                "Deterministic offline hash embeddings; real vectors are stored "
                "locally but they are not neural semantic embeddings."
            ),
        },
        "retrieval": {
            "strategy": cfg["retrieval_strategy"],
            "top_k": cfg["top_k"],
            "hit_count": len(hits),
            "hits": hits,
            "latency_ms": retrieve_ms,
        },
        "label": (
            "Actual local document processing and retrieval; dense vectors are "
            "offline deterministic hash embeddings."
        ),
    }
    evidence_items = [
        evidence(
            "actual",
            "Local document chunking and retrieval",
            (
                f"{len(chunks)} chunk(s) from {len(doc_summaries)} document(s); "
                f"{len(hits)} hit(s) returned in {retrieve_ms} ms."
            ),
            source="playground.documents",
        ),
        evidence(
            "actual",
            "Deterministic offline hash embeddings",
            (
                f"{EMBEDDING_MODEL} ({EMBEDDING_DIMENSIONS} dimensions); dense and "
                "hybrid scores are not neural semantic-quality evidence."
            ),
            source="FakeEmbeddingProvider",
        ),
    ]
    if context["source"] == "builtin_sample":
        evidence_items.append(
            evidence(
                "simulated",
                "Built-in synthetic sample documents",
                "No user document was selected; the labelled synthetic sample was used.",
                source="playground.documents",
            )
        )
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"{len(chunks)} chunk(s) from {len(doc_summaries)} document(s); "
            f"{cfg['retrieval_strategy']} returned {len(hits)} hit(s) in {retrieve_ms} ms."
        ),
        metrics=metrics,
        primary_metric={
            "key": "hit_count",
            "label": "Retrieved chunks",
            "value": len(hits),
            "unit": "chunks",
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
                "document_ids": list(cfg["document_ids"]),
                "chunk_strategy": cfg["chunk_strategy"],
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
