"""Offline tests for the provider-independent LLM performance layer."""

from __future__ import annotations

from pathlib import Path

import pytest

from support_agent.platform.llm_perf import (
    InMemoryResponseCache,
    LLMBudget,
    LLMExecutor,
    SQLiteResponseCache,
    VLLMSettings,
    build_vllm_provider,
    cache_key,
    vllm_settings_from_env,
    vllm_status,
)
from support_agent.platform.models import ModelSpec, ProviderResponse
from support_agent.platform.providers import (
    CallableProvider,
    DeterministicProvider,
    ModelRouter,
    ProviderRegistry,
    ProviderUnavailable,
)


def _response(text: str = "answer") -> ProviderResponse:
    return ProviderResponse(
        text=text,
        model="deterministic-local",
        provider="deterministic",
        input_tokens=10,
        output_tokens=5,
        cost_usd=0.0001,
        latency_ms=12.0,
    )


def test_cache_key_isolated_by_scope_and_prompt() -> None:
    base = {
        "provider": "deterministic",
        "model": "deterministic-local",
        "messages": [{"role": "user", "content": "hello"}],
        "max_tokens": 128,
        "temperature": 0.0,
    }

    first = cache_key(scope="tenant-a", **base)
    assert first == cache_key(scope="tenant-a", **base)
    assert first != cache_key(scope="tenant-b", **base)
    assert first != cache_key(
        scope="tenant-a",
        **{**base, "messages": [{"role": "user", "content": "different"}]},
    )
    assert first != cache_key(scope="tenant-a", **{**base, "temperature": 0.5})


def test_in_memory_cache_hits_expiry_and_lru_eviction() -> None:
    now = [100.0]
    cache = InMemoryResponseCache(
        max_entries=2, ttl_seconds=10, clock=lambda: now[0]
    )

    cache.set("a", _response("a"))
    cache.set("b", _response("b"))
    assert cache.get("missing") is None
    assert cache.get("a").text == "a"  # keep "a" recently used

    cache.set("c", _response("c"))
    stats = cache.stats()
    assert stats["entries"] == 2
    assert stats["evictions"] == 1
    assert cache.get("b") is None
    assert cache.get("a").text == "a"

    now[0] += 11
    assert cache.get("a") is None
    assert cache.stats()["entries"] == 0
    cache.clear()
    assert cache.stats()["entries"] == 0


def test_sqlite_cache_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "llm-cache.db"
    cache = SQLiteResponseCache(path)
    cache.set("key-1", _response("durable"))

    reopened = SQLiteResponseCache(path)
    cached = reopened.get("key-1")
    assert cached is not None
    assert cached.text == "durable"
    assert cached.input_tokens == 10
    assert reopened.stats()["backend"] == "sqlite"
    assert reopened.stats()["entries"] == 1

    reopened.clear()
    assert reopened.get("key-1") is None


def test_executor_caches_only_scoped_deterministic_calls() -> None:
    registry = ProviderRegistry()
    registry.register(DeterministicProvider(prefix="offline"))
    executor = LLMExecutor(
        registry,
        cache=InMemoryResponseCache(),
        budget=LLMBudget(max_cost_usd=1.0, max_total_tokens=100_000),
        max_attempts=1,
    )
    messages = [{"role": "user", "content": "How do I install the VPN?"}]

    first = executor.complete("chat", messages, cache_scope="tenant-a")
    assert first.cached is False
    assert first.cache_scope_set is True
    assert first.response.metadata.get("cache_hit") is not True

    second = executor.complete("chat", messages, cache_scope="tenant-a")
    assert second.cached is True
    assert second.response.input_tokens == 0
    assert second.response.output_tokens == 0
    assert second.response.cost_usd == 0.0
    assert second.response.metadata["cache_hit"] is True
    assert second.response.metadata["cached_cost_usd"] == 0.0

    other_scope = executor.complete("chat", messages, cache_scope="tenant-b")
    assert other_scope.cached is False

    unscoped = executor.complete("chat", messages)
    assert unscoped.cached is False
    assert unscoped.cache_scope_set is False
    assert executor.public()["cache"]["hits"] == 1


