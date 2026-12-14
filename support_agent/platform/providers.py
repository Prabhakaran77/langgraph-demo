"""Provider-independent LLM abstraction, model routing, and cost tracking.

No live paid-provider call is made unless ``allow_live`` is explicitly true and
credentials are configured.  Tests use deterministic or fake-transport providers.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from .metrics import PROVIDER_COST, PROVIDER_REQUESTS, PROVIDER_TOKENS
from .models import ModelSpec, ProviderResponse


class ProviderError(RuntimeError):
    code = "provider_error"


class ProviderUnavailable(ProviderError):
    code = "provider_unavailable"


class ProviderConfigurationError(ProviderError):
    code = "provider_configuration_invalid"


class ProviderBudgetExceeded(ProviderError):
    code = "provider_budget_exceeded"


class ChatProvider:
    name = "base"

    def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str,
        max_tokens: int = 512,
        temperature: float = 0.0,
        **kwargs: Any,
    ) -> ProviderResponse:
        raise NotImplementedError

    def available(self) -> bool:
        return True


class DeterministicProvider(ChatProvider):
    """Offline provider used by tests, demos, and deterministic experiments."""

    name = "deterministic"

    def __init__(self, prefix: str = "Offline answer"):
        self.prefix = prefix

    def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str = "deterministic-local",
        max_tokens: int = 512,
        temperature: float = 0.0,
        **kwargs: Any,
    ) -> ProviderResponse:
        started = time.perf_counter()
        last = ""
        for message in reversed(list(messages)):
            if message.get("role") == "user":
                last = str(message.get("content") or "")
                break
        text = f"{self.prefix}: {last.strip()[:max_tokens]}"
        return ProviderResponse(
            text=text,
            model=model,
            provider=self.name,
            input_tokens=sum(len(str(m.get("content") or "")) for m in messages) // 4,
            output_tokens=max(1, len(text) // 4),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )


class CallableProvider(ChatProvider):
    """Wrap an injected callable, which makes framework adapters testable."""

    name = "callable"

    def __init__(
        self,
        invoke: Callable[[Sequence[Mapping[str, str]], str, int], str],
        *,
        name: str = "callable",
        available: bool = True,
    ):
        self._invoke = invoke
        self.name = name
        self._available = bool(available)

    def available(self) -> bool:
        return self._available

    def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str,
        max_tokens: int = 512,
        temperature: float = 0.0,
        **kwargs: Any,
    ) -> ProviderResponse:
        started = time.perf_counter()
        text = self._invoke(messages, model, max_tokens)
        return ProviderResponse(
            text=str(text),
            model=model,
            provider=self.name,
            input_tokens=sum(len(str(m.get("content") or "")) for m in messages) // 4,
            output_tokens=max(1, len(str(text)) // 4),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )


@dataclass
class HTTPChatProvider(ChatProvider):
    """Minimal JSON chat transport with an injectable HTTP function.

    The default transport is only used when ``allow_live`` is true.  Supplying
    ``transport`` keeps tests and offline experiments deterministic.
    """

    name: str = "http"
    endpoint: str = ""
    api_key: str = field(default="", repr=False)
    model: str = ""
    allow_live: bool = False
    transport: Optional[Callable[[str, Dict[str, str], bytes, float], bytes]] = None
    timeout_seconds: float = 30.0
    headers: Dict[str, str] = field(default_factory=dict)

    def available(self) -> bool:
        return bool(self.endpoint) and (self.allow_live or self.transport is not None)

    def _request_body(
        self, messages: Sequence[Mapping[str, str]], max_tokens: int, temperature: float
    ) -> Dict[str, Any]:
        return {
            "model": self.model,
            "messages": list(messages),
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

    def _parse_response(self, payload: Mapping[str, Any]) -> str:
        choices = payload.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0]
            if isinstance(first, Mapping):
                message = first.get("message")
                if isinstance(message, Mapping):
                    return str(message.get("content") or "")
                return str(first.get("text") or "")
        if "candidates" in payload:
            candidates = payload.get("candidates")
            if isinstance(candidates, list) and candidates:
                content = candidates[0].get("content") if isinstance(candidates[0], Mapping) else {}
                parts = content.get("parts") if isinstance(content, Mapping) else []
                if isinstance(parts, list) and parts:
                    return str(parts[0].get("text") or "")
        return str(payload.get("text") or "")

    def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        model: str = "",
        max_tokens: int = 512,
        temperature: float = 0.0,
        **kwargs: Any,
    ) -> ProviderResponse:
        if not self.available():
            raise ProviderUnavailable(
                f"{self.name} is not configured; set credentials and ALLOW_LIVE_PROVIDER_CALLS=1"
            )
        model_name = model or self.model
        body = self._request_body(messages, max_tokens, temperature)
        body["model"] = model_name
        encoded = json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json", **self.headers}
        if self.api_key:
            headers.setdefault("Authorization", f"Bearer {self.api_key}")
        started = time.perf_counter()
        if self.transport is not None:
            raw = self.transport(self.endpoint, headers, encoded, self.timeout_seconds)
        else:
            request = urllib.request.Request(
                self.endpoint, data=encoded, headers=headers, method="POST"
            )
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read()
        payload = json.loads(raw.decode("utf-8"))
        text = self._parse_response(payload)
        usage = payload.get("usage") if isinstance(payload.get("usage"), Mapping) else {}
        return ProviderResponse(
            text=text,
            model=model_name,
            provider=self.name,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            metadata={"endpoint": self.endpoint},
        )


class GeminiProvider(HTTPChatProvider):
    def __init__(self, **kwargs: Any):
        super().__init__(
            name="gemini",
            endpoint=kwargs.pop(
                "endpoint",
                "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            ),
            **kwargs,
        )


class BedrockProvider(HTTPChatProvider):
    def __init__(self, **kwargs: Any):
        super().__init__(
            name="bedrock",
            endpoint=kwargs.pop("endpoint", ""),
            **kwargs,
        )


class AzureOpenAIProvider(HTTPChatProvider):
    def __init__(self, **kwargs: Any):
        super().__init__(
            name="azure-openai",
            endpoint=kwargs.pop("endpoint", ""),
            **kwargs,
        )


class VertexProvider(HTTPChatProvider):
    def __init__(self, **kwargs: Any):
        super().__init__(
            name="vertex",
            endpoint=kwargs.pop("endpoint", ""),
            **kwargs,
        )


DEFAULT_MODELS: Dict[str, ModelSpec] = {
    "deterministic-local": ModelSpec(
        "deterministic-local",
        "deterministic",
        context_window=32_768,
        local=True,
        capabilities=("chat", "planning", "evaluation"),
    ),
    "gemini-3.1-flash-lite": ModelSpec(
        "gemini-3.1-flash-lite",
        "gemini",
        context_window=1_000_000,
        input_cost_per_1k=0.000075,
        output_cost_per_1k=0.0003,
        capabilities=("chat", "planning", "evaluation", "tools"),
    ),
    "bedrock-claude-haiku": ModelSpec(
        "bedrock-claude-haiku",
        "bedrock",
        context_window=200_000,
        input_cost_per_1k=0.00025,
        output_cost_per_1k=0.00125,
        capabilities=("chat", "planning", "evaluation", "tools"),
    ),
    "azure-gpt-4o-mini": ModelSpec(
        "azure-gpt-4o-mini",
        "azure-openai",
        context_window=128_000,
        input_cost_per_1k=0.00015,
        output_cost_per_1k=0.0006,
        capabilities=("chat", "planning", "evaluation", "tools"),
    ),
    "vertex-gemini-flash": ModelSpec(
        "vertex-gemini-flash",
        "vertex",
        context_window=1_000_000,
        input_cost_per_1k=0.000075,
        output_cost_per_1k=0.0003,
        capabilities=("chat", "planning", "evaluation", "tools"),
    ),
}


class ProviderRegistry:
    def __init__(self, models: Optional[Mapping[str, ModelSpec]] = None):
        self._providers: Dict[str, ChatProvider] = {}
        self._models: Dict[str, ModelSpec] = dict(models or DEFAULT_MODELS)

    def register(self, provider: ChatProvider, models: Iterable[ModelSpec] = ()) -> None:
        self._providers[provider.name] = provider
        for model in models:
            self._models[model.name] = model

    def provider_for(self, model: str) -> ChatProvider:
        spec = self._models.get(model)
        if spec is None:
            raise ProviderConfigurationError(f"unknown model {model!r}")
        provider = self._providers.get(spec.provider)
        if provider is None:
            raise ProviderUnavailable(f"no provider registered for {spec.provider!r}")
        return provider

    def model(self, name: str) -> ModelSpec:
        try:
            return self._models[name]
        except KeyError as exc:
            raise ProviderConfigurationError(f"unknown model {name!r}") from exc

    def models(self) -> List[ModelSpec]:
        return sorted(self._models.values(), key=lambda item: item.name)

    def available_models(self) -> List[ModelSpec]:
        available: List[ModelSpec] = []
        for spec in self.models():
            provider = self._providers.get(spec.provider)
            if provider is not None and provider.available():
                available.append(spec)
        return available

    def complete(
        self,
        model: str,
        messages: Sequence[Mapping[str, str]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> ProviderResponse:
        provider = self.provider_for(model)
        try:
            response = provider.complete(
                messages,
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        except Exception:
            PROVIDER_REQUESTS.inc(
                {"provider": provider.name, "model": model, "outcome": "error"}
            )
            raise
        spec = self.model(model)
        response = ProviderResponse(
            text=response.text,
            model=response.model,
            provider=response.provider,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cost_usd=spec.estimate_cost(response.input_tokens, response.output_tokens),
            latency_ms=response.latency_ms,
            metadata=response.metadata,
        )
        labels = {"provider": response.provider, "model": response.model}
        PROVIDER_REQUESTS.inc({**labels, "outcome": "success"})
        PROVIDER_TOKENS.inc({**labels, "kind": "input"}, response.input_tokens)
        PROVIDER_TOKENS.inc({**labels, "kind": "output"}, response.output_tokens)
        PROVIDER_COST.inc(labels, response.cost_usd)
        return response

    def public(self) -> List[Dict[str, Any]]:
        available = {spec.name for spec in self.available_models()}
        return [
            {
                "name": spec.name,
                "provider": spec.provider,
                "context_window": spec.context_window,
                "capabilities": list(spec.capabilities),
                "local": spec.local,
                "available": spec.name in available,
                "input_cost_per_1k": spec.input_cost_per_1k,
                "output_cost_per_1k": spec.output_cost_per_1k,
            }
            for spec in self.models()
        ]


@dataclass(frozen=True)
class RoutingDecision:
    task: str
    model: str
    reason: str
    estimated_max_cost: float = 0.0


class ModelRouter:
    """Task-aware routing with availability and budget constraints."""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        policy: Optional[Mapping[str, Sequence[str]]] = None,
        max_cost_usd: float = 0.25,
    ):
        self.registry = registry
        self.policy = dict(
            policy
            or {
                "chat": ("deterministic-local", "gemini-3.1-flash-lite", "azure-gpt-4o-mini"),
                "planning": ("deterministic-local", "gemini-3.1-flash-lite"),
                "evaluation": ("deterministic-local", "gemini-3.1-flash-lite"),
                "bulk": ("deterministic-local",),
            }
        )
        self.max_cost_usd = float(max_cost_usd)

    def choose(self, task: str, *, estimated_tokens: int = 1000) -> RoutingDecision:
        candidates = self.policy.get(task) or self.policy.get("chat") or ()
        available = {spec.name for spec in self.registry.available_models()}
        for name in candidates:
            try:
                spec = self.registry.model(name)
            except ProviderConfigurationError:
                continue
            estimated = spec.estimate_cost(estimated_tokens, estimated_tokens // 2)
            if name in available and estimated <= self.max_cost_usd:
                return RoutingDecision(
                    task=task,
                    model=name,
                    reason="available_within_budget",
                    estimated_max_cost=estimated,
                )
        raise ProviderUnavailable(
            f"no available model for task {task!r} within the configured budget"
        )


@dataclass
class UsageRecord:
    request_id: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: float

    def public(self) -> Dict[str, Any]:
        return {
            "request_id": self.request_id,
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": self.cost_usd,
            "latency_ms": self.latency_ms,
        }


class UsageLedger:
    def __init__(self, max_records: int = 500):
        self.max_records = max(1, int(max_records))
        self.records: List[UsageRecord] = []

    def record(self, request_id: str, response: ProviderResponse) -> UsageRecord:
        record = UsageRecord(
            request_id=request_id,
            model=response.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cost_usd=response.cost_usd,
            latency_ms=response.latency_ms,
        )
        self.records.append(record)
        if len(self.records) > self.max_records:
            self.records = self.records[-self.max_records :]
        return record

    def summary(self) -> Dict[str, Any]:
        return {
            "requests": len(self.records),
            "input_tokens": sum(record.input_tokens for record in self.records),
            "output_tokens": sum(record.output_tokens for record in self.records),
            "cost_usd": round(sum(record.cost_usd for record in self.records), 6),
            "by_model": {
                model: {
                    "requests": sum(1 for record in self.records if record.model == model),
                    "cost_usd": round(
                        sum(
                            record.cost_usd
                            for record in self.records
                            if record.model == model
                        ),
                        6,
                    ),
                }
                for model in sorted({record.model for record in self.records})
            },
        }


def build_default_registry(allow_live: bool = False) -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register(DeterministicProvider())
    registry.register(
        GeminiProvider(
            api_key=os.getenv("GEMINI_API_KEY", ""),
            allow_live=allow_live and bool(os.getenv("GEMINI_API_KEY")),
            model="gemini-3.1-flash-lite",
        )
    )
    registry.register(
        BedrockProvider(
            api_key=os.getenv("AWS_BEARER_TOKEN_BEDROCK", ""),
            endpoint=os.getenv("BEDROCK_ENDPOINT", ""),
            allow_live=allow_live and bool(os.getenv("AWS_BEARER_TOKEN_BEDROCK")),
            model="bedrock-claude-haiku",
        )
    )
    registry.register(
        AzureOpenAIProvider(
            api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
            endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", ""),
            allow_live=allow_live and bool(os.getenv("AZURE_OPENAI_API_KEY")),
            model="azure-gpt-4o-mini",
        )
    )
    registry.register(
        VertexProvider(
            api_key=os.getenv("VERTEX_API_KEY", ""),
            endpoint=os.getenv("VERTEX_ENDPOINT", ""),
            allow_live=allow_live and bool(os.getenv("VERTEX_API_KEY")),
            model="vertex-gemini-flash",
        )
    )
    return registry
