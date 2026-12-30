"""Lab 1 - LLM Internals & Inference.

Real local tokenization (tiktoken when installed), an explicitly labelled toy
n-gram probability/sampling simulator, optional actual provider execution when
configured, and formula-based KV-cache/FLOP estimates.
"""

from __future__ import annotations

import math
import random
import re
import time
from collections import Counter, defaultdict
from typing import Any, Dict, List, Mapping, Optional, Tuple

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
    stable_seed,
    tokenize_text,
    trace_step,
)
from ..document_store import ensure_document_service
from ..errors import PlaygroundValidationError

LAB_ID = "llm-internals"

MODEL_PROFILES: Dict[str, Dict[str, Any]] = {
    "tiny-1b": {
        "label": "Tiny 1B reference profile",
        "layers": 24,
        "hidden_size": 2048,
        "attention_heads": 16,
        "kv_heads": 8,
        "head_dim": 128,
        "params_b": 1.1,
    },
    "chat-7b": {
        "label": "7B GQA reference profile",
        "layers": 32,
        "hidden_size": 4096,
        "attention_heads": 32,
        "kv_heads": 8,
        "head_dim": 128,
        "params_b": 7.2,
    },
    "long-context-13b": {
        "label": "13B long-context reference profile",
        "layers": 40,
        "hidden_size": 5120,
        "attention_heads": 40,
        "kv_heads": 8,
        "head_dim": 128,
        "params_b": 13.0,
    },
}

PRECISIONS = {
    "fp32": 4.0,
    "fp16": 2.0,
    "int8": 1.0,
    "int4": 0.5,
}

BACKENDS = ("local-simulator", "deterministic-local", "gemini-3.1-flash-lite")

BACKEND_OPTIONS = options(
    [
        ("local-simulator", "Local toy n-gram simulator (offline, simulated)"),
        ("deterministic-local", "Deterministic local provider (offline, actual)"),
        ("gemini-3.1-flash-lite", "Gemini via configured platform provider (live)"),
    ]
)

DEFAULT_PROMPT = (
    "Explain how tokenization, sampling controls, and the KV cache affect an "
    "LLM response."
)

