"""LLM Explorer: run a prompt against local deterministic or configured providers."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Optional, Tuple

from ...platform.providers import DeterministicProvider
from ..common import (
    as_choice,
    as_document_ids,
    as_float,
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
)
from ..document_store import ensure_document_service
from ..errors import PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "llm"

BACKENDS = ("deterministic-local", "gemini-3.1-flash-lite")
BACKEND_OPTIONS = options(
    [
        ("deterministic-local", "Local deterministic provider (offline, actual)"),
        ("gemini-3.1-flash-lite", "Gemini via configured platform provider (live)"),
    ]
)

DEFAULT_PROMPT = (
    "Explain what a tokenizer does and why token counts matter for cost."
)

LAB_FIELDS = [
    field(
        "prompt",
        "Prompt",
        "textarea",
        DEFAULT_PROMPT,
        help_text="Main user prompt sent to the selected backend.",
    ),
    field(
        "system_prompt",
        "System instructions",
        "textarea",
        "",
        help_text="Optional system message prepended to the conversation.",
    ),
    field(
        "document_ids",
        "Optional context documents",
        "documents",
        [],
        help_text=(
            "Optionally append excerpts from uploaded documents to the prompt as context."
        ),
    ),
    field(
        "backend",
        "Backend",
        "select",
        "deterministic-local",
        options=BACKEND_OPTIONS,
        help_text=(
            "The local deterministic provider works offline. Gemini is only called "
            "when credentials and the live-provider opt-in are configured."
        ),
    ),
    field(
        "max_tokens",
        "Max output tokens",
        "number",
        160,
        minimum=1,
        maximum=1024,
        step=1,
        help_text="Maximum tokens the provider may generate.",
    ),
    field(
        "temperature",
        "Temperature",
        "number",
        0.2,
        minimum=0.0,
        maximum=2.0,
        step=0.1,
        help_text="Sampling temperature passed to the provider.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="LLM Explorer",
    tagline="Prompts, models, and generation",
    description=(
        "Experiment with prompts, system instructions, optional document context, "
        "and model settings. The offline deterministic provider always works; a "
        "configured live provider is used only when available and explicitly selected."
    ),
    icon="spark",
    objectives=[
        "Compare prompt and system-instruction changes with token counts.",
        "See the exact backend used and any labelled fallback reason.",
        "Inspect how document excerpts enter the prompt context.",
    ],
    concepts=[
        {
            "title": "Prompt vs system instructions",
            "body": (
                "System instructions set behaviour for the whole conversation, "
                "while the user prompt carries the specific request."
            ),
        },
        {
            "title": "Deterministic local provider",
            "body": (
                "The offline provider returns a reproducible local response so "
                "you can test prompt plumbing without credentials or network access."
            ),
        },
        {
            "title": "Live providers",
            "body": (
                "A live provider is only called when it is configured and available. "
                "Otherwise the response falls back explicitly and reports why."
            ),
        },
    ],
    evidence_guide=[
        "Actual: local provider response, token counts, latency, and provider registry state.",
        "Labelled: any fallback from a requested live model to the local provider is explicit.",
        "Estimated: cost is computed from configured model pricing only when a model spec is available.",
    ],
    capabilities=[
        "Prompt, system instructions, max tokens, temperature",
        "Optional uploaded document context",
        "Available model catalog from the runtime provider registry",
        "Explicit local fallback with visible reason",
    ],
    notes=[
        "The deterministic local provider is not a neural language model.",
        "Live provider calls require configuration and ALLOW_LIVE_PROVIDER_CALLS=1.",
        "Token counts use tiktoken when available, otherwise a labelled whitespace fallback.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "offline-prompt",
            "label": "Offline prompt",
            "description": "Run the prompt through the deterministic local provider.",
            "config": {},
        },
        {
            "id": "gemini",
            "label": "Gemini when available",
            "description": "Request Gemini with clear fallback if unavailable.",
            "config": {"backend": "gemini-3.1-flash-lite"},
        },
    ],
)


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "prompt": as_str(merged.get("prompt"), "prompt", min_len=1, max_len=8000),
        "system_prompt": as_str(
            merged.get("system_prompt"), "system_prompt", min_len=0, max_len=4000
        ),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "backend": as_choice(merged.get("backend"), "backend", BACKENDS),
        "max_tokens": as_int(
            merged.get("max_tokens"), "max_tokens", minimum=1, maximum=1024
        ),
        "temperature": as_float(
            merged.get("temperature"),
            "temperature",
            minimum=0.0,
            maximum=2.0,
        ),
    }


def _catalog(platform: Any) -> List[Dict[str, Any]]:
    providers = getattr(platform, "providers", None) if platform is not None else None
    if providers is None:
        return [
            {
                "name": "deterministic-local",
                "provider": "deterministic",
                "available": True,
                "source": "built-in",
            }
        ]
    try:
        rows = []
        for item in providers.public():
            if not isinstance(item, Mapping):
                continue
            rows.append(
                {
                    "name": str(item.get("name") or ""),
                    "provider": str(item.get("provider") or ""),
                    "available": bool(item.get("available")),
                    "context_window": item.get("context_window"),
                    "input_cost_per_1k": item.get("input_cost_per_1k"),
                    "output_cost_per_1k": item.get("output_cost_per_1k"),
                    "source": "runtime_registry",
                }
            )
        return rows
    except Exception:  # noqa: BLE001
        return [
            {
                "name": "deterministic-local",
                "provider": "deterministic",
                "available": True,
                "source": "built-in",
            }
        ]


def _call_live_provider(
    platform: Any,
    *,
    model: str,
    messages: List[Dict[str, str]],
    max_tokens: int,
    temperature: float,
) -> Tuple[Optional[Dict[str, Any]], str]:
    providers = getattr(platform, "providers", None) if platform is not None else None
    if providers is None:
        return None, "Platform provider registry is not configured."
    try:
        available = {spec.name for spec in providers.available_models()}
    except Exception as exc:  # noqa: BLE001
        return None, f"Provider availability check failed ({type(exc).__name__})."
    if model not in available:
        return None, (
            f"Model {model} is not available in this runtime "
            "(missing credentials/live opt-in or provider)."
        )
    started = time.perf_counter()
    try:
        response = providers.complete(
            model,
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
        )
    except Exception as exc:  # noqa: BLE001
        return None, f"Provider call failed ({type(exc).__name__})."
    return (
        {
            "text": str(response.text or ""),
            "provider": str(response.provider or ""),
            "model": str(response.model or model),
            "input_tokens": int(response.input_tokens or 0),
            "output_tokens": int(response.output_tokens or 0),
            "cost_usd": float(getattr(response, "cost_usd", 0.0) or 0.0),
            "latency_ms": round4(response.latency_ms),
            "wall_ms": elapsed_ms(started),
            "actual": True,
        },
        "",
    )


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

    context_text = ""
    source_documents: List[Dict[str, Any]] = []
    if cfg["document_ids"]:
        documents = ensure_document_service(documents)
        context = documents.resolve_context(
            access,
            document_ids=cfg["document_ids"],
            include_samples_when_empty=False,
        )
        source_documents = [
            {
                "id": doc["id"],
                "filename": doc["filename"],
                "title": doc["title"],
                "version": doc.get("version"),
            }
            for doc in context["documents"]
        ]
        context_text = "\n\n".join(
            str(doc.get("text") or "")[:6000] for doc in context["documents"]
        )
        trace.append(
            trace_step(
                "load_context_documents",
                duration_ms=0.0,
                summary=(
                    f"Loaded {len(source_documents)} document(s) as prompt context "
                    f"({len(context_text)} chars)."
                ),
                evidence_kind="actual",
            )
        )

    prompt_tokens, token_encoding, tokenizer_actual = count_tokens(cfg["prompt"])
    system_tokens, _, _ = count_tokens(cfg["system_prompt"])
    context_tokens, _, _ = count_tokens(context_text)
    trace.append(
        trace_step(
            "tokenize_prompt",
            duration_ms=0.0,
            summary=(
                f"{prompt_tokens} prompt token(s), {system_tokens} system token(s), "
                f"{context_tokens} context token(s) via {token_encoding}."
            ),
            evidence_kind="actual",
        )
    )
    if not tokenizer_actual:
        warnings.append("Tokenizer fallback was used; token counts are approximate.")

    messages: List[Dict[str, str]] = []
    if cfg["system_prompt"]:
        messages.append({"role": "system", "content": cfg["system_prompt"]})
    user_content = cfg["prompt"]
    if context_text:
        user_content = (
            "Use the following document context when it is relevant:\n\n"
            + context_text[:8000]
            + "\n\nRequest: "
            + cfg["prompt"]
        )
    messages.append({"role": "user", "content": user_content})

    requested = cfg["backend"]
    effective = requested
    fallback_reason = ""
    provider_info: Optional[Dict[str, Any]] = None
    used_actual_provider = False

    if requested == "deterministic-local":
        provider_started = time.perf_counter()
        provider = DeterministicProvider(prefix="Local deterministic response")
        response = provider.complete(
            messages,
            model="deterministic-local",
            max_tokens=int(cfg["max_tokens"]),
            temperature=float(cfg["temperature"]),
        )
        provider_info = {
            "text": str(response.text or ""),
            "provider": str(response.provider),
            "model": str(response.model),
            "input_tokens": int(response.input_tokens or 0),
            "output_tokens": int(response.output_tokens or 0),
            "cost_usd": 0.0,
            "latency_ms": round4(response.latency_ms),
            "wall_ms": elapsed_ms(provider_started),
            "actual": True,
        }
        used_actual_provider = True
        trace.append(
            trace_step(
                "generate_with_deterministic_provider",
                duration_ms=elapsed_ms(provider_started),
                summary=(
                    f"Local deterministic provider returned "
                    f"{len(str(response.text or ''))} characters."
                ),
                evidence_kind="actual",
            )
        )
    else:
        provider_started = time.perf_counter()
        provider_info, fallback_reason = _call_live_provider(
            platform,
            model=requested,
            messages=messages,
            max_tokens=int(cfg["max_tokens"]),
            temperature=float(cfg["temperature"]),
        )
        if provider_info is not None:
            used_actual_provider = True
            trace.append(
                trace_step(
                    "generate_with_live_provider",
                    duration_ms=elapsed_ms(provider_started),
                    summary=(
                        f"Actual provider {provider_info['provider']} "
                        f"returned {provider_info['output_tokens']} output token(s)."
                    ),
                    evidence_kind="actual",
                )
            )
        else:
            warnings.append(fallback_reason)
            effective = "deterministic-local"
            provider = DeterministicProvider(prefix="Local deterministic response")
            response = provider.complete(
                messages,
                model="deterministic-local",
                max_tokens=int(cfg["max_tokens"]),
                temperature=float(cfg["temperature"]),
            )
            provider_info = {
                "text": str(response.text or ""),
                "provider": str(response.provider),
                "model": str(response.model),
                "input_tokens": int(response.input_tokens or 0),
                "output_tokens": int(response.output_tokens or 0),
                "cost_usd": 0.0,
                "latency_ms": round4(response.latency_ms),
                "wall_ms": elapsed_ms(provider_started),
                "actual": True,
            }
            trace.append(
                trace_step(
                    "generate_with_live_provider",
                    status="warn",
                    duration_ms=elapsed_ms(provider_started),
                    summary=(
                        "Requested live provider unavailable; fell back to the "
                        "labelled deterministic local provider."
                    ),
                    details={"requested_backend": requested},
                    evidence_kind="actual",
                )
            )

    text = str((provider_info or {}).get("text") or "")
    output_tokens = int((provider_info or {}).get("output_tokens") or 0)
    if output_tokens <= 0:
        output_tokens = count_tokens(text)[0]
    input_tokens = int(
        (provider_info or {}).get("input_tokens")
        or (prompt_tokens + system_tokens + context_tokens)
    )
    cost = float((provider_info or {}).get("cost_usd") or 0.0)
    catalog = _catalog(platform)
    checks = [
        {
            "name": "prompt_tokenized",
            "passed": prompt_tokens > 0,
            "detail": f"{prompt_tokens} prompt token(s) via {token_encoding}.",
        },
        {
            "name": "response_non_empty",
            "passed": bool(text.strip()),
            "detail": f"{len(text)} character(s) returned.",
        },
        {
            "name": "provider_resolved",
            "passed": bool((provider_info or {}).get("provider")),
            "detail": f"Effective backend: {effective}.",
        },
        {
            "name": "requested_backend_or_labelled_fallback",
            "passed": requested == effective or bool(fallback_reason),
            "detail": (
                f"Requested {requested}, effective {effective}."
                if requested != effective
                else f"Requested backend {requested} used."
            ),
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"{effective} returned {len(text)} character(s) "
            f"({output_tokens} output token(s))."
        ),
    )
    metrics = {
        "prompt_tokens": prompt_tokens,
        "system_tokens": system_tokens,
        "context_tokens": context_tokens,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "cost_usd": round4(cost),
        "latency_ms": elapsed_ms(started),
        "provider_latency_ms": float((provider_info or {}).get("latency_ms") or 0.0),
        "provider_actual": used_actual_provider,
    }
    result_payload = {
        "requested_backend": requested,
        "effective_backend": effective,
        "fallback_reason": fallback_reason,
        "system_prompt": cfg["system_prompt"],
        "prompt": cfg["prompt"],
        "source_documents": source_documents,
        "response": text,
        "provider": {
            "provider": (provider_info or {}).get("provider", ""),
            "model": (provider_info or {}).get("model", ""),
            "actual": used_actual_provider,
            "fallback_reason": fallback_reason,
            "label": (
                "Actual provider call"
                if requested == effective
                else "Labelled fallback to deterministic local provider"
            ),
        },
        "tokens": {
            "prompt": prompt_tokens,
            "system": system_tokens,
            "context": context_tokens,
            "input": input_tokens,
            "output": output_tokens,
            "encoding": token_encoding,
            "actual_tokenizer": tokenizer_actual,
        },
        "cost": {
            "usd": round4(cost),
            "evidence": "actual" if cost > 0 else "estimated",
            "note": (
                "Cost is computed from runtime model pricing when a live model spec "
                "is available; local deterministic responses cost 0."
            ),
        },
        "model_catalog": catalog,
        "label": (
            "Actual provider execution; local deterministic provider is not a "
            "neural language model."
        ),
    }
    evidence_items = [
        evidence(
            "actual",
            f"Provider execution: {(provider_info or {}).get('provider', effective)}",
            (
                f"Model {(provider_info or {}).get('model', effective)} returned "
                f"{output_tokens} output token(s)."
            ),
            source=(
                "platform.providers"
                if requested == effective and requested != "deterministic-local"
                else "platform.providers.DeterministicProvider"
            ),
        ),
        evidence(
            "actual",
            f"Tokenizer run: {token_encoding}",
            (
                f"Measured {prompt_tokens} prompt token(s) locally."
                if tokenizer_actual
                else "Fallback regex tokenizer; tiktoken was unavailable."
            ),
            source="tiktoken" if tokenizer_actual else "fallback",
        ),
    ]
    if fallback_reason:
        evidence_items.append(
            evidence(
                "actual",
                "Labelled live-provider fallback",
                fallback_reason,
                source="platform.providers",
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
            f"{effective} returned {len(text)} character(s) for "
            f"{prompt_tokens} prompt token(s) in {elapsed_ms(started)} ms."
        ),
        metrics=metrics,
        primary_metric={
            "key": "output_tokens",
            "label": "Output tokens",
            "value": output_tokens,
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
                "requested_backend": requested,
                "effective_backend": effective,
                "document_ids": list(cfg["document_ids"]),
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
