"""Memory & State: inspect saved conversation memory and context assembly."""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from ...platform.memory import MemoryStore
from ..common import (
    as_choice,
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
from ..documents import tokenize_terms as tokenize
from ..errors import PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "memory"

STRATEGIES = ("buffer", "summary", "semantic", "vector")
ACTIONS = ("replace", "append", "read_only")
_ROLE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,19}$")

DEFAULT_TRANSCRIPT = (
    "user: We are planning the product launch for next Tuesday.\n"
    "assistant: Noted. The launch checklist owner is Priya and the demo starts at 10:00.\n"
    "user: Who approves the final pricing page?\n"
    "assistant: The finance reviewer approves pricing before the page is published.\n"
    "user: Save the launch checklist in the shared workspace."
)
DEFAULT_QUERY = "When is the launch, who owns the checklist, and who approves pricing?"

LAB_FIELDS = [
    field(
        "session_id",
        "Memory session id",
        "text",
        "studio-memory",
        help_text="Conversation memory session id, scoped to your access identity.",
    ),
    field(
        "session_action",
        "Session action",
        "select",
        "replace",
        options=options(
            [
                ("replace", "Replace this session with the transcript below"),
                ("append", "Append the transcript below to the existing session"),
                ("read_only", "Read the existing session without adding turns"),
            ]
        ),
        help_text="How the transcript interacts with saved conversation state.",
    ),
    field(
        "transcript",
        "Conversation transcript",
        "textarea",
        DEFAULT_TRANSCRIPT,
        help_text=(
            "One turn per line as 'role: content'. Stored with MemoryStore under "
            "your tenant and principal."
        ),
    ),
    field(
        "query",
        "Recall query",
        "textarea",
        DEFAULT_QUERY,
        help_text="Query used to rank conversation turns and assemble context.",
    ),
    field(
        "strategy",
        "Recall strategy",
        "select",
        "semantic",
        options=options(
            [
                ("buffer", "Most recent turns"),
                ("summary", "Deterministic condensed summary"),
                ("semantic", "MemoryStore lexical search"),
                ("vector", "Offline hash-embedding similarity"),
            ]
        ),
        help_text="Strategy used to select turns for the assembled context.",
    ),
    field(
        "max_turns",
        "Maximum turns",
        "number",
        4,
        minimum=1,
        maximum=20,
        step=1,
        help_text="Upper bound on selected turns before token budgeting.",
    ),
    field(
        "token_budget",
        "Context token budget",
        "number",
        160,
        minimum=40,
        maximum=4000,
        step=20,
        help_text="Assembled context must fit within this token budget.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="Memory & State",
    tagline="Conversations and saved state",
    description=(
        "Write conversation turns to an access-scoped persistent MemoryStore, "
        "inspect saved session state, and compare buffer, summary, lexical, and "
        "vector recall under a token budget."
    ),
    icon="clock",
    objectives=[
        "See how role/content turns are stored and scoped to your identity.",
        "Compare how recall strategies select different turns.",
        "Understand token-budgeted context assembly and dropped turns.",
        "Verify that state persists across runs for the same access identity.",
    ],
    concepts=[
        {
            "title": "Conversation state",
            "body": (
                "MemoryStore persists role/content turns per session, tenant, and "
                "principal. Other principals and tenants cannot read them."
            ),
        },
        {
            "title": "Recall strategies",
            "body": (
                "Buffer keeps recent turns, summary condenses turns, semantic uses "
                "lexical MemoryStore search, and vector ranks with offline hash embeddings."
            ),
        },
        {
            "title": "Token budgets",
            "body": (
                "Turns are added in priority order only while the assembled context "
                "fits the token budget; skipped turns are reported explicitly."
            ),
        },
    ],
    evidence_guide=[
        "Actual: MemoryStore writes/reads, token counting, and context assembly.",
        "Actual offline deterministic: vector recall uses hashed embeddings, not neural embeddings.",
        "Simulated: summary condensation is a rule-based head/tail extract, not LLM summarization.",
    ],
    capabilities=[
        "Persistent, access-scoped conversation memory sessions",
        "Replace/append/read-only session actions",
        "Buffer, summary, semantic, and vector recall",
        "Token-budgeted context assembly with dropped-turn reporting",
    ],
    notes=[
        "MemoryStore rows are isolated by tenant_id and principal_id.",
        "The vector strategy uses deterministic hash embeddings.",
        "Session state persists in the Studio SQLite database under your access fingerprint.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "semantic",
            "label": "Semantic recall",
            "description": "Lexical MemoryStore search under a token budget.",
            "config": {},
        },
        {
            "id": "buffer",
            "label": "Recent buffer",
            "description": "Keep the most recent turns regardless of query.",
            "config": {"strategy": "buffer"},
        },
        {
            "id": "read-only",
            "label": "Inspect saved state",
            "description": "Read the saved session without adding turns.",
            "config": {"session_action": "read_only"},
        },
    ],
)


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "session_id": as_str(
            merged.get("session_id"), "session_id", min_len=1, max_len=128
        ),
        "session_action": as_choice(
            merged.get("session_action"), "session_action", ACTIONS
        ),
        "transcript": as_str(
            merged.get("transcript"), "transcript", min_len=1, max_len=20_000
        ),
        "query": as_str(merged.get("query"), "query", min_len=1, max_len=2000),
        "strategy": as_choice(merged.get("strategy"), "strategy", STRATEGIES),
        "max_turns": as_int(
            merged.get("max_turns"), "max_turns", minimum=1, maximum=20
        ),
        "token_budget": as_int(
            merged.get("token_budget"), "token_budget", minimum=40, maximum=4000
        ),
    }