LAB_FIELDS = [
    field(
        "prompt",
        "Prompt",
        "textarea",
        DEFAULT_PROMPT,
        help_text="Text that will be tokenized and used as the generation prompt.",
        placeholder="Write a prompt to inspect...",
    ),
    field(
        "document_ids",
        "Optional source documents",
        "documents",
        [],
        help_text=(
            "Optionally tokenize and experiment on your uploaded documents instead "
            "of the prompt above. Leave empty to use the prompt text."
        ),
    ),
    field(
        "backend",
        "Generation backend",
        "select",
        "local-simulator",
        options=BACKEND_OPTIONS,
        help_text=(
            "The local simulator is a deterministic teaching model. Live Gemini "
            "is only called when a configured provider is available; otherwise "
            "the lab falls back and labels the result."
        ),
    ),
    field(
        "model_profile",
        "KV-cache profile",
        "select",
        "chat-7b",
        options=options(
            [(key, profile["label"]) for key, profile in MODEL_PROFILES.items()]
        ),
        help_text="Reference architecture assumptions used for formula estimates.",
    ),
    field(
        "kv_precision",
        "KV-cache precision",
        "select",
        "fp16",
        options=options([(key, key) for key in PRECISIONS]),
        help_text="Bytes per cached key/value element.",
    ),
    field(
        "max_tokens",
        "Max output units",
        "number",
        48,
        minimum=1,
        maximum=256,
        step=1,
        help_text="Maximum simulator word pieces or provider output tokens.",
    ),
    field(
        "temperature",
        "Temperature",
        "number",
        0.7,
        minimum=0.0,
        maximum=2.0,
        step=0.1,
        help_text="Scales the toy next-token distribution (0 = greedy).",
    ),
    field(
        "top_k",
        "Top-k",
        "number",
        20,
        minimum=1,
        maximum=100,
        step=1,
        help_text="Maximum candidate tokens kept before top-p filtering.",
    ),
    field(
        "top_p",
        "Top-p",
        "number",
        0.9,
        minimum=0.05,
        maximum=1.0,
        step=0.05,
        help_text="Nucleus sampling cumulative probability threshold.",
    ),
    field(
        "context_window",
        "Context window",
        "number",
        4096,
        minimum=256,
        maximum=1_000_000,
        step=256,
        help_text="Used for context-utilization and KV-cache estimates.",
    ),
    field(
        "batch_size",
        "Batch size",
        "number",
        1,
        minimum=1,
        maximum=32,
        step=1,
        help_text="Number of concurrent sequences in the KV-cache estimate.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = {
    "id": LAB_ID,
    "label": "LLM Internals & Inference",
    "tagline": "Tokenize, sample, and estimate inference cost",
    "description": (
        "Inspect how text becomes tokens, watch a deterministic next-token "
        "sampling simulator, run a configured provider when available, and "
        "estimate KV-cache memory and attention FLOPs."
    ),
    "icon": "spark",
    "step_labels": ["Learn", "Configure", "Execute", "Visualize", "Compare", "Evaluate", "Debug", "Save"],
    "learn": {
        "objectives": [
            "Explain how BPE tokenization changes characters into token IDs.",
            "See how temperature, top-k, and top-p reshape a probability distribution.",
            "Separate real tokenizer measurements from simulated generation.",
            "Estimate KV-cache memory from layers, KV heads, sequence length, and precision.",
        ],
        "concepts": [
            {
                "title": "Tokenization",
                "body": (
                    "Tokenizers map text to vocabulary IDs. The token count drives "
                    "context usage, cost, and KV-cache size. This lab uses the real "
                    "tiktoken cl100k_base encoding when available."
                ),
            },
            {
                "title": "Sampling controls",
                "body": (
                    "Temperature sharpens or flattens probabilities. Top-k keeps the "
                    "k best candidates and top-p keeps the smallest set whose "
                    "probability mass reaches p. The local simulator demonstrates "
                    "these mechanics on a small n-gram corpus."
                ),
            },
            {
                "title": "KV cache",
                "body": (
                    "Autoregressive inference stores key and value tensors for every "
                    "layer and token. Groups of query heads share KV heads in grouped-"
                    "query attention (GQA), reducing memory."
                ),
            },
        ],
        "evidence_guide": [
            "Actual: tokenizer counts and any real provider call returned by the platform.",
            "Simulated: local n-gram generation and probability visualization.",
            "Estimated: KV-cache bytes, per-token memory, and FLOP formulas.",
        ],
    },
    "config_fields": LAB_FIELDS,
    "default_config": LAB_DEFAULTS,
    "presets": [
        {
            "id": "balanced",
            "label": "Balanced local walkthrough",
            "description": "Default simulator prompt with FP16 KV cache.",
            "config": {},
        },
        {
            "id": "greedy",
            "label": "Greedy decoding",
            "description": "Temperature 0 to inspect deterministic selection.",
            "config": {"temperature": 0.0, "max_tokens": 32},
        },
        {
            "id": "creative",
            "label": "High temperature",
            "description": "Flatter distribution with a wider nucleus.",
            "config": {"temperature": 1.4, "top_p": 1.0, "max_tokens": 64},
        },
        {
            "id": "long-context",
            "label": "Long-context memory",
            "description": "Larger profile and context window for memory estimates.",
            "config": {
                "model_profile": "long-context-13b",
                "context_window": 32768,
                "kv_precision": "int8",
            },
        },
    ],
    "capabilities": [
        "Actual tokenizer measurement (tiktoken cl100k_base, labelled fallback)",
        "Simulated toy n-gram probability and sampling",
        "Optional actual platform providers (deterministic-local / Gemini when configured)",
        "Estimated KV-cache and FLOP arithmetic",
    ],
    "notes": [
        "The local simulator is not a neural LLM and does not use the selected model's logits.",
        "KV-cache and FLOP values are estimates based on reference architecture assumptions.",
        "Live Gemini calls require credentials and ALLOW_LIVE_PROVIDER_CALLS=1; unavailable providers fall back with a visible warning.",
    ],
}

_CORPUS = (
    "Tokenization splits text into vocabulary ids before a model processes it. "
    "A prompt is turned into input tokens that consume context window space. "
    "Temperature reshapes the next token probability distribution. Top-k keeps "
    "the highest scoring candidate tokens. Top-p keeps the smallest set of "
    "tokens whose cumulative probability reaches the threshold. A KV cache stores "
    "attention keys and values for previous tokens during autoregressive "
    "inference. Grouped query attention shares key and value heads across groups "
    "of query heads to reduce memory. Retrieval augmented generation retrieves "
    "relevant documents before generating an answer. Evaluation compares answer "
    "faithfulness, relevance, and expected coverage. Latency measures elapsed time "
    "for a request. Throughput measures completed requests per second. Caching "
    "reuses identical computations to avoid repeated work. Documents can belong "
    "to any domain such as product documentation, policy manuals, or research notes."
)

_TOKEN_UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9'_-]*|[.,!?;:]")


def _word_units(text: str) -> List[str]:
    return _TOKEN_UNIT.findall(str(text or "").lower())


def _build_toy_model() -> Tuple[Counter[str], Dict[str, Counter[str]], Counter[str]]:
    units = _word_units(_CORPUS)
    unigram: Counter[str] = Counter(units)
    bigram: Dict[str, Counter[str]] = defaultdict(Counter)
    for left, right in zip(units, units[1:]):
        bigram[left][right] += 1
    return unigram, dict(bigram), Counter(units)


_UNIGRAM, _BIGRAM, _VOCAB = _build_toy_model()


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "prompt": as_str(
            merged.get("prompt"), "prompt", min_len=1, max_len=4000
        ),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "backend": as_choice(merged.get("backend"), "backend", BACKENDS),
        "model_profile": as_choice(
            merged.get("model_profile"), "model_profile", tuple(MODEL_PROFILES)
        ),
        "kv_precision": as_choice(
            merged.get("kv_precision"), "kv_precision", tuple(PRECISIONS)
        ),
        "max_tokens": as_int(
            merged.get("max_tokens"), "max_tokens", minimum=1, maximum=256
        ),
        "temperature": as_float(
            merged.get("temperature"),
            "temperature",
            minimum=0.0,
            maximum=2.0,
        ),
        "top_k": as_int(merged.get("top_k"), "top_k", minimum=1, maximum=100),
        "top_p": as_float(
            merged.get("top_p"), "top_p", minimum=0.05, maximum=1.0
        ),
        "context_window": as_int(
            merged.get("context_window"),
            "context_window",
            minimum=256,
            maximum=1_000_000,
        ),
        "batch_size": as_int(
            merged.get("batch_size"), "batch_size", minimum=1, maximum=32
        ),
    }


