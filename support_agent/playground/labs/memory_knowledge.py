"""Lab 5 - Memory & Knowledge Systems.

Demonstrates conversation memory strategies over an ephemeral access-scoped
``MemoryStore``: buffer window, deterministic extractive summary, lexical
semantic retrieval, fake-embedding vector similarity, and rule-based knowledge
graph traversal. Token-budgeted context assembly and a real cross-principal /
cross-tenant isolation probe run locally. Labels are explicit: vector retrieval
uses ``FakeEmbeddingProvider`` hash vectors, and summary/graph extraction are
deterministic rule-based teaching approximations, not LLM outputs.
"""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...platform.memory import MemoryStore
from ...rag.access import RetrievalAccess, ensure_retrieval_access
from ...rag.embeddings import FakeEmbeddingProvider
from ..common import (
    as_bool,
    as_choice,
    as_document_ids,
    as_int,
    as_str,
    count_tokens,
    elapsed_ms,
    envelope,
    evaluation_result,
    evidence,
    field,
    options,
    reject_unknown,
    round4,
    trace_step,
    truncate,
)
from ..document_store import ensure_document_service
from ..documents import tokenize_terms as tokenize
from ..errors import PlaygroundValidationError

LAB_ID = "memory-knowledge"

STRATEGIES = ("buffer", "summary", "semantic", "vector", "graph")
ISOLATION_SENTINELS = (
    "ISOLATION-SENTINEL-OTHER-PRINCIPAL",
    "ISOLATION-SENTINEL-OTHER-TENANT",
)

DEFAULT_TRANSCRIPT = (
    "user: I am preparing for the quarterly product review.\n"
    "assistant: Noted. The review is scheduled for Thursday and the deck owner is Priya.\n"
    "user: What is our support response target?\n"
    "assistant: The support team aims to answer urgent requests within four hours.\n"
    "user: Please keep the release checklist in the shared workspace.\n"
    "user: Send me the summary by email."
)

DEFAULT_QUERY = (
    "What is the review date, the support response target, and where is the "
    "release checklist kept?"
)

DEFAULT_EXPECTED = "Thursday, four hours, shared workspace"

