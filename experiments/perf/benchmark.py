"""M10 offline performance and cost benchmark.

Everything here is deterministic and local: no provider, GPU, or network is
required. The benchmark measures *harness overhead* and cache behaviour so the
application can be compared before/after optimization. It does not claim model
latency for a hosted LLM.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from support_agent.platform.evaluation import CostTracker
from support_agent.platform.providers import (
    DeterministicProvider,
    ProviderRegistry,
    UsageLedger,
)
from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.advanced import (
    AdvancedRagConfig,
    AdvancedRagPipeline,
    ContextCache,
)
from support_agent.rag.models import RetrievalHit
from support_agent.rag.retrieval import InMemoryRetriever

ACCESS = RetrievalAccess(
    tenant_id="demo", principal_id="benchmark", acl_tags=("employee",)
)
QUERIES = (
    "How do I install the VPN on Windows?",
    "My VPN keeps disconnecting",
    "Reset my VPN password",
    "Is my VPN account active?",
)


def _corpus() -> List[RetrievalHit]:
    sections = (
        ("install", "Install the VPN client from the Company Portal on Windows."),
        ("disconnect", "If the VPN disconnects, update the client and switch gateway."),
        ("password", "Reset the VPN password from the identity portal."),
        ("account", "Check VPN account status before provisioning access."),
    )
    hits = []
    for index in range(40):
        section, text = sections[index % len(sections)]
        hits.append(
            RetrievalHit(
                chunk_id=f"c{index}",
                document_id=f"doc-{index % 4}",
                title=f"VPN {section}",
                version="1.0",
                content=f"{text} Reference {index}.",
                document_access=DocumentAccess(
                    tenant_id="demo", acl_tags=("employee",)
                ),
                page=index % 5 + 1,
                section=section,
                score=0.5,
                metadata={},
                backend="memory",
            )
        )
    return hits


def percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return round(ordered[index], 3)


@dataclass
class Cache:
    """Content-addressed prompt cache with a bounded entry count."""

    max_entries: int = 256
    entries: Dict[str, str] = field(default_factory=dict)
    hits: int = 0
    misses: int = 0

    def get(self, key: str) -> str | None:
        if key in self.entries:
            self.hits += 1
            return self.entries[key]
        self.misses += 1
        return None

    def put(self, key: str, value: str) -> None:
        if len(self.entries) >= self.max_entries and key not in self.entries:
            self.entries.pop(next(iter(self.entries)))
        self.entries[key] = value


def benchmark_provider(iterations: int) -> Dict[str, Any]:
    provider = DeterministicProvider()
    messages = [{"role": "user", "content": "How do I install the VPN on Windows?"}]
    latencies: List[float] = []
    for _ in range(iterations):
        started = time.perf_counter()
        provider.complete(messages, model="deterministic-local")
        latencies.append((time.perf_counter() - started) * 1000)
    return {
        "iterations": iterations,
        "p50_ms": percentile(latencies, 0.50),
        "p95_ms": percentile(latencies, 0.95),
        "mean_ms": round(statistics.fmean(latencies), 3),
    }


def benchmark_prompt_cache(iterations: int) -> Dict[str, Any]:
    provider = DeterministicProvider()
    cache = Cache()
    latencies_fresh: List[float] = []
    latencies_cached: List[float] = []
    messages = [{"role": "user", "content": "Summarize the VPN install runbook."}]
    key = "vpn-install-runbook"
    for _index in range(iterations):
        started = time.perf_counter()
        cached = cache.get(key)
        if cached is None:
            cached = provider.complete(messages, model="deterministic-local").text
            cache.put(key, cached)
            latencies_fresh.append((time.perf_counter() - started) * 1000)
        else:
            latencies_cached.append((time.perf_counter() - started) * 1000)
    total = cache.hits + cache.misses
    return {
        "iterations": iterations,
        "hits": cache.hits,
        "misses": cache.misses,
        "hit_ratio": round(cache.hits / total, 4) if total else 0.0,
        "fresh_p50_ms": percentile(latencies_fresh, 0.50),
        "cached_p50_ms": percentile(latencies_cached, 0.50),
    }


def benchmark_retrieval(iterations: int) -> Dict[str, Any]:
    corpus = _corpus()
    pipeline = AdvancedRagPipeline(
        InMemoryRetriever(corpus),
        corpus=corpus,
        config=AdvancedRagConfig(hybrid=True, rerank=True, cache=True),
        cache=ContextCache(max_entries=32),
    )
    latencies: List[float] = []
    for index in range(iterations):
        query = QUERIES[index % len(QUERIES)]
        started = time.perf_counter()
        pipeline.search(query, access=ACCESS, k=4)
        latencies.append((time.perf_counter() - started) * 1000)
    return {
        "iterations": iterations,
        "p50_ms": percentile(latencies, 0.50),
        "p95_ms": percentile(latencies, 0.95),
        "cache_hits": pipeline.cache.hits,
        "cache_misses": pipeline.cache.misses,
    }


def benchmark_concurrency(workers: int, per_worker: int) -> Dict[str, Any]:
    provider = DeterministicProvider()
    ledger = UsageLedger()
    registry = ProviderRegistry()
    registry.register(provider)
    messages = [{"role": "user", "content": "Check VPN account status."}]

    def work(index: int) -> float:
        started = time.perf_counter()
        response = registry.complete("deterministic-local", messages)
        ledger.record(f"req-{index}", response)
        return (time.perf_counter() - started) * 1000

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        latencies = list(pool.map(work, range(workers * per_worker)))
    elapsed = time.perf_counter() - started
    return {
        "workers": workers,
        "requests": len(latencies),
        "wall_seconds": round(elapsed, 4),
        "throughput_rps": round(len(latencies) / elapsed, 1) if elapsed else 0.0,
        "p95_ms": percentile(latencies, 0.95),
        "ledger": ledger.summary(),
    }


def benchmark_cost(tasks: int) -> Dict[str, Any]:
    tracker = CostTracker(budget_usd=0.05)
    provider = DeterministicProvider()
    registry = ProviderRegistry()
    registry.register(provider)
    messages = [{"role": "user", "content": "How do I install the VPN?"}]
    for index in range(tasks):
        response = registry.complete("deterministic-local", messages)
        tracker.add(
            task="support",
            model=response.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cost_usd=response.cost_usd,
        )
    return tracker.summary()


def run(iterations: int = 50, workers: int = 8, per_worker: int = 5) -> Dict[str, Any]:
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": "offline-deterministic",
        "provider": benchmark_provider(iterations),
        "prompt_cache": benchmark_prompt_cache(iterations),
        "retrieval": benchmark_retrieval(iterations),
        "concurrency": benchmark_concurrency(workers, per_worker),
        "cost": benchmark_cost(iterations),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the offline M10 benchmark.")
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--per-worker", type=int, default=5)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    report = run(args.iterations, args.workers, args.per_worker)
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
