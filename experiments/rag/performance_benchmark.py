"""RAG performance and large-document benchmark module.

The module measures real local execution of:

1. every implemented chunking strategy on identical 10-page, 100-page, and
   500-page synthetic documents (duration, chunk counts, sizes, overlap,
   memory, metadata preservation);
2. embedding-cache cold vs warm runs (provider API calls, cache hits/misses,
   execution time);
3. initial FAISS indexing vs repeated ingestion of an unchanged corpus;
4. retrieval latency (p50/p95) and Recall@5 on the fixed provisional gold set.

Default runs use ``FakeEmbeddingProvider`` (deterministic offline hashing) and
are explicitly labelled as offline fake-provider evidence, not semantic-quality
or live-provider measurements. Real providers are only used when the caller
passes one or enables ``--live-embeddings``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from langchain_core.embeddings import Embeddings  # noqa: E402

from experiments.m13.retrieval import (  # noqa: E402
    BM25Retriever,
    DenseHashRetriever,
    load_corpus_hits,
)
from experiments.rag.gold import evaluate_retriever, load_gold_set  # noqa: E402
from support_agent.rag.access import RetrievalAccess  # noqa: E402
from support_agent.rag.chunking import (  # noqa: E402
    DEFAULT_SIZES,
    ChunkingError,
    chunk_document,
)
from support_agent.rag.embeddings import (  # noqa: E402
    BudgetedEmbeddingProvider,
    FakeEmbeddingProvider,
    build_embedding_provider,
)
from support_agent.rag.faiss_index import refresh_faiss_index  # noqa: E402
from support_agent.rag.models import (  # noqa: E402
    Chunk,
    DocumentSpec,
    LoadedDocument,
    TextBlock,
)
from support_agent.rag.settings import (  # noqa: E402
    DEFAULT_MAX_DOCUMENT_CHARS,
    DEFAULT_MAX_DOCUMENT_CHUNKS,
    DEFAULT_MAX_DOCUMENT_PAGES,
    RagSettings,
)

BENCHMARK_VERSION = "rag-performance-benchmark-v1"
MANIFEST_PATH = PROJECT_ROOT / "corpus" / "manifest.yaml"
GOLD_PATH = PROJECT_ROOT / "experiments" / "rag" / "gold_set_v1.json"
DEFAULT_PAGE_SIZES = (10, 100, 500)
STRATEGIES = (
    "fixed",
    "recursive",
    "heading",
    "sentence",
    "structure",
    "sliding_window",
    "semantic_embedding",
    "parent_child",
    "semantic",
)
DEFAULT_STRATEGIES = STRATEGIES
DEFAULT_FAKE_DIMENSIONS = 64
ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="benchmark:employee",
    acl_tags=("employee",),
)


# ---------------------------------------------------------------------------
# Synthetic documents (same page content at every size)
# ---------------------------------------------------------------------------


def _page_text(page_number: int) -> str:
    table = ""
    if page_number % 2 == 0:
        table = (
            "\n\n| Step | Action |\n"
            "| --- | --- |\n"
            "| 1 | Open the Company Portal. |\n"
            "| 2 | Install the Acme VPN client. |\n"
            "| 3 | Approve the MFA prompt. |\n"
        )
    return (
        f"VPN Manual page {page_number}. "
        f"Section {page_number} explains how to install and troubleshoot the "
        "Acme VPN client. Download the client from the Company Portal, approve "
        "the MFA prompt, and verify that the tunnel is connected before opening "
        "a support ticket. If the client cannot connect, confirm that the "
        "device has internet access, restart the client, and check for error "
        "691 in the authentication log. If internal sites do not load while "
        "public sites work, disconnect and reconnect to refresh split-tunnel "
        "routes and DNS settings."
        + table
    )


def _page_block(page_number: int) -> TextBlock:
    has_table = page_number % 2 == 0
    return TextBlock(
        text=_page_text(page_number),
        page=page_number,
        section=f"VPN Manual > Section {page_number}",
        headings=("VPN Manual", f"Section {page_number}"),
        has_table=has_table,
        table_count=1 if has_table else 0,
    )


def build_synthetic_document(
    page_count: int,
    *,
    source_type: str = "pdf",
    document_id: str | None = None,
) -> LoadedDocument:
    """Build an identical-prefix synthetic document with ``page_count`` pages."""

    pages = max(1, int(page_count))
    suffix = "pdf" if source_type == "pdf" else source_type
    spec = DocumentSpec(
        id=document_id or f"doc-benchmark-{suffix}-{pages}",
        title=f"Synthetic {pages}-page VPN Manual",
        source=f"synthetic-{pages}-page.{suffix}",
        source_type=source_type,
        version="1.0",
        tenant_id="demo",
        acl_tags=("employee",),
        tags=("benchmark", "synthetic"),
        synthetic=True,
    )
    blocks = tuple(_page_block(number) for number in range(1, pages + 1))
    checksum = hashlib.sha256(
        "\n\n".join(block.text for block in blocks).encode("utf-8")
    ).hexdigest()
    return LoadedDocument(spec=spec, blocks=blocks, checksum=checksum)


def build_synthetic_markdown(page_count: int) -> str:
    """Return Markdown text with headings, tables, and long sections."""

    parts = ["# VPN Performance Benchmark Manual"]
    for number in range(1, max(1, int(page_count)) + 1):
        parts.append(f"## Section {number}\n\n{_page_text(number)}")
    return "\n\n".join(parts)


def write_synthetic_pdf(
    path: str | Path,
    page_count: int,
    *,
    title: str = "VPN Performance Benchmark Manual",
) -> Path:
    """Write a real multi-page PDF with extractable, page-unique text."""

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    pages = max(1, int(page_count))
    writer = PdfWriter()
    font_ref = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    for number in range(1, pages + 1):
        page = writer.add_blank_page(width=612, height=792)
        text = (
            f"{title} page {number}. "
            f"{_page_text(number).replace(chr(10), ' ')}"
        )
        escaped = (
            text.replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        stream = DecodedStreamObject()
        stream.set_data(
            f"BT /F1 10 Tf 36 756 Td ({escaped}) Tj ET".encode("latin-1")
        )
        page[NameObject("/Contents")] = writer._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {NameObject("/F1"): font_ref}
                )
            }
        )
    with output.open("wb") as handle:
        writer.write(handle)
    return output


# ---------------------------------------------------------------------------
# Measurement helpers
# ---------------------------------------------------------------------------


def percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(
        len(ordered) - 1,
        max(0, round(fraction * (len(ordered) - 1))),
    )
    return round(float(ordered[index]), 4)


def _latency_summary(values: Sequence[float]) -> Dict[str, Any]:
    if not values:
        return {
            "runs": 0,
            "p50_ms": 0.0,
            "p95_ms": 0.0,
            "mean_ms": 0.0,
            "min_ms": 0.0,
            "max_ms": 0.0,
        }
    return {
        "runs": len(values),
        "p50_ms": percentile(values, 0.50),
        "p95_ms": percentile(values, 0.95),
        "mean_ms": round(statistics.fmean(values), 4),
        "min_ms": round(min(values), 4),
        "max_ms": round(max(values), 4),
    }


def _rss_bytes() -> int | None:
    try:
        statm = Path("/proc/self/statm")
        if statm.exists():
            fields = statm.read_text(encoding="utf-8").split()
            if len(fields) > 1:
                page_size = int(os.sysconf("SC_PAGE_SIZE"))
                return int(fields[1]) * page_size
    except Exception:  # noqa: BLE001 - best-effort OS measurement
        pass
    try:
        import resource

        value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return value if sys.platform == "darwin" else value * 1024
    except Exception:  # noqa: BLE001 - best-effort OS measurement
        return None


def _boundary_overlap(previous: str, current: str) -> int:
    """Longest suffix of ``previous`` equal to a prefix of ``current``."""

    if not previous or not current:
        return 0
    pattern = current[: min(len(current), len(previous))]
    if not pattern:
        return 0
    prefix = [0] * len(pattern)
    matched = 0
    for index in range(1, len(pattern)):
        while matched and pattern[index] != pattern[matched]:
            matched = prefix[matched - 1]
        if pattern[index] == pattern[matched]:
            matched += 1
        prefix[index] = matched
    matched = 0
    for index, character in enumerate(previous):
        while matched and character != pattern[matched]:
            matched = prefix[matched - 1]
        if character == pattern[matched]:
            matched += 1
            if matched == len(pattern):
                if index == len(previous) - 1:
                    return matched
                matched = prefix[matched - 1]
    return matched


class CountingEmbeddings(Embeddings):
    """Wrap an embedding provider and count underlying provider API calls."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.provider = inner
        self.model = str(getattr(inner, "model", "") or "")
        self.dimensions = int(getattr(inner, "dimensions", 0) or 0)
        self.document_calls = 0
        self.document_items = 0
        self.query_calls = 0
        self.query_items = 0

    def reset(self) -> None:
        self.document_calls = 0
        self.document_items = 0
        self.query_calls = 0
        self.query_items = 0

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        self.document_calls += 1
        self.document_items += len(texts)
        return self.inner.embed_documents(texts)

    def embed_query(self, text: str) -> List[float]:
        self.query_calls += 1
        self.query_items += 1
        return self.inner.embed_query(text)


