"""Cost & Performance: latency, usage, and cost analytics from your rows."""

from __future__ import annotations

import json
import math
import time
from typing import Any, Dict, List, Mapping, Sequence

from ..common import (
    as_float,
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
from ..errors import PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "analytics"

DEFAULT_USAGE_ROWS = json.dumps(
    [
        {
            "model": "deterministic-local",
            "requests": 12,
            "input_tokens": 2400,
            "output_tokens": 900,
            "latency_ms": 45.0,
        },
        {
            "model": "gemini-3.1-flash-lite",
            "requests": 4,
            "input_tokens": 1800,
            "output_tokens": 600,
            "latency_ms": 380.0,
        },
        {
            "model": "gemini-3.1-flash-lite",
            "requests": 2,
            "input_tokens": 900,
            "output_tokens": 400,
            "latency_ms": 720.0,
        },
    ],
    indent=2,
)

LAB_FIELDS = [
    field(
        "usage_rows",
        "Usage rows (JSON array or CSV lines)",
        "textarea",
        DEFAULT_USAGE_ROWS,
        help_text=(
            "Each row needs model, requests, input_tokens, output_tokens, latency_ms. "
            "The default rows are a clearly labelled synthetic example."
        ),
    ),
    field(
        "input_cost_per_1k",
        "Input cost per 1K tokens (USD)",
        "number",
        0.0005,
        minimum=0.0,
        maximum=100.0,
        step=0.0001,
        help_text=(
            "Assumed input price used when the runtime has no configured model spec."
        ),
    ),
    field(
        "output_cost_per_1k",
        "Output cost per 1K tokens (USD)",
        "number",
        0.0015,
        minimum=0.0,
        maximum=100.0,
        step=0.0001,
        help_text=(
            "Assumed output price used when the runtime has no configured model spec."
        ),
    ),
    field(
        "latency_budget_ms",
        "Latency budget (ms)",
        "number",
        500,
        minimum=1,
        maximum=60_000,
        step=10,
        help_text="Rows above this average latency are flagged as over budget.",
    ),
    field(
        "min_latency_compliance",
        "Minimum latency compliance ratio",
        "number",
        0.8,
        minimum=0.0,
        maximum=1.0,
        step=0.05,
        help_text="Release-style threshold for the share of requests within the latency budget.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="Cost & Performance",
    tagline="Latency, usage, and cost",
    description=(
        "Analyze your own usage rows to compare latency, token volume, cost per "
        "request, and cost per 1K tokens across models. Uses runtime model pricing "
        "when configured and clearly labels assumed pricing otherwise."
    ),
    icon="info",
    objectives=[
        "Aggregate requests, tokens, latency percentiles, and cost by model.",
        "Spot rows that exceed a latency budget or cost threshold.",
        "Separate configured model pricing from user-supplied price assumptions.",
    ],
    concepts=[
        {
            "title": "Latency percentiles",
            "body": (
                "An average hides tail delays. p50 and p95 latency show the typical "
                "request and the slow tail."
            ),
        },
        {
            "title": "Token cost",
            "body": (
                "Cost is estimated as input tokens / 1000 * input price plus output "
                "tokens / 1000 * output price for each row."
            ),
        },
        {
            "title": "Pricing sources",
            "body": (
                "If the runtime provider registry exposes a matching model, its "
                "configured prices are used. Otherwise the prices you type in the "
                "form are used and labelled as assumptions."
            ),
        },
    ],
    evidence_guide=[
        "Actual: arithmetic over your supplied usage rows and measured module runtime.",
        "Estimated: cost figures computed from token counts and price assumptions.",
        "Labelled: the default usage rows are a synthetic example, not chat traffic.",
    ],
    capabilities=[
        "JSON or CSV-like usage row parsing",
        "Per-model latency p50/p95, token counts, and cost breakdown",
        "Configurable price assumptions and latency budget",
        "Explicit pricing source labels",
    ],
    notes=[
        "Cost figures are estimates from token counts and pricing, not invoices.",
        "The default usage rows are synthetic example data.",
        "No chat traces or platform usage metrics are read by this module.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "default-example",
            "label": "Synthetic example",
            "description": "Three clearly synthetic usage rows across two models.",
            "config": {},
        },
        {
            "id": "tight-budget",
            "label": "Strict latency budget",
            "description": "Flag anything above 200 ms.",
            "config": {"latency_budget_ms": 200},
        },
    ],
)


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "usage_rows": as_str(
            merged.get("usage_rows"), "usage_rows", min_len=1, max_len=50_000
        ),
        "input_cost_per_1k": as_float(
            merged.get("input_cost_per_1k"),
            "input_cost_per_1k",
            minimum=0.0,
            maximum=100.0,
        ),
        "output_cost_per_1k": as_float(
            merged.get("output_cost_per_1k"),
            "output_cost_per_1k",
            minimum=0.0,
            maximum=100.0,
        ),
        "latency_budget_ms": as_float(
            merged.get("latency_budget_ms"),
            "latency_budget_ms",
            minimum=1.0,
            maximum=60_000.0,
        ),
        "min_latency_compliance": as_float(
            merged.get("min_latency_compliance"),
            "min_latency_compliance",
            minimum=0.0,
            maximum=1.0,
        ),
    }


