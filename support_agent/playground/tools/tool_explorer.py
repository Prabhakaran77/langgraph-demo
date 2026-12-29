"""Tools Explorer: inspect and run a small generic local tool catalog."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from typing import Any, Dict, List, Mapping

from ..common import (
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
    tokenize_text,
    trace_step,
)
from ..errors import PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "tools"

TOOL_NAMES = (
    "text_stats",
    "word_frequency",
    "keyword_search",
    "json_inspect",
    "hash_digest",
    "token_count",
)

TOOL_CATALOG: Dict[str, Dict[str, str]] = {
    "text_stats": {
        "name": "text_stats",
        "description": "Count characters, words, sentences, and paragraphs in text.",
    },
    "word_frequency": {
        "name": "word_frequency",
        "description": "Return the most frequent content words in text.",
    },
    "keyword_search": {
        "name": "keyword_search",
        "description": "Find lines in text that contain a query keyword.",
    },
    "json_inspect": {
        "name": "json_inspect",
        "description": "Parse JSON and describe its top-level keys and structure.",
    },
    "hash_digest": {
        "name": "hash_digest",
        "description": "Compute SHA-256 and length of text for reproducibility.",
    },
    "token_count": {
        "name": "token_count",
        "description": "Tokenize text and return token count and first tokens.",
    },
}

DEFAULT_TEXT = (
    "NEXUS Studio is a domain-agnostic AI engineering playground. "
    "You can experiment with language models, retrieval, agents, memory, "
    "evaluation, security, and performance using your own data."
)

LAB_FIELDS = [
    field(
        "tool",
        "Tool",
        "select",
        "text_stats",
        options=options(
            [(name, TOOL_CATALOG[name]["description"]) for name in TOOL_NAMES]
        ),
        help_text="Local deterministic tool to execute.",
    ),
    field(
        "tool_input",
        "Input text",
        "textarea",
        DEFAULT_TEXT,
        help_text="Text passed to the selected tool.",
    ),
    field(
        "query",
        "Query (for keyword_search)",
        "text",
        "retrieval",
        help_text="Keyword or phrase used by keyword_search.",
    ),
    field(
        "top_n",
        "Top N results",
        "number",
        5,
        minimum=1,
        maximum=50,
        step=1,
        help_text="Maximum rows returned by ranked tools.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="Tools Explorer",
    tagline="Explore and execute local tools",
    description=(
        "Inspect a catalog of generic local tools, choose one, supply your own "
        "input, and see the exact arguments, raw result, and execution trace."
    ),
    icon="wrench",
    objectives=[
        "Understand the contract of a tool: name, arguments, input, and output.",
        "Run deterministic local tools on your own text or JSON.",
        "Inspect outputs and failure modes before wiring tools into an agent.",
    ],
    concepts=[
        {
            "title": "Tool contracts",
            "body": (
                "A tool is a named function with typed arguments and a structured "
                "result. Keeping arguments and outputs explicit makes an agent's "
                "actions auditable."
            ),
        },
        {
            "title": "Deterministic tools",
            "body": (
                "Every tool in this explorer is deterministic and local, so the "
                "same input always produces the same output."
            ),
        },
        {
            "title": "Explore before composing",
            "body": (
                "Running tools in isolation helps you understand their output "
                "shapes before giving them to an agent workflow."
            ),
        },
    ],
    evidence_guide=[
        "Actual: the selected local tool executes on your input and returns its real output.",
        "No live model or network call is made by any tool.",
        "Invalid input returns a structured tool error instead of fabricated output.",
    ],
    capabilities=[
        "Catalog of six local deterministic tools",
        "User-controlled text and JSON input",
        "Structured raw output plus execution trace",
        "No dependency on any chat agent or external tool registry",
    ],
    notes=[
        "Tools are intentionally small deterministic functions for exploration.",
        "Input is processed in-process and is not persisted as a durable document.",
        "Select a tool and edit the input text to see immediate local results.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "text-stats",
            "label": "Text statistics",
            "description": "Count words, sentences, and characters.",
            "config": {"tool": "text_stats"},
        },
        {
            "id": "keyword-search",
            "label": "Keyword search",
            "description": "Find lines containing a keyword.",
            "config": {"tool": "keyword_search", "query": "retrieval"},
        },
        {
            "id": "token-count",
            "label": "Token count",
            "description": "Tokenize a prompt locally.",
            "config": {"tool": "token_count"},
        },
    ],
)


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "tool": as_choice(merged.get("tool"), "tool", TOOL_NAMES),
        "tool_input": as_str(
            merged.get("tool_input"), "tool_input", min_len=1, max_len=20_000
        ),
        "query": as_str(
            merged.get("query"), "query", min_len=0, max_len=500
        ),
        "top_n": as_int(merged.get("top_n"), "top_n", minimum=1, maximum=50),
    }


def _execute_tool(
    tool: str,
    tool_input: str,
    *,
    query: str,
    top_n: int,
) -> Dict[str, Any]:
    if tool == "text_stats":
        paragraphs = [part for part in re.split(r"\n\s*\n", tool_input) if part.strip()]
        return {
            "characters": len(tool_input),
            "words": len(tool_input.split()),
            "sentences": len(re.findall(r"[.!?]+", tool_input)) or 1,
            "paragraphs": len(paragraphs),
            "lines": len(tool_input.splitlines()),
            "average_word_length": round4(
                sum(len(word) for word in tool_input.split())
                / max(1, len(tool_input.split()))
            ),
        }
    if tool == "word_frequency":
        words = [
            word
            for word in re.findall(r"[a-z0-9']+", tool_input.casefold())
            if len(word) > 2
        ]
        counts = Counter(words)
        return {
            "unique_words": len(counts),
            "top": [
                {"word": word, "count": count}
                for word, count in counts.most_common(top_n)
            ],
        }
    if tool == "keyword_search":
        if not query.strip():
            raise PlaygroundValidationError(
                "query is required for keyword_search."
            )
        needle = query.casefold()
        matches = []
        for index, line in enumerate(tool_input.splitlines(), start=1):
            if needle in line.casefold():
                matches.append(
                    {"line": index, "text": line.strip()[:300]}
                )
        return {
            "query": query,
            "match_count": len(matches),
            "matches": matches[:top_n],
            "truncated": len(matches) > top_n,
        }
    if tool == "json_inspect":
        try:
            parsed = json.loads(tool_input)
        except ValueError as exc:
            raise PlaygroundValidationError(
                "tool_input is not valid JSON."
            ) from exc
        if isinstance(parsed, Mapping):
            return {
                "kind": "object",
                "key_count": len(parsed),
                "keys": list(parsed.keys())[:top_n],
                "value_types": {
                    str(key): type(value).__name__
                    for key, value in list(parsed.items())[:top_n]
                },
            }
        if isinstance(parsed, list):
            return {
                "kind": "array",
                "length": len(parsed),
                "first_item_type": type(parsed[0]).__name__ if parsed else None,
            }
        return {"kind": type(parsed).__name__, "value": parsed}
    if tool == "hash_digest":
        return {
            "sha256": hashlib.sha256(tool_input.encode("utf-8")).hexdigest(),
            "characters": len(tool_input),
            "utf8_bytes": len(tool_input.encode("utf-8")),
        }
    if tool == "token_count":
        tokenized = tokenize_text(tool_input)
        return {
            "count": int(tokenized["count"]),
            "encoding": str(tokenized["encoding"]),
            "actual_tokenizer": bool(tokenized["actual"]),
            "fallback_reason": str(tokenized.get("fallback_reason") or ""),
            "first_tokens": tokenized["tokens"][:top_n],
        }
    raise PlaygroundValidationError(f"Unknown tool: {tool}.")


def run(
    config: Mapping[str, Any],
    *,
    access: Any,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del access, platform, project_root, documents
    cfg = normalize_config(config)
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    execute_started = time.perf_counter()
    try:
        output = _execute_tool(
            cfg["tool"],
            cfg["tool_input"],
            query=cfg["query"],
            top_n=int(cfg["top_n"]),
        )
        error = ""
        succeeded = True
    except PlaygroundValidationError as exc:
        output = {}
        error = str(getattr(exc, "detail", exc))
        succeeded = False
        warnings.append(error)
    duration = elapsed_ms(execute_started)
    trace.append(
        trace_step(
            cfg["tool"],
            status="ok" if succeeded else "error",
            duration_ms=duration,
            summary=(
                f"Executed {cfg['tool']} in {duration} ms."
                if succeeded
                else f"{cfg['tool']} failed: {error}"
            ),
            input_summary={
                "characters": len(cfg["tool_input"]),
                "query": cfg["query"],
            },
            output_summary=output if succeeded else None,
            evidence_kind="actual",
        )
    )

    checks = [
        {
            "name": "tool_selected",
            "passed": cfg["tool"] in TOOL_CATALOG,
            "detail": f"Selected tool: {cfg['tool']}.",
        },
        {
            "name": "tool_executed",
            "passed": succeeded,
            "detail": (
                "Tool returned a result."
                if succeeded
                else f"Tool error: {error}"
            ),
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"{cfg['tool']} executed locally on {len(cfg['tool_input'])} character(s)."
            if succeeded
            else f"{cfg['tool']} could not run with the supplied input."
        ),
    )
    result_payload = {
        "catalog": [dict(TOOL_CATALOG[name]) for name in TOOL_NAMES],
        "selected_tool": cfg["tool"],
        "description": TOOL_CATALOG[cfg["tool"]]["description"],
        "arguments": {
            "tool_input_characters": len(cfg["tool_input"]),
            "query": cfg["query"],
            "top_n": cfg["top_n"],
        },
        "returned_into": "tool_output",
        "tool_output": output,
        "error": error,
        "label": "Actual local deterministic tool execution.",
    }
    metrics = {
        "tools_in_catalog": len(TOOL_NAMES),
        "tool_executed": succeeded,
        "input_characters": len(cfg["tool_input"]),
        "execution_ms": duration,
        "latency_ms": elapsed_ms(started),
    }
    evidence_items = [
        evidence(
            "actual",
            f"Local tool execution: {cfg['tool']}",
            (
                f"Executed in {duration} ms over {len(cfg['tool_input'])} character(s)."
                if succeeded
                else f"Failed with: {error}"
            ),
            source="playground.tools.tool_explorer",
        )
    ]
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
            f"{cfg['tool']} executed locally in {duration} ms."
            if succeeded
            else f"{cfg['tool']} rejected the input: {error}"
        ),
        metrics=metrics,
        primary_metric={
            "key": "tool_executed",
            "label": "Tool executed",
            "value": succeeded,
            "unit": "",
            "evidence": "actual",
        },
        result=result_payload,
        evaluation=evaluation,
        evidence_items=evidence_items,
        trace=trace,
        debug={
            "warnings": warnings,
            "errors": [error] if error else [],
            "notes": list(LAB_META["notes"]),
            "details": {
                "selected_tool": cfg["tool"],
                "available_tools": list(TOOL_NAMES),
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
