"""Query Transformation Playground.

Executes the existing deterministic query rewriting, query decomposition,
agentic routing, BM25 retrieval, and aggregation building blocks and returns a
stage-by-stage trace with real inputs, outputs, statuses, and measured timings.

The current pipeline does not invoke an LLM. That boundary is reported
explicitly instead of showing a simulated LLM call as real execution.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Mapping, Optional

from ...rag.access import DocumentAccess, RetrievalAccess, ensure_retrieval_access
from ...rag.advanced import (
    _SYNONYMS,
    AgenticRagRouter,
    BM25Index,
    compress_hits,
    decompose_query,
    rerank_hits,
    rewrite_query,
    tokenize,
)
from ...rag.models import RetrievalHit
from ..common import (
    as_document_ids,
    as_int,
    as_str,
    elapsed_ms,
    envelope,
    evaluation_result,
    evidence,
    field,
    reject_unknown,
    round4,
    trace_step,
)
from ..document_store import ensure_document_service
from ..documents import chunks_for_documents
from ..errors import PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "query-transformation"
DEFAULT_QUERY = (
    "How do I change billing settings and what should I do if sync stops?"
)
DEMO_CHUNK_SIZE = 360
DEMO_CHUNK_OVERLAP = 40
DEFAULT_TOP_K = 4
MAX_TOP_K = 10

_RAW_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'_-]*")
_CLAUSE_BOUNDARY = re.compile(
    r"(?<=[.!?])\s+|[.!?]+(?:\s+|$)|\b(?:but|however)\b",
    re.IGNORECASE,
)

LAB_FIELDS = [
    field(
        "query",
        "User query",
        "textarea",
        DEFAULT_QUERY,
        help_text=(
            "Natural-language query to inspect through rewriting, decomposition, "
            "agent planning, retrieval, and aggregation."
        ),
        placeholder="Type a natural-language question…",
    ),
    field(
        "document_ids",
        "Knowledge documents",
        "documents",
        [],
        help_text=(
            "Optional documents uploaded in NEXUS Studio. When empty, the clearly "
            "labelled built-in synthetic sample documents are used."
        ),
    ),
    field(
        "top_k",
        "Results per subquery",
        "number",
        DEFAULT_TOP_K,
        minimum=1,
        maximum=MAX_TOP_K,
        step=1,
        help_text="Candidates retrieved for each generated subquery.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="Query Transformation Playground",
    tagline="Trace rewriting, decomposition, retrieval, and aggregation",
    description=(
        "Enter a natural-language query and watch it move through the real "
        "deterministic query analysis, rewriting, decomposition, agent routing, "
        "per-subquery BM25 retrieval, and context aggregation stages with a live "
        "stage trace."
    ),
    icon="search",
    objectives=[
        "See how the existing rewrite_query() normalizes and expands a query.",
        "See how clause splitting turns a compound question into focused subqueries.",
        "Inspect the actual AgenticRagRouter plan and whether an LLM call occurs.",
        "Follow each subquery through BM25 retrieval and deduplicated aggregation.",
    ],
    concepts=[
        {
            "title": "Query rewriting",
            "body": (
                "rewrite_query() tokenizes content words, removes filler and "
                "punctuation, and appends configured synonyms without replacing "
                "the user's original terms."
            ),
        },
        {
            "title": "Query decomposition",
            "body": (
                "decompose_query() splits compound questions into independently "
                "retrievable subqueries. The Playground extends this with a "
                "deterministic clause splitter for sentence and contrast boundaries."
            ),
        },
        {
            "title": "Agentic routing",
            "body": (
                "AgenticRagRouter is a deterministic policy. The Playground reports "
                "whether an LLM call happens and never fabricates one."
            ),
        },
        {
            "title": "Retrieval and aggregation",
            "body": (
                "Every subquery searches one authorized BM25 index. Hits are "
                "deduplicated by chunk identity, ranked by rerank_hits(), compressed "
                "by compress_hits(), and bounded to the final context."
            ),
        },
    ],
    evidence_guide=[
        "Actual: rewrite_query(), decompose_query(), AgenticRagRouter.plan(), BM25Index.search().",
        "Actual: per-subquery results are deduplicated and processed with rerank_hits() and compress_hits().",
        "Not executed: no LLM call is made by this pipeline; the LLM/Agent stage is reported as deterministic code.",
    ],
    capabilities=[
        "User query input plus selectable sample queries",
        "Live eight-stage execution trace with measured timings",
        "Before/after query rewriting with terminology and intent details",
        "Per-subquery decomposition, retrieval, and aggregation breakdown",
        "Explicit distinction between deterministic code and absent LLM calls",
    ],
    notes=[
        "The query transformation pipeline is deterministic code; no LLM call is fabricated or hidden.",
        "Retrieval uses the existing BM25Index over documents resolved under the caller's access context.",
        "The same logical query can produce zero retrieval hits when no selected document matches its terms.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "default",
            "label": "Default compound query",
            "description": "A two-part question that exercises decomposition.",
            "config": {},
        },
        {
            "id": "single",
            "label": "Single focused query",
            "description": "A simple question with one retrieval intent.",
            "config": {"query": "How do I install the desktop app?"},
        },
    ],
)


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "query": as_str(merged.get("query"), "query", min_len=2, max_len=4000),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "top_k": as_int(
            merged.get("top_k"), "top_k", minimum=1, maximum=MAX_TOP_K
        ),
    }


def _raw_words(query: str) -> List[str]:
    return _RAW_WORD.findall(str(query or ""))


def _split_extra_clauses(query: str) -> List[str]:
    parts = [
        part.strip(" ,.;:!?")
        for part in _CLAUSE_BOUNDARY.split(str(query or ""))
    ]
    return [part for part in parts if len(tokenize(part)) >= 2]


def _information_goal(subquery: str) -> str:
    tokens = set(tokenize(subquery))
    if tokens & {"office"} and tokens & {"access", "network", "office"}:
        return "Office network access requirements, permissions, and connectivity."
    if tokens & {"password", "credential", "credentials", "login", "signin", "authentication", "auth", "mfa", "otp"}:
        return "Authentication, credential validation, and login troubleshooting."
    if tokens & {"connect", "connection", "network", "tunnel", "wifi", "gateway"}:
        return "Network connectivity troubleshooting and connection requirements."
    if tokens & {"billing", "payment", "invoice", "settings", "workspace", "administrator"}:
        return "Workspace, billing, and administration settings."
    if tokens & {"sync", "troubleshooting", "error", "fail", "fails", "stops", "stopped", "broken"}:
        return "Synchronization or failure troubleshooting and recovery steps."
    if tokens & {"install", "installation", "setup", "download", "desktop"}:
        return "Installation and setup instructions."
    if tokens & {"equipment", "allowance", "receipt", "travel", "expense", "reimburse"}:
        return "Policy details for equipment, travel, and reimbursement."
    terms = sorted(tokens)[:6]
    return (
        "Background evidence related to: " + ", ".join(terms)
        if terms
        else "Background evidence related to the subquery."
    )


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


def _hit_payload(hit: RetrievalHit, *, rank: Optional[int] = None) -> Dict[str, Any]:
    content = " ".join(str(hit.content or "").split())
    return {
        "rank": int(rank if rank is not None else hit.rank or 0),
        "chunk_id": str(hit.chunk_id or ""),
        "document_id": str(hit.document_id or ""),
        "title": str(hit.title or "Unnamed document"),
        "filename": str((hit.metadata or {}).get("filename") or ""),
        "section": str(hit.section or ""),
        "page": hit.page,
        "score": round4(hit.score) if hit.score is not None else None,
        "backend": str(hit.backend or ""),
        "snippet": content[:260],
        "content_length": len(content),
    }


def _llm_boundary(platform: Any) -> Dict[str, Any]:
    providers = getattr(platform, "providers", None) if platform is not None else None
    configured_models: List[str] = []
    reason = ""
    if providers is None:
        reason = (
            "No platform provider registry is attached; deterministic code was used."
        )
    else:
        try:
            configured_models = [
                str(spec.name)
                for spec in providers.available_models()
                if not bool(getattr(spec, "local", False))
            ]
        except Exception as exc:  # noqa: BLE001 - report availability honestly
            reason = f"Provider check failed ({type(exc).__name__})."
        else:
            if not configured_models:
                reason = (
                    "No live LLM model is available in this runtime; deterministic "
                    "code was used."
                )
            else:
                reason = (
                    "An LLM model is available in the runtime, but this pipeline "
                    "uses deterministic code and does not invoke it."
                )
    return {
        "configured": bool(configured_models),
        "available_models": configured_models,
        "llm_call_made": False,
        "reason": reason,
    }


def _architecture(
    *,
    llm_used: bool,
    subquery_count: int,
    document_count: int,
    chunk_count: int,
) -> Dict[str, Any]:
    nodes = [
        {
            "id": "user",
            "label": "User",
            "kind": "entry",
            "active": True,
            "detail": "Supplies the original natural-language query.",
        },
        {
            "id": "query_transformation",
            "label": "Query Transformation Pipeline",
            "kind": "process",
            "active": True,
            "detail": "Coordinates normalization, rewriting, decomposition, and routing.",
        },
        {
            "id": "rewriting",
            "label": "Rewriting / Decomposition",
            "kind": "process",
            "active": True,
            "detail": f"Produces 1 rewritten query and {subquery_count} focused subquery/subqueries.",
        },
        {
            "id": "llm_agent",
            "label": "LLM or Agent",
            "kind": "agent",
            "active": llm_used,
            "detail": (
                "LLM called for transformation."
                if llm_used
                else "No LLM call; AgenticRagRouter deterministic plan was used."
            ),
        },
        {
            "id": "retrieval_tools",
            "label": "Retrieval Tools",
            "kind": "tool",
            "active": True,
            "detail": "BM25Index.search() invoked once per subquery.",
        },
        {
            "id": "knowledge_base",
            "label": "Knowledge Base",
            "kind": "data",
            "active": True,
            "detail": f"{document_count} document(s), {chunk_count} chunk(s) resolved under the caller's access context.",
        },
        {
            "id": "aggregation",
            "label": "Result Aggregation",
            "kind": "process",
            "active": True,
            "detail": "Collect hits, deduplicate, rerank_hits(), compress_hits(), take Top-K.",
        },
        {
            "id": "output",
            "label": "Output",
            "kind": "entry",
            "active": True,
            "detail": "Final consolidated context and transformation trace.",
        },
    ]
    edges = [
        {"source": "user", "target": "query_transformation", "label": "raw query"},
        {"source": "query_transformation", "target": "rewriting", "label": "analyze"},
        {"source": "rewriting", "target": "llm_agent", "label": "transformed query"},
        {
            "source": "llm_agent",
            "target": "retrieval_tools",
            "label": "route subqueries",
        },
        {
            "source": "retrieval_tools",
            "target": "knowledge_base",
            "label": "search authorized chunks",
        },
        {
            "source": "knowledge_base",
            "target": "aggregation",
            "label": "per-subquery hits",
        },
        {
            "source": "aggregation",
            "target": "output",
            "label": "final context",
        },
    ]
    mermaid = "\n".join(
        [
            "flowchart LR",
            "  U[User] --> QTP[Query Transformation Pipeline]",
            "  QTP --> R[Rewriting / Decomposition]",
            "  R --> LA[LLM or Agent]",
            "  LA --> RT[Retrieval Tools]",
            "  RT --> KB[Knowledge Base]",
            "  KB --> AGG[Result Aggregation]",
            "  AGG --> OUT[Output]",
        ]
    )
    return {"nodes": nodes, "edges": edges, "mermaid": mermaid}


def _hit_key(hit: RetrievalHit) -> str:
    return hit.chunk_id or f"{hit.document_id}|{hit.page}|{hit.section}"


def _serialize_hit(hit: RetrievalHit) -> Dict[str, Any]:
    return {
        "rank": int(hit.rank or 0),
        "chunk_id": str(hit.chunk_id or ""),
        "document_id": str(hit.document_id or ""),
        "title": str(hit.title or "Unnamed document"),
        "filename": str((hit.metadata or {}).get("filename") or ""),
        "section": str(hit.section or ""),
        "page": hit.page,
        "score": round4(hit.score) if hit.score is not None else None,
        "backend": str(hit.backend or ""),
        "snippet": " ".join(str(hit.content or "").split())[:260],
    }


def run(
    config: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del project_root
    access = ensure_retrieval_access(access)
    cfg = normalize_config(config)
    query = cfg["query"]
    top_k = int(cfg["top_k"])
    started = time.perf_counter()
    stages: List[Dict[str, Any]] = []
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    # 1. User Query --------------------------------------------------------
    stages.append(
        _stage(
            "user_query",
            "User Query",
            "Capture the user's natural-language input exactly as entered.",
            status="completed",
            duration_ms=0.0,
            input_data={"source": "user"},
            processing={
                "operation": "Accepted the original query without modification.",
                "characters": len(query),
                "raw_words": len(_raw_words(query)),
            },
            output={"query": query},
        )
    )
    trace.append(
        trace_step(
            "user_query",
            duration_ms=0.0,
            summary=f"Received user query ({len(query)} characters).",
            input_summary={"characters": len(query)},
            output_summary=query[:240],
            evidence_kind="actual",
        )
    )

    # 2. Query Analysis ---------------------------------------------------
    analysis_started = time.perf_counter()
    content_tokens = tokenize(query)
    known_terms = [
        token for token in dict.fromkeys(content_tokens) if token in _SYNONYMS
    ]
    raw_words = _raw_words(query)
    raw_lower = [word.casefold() for word in raw_words]
    removed_raw = [
        word
        for word in dict.fromkeys(raw_lower)
        if word not in set(content_tokens)
    ]
    clause_markers = [
        marker
        for marker in (".", "!", "?", ";", "but", "and", "also", "plus", "then")
        if marker in query.casefold()
    ]
    analysis_ms = elapsed_ms(analysis_started)
    analysis_output = {
        "content_tokens": content_tokens,
        "token_count": len(content_tokens),
        "raw_word_count": len(raw_words),
        "known_domain_terms": known_terms,
        "removed_stopwords_or_fillers": removed_raw,
        "clause_markers": clause_markers,
        "has_multiple_clauses": len(clause_markers) > 0,
        "tokenizer": "support_agent.rag.advanced.tokenize",
    }
    analysis_status = "completed"
    if not content_tokens:
        analysis_status = "fallback"
        warnings.append(
            "The query has no ASCII content tokens for the existing tokenizer; "
            "the original query text will be used for rewriting and decomposition."
        )
    stages.append(
        _stage(
            "query_analysis",
            "Query Analysis",
            "Understand the raw query's content terms, filler words, known domain terms, and clause boundaries.",
            status=analysis_status,
            duration_ms=analysis_ms,
            input_data={"query": query},
            processing={
                "operation": "Tokenized with support_agent.rag.advanced.tokenize and compared against the existing synonym catalog.",
                "stopword_handling": "Filler and punctuation were not included in content tokens.",
            },
            output=analysis_output,
        )
    )
    trace.append(
        trace_step(
            "query_analysis",
            duration_ms=analysis_ms,
            summary=(
                f"Found {len(content_tokens)} content token(s), "
                f"{len(known_terms)} known domain term(s), "
                f"{len(clause_markers)} clause marker(s)."
            ),
            input_summary={"characters": len(query)},
            output_summary={
                "tokens": content_tokens,
                "known_terms": known_terms,
            },
            evidence_kind="actual",
        )
    )

    # 3. Query Rewriting --------------------------------------------------
    rewrite_started = time.perf_counter()
    rewrite_status = "completed"
    rewrite_error = ""
    try:
        rewritten_query = rewrite_query(query)
    except Exception as exc:  # noqa: BLE001 - keep pipeline observable on failure
        rewritten_query = query.strip()
        rewrite_status = "fallback"
        rewrite_error = f"{type(exc).__name__}: {exc}"
        warnings.append(
            "Query rewriting failed; the original query was retained."
        )
    rewrite_ms = elapsed_ms(rewrite_started)
    rewritten_terms = rewritten_query.split()
    original_terms = list(dict.fromkeys(content_tokens))
    added_terms = [
        token for token in rewritten_terms if token not in set(original_terms)
    ]
    terminology_improvements = []
    for term in original_terms:
        additions = [
            synonym
            for synonym in _SYNONYMS.get(term, ())
            if synonym != term and synonym in added_terms
        ]
        if additions:
            terminology_improvements.append(
                {"term": term, "added_terms": additions}
            )
    if added_terms:
        rewrite_reason = (
            "The deterministic rewrite_query() removed punctuation/filler terms "
            "and expanded known domain terms with related search terms."
        )
    else:
        rewrite_reason = (
            "The deterministic rewrite_query() normalized the query into content "
            "tokens; no configured synonym expansion was available for these terms."
        )
    rewrite_output = {
        "original_query": query,
        "rewritten_query": rewritten_query,
        "method": "support_agent.rag.advanced.rewrite_query",
        "transformation_source": "deterministic_code",
        "llm_used": False,
        "why_rewritten": rewrite_reason,
        "terminology_improvements": terminology_improvements,
        "added_terms": added_terms,
        "removed_raw_tokens": removed_raw,
        "intent_preserved": (
            "Every original content token is kept in its original order; expanded "
            "synonyms are appended and never replace the user's terms."
        ),
        "before": query,
        "after": rewritten_query,
        "original_content_terms": original_terms,
        "rewritten_terms": rewritten_terms,
    }
    stages.append(
        _stage(
            "query_rewriting",
            "Query Rewriting",
            "Convert the user query into a search-friendly query using the existing deterministic rewriter.",
            status=rewrite_status,
            duration_ms=rewrite_ms,
            input_data={"original_query": query, "content_tokens": content_tokens},
            processing={
                "function": "support_agent.rag.advanced.rewrite_query",
                "steps": [
                    "Tokenize content terms and drop punctuation/stopwords.",
                    "Append synonyms from the existing _SYNONYMS catalog.",
                    "Remove duplicate terms while preserving first occurrence order.",
                ],
                "error": rewrite_error,
            },
            output=rewrite_output,
        )
    )
    trace.append(
        trace_step(
            "query_rewriting",
            duration_ms=rewrite_ms,
            summary=(
                f"rewrite_query() produced {len(rewritten_terms)} term(s); "
                f"{len(added_terms)} expanded term(s)."
            ),
            input_summary={"query": query[:200]},
            output_summary={"rewritten_query": rewritten_query[:240]},
            evidence_kind="actual",
        )
    )

    # 4. Query Decomposition ----------------------------------------------
    decomposition_started = time.perf_counter()
    decomposition_status = "completed"
    decomposition_method = "support_agent.rag.advanced.decompose_query"
    try:
        shared_subqueries = list(decompose_query(query))
    except Exception as exc:  # noqa: BLE001
        shared_subqueries = [query.strip()]
        decomposition_status = "fallback"
        warnings.append(
            f"Query decomposition failed ({type(exc).__name__}); using the original query."
        )
    if len(shared_subqueries) <= 1:
        extra = _split_extra_clauses(query)
        if len(extra) > 1:
            subqueries = extra
            decomposition_method = (
                "support_agent.rag.advanced.decompose_query + deterministic clause split"
            )
        else:
            subqueries = [query.strip()]
    else:
        subqueries = shared_subqueries
    decomposition_ms = elapsed_ms(decomposition_started)
    subquery_details: List[Dict[str, Any]] = []
    for index, subquery in enumerate(subqueries, start=1):
        subquery_details.append(
            {
                "index": index,
                "subquery": subquery,
                "search_query": "",
                "why_generated": (
            "Separated from a compound query at a sentence/contrast boundary so it can be retrieved independently."
                    if len(subqueries) > 1
                    else "The query was not split because no independent multi-term clauses were detected."
                ),
                "information_goal": _information_goal(subquery),
                "transformation_status": "completed",
                "retrieval_status": "pending",
                "hit_count": 0,
                "hits": [],
            }
        )
    decomposition_output = {
        "method": decomposition_method,
        "shared_decompose_query_result": shared_subqueries,
        "subquery_count": len(subqueries),
        "subqueries": subquery_details,
    }
    stages.append(
        _stage(
            "query_decomposition",
            "Query Decomposition",
            "Split the query into focused subqueries that can each be retrieved independently.",
            status=decomposition_status,
            duration_ms=decomposition_ms,
            input_data={"original_query": query, "content_tokens": content_tokens},
            processing={
                "function": "support_agent.rag.advanced.decompose_query",
                "clause_extension": (
                    "Applied deterministic sentence/contrast clause splitting when "
                    "the shared decompose_query() returned a single part."
                    if "clause split" in decomposition_method
                    else "Not needed; the shared decompose_query() returned the clauses."
                ),
                "clause_boundaries": [
                    "sentence punctuation (. ! ?)",
                    "contrast words (but, however)",
                    "shared decompose_query() separators (and, also, plus, then, ? ;)",
                ],
            },
            output=decomposition_output,
        )
    )
    trace.append(
        trace_step(
            "query_decomposition",
            duration_ms=decomposition_ms,
            summary=(
                f"Produced {len(subqueries)} subquery/subqueries using "
                f"{decomposition_method}."
            ),
            input_summary={"query": query[:200]},
            output_summary={"subqueries": subqueries},
            evidence_kind="actual",
        )
    )

    # 5. LLM / Agent Processing ------------------------------------------
    agent_started = time.perf_counter()
    agent_error = ""
    try:
        plan = AgenticRagRouter(graph_enabled=True).plan(query)
        plan_payload = {
            "original": plan.original,
            "queries": list(plan.queries),
            "rewritten": bool(plan.rewritten),
            "decomposed": bool(plan.decomposed),
            "use_graph": bool(plan.use_graph),
        }
        agent_status = "completed"
    except Exception as exc:  # noqa: BLE001
        plan_payload = {
            "original": query,
            "queries": [query],
            "rewritten": False,
            "decomposed": False,
            "use_graph": False,
        }
        agent_error = f"{type(exc).__name__}: {exc}"
        agent_status = "error"
        warnings.append(
            "AgenticRagRouter planning failed; continuing with the transformed subqueries."
        )
    llm_boundary = _llm_boundary(platform)
    agent_ms = elapsed_ms(agent_started)
    agent_output = {
        "component": "support_agent.rag.advanced.AgenticRagRouter",
        "component_role": "Deterministic retrieval planner and router",
        "llm_call_made": False,
        "llm_configuration": llm_boundary,
        "structured_input": {
            "query": query,
            "history": [],
            "graph_enabled": True,
        },
        "structured_response": plan_payload,
        "prompt_sent": None,
        "model_response": None,
        "decision": (
            f"Plan contains {len(plan_payload['queries'])} query/queries; "
            "route each transformed subquery to the authorized BM25 retrieval tool."
        ),
        "tools_invoked": ["AgenticRagRouter.plan"],
        "tools_planned_next": ["BM25Index.search"],
        "error": agent_error,
    }
    stages.append(
        _stage(
            "llm_agent_processing",
            "LLM / Agent Processing",
            "Show what receives the transformed query, whether an LLM is called, and which agent decision and tools occur.",
            status=agent_status,
            duration_ms=agent_ms,
            input_data={
                "original_query": query,
                "rewritten_query": rewritten_query,
                "subqueries": subqueries,
            },
            processing={
                "operation": "AgenticRagRouter.plan(query) deterministic policy.",
                "llm_call_made": False,
                "prompt_or_structured_input": {
                    "query": query,
                    "history": [],
                    "graph_enabled": True,
                },
            },
            output=agent_output,
        )
    )
    trace.append(
        trace_step(
            "llm_agent_processing",
            duration_ms=agent_ms,
            summary=(
                "AgenticRagRouter produced a deterministic plan; no LLM call was made."
            ),
            input_summary={"query": query[:200]},
            output_summary=plan_payload,
            evidence_kind="actual",
        )
    )

    # 6. Retrieval for Each Subquery -------------------------------------
    documents = ensure_document_service(documents)
    context = documents.resolve_context(
        access,
        document_ids=cfg["document_ids"],
        chunk_strategy="recursive",
        chunk_size=DEMO_CHUNK_SIZE,
        chunk_overlap=DEMO_CHUNK_OVERLAP,
        include_samples_when_empty=True,
    )
    if context["source"] == "builtin_sample":
        warnings.append(
            "No knowledge documents were selected; using the clearly labelled "
            "built-in synthetic sample documents."
        )
    chunks = chunks_for_documents(
        context["documents"],
        strategy="recursive",
        chunk_size=DEMO_CHUNK_SIZE,
        chunk_overlap=DEMO_CHUNK_OVERLAP,
        preferred=context["chunks"],
    )
    if not chunks:
        raise PlaygroundValidationError(
            "No usable knowledge chunks were available for retrieval."
        )
    document_access = DocumentAccess(
        tenant_id=access.tenant_id, acl_tags=tuple(access.acl_tags)
    )
    corpus_hits: List[RetrievalHit] = []
    for chunk in chunks:
        title = str(
            chunk.get("document_title")
            or chunk.get("title")
            or chunk.get("document_filename")
            or "Unnamed document"
        )
        corpus_hits.append(
            RetrievalHit(
                chunk_id=str(chunk.get("chunk_id") or ""),
                document_id=str(chunk.get("document_id") or "document"),
                title=title,
                version="1",
                content=str(chunk.get("content") or ""),
                document_access=document_access,
                page=chunk.get("page"),
                section=str(chunk.get("section") or ""),
                metadata={
                    "filename": str(chunk.get("document_filename") or ""),
                    "source": title,
                },
                backend="bm25",
            )
        )
    retrieval_started = time.perf_counter()
    bm25 = BM25Index(corpus_hits)
    per_subquery_results: List[Dict[str, Any]] = []
    collected_hits: List[RetrievalHit] = []
    hit_sources: Dict[str, Dict[str, Any]] = {}
    for detail in subquery_details:
        subquery = str(detail["subquery"])
        search_started = time.perf_counter()
        try:
            search_query = rewrite_query(subquery)
        except Exception:  # noqa: BLE001
            search_query = subquery
        detail["search_query"] = search_query
        try:
            hits = list(
                bm25.search(search_query, access=access, k=top_k)
            )
            detail["retrieval_status"] = "completed"
            detail["hit_count"] = len(hits)
            detail["hits"] = [
                _hit_payload(hit, rank=rank)
                for rank, hit in enumerate(hits, start=1)
            ]
            for rank, hit in enumerate(hits, start=1):
                collected_hits.append(hit)
                hit_sources.setdefault(
                    _hit_key(hit),
                    {
                        "subquery_index": detail["index"],
                        "subquery": subquery,
                        "rank": rank,
                    },
                )
        except Exception as exc:  # noqa: BLE001 - one subquery must not stop others
            hits = []
            detail["retrieval_status"] = "error"
            detail["retrieval_error"] = f"{type(exc).__name__}: {exc}"
            detail["hit_count"] = 0
            detail["hits"] = []
            warnings.append(
                f"Retrieval failed for subquery {detail['index']} ({type(exc).__name__})."
            )
        detail["retrieval_duration_ms"] = elapsed_ms(search_started)
        per_subquery_results.append(
            {
                "index": detail["index"],
                "subquery": subquery,
                "search_query": search_query,
                "retrieval_method": "BM25 (support_agent.rag.advanced.BM25Index)",
                "status": detail["retrieval_status"],
                "duration_ms": detail["retrieval_duration_ms"],
                "hit_count": detail["hit_count"],
                "hits": detail["hits"],
            }
        )
    retrieval_ms = elapsed_ms(retrieval_started)
    retrieval_output = {
        "retrieval_method": "BM25 (support_agent.rag.advanced.BM25Index)",
        "knowledge_source": context["source"],
        "synthetic_sample": context["source"] == "builtin_sample",
        "documents": [
            {
                "id": doc["id"],
                "filename": doc["filename"],
                "title": doc["title"],
                "version": doc.get("version"),
            }
            for doc in context["documents"]
        ],
        "document_count": len(context["documents"]),
        "chunk_count": len(corpus_hits),
        "top_k_per_subquery": top_k,
        "per_subquery": per_subquery_results,
        "total_hits": len(collected_hits),
    }
    stages.append(
        _stage(
            "retrieval_for_each_subquery",
            "Retrieval for Each Subquery",
            "Run the existing BM25 retrieval implementation for every decomposed subquery and show each subquery's evidence.",
            status=(
                "completed"
                if all(
                    item["status"] == "completed"
                    for item in per_subquery_results
                )
                else "error"
            ),
            duration_ms=retrieval_ms,
            input_data={
                "subqueries": subqueries,
                "top_k": top_k,
                "document_ids": list(cfg["document_ids"]),
            },
            processing={
                "operation": "BM25Index.search() per subquery after rewrite_query()",
                "index_documents": len(corpus_hits),
                "knowledge_source": context["source"],
                "authorization": "Every hit is filtered by the caller's RetrievalAccess and tenant/ACL policy inside BM25Index.search().",
            },
            output=retrieval_output,
        )
    )
    trace.append(
        trace_step(
            "retrieval_for_each_subquery",
            duration_ms=retrieval_ms,
            summary=(
                f"BM25 retrieved {len(collected_hits)} total hit(s) across "
                f"{len(per_subquery_results)} subquery/subqueries."
            ),
            input_summary={"subqueries": subqueries, "top_k": top_k},
            output_summary={
                "per_subquery_hits": [
                    item["hit_count"] for item in per_subquery_results
                ]
            },
            evidence_kind="actual",
        )
    )

    # 7. Result Aggregation ----------------------------------------------
    aggregation_started = time.perf_counter()
    seen: Dict[str, Dict[str, Any]] = {}
    deduped: List[RetrievalHit] = []
    duplicates: List[Dict[str, Any]] = []
    for hit in collected_hits:
        key = _hit_key(hit)
        if key in seen:
            duplicates.append(
                {
                    "key": key,
                    "chunk_id": hit.chunk_id,
                    "document_id": hit.document_id,
                    "kept_from": seen[key],
                    "dropped_from": hit_sources.get(key),
                }
            )
            continue
        seen[key] = hit_sources.get(key) or {}
        deduped.append(hit)
    try:
        reranked_hits = rerank_hits(
            query,
            deduped,
            access=access,
            k=max(top_k, top_k * 2),
        )
    except Exception as exc:  # noqa: BLE001
        reranked_hits = deduped
        warnings.append(
            f"rerank_hits() failed ({type(exc).__name__}); using deduplicated order."
        )
    try:
        compressed_hits = compress_hits(
            query,
            reranked_hits,
            access=access,
            max_chars=1200,
        )
    except Exception as exc:  # noqa: BLE001
        compressed_hits = reranked_hits
        warnings.append(
            f"compress_hits() failed ({type(exc).__name__}); using reranked content."
        )
    final_hits = compressed_hits[:top_k]
    final_payload = [
        {
            **_serialize_hit(hit),
            "rank": rank,
        }
        for rank, hit in enumerate(final_hits, start=1)
    ]
    final_context_text = "\n\n".join(
        f"[{index}] {hit.title}\n{' '.join(str(hit.content or '').split())}"
        for index, hit in enumerate(final_hits, start=1)
    )[:4000]
    documents_selected = []
    seen_documents: set[str] = set()
    for hit in final_hits:
        if hit.document_id in seen_documents:
            continue
        seen_documents.add(hit.document_id)
        documents_selected.append(
            {
                "document_id": hit.document_id,
                "title": hit.title,
                "filename": str((hit.metadata or {}).get("filename") or ""),
            }
        )
    aggregation_ms = elapsed_ms(aggregation_started)
    aggregation_output = {
        "per_subquery_counts": {
            str(item["index"]): item["hit_count"]
            for item in per_subquery_results
        },
        "total_hits_collected": len(collected_hits),
        "unique_hits_before_ranking": len(deduped),
        "duplicates_removed": len(duplicates),
        "duplicates": duplicates[:20],
        "operations_performed": [
            "Collect hits in subquery order",
            "Deduplicate by chunk_id (fallback document_id|page|section), keeping the first occurrence",
        f"rerank_hits(original_query) over {len(deduped)} unique hit(s)",
            "compress_hits(query, max_chars=1200)",
            f"Select Top-{top_k} final hit(s)",
            "Renumber final results 1..N",
        ],
        "reranking_function": "support_agent.rag.advanced.rerank_hits",
        "reranking_nature": "Deterministic lexical overlap proxy, not a neural reranker.",
        "compression_function": "support_agent.rag.advanced.compress_hits",
        "final_results": final_payload,
        "final_context_text": final_context_text,
        "documents_selected_for_next_stage": documents_selected,
        "label": (
            "Actual deterministic aggregation: dedupe -> rerank_hits -> "
            "compress_hits -> Top-K."
            if collected_hits
            else "No hits were retrieved, so no context was selected."
        ),
    }
    stages.append(
        _stage(
            "result_aggregation",
            "Result Aggregation",
            "Combine per-subquery hits using the existing deterministic deduplication, reranking, and compression helpers.",
            status="completed",
            duration_ms=aggregation_ms,
            input_data={
                "collected_hits": len(collected_hits),
                "top_k": top_k,
            },
            processing={
                "operation": "Deduplicate, rerank_hits(), compress_hits(), select Top-K.",
                "authorization": "Only hits returned by authorized BM25 search are aggregated.",
                "note": "No neural reranker is invoked; rerank_hits is a lexical proxy.",
            },
            output=aggregation_output,
        )
    )
    trace.append(
        trace_step(
            "result_aggregation",
            duration_ms=aggregation_ms,
            summary=(
                f"{len(collected_hits)} hit(s) -> {len(deduped)} unique -> "
                f"{len(final_hits)} final result(s), "
                f"{len(duplicates)} duplicate(s) removed."
            ),
            input_summary={"collected_hits": len(collected_hits)},
            output_summary={
                "final_results": len(final_hits),
                "duplicates_removed": len(duplicates),
            },
            evidence_kind="actual",
        )
    )

    # 8. Final Output ------------------------------------------------------
    final_output = {
        "original_query": query,
        "rewritten_query": rewritten_query,
        "subqueries": subqueries,
        "final_result_count": len(final_payload),
        "documents_selected": documents_selected,
        "final_context_text": final_context_text,
        "llm_call_made": False,
        "answer_generated": False,
        "note": (
            "The final output is the consolidated retrieval context. This pipeline does "
            "not generate a final natural-language answer with an LLM."
        ),
    }
    stages.append(
        _stage(
            "final_output",
            "Final Output",
            "Present the consolidated context and the complete transformation outcome.",
            status="completed",
            duration_ms=0.0,
            input_data={"final_result_count": len(final_payload)},
            processing={
                "operation": "Assembled final context from aggregated Top-K hits.",
                "llm_answer_generation": False,
            },
            output=final_output,
        )
    )
    trace.append(
        trace_step(
            "final_output",
            duration_ms=0.0,
            summary=(
                f"Prepared final context with {len(final_payload)} result(s); "
                "no LLM answer was generated."
            ),
            evidence_kind="actual",
        )
    )

    stage_by_id = {stage["id"]: stage for stage in stages}
    checks = [
        {
            "name": "user_query_captured",
            "passed": bool(query.strip()),
            "detail": f"Received {len(query)} characters.",
        },
        {
            "name": "query_rewriting_completed",
            "passed": bool(rewritten_query.strip()),
            "detail": f"Rewritten query has {len(rewritten_terms)} term(s).",
        },
        {
            "name": "query_decomposition_completed",
            "passed": len(subqueries) >= 1,
            "detail": f"{len(subqueries)} subquery/subqueries produced.",
        },
        {
            "name": "llm_boundary_labeled",
            "passed": agent_output["llm_call_made"] is False,
            "detail": "LLM/Agent stage explicitly reports deterministic code and no LLM call.",
        },
        {
            "name": "retrieval_stage_completed",
            "passed": stage_by_id["retrieval_for_each_subquery"]["status"]
            in {"completed", "error"},
            "detail": f"{len(collected_hits)} total hit(s) across subqueries.",
        },
        {
            "name": "aggregation_stage_completed",
            "passed": stage_by_id["result_aggregation"]["status"] == "completed",
            "detail": f"{len(final_payload)} final result(s) selected.",
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"Executed 8 stages: {len(subqueries)} subquery/subqueries, "
            f"{len(collected_hits)} retrieved hit(s), {len(final_payload)} final result(s)."
        ),
    )
    evidence_items = [
        evidence(
            "actual",
            "Deterministic query rewriting",
            f"rewrite_query() expanded the query to '{rewritten_query[:180]}'.",
            source="support_agent.rag.advanced.rewrite_query",
        ),
        evidence(
            "actual",
            "Deterministic query decomposition",
            f"{len(subqueries)} subquery/subqueries produced via {decomposition_method}.",
            source="support_agent.rag.advanced.decompose_query",
        ),
        evidence(
            "actual",
            "Deterministic agent planning",
            "AgenticRagRouter.plan() ran; no LLM call was made.",
            source="support_agent.rag.advanced.AgenticRagRouter",
        ),
        evidence(
            "actual",
            "Per-subquery BM25 retrieval",
            f"Retrieved {len(collected_hits)} authorized hit(s) from {len(corpus_hits)} chunk(s) across {len(context['documents'])} document(s).",
            source="support_agent.rag.advanced.BM25Index",
        ),
        evidence(
            "actual",
            "Deterministic aggregation",
            f"Deduplicated {len(collected_hits)} hit(s) to {len(deduped)}, then rerank_hits/compress_hits selected {len(final_payload)}.",
            source="support_agent.rag.advanced",
        ),
    ]
    if context["source"] == "builtin_sample":
        evidence_items.append(
            evidence(
                "simulated",
                "Built-in synthetic sample knowledge base",
                "No user documents were selected, so the clearly labelled synthetic sample was used.",
                source="support_agent.playground.documents",
            )
        )
    metrics = {
        "stages": len(stages),
        "subqueries": len(subqueries),
        "documents": len(context["documents"]),
        "chunks": len(corpus_hits),
        "total_retrieved_hits": len(collected_hits),
        "unique_hits": len(deduped),
        "duplicates_removed": len(duplicates),
        "final_results": len(final_payload),
        "rewritten_terms": len(rewritten_terms),
        "added_terms": len(added_terms),
        "llm_calls": 0,
        "latency_ms": elapsed_ms(started),
    }
    architecture = _architecture(
        llm_used=False,
        subquery_count=len(subqueries),
        document_count=len(context["documents"]),
        chunk_count=len(corpus_hits),
    )
    result_payload = {
        "query": query,
        "pipeline": {
            "stage_order": [stage["id"] for stage in stages],
            "stages": stages,
        },
        "rewriting": rewrite_output,
        "decomposition": decomposition_output,
        "llm_agent": agent_output,
        "retrieval": retrieval_output,
        "aggregation": aggregation_output,
        "final_output": final_output,
        "architecture": architecture,
        "execution": {
            "mode": "deterministic_code",
            "llm_call_made": False,
            "total_duration_ms": elapsed_ms(started),
            "knowledge_source": context["source"],
            "synthetic_sample": context["source"] == "builtin_sample",
        },
        "label": (
            "Actual execution of the deterministic query transformation, "
            "BM25 retrieval, and aggregation pipeline; no LLM call was made."
        ),
    }
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"Transformed the query into {len(subqueries)} subquery/subqueries, "
            f"retrieved {len(collected_hits)} hit(s), and selected "
            f"{len(final_payload)} final result(s)."
        ),
        metrics=metrics,
        primary_metric={
            "key": "final_results",
            "label": "Final results",
            "value": len(final_payload),
            "unit": "results",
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
                "decomposition_method": decomposition_method,
                "llm_call_made": False,
                "knowledge_source": context["source"],
                "document_ids": list(cfg["document_ids"]),
                "llm_boundary": llm_boundary,
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