def _parse_rows(raw: str) -> List[Dict[str, Any]]:
    text = str(raw or "").strip()
    parsed: Any
    if text.startswith("[") or text.startswith("{"):
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise PlaygroundValidationError(
                "usage_rows is not valid JSON."
            ) from exc
        if isinstance(parsed, Mapping):
            parsed = parsed.get("rows") or parsed.get("usage") or [parsed]
    else:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines and "model" in lines[0].casefold() and "," in lines[0]:
            lines = lines[1:]
        parsed = []
        for line in lines:
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 5:
                raise PlaygroundValidationError(
                    "CSV usage rows need: model, requests, input_tokens, output_tokens, latency_ms."
                )
            parsed.append(
                {
                    "model": parts[0],
                    "requests": parts[1],
                    "input_tokens": parts[2],
                    "output_tokens": parts[3],
                    "latency_ms": parts[4],
                }
            )
    if not isinstance(parsed, list) or not parsed:
        raise PlaygroundValidationError(
            "usage_rows must contain at least one usage row."
        )
    rows: List[Dict[str, Any]] = []
    for index, row in enumerate(parsed, start=1):
        if not isinstance(row, Mapping):
            raise PlaygroundValidationError(
                f"usage row #{index} must be an object."
            )
        model = str(row.get("model") or "unknown").strip() or "unknown"
        try:
            requests = int(row.get("requests", 1))
            input_tokens = int(row.get("input_tokens", 0))
            output_tokens = int(row.get("output_tokens", 0))
            latency_ms = float(row.get("latency_ms", 0.0))
        except (TypeError, ValueError) as exc:
            raise PlaygroundValidationError(
                f"usage row #{index} has invalid numeric values."
            ) from exc
        if requests < 1:
            raise PlaygroundValidationError(
                f"usage row #{index} requests must be >= 1."
            )
        if input_tokens < 0 or output_tokens < 0 or latency_ms < 0:
            raise PlaygroundValidationError(
                f"usage row #{index} values must be non-negative."
            )
        rows.append(
            {
                "model": model[:120],
                "requests": requests,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "latency_ms": round4(latency_ms),
            }
        )
    if len(rows) > 200:
        raise PlaygroundValidationError("At most 200 usage rows are allowed.")
    return rows


