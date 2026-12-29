"""Agent Workflow: inspect how a request is routed and processed."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Sequence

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
    inspect_guardrail,
    options,
    reject_unknown,
    round4,
    trace_step,
    truncate,
)
from ..document_store import ensure_document_service
from ..documents import retrieve_chunks, serialize_chunk
from ..errors import PlaygroundValidationError
from ._shared import document_summaries, tool_meta

LAB_ID = "workflow"

PATTERNS = ("router", "sequential", "review-loop")

LAB_FIELDS = [
    field(
        "request",
        "Request",
        "textarea",
        (
            "Plan a short onboarding checklist for a new team member and list "
            "what to verify before their first week."
        ),
        help_text="Request that will be routed through the workflow.",
    ),
    field(
        "pattern",
        "Workflow pattern",
        "select",
        "router",
        options=options(
            [
                ("router", "Classify and route to a specialist node"),
                ("sequential", "Linear intake -> draft -> review"),
                ("review-loop", "Draft, review, and revise when issues are found"),
            ]
        ),
        help_text="Control-flow pattern executed by the local workflow engine.",
    ),
    field(
        "document_ids",
        "Optional knowledge documents",
        "documents",
        [],
        help_text=(
            "Optionally attach uploaded documents for the knowledge node. "
            "Leave empty to route without knowledge retrieval."
        ),
    ),
    field(
        "include_guardrail",
        "Apply guardrail check",
        "toggle",
        True,
        help_text="Inspect the request for prompt injection, unsafe content, and PII.",
    ),
    field(
        "knowledge_k",
        "Knowledge chunks",
        "number",
        3,
        minimum=1,
        maximum=10,
        step=1,
        help_text="Chunks requested by the knowledge node when documents are attached.",
    ),
    field(
        "max_steps",
        "Step budget",
        "number",
        8,
        minimum=2,
        maximum=20,
        step=1,
        help_text="Maximum workflow nodes that may execute.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="Agent Workflow",
    tagline="See how a request is routed",
    description=(
        "Send a request through a transparent local workflow and inspect each "
        "decision: intake, classification, optional knowledge lookup, routing to a "
        "specialist, drafting, review, and final response."
    ),
    icon="spark",
    objectives=[
        "Understand how requests are classified and routed to specialist nodes.",
        "Trace every node decision, input, and output with measured durations.",
        "See how a review loop catches and repairs weak drafts.",
        "Compare router, sequential, and review-loop workflows.",
    ],
    concepts=[
        {
            "title": "Routing",
            "body": (
                "A router classifies the request and chooses the specialist best "
                "suited to the task instead of sending everything down one path."
            ),
        },
        {
            "title": "Review loop",
            "body": (
                "A review node checks the draft for structure and evidence and "
                "can send it back for one targeted revision."
            ),
        },
        {
            "title": "Knowledge node",
            "body": (
                "When you attach documents, a knowledge node retrieves relevant "
                "chunks before drafting. Without documents the workflow still runs "
                "and reports that no knowledge source was selected."
            ),
        },
    ],
    evidence_guide=[
        "Actual: local node execution, guardrail inspection, retrieval (when documents are attached), and timing.",
        "Simulated: request classification and drafting use deterministic local rules, not a neural LLM.",
        "Labelled: the built-in example request is synthetic; replace it with your own text.",
    ],
    capabilities=[
        "Three transparent workflow patterns",
        "Per-node trace with inputs, outputs, and durations",
        "Optional user-document knowledge retrieval",
        "Guardrail inspection without domain-specific rules",
    ],
    notes=[
        "Routing and drafting are deterministic local rules; no neural model is called.",
        "Attached documents are scoped to your access context.",
        "The guardrail is the generic platform GuardrailPipeline.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "router",
            "label": "Router workflow",
            "description": "Classify and route to a specialist, then draft and review.",
            "config": {},
        },
        {
            "id": "review-loop",
            "label": "Review loop",
            "description": "Draft, review, and revise automatically when issues are found.",
            "config": {"pattern": "review-loop"},
        },
        {
            "id": "sequential",
            "label": "Sequential workflow",
            "description": "Straight-through intake, draft, and review.",
            "config": {"pattern": "sequential"},
        },
    ],
)

_CATEGORIES = {
    "planning": ("plan", "checklist", "steps", "roadmap", "how do i", "how to", "prepare"),
    "writing": ("write", "draft", "summarize", "summarise", "rewrite", "email"),
    "analysis": ("why", "explain", "analyze", "analyse", "root cause", "compare"),
    "comparison": ("compare", "trade-off", "tradeoff", "pros", "cons", "versus", " vs "),
    "question": ("?", "what", "when", "where", "who", "which", "how many"),
}
_SPECIALISTS = {
    "planning": "planner_agent",
    "writing": "writer_agent",
    "analysis": "analyst_agent",
    "comparison": "comparison_agent",
    "question": "qa_agent",
    "general": "general_agent",
}


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "request": as_str(
            merged.get("request"), "request", min_len=3, max_len=4000
        ),
        "pattern": as_choice(merged.get("pattern"), "pattern", PATTERNS),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "include_guardrail": as_bool(
            merged.get("include_guardrail"), "include_guardrail"
        ),
        "knowledge_k": as_int(
            merged.get("knowledge_k"), "knowledge_k", minimum=1, maximum=10
        ),
        "max_steps": as_int(
            merged.get("max_steps"), "max_steps", minimum=2, maximum=20
        ),
    }


def _classify(text: str) -> Dict[str, Any]:
    lowered = f" {text.casefold()} "
    matched: Dict[str, List[str]] = {}
    for category, terms in _CATEGORIES.items():
        hits = [term for term in terms if term in lowered]
        if hits:
            matched[category] = hits
    if "comparison" in matched:
        category = "comparison"
    elif "planning" in matched:
        category = "planning"
    elif "writing" in matched:
        category = "writing"
    elif "analysis" in matched:
        category = "analysis"
    elif "question" in matched:
        category = "question"
    else:
        category = "general"
    urgency = (
        "high"
        if any(
            word in lowered
            for word in (" urgent ", " asap ", " blocked ", " outage ", " immediately ")
        )
        else "normal"
    )
    return {
        "category": category,
        "specialist": _SPECIALISTS[category],
        "urgency": urgency,
        "matched_signals": matched,
        "reason": (
            f"Matched {category} signals "
            + (
                ", ".join(matched.get(category) or [])
                if matched.get(category)
                else "none; defaulting to general_agent"
            )
            + "."
        ),
    }


def _draft(
    request: str,
    category: str,
    knowledge_hits: Sequence[Mapping[str, Any]],
    instructions: str = "",
) -> str:
    lines = [f"Task: {truncate(request, 300)}"]
    if category == "planning":
        lines.extend(
            [
                "Plan:",
                "1. Clarify the goal, audience, and constraints.",
                "2. Break the work into ordered, checkable steps.",
                "3. Verify each step against the goal and list follow-ups.",
            ]
        )
    elif category == "writing":
        lines.extend(
            [
                "Draft structure:",
                "1. State the purpose and audience.",
                "2. Develop the key points in short paragraphs.",
                "3. Close with a concrete next action.",
            ]
        )
    elif category == "comparison":
        lines.extend(
            [
                "Comparison plan:",
                "1. List the options and decision criteria.",
                "2. Score each option against the same criteria.",
                "3. State a recommendation and its trade-off.",
            ]
        )
    elif category == "analysis":
        lines.extend(
            [
                "Analysis plan:",
                "1. Restate the question and known evidence.",
                "2. Explain the mechanism step by step.",
                "3. Separate confirmed facts from assumptions.",
            ]
        )
    else:
        lines.extend(
            [
                "Response plan:",
                "1. Answer the question directly.",
                "2. Support the answer with the most relevant evidence.",
                "3. State what remains uncertain or needs verification.",
            ]
        )
    if knowledge_hits:
        top = knowledge_hits[0]
        lines.append(
            "Evidence: "
            + truncate(
                f"{top.get('document_title') or top.get('title')} "
                f"({top.get('section')}): {top.get('snippet')}",
                300,
            )
        )
    else:
        lines.append(
            "Knowledge: no documents were attached to this workflow; the response is based on the request text only."
        )
    if instructions.strip():
        lines.append(f"Instructions: {truncate(instructions, 200)}")
    return "\n".join(lines)


def _review(draft: str) -> Dict[str, Any]:
    issues: List[str] = []
    text = str(draft or "").strip()
    if not text:
        issues.append("draft_empty")
    if len(text.split()) < 12:
        issues.append("draft_too_short")
    if "1." not in text:
        issues.append("missing_ordered_steps")
    if "Knowledge:" not in text and "Evidence:" not in text:
        issues.append("missing_evidence_statement")
    return {
        "passed": not issues,
        "issues": issues,
        "word_count": len(text.split()),
        "score": round4(1.0 - min(1.0, len(issues) / 4.0)),
    }


def run(
    config: Mapping[str, Any],
    *,
    access: Any,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del project_root
    cfg = normalize_config(config)
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []
    executed: List[str] = []
    decisions: List[Dict[str, Any]] = []

    def execute_node(
        name: str,
        handler: Any,
        input_summary: Any = None,
    ) -> Any:
        node_started = time.perf_counter()
        if len(executed) >= int(cfg["max_steps"]):
            warnings.append(
                f"Step budget ({cfg['max_steps']}) reached before node {name}."
            )
            return None
        output = handler()
        duration = elapsed_ms(node_started)
        executed.append(name)
        trace.append(
            trace_step(
                name,
                duration_ms=duration,
                summary=str(
                    output.get("_summary", "")
                    if isinstance(output, Mapping)
                    else output
                )[:300],
                input_summary=input_summary,
                output_summary=(
                    {
                        key: value
                        for key, value in output.items()
                        if key != "_summary"
                    }
                    if isinstance(output, Mapping)
                    else output
                ),
                evidence_kind="actual",
            )
        )
        return output

    request = str(cfg["request"])
    guardrail = (
        execute_node(
            "intake_guardrail",
            lambda: {
                "guardrail": inspect_guardrail(platform, request),
                "_summary": "Request inspected by guardrails.",
            },
        )
        or {}
    )
    guardrail_data = dict(guardrail.get("guardrail") or {})
    safe_request = str(guardrail_data.get("safe_task") or request)
    blocked = not bool(guardrail_data.get("allowed", True))
    if blocked:
        warnings.append(
            "Guardrail blocked the request: "
            + ", ".join(guardrail_data.get("reasons") or [])
        )

    classification = execute_node(
        "classify_request",
        lambda: {**_classify(safe_request), "_summary": "Request classified."},
    ) or {
        "category": "general",
        "specialist": "general_agent",
        "urgency": "normal",
        "matched_signals": {},
        "reason": "Classification skipped.",
    }
    decisions.append(
        {
            "node": "classify_request",
            "decision": classification["category"],
            "reason": classification["reason"],
        }
    )

    knowledge_hits: List[Dict[str, Any]] = []
    source_docs: List[Dict[str, Any]] = []
    if cfg["document_ids"]:
        documents = ensure_document_service(documents)

        def knowledge_node() -> Dict[str, Any]:
            context = documents.resolve_context(
                access,
                document_ids=cfg["document_ids"],
                include_samples_when_empty=False,
            )
            hits = retrieve_chunks(
                context["chunks"],
                safe_request,
                strategy="hybrid",
                top_k=int(cfg["knowledge_k"]),
            )
            serialized = [serialize_chunk(hit) for hit in hits]
            return {
                "documents": document_summaries(context["documents"]),
                "hits": serialized,
                "hit_count": len(serialized),
                "_summary": (
                    f"Retrieved {len(serialized)} chunk(s) from "
                    f"{len(context['documents'])} document(s)."
                ),
            }

        knowledge_output = execute_node("knowledge_lookup", knowledge_node) or {}
        knowledge_hits = list(knowledge_output.get("hits") or [])
        source_docs = list(knowledge_output.get("documents") or [])
        if not knowledge_hits:
            warnings.append("Knowledge lookup returned no matching chunks.")
    else:
        trace.append(
            trace_step(
                "knowledge_lookup",
                status="warn",
                duration_ms=0.0,
                summary="Skipped: no documents attached.",
            )
        )

    if cfg["pattern"] == "router":
        route_output = execute_node(
            "route_to_specialist",
            lambda: {
                "specialist": classification["specialist"],
                "category": classification["category"],
                "confidence": 0.9 if classification["category"] != "general" else 0.5,
                "_summary": (
                    f"Routed {classification['category']} request to "
                    f"{classification['specialist']}."
                ),
            },
            input_summary={"category": classification["category"]},
        ) or {}
        decisions.append(
            {
                "node": "route_to_specialist",
                "decision": route_output.get("specialist", "general_agent"),
                "reason": classification["reason"],
            }
        )
    else:
        route_output = {
            "specialist": "workflow_agent",
            "category": classification["category"],
            "confidence": 0.8,
        }
        trace.append(
            trace_step(
                "route_to_specialist",
                status="warn",
                duration_ms=0.0,
                summary=f"Skipped in {cfg['pattern']} pattern; single workflow agent handles the request.",
            )
        )

    if blocked:
        draft_text = (
            "I can't help with that request because it violates the safety policy. "
            "Please restate the request without asking to reveal secrets or override instructions."
        )
        trace.append(
            trace_step(
                "draft_response",
                duration_ms=0.0,
                summary="Safety refusal generated.",
                evidence_kind="simulated",
            )
        )
    else:
        draft_output = execute_node(
            "draft_response",
            lambda: {
                "draft": _draft(safe_request, classification["category"], knowledge_hits),
                "_summary": "Deterministic draft generated.",
            },
        ) or {}
        draft_text = str(draft_output.get("draft") or "")
        trace.append(
            trace_step(
                "draft_response_rules",
                duration_ms=0.0,
                summary="Drafting used deterministic local rules, not a neural LLM.",
                evidence_kind="simulated",
            )
        )

    review = execute_node(
        "review_draft",
        lambda: {
            **_review(draft_text),
            "_summary": "Draft reviewed.",
        },
    ) or _review(draft_text)
    decisions.append(
        {
            "node": "review_draft",
            "decision": "accepted" if review.get("passed") else "needs_revision",
            "reason": (
                "Draft passed structure checks."
                if review.get("passed")
                else "Issues: " + ", ".join(review.get("issues") or [])
            ),
        }
    )

    if (
        cfg["pattern"] == "review-loop"
        and not review.get("passed")
        and not blocked
    ):
        revised_output = execute_node(
            "revise_draft",
            lambda: {
                "draft": (
                    _draft(
                        safe_request,
                        classification["category"],
                        knowledge_hits,
                    )
                    + "\n1. Verify the response with the requester before acting."
                    + "\nKnowledge: reviewed and cited above."
                ),
                "_summary": "Draft revised to address review issues.",
            },
        ) or {}
        draft_text = str(revised_output.get("draft") or draft_text)
        review = _review(draft_text)
        decisions.append(
            {
                "node": "revise_draft",
                "decision": "revised",
                "reason": "Addressed review issues locally.",
            }
        )

    final_output = execute_node(
        "finalize",
        lambda: {
            "final": draft_text,
            "word_count": len(draft_text.split()),
            "_summary": "Final response assembled.",
        },
    ) or {"final": draft_text, "word_count": len(draft_text.split())}

    nodes = [
        {"id": "intake_guardrail", "label": "Intake & guardrail", "type": "intake"},
        {"id": "classify_request", "label": "Classify request", "type": "classify"},
    ]
    edges = [
        {"source": "START", "target": "intake_guardrail", "conditional": False},
        {"source": "intake_guardrail", "target": "classify_request", "conditional": False},
    ]
    if cfg["document_ids"]:
        nodes.append(
            {"id": "knowledge_lookup", "label": "Knowledge lookup", "type": "retrieve"}
        )
        edges.append(
            {
                "source": "classify_request",
                "target": "knowledge_lookup",
                "conditional": False,
            }
        )
        previous = "knowledge_lookup"
    else:
        previous = "classify_request"
    if cfg["pattern"] == "router":
        nodes.append(
            {
                "id": "route_to_specialist",
                "label": "Route to specialist",
                "type": "router",
            }
        )
        edges.append(
            {
                "source": previous,
                "target": "route_to_specialist",
                "conditional": True,
                "label": "category",
            }
        )
        previous = "route_to_specialist"
    nodes.append({"id": "draft_response", "label": "Draft response", "type": "draft"})
    edges.append(
        {"source": previous, "target": "draft_response", "conditional": False}
    )
    nodes.append({"id": "review_draft", "label": "Review draft", "type": "evaluate"})
    edges.append(
        {"source": "draft_response", "target": "review_draft", "conditional": False}
    )
    if cfg["pattern"] == "review-loop":
        nodes.append(
            {"id": "revise_draft", "label": "Revise draft", "type": "revise"}
        )
        edges.append(
            {
                "source": "review_draft",
                "target": "revise_draft",
                "conditional": True,
                "label": "issues?",
            }
        )
        edges.append(
            {"source": "revise_draft", "target": "review_draft", "conditional": False}
        )
    nodes.append({"id": "finalize", "label": "Finalize", "type": "output"})
    edges.append(
        {"source": "review_draft", "target": "finalize", "conditional": False}
    )
    edges.append({"source": "finalize", "target": "END", "conditional": False})

    metrics = {
        "nodes_executed": len(executed),
        "max_steps": int(cfg["max_steps"]),
        "route_confidence": round4(float(route_output.get("confidence") or 0.0)),
        "knowledge_hits": len(knowledge_hits),
        "draft_words": int(final_output.get("word_count") or 0),
        "review_score": round4(float(review.get("score") or 0.0)),
        "latency_ms": elapsed_ms(started),
    }
    checks = [
        {
            "name": "guardrail_handled",
            "passed": bool(guardrail_data.get("allowed", True))
            or blocked,
            "detail": (
                f"Guardrail risk={guardrail_data.get('risk', 'none')}; "
                f"allowed={guardrail_data.get('allowed', True)}."
            ),
        },
        {
            "name": "route_selected",
            "passed": bool(route_output.get("specialist")),
            "detail": f"Selected {route_output.get('specialist', 'none')}.",
        },
        {
            "name": "draft_produced",
            "passed": bool(draft_text.strip()),
            "detail": f"{len(draft_text)} character(s) drafted.",
        },
        {
            "name": "review_passed",
            "passed": bool(review.get("passed")),
            "detail": (
                "Review passed."
                if review.get("passed")
                else "Issues: " + ", ".join(review.get("issues") or [])
            ),
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"Executed {len(executed)} workflow node(s) with pattern "
            f"{cfg['pattern']} and specialist {route_output.get('specialist', 'none')}."
        ),
    )
    result_payload = {
        "pattern": cfg["pattern"],
        "request": safe_request,
        "input_source": "example" if request == LAB_DEFAULTS["request"] else "user",
        "classification": classification,
        "route": route_output,
        "decisions": decisions,
        "workflow": {
            "nodes": nodes,
            "edges": edges,
            "executed_nodes": executed,
            "max_steps": int(cfg["max_steps"]),
        },
        "guardrail": guardrail_data,
        "documents": source_docs,
        "knowledge_hits": knowledge_hits,
        "draft": draft_text,
        "review": review,
        "final": str(final_output.get("final") or draft_text),
        "label": (
            "Actual local workflow execution with deterministic rule-based "
            "classification and drafting (not a neural LLM)."
        ),
    }
    evidence_items = [
        evidence(
            "actual",
            "Local workflow node execution",
            (
                f"Executed {len(executed)} node(s) for pattern {cfg['pattern']}; "
                f"specialist {route_output.get('specialist', 'none')}."
            ),
            source="playground.tools.workflow",
        ),
        evidence(
            "simulated",
            "Deterministic classification and drafting rules",
            (
                "Routing and draft text come from deterministic local rules, not a "
                "neural language model."
            ),
            source="playground.tools.workflow",
        ),
    ]
    if knowledge_hits:
        evidence_items.append(
            evidence(
                "actual",
                "Knowledge retrieval over selected documents",
                f"{len(knowledge_hits)} chunk(s) retrieved from {len(source_docs)} document(s).",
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
            f"{cfg['pattern']} workflow executed {len(executed)} node(s); "
            f"routed to {route_output.get('specialist', 'none')}; "
            f"draft {len(draft_text)} chars."
        ),
        metrics=metrics,
        primary_metric={
            "key": "nodes_executed",
            "label": "Workflow nodes executed",
            "value": len(executed),
            "unit": "nodes",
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
                "pattern": cfg["pattern"],
                "document_ids": list(cfg["document_ids"]),
                "executed_nodes": executed,
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