def _provider_identity(provider: Any) -> Tuple[str, str]:
    seen: set[int] = set()
    current = provider
    model = ""
    provider_name = ""
    depth = 0
    while current is not None and id(current) not in seen and depth < 10:
        seen.add(id(current))
        depth += 1
        for attribute in ("model_name", "model"):
            if not model:
                value = getattr(current, attribute, None)
                if isinstance(value, str) and value.strip():
                    model = value.strip()
        raw_provider = getattr(current, "provider", None)
        if (
            not provider_name
            and isinstance(raw_provider, str)
            and raw_provider.strip()
        ):
            provider_name = raw_provider.strip()
        next_provider = raw_provider
        if next_provider is None or isinstance(next_provider, str):
            next_provider = getattr(current, "inner", None)
        if next_provider is None:
            next_provider = getattr(current, "_provider", None)
        if next_provider is None or next_provider is current:
            break
        current = next_provider
    if not model:
        model = type(provider).__name__
    if not provider_name:
        provider_name = model
    return provider_name, model


def _embedding_evidence(
    provider: Any,
    *,
    live: bool = False,
    provider_hint: str = "",
) -> Dict[str, Any]:
    provider_name, model = _provider_identity(provider)
    if provider_hint:
        provider_name = provider_hint
    fake = (
        provider_name.lower() == "fake"
        or model.lower().startswith("fake-hash")
        or "fakeembeddingprovider" in type(provider).__name__.lower()
    )
    if fake:
        evidence_level = "offline-fake-provider"
        label = (
            f"OFFLINE FAKE PROVIDER ({provider_name}:{model}) — deterministic "
            "hash vectors, not semantic quality"
        )
        effective_live = False
    elif live:
        evidence_level = "live-embedding-provider"
        label = f"REAL EMBEDDING PROVIDER ({provider_name}:{model})"
        effective_live = True
    else:
        evidence_level = "offline-custom-provider"
        label = (
            f"OFFLINE/CUSTOM EMBEDDING PROVIDER ({provider_name}:{model}) — "
            "not live provider evidence"
        )
        effective_live = False
    return {
        "provider": provider_name,
        "model": model,
        "live": effective_live,
        "is_fake": fake,
        "evidence_level": evidence_level,
        "label": label,
    }


embedding_evidence = _embedding_evidence


def _chunk_metrics(chunks: Sequence[Chunk]) -> Dict[str, Any]:
    sizes = [len(chunk.content) for chunk in chunks]
    reported_overlaps: List[int] = []
    for chunk in chunks:
        value = (chunk.metadata or {}).get("overlap_with_previous")
        if isinstance(value, int) and not isinstance(value, bool):
            reported_overlaps.append(max(0, value))
    measured_overlaps = [
        _boundary_overlap(previous.content, current.content)
        for previous, current in zip(chunks, chunks[1:])
    ]
    required_keys = (
        "source",
        "source_type",
        "strategy",
        "heading",
        "headings",
        "has_table",
        "table_count",
    )
    with_required = sum(
        1
        for chunk in chunks
        if all(key in (chunk.metadata or {}) for key in required_keys)
    )
    with_source = sum(
        1 for chunk in chunks if (chunk.metadata or {}).get("source")
    )
    with_strategy = sum(
        1 for chunk in chunks if (chunk.metadata or {}).get("strategy")
    )
    with_page = sum(1 for chunk in chunks if chunk.page is not None)
    with_section = sum(1 for chunk in chunks if bool(chunk.section))
    with_headings = sum(
        1
        for chunk in chunks
        if (chunk.metadata or {}).get("heading")
        or (chunk.metadata or {}).get("headings")
    )
    with_table = sum(
        1
        for chunk in chunks
        if (chunk.metadata or {}).get("has_table")
        or (chunk.metadata or {}).get("table_count")
    )
    page_boundary_crossing = 0
    page_metadata_chunks = 0
    for chunk in chunks:
        metadata = chunk.metadata or {}
        page_start = metadata.get("page_start")
        page_end = metadata.get("page_end")
        if isinstance(page_start, int) and isinstance(page_end, int):
            page_metadata_chunks += 1
            if page_end > page_start:
                page_boundary_crossing += 1
    overlap_max = (
        max(reported_overlaps)
        if reported_overlaps
        else (max(measured_overlaps) if measured_overlaps else None)
    )
    overlap_avg = (
        round(statistics.fmean(reported_overlaps), 2)
        if reported_overlaps
        else (
            round(statistics.fmean(measured_overlaps), 2)
            if measured_overlaps
            else None
        )
    )
    return {
        "chunk_count": len(chunks),
        "total_chunk_chars": sum(sizes),
        "avg_chunk_chars": (
            round(statistics.fmean(sizes), 2) if sizes else 0.0
        ),
        "max_chunk_chars": max(sizes) if sizes else 0,
        "min_chunk_chars": min(sizes) if sizes else 0,
        "overlap_measured": bool(reported_overlaps or measured_overlaps),
        "overlap_avg_chars": overlap_avg,
        "overlap_max_chars": overlap_max,
        "overlap": {
            "metadata_reported": bool(reported_overlaps),
            "metadata_total_chars": sum(reported_overlaps),
            "metadata_avg_chars": (
                round(statistics.fmean(reported_overlaps), 2)
                if reported_overlaps
                else None
            ),
            "metadata_max_chars": (
                max(reported_overlaps) if reported_overlaps else None
            ),
            "metadata_chunks_with_overlap": sum(
                1 for value in reported_overlaps if value > 0
            ),
            "measured_adjacent_total_chars": sum(measured_overlaps),
            "measured_adjacent_avg_chars": (
                round(statistics.fmean(measured_overlaps), 2)
                if measured_overlaps
                else None
            ),
            "measured_adjacent_max_chars": (
                max(measured_overlaps) if measured_overlaps else None
            ),
            "measured_adjacent_pairs_with_overlap": sum(
                1 for value in measured_overlaps if value > 0
            ),
        },
        "metadata_preservation": {
            "total_chunks": len(chunks),
            "required_keys": list(required_keys),
            "all_required_present": bool(chunks)
            and with_required == len(chunks),
            "chunks_with_required_keys": with_required,
            "with_source": with_source,
            "with_strategy": with_strategy,
            "with_page": with_page,
            "with_section": with_section,
            "with_headings": with_headings,
            "with_table_metadata": with_table,
            "with_page_metadata": page_metadata_chunks,
            "page_boundary_crossing_chunks": page_boundary_crossing,
        },
    }