def _parse_transcript(text: str) -> List[Dict[str, str]]:
    turns: List[Dict[str, str]] = []
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        role = "user"
        content = line
        if ":" in line:
            prefix, remainder = line.split(":", 1)
            if _ROLE_RE.match(prefix.strip()) and remainder.strip():
                role = prefix.strip().lower()
                content = remainder.strip()
        if content:
            turns.append({"role": role, "content": content[:4000]})
        if len(turns) >= 100:
            break
    if not turns:
        raise PlaygroundValidationError(
            "transcript must contain at least one non-empty line."
        )
    return turns


def _condense(text: str, limit: int = 24) -> str:
    words = str(text or "").split()
    if len(words) <= limit:
        return " ".join(words)
    head = " ".join(words[: limit // 2])
    tail = " ".join(words[-(limit // 2) :])
    return f"{head} … {tail}"


def _select_turns(
    records: Sequence[Any],
    *,
    strategy: str,
    query: str,
    max_turns: int,
    semantic_ids: Sequence[str],
) -> Tuple[List[int], List[Dict[str, Any]]]:
    if strategy == "buffer":
        return list(range(max(0, len(records) - max_turns), len(records))), []
    if strategy == "summary":
        query_terms = set(tokenize(query))
        ranked = sorted(
            range(len(records)),
            key=lambda idx: (
                -len(query_terms & set(tokenize(records[idx].content))),
                idx,
            ),
        )
        return ranked[:max_turns], []
    if strategy == "semantic":
        by_id = {row.id: index for index, row in enumerate(records)}
        ordered = [
            by_id[item] for item in semantic_ids if item in by_id and by_id[item] < len(records)
        ]
        if not ordered:
            ordered = list(range(min(len(records), max_turns)))
        return ordered[:max_turns], []
    # vector
    embedder = _vector_embedder()
    query_vector = embedder(query)
    scored = []
    for index, record in enumerate(records):
        vector = embedder(record.content)
        similarity = sum(a * b for a, b in zip(query_vector, vector))
        scored.append((similarity, index))
    scored.sort(key=lambda item: (-item[0], item[1]))
    rows = [
        {
            "index": index,
            "similarity": round4(score),
            "role": records[index].role,
            "content": truncate(records[index].content, 120),
        }
        for score, index in scored[:max_turns]
    ]
    return [index for _score, index in scored[:max_turns]], rows


def _vector_embedder():
    from ...rag.embeddings import FakeEmbeddingProvider

    provider = FakeEmbeddingProvider(dimensions=256, model="fake-hash-v1")
    return provider.embed_query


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

    parsed = _parse_transcript(cfg["transcript"])
    if cfg["session_action"] == "read_only":
        trace.append(
            trace_step(
                "parse_transcript",
                status="warn",
                duration_ms=0.0,
                summary="Transcript parsed but not written (read_only action).",
                evidence_kind="actual",
            )
        )
    else:
        trace.append(
            trace_step(
                "parse_transcript",
                duration_ms=0.0,
                summary=f"Parsed {len(parsed)} turn(s) from the transcript.",
                evidence_kind="actual",
            )
        )

    db_path: Any = None
    if documents is not None:
        db_path = getattr(getattr(documents, "store", None), "db_path", None)
    if db_path is None:
        temporary = tempfile.TemporaryDirectory(prefix="studio-memory-")
        db_path = Path(temporary.name) / "memory.sqlite3"
    else:
        temporary = None

    store_started = time.perf_counter()
    store = MemoryStore(Path(db_path))
    removed = 0
    added = 0
    if cfg["session_action"] == "replace":
        removed = store.delete(session_id=cfg["session_id"], access=access)
        for turn in parsed:
            store.add(
                session_id=cfg["session_id"],
                access=access,
                role=turn["role"],
                content=turn["content"],
                metadata={"source": "studio_memory_tool"},
            )
            added += 1
    elif cfg["session_action"] == "append":
        for turn in parsed:
            store.add(
                session_id=cfg["session_id"],
                access=access,
                role=turn["role"],
                content=turn["content"],
                metadata={"source": "studio_memory_tool"},
            )
            added += 1
    records = store.list(
        session_id=cfg["session_id"], access=access, limit=200
    )
    store_ms = elapsed_ms(store_started)
    trace.append(
        trace_step(
            "update_and_read_memory_store",
            duration_ms=store_ms,
            summary=(
                f"Action {cfg['session_action']}: removed {removed}, added {added}, "
                f"session now holds {len(records)} turn(s)."
            ),
            evidence_kind="actual",
        )
    )
    if not records:
        warnings.append(
            "The selected memory session is empty. Use replace or append to save turns."
        )

    semantic_rows = store.search(
        cfg["query"],
        session_id=cfg["session_id"],
        access=access,
        k=max(1, int(cfg["max_turns"])),
    )
    selected_indices, vector_rows = _select_turns(
        records,
        strategy=cfg["strategy"],
        query=cfg["query"],
        max_turns=int(cfg["max_turns"]),
        semantic_ids=[row.id for row in semantic_rows],
    )

    selected: List[Dict[str, Any]] = []
    lines: List[str] = []
    dropped = 0
    for index in selected_indices:
        record = records[index]
        content = (
            _condense(record.content) if cfg["strategy"] == "summary" else record.content
        )
        line = f"{record.role}: {content}"
        candidate = "\n".join([*lines, line])
        tokens, encoding, actual_tokenizer = count_tokens(candidate)
        if tokens > int(cfg["token_budget"]):
            dropped += 1
            continue
        lines.append(line)
        selected.append(
            {
                "index": index,
                "record_id": record.id,
                "role": record.role,
                "content": content,
                "created_at": record.created_at,
                "tokens": tokens,
            }
        )
    context_text = "\n".join(lines)
    context_tokens, encoding, actual_tokenizer = count_tokens(context_text)
    if not actual_tokenizer:
        warnings.append("Tokenizer fallback was used; token counts are approximate.")
    if not selected and records:
        warnings.append(
            "No turn fit inside the configured token budget; increase token_budget."
        )

    # A live access-isolation check: another principal must not see this session.
    from ...rag.access import RetrievalAccess

    other = RetrievalAccess(
        tenant_id=access.tenant_id,
        principal_id=f"{access.principal_id[:100]}-other",
        acl_tags=tuple(access.acl_tags),
    )
    other_rows = store.list(
        session_id=cfg["session_id"], access=other, limit=20
    )
    isolation_ok = len(other_rows) == 0
    if not isolation_ok:
        warnings.append("Cross-principal isolation probe failed.")
    trace.append(
        trace_step(
            "isolation_probe",
            duration_ms=0.0,
            summary=(
                "Cross-principal isolation probe "
                + ("passed" if isolation_ok else "failed")
            ),
            evidence_kind="actual",
        )
    )

    checks = [
        {
            "name": "session_state_loaded",
            "passed": len(records) > 0,
            "detail": f"{len(records)} stored turn(s) in session {cfg['session_id']}.",
        },
        {
            "name": "context_within_token_budget",
            "passed": context_tokens <= int(cfg["token_budget"]),
            "detail": (
                f"{context_tokens} of {cfg['token_budget']} token(s) used."
            ),
        },
        {
            "name": "access_isolation_preserved",
            "passed": isolation_ok,
            "detail": (
                "A different principal could not read this conversation session."
                if isolation_ok
                else "Another principal saw this session."
            ),
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"{cfg['strategy']} assembled {len(selected)} turn(s) using "
            f"{context_tokens} tokens from {len(records)} stored turn(s)."
        ),
    )

    roles: Dict[str, int] = {}
    for record in records:
        roles[record.role] = roles.get(record.role, 0) + 1
    state_snapshot = {
        "session_id": cfg["session_id"],
        "persisted": bool(
            documents is not None
            and getattr(getattr(documents, "store", None), "db_path", None)
            is not None
        ),
        "turn_count": len(records),
        "roles": roles,
        "latest_turn_at": records[-1].created_at if records else "",
        "turns": [
            {
                "record_id": record.id,
                "role": record.role,
                "content": truncate(record.content, 160),
                "created_at": record.created_at,
            }
            for record in records[-20:]
        ],
    }
    metrics = {
        "stored_turns": len(records),
        "selected_turns": len(selected),
        "dropped_turns": dropped,
        "context_tokens": context_tokens,
        "token_budget": int(cfg["token_budget"]),
        "budget_utilization": round4(
            context_tokens / max(1, int(cfg["token_budget"]))
        ),
        "isolation_passed": isolation_ok,
        "latency_ms": elapsed_ms(started),
    }
    result_payload = {
        "session_action": cfg["session_action"],
        "session_id": cfg["session_id"],
        "state": state_snapshot,
        "strategy": cfg["strategy"],
        "query": cfg["query"],
        "context": context_text,
        "selected_turns": selected,
        "dropped_turns": dropped,
        "token_budget": int(cfg["token_budget"]),
        "token_encoding": encoding,
        "actual_tokenizer": actual_tokenizer,
        "vector_ranking": vector_rows,
        "isolation_probe": {
            "passed": isolation_ok,
            "other_principal_visible_turns": len(other_rows),
        },
        "label": (
            "Actual MemoryStore persistence and context assembly; vector uses "
            "offline hash embeddings; summary uses a deterministic rule-based "
            "condensation."
        ),
    }
    evidence_items = [
        evidence(
            "actual",
            "Access-scoped MemoryStore state",
            (
                f"Session {cfg['session_id']} holds {len(records)} turn(s) for the "
                f"caller; action {cfg['session_action']} removed {removed} and "
                f"added {added}."
            ),
            source="support_agent.platform.memory",
        ),
        evidence(
            "actual",
            "Token-budgeted context assembly",
            (
                f"Assembled {len(selected)} turn(s) in {context_tokens} token(s) "
                f"under a {cfg['token_budget']}-token budget."
            ),
            source="playground.tools.memory",
        ),
    ]
    if cfg["strategy"] == "summary":
        evidence_items.append(
            evidence(
                "simulated",
                "Rule-based summary condensation",
                "Summary memory keeps a deterministic head and tail of each turn, not an LLM summary.",
                source="playground.tools.memory",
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
    if temporary is not None:
        temporary.cleanup()
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"Session {cfg['session_id']} holds {len(records)} turn(s); "
            f"{cfg['strategy']} selected {len(selected)} turn(s) in "
            f"{context_tokens} token(s)."
        ),
        metrics=metrics,
        primary_metric={
            "key": "context_tokens",
            "label": "Assembled context tokens",
            "value": context_tokens,
            "unit": "tokens",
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
                "session_id": cfg["session_id"],
                "session_action": cfg["session_action"],
                "strategy": cfg["strategy"],
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