def _probability_distribution(
    previous: Optional[str],
    *,
    temperature: float,
    top_k: int,
    top_p: float,
) -> Tuple[List[Dict[str, Any]], float]:
    """Return candidate probabilities and entropy in bits for a toy bigram."""

    counts: Counter[str] = Counter()
    for token, count in _UNIGRAM.items():
        counts[token] += 0.1 * count + 0.05
    if previous and previous in _BIGRAM:
        for token, count in _BIGRAM[previous].items():
            counts[token] += float(count)
    total = sum(counts.values()) or 1.0
    raw = {token: count / total for token, count in counts.items()}
    temp = max(0.05, float(temperature))
    scaled = {
        token: math.exp(math.log(max(prob, 1e-12)) / temp)
        for token, prob in raw.items()
    }
    kept = sorted(scaled.items(), key=lambda item: (-item[1], item[0]))[:top_k]
    kept_total = sum(value for _token, value in kept) or 1.0
    ranked = [(token, value / kept_total) for token, value in kept]
    # Nucleus filtering: guarantee the highest-scoring token remains.
    nucleus: List[Tuple[str, float]] = []
    cumulative = 0.0
    for token, prob in ranked:
        nucleus.append((token, prob))
        cumulative += prob
        if cumulative >= top_p:
            break
    nucleus_total = sum(prob for _token, prob in nucleus) or 1.0
    final = [(token, prob / nucleus_total) for token, prob in nucleus]
    entropy = -sum(prob * math.log2(max(prob, 1e-12)) for _token, prob in final)
    candidates = [
        {
            "token": token,
            "probability": round4(prob),
            "raw_probability": round4(raw.get(token, 0.0)),
        }
        for token, prob in final[:8]
    ]
    return candidates, round(entropy, 4)