# ---------------------------------------------------------------------------
# 1. Chunking benchmark
# ---------------------------------------------------------------------------


def measure_chunking_strategy(
    document: LoadedDocument,
    strategy: str,
    *,
    embedder: Any = None,
    repeats: int = 1,
    measure_memory: bool = True,
    max_document_chars: int | None = None,
    max_document_pages: int | None = None,
    max_document_chunks: int | None = None,
) -> Dict[str, Any]:
    """Run one strategy and return measured duration, size, overlap, memory and metadata stats."""

    repeats = max(1, int(repeats))
    durations: List[float] = []
    chunks: List[Chunk] | None = None
    for repeat_index in range(repeats):
        started = time.perf_counter()
        try:
            produced = chunk_document(
                document,
                strategy=strategy,
                embedder=embedder,
                max_document_chars=max_document_chars,
                max_document_pages=max_document_pages,
                max_document_chunks=max_document_chunks,
            )
        except ChunkingError as exc:
            return {
                "strategy": strategy,
                "available": False,
                "error_type": type(exc).__name__,
                "reason": str(exc),
                "duration_ms": round(
                    (time.perf_counter() - started) * 1000, 3
                ),
                "chunk_count": 0,
                "avg_chunk_chars": 0.0,
                "max_chunk_chars": 0,
                "min_chunk_chars": 0,
                "total_chunk_chars": 0,
                "overlap": {},
                "memory": {},
                "metadata_preservation": {},
            }
        durations.append((time.perf_counter() - started) * 1000)
        if repeat_index == 0:
            chunks = list(produced)
    assert chunks is not None
    memory: Dict[str, Any] = {
        "tracemalloc_measured": False,
        "tracemalloc_peak_bytes": None,
        "rss_before_bytes": None,
        "rss_after_bytes": None,
        "rss_delta_bytes": None,
    }
    if measure_memory:
        rss_before = _rss_bytes()
        tracemalloc.start()
        try:
            chunk_document(
                document,
                strategy=strategy,
                embedder=embedder,
                max_document_chars=max_document_chars,
                max_document_pages=max_document_pages,
                max_document_chunks=max_document_chunks,
            )
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        rss_after = _rss_bytes()
        memory = {
            "tracemalloc_measured": True,
            "tracemalloc_peak_bytes": int(peak),
            "rss_before_bytes": rss_before,
            "rss_after_bytes": rss_after,
            "rss_delta_bytes": (
                int(rss_after - rss_before)
                if rss_before is not None and rss_after is not None
                else None
            ),
            "note": (
                "tracemalloc peak is measured on an identical second chunking "
                "pass so the duration pass has no tracing overhead."
            ),
        }
    metrics = _chunk_metrics(chunks)
    return {
        "strategy": strategy,
        "available": True,
        "error_type": "",
        "reason": "",
        "duration_ms": round(statistics.fmean(durations), 3),
        "repeats": repeats,
        "duration_runs_ms": [round(value, 3) for value in durations],
        **metrics,
        "memory": memory,
    }


def benchmark_chunking_strategies(
    *,
    page_sizes: Sequence[int] = DEFAULT_PAGE_SIZES,
    strategies: Sequence[str] = STRATEGIES,
    embedder: Any = None,
    repeats: int = 1,
    measure_memory: bool = True,
    max_document_chars: int | None = None,
    max_document_pages: int | None = None,
    max_document_chunks: int | None = None,
) -> Dict[str, Any]:
    if embedder is None:
        embedder = FakeEmbeddingProvider(dimensions=DEFAULT_FAKE_DIMENSIONS)
    evidence = _embedding_evidence(embedder)
    documents: Dict[str, Dict[str, Any]] = {}
    results: Dict[str, Dict[str, Any]] = {}
    for pages in page_sizes:
        page_count = int(pages)
        if page_count <= 0:
            raise ValueError("page sizes must be positive integers")
        document = build_synthetic_document(page_count, source_type="pdf")
        documents[str(page_count)] = {
            "document_id": document.spec.id,
            "source": document.spec.source,
            "source_type": document.spec.source_type,
            "page_count": page_count,
            "char_count": sum(len(block.text) for block in document.blocks),
            "block_count": len(document.blocks),
            "checksum": document.checksum,
        }
        results[str(page_count)] = {}
        for strategy in strategies:
            results[str(page_count)][strategy] = measure_chunking_strategy(
                document,
                strategy,
                embedder=embedder,
                repeats=repeats,
                measure_memory=measure_memory,
                max_document_chars=max_document_chars,
                max_document_pages=max_document_pages,
                max_document_chunks=max_document_chunks,
            )
    return {
        "page_sizes": [int(size) for size in page_sizes],
        "strategies": list(strategies),
        "documents": documents,
        "results": results,
        "embedding": evidence,
        "limits": {
            "max_document_chars": max_document_chars,
            "max_document_pages": max_document_pages,
            "max_document_chunks": max_document_chunks,
        },
    }


# ---------------------------------------------------------------------------
# 2. Embedding cache cold vs warm
# ---------------------------------------------------------------------------


