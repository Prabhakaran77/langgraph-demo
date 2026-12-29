"""Execution Tracing: replay the recorded trace of a NEXUS Studio run."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Optional

from ..common import (
    as_bool,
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
from ..errors import PlaygroundNotFoundError, PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "tracing"

LAB_FIELDS = [
    field(
        "run_id",
        "Run id (optional)",
        "text",
        "",
        placeholder="pg_run_…",
        help_text=(
            "Specific run to replay. Leave empty to inspect your latest NEXUS Studio run. "
            "Runs are scoped to your access identity."
        ),
    ),
    field(
        "include_full_config",
        "Include run configuration",
        "toggle",
        True,
        help_text="Include the stored normalized configuration of the selected run.",
    ),
    field(
        "max_steps",
        "Maximum trace steps",
        "number",
        50,
        minimum=1,
        maximum=200,
        step=1,
        help_text="Upper bound on trace steps returned in the replay.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="Execution Tracing",
    tagline="Replay what happened in a run",
    description=(
        "Pick one of your recorded NEXUS Studio runs and replay its ordered "
        "execution trace, step durations, evidence labels, warnings, and final "
        "outcome. Works before any run exists by showing a labelled synthetic trace."
    ),
    icon="search",
    objectives=[
        "Inspect the ordered trace steps and measured durations of a real run.",
        "Locate slow, skipped, or failed steps and read their summaries.",
        "Connect a run back to its configuration and document lineage.",
    ],
    concepts=[
        {
            "title": "Trace steps",
            "body": (
                "Every module emits an ordered list of trace steps with name, "
                "status, measured duration, summary, and optional inputs/outputs."
            ),
        },
        {
            "title": "Evidence labels",
            "body": (
                "Steps and evidence entries are labelled actual, estimated, or "
                "simulated so a replay never upgrades what really happened."
            ),
        },
        {
            "title": "Lineage",
            "body": (
                "Runs snapshot the document versions and dataset used at execution "
                "time, making a trace reproducible."
            ),
        },
    ],
    evidence_guide=[
        "Actual: trace steps, durations, and statuses copied from your stored run result.",
        "Actual: run status, configuration, and lineage read from your access-scoped run history.",
        "Simulated: the fallback example trace shown only when you have no runs yet.",
    ],
    capabilities=[
        "Replay any caller-owned NEXUS Studio run",
        "Timeline with per-step duration and status",
        "Failure and warning inspection",
        "Document/dataset lineage display",
    ],
    notes=[
        "Runs from other principals or tenants are never visible here.",
        "Trace durations come from the original execution and are not recomputed.",
        "If you have no runs yet, a clearly labelled synthetic example trace is shown.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "latest",
            "label": "Latest run",
            "description": "Replay your most recent run.",
            "config": {},
        },
        {
            "id": "without-config",
            "label": "Trace only",
            "description": "Hide the stored configuration snapshot.",
            "config": {"include_full_config": False},
        },
    ],
)


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "run_id": as_str(
            merged.get("run_id"), "run_id", min_len=0, max_len=160
        ),
        "include_full_config": as_bool(
            merged.get("include_full_config"), "include_full_config"
        ),
        "max_steps": as_int(
            merged.get("max_steps"), "max_steps", minimum=1, maximum=200
        ),
    }


_SYNTHETIC_TRACE = [
    {
        "name": "example.resolve_documents",
        "status": "ok",
        "duration_ms": 0.4,
        "summary": "Resolved the clearly labelled synthetic sample documents.",
        "evidence_kind": "simulated",
    },
    {
        "name": "example.chunk_documents",
        "status": "ok",
        "duration_ms": 0.8,
        "summary": "Split sample text into 3 chunks.",
        "evidence_kind": "simulated",
    },
    {
        "name": "example.retrieve_chunks",
        "status": "ok",
        "duration_ms": 0.2,
        "summary": "Returned 2 ranked sample chunks.",
        "evidence_kind": "simulated",
    },
    {
        "name": "example.evaluate_checks",
        "status": "ok",
        "duration_ms": 0.0,
        "summary": "Sample trace completed.",
        "evidence_kind": "simulated",
    },
]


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

    run_store = getattr(documents, "run_store", None)
    selected: Optional[Dict[str, Any]] = None
    recent_runs: List[Dict[str, Any]] = []
    if run_store is not None:
        if cfg["run_id"]:
            selected = run_store.get_run(access, cfg["run_id"], include_result=True)
            if selected is None:
                raise PlaygroundNotFoundError("Run not found.")
        else:
            recent_runs = run_store.list_runs(
                access, limit=20, include_result=False
            )
            finished = [
                item
                for item in recent_runs
                if item.get("status") in {"succeeded", "failed", "cancelled"}
            ]
            if finished:
                selected = run_store.get_run(
                    access, finished[0]["id"], include_result=True
                )
    else:
        warnings.append(
            "Run history store is not attached; showing a labelled synthetic example trace."
        )

    if selected is None:
        warnings.append(
            "No stored runs were found for this access identity; showing a clearly "
            "labelled synthetic example trace. Execute any playground to create a real run."
        )
        steps = [
            {**step, "source": "synthetic_example"}
            for step in _SYNTHETIC_TRACE[: int(cfg["max_steps"])]
        ]
        selected_payload: Dict[str, Any] = {
            "id": "synthetic-example",
            "lab_id": "example",
            "name": "Synthetic example trace",
            "status": "succeeded",
            "summary": "Labelled synthetic example because no stored run exists.",
            "trigger": "synthetic",
            "lineage": {},
            "config": {},
            "error": "",
            "duration_ms": sum(
                float(step.get("duration_ms") or 0.0) for step in steps
            ),
            "created_at": "",
            "finished_at": "",
        }
        source = "synthetic_example"
        result: Mapping[str, Any] = {}
    else:
        result = selected.get("result") if isinstance(selected.get("result"), Mapping) else {}
        raw_steps = result.get("trace") if isinstance(result, Mapping) else []
        steps = []
        for step in (raw_steps or [])[: int(cfg["max_steps"])]:
            if isinstance(step, Mapping):
                steps.append(
                    {
                        "name": str(step.get("name") or ""),
                        "status": str(step.get("status") or "ok"),
                        "duration_ms": step.get("duration_ms"),
                        "summary": str(step.get("summary") or ""),
                        "evidence_kind": str(step.get("evidence_kind") or ""),
                        "source": "stored_run_result",
                    }
                )
        selected_payload = {
            "id": selected["id"],
            "lab_id": selected["lab_id"],
            "name": selected.get("name", ""),
            "status": selected.get("status", ""),
            "summary": selected.get("summary", ""),
            "trigger": selected.get("trigger", ""),
            "lineage": selected.get("lineage") or {},
            "config": selected.get("config", {}) if cfg["include_full_config"] else {},
            "error": selected.get("error", ""),
            "duration_ms": selected.get("duration_ms", 0.0),
            "created_at": selected.get("created_at", ""),
            "finished_at": selected.get("finished_at", ""),
            "result_summary": (
                result.get("summary", "") if isinstance(result, Mapping) else ""
            ),
            "evaluation": (
                result.get("evaluation", {}) if isinstance(result, Mapping) else {}
            ),
        }
        source = "stored_run"

    trace.append(
        trace_step(
            "resolve_run",
            duration_ms=elapsed_ms(started),
            summary=(
                f"Replaying {selected_payload['id']} "
                f"({selected_payload['lab_id']}, status={selected_payload['status']})"
            ),
            evidence_kind="actual" if source == "stored_run" else "simulated",
        )
    )

    error_steps = [step for step in steps if step.get("status") == "error"]
    warn_steps = [step for step in steps if step.get("status") == "warn"]
    timeline: List[Dict[str, Any]] = []
    cursor = 0.0
    for step in steps:
        duration = float(step.get("duration_ms") or 0.0)
        timeline.append(
            {
                **step,
                "offset_ms": round4(cursor),
                "end_ms": round4(cursor + duration),
            }
        )
        cursor += duration
    total_steps = len(steps)
    total_duration = round4(cursor)
    checks = [
        {
            "name": "run_source_resolved",
            "passed": bool(selected_payload["id"]),
            "detail": (
                f"Replaying {selected_payload['id']} from {source}."
            ),
        },
        {
            "name": "trace_has_steps",
            "passed": total_steps > 0,
            "detail": f"{total_steps} trace step(s) available.",
        },
        {
            "name": "no_error_steps",
            "passed": not error_steps,
            "detail": f"{len(error_steps)} error step(s) recorded.",
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"Replayed {total_steps} step(s) in {total_duration} ms "
            f"for {selected_payload['id']}."
        ),
    )
    if error_steps:
        warnings.append(
            f"{len(error_steps)} trace step(s) ended with error."
        )
    if warn_steps and not error_steps:
        warnings.append(f"{len(warn_steps)} trace step(s) emitted warnings.")

    result_payload = {
        "source": source,
        "run": selected_payload,
        "trace": timeline,
        "step_count": total_steps,
        "error_step_count": len(error_steps),
        "warning_step_count": len(warn_steps),
        "total_step_duration_ms": total_duration,
        "recent_runs": [
            {
                "id": item["id"],
                "lab_id": item["lab_id"],
                "status": item["status"],
                "summary": item.get("summary", ""),
                "created_at": item.get("created_at", ""),
            }
            for item in recent_runs
        ],
        "label": (
            "Actual stored run trace unavailable for replay."
            if source == "synthetic_example"
            else "Actual stored trace and run metadata from your NEXUS Studio run."
        ),
    }
    metrics = {
        "step_count": total_steps,
        "error_steps": len(error_steps),
        "warning_steps": len(warn_steps),
        "total_step_duration_ms": total_duration,
        "lineage_documents": len(
            (selected_payload.get("lineage") or {}).get("documents") or []
        ),
        "latency_ms": elapsed_ms(started),
    }
    evidence_items = [
        evidence(
            "actual" if source == "stored_run" else "simulated",
            f"Trace source: {source}",
            (
                f"Replayed run {selected_payload['id']} ({selected_payload['lab_id']}) "
                f"with {total_steps} step(s)."
            ),
            source="playground.store.playground_runs",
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
            f"Replayed {total_steps} step(s) from {selected_payload['id']} "
            f"({selected_payload['lab_id']}); status {selected_payload['status']}."
        ),
        metrics=metrics,
        primary_metric={
            "key": "step_count",
            "label": "Trace steps",
            "value": total_steps,
            "unit": "steps",
            "evidence": "actual" if source == "stored_run" else "simulated",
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
                "requested_run_id": cfg["run_id"],
                "resolved_run_id": selected_payload["id"],
                "source": source,
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