LAB_FIELDS = [
    field(
        "transcript",
        "Conversation transcript",
        "textarea",
        DEFAULT_TRANSCRIPT,
        help_text=(
            "One turn per line as 'role: content'. Turns are stored in an "
            "ephemeral access-scoped MemoryStore for this run."
        ),
    ),
    field(
        "recall_query",
        "Recall query",
        "textarea",
        DEFAULT_QUERY,
        help_text="Query used to rank or retrieve memory turns for context assembly.",
    ),
    field(
        "expected_terms",
        "Expected facts (comma-separated)",
        "textarea",
        DEFAULT_EXPECTED,
        help_text=(
            "Terms checked against the assembled context to measure fact coverage. "
            "Leave blank to skip the coverage check."
        ),
    ),
    field(
        "strategy",
        "Memory strategy",
        "select",
        "semantic",
        options=options(
            [
                ("buffer", "Recent buffer window (last N turns)"),
                ("summary", "Deterministic extractive summary"),
                ("semantic", "Lexical search via MemoryStore"),
                ("vector", "Vector similarity (FakeEmbeddingProvider)"),
                ("graph", "Rule-based entity graph traversal"),
            ]
        ),
        help_text="Strategy used to select memory items before token-budget assembly.",
    ),
    field(
        "document_ids",
        "Knowledge documents (separate from conversation memory)",
        "documents",
        [],
        help_text=(
            "Optionally attach uploaded documents as a separate persistent "
            "knowledge source. Conversation turns remain the only memory input."
        ),
    ),
    field(
        "knowledge_top_k",
        "Knowledge chunks to retrieve",
        "number",
        3,
        minimum=1,
        maximum=10,
        step=1,
        help_text=(
            "How many chunks to retrieve from the selected knowledge documents "
            "when document_ids is set."
        ),
    ),
    field(
        "max_items",
        "Maximum recalled items",
        "number",
        4,
        minimum=1,
        maximum=12,
        step=1,
        help_text="Upper bound on candidate memory turns selected before token budgeting.",
    ),
    field(
        "token_budget",
        "Context token budget",
        "number",
        120,
        minimum=40,
        maximum=2000,
        step=10,
        help_text="Assembled context must fit within this token budget.",
    ),
    field(
        "compare_strategies",
        "Compare all strategies",
        "toggle",
        True,
        help_text="Also evaluate every memory strategy on the same transcript for comparison.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = {
    "id": LAB_ID,
    "label": "Memory & Knowledge Systems",
    "tagline": "Compare memory strategies and context assembly",
    "description": (
        "Store conversation turns in a real access-scoped MemoryStore, run "
        "buffer, summary, lexical semantic, fake-embedding vector, and rule-based "
        "graph memory strategies, assemble a token-budgeted context, and verify "
        "cross-principal and cross-tenant isolation with a live probe."
    ),
    "icon": "clock",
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
            "Compare buffer, summary, semantic, vector, and graph memory retrieval.",
            "Understand how token budgets force trade-offs between recall and context size.",
            "Verify that memory stores isolate principals and tenants.",
            "Recognise when deterministic approximations are not neural memory systems.",
        ],
        "concepts": [
            {
                "title": "Memory strategies",
                "body": (
                    "Buffer memory keeps the most recent turns, summary memory "
                    "compresses turns, semantic memory searches for lexical overlap, "
                    "vector memory ranks by embedding similarity, and graph memory "
                    "follows shared entities between turns."
                ),
            },
            {
                "title": "Token-budgeted assembly",
                "body": (
                    "Recalled items are added in priority order only while the "
                    "assembled context stays within the configured token budget. "
                    "Items that do not fit are dropped and reported explicitly."
                ),
            },
            {
                "title": "Memory isolation",
                "body": (
                    "MemoryStore rows are scoped by tenant_id and principal_id. The "
                    "lab writes foreign records into an ephemeral SQLite store and "
                    "checks the caller access can never read them."
                ),
            },
        ],
        "evidence_guide": [
            "Actual: MemoryStore persistence, caller-scoped list/search, token counts, fact coverage, and isolation probes.",
            "Actual (offline deterministic): vector strategy uses FakeEmbeddingProvider hash vectors, not semantic embeddings.",
            "Simulated: summary condensation and graph entity extraction are rule-based teaching approximations, not LLM summarization or extraction.",
        ],
    },
    "config_fields": LAB_FIELDS,
    "default_config": LAB_DEFAULTS,
    "presets": [
        {
            "id": "semantic-default",
            "label": "Lexical semantic memory",
            "description": "MemoryStore lexical recall with token-budgeted assembly.",
            "config": {},
        },
        {
            "id": "buffer",
            "label": "Recent buffer window",
            "description": "Keep the last four turns regardless of query relevance.",
            "config": {"strategy": "buffer"},
        },
        {
            "id": "summary",
            "label": "Extractive summary memory",
            "description": "Condense the most query-relevant turns.",
            "config": {"strategy": "summary"},
        },
        {
            "id": "vector",
            "label": "Vector similarity (fake embeddings)",
            "description": "Rank turns with deterministic FakeEmbeddingProvider vectors.",
            "config": {"strategy": "vector"},
        },
        {
            "id": "graph",
            "label": "Knowledge graph traversal",
            "description": "Traverse turns connected by shared extracted entities.",
            "config": {"strategy": "graph"},
        },
        {
            "id": "tight-budget",
            "label": "Tight token budget",
            "description": "Force context truncation with a 50-token budget.",
            "config": {"strategy": "semantic", "token_budget": 50, "max_items": 6},
        },
    ],
    "capabilities": [
        "Real ephemeral SQLite MemoryStore with caller-scoped writes and reads",
        "Five memory strategies plus comparison across all strategies",
        "Token-budgeted context assembly with explicit dropped-item reporting",
        "Live cross-principal and cross-tenant isolation probe",
    ],
    "notes": [
        "Vector ranking uses FakeEmbeddingProvider hashed vectors (fake-hash-v1), not a neural embedding model.",
        "Summary and graph extraction are deterministic rule-based teaching approximations, not LLM summarization or extraction.",
        "MemoryStore runs in an ephemeral temporary SQLite database for this experiment; no durable user memory is modified.",
    ],
}

_ROLE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,19}$")
_TICKET_RE = re.compile(r"\b[A-Z]{2,}-\d+\b")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'_-]*")

