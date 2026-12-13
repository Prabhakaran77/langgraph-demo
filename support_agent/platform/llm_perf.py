"""Provider-independent LLM caching, routing, budgets, and local serving.

The platform supports several hosted providers behind one small interface.  This
module adds the production controls that must not depend on a specific vendor:

* an opt-in response cache (in-memory or durable SQLite) keyed by a caller
  supplied scope, so prompts are never shared across tenants by accident;
* deterministic-only caching by default (``temperature == 0``);
* ordered routing with bounded fallback between configured models;
* pre-call cost/token budgets and post-call latency accounting;
* an honest vLLM (OpenAI-compatible) interface with quantization metadata.

No provider is called live here.  Tests use deterministic or injected
transports.  Cached responses are marked as cached and are never counted as a
new provider call or a new cost.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .metrics import (
    LLM_CACHE_EVENTS,
    LLM_LATENCY_BUDGET,
    LLM_ROUTING,
    PROVIDER_COST,
    PROVIDER_REQUESTS,
)
from .models import ModelSpec, ProviderResponse
from .providers import (
    ChatProvider,
    HTTPChatProvider,
    ModelRouter,
    ProviderBudgetExceeded,
    ProviderConfigurationError,
    ProviderError,
    ProviderRegistry,
    ProviderUnavailable,
)

DEFAULT_CACHE_TTL_SECONDS = 3600.0
DEFAULT_CACHE_MAX_ENTRIES = 512


def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def cache_key(
    *,
    provider: str,
    model: str,
    messages: Sequence[Mapping[str, str]],
    max_tokens: int,
    temperature: float,
    scope: str,
) -> str:
    """Build a cache key that includes the tenant/caller scope."""

    payload = {
        "provider": str(provider),
        "model": str(model),
        "messages": [
            {
                "role": str(message.get("role") or ""),
                "content": str(message.get("content") or ""),
            }
            for message in messages
        ],
        "max_tokens": int(max_tokens),
        "temperature": round(float(temperature), 6),
        "scope": str(scope),
    }
    return hashlib.sha256(_stable_json(payload).encode("utf-8")).hexdigest()


def _response_to_json(response: ProviderResponse) -> str:
    return _stable_json(asdict(response))


def _response_from_json(text: str) -> Optional[ProviderResponse]:
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, Mapping):
        return None
    try:
        return ProviderResponse(
            text=str(payload.get("text") or ""),
            model=str(payload.get("model") or ""),
            provider=str(payload.get("provider") or ""),
            input_tokens=int(payload.get("input_tokens") or 0),
            output_tokens=int(payload.get("output_tokens") or 0),
            cost_usd=float(payload.get("cost_usd") or 0.0),
            latency_ms=float(payload.get("latency_ms") or 0.0),
            metadata=dict(payload.get("metadata") or {}),
        )
    except (TypeError, ValueError):
        return None


class ResponseCache:
    """Minimal cache protocol; implementable by Redis or a shared store."""

    def get(self, key: str) -> Optional[ProviderResponse]:
        raise NotImplementedError

    def set(self, key: str, response: ProviderResponse) -> None:
        raise NotImplementedError

    def stats(self) -> Dict[str, Any]:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError


class InMemoryResponseCache(ResponseCache):
    def __init__(
        self,
        *,
        max_entries: int = DEFAULT_CACHE_MAX_ENTRIES,
        ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
        clock: Any = None,
    ) -> None:
        self.max_entries = max(1, int(max_entries))
        self.ttl_seconds = max(1.0, float(ttl_seconds))
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._entries: "OrderedDict[str, Tuple[float, ProviderResponse]]" = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._stores = 0
        self._evictions = 0

    def _prune_locked(self, now: float) -> None:
        expired = [
            key
            for key, (expires_at, _response) in self._entries.items()
            if expires_at <= now
        ]
        for key in expired:
            self._entries.pop(key, None)

    def get(self, key: str) -> Optional[ProviderResponse]:
        now = self._clock()
        with self._lock:
            self._prune_locked(now)
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                return None
            self._entries.move_to_end(key)
            self._hits += 1
            return entry[1]

    def set(self, key: str, response: ProviderResponse) -> None:
        now = self._clock()
        with self._lock:
            self._prune_locked(now)
            self._entries[key] = (now + self.ttl_seconds, response)
            self._entries.move_to_end(key)
            self._stores += 1
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
                self._evictions += 1

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "backend": "memory",
                "entries": len(self._entries),
                "max_entries": self.max_entries,
                "ttl_seconds": self.ttl_seconds,
                "hits": self._hits,
                "misses": self._misses,
                "stores": self._stores,
                "evictions": self._evictions,
            }

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_response_cache (
    cache_key   TEXT PRIMARY KEY,
    response    TEXT NOT NULL,
    created_at  REAL NOT NULL,
    expires_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_llm_cache_expiry
    ON llm_response_cache(expires_at);
"""


