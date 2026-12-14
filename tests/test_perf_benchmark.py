"""Offline performance benchmark tests (tiny iteration counts)."""

from __future__ import annotations

from experiments.perf.benchmark import (
    Cache,
    benchmark_concurrency,
    benchmark_cost,
    benchmark_prompt_cache,
    benchmark_provider,
    benchmark_retrieval,
    percentile,
    run,
)


def test_percentile_handles_bounds() -> None:
    assert percentile([], 0.5) == 0.0
    assert percentile([10.0, 20.0, 30.0], 0.5) == 20.0
    assert percentile([5.0], 0.95) == 5.0


def test_cache_counts_hits_and_misses() -> None:
    cache = Cache(max_entries=2)
    assert cache.get("a") is None
    cache.put("a", "one")
    assert cache.get("a") == "one"
    cache.put("b", "two")
    cache.put("c", "three")
    assert cache.hits == 1
    assert cache.misses == 1
    assert len(cache.entries) == 2


def test_provider_and_cache_benchmarks_are_deterministic() -> None:
    provider = benchmark_provider(10)
    assert provider["iterations"] == 10
    assert provider["p50_ms"] >= 0

    cache = benchmark_prompt_cache(10)
    assert cache["hits"] == 9
    assert cache["misses"] == 1
    assert cache["hit_ratio"] == 0.9


def test_retrieval_benchmark_uses_cache() -> None:
    report = benchmark_retrieval(12)
    assert report["iterations"] == 12
    assert report["cache_hits"] > 0
    assert report["p95_ms"] >= report["p50_ms"]


def test_concurrency_and_cost_reports() -> None:
    concurrency = benchmark_concurrency(workers=4, per_worker=2)
    assert concurrency["requests"] == 8
    assert concurrency["throughput_rps"] > 0
    assert concurrency["ledger"]["requests"] == 8

    cost = benchmark_cost(5)
    assert cost["requests"] == 5
    assert cost["within_budget"] is True


def test_full_report_shape() -> None:
    report = run(iterations=8, workers=2, per_worker=2)
    assert report["environment"] == "offline-deterministic"
    for key in ("provider", "prompt_cache", "retrieval", "concurrency", "cost"):
        assert key in report