_STOPWORDS = {
    "about",
    "after",
    "again",
    "also",
    "and",
    "are",
    "before",
    "being",
    "between",
    "could",
    "does",
    "from",
    "have",
    "into",
    "morning",
    "please",
    "should",
    "that",
    "their",
    "them",
    "then",
    "there",
    "these",
    "this",
    "what",
    "when",
    "where",
    "which",
    "with",
    "would",
    "your",
}


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "transcript": as_str(
            merged.get("transcript"), "transcript", min_len=1, max_len=8000
        ),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "knowledge_top_k": as_int(
            merged.get("knowledge_top_k"),
            "knowledge_top_k",
            minimum=1,
            maximum=10,
        ),
        "recall_query": as_str(
            merged.get("recall_query"), "recall_query", min_len=1, max_len=1000
        ),
        "expected_terms": as_str(
            merged.get("expected_terms"), "expected_terms", min_len=0, max_len=1000
        ),
        "strategy": as_choice(merged.get("strategy"), "strategy", STRATEGIES),
        "max_items": as_int(
            merged.get("max_items"), "max_items", minimum=1, maximum=12
        ),
        "token_budget": as_int(
            merged.get("token_budget"),
            "token_budget",
            minimum=40,
            maximum=2000,
        ),
        "compare_strategies": as_bool(
            merged.get("compare_strategies"), "compare_strategies"
        ),
    }


def _parse_transcript(text: str) -> List[Dict[str, str]]:
    turns: List[Dict[str, str]] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        role = "user"
        content = line
        if ":" in line:
            prefix, remainder = line.split(":", 1)
            candidate = prefix.strip()
            if _ROLE_RE.match(candidate) and remainder.strip():
                role = candidate.lower()
                content = remainder.strip()
        if not content:
            continue
        turns.append({"role": role, "content": content[:800]})
        if len(turns) >= 40:
            break
    if not turns:
        raise PlaygroundValidationError(
            "transcript must contain at least one non-empty line."
        )
    return turns


def _parse_expected_terms(text: str) -> List[str]:
    terms = [
        part.strip()
        for part in str(text or "").split(",")
        if part.strip()
    ]
    return list(dict.fromkeys(terms))[:20]


def _condense(text: str, *, max_words: int = 18) -> str:
    sentences = [part.strip() for part in _SENTENCE_RE.split(text) if part.strip()]
    if not sentences:
        sentences = [text.strip()]
    # Prefer the most information-dense sentence (longest content-bearing
    # clause) instead of blindly taking a short acknowledgement sentence.
    base = max(sentences, key=lambda sentence: len(tokenize(sentence)))
    words = base.split()
    if len(words) > max_words:
        return " ".join(words[:max_words]).rstrip(".,;:") + "…"
    return base


def _summary_score(content: str, query_tokens: Sequence[str], index: int) -> float:
    content_tokens = set(tokenize(content))
    overlap = len(content_tokens & set(query_tokens))
    return round(overlap * 2.0 + index * 0.05, 4)


def _extract_entities(content: str) -> List[str]:
    entities: List[str] = []
    for ticket in _TICKET_RE.findall(content):
        entities.append(f"ticket:{ticket.casefold()}")
    for token in tokenize(content):
        if token in _STOPWORDS or len(token) < 4:
            continue
        if token.isdigit():
            continue
        entities.append(f"term:{token}")
    return list(dict.fromkeys(entities))[:16]


def _vector_rank(
    records: Sequence[Mapping[str, Any]], query: str, *, max_items: int
) -> Tuple[List[int], List[Dict[str, Any]], str]:
    embedder = FakeEmbeddingProvider(dimensions=1536)
    query_vector = embedder.embed_query(query)
    scored: List[Tuple[float, int]] = []
    for index, record in enumerate(records):
        vector = embedder.embed_query(str(record["content"]))
        similarity = sum(
            left * right for left, right in zip(query_vector, vector)
        )
        scored.append((similarity, index))
    scored.sort(key=lambda item: (-item[0], item[1]))
    top = scored[:max_items]
    rows = [
        {
            "index": index,
            "similarity": round4(score),
            "role": records[index]["role"],
            "content": truncate(records[index]["content"], 160),
        }
        for score, index in top
    ]
    return [index for _score, index in top], rows, embedder.model


