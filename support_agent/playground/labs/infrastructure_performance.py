"""Lab 6 - AI Infrastructure & Performance.

Runs real local measurements: sequential vs thread-pool retrieval concurrency
over the local BM25 index, chunking throughput over selected documents,
cache behavior of ``BudgetedEmbeddingProvider`` with the offline
``FakeEmbeddingProvider``, and hit/miss latency of the local
``InMemoryResponseCache`` with the deterministic provider.

Everything is executed in-process on local CPU. No GPU or vLLM serving
performance is claimed; GPU/vLLM capacity is explicitly reported as not
measured.
"""

from __future__ import annotations

import importlib.util
import math
import os
import platform as py_platform
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from ...platform.llm_perf import InMemoryResponseCache
from ...platform.providers import DeterministicProvider
from ...rag.access import DocumentAccess, RetrievalAccess, ensure_retrieval_access
from ...rag.advanced import BM25Index
from ...rag.embeddings import BudgetedEmbeddingProvider, FakeEmbeddingProvider
from ...rag.models import RetrievalHit
from ..common import (
    as_choice,
    as_document_ids,
    as_int,
    as_str,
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
from ..documents import chunks_for_documents
from ..errors import PlaygroundValidationError

LAB_ID = "infrastructure-performance"

WORKLOADS = (
    "all",
    "retrieval",
    "ingestion",
    "embedding_cache",
    "response_cache",
)
CHUNK_STRATEGIES = ("recursive", "fixed", "heading")

LAB_FIELDS = [
    field(
        "workload",
        "Benchmark workload",
        "select",
        "all",
        options=options(
            [
                ("all", "All local workloads"),
                ("retrieval", "Retrieval concurrency (sequential vs thread pool)"),
                ("ingestion", "Chunking throughput over selected documents"),
                ("embedding_cache", "Embedding cache cold vs warm (fake embeddings)"),
                ("response_cache", "In-memory response cache miss vs hit"),
            ]
        ),
        help_text="Select which local benchmark sections execute.",
    ),
    field(
        "query",
        "Retrieval query",
        "textarea",
        "How do I change billing settings?",
        help_text="Query used for the retrieval concurrency measurement.",
    ),
    field(
        "document_ids",
        "Documents",
        "documents",
        [],
        help_text=(
            "Optional uploaded documents used for all workloads. Leave empty to "
            "use the clearly labelled built-in synthetic sample."
        ),
    ),
    field(
        "concurrency",
        "Worker concurrency",
        "number",
        4,
        minimum=1,
        maximum=16,
        step=1,
        help_text="Thread-pool workers for the concurrent retrieval measurement.",
    ),
    field(
        "requests_per_worker",
        "Requests per worker",
        "number",
        3,
        minimum=1,
        maximum=20,
        step=1,
        help_text="Each worker performs this many retrieval searches; total = workers x requests.",
    ),
    field(
        "ingestion_repeats",
        "Chunking repeats",
        "number",
        2,
        minimum=1,
        maximum=10,
        step=1,
        help_text="How many times each chunking strategy processes the selected documents.",
    ),
    field(
        "chunk_strategy",
        "Chunking strategy for primary metric",
        "select",
        "recursive",
        options=options(
            [
                ("recursive", "Recursive splitting"),
                ("fixed", "Fixed windows"),
                ("heading", "Heading-aware blocks"),
            ]
        ),
        help_text="All three strategies are measured; this one reports the primary chunking metric.",
    ),
    field(
        "cache_items",
        "Response cache items",
        "number",
        24,
        minimum=2,
        maximum=100,
        step=1,
        help_text="Number of distinct deterministic provider responses stored in the in-memory cache.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = {
    "id": LAB_ID,
    "label": "AI Infrastructure & Performance",
    "tagline": "Measure concurrency, throughput, and cache behavior locally",
    "description": (
        "Measure real local retrieval concurrency, chunking throughput, "
        "embedding cache cold/warm behavior, and in-memory response cache "
        "miss/hit latency. Every number is produced by local execution with "
        "explicit labels and no GPU/vLLM performance claims."
    ),
    "icon": "cpu",
    "step_labels": [
        "Learn",
        "Configure",
        "Execute",
        "Visualize",
        "Compare",
        "Evaluate",
        "Debug",
        "Save",
    ],
    "learn": {
        "objectives": [
            "Measure sequential versus concurrent local retrieval throughput and latency.",
            "Compute chunking throughput over your selected documents.",
            "Compare cold and warm embedding cache costs and hit rates.",
            "Measure in-memory response cache hit/miss latency and verify cache consistency.",
        ],
        "concepts": [
            {
                "title": "Latency and throughput",
                "body": (
                    "Latency is the time for one request; throughput is requests "
                    "completed per second. Concurrency can raise throughput only "
                    "when work does not serialize on shared CPU/Python limits."
                ),
            },
            {
                "title": "Caching",
                "body": (
                    "Embedding and response caches avoid recomputing or refetching "
                    "identical inputs. Cold runs populate the cache and warm runs "
                    "serve cached values, so cache hits should be much faster and "
                    "must return identical results."
                ),
            },
            {
                "title": "Evidence boundaries",
                "body": (
                    "Local CPU timings with fake embeddings or a deterministic "
                    "provider are not GPU serving or neural embedding benchmarks. "
                    "The lab reports the environment and labels every estimate."
                ),
            },
        ],
        "evidence_guide": [
            "Actual: local retrieval concurrency, chunking throughput, cache operation timings, and consistency checks.",
            "Estimated: Little's law concurrency ceiling derived by formula from measured sequential latency.",
            "Offline deterministic: embedding cache uses FakeEmbeddingProvider hash vectors and response cache uses DeterministicProvider.",
            "Not measured: GPU/vLLM serving performance is unavailable and never claimed.",
        ],
    },
    "config_fields": LAB_FIELDS,
    "default_config": LAB_DEFAULTS,
    "presets": [
        {
            "id": "all-local",
            "label": "All local workloads",
            "description": "Run retrieval, ingestion, embedding cache, and response cache measurements.",
            "config": {},
        },
        {
            "id": "retrieval-concurrency",
            "label": "Retrieval concurrency",
            "description": "Sequential vs four-worker thread pool over the local BM25 index.",
            "config": {"workload": "retrieval", "concurrency": 4},
        },
        {
            "id": "single-worker",
            "label": "Single worker baseline",
            "description": "Measure retrieval with concurrency 1 for baseline comparison.",
            "config": {"workload": "retrieval", "concurrency": 1},
        },
        {
            "id": "ingestion-throughput",
            "label": "Chunking throughput",
            "description": "Chunk the selected documents with recursive, fixed, and heading strategies.",
            "config": {"workload": "ingestion"},
        },
        {
            "id": "embedding-cache",
            "label": "Embedding cache cold vs warm",
            "description": "Measure fake-embedding cold and warm batch timings.",
            "config": {"workload": "embedding_cache"},
        },
        {
            "id": "response-cache",
            "label": "Response cache hit/miss",
            "description": "Measure InMemoryResponseCache with deterministic provider responses.",
            "config": {"workload": "response_cache"},
        },
    ],
    "capabilities": [
        "Sequential vs thread-pool retrieval measurement with correctness verification",
        "Chunking throughput for recursive, fixed, and heading strategies",
        "BudgetedEmbeddingProvider cold/warm cache measurement (offline fake embeddings)",
        "InMemoryResponseCache miss/hit measurement with deterministic provider",
        "Explicit environment probe with no fabricated GPU/vLLM claims",
    ],
    "notes": [
        "All measurements run in-process on local CPU; thread-pool concurrency may be limited by the Python GIL for CPU-bound scoring.",
        "Embedding cache measurements use FakeEmbeddingProvider hash vectors, not neural embedding latency or quality.",
        "Response cache miss latency uses DeterministicProvider, not a network LLM, so speedup reflects local cache overhead only.",
        "GPU and vLLM serving capacity are not measured in this environment and are never claimed.",
    ],
}


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "workload": as_choice(merged.get("workload"), "workload", WORKLOADS),
        "document_ids": as_document_ids(merged.get("document_ids")),
        "query": as_str(merged.get("query"), "query", min_len=1, max_len=1000),
        "concurrency": as_int(
            merged.get("concurrency"), "concurrency", minimum=1, maximum=16
        ),
        "requests_per_worker": as_int(
            merged.get("requests_per_worker"),
            "requests_per_worker",
            minimum=1,
            maximum=20,
        ),
        "ingestion_repeats": as_int(
            merged.get("ingestion_repeats"),
            "ingestion_repeats",
            minimum=1,
            maximum=10,
        ),
        "chunk_strategy": as_choice(
            merged.get("chunk_strategy"), "chunk_strategy", CHUNK_STRATEGIES
        ),
        "cache_items": as_int(
            merged.get("cache_items"), "cache_items", minimum=2, maximum=100
        ),
    }


def _ms_since(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 4)


def _percentile(values: Sequence[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    index = int(math.ceil(percentile / 100.0 * len(ordered))) - 1
    index = max(0, min(len(ordered) - 1, index))
    return round(ordered[index], 4)


def _mean(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return round(sum(values) / len(values), 4)


def _environment_report() -> Dict[str, Any]:
    return {
        "python_version": py_platform.python_version(),
        "platform": py_platform.platform(),
        "machine": py_platform.machine(),
        "processor": py_platform.processor() or py_platform.machine(),
        "cpu_count": int(os.cpu_count() or 0),
        "gpu_benchmark_measured": False,
        "vllm_module_present": bool(importlib.util.find_spec("vllm")),
        "nvidia_smi_present": bool(shutil.which("nvidia-smi")),
        "note": (
            "All measurements executed in-process on local CPU. GPU/vLLM serving "
            "capacity was not benchmarked and is not claimed."
        ),
    }


def _chunks_to_hits(
    chunks: Sequence[Dict[str, Any]], access: RetrievalAccess
) -> List[RetrievalHit]:
    document_access = DocumentAccess(
        tenant_id=access.tenant_id, acl_tags=tuple(access.acl_tags)
    )
    return [
        RetrievalHit(
            chunk_id=str(chunk.get("chunk_id") or f"chunk-{index}"),
            document_id=str(chunk.get("document_id") or "document"),
            title=str(chunk.get("document_title") or chunk.get("document_id") or "Document"),
            version="1",
            content=str(chunk.get("content") or ""),
            document_access=document_access,
            page=chunk.get("page"),
            section=str(chunk.get("section") or ""),
            backend="local-bm25",
        )
        for index, chunk in enumerate(chunks, start=1)
    ]


def _retrieval_section(
    *,
    chunks: Sequence[Dict[str, Any]],
    access: RetrievalAccess,
    cfg: Mapping[str, Any],
    trace: List[Dict[str, Any]],
    warnings: List[str],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    load_started = time.perf_counter()
    hits = _chunks_to_hits(chunks, access)
    index = BM25Index(hits)
    reference = tuple(
        hint.chunk_id
        for hint in index.search(cfg["query"], access=access, k=5)
    )
    load_ms = _ms_since(load_started)
    trace.append(
        trace_step(
            "load_bm25_index",
            duration_ms=load_ms,
            summary=(
                f"Built local BM25 index over {len(hits)} chunk(s); "
                f"reference query returned {len(reference)} hit(s)"
            ),
            details={"chunk_count": len(hits), "reference_hits": len(reference)},
            evidence_kind="actual",
        )
    )

    def timed_search() -> Tuple[float, Tuple[str, ...]]:
        started = time.perf_counter()
        result = index.search(cfg["query"], access=access, k=5)
        duration = (time.perf_counter() - started) * 1000.0
        return duration, tuple(hit.chunk_id for hit in result)

    concurrency = int(cfg["concurrency"])
    requests_per_worker = int(cfg["requests_per_worker"])
    total_requests = concurrency * requests_per_worker

    seq_started = time.perf_counter()
    seq_latencies: List[float] = []
    for _ in range(total_requests):
        duration, _ids = timed_search()
        seq_latencies.append(duration)
    seq_wall_ms = (time.perf_counter() - seq_started) * 1000.0
    seq_qps = round4(
        total_requests / (seq_wall_ms / 1000.0) if seq_wall_ms > 0 else 0.0
    )
    trace.append(
        trace_step(
            "measure_sequential_retrieval",
            duration_ms=seq_wall_ms,
            summary=(
                f"Sequential baseline: {total_requests} request(s) in "
                f"{round(seq_wall_ms, 3)} ms ({seq_qps} req/s)"
            ),
            evidence_kind="actual",
        )
    )

    conc_started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(timed_search) for _ in range(total_requests)]
        results = [future.result() for future in futures]
    conc_wall_ms = (time.perf_counter() - conc_started) * 1000.0
    conc_latencies = [duration for duration, _ids in results]
    conc_ids = [ids for _duration, ids in results]
    conc_qps = round4(
        total_requests / (conc_wall_ms / 1000.0) if conc_wall_ms > 0 else 0.0
    )
    correct = sum(1 for ids in conc_ids if ids == reference)
    correctness_rate = round4(correct / total_requests) if total_requests else 0.0
    speedup = round4(
        seq_wall_ms / conc_wall_ms if conc_wall_ms > 0 else 0.0
    )
    seq_mean = _mean(seq_latencies)
    estimated_ceiling_qps = round4(
        concurrency / (seq_mean / 1000.0) if seq_mean > 0 else 0.0
    )
    trace.append(
        trace_step(
            "measure_concurrent_retrieval",
            duration_ms=conc_wall_ms,
            summary=(
                f"Thread-pool retrieval: {concurrency} worker(s), "
                f"{total_requests} request(s) in {round(conc_wall_ms, 3)} ms "
                f"({conc_qps} req/s, speedup {speedup}x, correctness {correctness_rate})"
            ),
            details={
                "workers": concurrency,
                "total_requests": total_requests,
                "correctness_rate": correctness_rate,
            },
            evidence_kind="actual",
        )
    )
    if concurrency == 1:
        warnings.append(
            "Worker concurrency is 1; concurrent measurement is a single-worker thread-pool run."
        )
    elif speedup < 0.9:
        warnings.append(
            "Concurrent retrieval was slower than sequential local retrieval; "
            "thread overhead or the Python GIL likely dominated short CPU-bound searches."
        )
    if correctness_rate < 1.0:
        warnings.append(
            "Concurrent retrieval results differed from the sequential reference; "
            "check retrieval thread safety."
        )

    section = {
        "backend": "BM25Index local lexical index",
        "top_k": 5,
        "workers": concurrency,
        "requests_per_worker": requests_per_worker,
        "total_requests": total_requests,
        "reference_hits": len(reference),
        "correctness_rate": correctness_rate,
        "correct_requests": correct,
        "speedup": speedup,
        "sequential": {
            "duration_ms": round4(seq_wall_ms),
            "qps": seq_qps,
            "mean_ms": seq_mean,
            "p50_ms": _percentile(seq_latencies, 50),
            "p95_ms": _percentile(seq_latencies, 95),
            "max_ms": round(max(seq_latencies), 4) if seq_latencies else 0.0,
        },
        "concurrent": {
            "duration_ms": round4(conc_wall_ms),
            "qps": conc_qps,
            "mean_ms": _mean(conc_latencies),
            "p50_ms": _percentile(conc_latencies, 50),
            "p95_ms": _percentile(conc_latencies, 95),
            "max_ms": round(max(conc_latencies), 4) if conc_latencies else 0.0,
        },
        "estimated_little_law_ceiling_qps": estimated_ceiling_qps,
        "estimate_note": (
            "Little's law ceiling = workers / measured sequential mean latency; "
            "ignores thread-pool overhead, the GIL, and queueing."
        ),
        "label": "Actual local CPU retrieval measurements.",
    }
    checks = [
        {
            "name": "retrieval_reference_hits",
            "passed": len(reference) > 0,
            "detail": f"Reference query returned {len(reference)} authorized hit(s).",
        },
        {
            "name": "retrieval_correctness",
            "passed": correctness_rate == 1.0,
            "detail": (
                f"{correct}/{total_requests} concurrent requests matched the "
                "sequential hit sequence."
            ),
        },
    ]
    metrics = {
        "retrieval_qps": conc_qps,
        "retrieval_sequential_qps": seq_qps,
        "retrieval_speedup": speedup,
        "retrieval_p95_ms": _percentile(conc_latencies, 95),
        "retrieval_sequential_p95_ms": _percentile(seq_latencies, 95),
        "retrieval_correctness": correctness_rate,
        "retrieval_total_requests": total_requests,
        "estimated_ceiling_qps": estimated_ceiling_qps,
    }
    return section, [{"metrics": metrics, "checks": checks}]


def _ingestion_section(
    *,
    documents: Sequence[Mapping[str, Any]],
    cfg: Mapping[str, Any],
    trace: List[Dict[str, Any]],
    warnings: List[str],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    if not documents:
        raise PlaygroundValidationError(
            "No documents are available for ingestion benchmarking."
        )
    load_started = time.perf_counter()
    total_chars = sum(len(str(doc.get("text") or "")) for doc in documents)
    load_ms = _ms_since(load_started)
    trace.append(
        trace_step(
            "load_documents",
            duration_ms=load_ms,
            summary=(
                f"Loaded {len(documents)} document(s), "
                f"{total_chars} character(s) from the selected inputs"
            ),
            evidence_kind="actual",
        )
    )
    repeats = int(cfg["ingestion_repeats"])
    strategy_results: Dict[str, Dict[str, Any]] = {}
    for strategy in CHUNK_STRATEGIES:
        started = time.perf_counter()
        chunks_per_pass = 0
        stable_counts = True
        for _ in range(repeats):
            chunks = chunks_for_documents(
                documents,
                strategy=strategy,
                chunk_size=800,
                chunk_overlap=120,
                preferred=None,
            )
            pass_chunks = len(chunks)
            if chunks_per_pass == 0:
                chunks_per_pass = pass_chunks
            elif chunks_per_pass != pass_chunks:
                stable_counts = False
        duration_ms = _ms_since(started)
        seconds = duration_ms / 1000.0 if duration_ms > 0 else 0.0
        chunks_total = chunks_per_pass * repeats
        strategy_results[strategy] = {
            "strategy": strategy,
            "documents": len(documents),
            "repeats": repeats,
            "chunks_per_pass": chunks_per_pass,
            "chunks_total": chunks_total,
            "duration_ms": round4(duration_ms),
            "chunks_per_second": round4(
                chunks_total / seconds if seconds > 0 else 0.0
            ),
            "documents_per_second": round4(
                (len(documents) * repeats) / seconds if seconds > 0 else 0.0
            ),
            "characters_per_second": round4(
                (total_chars * repeats) / seconds if seconds > 0 else 0.0
            ),
            "stable_chunk_counts": stable_counts,
        }
        trace.append(
            trace_step(
                f"chunk_documents_{strategy}",
                duration_ms=duration_ms,
                summary=(
                    f"{strategy}: {chunks_per_pass} chunk(s) per pass over "
                    f"{len(documents)} document(s), {repeats} repeat(s), "
                    f"{strategy_results[strategy]['chunks_per_second']} chunks/s"
                ),
                evidence_kind="actual",
            )
        )
        if not stable_counts:
            warnings.append(
                f"Chunk counts varied across repeats for strategy {strategy}."
            )
    selected = cfg["chunk_strategy"]
    selected_row = strategy_results[selected]
    fast_strategy = max(
        strategy_results.values(),
        key=lambda row: (float(row["chunks_per_second"]), -int(row["chunks_per_pass"])),
    )
    section = {
        "documents": len(documents),
        "characters": total_chars,
        "repeats": repeats,
        "selected_strategy": selected,
        "strategies": strategy_results,
        "fastest_strategy": fast_strategy["strategy"],
        "label": (
            "Actual local chunking execution over the selected documents or "
            "labelled synthetic sample."
        ),
    }
    checks = [
        {
            "name": "ingestion_chunks_created",
            "passed": int(selected_row["chunks_per_pass"]) > 0,
            "detail": (
                f"{selected} created {selected_row['chunks_per_pass']} chunk(s) "
                f"across {len(documents)} document(s)."
            ),
        },
        {
            "name": "ingestion_repeats_stable",
            "passed": all(
                bool(row["stable_chunk_counts"]) for row in strategy_results.values()
            ),
            "detail": "All chunking repeats produced identical chunk counts.",
        },
    ]
    metrics = {
        "chunk_throughput_chunks_per_s": selected_row["chunks_per_second"],
        "chunk_count": int(selected_row["chunks_per_pass"]),
        "documents_chunked": len(documents),
        "chunking_duration_ms": selected_row["duration_ms"],
        "chunk_fastest_strategy_chunks_per_s": fast_strategy["chunks_per_second"],
    }
    return section, [{"metrics": metrics, "checks": checks}]


def _document_chunk_texts(
    documents: Sequence[Mapping[str, Any]],
) -> Tuple[List[str], int, int]:
    chunks = chunks_for_documents(
        documents,
        strategy="recursive",
        chunk_size=800,
        chunk_overlap=120,
        preferred=None,
    )
    texts = [str(chunk.get("content") or "") for chunk in chunks]
    return texts, len(documents), sum(len(text) for text in texts)


def _embedding_cache_section(
    *,
    documents: Sequence[Mapping[str, Any]],
    trace: List[Dict[str, Any]],
    warnings: List[str],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    texts, document_count, total_chars = _document_chunk_texts(documents)
    if not texts:
        raise PlaygroundValidationError(
            "No chunks are available for embedding cache benchmarking."
        )
    base_provider = FakeEmbeddingProvider(dimensions=1536)
    provider = BudgetedEmbeddingProvider(
        base_provider,
        max_tokens=5_000_000,
        max_cache_entries=max(64, len(texts) * 2),
    )

    cold_started = time.perf_counter()
    cold_vectors = provider.embed_documents(texts)
    cold_ms = _ms_since(cold_started)
    cold_hits_after = provider.cache_hits
    cold_misses_after = provider.cache_misses
    cold_tokens = provider.tokens_used

    warm_started = time.perf_counter()
    warm_vectors = provider.embed_documents(texts)
    warm_ms = _ms_since(warm_started)
    warm_hits_delta = provider.cache_hits - cold_hits_after
    warm_misses_delta = provider.cache_misses - cold_misses_after
    vectors_equal = cold_vectors == warm_vectors
    cold_seconds = cold_ms / 1000.0 if cold_ms > 0 else 0.0
    warm_seconds = warm_ms / 1000.0 if warm_ms > 0 else 0.0
    speedup = round4(cold_ms / warm_ms if warm_ms > 0 else 0.0)
    cold_rate = round4(len(texts) / cold_seconds if cold_seconds > 0 else 0.0)
    warm_rate = round4(len(texts) / warm_seconds if warm_seconds > 0 else 0.0)
    trace.append(
        trace_step(
            "measure_embedding_cache",
            duration_ms=round4(cold_ms + warm_ms),
            summary=(
                f"Cold {cold_ms} ms -> warm {warm_ms} ms for {len(texts)} text(s); "
                f"warm cache hits +{warm_hits_delta}, vectors equal={vectors_equal}"
            ),
            details={
                "text_count": len(texts),
                "cold_ms": round4(cold_ms),
                "warm_ms": round4(warm_ms),
                "warm_hits_delta": warm_hits_delta,
            },
            evidence_kind="actual",
        )
    )
    if not vectors_equal:
        warnings.append(
            "Warm embedding cache returned vectors different from the cold pass."
        )
    if warm_hits_delta != len(texts):
        warnings.append(
            "Warm embedding pass did not record one cache hit per input text."
        )
    section = {
        "provider": "fake",
        "model": base_provider.model,
        "dimensions": base_provider.dimensions,
        "evidence_level": "offline-fake-provider",
        "label": (
            "Actual local BudgetedEmbeddingProvider run with FakeEmbeddingProvider "
            "hash vectors; not neural embedding latency or quality."
        ),
        "text_count": len(texts),
        "document_count": document_count,
        "characters": total_chars,
        "cold": {
            "duration_ms": round4(cold_ms),
            "texts_per_second": cold_rate,
            "cache_hits": cold_hits_after,
            "cache_misses": cold_misses_after,
            "tokens_used": cold_tokens,
        },
        "warm": {
            "duration_ms": round4(warm_ms),
            "texts_per_second": warm_rate,
            "cache_hits_delta": warm_hits_delta,
            "cache_misses_delta": warm_misses_delta,
        },
        "speedup": speedup,
        "vectors_equal": vectors_equal,
    }
    checks = [
        {
            "name": "embedding_cache_vectors_consistent",
            "passed": vectors_equal,
            "detail": "Cold and warm passes returned identical vectors.",
        },
        {
            "name": "embedding_cache_warm_hits",
            "passed": warm_hits_delta == len(texts) and warm_misses_delta == 0,
            "detail": (
                f"Warm pass recorded {warm_hits_delta} hit(s) and "
                f"{warm_misses_delta} miss(es) for {len(texts)} text(s)."
            ),
        },
    ]
    metrics = {
        "embedding_cache_speedup": speedup,
        "embedding_cold_ms": round4(cold_ms),
        "embedding_warm_ms": round4(warm_ms),
        "embedding_text_count": len(texts),
        "embedding_dims": base_provider.dimensions,
    }
    return section, [{"metrics": metrics, "checks": checks}]


def _response_cache_section(
    *,
    cfg: Mapping[str, Any],
    trace: List[Dict[str, Any]],
    warnings: List[str],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    items = int(cfg["cache_items"])
    cache = InMemoryResponseCache(
        max_entries=max(8, items * 2), ttl_seconds=300.0
    )
    provider = DeterministicProvider(prefix="Cached offline answer")
    stored_texts: Dict[str, str] = {}

    cold_started = time.perf_counter()
    for index in range(items):
        key = f"playground-cache-key-{index}"
        cached = cache.get(key)
        if cached is None:
            response = provider.complete(
                [
                    {
                        "role": "user",
                        "content": f"Summarize the project notes for request {index}.",
                    }
                ],
                model="deterministic-local",
                max_tokens=64,
            )
            cache.set(key, response)
        else:
            response = cached
        stored_texts[key] = response.text
    cold_total_ms = _ms_since(cold_started)
    cold_stats = cache.stats()

    passes = 5
    warm_started = time.perf_counter()
    warm_lookups = 0
    matched = 0
    for _ in range(passes):
        for index in range(items):
            key = f"playground-cache-key-{index}"
            cached = cache.get(key)
            warm_lookups += 1
            if cached is not None and cached.text == stored_texts.get(key):
                matched += 1
    warm_total_ms = _ms_since(warm_started)
    stats = cache.stats()
    cold_per_op_us = round(
        cold_total_ms * 1000.0 / max(1, items), 3
    )
    warm_per_op_us = round(
        warm_total_ms * 1000.0 / max(1, warm_lookups), 3
    )
    speedup = round4(
        cold_per_op_us / warm_per_op_us if warm_per_op_us > 0 else 0.0
    )
    correctness = (
        matched == warm_lookups
        and stats["hits"] == warm_lookups
        and stats["misses"] == items
        and stats["stores"] == items
    )
    trace.append(
        trace_step(
            "measure_response_cache",
            duration_ms=round4(cold_total_ms + warm_total_ms),
            summary=(
                f"{items} cache miss(es) at {cold_per_op_us} us/op; "
                f"{warm_lookups} warm hit(s) at {warm_per_op_us} us/op; "
                f"speedup {speedup}x; correctness {correctness}"
            ),
            details={
                "items": items,
                "warm_lookups": warm_lookups,
                "hits": stats["hits"],
                "misses": stats["misses"],
                "stores": stats["stores"],
            },
            evidence_kind="actual",
        )
    )
    if not correctness:
        warnings.append("Response cache consistency check failed.")
    section = {
        "cache_backend": "InMemoryResponseCache",
        "provider": "deterministic",
        "label": (
            "Actual local InMemoryResponseCache timing with DeterministicProvider; "
            "miss path is a fast local provider, not a network LLM, so the speedup "
            "reflects cache overhead only."
        ),
        "items": items,
        "warm_passes": passes,
        "warm_lookups": warm_lookups,
        "cold": {
            "total_ms": round4(cold_total_ms),
            "per_op_us": cold_per_op_us,
            "stats": cold_stats,
        },
        "warm": {
            "total_ms": round4(warm_total_ms),
            "per_op_us": warm_per_op_us,
            "matched": matched,
        },
        "stats": stats,
        "speedup": speedup,
        "correctness": correctness,
        "sample_response": next(iter(stored_texts.values()), "")[:120],
    }
    checks = [
        {
            "name": "response_cache_correctness",
            "passed": correctness,
            "detail": (
                f"{matched}/{warm_lookups} warm lookups returned identical cached "
                f"responses; stats hits={stats['hits']} misses={stats['misses']} "
                f"stores={stats['stores']}."
            ),
        }
    ]
    metrics = {
        "response_cache_speedup": speedup,
        "response_cache_cold_us": cold_per_op_us,
        "response_cache_warm_us": warm_per_op_us,
        "response_cache_items": items,
        "response_cache_hits": int(stats["hits"]),
        "response_cache_misses": int(stats["misses"]),
    }
    return section, [{"metrics": metrics, "checks": checks}]


def run(
    config: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del platform, project_root
    access = ensure_retrieval_access(access)
    cfg = normalize_config(config)
    documents = ensure_document_service(documents)
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []
    workload = cfg["workload"]
    context = documents.resolve_context(
        access,
        document_ids=cfg["document_ids"],
        include_samples_when_empty=True,
    )
    resolved_documents = list(context["documents"])
    resolved_chunks = list(context["chunks"])
    if context["source"] == "builtin_sample":
        warnings.append(
            "No documents selected; using the clearly labelled built-in synthetic sample."
        )

    sections: List[Dict[str, Any]] = []
    check_items: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {"workload_sections": 0}
    result_payload: Dict[str, Any] = {
        "workload": workload,
        "input_source": context["source"],
        "synthetic": context["source"] == "builtin_sample",
        "source_documents": [
            {
                "id": doc["id"],
                "filename": doc["filename"],
                "title": doc["title"],
                "version": doc.get("version"),
            }
            for doc in resolved_documents
        ],
        "environment": _environment_report(),
        "sections": {},
        "comparisons": {},
        "label": (
            f"Actual local CPU measurements for workload '{workload}'; "
            "offline fake embeddings or deterministic provider where noted; "
            "no GPU/vLLM performance claimed."
        ),
    }

    if workload in {"all", "retrieval"}:
        section, items = _retrieval_section(
            chunks=resolved_chunks,
            access=access,
            cfg=cfg,
            trace=trace,
            warnings=warnings,
        )
        sections.append(section)
        check_items.extend(items)
        result_payload["sections"]["retrieval"] = section
        result_payload["comparisons"]["retrieval"] = {
            "sequential_qps": section["sequential"]["qps"],
            "concurrent_qps": section["concurrent"]["qps"],
            "speedup": section["speedup"],
            "sequential_p95_ms": section["sequential"]["p95_ms"],
            "concurrent_p95_ms": section["concurrent"]["p95_ms"],
            "estimated_little_law_ceiling_qps": section[
                "estimated_little_law_ceiling_qps"
            ],
            "workers": section["workers"],
        }

    if workload in {"all", "ingestion"}:
        section, items = _ingestion_section(
            documents=resolved_documents,
            cfg=cfg,
            trace=trace,
            warnings=warnings,
        )
        sections.append(section)
        check_items.extend(items)
        result_payload["sections"]["ingestion"] = section
        result_payload["comparisons"]["ingestion"] = {
            strategy: {
                "chunks_per_pass": row["chunks_per_pass"],
                "duration_ms": row["duration_ms"],
                "chunks_per_second": row["chunks_per_second"],
            }
            for strategy, row in section["strategies"].items()
        }

    if workload in {"all", "embedding_cache"}:
        section, items = _embedding_cache_section(
            documents=resolved_documents,
            trace=trace,
            warnings=warnings,
        )
        sections.append(section)
        check_items.extend(items)
        result_payload["sections"]["embedding_cache"] = section
        result_payload["comparisons"]["embedding_cache"] = {
            "cold_ms": section["cold"]["duration_ms"],
            "warm_ms": section["warm"]["duration_ms"],
            "speedup": section["speedup"],
            "cache_hits_delta": section["warm"]["cache_hits_delta"],
            "provider": f"{section['provider']}:{section['model']}",
        }

    if workload in {"all", "response_cache"}:
        section, items = _response_cache_section(
            cfg=cfg, trace=trace, warnings=warnings
        )
        sections.append(section)
        check_items.extend(items)
        result_payload["sections"]["response_cache"] = section
        result_payload["comparisons"]["response_cache"] = {
            "cold_per_op_us": section["cold"]["per_op_us"],
            "warm_per_op_us": section["warm"]["per_op_us"],
            "speedup": section["speedup"],
            "items": section["items"],
        }

    for item in check_items:
        for key, value in item["metrics"].items():
            metrics[key] = value
    metrics["workload_sections"] = len(sections)
    metrics["duration_ms"] = elapsed_ms(started)

    checks: List[Dict[str, Any]] = [
        check for item in check_items for check in item["checks"]
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"Completed {len(sections)} local workload section(s): "
            + ", ".join(section.get("label", "")[:60] for section in sections)
        ),
    )

    if workload in {"all", "retrieval"}:
        primary_metric = {
            "key": "retrieval_qps",
            "label": "Concurrent retrieval throughput",
            "value": metrics.get("retrieval_qps", 0.0),
            "unit": "req/s",
            "evidence": "actual",
        }
    elif workload == "ingestion":
        primary_metric = {
            "key": "chunk_throughput_chunks_per_s",
            "label": f"Chunking throughput ({cfg['chunk_strategy']})",
            "value": metrics.get("chunk_throughput_chunks_per_s", 0.0),
            "unit": "chunks/s",
            "evidence": "actual",
        }
    elif workload == "embedding_cache":
        primary_metric = {
            "key": "embedding_cache_speedup",
            "label": "Embedding cache warm speedup",
            "value": metrics.get("embedding_cache_speedup", 0.0),
            "unit": "x",
            "evidence": "actual",
        }
    else:
        primary_metric = {
            "key": "response_cache_speedup",
            "label": "Response cache hit speedup",
            "value": metrics.get("response_cache_speedup", 0.0),
            "unit": "x",
            "evidence": "actual",
        }

    evidence_items = [
        evidence(
            "actual",
            "Local CPU benchmark execution",
            (
                f"Executed {len(sections)} workload section(s) in-process on local "
                f"CPU ({os.cpu_count() or 0} logical CPU(s)); timings and correctness "
                "checks are measured locally."
            ),
            source="playground.infrastructure_performance",
        ),
    ]
    if workload in {"all", "embedding_cache"}:
        evidence_items.append(
            evidence(
                "actual",
                "Offline FakeEmbeddingProvider cache",
                (
                    "Cold/warm embedding cache timings used FakeEmbeddingProvider "
                    "hash vectors via BudgetedEmbeddingProvider; they are not "
                    "neural embedding latency measurements."
                ),
                source="support_agent.rag.embeddings",
            )
        )
    if workload in {"all", "response_cache"}:
        evidence_items.append(
            evidence(
                "actual",
                "InMemoryResponseCache with deterministic provider",
                (
                    "Miss path served DeterministicProvider responses locally; "
                    "hit/miss timings and cache stats are actual local executions."
                ),
                source="support_agent.platform.llm_perf",
            )
        )
    if workload in {"all", "retrieval"}:
        evidence_items.append(
            evidence(
                "estimated",
                "Little's law concurrency ceiling",
                (
                    "Estimated throughput ceiling = workers / measured sequential "
                    "mean latency; formula estimate ignores GIL, queueing, and "
                    "thread-pool overhead."
                ),
                source="playground.infrastructure_performance",
            )
        )
    evidence_items.append(
        evidence(
            "actual",
            "Environment and hardware boundary",
            (
                "CPU/Python/platform environment was probed locally; GPU/vLLM "
                "serving performance was not measured or estimated."
            ),
            source="playground.infrastructure_performance",
        )
    )

    summary_parts: List[str] = []
    if workload in {"all", "retrieval"}:
        summary_parts.append(
            f"retrieval {metrics.get('retrieval_speedup', 0)}x speedup "
            f"({metrics.get('retrieval_qps', 0)} req/s)"
        )
    if workload in {"all", "ingestion"}:
        summary_parts.append(
            f"chunking {metrics.get('chunk_throughput_chunks_per_s', 0)} chunks/s "
            f"({metrics.get('chunk_count', 0)} chunks)"
        )
    if workload in {"all", "embedding_cache"}:
        summary_parts.append(
            f"embedding cache {metrics.get('embedding_cache_speedup', 0)}x "
            f"({metrics.get('embedding_cold_ms', 0)} ms -> "
            f"{metrics.get('embedding_warm_ms', 0)} ms)"
        )
    if workload in {"all", "response_cache"}:
        summary_parts.append(
            f"response cache {metrics.get('response_cache_speedup', 0)}x "
            f"({metrics.get('response_cache_cold_us', 0)} us -> "
            f"{metrics.get('response_cache_warm_us', 0)} us)"
        )

    return envelope(
        lab_id=LAB_ID,
        summary="; ".join(summary_parts) + ".",
        metrics=metrics,
        primary_metric=primary_metric,
        result=result_payload,
        evaluation=evaluation,
        evidence_items=evidence_items,
        trace=trace,
        debug={
            "warnings": warnings,
            "errors": [],
            "notes": list(LAB_META["notes"]),
            "details": {
                "workload": workload,
                "concurrency": cfg["concurrency"],
                "requests_per_worker": cfg["requests_per_worker"],
                "chunk_strategy": cfg["chunk_strategy"],
                "cache_items": cfg["cache_items"],
                "sections_executed": [section.get("label", "") for section in sections],
                "environment": result_payload["environment"],
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