def benchmark_embedding_cache(
    *,
    provider: Any = None,
    texts: Sequence[str] | None = None,
    query: str = "How do I install the VPN client and approve MFA?",
    max_tokens: int = 1_000_000,
    live: bool = False,
) -> Dict[str, Any]:
    if provider is None:
        provider = FakeEmbeddingProvider(dimensions=DEFAULT_FAKE_DIMENSIONS)
    evidence = _embedding_evidence(provider, live=live)
    if texts is None:
        document = build_synthetic_document(10, source_type="markdown")
        texts = [block.text for block in document.blocks]
    items = [str(text) for text in texts]
    counted = CountingEmbeddings(provider)
    budgeted = BudgetedEmbeddingProvider(counted, max_tokens=max_tokens)

    started = time.perf_counter()
    cold_vectors = budgeted.embed_documents(items)
    cold_query = budgeted.embed_query(query)
    cold_duration_ms = (time.perf_counter() - started) * 1000
    cold_hits = budgeted.cache_hits
    cold_misses = budgeted.cache_misses
    cold_tokens = budgeted.tokens_used
    cold = {
        "run": "cold",
        "document_items": len(items),
        "query_items": 1,
        "provider_document_calls": counted.document_calls,
        "provider_document_items": counted.document_items,
        "provider_query_calls": counted.query_calls,
        "provider_query_items": counted.query_items,
        "api_calls": counted.document_calls + counted.query_calls,
        "provider_api_calls": counted.document_calls + counted.query_calls,
        "cache_hits": cold_hits,
        "cache_misses": cold_misses,
        "cache_hits_total": cold_hits,
        "cache_misses_total": cold_misses,
        "tokens_used": cold_tokens,
        "duration_ms": round(cold_duration_ms, 3),
    }

    counted.reset()
    started = time.perf_counter()
    warm_vectors = budgeted.embed_documents(items)
    warm_query = budgeted.embed_query(query)
    warm_duration_ms = (time.perf_counter() - started) * 1000
    warm = {
        "run": "warm",
        "document_items": len(items),
        "query_items": 1,
        "provider_document_calls": counted.document_calls,
        "provider_document_items": counted.document_items,
        "provider_query_calls": counted.query_calls,
        "provider_query_items": counted.query_items,
        "api_calls": counted.document_calls + counted.query_calls,
        "provider_api_calls": counted.document_calls + counted.query_calls,
        "cache_hits": budgeted.cache_hits - cold_hits,
        "cache_misses": budgeted.cache_misses - cold_misses,
        "cache_hits_total": budgeted.cache_hits,
        "cache_misses_total": budgeted.cache_misses,
        "tokens_used": budgeted.tokens_used - cold_tokens,
        "tokens_used_total": budgeted.tokens_used,
        "duration_ms": round(warm_duration_ms, 3),
    }
    return {
        "embedding": evidence,
        "text_count": len(items),
        "unique_text_count": len(set(items)),
        "query": query,
        "cold": cold,
        "warm": warm,
        "vectors_equal": (
            cold_vectors == warm_vectors and cold_query == warm_query
        ),
    }


# ---------------------------------------------------------------------------
# 3. Initial indexing vs repeated ingestion of an unchanged corpus
# ---------------------------------------------------------------------------


def benchmark_repeated_indexing(
    *,
    embedder: Any = None,
    manifest_path: str | Path = MANIFEST_PATH,
    strategy: str = "recursive",
    batch_size: int = 16,
    live: bool = False,
) -> Dict[str, Any]:
    if embedder is None:
        embedder = FakeEmbeddingProvider(dimensions=DEFAULT_FAKE_DIMENSIONS)
    evidence = _embedding_evidence(embedder, live=live)
    counted = CountingEmbeddings(embedder)
    with tempfile.TemporaryDirectory() as directory:
        index_dir = Path(directory) / "faiss_index"
        started = time.perf_counter()
        first = refresh_faiss_index(
            manifest_path=manifest_path,
            index_dir=index_dir,
            strategy=strategy,
            embeddings=counted,
            batch_size=batch_size,
            backup=False,
        )
        first_ms = (time.perf_counter() - started) * 1000
        first_calls = counted.document_calls
        first_items = counted.document_items
        cache_after_first = (index_dir / ".embedding_cache.json").exists()
        counted.reset()

        started = time.perf_counter()
        second = refresh_faiss_index(
            manifest_path=manifest_path,
            index_dir=index_dir,
            strategy=strategy,
            embeddings=counted,
            batch_size=batch_size,
            backup=False,
        )
        second_ms = (time.perf_counter() - started) * 1000
        cache_after_second = (index_dir / ".embedding_cache.json").exists()

        return {
            "embedding": evidence,
            "manifest_path": str(manifest_path),
            "strategy": strategy,
            "document_count": int(first.get("document_count") or 0),
            "active_document_ids": list(first.get("active_document_ids") or []),
            "chunk_count": int(first.get("chunk_count") or 0),
            "initial": {
                "run": "initial",
                "duration_ms": round(first_ms, 3),
                "chunk_count": int(first.get("chunk_count") or 0),
                "vector_count": int(first.get("vector_count") or 0),
                "provider_document_calls": first_calls,
                "provider_document_items": first_items,
                "api_calls": first_calls,
                "provider_api_calls": first_calls,
                "embedding_cache_hits": int(
                    first.get("embedding_cache_hits") or 0
                ),
                "embedding_cache_misses": int(
                    first.get("embedding_cache_misses") or 0
                ),
                "cache_file_exists": cache_after_first,
            },
            "repeated": {
                "run": "repeated",
                "duration_ms": round(second_ms, 3),
                "chunk_count": int(second.get("chunk_count") or 0),
                "vector_count": int(second.get("vector_count") or 0),
                "provider_document_calls": counted.document_calls,
                "provider_document_items": counted.document_items,
                "api_calls": counted.document_calls,
                "provider_api_calls": counted.document_calls,
                "embedding_cache_hits": int(
                    second.get("embedding_cache_hits") or 0
                ),
                "embedding_cache_misses": int(
                    second.get("embedding_cache_misses") or 0
                ),
                "cache_file_exists": cache_after_second,
                "unchanged_chunk_count": (
                    second.get("chunk_count") == first.get("chunk_count")
                ),
                "unchanged_vector_count": (
                    second.get("vector_count") == first.get("vector_count")
                ),
            },
        }


# ---------------------------------------------------------------------------
# 4. Retrieval latency and Recall@5
# ---------------------------------------------------------------------------


class _TimedRetriever:
    def __init__(self, retriever: Any) -> None:
        self.retriever = retriever
        self.backend = getattr(retriever, "backend", "retriever")
        self.last_backend = self.backend
        self.latencies_ms: List[float] = []

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> Any:
        started = time.perf_counter()
        result = self.retriever.search(query, access=access, k=k)
        self.latencies_ms.append((time.perf_counter() - started) * 1000)
        self.last_backend = getattr(
            self.retriever, "last_backend", self.backend
        )
        return result