def _simulate_generation(
    prompt: str,
    *,
    max_tokens: int,
    temperature: float,
    top_k: int,
    top_p: float,
) -> Dict[str, Any]:
    prompt_units = _word_units(prompt)
    previous: Optional[str] = prompt_units[-1] if prompt_units else None
    rng = random.Random(stable_seed(prompt))
    units: List[str] = []
    steps: List[Dict[str, Any]] = []
    for index in range(max_tokens):
        candidates, entropy = _probability_distribution(
            previous,
            temperature=temperature,
            top_k=top_k,
            top_p=top_p,
        )
        if not candidates:
            break
        if temperature <= 0.0:
            chosen = candidates[0]
        else:
            threshold = rng.random()
            cumulative = 0.0
            chosen = candidates[-1]
            for candidate in candidates:
                cumulative += float(candidate["probability"])
                if threshold <= cumulative:
                    chosen = candidate
                    break
        token = str(chosen["token"])
        units.append(token)
        steps.append(
            {
                "step": index + 1,
                "previous": previous or "(start)",
                "chosen": token,
                "probability": chosen["probability"],
                "entropy_bits": entropy,
                "top_candidates": candidates[:5],
            }
        )
        previous = token
    text = " ".join(units)
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    return {
        "text": text,
        "units": units,
        "steps": steps,
        "seed": stable_seed(prompt),
        "first_step": steps[0] if steps else {},
    }