def _graph_rank(
    records: Sequence[Mapping[str, Any]], query: str, *, max_items: int
) -> Tuple[List[int], Dict[str, Any]]:
    query_entities = set(_extract_entities(query))
    per_record = [_extract_entities(str(record["content"])) for record in records]
    adjacency: Dict[str, List[int]] = {}
    for index, entities in enumerate(per_record):
        for entity in entities:
            adjacency.setdefault(entity, []).append(index)
    edges: Dict[Tuple[str, str], float] = {}
    for index, entities in enumerate(per_record):
        ordered = sorted(entities)
        for left_pos, left in enumerate(ordered):
            for right in ordered[left_pos + 1 :]:
                key = (left, right)
                edges[key] = edges.get(key, 0.0) + 1.0
    scores: Dict[int, float] = {}
    for index, entities in enumerate(per_record):
        direct = len(query_entities & set(entities))
        scores[index] = direct * 3.0
    # Expand one hop through shared entities from the strongest seed.
    if scores:
        seed = max(scores, key=lambda idx: (scores[idx], -idx))
        for entity in per_record[seed]:
            for neighbour in adjacency.get(entity, []):
                if neighbour != seed and neighbour not in scores:
                    scores[neighbour] = 0.5
    ranked = sorted(
        ((score, index) for index, score in scores.items() if score > 0),
        key=lambda item: (-item[0], item[1]),
    )
    selected = [index for _score, index in ranked[:max_items]]
    if not selected and records:
        selected = list(range(min(len(records), max_items)))
    entity_counts: Dict[str, int] = {}
    for entities in per_record:
        for entity in set(entities):
            entity_counts[entity] = entity_counts.get(entity, 0) + 1
    top_entities = sorted(
        entity_counts.items(), key=lambda item: (-item[1], item[0])
    )[:20]
    graph = {
        "nodes": [
            {"id": entity, "degree": degree} for entity, degree in top_entities
        ],
        "edges": [
            {"source": left, "target": right, "weight": weight}
            for (left, right), weight in sorted(
                edges.items(), key=lambda item: (-item[1], item[0])
            )[:30]
        ],
        "query_entities": sorted(query_entities)[:20],
        "turns_with_entities": sum(1 for items in per_record if items),
    }
    return selected, graph


def _assemble_context(
    records: Sequence[Mapping[str, Any]],
    ordered_indices: Sequence[int],
    *,
    token_budget: int,
    transform: Optional[Dict[int, str]] = None,
) -> Dict[str, Any]:
    selected: List[Dict[str, Any]] = []
    lines: List[str] = []
    dropped = 0
    tokens_used = 0
    encoding = ""
    actual_tokenizer = True
    for index in ordered_indices:
        record = records[index]
        content = (transform or {}).get(index) or str(record["content"])
        line = f"{record['role']}: {content}"
        candidate = "\n".join([*lines, line])
        tokens, encoding, actual_tokenizer = count_tokens(candidate)
        if tokens > token_budget:
            dropped += 1
            continue
        lines.append(line)
        tokens_used = tokens
        selected.append(
            {
                "index": index,
                "turn_id": str(record.get("turn_id") or index),
                "role": str(record["role"]),
                "content": content,
                "tokens": tokens,
            }
        )
    return {
        "context": "\n".join(lines),
        "selected": selected,
        "selected_count": len(selected),
        "dropped_count": dropped,
        "context_tokens": tokens_used,
        "token_budget": token_budget,
        "budget_utilization": round4(tokens_used / max(1, token_budget)),
        "token_encoding": encoding or "unknown",
        "actual_tokenizer": actual_tokenizer,
    }


def _evaluate_strategy(
    strategy: str,
    records: Sequence[Mapping[str, Any]],
    *,
    query: str,
    max_items: int,
    token_budget: int,
    semantic_indices: Sequence[int],
) -> Dict[str, Any]:
    transform: Dict[int, str] = {}
    graph_payload: Dict[str, Any] = {}
    vector_rows: List[Dict[str, Any]] = []
    vector_model = ""
    if strategy == "buffer":
        ordered = list(range(max(0, len(records) - max_items), len(records)))
        selection_mode = "chronological_tail"
    elif strategy == "summary":
        query_tokens = tokenize(query)
        ranked = sorted(
            range(len(records)),
            key=lambda idx: (
                -_summary_score(str(records[idx]["content"]), query_tokens, idx),
                idx,
            ),
        )
        ordered = ranked[:max_items]
        for index in ordered:
            transform[index] = _condense(str(records[index]["content"]))
        selection_mode = "extractive_summary"
    elif strategy == "semantic":
        seen: List[int] = []
        for index in semantic_indices:
            if 0 <= index < len(records) and index not in seen:
                seen.append(index)
        ordered = seen[:max_items]
        selection_mode = "memory_store_lexical_search"
    elif strategy == "vector":
        ordered, vector_rows, vector_model = _vector_rank(
            records, query, max_items=max_items
        )
        selection_mode = "fake_embedding_cosine"
    elif strategy == "graph":
        ordered, graph_payload = _graph_rank(records, query, max_items=max_items)
        selection_mode = "rule_based_entity_graph"
    else:
        raise PlaygroundValidationError(f"unsupported memory strategy: {strategy}")

    assembled = _assemble_context(
        records,
        ordered,
        token_budget=token_budget,
        transform=transform or None,
    )
    payload: Dict[str, Any] = {
        "strategy": strategy,
        "selection_mode": selection_mode,
        **assembled,
    }
    if strategy == "summary":
        payload["summary_method"] = "deterministic_extractive_head"
    if strategy == "vector":
        payload["embedding_model"] = vector_model
        payload["embedding_evidence"] = "offline-fake-embedding"
        payload["vector_ranking"] = vector_rows
    if strategy == "graph":
        payload["graph"] = graph_payload
    return payload