def _percentile(values: Sequence[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    index = int(math.ceil(percentile / 100.0 * len(ordered))) - 1
    index = max(0, min(len(ordered) - 1, index))
    return round4(ordered[index])


def _runtime_pricing(platform: Any) -> Dict[str, Dict[str, float]]:
    pricing: Dict[str, Dict[str, float]] = {}
    providers = getattr(platform, "providers", None) if platform is not None else None
    if providers is None:
        return pricing
    try:
        for item in providers.public():
            if not isinstance(item, Mapping):
                continue
            name = str(item.get("name") or "")
            if not name:
                continue
            input_price = item.get("input_cost_per_1k")
            output_price = item.get("output_cost_per_1k")
            if input_price is None and output_price is None:
                continue
            pricing[name] = {
                "input_cost_per_1k": float(input_price or 0.0),
                "output_cost_per_1k": float(output_price or 0.0),
            }
    except Exception:  # noqa: BLE001 - pricing lookup is best-effort
        return {}
    return pricing


def run(
    config: Mapping[str, Any],
    *,
    access: Any,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del access, project_root, documents
    cfg = normalize_config(config)
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    parse_started = time.perf_counter()
    rows = _parse_rows(cfg["usage_rows"])
    trace.append(
        trace_step(
            "parse_usage_rows",
            duration_ms=elapsed_ms(parse_started),
            summary=f"Parsed {len(rows)} usage row(s).",
            evidence_kind="actual",
        )
    )

    runtime_pricing = _runtime_pricing(platform)
    is_default_example = cfg["usage_rows"].strip() == DEFAULT_USAGE_ROWS.strip()
    if is_default_example:
        warnings.append(
            "No usage rows were supplied; using the clearly labelled synthetic example rows."
        )

    computed_started = time.perf_counter()
    enriched: List[Dict[str, Any]] = []
    for row in rows:
        pricing = runtime_pricing.get(row["model"])
        if pricing is not None:
            input_price = float(pricing["input_cost_per_1k"])
            output_price = float(pricing["output_cost_per_1k"])
            pricing_source = "configured_model_spec"
        else:
            input_price = float(cfg["input_cost_per_1k"])
            output_price = float(cfg["output_cost_per_1k"])
            pricing_source = "user_assumption"
        cost = (
            row["input_tokens"] / 1000.0 * input_price
            + row["output_tokens"] / 1000.0 * output_price
        )
        total_tokens = row["input_tokens"] + row["output_tokens"]
        enriched.append(
            {
                **row,
                "total_tokens": total_tokens,
                "input_cost_per_1k": input_price,
                "output_cost_per_1k": output_price,
                "pricing_source": pricing_source,
                "cost_usd": round4(cost),
                "cost_per_request_usd": round4(cost / max(1, row["requests"])),
                "tokens_per_request": round4(
                    total_tokens / max(1, row["requests"])
                ),
                "over_latency_budget": row["latency_ms"]
                > float(cfg["latency_budget_ms"]),
            }
        )
    trace.append(
        trace_step(
            "compute_cost_and_latency",
            duration_ms=elapsed_ms(computed_started),
            summary=(
                f"Computed cost and latency for {len(enriched)} row(s) using "
                f"{len(runtime_pricing)} configured model price(s)."
            ),
            evidence_kind="estimated",
        )
    )

    by_model: Dict[str, Dict[str, Any]] = {}
    for row in enriched:
        bucket = by_model.setdefault(
            row["model"],
            {
                "model": row["model"],
                "requests": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
                "latencies": [],
                "pricing_sources": set(),
                "rows": 0,
            },
        )
        bucket["requests"] += row["requests"]
        bucket["input_tokens"] += row["input_tokens"]
        bucket["output_tokens"] += row["output_tokens"]
        bucket["total_tokens"] += row["total_tokens"]
        bucket["cost_usd"] = round4(bucket["cost_usd"] + row["cost_usd"])
        bucket["latencies"].append(row["latency_ms"])
        bucket["pricing_sources"].add(row["pricing_source"])
        bucket["rows"] += 1
    model_breakdown: List[Dict[str, Any]] = []
    for model, bucket in sorted(by_model.items()):
        latencies = list(bucket.pop("latencies"))
        sources = sorted(bucket.pop("pricing_sources"))
        bucket.update(
            {
                "avg_latency_ms": round4(sum(latencies) / max(1, len(latencies))),
                "p50_latency_ms": _percentile(latencies, 50),
                "p95_latency_ms": _percentile(latencies, 95),
                "max_latency_ms": round4(max(latencies) if latencies else 0.0),
                "cost_per_1k_tokens_usd": round4(
                    bucket["cost_usd"] / max(1, bucket["total_tokens"]) * 1000.0
                ),
                "cost_per_request_usd": round4(
                    bucket["cost_usd"] / max(1, bucket["requests"])
                ),
                "pricing_sources": sources,
            }
        )
        model_breakdown.append(bucket)
    model_breakdown.sort(key=lambda item: (-float(item["cost_usd"]), item["model"]))

    all_requests = sum(row["requests"] for row in enriched)
    total_input = sum(row["input_tokens"] for row in enriched)
    total_output = sum(row["output_tokens"] for row in enriched)
    total_tokens = total_input + total_output
    total_cost = round4(sum(row["cost_usd"] for row in enriched))
    over_budget = [row for row in enriched if row["over_latency_budget"]]
    over_budget_requests = sum(row["requests"] for row in over_budget)
    within_budget_requests = all_requests - over_budget_requests
    compliance = round4(within_budget_requests / max(1, all_requests))
    row_latencies_weighted = [
        latency
        for row in enriched
        for latency in [row["latency_ms"]] * row["requests"]
    ]
    avg_latency = round4(sum(row_latencies_weighted) / max(1, len(row_latencies_weighted)))
    p95_latency = _percentile(row_latencies_weighted, 95)
    estimated_rps = round4(
        1000.0 / avg_latency if avg_latency > 0 else 0.0
    )

    if over_budget:
        warnings.append(
            f"{len(over_budget)} usage row(s) exceeded the {cfg['latency_budget_ms']} ms latency budget."
        )

    checks = [
        {
            "name": "usage_rows_parsed",
            "passed": len(enriched) > 0,
            "detail": f"{len(enriched)} row(s) parsed.",
        },
        {
            "name": "latency_compliance_meets_threshold",
            "passed": compliance >= float(cfg["min_latency_compliance"]),
            "detail": (
                f"{compliance} of requests within {cfg['latency_budget_ms']} ms "
                f"(threshold {cfg['min_latency_compliance']})."
            ),
        },
        {
            "name": "cost_estimate_computed",
            "passed": total_cost >= 0.0 and total_tokens > 0,
            "detail": (
                f"Estimated cost ${total_cost:.4f} over {total_tokens} token(s)."
            ),
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"{all_requests} request(s), {total_tokens} token(s), "
            f"estimated ${total_cost:.4f}; latency compliance {compliance}."
        ),
    )

    metrics = {
        "rows": len(enriched),
        "requests": all_requests,
        "input_tokens": total_input,
        "output_tokens": total_output,
        "total_tokens": total_tokens,
        "estimated_cost_usd": total_cost,
        "avg_latency_ms": avg_latency,
        "p95_latency_ms": p95_latency,
        "latency_compliance": compliance,
        "latency_budget_ms": float(cfg["latency_budget_ms"]),
        "estimated_max_rps": estimated_rps,
        "over_budget_rows": len(over_budget),
        "models": len(model_breakdown),
        "latency_ms": elapsed_ms(started),
    }
    result_payload = {
        "input_source": "synthetic_example" if is_default_example else "user_rows",
        "synthetic": is_default_example,
        "rows": enriched,
        "by_model": model_breakdown,
        "totals": {
            "rows": len(enriched),
            "requests": all_requests,
            "input_tokens": total_input,
            "output_tokens": total_output,
            "total_tokens": total_tokens,
            "estimated_cost_usd": total_cost,
            "avg_latency_ms": avg_latency,
            "p95_latency_ms": p95_latency,
            "latency_compliance": compliance,
            "estimated_max_rps": estimated_rps,
        },
        "pricing": {
            "runtime_models_found": sorted(runtime_pricing),
            "default_assumption_input_per_1k": float(cfg["input_cost_per_1k"]),
            "default_assumption_output_per_1k": float(cfg["output_cost_per_1k"]),
            "note": (
                "Configured model pricing is used where a matching runtime model "
                "exists; otherwise your price assumptions are used and labelled."
            ),
        },
        "failures": [
            {
                "model": row["model"],
                "reason": "latency_over_budget",
                "latency_ms": row["latency_ms"],
                "budget_ms": float(cfg["latency_budget_ms"]),
                "requests": row["requests"],
            }
            for row in over_budget
        ],
        "label": (
            "Actual arithmetic over supplied usage rows; cost is an estimate from "
            "token counts and configured or assumed pricing."
        ),
    }
    evidence_items = [
        evidence(
            "actual",
            "Local usage aggregation",
            (
                f"Aggregated {len(enriched)} row(s) / {all_requests} request(s) "
                f"in {elapsed_ms(started)} ms."
            ),
            source="playground.tools.analytics",
        ),
        evidence(
            "estimated",
            "Cost estimates",
            (
                f"Estimated ${total_cost:.4f} from {total_tokens} token(s); "
                "configured model prices are used when available, otherwise user "
                "assumptions are labelled."
            ),
            source="playground.tools.analytics",
        ),
    ]
    if is_default_example:
        evidence_items.append(
            evidence(
                "simulated",
                "Synthetic example usage rows",
                "No usage rows were supplied; the labelled synthetic example rows were used.",
                source="playground.tools.analytics",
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
            f"Analyzed {len(enriched)} usage row(s): {all_requests} request(s), "
            f"{total_tokens} token(s), estimated ${total_cost:.4f}, "
            f"avg latency {avg_latency} ms."
        ),
        metrics=metrics,
        primary_metric={
            "key": "estimated_cost_usd",
            "label": "Estimated total cost",
            "value": total_cost,
            "unit": "USD",
            "evidence": "estimated",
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
                "rows_parsed": len(enriched),
                "runtime_pricing_models": sorted(runtime_pricing),
                "latency_budget_ms": float(cfg["latency_budget_ms"]),
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
