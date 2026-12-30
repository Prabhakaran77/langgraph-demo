"""Shared primitives for Playground labs and result envelopes.

Every lab returns the same envelope so the UI and comparison APIs can present
all six labs consistently. Evidence entries are explicitly labelled as
``actual`` (measured or executed locally), ``estimated`` (arithmetic/formula
estimate) or ``simulated`` (deterministic teaching model, not a real model).
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from datetime import datetime, timezone
from functools import lru_cache
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

from .errors import PlaygroundValidationError

EVIDENCE_KINDS = ("actual", "estimated", "simulated")
PROGRESS_STEPS = (
    "learn",
    "configure",
    "execute",
    "visualize",
    "compare",
    "evaluate",
    "debug",
    "save",
)

_WORD_RE = re.compile(r"\S+")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 3)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def round4(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return round(number, 4)


def truncate(text: Any, limit: int = 240) -> str:
    value = " ".join(str(text or "").split())
    if len(value) <= limit:
        return value
    if limit <= 1:
        return value[:limit]
    return value[: limit - 1].rstrip() + "…"


def stable_seed(text: str) -> int:
    digest = hashlib.sha256(str(text or "").encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


@lru_cache(maxsize=1)
def _tiktoken_encoding() -> Any:
    try:
        import tiktoken

        return tiktoken.get_encoding("cl100k_base")
    except Exception:  # noqa: BLE001 - optional dependency / offline cache
        return None


def tokenize_text(text: str) -> Dict[str, Any]:
    """Tokenize text with tiktoken when available, else a labelled fallback."""

    value = str(text or "")
    encoding = _tiktoken_encoding()
    if encoding is not None:
        ids = list(encoding.encode(value))
        pieces = [encoding.decode([token_id]) for token_id in ids]
        return {
            "tokens": [
                {"index": index, "id": int(token_id), "text": piece}
                for index, (token_id, piece) in enumerate(zip(ids, pieces), start=1)
            ],
            "count": len(ids),
            "encoding": "tiktoken:cl100k_base",
            "actual": True,
            "fallback_reason": "",
        }
    pieces = _WORD_RE.findall(value)
    return {
        "tokens": [
            {
                "index": index,
                "id": stable_seed(piece) % 100_000,
                "text": piece,
            }
            for index, piece in enumerate(pieces, start=1)
        ],
        "count": len(pieces),
        "encoding": "fallback:whitespace-proof",
        "actual": False,
        "fallback_reason": "tiktoken encoding could not be loaded offline",
    }


def count_tokens(text: str) -> Tuple[int, str, bool]:
    result = tokenize_text(text)
    return int(result["count"]), str(result["encoding"]), bool(result["actual"])


def evidence(kind: str, label: str, detail: str = "", *, source: str = "") -> Dict[str, Any]:
    if kind not in EVIDENCE_KINDS:
        raise ValueError(f"unsupported evidence kind: {kind!r}")
    return {
        "kind": kind,
        "label": str(label)[:160],
        "detail": str(detail)[:500],
        "source": str(source)[:120],
    }


def trace_step(
    name: str,
    *,
    status: str = "ok",
    duration_ms: Optional[float] = None,
    summary: str = "",
    input_summary: Any = None,
    output_summary: Any = None,
    details: Optional[Mapping[str, Any]] = None,
    evidence_kind: str = "",
) -> Dict[str, Any]:
    step: Dict[str, Any] = {
        "name": str(name)[:120],
        "status": status if status in {"ok", "warn", "error"} else "ok",
        "duration_ms": round(float(duration_ms), 3) if duration_ms is not None else None,
        "summary": str(summary)[:400],
    }
    if input_summary is not None:
        step["input"] = input_summary
    if output_summary is not None:
        step["output"] = output_summary
    if details:
        step["details"] = dict(details)
    if evidence_kind in EVIDENCE_KINDS:
        step["evidence_kind"] = evidence_kind
    return step


def evaluation_result(
    checks: Sequence[Mapping[str, Any]],
    *,
    summary: str = "",
    score: Optional[float] = None,
) -> Dict[str, Any]:
    normalized: List[Dict[str, Any]] = []
    for check in checks:
        normalized.append(
            {
                "name": str(check.get("name") or "check"),
                "passed": bool(check.get("passed")),
                "detail": str(check.get("detail") or ""),
                "weight": float(check.get("weight", 1.0) or 0.0),
            }
        )
    total_weight = sum(item["weight"] for item in normalized)
    passed_weight = sum(item["weight"] for item in normalized if item["passed"])
    computed = round(passed_weight / total_weight, 4) if total_weight > 0 else 0.0
    value = round(clamp(float(score if score is not None else computed), 0.0, 1.0), 4)
    passed = bool(normalized) and all(item["passed"] for item in normalized)
    return {
        "score": value,
        "passed": passed,
        "checks": normalized,
        "summary": str(summary) or (
            f"{sum(1 for item in normalized if item['passed'])}/{len(normalized)} checks passed."
        ),
    }


def _flatten_metrics(metrics: Mapping[str, Any]) -> Dict[str, Any]:
    flat: Dict[str, Any] = {}
    for key, value in metrics.items():
        if value is None:
            continue
        if isinstance(value, bool):
            flat[str(key)] = value
        elif isinstance(value, (int, float)) and math.isfinite(float(value)):
            flat[str(key)] = round(float(value), 4) if isinstance(value, float) else int(value)
    return flat


def envelope(
    *,
    lab_id: str,
    summary: str,
    metrics: Mapping[str, Any],
    primary_metric: Mapping[str, Any],
    result: Mapping[str, Any],
    evaluation: Mapping[str, Any],
    evidence_items: Sequence[Mapping[str, Any]],
    trace: Sequence[Mapping[str, Any]],
    debug: Optional[Mapping[str, Any]] = None,
    duration_ms: float,
    note: str = "",
) -> Dict[str, Any]:
    debug_payload = {
        "warnings": [str(item) for item in (debug or {}).get("warnings", [])],
        "errors": [str(item) for item in (debug or {}).get("errors", [])],
        "notes": [str(item) for item in (debug or {}).get("notes", [])],
        "details": dict((debug or {}).get("details") or {}),
    }
    seen_kinds = set()
    clean_evidence: List[Dict[str, Any]] = []
    for item in evidence_items:
        kind = str(item.get("kind") or "actual")
        if kind not in EVIDENCE_KINDS:
            kind = "simulated"
        seen_kinds.add(kind)
        clean_evidence.append(
            {
                "kind": kind,
                "label": str(item.get("label") or "")[:160],
                "detail": str(item.get("detail") or "")[:500],
                "source": str(item.get("source") or "")[:120],
            }
        )
    primary = {
        "key": str(primary_metric.get("key") or ""),
        "label": str(primary_metric.get("label") or ""),
        "value": primary_metric.get("value"),
        "unit": str(primary_metric.get("unit") or ""),
        "evidence": str(primary_metric.get("evidence") or "actual"),
    }
    return {
        "schema_version": "playground-result-v1",
        "lab_id": str(lab_id),
        "summary": str(summary)[:600],
        "metrics": _flatten_metrics(metrics),
        "primary_metric": primary,
        "result": dict(result),
        "evaluation": {
            "score": round(clamp(float(evaluation.get("score", 0.0)), 0.0, 1.0), 4),
            "passed": bool(evaluation.get("passed")),
            "checks": list(evaluation.get("checks") or []),
            "summary": str(evaluation.get("summary") or ""),
        },
        "evidence": clean_evidence,
        "evidence_kinds": sorted(seen_kinds),
        "trace": [dict(step) for step in trace],
        "debug": debug_payload,
        "duration_ms": round(float(duration_ms), 3),
        "generated_at": now_iso(),
        "note": str(note)[:600],
    }


def field(
    key: str,
    label: str,
    kind: str,
    default: Any,
    *,
    help_text: str = "",
    options: Optional[Sequence[Mapping[str, Any]]] = None,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
    step: Optional[float] = None,
    placeholder: str = "",
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "key": key,
        "label": label,
        "type": kind,
        "default": default,
        "help": help_text,
    }
    if options is not None:
        payload["options"] = [dict(option) for option in options]
    if minimum is not None:
        payload["min"] = minimum
    if maximum is not None:
        payload["max"] = maximum
    if step is not None:
        payload["step"] = step
    if placeholder:
        payload["placeholder"] = placeholder
    return payload


def defaults_from_fields(fields: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    return {str(item["key"]): item.get("default") for item in fields}


def reject_unknown(config: Mapping[str, Any], allowed: Iterable[str]) -> None:
    allowed_set = set(allowed)
    unknown = sorted(key for key in config if key not in allowed_set)
    if unknown:
        raise PlaygroundValidationError(
            "Unknown configuration field(s): " + ", ".join(unknown)
        )


def as_str(
    value: Any,
    name: str,
    *,
    min_len: int = 0,
    max_len: int = 4000,
    default: Optional[str] = None,
) -> str:
    if value is None and default is not None:
        value = default
    if not isinstance(value, str):
        raise PlaygroundValidationError(f"{name} must be a string.")
    cleaned = value.strip()
    if len(cleaned) < min_len:
        raise PlaygroundValidationError(
            f"{name} must be at least {min_len} character(s)."
        )
    if len(cleaned) > max_len:
        raise PlaygroundValidationError(
            f"{name} must be at most {max_len} characters."
        )
    return cleaned


def as_int(
    value: Any,
    name: str,
    *,
    minimum: int,
    maximum: int,
    default: Optional[int] = None,
) -> int:
    if value is None and default is not None:
        value = default
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise PlaygroundValidationError(f"{name} must be an integer.")
    try:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise PlaygroundValidationError(f"{name} must be an integer.") from exc
    if number < minimum or number > maximum:
        raise PlaygroundValidationError(
            f"{name} must be between {minimum} and {maximum}."
        )
    return number


def as_float(
    value: Any,
    name: str,
    *,
    minimum: float,
    maximum: float,
    default: Optional[float] = None,
) -> float:
    if value is None and default is not None:
        value = default
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise PlaygroundValidationError(f"{name} must be a number.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise PlaygroundValidationError(f"{name} must be a number.") from exc
    if not math.isfinite(number) or number < minimum or number > maximum:
        raise PlaygroundValidationError(
            f"{name} must be between {minimum} and {maximum}."
        )
    return number


def as_bool(value: Any, name: str, *, default: Optional[bool] = None) -> bool:
    if value is None and default is not None:
        return bool(default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "on"}:
            return True
        if lowered in {"false", "0", "no", "off"}:
            return False
    raise PlaygroundValidationError(f"{name} must be true or false.")


def as_choice(
    value: Any,
    name: str,
    choices: Sequence[str],
    *,
    default: Optional[str] = None,
) -> str:
    if value is None and default is not None:
        value = default
    if not isinstance(value, str):
        raise PlaygroundValidationError(f"{name} must be a string.")
    cleaned = value.strip()
    if cleaned not in choices:
        raise PlaygroundValidationError(
            f"{name} must be one of: {', '.join(choices)}."
        )
    return cleaned


def as_document_ids(value: Any, name: str = "document_ids") -> List[str]:
    """Normalize a list (or comma-separated string) of document ids."""

    if value is None or value == "":
        return []
    if isinstance(value, str):
        raw: Sequence[Any] = [part for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raise PlaygroundValidationError(f"{name} must be a list of document ids.")
    cleaned: List[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise PlaygroundValidationError(f"{name} must contain strings.")
        text = item.strip()
        if not text:
            continue
        if len(text) > 160:
            raise PlaygroundValidationError(f"{name} contains a value that is too long.")
        if text not in cleaned:
            cleaned.append(text)
    if len(cleaned) > 20:
        raise PlaygroundValidationError(f"{name} can contain at most 20 ids.")
    return cleaned


def as_dataset_id(value: Any, name: str = "dataset_id") -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise PlaygroundValidationError(f"{name} must be a string.")
    cleaned = value.strip()
    if len(cleaned) > 160:
        raise PlaygroundValidationError(f"{name} is too long.")
    return cleaned


def options(values: Sequence[tuple[str, str]]) -> List[Dict[str, str]]:
    return [{"value": value, "label": label} for value, label in values]


def timed(trace: List[Dict[str, Any]], name: str, fn: Callable[[], Any], *, summary: str = "") -> Any:
    """Run ``fn`` and append an actual measured trace step."""

    started = time.perf_counter()
    try:
        value = fn()
    except Exception as exc:
        trace.append(
            trace_step(
                name,
                status="error",
                duration_ms=elapsed_ms(started),
                summary=f"{type(exc).__name__}: {exc}",
            )
        )
        raise
    trace.append(
        trace_step(
            name,
            status="ok",
            duration_ms=elapsed_ms(started),
            summary=summary,
        )
    )
    return value


def inspect_guardrail(platform: Any, text: str) -> Dict[str, Any]:
    """Run the generic guardrail pipeline locally or from the platform."""

    from ..platform.guardrails import GuardrailPipeline

    pipeline = getattr(platform, "guardrails", None) if platform is not None else None
    source = "platform.GuardrailPipeline"
    if pipeline is None:
        pipeline = GuardrailPipeline()
        source = "local.GuardrailPipeline"
    result = pipeline.inspect(str(text or ""))
    public = result.public() if hasattr(result, "public") else {}
    redacted_text = str(getattr(result, "redacted_text", "") or "")
    return {
        "allowed": bool(public.get("allowed", getattr(result, "allowed", True))),
        "risk": str(public.get("risk", getattr(result, "risk", "none"))),
        "reasons": [
            str(item)
            for item in (public.get("reasons") or getattr(result, "reasons", ()))
        ],
        "pii_redacted": bool(public.get("redacted")),
        "safe_task": (
            redacted_text
            if public.get("redacted") and redacted_text
            else str(text or "")
        ),
        "source": source,
    }