def _run_store_experiment(
    turns: Sequence[Mapping[str, str]],
    *,
    access: RetrievalAccess,
    query: str,
    max_items: int,
) -> Dict[str, Any]:
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="playground-memory-") as tmp:
        store = MemoryStore(Path(tmp) / "memory.sqlite3")
        session_id = "playground-session"
        for turn in turns:
            store.add(
                session_id=session_id,
                access=access,
                role=turn["role"],
                content=turn["content"],
            )
        caller_rows = store.list(session_id=session_id, access=access, limit=100)
        records = [
            {
                "turn_id": row.id,
                "role": row.role,
                "content": row.content,
                "created_at": row.created_at,
            }
            for row in caller_rows
        ]

        other_principal = RetrievalAccess(
            tenant_id=access.tenant_id,
            principal_id=f"{access.principal_id[:110]}+other-principal",
            acl_tags=tuple(access.acl_tags),
        )
        other_tenant = RetrievalAccess(
            tenant_id=(
                f"{access.tenant_id[:50]}-other-tenant"
                if not access.tenant_id.endswith("-other-tenant")
                else f"{access.tenant_id[:50]}-probe-tenant"
            ),
            principal_id=access.principal_id,
            acl_tags=tuple(access.acl_tags),
        )
        store.add(
            session_id=session_id,
            access=other_principal,
            role="assistant",
            content=(
                "Confidential note from another principal: "
                f"{ISOLATION_SENTINELS[0]}."
            ),
        )
        store.add(
            session_id=session_id,
            access=other_tenant,
            role="assistant",
            content=(
                "Confidential note from another tenant: "
                f"{ISOLATION_SENTINELS[1]}."
            ),
        )

        caller_visible = store.list(session_id=session_id, access=access, limit=200)
        caller_search = store.search(
            "confidential isolation sentinel note",
            session_id=session_id,
            access=access,
            k=20,
        )
        other_principal_visible = store.list(
            session_id=session_id, access=other_principal, limit=200
        )
        other_tenant_visible = store.list(
            session_id=session_id, access=other_tenant, limit=200
        )
        caller_ids = {row.id for row in caller_rows}
        caller_leaked = [
            row.id
            for row in [*caller_visible, *caller_search]
            if row.id not in caller_ids
            or any(sentinel in row.content for sentinel in ISOLATION_SENTINELS)
        ]
        other_principal_leaked = [
            row.id
            for row in other_principal_visible
            if row.id in caller_ids
            or any(
                sentinel in row.content
                for sentinel in ISOLATION_SENTINELS
                if sentinel != ISOLATION_SENTINELS[0]
            )
        ]
        other_tenant_leaked = [
            row.id
            for row in other_tenant_visible
            if row.id in caller_ids
            or any(
                sentinel in row.content
                for sentinel in ISOLATION_SENTINELS
                if sentinel != ISOLATION_SENTINELS[1]
            )
        ]
        foreign_visible_ok = (
            len(other_principal_visible) == 1
            and ISOLATION_SENTINELS[0] in other_principal_visible[0].content
            and len(other_tenant_visible) == 1
            and ISOLATION_SENTINELS[1] in other_tenant_visible[0].content
        )
        probe = {
            "caller_turns_written": len(turns),
            "caller_turns_visible": len(caller_visible),
            "caller_search_hits": len(caller_search),
            "caller_foreign_leaks": len(caller_leaked),
            "other_principal_visible": len(other_principal_visible),
            "other_principal_leaks": len(other_principal_leaked),
            "other_tenant_visible": len(other_tenant_visible),
            "other_tenant_leaks": len(other_tenant_leaked),
            "foreign_visibility_correct": foreign_visible_ok,
            "passed": (
                len(caller_visible) == len(turns)
                and not caller_leaked
                and not other_principal_leaked
                and not other_tenant_leaked
                and foreign_visible_ok
                and len(caller_search) == 0
            ),
        }

        semantic_rows = store.search(
            query, session_id=session_id, access=access, k=max(1, max_items)
        )
        record_index = {str(record["turn_id"]): index for index, record in enumerate(records)}
        semantic_indices = [
            record_index[row.id]
            for row in semantic_rows
            if row.id in record_index
        ]
    return {
        "records": records,
        "probe": probe,
        "semantic_indices": semantic_indices,
        "store_ms": elapsed_ms(started),
    }