def benchmark_retrieval(
    *,
    strategies: Sequence[str] = STRATEGIES,
    manifest_path: str | Path = MANIFEST_PATH,
    gold_path: str | Path = GOLD_PATH,
    k: int = 5,
) -> Dict[str, Any]:
    gold = load_gold_set(gold_path)
    dataset = {
        "path": str(gold_path),
        "version": str(gold.get("version") or ""),
        "dataset_id": str(gold.get("dataset_id") or ""),
        "status": str(gold.get("status") or ""),
        "labels_reviewed": bool(gold.get("labels_reviewed")),
        "case_count": len(gold.get("cases") or []),
        "note": (
            "Fixed provisional retrieval gold set; labels_reviewed is false. "
            "Recall@5 is measured against these labels, not human-verified "
            "production quality."
        ),
    }
    dense_embedding = FakeEmbeddingProvider(dimensions=256)
    dense_evidence = _embedding_evidence(dense_embedding)
    results: Dict[str, Any] = {}
    for strategy in strategies:
        try:
            hits = list(
                load_corpus_hits(manifest_path, strategy=strategy)
            )
        except ChunkingError as exc:
            results[strategy] = {
                "strategy": strategy,
                "available": False,
                "error_type": type(exc).__name__,
                "reason": str(exc),
                "chunk_count": 0,
                "retrievers": {},
            }
            continue
        strategy_result: Dict[str, Any] = {
            "strategy": strategy,
            "available": True,
            "chunk_count": len(hits),
            "retrievers": {},
        }
        factories = {
            "bm25": lambda: BM25Retriever(hits),
            "dense_hash_256": lambda: DenseHashRetriever(
                hits, dimensions=256
            ),
        }
        for retriever_name, factory in factories.items():
            build_started = time.perf_counter()
            retriever = factory()
            build_ms = (time.perf_counter() - build_started) * 1000
            timed = _TimedRetriever(retriever)
            started = time.perf_counter()
            evaluation = evaluate_retriever(
                timed, gold, access=ACCESS, ks=(k,)
            )
            total_ms = (time.perf_counter() - started) * 1000
            latency = _latency_summary(timed.latencies_ms)
            recall_at_5 = float(evaluation.get("recall@5") or 0.0)
            strategy_result["retrievers"][retriever_name] = {
                "backend": evaluation.get("backend") or retriever_name,
                "cases": int(evaluation.get("cases") or 0),
                "positive_cases": int(evaluation.get("positive_cases") or 0),
                "recall@5": recall_at_5,
                "recall_at_5": recall_at_5,
                "mrr": float(evaluation.get("mrr") or 0.0),
                "ndcg@5": float(evaluation.get("ndcg@5") or 0.0),
                "leakage_cases": int(evaluation.get("leakage_cases") or 0),
                "latency_p50_ms": latency["p50_ms"],
                "latency_p95_ms": latency["p95_ms"],
                "p50_ms": latency["p50_ms"],
                "p95_ms": latency["p95_ms"],
                "latency_mean_ms": latency["mean_ms"],
                "latency_min_ms": latency["min_ms"],
                "latency_max_ms": latency["max_ms"],
                "query_runs": latency["runs"],
                "build_duration_ms": round(build_ms, 3),
                "evaluation_duration_ms": round(total_ms, 3),
            }
        results[strategy] = strategy_result
    return {
        "dataset": dataset,
        "k": k,
        "retrievers": ["bm25", "dense_hash_256"],
        "embedding": dense_evidence,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Orchestration, reports, and exports
# ---------------------------------------------------------------------------


def _env_limit(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer") from exc
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def run_benchmark(
    *,
    page_sizes: Sequence[int] = DEFAULT_PAGE_SIZES,
    strategies: Sequence[str] = STRATEGIES,
    repeats: int = 1,
    live_embeddings: bool = False,
    measure_memory: bool = True,
    max_document_chars: int | None = None,
    max_document_pages: int | None = None,
    max_document_chunks: int | None = None,
    manifest_path: str | Path = MANIFEST_PATH,
    gold_path: str | Path = GOLD_PATH,
) -> Dict[str, Any]:
    if live_embeddings:
        settings = RagSettings.from_env()
        embedder = build_embedding_provider(settings)
        evidence = _embedding_evidence(
            embedder,
            live=True,
            provider_hint=settings.embedding_provider,
        )
    else:
        embedder = FakeEmbeddingProvider(dimensions=DEFAULT_FAKE_DIMENSIONS)
        evidence = _embedding_evidence(embedder, live=False)

    resolved_chars = (
        max_document_chars
        if max_document_chars is not None
        else _env_limit("RAG_MAX_DOCUMENT_CHARS", DEFAULT_MAX_DOCUMENT_CHARS)
    )
    resolved_pages = (
        max_document_pages
        if max_document_pages is not None
        else _env_limit("RAG_MAX_DOCUMENT_PAGES", DEFAULT_MAX_DOCUMENT_PAGES)
    )
    resolved_chunks = (
        max_document_chunks
        if max_document_chunks is not None
        else _env_limit("RAG_MAX_DOCUMENT_CHUNKS", DEFAULT_MAX_DOCUMENT_CHUNKS)
    )
    chunking = benchmark_chunking_strategies(
        page_sizes=page_sizes,
        strategies=strategies,
        embedder=embedder,
        repeats=repeats,
        measure_memory=measure_memory and not evidence["live"],
        max_document_chars=resolved_chars,
        max_document_pages=resolved_pages,
        max_document_chunks=resolved_chunks,
    )
    embedding_cache = benchmark_embedding_cache(
        provider=embedder,
        live=evidence["live"],
    )
    indexing = benchmark_repeated_indexing(
        embedder=embedder,
        manifest_path=manifest_path,
        live=evidence["live"],
    )
    retrieval = benchmark_retrieval(
        strategies=strategies,
        manifest_path=manifest_path,
        gold_path=gold_path,
    )
    report: Dict[str, Any] = {
        "benchmark_version": BENCHMARK_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": (
            "live-embedding-provider"
            if evidence["live"]
            else "offline-deterministic"
        ),
        "live_evidence": bool(evidence["live"]),
        "embedding_evidence": evidence,
        "not_quality_evidence": True,
        "note": (
            "Chunking counts, timings, overlap, memory, cache calls, and "
            "retrieval latency are measured local execution. LLM/embedding "
            "semantic quality is not measured by a fake-hash provider; see "
            "embedding_evidence."
        ),
        "config": {
            "page_sizes": [int(size) for size in page_sizes],
            "strategies": list(strategies),
            "repeats": max(1, int(repeats)),
            "live_embeddings": bool(live_embeddings),
            "manifest_path": str(manifest_path),
            "gold_path": str(gold_path),
            "limits": {
                "max_document_chars": resolved_chars,
                "max_document_pages": resolved_pages,
                "max_document_chunks": resolved_chunks,
            },
        },
        "chunking": chunking,
        "embedding_cache": embedding_cache,
        "indexing": indexing,
        "retrieval": retrieval,
        "limitations": [
            "Default embedding runs use FakeEmbeddingProvider (fake-hash-v1, "
            "64 dimensions): deterministic hashing, not semantic quality.",
            "Neural cross-encoder/LLM reranking quality is not part of this "
            "benchmark; reranking benchmarks remain in "
            "experiments/rag/optimization_benchmark.py.",
            "The 30-case retrieval gold set is provisional and "
            "labels_reviewed is false.",
            "Chunking durations and p50/p95 latencies are single-machine "
            "in-process measurements and vary by hardware/load.",
            "Semantic chunking in the synthetic benchmark uses the same "
            "offline fake provider unless --live-embeddings is enabled.",
        ],
    }
    return report


def _format_number(value: Any, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _memory_kb(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "—"
    return f"{value / 1024:.1f} KB"


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> List[str]:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append(
            "| "
            + " | ".join(str(cell).replace("|", "\\|") for cell in row)
            + " |"
        )
    return lines


def _bar_chart(
    title: str,
    entries: Sequence[Tuple[str, float]],
    *,
    unit: str = "",
    width: int = 36,
    digits: int = 2,
) -> List[str]:
    lines = [f"**{title}**", ""]
    if not entries:
        lines.append("_No available measurements._")
        lines.append("")
        return lines
    maximum = max((value for _label, value in entries), default=0.0)
    label_width = max(len(label) for label, _value in entries)
    for label, value in entries:
        proportion = value / maximum if maximum > 0 else 0.0
        bar_length = max(0, round(proportion * width))
        bar = "█" * bar_length if bar_length else "·"
        suffix = f"{unit}" if unit and not unit.startswith(" ") else unit
        lines.append(
            f"`{label.ljust(label_width)}` {bar} {value:.{digits}f}{suffix}"
        )
    lines.append("")
    return lines


def _chunking_table(
    page_count: str, result: Mapping[str, Any]
) -> List[str]:
    rows: List[str] = []
    for strategy in result.get("strategies", []):
        record = result["results"][str(page_count)][strategy]
        if not record.get("available"):
            rows.append(
                [
                    strategy,
                    "no",
                    _format_number(record.get("duration_ms")),
                    "0",
                    "—",
                    "—",
                    "—",
                    "—",
                    "—",
                    f"{record.get('error_type')}: {record.get('reason')}",
                ]
            )
            continue
        overlap = record.get("overlap") or {}
        overlap_max = (
            overlap.get("metadata_max_chars")
            if overlap.get("metadata_reported")
            else overlap.get("measured_adjacent_max_chars")
        )
        preservation = record.get("metadata_preservation") or {}
        memory = record.get("memory") or {}
        rows.append(
            [
                strategy,
                "yes",
                _format_number(record.get("duration_ms")),
                _format_number(record.get("chunk_count")),
                _format_number(record.get("avg_chunk_chars")),
                _format_number(record.get("max_chunk_chars")),
                _format_number(overlap_max),
                _memory_kb(memory.get("tracemalloc_peak_bytes")),
                (
                    f"{preservation.get('chunks_with_required_keys', 0)}/"
                    f"{preservation.get('total_chunks', 0)}"
                ),
                "",
            ]
        )
    return _md_table(
        [
            "Strategy",
            "Available",
            "Duration ms",
            "Chunks",
            "Avg chars",
            "Max chars",
            "Overlap max",
            "Peak memory",
            "Metadata",
            "Reason",
        ],
        rows,
    )


def render_markdown(report: Mapping[str, Any]) -> str:
    evidence = report.get("embedding_evidence") or {}
    lines: List[str] = [
        "# RAG Performance & Large Document Benchmark",
        "",
        f"- Generated: `{report.get('generated_at', '')}`",
        f"- Benchmark version: `{report.get('benchmark_version', '')}`",
        f"- Environment: `{report.get('environment', '')}`",
        f"- Embedding evidence: **{evidence.get('label', '')}**",
        f"- Live provider evidence: `{report.get('live_evidence', False)}`",
        "",
        "> Actual measured local execution values are shown below. "
        "No benchmark value is fabricated; unavailable strategies report "
        "their error instead of a synthetic score. The default run uses a "
        "deterministic offline fake-hash embedding provider and is not a "
        "semantic-quality benchmark.",
        "",
    ]
    config = report.get("config") or {}
    limits = config.get("limits") or {}
    lines.extend(
        [
            "## Configuration",
            "",
            "| Setting | Value |",
            "| --- | --- |",
            f"| Page sizes | {', '.join(str(item) for item in config.get('page_sizes', []))} |",
            f"| Strategies | {', '.join(str(item) for item in config.get('strategies', []))} |",
            f"| Repeats | {config.get('repeats', 1)} |",
            f"| max_document_chars | {limits.get('max_document_chars')} |",
            f"| max_document_pages | {limits.get('max_document_pages')} |",
            f"| max_document_chunks | {limits.get('max_document_chunks')} |",
            "",
        ]
    )

    chunking = report.get("chunking") or {}
    lines.extend(["## 1. Chunking strategies on identical documents", ""])
    for pages in chunking.get("page_sizes", []):
        document = (chunking.get("documents") or {}).get(str(pages), {})
        lines.append(
            f"### {pages}-page document "
            f"({_format_number(document.get('char_count', 0))} chars, "
            f"{_format_number(document.get('block_count', 0))} blocks)"
        )
        lines.append("")
        lines.extend(
            _chunking_table(
                str(pages),
                {
                    "strategies": chunking.get("strategies", []),
                    "results": chunking.get("results", {}),
                },
            )
        )
        lines.append("")
        lines.append(
            "Overlap max uses backend overlap metadata when present, "
            "otherwise the measured adjacent-chunk boundary overlap. "
            "Peak memory is the tracemalloc peak from an identical second pass."
        )
        lines.append("")

    largest = (
        str(max(chunking.get("page_sizes") or [0]))
        if chunking.get("page_sizes")
        else ""
    )
    largest_results = (chunking.get("results") or {}).get(largest, {})
    if largest_results:
        lines.extend(
            [
                f"### Charts (largest document: {largest} pages)",
                "",
            ]
        )
        available = [
            (strategy, record)
            for strategy, record in largest_results.items()
            if record.get("available")
        ]
        lines.extend(
            _bar_chart(
                "Chunk count by strategy",
                [
                    (strategy, float(record.get("chunk_count") or 0))
                    for strategy, record in available
                ],
                width=36,
                digits=0,
            )
        )
        lines.extend(
            _bar_chart(
                "Chunking duration by strategy (ms)",
                [
                    (strategy, float(record.get("duration_ms") or 0.0))
                    for strategy, record in available
                ],
                unit=" ms",
                width=36,
                digits=3,
            )
        )
        lines.extend(
            _bar_chart(
                "Average chunk size by strategy (chars)",
                [
                    (strategy, float(record.get("avg_chunk_chars") or 0.0))
                    for strategy, record in available
                ],
                unit=" chars",
                width=36,
                digits=1,
            )
        )

    cache = report.get("embedding_cache") or {}
    lines.extend(["## 2. Embedding cache cold vs warm", ""])
    cache_rows = []
    for run_name in ("cold", "warm"):
        record = cache.get(run_name) or {}
        cache_rows.append(
            [
                run_name,
                _format_number(record.get("document_items")),
                _format_number(record.get("provider_document_calls")),
                _format_number(record.get("provider_query_calls")),
                _format_number(record.get("cache_hits")),
                _format_number(record.get("cache_misses")),
                _format_number(record.get("tokens_used")),
                _format_number(record.get("duration_ms")),
            ]
        )
    lines.extend(
        _md_table(
            [
                "Run",
                "Document items",
                "Provider doc calls",
                "Provider query calls",
                "Cache hits",
                "Cache misses",
                "Tokens used",
                "Duration ms",
            ],
            cache_rows,
        )
    )
    lines.extend(
        [
            "",
            f"- Embedding evidence: **{(cache.get('embedding') or {}).get('label', '')}**",
            f"- Vectors equal between cold and warm: `{cache.get('vectors_equal')}`",
            "",
        ]
    )

    indexing = report.get("indexing") or {}
    lines.extend(
        [
            "## 3. Initial indexing vs repeated ingestion (unchanged corpus)",
            "",
        ]
    )
    index_rows = []
    for run_name in ("initial", "repeated"):
        record = indexing.get(run_name) or {}
        index_rows.append(
            [
                run_name,
                _format_number(record.get("duration_ms")),
                _format_number(record.get("chunk_count")),
                _format_number(record.get("vector_count")),
                _format_number(record.get("provider_document_calls")),
                _format_number(record.get("provider_document_items")),
                _format_number(record.get("embedding_cache_hits")),
                _format_number(record.get("embedding_cache_misses")),
                _format_number(record.get("cache_file_exists")),
            ]
        )
    lines.extend(
        _md_table(
            [
                "Run",
                "Duration ms",
                "Chunks",
                "Vectors",
                "Provider calls",
                "Provider items",
                "Cache hits",
                "Cache misses",
                "Cache file",
            ],
            index_rows,
        )
    )
    lines.extend(
        [
            "",
            f"- Active corpus: `{indexing.get('manifest_path', '')}` "
            f"({indexing.get('document_count', 0)} active document(s))",
            f"- Embedding evidence: **{(indexing.get('embedding') or {}).get('label', '')}**",
            "",
        ]
    )

    retrieval = report.get("retrieval") or {}
    dataset = retrieval.get("dataset") or {}
    lines.extend(
        [
            "## 4. Retrieval latency and Recall@5 (fixed query/gold dataset)",
            "",
            f"- Dataset: `{dataset.get('path', '')}` "
            f"({dataset.get('version', '')}, {dataset.get('case_count', 0)} cases, "
            f"labels_reviewed={dataset.get('labels_reviewed')})",
            f"- Retrieval embedding evidence for dense-hash: "
            f"**{(retrieval.get('embedding') or {}).get('label', '')}**",
            "",
        ]
    )
    retrieval_rows: List[List[str]] = []
    for strategy in retrieval.get("results", {}):
        record = retrieval["results"][strategy]
        if not record.get("available"):
            retrieval_rows.append(
                [
                    strategy,
                    "—",
                    "no",
                    "—",
                    "—",
                    "—",
                    "—",
                    "—",
                    f"{record.get('error_type')}: {record.get('reason')}",
                ]
            )
            continue
        for retriever_name, metrics in record.get("retrievers", {}).items():
            retrieval_rows.append(
                [
                    strategy,
                    retriever_name,
                    "yes",
                    _format_number(metrics.get("recall@5")),
                    _format_number(metrics.get("mrr")),
                    _format_number(metrics.get("ndcg@5")),
                    _format_number(metrics.get("latency_p50_ms")),
                    _format_number(metrics.get("latency_p95_ms")),
                    f"leakage={metrics.get('leakage_cases', 0)}",
                ]
            )
    lines.extend(
        _md_table(
            [
                "Strategy",
                "Retriever",
                "Available",
                "Recall@5",
                "MRR",
                "nDCG@5",
                "p50 ms",
                "p95 ms",
                "Notes",
            ],
            retrieval_rows,
        )
    )
    lines.append("")
    for retriever_name in ("bm25", "dense_hash_256"):
        entries: List[Tuple[str, float]] = []
        for strategy, record in retrieval.get("results", {}).items():
            if not record.get("available"):
                continue
            metrics = (record.get("retrievers") or {}).get(retriever_name)
            if metrics is not None:
                entries.append((strategy, float(metrics.get("recall@5") or 0.0)))
        lines.extend(
            _bar_chart(
                f"Recall@5 by strategy ({retriever_name})",
                entries,
                width=36,
                digits=4,
            )
        )

    lines.extend(["## 5. Evidence labels and limitations", ""])
    lines.append(f"- **Embedding evidence:** {evidence.get('label', '')}")
    lines.append(
        f"- **Offline fake provider:** `{evidence.get('is_fake', False)}`"
    )
    lines.append(
        f"- **Live provider evidence:** `{report.get('live_evidence', False)}`"
    )
    for limitation in report.get("limitations", []):
        lines.append(f"- {limitation}")
    lines.append("")
    return "\n".join(lines)


def export_json(report: Mapping[str, Any], path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    return output


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value)


def _write_csv(
    path: Path, fieldnames: Sequence[str], rows: Sequence[Mapping[str, Any]]
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames))
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {key: _csv_value(row.get(key)) for key in fieldnames}
            )
    return path


def chunking_csv_rows(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    chunking = report.get("chunking") or {}
    for page_count in chunking.get("page_sizes", []):
        size_key = str(page_count)
        for strategy in chunking.get("strategies", []):
            record = (
                (chunking.get("results") or {}).get(size_key, {}).get(strategy)
                or {}
            )
            overlap = record.get("overlap") or {}
            preservation = record.get("metadata_preservation") or {}
            memory = record.get("memory") or {}
            rows.append(
                {
                    "document_pages": page_count,
                    "strategy": strategy,
                    "available": bool(record.get("available")),
                    "duration_ms": record.get("duration_ms"),
                    "chunk_count": record.get("chunk_count"),
                    "avg_chunk_chars": record.get("avg_chunk_chars"),
                    "max_chunk_chars": record.get("max_chunk_chars"),
                    "min_chunk_chars": record.get("min_chunk_chars"),
                    "total_chunk_chars": record.get("total_chunk_chars"),
                    "overlap_metadata_reported": overlap.get(
                        "metadata_reported"
                    ),
                    "overlap_metadata_max_chars": overlap.get(
                        "metadata_max_chars"
                    ),
                    "overlap_measured_adjacent_max_chars": overlap.get(
                        "measured_adjacent_max_chars"
                    ),
                    "tracemalloc_peak_bytes": memory.get(
                        "tracemalloc_peak_bytes"
                    ),
                    "rss_before_bytes": memory.get("rss_before_bytes"),
                    "rss_after_bytes": memory.get("rss_after_bytes"),
                    "metadata_all_required_present": preservation.get(
                        "all_required_present"
                    ),
                    "metadata_with_required_keys": preservation.get(
                        "chunks_with_required_keys"
                    ),
                    "metadata_with_headings": preservation.get(
                        "with_headings"
                    ),
                    "metadata_with_table": preservation.get(
                        "with_table_metadata"
                    ),
                    "metadata_page_boundary_crossing_chunks": preservation.get(
                        "page_boundary_crossing_chunks"
                    ),
                    "metadata_total_chunks": preservation.get(
                        "total_chunks"
                    ),
                    "error_type": record.get("error_type"),
                    "reason": record.get("reason"),
                }
            )
    return rows


def embedding_cache_csv_rows(
    report: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    cache = report.get("embedding_cache") or {}
    evidence = cache.get("embedding") or {}
    rows: List[Dict[str, Any]] = []
    for run_name in ("cold", "warm"):
        record = cache.get(run_name) or {}
        rows.append(
            {
                "run": run_name,
                "provider": evidence.get("provider"),
                "model": evidence.get("model"),
                "live": evidence.get("live"),
                "embedding_evidence_level": evidence.get("evidence_level"),
                "text_count": cache.get("text_count"),
                "unique_text_count": cache.get("unique_text_count"),
                "document_items": record.get("document_items"),
                "query_items": record.get("query_items"),
                "provider_document_calls": record.get(
                    "provider_document_calls"
                ),
                "provider_document_items": record.get(
                    "provider_document_items"
                ),
                "provider_query_calls": record.get("provider_query_calls"),
                "provider_query_items": record.get("provider_query_items"),
                "cache_hits": record.get("cache_hits"),
                "cache_misses": record.get("cache_misses"),
                "cache_hits_total": record.get("cache_hits_total"),
                "cache_misses_total": record.get("cache_misses_total"),
                "tokens_used": record.get("tokens_used"),
                "duration_ms": record.get("duration_ms"),
                "vectors_equal": cache.get("vectors_equal"),
            }
        )
    return rows


def indexing_csv_rows(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    indexing = report.get("indexing") or {}
    evidence = indexing.get("embedding") or {}
    rows: List[Dict[str, Any]] = []
    for run_name in ("initial", "repeated"):
        record = indexing.get(run_name) or {}
        rows.append(
            {
                "run": run_name,
                "provider": evidence.get("provider"),
                "model": evidence.get("model"),
                "live": evidence.get("live"),
                "embedding_evidence_level": evidence.get("evidence_level"),
                "manifest_path": indexing.get("manifest_path"),
                "strategy": indexing.get("strategy"),
                "document_count": indexing.get("document_count"),
                "duration_ms": record.get("duration_ms"),
                "chunk_count": record.get("chunk_count"),
                "vector_count": record.get("vector_count"),
                "provider_document_calls": record.get(
                    "provider_document_calls"
                ),
                "provider_document_items": record.get(
                    "provider_document_items"
                ),
                "embedding_cache_hits": record.get("embedding_cache_hits"),
                "embedding_cache_misses": record.get(
                    "embedding_cache_misses"
                ),
                "cache_file_exists": record.get("cache_file_exists"),
                "unchanged_chunk_count": record.get("unchanged_chunk_count"),
                "unchanged_vector_count": record.get(
                    "unchanged_vector_count"
                ),
            }
        )
    return rows


def retrieval_csv_rows(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    retrieval = report.get("retrieval") or {}
    dataset = retrieval.get("dataset") or {}
    evidence = retrieval.get("embedding") or {}
    rows: List[Dict[str, Any]] = []
    for strategy, record in (retrieval.get("results") or {}).items():
        if not record.get("available"):
            rows.append(
                {
                    "strategy": strategy,
                    "retriever": "",
                    "available": False,
                    "dataset_version": dataset.get("version"),
                    "dataset_cases": dataset.get("case_count"),
                    "labels_reviewed": dataset.get("labels_reviewed"),
                    "embedding_provider": evidence.get("provider"),
                    "embedding_model": evidence.get("model"),
                    "embedding_evidence_level": evidence.get(
                        "evidence_level"
                    ),
                    "chunk_count": record.get("chunk_count"),
                    "error_type": record.get("error_type"),
                    "reason": record.get("reason"),
                }
            )
            continue
        for retriever_name, metrics in (
            record.get("retrievers") or {}
        ).items():
            rows.append(
                {
                    "strategy": strategy,
                    "retriever": retriever_name,
                    "available": True,
                    "dataset_version": dataset.get("version"),
                    "dataset_cases": dataset.get("case_count"),
                    "labels_reviewed": dataset.get("labels_reviewed"),
                    "embedding_provider": evidence.get("provider"),
                    "embedding_model": evidence.get("model"),
                    "embedding_evidence_level": evidence.get(
                        "evidence_level"
                    ),
                    "chunk_count": record.get("chunk_count"),
                    "backend": metrics.get("backend"),
                    "cases": metrics.get("cases"),
                    "positive_cases": metrics.get("positive_cases"),
                    "recall@5": metrics.get("recall@5"),
                    "mrr": metrics.get("mrr"),
                    "ndcg@5": metrics.get("ndcg@5"),
                    "leakage_cases": metrics.get("leakage_cases"),
                    "latency_p50_ms": metrics.get("latency_p50_ms"),
                    "latency_p95_ms": metrics.get("latency_p95_ms"),
                    "latency_mean_ms": metrics.get("latency_mean_ms"),
                    "latency_min_ms": metrics.get("latency_min_ms"),
                    "latency_max_ms": metrics.get("latency_max_ms"),
                    "query_runs": metrics.get("query_runs"),
                    "build_duration_ms": metrics.get("build_duration_ms"),
                    "evaluation_duration_ms": metrics.get(
                        "evaluation_duration_ms"
                    ),
                    "error_type": "",
                    "reason": "",
                }
            )
    return rows


def flatten_csv_rows(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Return a long-format CSV row per measured metric."""

    rows: List[Dict[str, Any]] = []
    for section, records in (
        ("chunking", chunking_csv_rows(report)),
        ("embedding_cache", embedding_cache_csv_rows(report)),
        ("indexing", indexing_csv_rows(report)),
        ("retrieval", retrieval_csv_rows(report)),
    ):
        for record in records:
            identity = {
                key: value
                for key, value in record.items()
                if key
                in {
                    "document_pages",
                    "strategy",
                    "retriever",
                    "run",
                    "provider",
                    "model",
                    "live",
                    "dataset_version",
                    "dataset_cases",
                }
            }
            for key, value in record.items():
                if key in identity:
                    continue
                rows.append(
                    {
                        "section": section,
                        "record": json.dumps(identity, sort_keys=True),
                        "metric": key,
                        "value": value,
                    }
                )
    return rows


def export_csv(report: Mapping[str, Any], path: str | Path) -> Path:
    """Export split tables when ``path`` is a directory or a flat CSV file."""

    output = Path(path)
    if output.suffix.lower() == ".csv":
        rows = flatten_csv_rows(report)
        return _write_csv(
            output, ["section", "record", "metric", "value"], rows
        )
    output.mkdir(parents=True, exist_ok=True)
    _write_csv(
        output / "chunking.csv",
        list(chunking_csv_rows(report)[0].keys())
        if chunking_csv_rows(report)
        else [],
        chunking_csv_rows(report),
    )
    _write_csv(
        output / "embedding_cache.csv",
        list(embedding_cache_csv_rows(report)[0].keys()),
        embedding_cache_csv_rows(report),
    )
    _write_csv(
        output / "indexing.csv",
        list(indexing_csv_rows(report)[0].keys()),
        indexing_csv_rows(report),
    )
    _write_csv(
        output / "retrieval.csv",
        list(retrieval_csv_rows(report)[0].keys())
        if retrieval_csv_rows(report)
        else [],
        retrieval_csv_rows(report),
    )
    return output


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run the NEXUS RAG performance and large-document benchmark."
        )
    )
    parser.add_argument(
        "--page-sizes",
        type=int,
        nargs="+",
        default=list(DEFAULT_PAGE_SIZES),
        help="Synthetic document page counts (default: 10 100 500).",
    )
    parser.add_argument(
        "--strategies",
        choices=list(DEFAULT_SIZES.keys()),
        nargs="+",
        default=list(STRATEGIES),
        help="Chunking strategies to benchmark (default: all implemented).",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="Chunking duration repeats for each strategy/size.",
    )
    parser.add_argument(
        "--live-embeddings",
        action="store_true",
        help=(
            "Use the configured real provider instead of the default offline "
            "fake provider (requires credentials and ALLOW_LIVE_PROVIDER_CALLS=1)."
        ),
    )
    parser.add_argument(
        "--max-document-chars",
        type=int,
        default=None,
        help="Override RAG_MAX_DOCUMENT_CHARS for this benchmark.",
    )
    parser.add_argument(
        "--max-document-pages",
        type=int,
        default=None,
        help="Override RAG_MAX_DOCUMENT_PAGES for this benchmark.",
    )
    parser.add_argument(
        "--max-document-chunks",
        type=int,
        default=None,
        help="Override RAG_MAX_DOCUMENT_CHUNKS for this benchmark.",
    )
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--csv-out", type=Path, default=None)
    parser.add_argument("--markdown-out", type=Path, default=None)
    parser.add_argument(
        "--print-format",
        choices=["json", "markdown", "none"],
        default="json",
    )
    args = parser.parse_args(argv)

    report = run_benchmark(
        page_sizes=args.page_sizes,
        strategies=args.strategies,
        repeats=args.repeats,
        live_embeddings=args.live_embeddings,
        max_document_chars=args.max_document_chars,
        max_document_pages=args.max_document_pages,
        max_document_chunks=args.max_document_chunks,
    )
    if args.json_out is not None:
        export_json(report, args.json_out)
    if args.csv_out is not None:
        export_csv(report, args.csv_out)
    if args.markdown_out is not None:
        markdown = render_markdown(report)
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(markdown, encoding="utf-8")
    if args.print_format == "json":
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
    elif args.print_format == "markdown":
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