def _call_provider(
    platform: Any,
    *,
    model: str,
    prompt: str,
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
            [
                {
                    "role": "system",
                    "content": (
                        "You are a concise AI engineering tutor. Explain clearly "
                        "and never invent runtime measurements."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=max(1, min(256, int(max_tokens))),
            temperature=float(temperature),
        )
    except Exception as exc:  # noqa: BLE001 - fall back with explicit reason
        return None, f"Provider call failed ({type(exc).__name__}); using simulator."
    return (
        {
            "text": str(response.text or ""),
            "provider": str(response.provider or ""),
            "model": str(response.model or model),
            "input_tokens": int(response.input_tokens or 0),
            "output_tokens": int(response.output_tokens or 0),
            "latency_ms": round4(response.latency_ms),
            "wall_ms": elapsed_ms(started),
        },
        "",
    )


def _kv_estimate(
    *,
    profile_key: str,
    precision_key: str,
    prompt_tokens: int,
    output_tokens: int,
    batch_size: int,
) -> Dict[str, Any]:
    profile = MODEL_PROFILES[profile_key]
    bytes_per_element = PRECISIONS[precision_key]
    tokens = max(1, prompt_tokens + output_tokens)
    layers = int(profile["layers"])
    kv_heads = int(profile["kv_heads"])
    head_dim = int(profile["head_dim"])
    # Two tensors (K and V) per layer and token.
    bytes_per_token = 2 * layers * kv_heads * head_dim * bytes_per_element
    total_bytes = bytes_per_token * tokens * batch_size
    # Rough dense transformer matmul estimate: 2 * params * tokens for prefill
    # plus 2 * params for each generated token. Explicitly labelled estimated.
    params = float(profile["params_b"]) * 1_000_000_000
    prefill_flops = 2.0 * params * max(1, prompt_tokens)
    decode_flops = 2.0 * params * max(0, output_tokens)
    total_flops = (prefill_flops + decode_flops) * batch_size
    return {
        "profile": profile_key,
        "profile_label": profile["label"],
        "layers": layers,
        "hidden_size": int(profile["hidden_size"]),
        "attention_heads": int(profile["attention_heads"]),
        "kv_heads": kv_heads,
        "head_dim": head_dim,
        "precision": precision_key,
        "bytes_per_element": bytes_per_element,
        "tokens": tokens,
        "prompt_tokens": prompt_tokens,
        "output_tokens": output_tokens,
        "batch_size": batch_size,
        "bytes_per_token": int(bytes_per_token),
        "total_bytes": int(total_bytes),
        "total_mb": round4(total_bytes / (1024 * 1024)),
        "estimated_flops_billions": round4(total_flops / 1_000_000_000),
        "formula": "2 tensors * layers * kv_heads * head_dim * tokens * batch * bytes_per_element",
        "flops_formula": "2 * params * (prompt_tokens + output_tokens) * batch (estimated lower bound)",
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
    effective_prompt = cfg["prompt"]
    source_documents: List[Dict[str, Any]] = []
    if cfg["document_ids"]:
        documents = ensure_document_service(documents)
        context = documents.resolve_context(
            access,
            document_ids=cfg["document_ids"],
            include_samples_when_empty=False,
        )
        doc_texts = [str(doc.get("text") or "") for doc in context["documents"]]
        combined = "\n\n".join(text for text in doc_texts if text.strip())
        if not combined.strip():
            raise PlaygroundValidationError(
                "The selected document contains no readable text."
            )
        effective_prompt = combined[:200_000]
        source_documents = [
            {
                "id": doc["id"],
                "filename": doc["filename"],
                "title": doc["title"],
                "version": doc.get("version"),
                "source_type": doc.get("source_type"),
            }
            for doc in context["documents"]
        ]
    total_started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []
    debug_details: Dict[str, Any] = {}

    token_started = time.perf_counter()
    tokenization = tokenize_text(effective_prompt)
    token_ms = elapsed_ms(token_started)
    trace.append(
        trace_step(
            "tokenize_prompt",
            duration_ms=token_ms,
            summary=(
                f"{tokenization['count']} tokens via {tokenization['encoding']}"
            ),
            input_summary={"characters": len(effective_prompt)},
            output_summary={
                "token_count": tokenization["count"],
                "encoding": tokenization["encoding"],
            },
            evidence_kind="actual",
        )
    )
    if not tokenization["actual"]:
        warnings.append(str(tokenization["fallback_reason"]))

    prompt_tokens = int(tokenization["count"])
    max_tokens = int(cfg["max_tokens"])

    # Probability visualization is always the toy simulator and labelled so.
    sim_started = time.perf_counter()
    simulation = _simulate_generation(
        effective_prompt,
        max_tokens=max_tokens,
        temperature=float(cfg["temperature"]),
        top_k=int(cfg["top_k"]),
        top_p=float(cfg["top_p"]),
    )
    sim_ms = elapsed_ms(sim_started)
    trace.append(
        trace_step(
            "simulate_next_token_distribution",
            duration_ms=sim_ms,
            summary=(
                f"Toy n-gram simulator sampled {len(simulation['units'])} unit(s)"
            ),
            details={
                "temperature": cfg["temperature"],
                "top_k": cfg["top_k"],
                "top_p": cfg["top_p"],
                "seed": simulation["seed"],
            },
            evidence_kind="simulated",
        )
    )

    requested_backend = cfg["backend"]
    effective_backend = requested_backend
    generation_source = "simulated_toy_ngram"
    provider_info: Dict[str, Any] = {}
    fallback_reason = ""
    generation_text = simulation["text"]
    output_tokens = len(simulation["units"])
    generation_ms = sim_ms

    if requested_backend in {"deterministic-local", "gemini-3.1-flash-lite"}:
        provider_started = time.perf_counter()
        provider_result, reason = _call_provider(
            platform,
            model=requested_backend,
            prompt=effective_prompt[:4000],
            max_tokens=max_tokens,
            temperature=float(cfg["temperature"]),
        )
        if provider_result is not None:
            provider_info = provider_result
            generation_text = str(provider_result["text"])
            output_tokens = int(provider_result["output_tokens"] or 0)
            if output_tokens == 0:
                output_tokens = count_tokens(generation_text)[0]
            generation_source = "actual_provider"
            effective_backend = requested_backend
            generation_ms = elapsed_ms(provider_started)
            trace.append(
                trace_step(
                    "generate_with_provider",
                    duration_ms=generation_ms,
                    summary=(
                        f"Actual provider {provider_result['provider']} "
                        f"returned {output_tokens} output token(s)"
                    ),
                    details={
                        "model": provider_result["model"],
                        "max_tokens": max_tokens,
                        "temperature": cfg["temperature"],
                    },
                    evidence_kind="actual",
                )
            )
        else:
            fallback_reason = reason
            warnings.append(reason + " Falling back to the labelled local simulator.")
            effective_backend = "local-simulator"
            trace.append(
                trace_step(
                    "generate_with_provider",
                    status="warn",
                    duration_ms=elapsed_ms(provider_started),
                    summary="Provider unavailable; using labelled local simulator",
                    details={"requested_backend": requested_backend, "reason": reason},
                    evidence_kind="simulated",
                )
            )

    if generation_source == "simulated_toy_ngram":
        trace.append(
            trace_step(
                "generate_with_simulator",
                duration_ms=sim_ms,
                summary=(
                    f"Simulated output has {output_tokens} word unit(s); "
                    "not a neural model call"
                ),
                evidence_kind="simulated",
            )
        )

    kv_started = time.perf_counter()
    kv = _kv_estimate(
        profile_key=cfg["model_profile"],
        precision_key=cfg["kv_precision"],
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        batch_size=int(cfg["batch_size"]),
    )
    kv_ms = elapsed_ms(kv_started)
    trace.append(
        trace_step(
            "estimate_kv_cache",
            duration_ms=kv_ms,
            summary=(
                f"Estimated {kv['total_mb']} MiB KV cache for "
                f"{kv['tokens']} token(s) per sequence"
            ),
            details={"formula": kv["formula"], "profile": kv["profile"]},
            evidence_kind="estimated",
        )
    )
    context_utilization = round4(
        (prompt_tokens + output_tokens) / float(cfg["context_window"])
    )
    if context_utilization > 1.0:
        warnings.append(
            "Prompt plus output token count exceeds the configured context window."
        )

    total_tokens = prompt_tokens + output_tokens
    checks = [
        {
            "name": "prompt_tokenized",
            "passed": prompt_tokens > 0,
            "detail": f"{prompt_tokens} token(s) produced.",
        },
        {
            "name": "real_tokenizer_available",
            "passed": bool(tokenization["actual"]),
            "detail": str(tokenization["encoding"]),
        },
        {
            "name": "generation_non_empty",
            "passed": bool(generation_text.strip()),
            "detail": f"{len(generation_text.strip())} character(s).",
        },
        {
            "name": "output_within_limit",
            "passed": output_tokens <= max_tokens
            if generation_source == "simulated_toy_ngram"
            else True,
            "detail": f"{output_tokens} output unit(s), limit {max_tokens}.",
        },
        {
            "name": "within_context_window",
            "passed": total_tokens <= int(cfg["context_window"]),
            "detail": (
                f"{total_tokens} token(s) used of {cfg['context_window']} "
                f"({round(context_utilization * 100, 2)}%)."
            ),
        },
        {
            "name": "kv_estimate_positive",
            "passed": kv["total_bytes"] > 0,
            "detail": f"{kv['total_mb']} MiB estimated.",
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            "Envelope checks combine actual tokenizer measurements, the labelled "
            "generation path, and an estimated KV-cache calculation."
        ),
    )
    trace.append(
        trace_step(
            "evaluate_run",
            duration_ms=0.0,
            summary=evaluation["summary"],
            evidence_kind="actual",
        )
    )

    generation_evidence = (
        evidence(
            "actual",
            f"Actual provider execution ({provider_info.get('provider', requested_backend)})",
            (
                f"Model {provider_info.get('model', requested_backend)} returned "
                f"{output_tokens} output token(s)."
            ),
            source="platform.providers",
        )
        if generation_source == "actual_provider"
        else evidence(
            "simulated",
            "Local toy n-gram generation (not an LLM)",
            (
                "Generated with a deterministic bigram simulator over a small "
                "generic AI-engineering corpus to teach decoding controls."
                + (f" Provider fallback: {fallback_reason}" if fallback_reason else "")
            ),
            source="playground.llm_internals",
        )
    )
    evidence_items = [
        evidence(
            "actual",
            f"Tokenizer run: {tokenization['encoding']}",
            (
                f"Measured {prompt_tokens} token(s) locally."
                if tokenization["actual"]
                else "Fallback regex tokenizer; tiktoken was unavailable."
            ),
            source="tiktoken" if tokenization["actual"] else "fallback",
        ),
        generation_evidence,
        evidence(
            "estimated",
            "KV-cache and FLOP arithmetic",
            (
                f"Reference profile {cfg['model_profile']} at {cfg['kv_precision']}; "
                "formula-based estimate, not a hardware measurement."
            ),
            source="analytic formula",
        ),
    ]

    duration_ms = elapsed_ms(total_started)
    result = {
        "requested_backend": requested_backend,
        "source_documents": source_documents,
        "input_source": "user_document" if source_documents else "prompt",
        "effective_backend": effective_backend,
        "tokenization": {
            "encoding": tokenization["encoding"],
            "actual": tokenization["actual"],
            "count": tokenization["count"],
            "tokens": tokenization["tokens"][:512],
            "truncated": len(tokenization["tokens"]) > 512,
            "characters": len(effective_prompt),
            "characters_per_token": round4(
                len(effective_prompt) / max(1, prompt_tokens)
            ),
        },
        "sampling": {
            "temperature": cfg["temperature"],
            "top_k": cfg["top_k"],
            "top_p": cfg["top_p"],
            "seed": simulation["seed"],
            "first_step": simulation["first_step"],
            "steps": simulation["steps"][:64],
            "simulated_text": simulation["text"],
            "label": "Toy n-gram simulator (simulated, not the selected model's logits)",
        },
        "generation": {
            "source": generation_source,
            "text": generation_text,
            "provider": provider_info.get("provider", ""),
            "model": provider_info.get("model", ""),
            "input_tokens": int(provider_info.get("input_tokens", prompt_tokens)),
            "output_tokens": output_tokens,
            "provider_latency_ms": provider_info.get("latency_ms"),
            "fallback_reason": fallback_reason,
            "label": (
                "Actual configured provider call"
                if generation_source == "actual_provider"
                else "Simulated local n-gram generation (not a real LLM)"
            ),
        },
        "kv_cache": kv,
        "context": {
            "window": cfg["context_window"],
            "tokens_used": total_tokens,
            "utilization": context_utilization,
        },
        "model_profiles": {
            key: {
                "label": value["label"],
                "layers": value["layers"],
                "hidden_size": value["hidden_size"],
                "attention_heads": value["attention_heads"],
                "kv_heads": value["kv_heads"],
                "head_dim": value["head_dim"],
                "params_b": value["params_b"],
            }
            for key, value in MODEL_PROFILES.items()
        },
    }
    metrics = {
        "prompt_tokens": prompt_tokens,
        "prompt_characters": len(effective_prompt),
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "simulated_steps": len(simulation["units"]),
        "first_step_entropy_bits": float(
            simulation["first_step"].get("entropy_bits", 0.0)
        ),
        "kv_cache_mb": kv["total_mb"],
        "kv_bytes_per_token": kv["bytes_per_token"],
        "estimated_flops_billions": kv["estimated_flops_billions"],
        "context_utilization": context_utilization,
        "batch_size": cfg["batch_size"],
        "latency_ms": duration_ms,
        "tokenize_ms": round4(token_ms),
        "provider_actual": generation_source == "actual_provider",
    }
    debug_info = {
        "warnings": warnings,
        "errors": [],
        "notes": [
            "KV-cache and FLOP figures are estimates from reference architecture assumptions.",
            "The probability distribution visualization is a toy n-gram simulator, even when another backend is selected.",
        ],
        "details": {
            "kv_formula": kv["formula"],
            "seed": simulation["seed"],
            "effective_backend": effective_backend,
            **debug_details,
        },
    }
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"{prompt_tokens} prompt token(s) -> {output_tokens} output token(s) "
            f"via {effective_backend}; estimated KV cache {kv['total_mb']} MiB."
        ),
        metrics=metrics,
        primary_metric={
            "key": "prompt_tokens",
            "label": "Prompt tokens",
            "value": prompt_tokens,
            "unit": "tokens",
            "evidence": "actual",
        },
        result=result,
        evaluation=evaluation,
        evidence_items=evidence_items,
        trace=trace,
        debug=debug_info,
        duration_ms=duration_ms,
        note=LAB_META["notes"][0],
    )