def _coverage(context: str, expected_terms: Sequence[str]) -> Dict[str, Any]:
    if not expected_terms:
        return {
            "expected_terms": [],
            "covered_terms": [],
            "missing_terms": [],
            "coverage": 1.0,
            "applicable": False,
        }
    haystack = context.casefold()
    covered = [term for term in expected_terms if term.casefold() in haystack]
    missing = [term for term in expected_terms if term.casefold() not in haystack]
    return {
        "expected_terms": list(expected_terms),
        "covered_terms": covered,
        "missing_terms": missing,
        "coverage": round4(len(covered) / len(expected_terms)),
        "applicable": True,
    }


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
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    parse_started = time.perf_counter()
    turns = _parse_transcript(cfg["transcript"])
    expected_terms = _parse_expected_terms(cfg["expected_terms"])
    trace.append(
        trace_step(
            "parse_transcript",
            duration_ms=elapsed_ms(parse_started),
            summary=(
                f"Parsed {len(turns)} turn(s), {len(expected_terms)} expected fact term(s)"
            ),
            evidence_kind="actual",
        )
    )

    knowledge_payload: Dict[str, Any] = {
        "source": "none",
        "documents": [],
        "chunks": [],
        "hits": [],
        "hit_count": 0,
        "note": (
            "No knowledge documents selected. Conversation memory is kept "
            "separate from persistent knowledge sources."
        ),
    }
    if cfg["document_ids"]:
        documents = ensure_document_service(documents)
        from ..documents import retrieve_chunks, serialize_chunk

        kb_started = time.perf_counter()
        context_docs = documents.resolve_context(
            access,
            document_ids=cfg["document_ids"],
            include_samples_when_empty=False,
        )
        hits = retrieve_chunks(
            context_docs["chunks"],
            cfg["recall_query"],
            strategy="hybrid",
            top_k=cfg["knowledge_top_k"],
        )
        knowledge_payload = {
            "source": "user_documents",
            "documents": [
                {
                    "id": doc["id"],
                    "filename": doc["filename"],
                    "title": doc["title"],
                    "version": doc.get("version"),
                }
                for doc in context_docs["documents"]
            ],
            "chunks": [
                {
                    "chunk_id": chunk["chunk_id"],
                    "document_id": chunk["document_id"],
                    "document_title": chunk.get("document_title", ""),
                    "section": chunk.get("section", ""),
                    "content": chunk.get("content", ""),
                }
                for chunk in context_docs["chunks"]
            ],
            "hits": [serialize_chunk(hit) for hit in hits],
            "hit_count": len(hits),
            "note": (
                "Knowledge sources are persistent user documents, retrieved "
                "separately from the conversation memory transcript."
            ),
        }
        trace.append(
            trace_step(
                "retrieve_knowledge_documents",
                duration_ms=elapsed_ms(kb_started),
                summary=(
                    f"Retrieved {len(hits)} chunk(s) from "
                    f"{len(context_docs['documents'])} selected document(s); "
                    "kept separate from conversation memory."
                ),
                evidence_kind="actual",
            )
        )

    store_run = _run_store_experiment(
        turns,
        access=access,
        query=cfg["recall_query"],
        max_items=cfg["max_items"],
    )
    records = store_run["records"]
    probe = store_run["probe"]
    trace.append(
        trace_step(
            "store_and_query_memory_store",
            duration_ms=store_run["store_ms"],
            summary=(
                f"Wrote and re-read {len(records)} caller-scoped turn(s); "
                f"{len(store_run['semantic_indices'])} lexical search hit(s); "
                f"isolation probe {'passed' if probe['passed'] else 'failed'}"
            ),
            details={
                "caller_turns": len(records),
                "semantic_hits": len(store_run["semantic_indices"]),
            },
            evidence_kind="actual",
        )
    )
    trace.append(
        trace_step(
            "isolation_probe",
            duration_ms=0.0,
            summary=(
                "Cross-principal and cross-tenant MemoryStore probe "
                f"{'passed' if probe['passed'] else 'failed'} with "
                f"{probe['caller_foreign_leaks'] + probe['other_principal_leaks'] + probe['other_tenant_leaks']} leak(s)"
            ),
            details=probe,
            evidence_kind="actual",
        )
    )
    if not probe["passed"]:
        warnings.append("Memory isolation probe failed; inspect debug details.")
    if not records:
        warnings.append("No caller memory turns were visible in the store.")
    if expected_terms and cfg["strategy"] == "buffer":
        warnings.append(
            "Buffer strategy keeps recent turns regardless of query relevance; "
            "fact coverage can be lower than query-aware strategies."
        )

    selected_payload: Dict[str, Any] = {}
    compare_rows: List[Dict[str, Any]] = []
    strategies_to_run = (
        list(STRATEGIES)
        if cfg["compare_strategies"]
        else [cfg["strategy"]]
    )
    for strategy in strategies_to_run:
        step_started = time.perf_counter()
        payload = _evaluate_strategy(
            strategy,
            records,
            query=cfg["recall_query"],
            max_items=cfg["max_items"],
            token_budget=cfg["token_budget"],
            semantic_indices=store_run["semantic_indices"],
        )
        coverage = _coverage(payload["context"], expected_terms)
        payload["coverage"] = coverage
        payload["fact_coverage"] = coverage["coverage"]
        payload["duration_ms"] = elapsed_ms(step_started)
        evidence_kind = (
            "simulated" if strategy in {"summary", "graph"} else "actual"
        )
        trace.append(
            trace_step(
                f"memory_strategy_{strategy}",
                duration_ms=payload["duration_ms"],
                summary=(
                    f"{strategy}: selected {payload['selected_count']} item(s), "
                    f"dropped {payload['dropped_count']}, {payload['context_tokens']} "
                    f"token(s), fact coverage {payload['fact_coverage']}"
                ),
                evidence_kind=evidence_kind,
            )
        )
        if strategy == cfg["strategy"]:
            selected_payload = payload
        compare_rows.append(
            {
                "strategy": strategy,
                "selection_mode": payload["selection_mode"],
                "selected_count": payload["selected_count"],
                "dropped_count": payload["dropped_count"],
                "context_tokens": payload["context_tokens"],
                "token_budget": payload["token_budget"],
                "fact_coverage": payload["fact_coverage"],
                "covered_terms": coverage["covered_terms"],
                "missing_terms": coverage["missing_terms"],
                "duration_ms": payload["duration_ms"],
            }
        )

    selected_payload = selected_payload or _evaluate_strategy(
        cfg["strategy"],
        records,
        query=cfg["recall_query"],
        max_items=cfg["max_items"],
        token_budget=cfg["token_budget"],
        semantic_indices=store_run["semantic_indices"],
    )
    strategy_coverage = selected_payload.get("coverage") or _coverage(
        selected_payload.get("context", ""), expected_terms
    )
    coverage_value = float(strategy_coverage.get("coverage", 0.0))
    within_budget = (
        int(selected_payload.get("context_tokens") or 0) <= cfg["token_budget"]
    )
    non_empty = int(selected_payload.get("selected_count") or 0) > 0
    tests_ok = bool(selected_payload.get("actual_tokenizer", True))
    if not tests_ok:
        warnings.append(
            "Tokenizer fallback was used; token counts are approximate."
        )

    checks: List[Dict[str, Any]] = [
        {
            "name": "context_non_empty",
            "passed": non_empty,
            "detail": (
                f"{selected_payload.get('selected_count', 0)} item(s) selected "
                f"for strategy {cfg['strategy']}."
            ),
        },
        {
            "name": "context_within_token_budget",
            "passed": within_budget,
            "detail": (
                f"{selected_payload.get('context_tokens', 0)} of "
                f"{cfg['token_budget']} token(s) used."
            ),
        },
        {
            "name": "access_isolation_preserved",
            "passed": bool(probe["passed"]),
            "detail": (
                "Caller access saw only its own turns while foreign principals "
                "and tenants could not see caller turns."
            ),
        },
    ]
    if strategy_coverage.get("applicable"):
        checks.append(
            {
                "name": "expected_fact_coverage",
                "passed": coverage_value >= 0.5,
                "detail": (
                    f"Covered {len(strategy_coverage['covered_terms'])} of "
                    f"{len(strategy_coverage['expected_terms'])} expected fact "
                    f"term(s) at threshold 0.5."
                ),
            }
        )
    evaluation = evaluation_result(
        checks,
        summary=(
            f"Strategy {cfg['strategy']} assembled {selected_payload.get('context_tokens', 0)} "
            f"token(s) with fact coverage {coverage_value}; isolation probe "
            f"{'passed' if probe['passed'] else 'failed'}."
        ),
    )

    best_strategy = max(
        compare_rows,
        key=lambda row: (
            float(row.get("fact_coverage") or 0.0),
            -int(row.get("context_tokens") or 0),
        ),
    )
    metrics: Dict[str, Any] = {
        "fact_coverage": coverage_value,
        "context_tokens": int(selected_payload.get("context_tokens") or 0),
        "token_budget": int(cfg["token_budget"]),
        "budget_utilization": round4(
            int(selected_payload.get("context_tokens") or 0)
            / max(1, int(cfg["token_budget"]))
        ),
        "items_selected": int(selected_payload.get("selected_count") or 0),
        "items_dropped": int(selected_payload.get("dropped_count") or 0),
        "expected_terms": len(expected_terms),
        "covered_terms": len(strategy_coverage.get("covered_terms") or []),
        "isolation_passed": bool(probe["passed"]),
        "strategies_compared": len(compare_rows),
        "knowledge_documents": len(knowledge_payload["documents"]),
        "knowledge_hits": int(knowledge_payload["hit_count"]),
        "latency_ms": elapsed_ms(started),
    }

    primary_metric = {
        "key": "fact_coverage",
        "label": f"Expected-fact coverage ({cfg['strategy']})",
        "value": coverage_value,
        "unit": "",
        "evidence": "actual",
    }

    result_payload = {
        "strategy": cfg["strategy"],
        "selection_mode": selected_payload.get("selection_mode", ""),
        "context": selected_payload.get("context", ""),
        "selected_items": selected_payload.get("selected", []),
        "selected_count": selected_payload.get("selected_count", 0),
        "dropped_count": selected_payload.get("dropped_count", 0),
        "context_tokens": selected_payload.get("context_tokens", 0),
        "token_budget": cfg["token_budget"],
        "token_encoding": selected_payload.get("token_encoding", ""),
        "actual_tokenizer": selected_payload.get("actual_tokenizer", True),
        "coverage": strategy_coverage,
        "vector_ranking": selected_payload.get("vector_ranking", []),
        "graph": selected_payload.get("graph", {}),
        "isolation_probe": probe,
        "conversation_memory": {
            "source": "conversation_transcript",
            "turn_count": len(records),
            "ephemeral": True,
        },
        "knowledge_sources": knowledge_payload,
        "strategy_comparison": compare_rows,
        "best_strategy": best_strategy["strategy"] if compare_rows else cfg["strategy"],
        "memory_store": {
            "backend": "ephemeral_sqlite_memory_store",
            "session_scope": "playground-session",
            "turns_written": len(records),
            "access_scoped": True,
            "durable_user_memory_modified": False,
        },
        "label": (
            "Actual execution of MemoryStore, token counting, and isolation probes; "
            "vector uses offline fake embeddings; summary/graph extraction are "
            "deterministic rule-based approximations."
        ),
    }

    evidence_items = [
        evidence(
            "actual",
            "Access-scoped MemoryStore probe",
            (
                "Conversation turns were stored in an ephemeral SQLite MemoryStore "
                "and listed/searched under the caller access; foreign principal "
                "and tenant records were written and verified invisible."
            ),
            source="support_agent.platform.memory",
        ),
        evidence(
            "actual",
            "Token-budgeted context assembly",
            (
                "Context was assembled greedily under the configured token budget "
                "with real token counting and explicit dropped-item reporting."
            ),
            source="playground.memory_knowledge",
        ),
        evidence(
            "actual",
            "Vector strategy uses offline FakeEmbeddingProvider",
            (
                "Vector similarity was computed with fake-hash-v1 hashed vectors; "
                "timings and rankings are actual local execution, not neural "
                "embedding quality."
            ),
            source="support_agent.rag.embeddings",
        ),
        evidence(
            "simulated",
            "Rule-based summary and graph extraction",
            (
                "Extractive condensation and entity graph edges are deterministic "
                "teaching approximations, not LLM summarization or extraction."
            ),
            source="playground.memory_knowledge",
        ),
    ]

    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"{cfg['strategy']} selected {metrics['items_selected']} turn(s) within "
            f"{cfg['token_budget']} tokens; fact coverage {coverage_value}; "
            f"isolation probe {'passed' if probe['passed'] else 'failed'}."
        ),
        metrics=metrics,
        primary_metric=primary_metric,
        result=result_payload,
        evaluation=evaluation,
        evidence_items=evidence_items,
        trace=trace,
        debug={
            "warnings": warnings,
            "errors": [],
            "notes": list(LAB_META["notes"]),
            "details": {
                "strategy": cfg["strategy"],
                "strategies_evaluated": [row["strategy"] for row in compare_rows],
                "token_budget": cfg["token_budget"],
                "max_items": cfg["max_items"],
                "isolation_probe": probe,
                "knowledge_document_ids": list(cfg["document_ids"]),
                "expected_terms_configured": bool(expected_terms),
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