class SQLiteResponseCache(ResponseCache):
    """Durable response cache that survives process restarts."""

    def __init__(
        self,
        db_path: Path | str,
        *,
        max_entries: int = DEFAULT_CACHE_MAX_ENTRIES,
        ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
        clock: Any = None,
    ) -> None:
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_entries = max(1, int(max_entries))
        self.ttl_seconds = max(1.0, float(ttl_seconds))
        self._clock = clock or time.time
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(CACHE_SCHEMA)
        self._hits = 0
        self._misses = 0
        self._stores = 0
        self._evictions = 0

    def _connect(self) -> Any:
        from contextlib import contextmanager

        @contextmanager
        def manager():
            conn = sqlite3.connect(str(self.db_path), timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

        return manager()

    def _now(self) -> float:
        return float(self._clock())

    def get(self, key: str) -> Optional[ProviderResponse]:
        now = self._now()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT response, expires_at FROM llm_response_cache "
                "WHERE cache_key = ?",
                (str(key),),
            ).fetchone()
            if row is None or float(row["expires_at"]) <= now:
                if row is not None:
                    conn.execute(
                        "DELETE FROM llm_response_cache WHERE cache_key = ?",
                        (str(key),),
                    )
                self._misses += 1
                return None
            self._hits += 1
            return _response_from_json(str(row["response"]))

    def set(self, key: str, response: ProviderResponse) -> None:
        now = self._now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO llm_response_cache "
                "(cache_key, response, created_at, expires_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(cache_key) DO UPDATE SET response=excluded.response, "
                "created_at=excluded.created_at, expires_at=excluded.expires_at",
                (
                    str(key),
                    _response_to_json(response),
                    now,
                    now + self.ttl_seconds,
                ),
            )
            conn.execute(
                "DELETE FROM llm_response_cache WHERE expires_at <= ?", (now,)
            )
            excess = conn.execute(
                "SELECT COUNT(*) FROM llm_response_cache"
            ).fetchone()[0]
            if int(excess) > self.max_entries:
                conn.execute(
                    "DELETE FROM llm_response_cache WHERE cache_key IN ("
                    "SELECT cache_key FROM llm_response_cache "
                    "ORDER BY created_at ASC LIMIT ?)",
                    (int(excess) - self.max_entries,),
                )
                self._evictions += int(excess) - self.max_entries
            self._stores += 1

    def stats(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            entries = int(
                conn.execute("SELECT COUNT(*) FROM llm_response_cache").fetchone()[0]
            )
        return {
            "backend": "sqlite",
            "entries": entries,
            "max_entries": self.max_entries,
            "ttl_seconds": self.ttl_seconds,
            "hits": self._hits,
            "misses": self._misses,
            "stores": self._stores,
            "evictions": self._evictions,
        }

    def clear(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM llm_response_cache")


@dataclass(frozen=True)
class LLMBudget:
    """Hard budget for one executor lifecycle or one request."""

    max_cost_usd: float = 0.25
    max_total_tokens: int = 200_000
    max_latency_ms: float = 30_000.0

    def public(self) -> Dict[str, Any]:
        return {
            "max_cost_usd": round(float(self.max_cost_usd), 6),
            "max_total_tokens": int(self.max_total_tokens),
            "max_latency_ms": float(self.max_latency_ms),
        }


class BudgetTracker:
    def __init__(self, budget: LLMBudget, *, lock: Optional[Any] = None):
        self.budget = budget
        self._lock = lock or threading.RLock()
        self.spent_usd = 0.0
        self.input_tokens = 0
        self.output_tokens = 0
        self.requests = 0
        self.latency_violations = 0

    def estimate(
        self, spec: ModelSpec, *, estimated_input_tokens: int, max_output_tokens: int
    ) -> float:
        return spec.estimate_cost(
            max(0, int(estimated_input_tokens)),
            max(0, int(max_output_tokens)),
        )

    def check(
        self,
        spec: ModelSpec,
        *,
        estimated_input_tokens: int,
        max_output_tokens: int,
    ) -> float:
        estimate = self.estimate(
            spec,
            estimated_input_tokens=estimated_input_tokens,
            max_output_tokens=max_output_tokens,
        )
        with self._lock:
            projected_cost = self.spent_usd + estimate
            projected_tokens = (
                self.input_tokens
                + self.output_tokens
                + max(0, int(estimated_input_tokens))
                + max(0, int(max_output_tokens))
            )
        if projected_cost > float(self.budget.max_cost_usd) + 1e-9:
            raise ProviderBudgetExceeded(
                f"estimated cost ${estimate:.6f} would exceed the "
                f"${self.budget.max_cost_usd:.6f} LLM budget"
            )
        if projected_tokens > int(self.budget.max_total_tokens):
            raise ProviderBudgetExceeded(
                "estimated tokens would exceed the configured LLM token budget"
            )
        return estimate

    def charge(self, response: ProviderResponse) -> bool:
        """Record actual usage; returns whether the latency budget was met."""

        with self._lock:
            self.spent_usd = round(self.spent_usd + float(response.cost_usd), 6)
            self.input_tokens += max(0, int(response.input_tokens))
            self.output_tokens += max(0, int(response.output_tokens))
            self.requests += 1
            latency_ok = float(response.latency_ms) <= float(
                self.budget.max_latency_ms
            )
            if not latency_ok:
                self.latency_violations += 1
        if self.spent_usd > float(self.budget.max_cost_usd) + 1e-9:
            raise ProviderBudgetExceeded(
                f"actual LLM cost ${self.spent_usd:.6f} exceeded the "
                f"${self.budget.max_cost_usd:.6f} budget"
            )
        return latency_ok

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "budget": self.budget.public(),
                "requests": self.requests,
                "spent_usd": round(self.spent_usd, 6),
                "remaining_usd": round(
                    float(self.budget.max_cost_usd) - self.spent_usd, 6
                ),
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "latency_violations": self.latency_violations,
            }


@dataclass(frozen=True)
class LLMResult:
    response: ProviderResponse
    task: str
    model: str
    cached: bool
    attempts: int
    routing_reason: str
    latency_budget_ok: bool = True
    cache_scope_set: bool = True

    def public(self) -> Dict[str, Any]:
        return {
            "text": self.response.text,
            "model": self.model,
            "provider": self.response.provider,
            "task": self.task,
            "cached": self.cached,
            "attempts": self.attempts,
            "routing_reason": self.routing_reason,
            "latency_budget_ok": self.latency_budget_ok,
            "cache_scope_set": self.cache_scope_set,
            "input_tokens": self.response.input_tokens,
            "output_tokens": self.response.output_tokens,
            "cost_usd": self.response.cost_usd,
            "latency_ms": self.response.latency_ms,
        }


class LLMExecutor:
    """Route, cache, budget, and fall back across provider models."""

    def __init__(
        self,
        registry: ProviderRegistry,
        router: Optional[ModelRouter] = None,
        *,
        cache: Optional[ResponseCache] = None,
        budget: Optional[LLMBudget] = None,
        default_cache_scope: str = "",
        max_attempts: int = 3,
    ) -> None:
        self.registry = registry
        self.router = router or ModelRouter(registry)
        self.cache = cache
        self.budget = budget or LLMBudget()
        self.tracker = BudgetTracker(self.budget)
        self.default_cache_scope = str(default_cache_scope or "")
        self.max_attempts = max(1, min(8, int(max_attempts)))

    def _candidates(self, task: str, *, estimated_tokens: int) -> List[Tuple[str, str]]:
        policy = self.router.policy.get(task) or self.router.policy.get("chat") or ()
        available = {spec.name for spec in self.registry.available_models()}
        ordered: List[Tuple[str, str]] = []
        seen: set[str] = set()
        for name in policy:
            if name in seen or name not in available:
                continue
            seen.add(name)
            ordered.append((name, "policy"))
        if not ordered:
            decision = self.router.choose(task, estimated_tokens=estimated_tokens)
            ordered.append((decision.model, decision.reason))
        return ordered[: self.max_attempts]

    def complete(
        self,
        task: str,
        messages: Sequence[Mapping[str, str]],
        *,
        cache_scope: str = "",
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> LLMResult:
        if not messages:
            raise ProviderConfigurationError("messages must not be empty")
        scope = str(cache_scope or self.default_cache_scope or "").strip()
        estimated_input = (
            sum(len(str(message.get("content") or "")) for message in messages) // 4
            + 8
        )
        candidates = self._candidates(task, estimated_tokens=estimated_input)
        errors: List[str] = []
        for attempt, (model, reason) in enumerate(candidates, start=1):
            spec = self.registry.model(model)
            try:
                self.tracker.check(
                    spec,
                    estimated_input_tokens=estimated_input,
                    max_output_tokens=max_tokens,
                )
            except ProviderBudgetExceeded as exc:
                errors.append(f"{model}: {exc}")
                LLM_ROUTING.inc(
                    {"task": str(task)[:40], "model": model, "outcome": "budget"}
                )
                continue

            key = cache_key(
                provider=spec.provider,
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                scope=scope,
            )
            cacheable = (
                self.cache is not None and bool(scope) and float(temperature) == 0.0
            )
            if cacheable:
                cached = self.cache.get(key)
                if cached is not None:
                    cached_response = ProviderResponse(
                        text=cached.text,
                        model=cached.model or model,
                        provider=cached.provider or spec.provider,
                        input_tokens=0,
                        output_tokens=0,
                        cost_usd=0.0,
                        latency_ms=0.0,
                        metadata={
                            **dict(cached.metadata),
                            "cache_hit": True,
                            "cached_cost_usd": cached.cost_usd,
                            "cached_latency_ms": cached.latency_ms,
                        },
                    )
                    LLM_CACHE_EVENTS.inc({"result": "hit"})
                    return LLMResult(
                        response=cached_response,
                        task=str(task),
                        model=model,
                        cached=True,
                        attempts=attempt,
                        routing_reason=reason,
                        latency_budget_ok=True,
                        cache_scope_set=True,
                    )

            if self.cache is None:
                LLM_CACHE_EVENTS.inc({"result": "disabled"})
            elif not scope:
                LLM_CACHE_EVENTS.inc({"result": "no_scope"})
            elif float(temperature) != 0.0:
                LLM_CACHE_EVENTS.inc({"result": "nondeterministic"})
            else:
                LLM_CACHE_EVENTS.inc({"result": "miss"})

            try:
                response = self.registry.complete(
                    model,
                    messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
            except Exception as exc:  # noqa: BLE001 - fallback is the point
                errors.append(f"{model}: {type(exc).__name__}: {exc}")
                LLM_ROUTING.inc(
                    {"task": str(task)[:40], "model": model, "outcome": "error"}
                )
                PROVIDER_REQUESTS.inc(
                    {"provider": spec.provider, "model": model, "outcome": "fallback"}
                )
                continue

            latency_ok = self.tracker.charge(response)
            if not latency_ok:
                LLM_LATENCY_BUDGET.inc(
                    {"provider": response.provider, "model": response.model}
                )
            if cacheable:
                self.cache.set(key, response)  # type: ignore[union-attr]
                LLM_CACHE_EVENTS.inc({"result": "store"})
            LLM_ROUTING.inc(
                {
                    "task": str(task)[:40],
                    "model": model,
                    "outcome": "selected" if attempt == 1 else "fallback",
                }
            )
            return LLMResult(
                response=response,
                task=str(task),
                model=model,
                cached=False,
                attempts=attempt,
                routing_reason=reason if attempt == 1 else "fallback",
                latency_budget_ok=latency_ok,
                cache_scope_set=bool(scope),
            )

        LLM_ROUTING.inc(
            {"task": str(task)[:40], "model": "", "outcome": "unavailable"}
        )
        raise ProviderUnavailable(
            "no LLM candidate succeeded within the configured budget: "
            + "; ".join(errors[:3])
        )

    def public(self) -> Dict[str, Any]:
        return {
            "cache": (
                self.cache.stats()
                if self.cache is not None
                else {"backend": "disabled", "entries": 0}
            ),
            "cache_enabled": self.cache is not None,
            "default_cache_scope_configured": bool(self.default_cache_scope),
            "deterministic_only_caching": True,
            "budget": self.tracker.summary(),
            "routing": {
                "policy": {
                    task: list(models)
                    for task, models in self.router.policy.items()
                },
                "max_attempts": self.max_attempts,
                "fallback": True,
            },
            "safe_optimization": {
                "shared_scope_requires_explicit_value": True,
                "nondeterministic_responses_cached": False,
                "cached_calls_rebilled": False,
            },
            "live": False,
        }


# -- local serving (vLLM / OpenAI-compatible) --------------------------------

QUANTIZATION_METHODS = {"none", "fp8", "awq", "gptq", "int4", "int8", "gguf"}


@dataclass(frozen=True)
class QuantizationProfile:
    """Description of the served weights; not a performance claim."""

    method: str = "none"
    bits: int = 16
    group_size: int = 0
    kv_cache_dtype: str = "auto"
    gpu_memory_utilization: float = 0.9
    max_model_len: int = 8192

    def __post_init__(self) -> None:
        method = str(self.method).strip().lower()
        if method not in QUANTIZATION_METHODS:
            raise ValueError(f"unsupported quantization method {self.method!r}")
        if int(self.bits) not in {4, 8, 16, 32}:
            raise ValueError("quantization bits must be 4, 8, 16, or 32")
        if not (0.0 < float(self.gpu_memory_utilization) <= 1.0):
            raise ValueError("gpu_memory_utilization must be in (0, 1]")
        if int(self.max_model_len) <= 0:
            raise ValueError("max_model_len must be positive")

    def public(self) -> Dict[str, Any]:
        return {
            "method": str(self.method).strip().lower(),
            "bits": int(self.bits),
            "group_size": int(self.group_size),
            "kv_cache_dtype": str(self.kv_cache_dtype),
            "gpu_memory_utilization": float(self.gpu_memory_utilization),
            "max_model_len": int(self.max_model_len),
        }


@dataclass(frozen=True)
class VLLMSettings:
    base_url: str = ""
    model: str = ""
    api_key_env: str = "NEXUS_VLLM_API_KEY"
    allow_live: bool = False
    quantization: QuantizationProfile = field(default_factory=QuantizationProfile)

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    def public(self) -> Dict[str, Any]:
        return {
            "configured": self.configured,
            "base_url": self.base_url.rstrip("/"),
            "model": self.model,
            "api_key_env": self.api_key_env,
            "api_key_configured": bool(os.getenv(self.api_key_env)),
            "allow_live": bool(self.allow_live),
            "quantization": self.quantization.public(),
            "live": False,
            "note": (
                "Interface and configuration only. This process has not "
                "verified GPU availability, model weights, throughput, or "
                "latency; run the server and benchmark it before claiming "
                "performance."
            ),
        }


def vllm_settings_from_env(
    environ: Optional[Mapping[str, str]] = None,
) -> VLLMSettings:
    env = environ if environ is not None else os.environ
    base_url = str(env.get("NEXUS_VLLM_BASE_URL") or "").strip()
    model = str(env.get("NEXUS_VLLM_MODEL") or "").strip()
    allow_live = str(env.get("NEXUS_VLLM_ALLOW_LIVE") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    try:
        profile = QuantizationProfile(
            method=str(env.get("NEXUS_VLLM_QUANTIZATION") or "none"),
            bits=int(env.get("NEXUS_VLLM_QUANTIZATION_BITS") or 16),
            group_size=int(env.get("NEXUS_VLLM_GROUP_SIZE") or 0),
            kv_cache_dtype=str(env.get("NEXUS_VLLM_KV_CACHE_DTYPE") or "auto"),
            gpu_memory_utilization=float(
                env.get("NEXUS_VLLM_GPU_MEMORY_UTILIZATION") or 0.9
            ),
            max_model_len=int(env.get("NEXUS_VLLM_MAX_MODEL_LEN") or 8192),
        )
    except (TypeError, ValueError):
        profile = QuantizationProfile()
    return VLLMSettings(
        base_url=base_url,
        model=model,
        api_key_env=str(env.get("NEXUS_VLLM_API_KEY_ENV") or "NEXUS_VLLM_API_KEY"),
        allow_live=allow_live,
        quantization=profile,
    )


class VLLMProvider(HTTPChatProvider):
    """OpenAI-compatible local server interface with quantization metadata."""

    def __init__(
        self,
        *,
        endpoint: str,
        model: str,
        api_key: str = "",
        allow_live: bool = False,
        transport: Any = None,
        quantization: Optional[QuantizationProfile] = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        super().__init__(
            name="vllm",
            endpoint=endpoint,
            model=model,
            api_key=api_key,
            allow_live=allow_live,
            transport=transport,
            timeout_seconds=timeout_seconds,
        )
        self.quantization = quantization or QuantizationProfile()

    def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str = "",
        max_tokens: int = 512,
        temperature: float = 0.0,
        **kwargs: Any,
    ) -> ProviderResponse:
        response = super().complete(
            messages,
            model=model or self.model,
            max_tokens=max_tokens,
            temperature=temperature,
            **kwargs,
        )
        metadata = dict(response.metadata)
        metadata["serving"] = "vllm"
        metadata["quantization"] = self.quantization.public()
        metadata["live"] = bool(self.allow_live and self.transport is None)
        return ProviderResponse(
            text=response.text,
            model=response.model,
            provider=self.name,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cost_usd=0.0,
            latency_ms=response.latency_ms,
            metadata=metadata,
        )


def build_vllm_provider(
    settings: Optional[VLLMSettings] = None,
    *,
    transport: Any = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Optional[VLLMProvider]:
    resolved = settings or vllm_settings_from_env(environ)
    if not resolved.configured:
        return None
    env = environ if environ is not None else os.environ
    return VLLMProvider(
        endpoint=resolved.base_url.rstrip("/") + "/v1/chat/completions",
        model=resolved.model,
        api_key=str(env.get(resolved.api_key_env) or ""),
        allow_live=resolved.allow_live and transport is None,
        transport=transport,
        quantization=resolved.quantization,
    )


def vllm_status(
    settings: Optional[VLLMSettings] = None,
    *,
    environ: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    resolved = settings or vllm_settings_from_env(environ)
    return resolved.public()