def test_executor_does_not_cache_nondeterministic_calls() -> None:
    registry = ProviderRegistry()
    registry.register(DeterministicProvider())
    executor = LLMExecutor(
        registry,
        cache=InMemoryResponseCache(),
        budget=LLMBudget(max_cost_usd=1.0),
        max_attempts=1,
    )
    messages = [{"role": "user", "content": "hello"}]

    assert (
        executor.complete(
            "chat", messages, cache_scope="tenant-a", temperature=0.7
        ).cached
        is False
    )
    assert (
        executor.complete(
            "chat", messages, cache_scope="tenant-a", temperature=0.7
        ).cached
        is False
    )


def test_executor_falls_back_to_next_available_model() -> None:
    def failing(messages, model, max_tokens):
        raise RuntimeError("provider exploded")

    registry = ProviderRegistry(
        {
            "bad-model": ModelSpec(
                "bad-model", "bad", context_window=1000,
                input_cost_per_1k=0.0, output_cost_per_1k=0.0,
            ),
            "good-model": ModelSpec(
                "good-model", "good", context_window=1000,
                input_cost_per_1k=0.0, output_cost_per_1k=0.0,
            ),
        }
    )
    registry.register(CallableProvider(failing, name="bad"))
    registry.register(CallableProvider(lambda m, model, tokens: "recovered", name="good"))
    router = ModelRouter(registry, policy={"chat": ("bad-model", "good-model")})
    executor = LLMExecutor(
        registry,
        router,
        budget=LLMBudget(max_cost_usd=1.0, max_total_tokens=100_000),
        max_attempts=2,
    )

    result = executor.complete("chat", [{"role": "user", "content": "help"}])
    assert result.response.text == "recovered"
    assert result.model == "good-model"
    assert result.attempts == 2
    assert result.routing_reason == "fallback"


def test_executor_reports_budget_exhaustion_without_calling_provider() -> None:
    calls = []

    def provider(messages, model, max_tokens):
        calls.append(model)
        return "should not run"

    registry = ProviderRegistry(
        {
            "costly": ModelSpec(
                "costly",
                "costly-provider",
                context_window=10_000,
                input_cost_per_1k=10.0,
                output_cost_per_1k=10.0,
            )
        }
    )
    registry.register(CallableProvider(provider, name="costly-provider"))
    router = ModelRouter(registry, policy={"chat": ("costly",)})
    executor = LLMExecutor(
        registry,
        router,
        budget=LLMBudget(max_cost_usd=0.000001, max_total_tokens=100_000),
        max_attempts=1,
    )

    with pytest.raises(ProviderUnavailable, match="budget"):
        executor.complete("chat", [{"role": "user", "content": "hello"}])
    assert calls == []


def test_vllm_configuration_is_honest_and_offline() -> None:
    assert vllm_settings_from_env({}).configured is False
    assert build_vllm_provider(environ={}) is None
    status = vllm_status(environ={})
    assert status["configured"] is False
    assert status["live"] is False

    settings = vllm_settings_from_env(
        {
            "NEXUS_VLLM_BASE_URL": "http://127.0.0.1:8001/",
            "NEXUS_VLLM_MODEL": "local-model",
            "NEXUS_VLLM_QUANTIZATION": "fp8",
            "NEXUS_VLLM_QUANTIZATION_BITS": "8",
            "NEXUS_VLLM_GROUP_SIZE": "128",
        }
    )
    assert settings.configured is True
    assert settings.quantization.method == "fp8"
    provider = build_vllm_provider(
        settings,
        environ={},
        transport=lambda endpoint, headers, body, timeout: (
            b'{"choices":[{"message":{"content":"local answer"}}],'
            b'"usage":{"prompt_tokens":4,"completion_tokens":2}}'
        ),
    )
    assert provider is not None
    response = provider.complete([{"role": "user", "content": "hello"}])
    assert response.text == "local answer"
    assert response.provider == "vllm"
    assert response.cost_usd == 0.0
    assert response.metadata["serving"] == "vllm"
    assert response.metadata["quantization"]["method"] == "fp8"
    assert response.metadata["live"] is False
    assert vllm_status(settings=settings)["live"] is False


def test_vllm_invalid_quantization_falls_back_to_safe_defaults() -> None:
    settings = vllm_settings_from_env(
        {
            "NEXUS_VLLM_BASE_URL": "http://127.0.0.1:8001",
            "NEXUS_VLLM_MODEL": "local-model",
            "NEXUS_VLLM_QUANTIZATION": "not-a-method",
            "NEXUS_VLLM_QUANTIZATION_BITS": "7",
        }
    )
    assert isinstance(settings, VLLMSettings)
    assert settings.quantization.method == "none"
    assert settings.quantization.bits == 16
