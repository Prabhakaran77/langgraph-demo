"""Offline before/after benchmark for RAG latency, caching, and chunking.

Everything in this harness runs locally and deterministically. It uses the
``fake-hash-v1`` embedding probe, a synthetic manifest for FAISS refresh, and
scripted LLM doubles for the graph. The numbers measure harness behaviour,
prompt sizes, retrieval-quality proxies and cache effectiveness; they are not
live Gemini, LLM-provider, or pgvector benchmarks.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from langchain_community.vectorstores import FAISS  # noqa: E402
from langchain_core.documents import Document  # noqa: E402
from langchain_core.embeddings import Embeddings  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402
from langchain_core.runnables import RunnableConfig  # noqa: E402

from experiments.m13.retrieval import (  # noqa: E402
    BM25Retriever,
    DenseHashRetriever,
)
from experiments.rag.gold import evaluate_retriever, load_gold_set  # noqa: E402
from support_agent.graph import build_agent  # noqa: E402
from support_agent.rag.access import (  # noqa: E402
    DocumentAccess,
    RetrievalAccess,
    with_access,
)
from support_agent.rag.advanced import tokenize as rag_tokenize  # noqa: E402
from support_agent.rag.chunking import (  # noqa: E402
    ChunkingError,
    chunk_document,
)
from support_agent.rag.embeddings import (  # noqa: E402
    BudgetedEmbeddingProvider,
    FakeEmbeddingProvider,
)
from support_agent.rag.faiss_index import refresh_faiss_index  # noqa: E402
from support_agent.rag.loaders import load_document  # noqa: E402
from support_agent.rag.manifest import load_manifest  # noqa: E402
from support_agent.rag.models import (  # noqa: E402
    DocumentSpec,
    LoadedDocument,
    RetrievalHit,
    TextBlock,
)
from support_agent.rag.reranking import (  # noqa: E402
    CrossEncoderReranker,
    LexicalCrossEncoderReranker,
    LLMReranker,
    RerankingRetriever,
)
from support_agent.rag.retrieval import FaissRetriever  # noqa: E402
from support_agent.rag.tool import build_kb_tool  # noqa: E402

MANIFEST_PATH = PROJECT_ROOT / "corpus" / "manifest.yaml"
GOLD_PATH = PROJECT_ROOT / "experiments" / "rag" / "gold_set_v1.json"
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
ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="benchmark:employee",
    acl_tags=("employee",),
)


def _percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(
        len(ordered) - 1,
        max(0, round(fraction * (len(ordered) - 1))),
    )
    return round(ordered[index], 4)


def _latency_summary(values: Sequence[float]) -> Dict[str, float]:
    if not values:
        return {"runs": 0, "p50_ms": 0.0, "p95_ms": 0.0, "mean_ms": 0.0}
    return {
        "runs": len(values),
        "p50_ms": _percentile(values, 0.5),
        "p95_ms": _percentile(values, 0.95),
        "mean_ms": round(statistics.fmean(values), 4),
    }


class _CountingEmbeddings(Embeddings):
    """LangChain embeddings wrapper that counts provider-level work."""

    def __init__(self, dimensions: int = 128):
        self.provider = FakeEmbeddingProvider(dimensions=dimensions)
        self.model = "fake-hash-v1"
        self.dimensions = dimensions
        self.document_items = 0
        self.document_calls = 0
        self.query_calls = 0

    def reset(self) -> None:
        self.document_items = 0
        self.document_calls = 0
        self.query_calls = 0

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        self.document_calls += 1
        self.document_items += len(texts)
        return self.provider.embed_documents(texts)

    def embed_query(self, text: str) -> List[float]:
        self.query_calls += 1
        return self.provider.embed_query(text)


def _counting_provider(dimensions: int = 64) -> tuple[Any, _CountingEmbeddings]:
    embeddings = _CountingEmbeddings(dimensions=dimensions)
    return embeddings


def benchmark_embedding_cache(iterations: int = 20) -> Dict[str, Any]:
    raw = _CountingEmbeddings(dimensions=64)
    provider = BudgetedEmbeddingProvider(raw, max_tokens=1_000_000)
    query = "reset the VPN password from the identity portal"
    query_latencies: List[float] = []
    for _ in range(iterations):
        started = time.perf_counter()
        provider.embed_query(query)
        query_latencies.append((time.perf_counter() - started) * 1000)

    query_provider_calls = raw.query_calls
    query_tokens_used = int(getattr(provider, "tokens_used", 0) or 0)
    raw.reset()
    batch = ["restart the VPN client"] * 8 + ["reset my VPN password"] * 4
    batch_calls = 4
    batch_latencies: List[float] = []
    for _ in range(batch_calls):
        started = time.perf_counter()
        provider.embed_documents(batch)
        batch_latencies.append((time.perf_counter() - started) * 1000)

    return {
        "query_repeats": iterations,
        "query_provider_calls": query_provider_calls,
        "query_tokens_used": query_tokens_used,
        "document_provider_items": raw.document_items,
        "document_provider_calls": raw.document_calls,
        "repeated_batch_items": len(batch) * batch_calls,
        "tokens_used": int(getattr(provider, "tokens_used", 0) or 0),
        "cache_stats": {
            "hits": int(getattr(provider, "cache_hits", 0) or 0),
            "misses": int(getattr(provider, "cache_misses", 0) or 0),
        },
        "query_latency": _latency_summary(query_latencies),
        "batch_latency": _latency_summary(batch_latencies),
    }


def benchmark_faiss_query_embedding(iterations: int = 10) -> Dict[str, Any]:
    documents: List[Document] = []
    # Enough denied chunks that the retriever must widen its candidate window
    # more than once before it finds the authorized employee chunks. The old
    # text-query path re-embedded the query on every expansion.
    for index in range(40):
        documents.append(
            Document(
                page_content=(
                    "Install VPN client restricted admin gateway runbook "
                    f"entry {index}."
                ),
                metadata={
                    "metadata_schema_version": 1,
                    "tenant_id": "demo",
                    "acl_tags": ["admin"],
                    "document_id": f"doc-admin-{index}",
                    "chunk_id": f"chk-admin-{index}",
                    "source": "admin.md",
                    "title": "Admin",
                    "version": "1.0",
                    "page_label": "1",
                },
            )
        )
    for index in range(4):
        documents.append(
            Document(
                page_content=(
                    "Install the VPN client from the Company Portal and approve "
                    f"the MFA prompt. Employee entry {index}."
                ),
                metadata={
                    "metadata_schema_version": 1,
                    "tenant_id": "demo",
                    "acl_tags": ["employee"],
                    "document_id": f"doc-employee-{index}",
                    "chunk_id": f"chk-employee-{index}",
                    "source": "employee.md",
                    "title": "Employee VPN Guide",
                    "version": "1.0",
                    "page_label": "1",
                },
            )
        )

    embeddings = _CountingEmbeddings(dimensions=128)
    store = FAISS.from_documents(documents, embeddings)
    retriever = FaissRetriever(vectorstore=store)
    embeddings.reset()
    query_latencies: List[float] = []
    for _ in range(iterations):
        started = time.perf_counter()
        result = retriever.search("install VPN client", access=ACCESS, k=4)
        query_latencies.append((time.perf_counter() - started) * 1000)
    return {
        "runs": iterations,
        "query_embedding_calls": embeddings.query_calls,
        "query_embedding_calls_per_search": round(
            embeddings.query_calls / max(1, iterations), 3
        ),
        "result_chunk_ids": [hit.chunk_id for hit in result.hits],
        "candidate_count": result.candidate_count,
        "denied_count": result.denied_count,
        "latency": _latency_summary(query_latencies),
    }


def _synthetic_manifest(tmp: Path) -> tuple[Path, int]:
    """Write a synthetic markdown corpus large enough to exercise batching."""

    sections = []
    for index in range(36):
        paragraph = (
            f"Section {index} explains VPN client configuration step {index} "
            "with gateway, certificate, sign-in, and troubleshooting details. "
        ) * 3
        sections.append(f"## Section {index}\n\n{paragraph}")
    markdown = "# Synthetic Large VPN Manual\n\n" + "\n\n".join(sections)
    corpus_dir = tmp / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    source = corpus_dir / "large-vpn.md"
    source.write_text(markdown, encoding="utf-8")
    manifest = corpus_dir / "manifest.yaml"
    manifest.write_text(
        "version: synthetic-benchmark\n"
        "documents:\n"
        "  - id: doc-large-vpn\n"
        "    title: Synthetic Large VPN Manual\n"
        "    source: corpus/large-vpn.md\n"
        "    type: markdown\n"
        "    version: '1.0'\n"
        "    acl_tags: [employee]\n"
        "    synthetic: true\n",
        encoding="utf-8",
    )
    return manifest, len(markdown)


def benchmark_faiss_refresh_cache() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        manifest_path, corpus_chars = _synthetic_manifest(tmp)
        index_dir = tmp / "faiss_index"
        embeddings = _CountingEmbeddings(dimensions=64)
        first_started = time.perf_counter()
        first = refresh_faiss_index(
            manifest_path=manifest_path,
            index_dir=index_dir,
            embeddings=embeddings,
            batch_size=8,
        )
        first_ms = (time.perf_counter() - first_started) * 1000
        first_document_items = embeddings.document_items
        first_document_calls = embeddings.document_calls

        embeddings.reset()
        second_started = time.perf_counter()
        second = refresh_faiss_index(
            manifest_path=manifest_path,
            index_dir=index_dir,
            embeddings=embeddings,
            batch_size=8,
        )
        second_ms = (time.perf_counter() - second_started) * 1000
        return {
            "corpus_chars": corpus_chars,
            "chunk_count": int(first.get("chunk_count") or 0),
            "first_embedded_items": first_document_items,
            "first_embedding_calls": first_document_calls,
            "first_latency_ms": round(first_ms, 3),
            "second_embedded_items": embeddings.document_items,
            "second_embedding_calls": embeddings.document_calls,
            "second_latency_ms": round(second_ms, 3),
            "cache_file_exists": (index_dir / ".embedding_cache.json").exists()
            or (index_dir / "embedding_cache.json").exists(),
            "second_result_cache_hits": second.get("embedding_cache_hits"),
            "second_result_cache_misses": second.get("embedding_cache_misses"),
        }


def _load_corpus_document_blocks() -> List[tuple[DocumentSpec, LoadedDocument]]:
    manifest = load_manifest(MANIFEST_PATH)
    return [(spec, load_document(spec)) for spec in manifest.documents]


def _corpus_hits_for(
    strategy: str, loaded_documents: Sequence[tuple[DocumentSpec, LoadedDocument]]
) -> List[RetrievalHit]:
    hits: List[RetrievalHit] = []
    semantic_embedder = (
        FakeEmbeddingProvider(dimensions=64)
        if strategy in {"semantic", "semantic_embedding"}
        else None
    )
    for spec, loaded in loaded_documents:
        chunks = chunk_document(
            loaded, strategy=strategy, embedder=semantic_embedder
        )
        for chunk in chunks:
            hits.append(
                RetrievalHit(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    title=chunk.title,
                    version=chunk.version,
                    content=chunk.content,
                    document_access=DocumentAccess(
                        tenant_id=spec.tenant_id,
                        acl_tags=spec.acl_tags,
                    ),
                    page=chunk.page,
                    section=chunk.section,
                    score=None,
                    rank=0,
                    metadata=dict(chunk.metadata),
                    backend="corpus",
                )
            )
    return hits


def benchmark_chunking_and_retrieval() -> Dict[str, Any]:
    loaded_documents = _load_corpus_document_blocks()
    gold = load_gold_set(GOLD_PATH)
    strategies: Dict[str, Any] = {}

    for strategy in STRATEGIES:
        started = time.perf_counter()
        try:
            hits = _corpus_hits_for(strategy, loaded_documents)
        except ChunkingError as exc:
            strategies[strategy] = {
                "available": False,
                "reason": str(exc),
                "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            }
            continue
        chunk_ms = (time.perf_counter() - started) * 1000
        sizes = [len(hit.content) for hit in hits]
        bm25_started = time.perf_counter()
        bm25 = BM25Retriever(hits)
        bm25_ms = (time.perf_counter() - bm25_started) * 1000
        bm25_report = evaluate_retriever(bm25, gold, access=ACCESS)
        dense_started = time.perf_counter()
        dense = DenseHashRetriever(hits, dimensions=256)
        dense_build_ms = (time.perf_counter() - dense_started) * 1000
        dense_report = evaluate_retriever(dense, gold, access=ACCESS)

        def _metrics(report: Mapping[str, Any]) -> Dict[str, Any]:
            return {
                key: report.get(key)
                for key in (
                    "recall@1",
                    "recall@3",
                    "recall@5",
                    "recall@10",
                    "mrr",
                    "ndcg@5",
                    "context_precision",
                    "zero_hit_rate",
                    "leakage_cases",
                )
            }

        strategies[strategy] = {
            "available": True,
            "chunk_count": len(hits),
            "total_chars": sum(sizes),
            "avg_chars": round(statistics.fmean(sizes), 2) if sizes else 0.0,
            "max_chars": max(sizes) if sizes else 0,
            "total_tokens_estimate": sum(
                max(1, len(hit.content) // 4) for hit in hits
            ),
            "table_metadata_chunks": sum(
                1
                for hit in hits
                if hit.metadata.get("has_table")
                or hit.metadata.get("table_count")
            ),
            "heading_metadata_chunks": sum(
                1 for hit in hits if hit.metadata.get("heading")
            ),
            "chunk_latency_ms": round(chunk_ms, 3),
            "bm25_build_latency_ms": round(bm25_ms, 3),
            "dense_build_latency_ms": round(dense_build_ms, 3),
            "bm25": _metrics(bm25_report),
            "dense_hash_256": _metrics(dense_report),
        }

    return {
        "corpus_documents": len(loaded_documents),
        "strategies": strategies,
    }


def benchmark_large_document_chunking() -> Dict[str, Any]:
    sections = []
    for index in range(30):
        sections.append(
            f"# Section {index}\n\n"
            + (
                f"Paragraph {index} explains VPN gateway configuration, "
                "certificate validation, MFA sign-in, and troubleshooting. "
            )
            * 8
        )
    markdown = "\n\n".join(sections)
    spec = DocumentSpec(
        id="doc-synthetic-large",
        title="Synthetic Large Document",
        source="synthetic-large.md",
        source_type="markdown",
        version="1.0",
        tenant_id="demo",
        acl_tags=("employee",),
    )
    document = LoadedDocument(
        spec=spec,
        blocks=(TextBlock(text=markdown, section="Synthetic Large Document"),),
        checksum="0" * 64,
    )
    results: Dict[str, Any] = {"chars": len(markdown)}
    for strategy in STRATEGIES:
        started = time.perf_counter()
        try:
            chunks = chunk_document(
                document,
                strategy=strategy,
                embedder=(
                    FakeEmbeddingProvider(dimensions=64)
                    if strategy in {"semantic", "semantic_embedding"}
                    else None
                ),
            )
        except ChunkingError as exc:
            results[strategy] = {
                "available": False,
                "reason": str(exc),
                "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            }
            continue
        sizes = [len(chunk.content) for chunk in chunks]
        results[strategy] = {
            "available": True,
            "chunk_count": len(chunks),
            "avg_chars": round(statistics.fmean(sizes), 2) if sizes else 0.0,
            "max_chars": max(sizes) if sizes else 0,
            "latency_ms": round(
                (time.perf_counter() - started) * 1000, 3
            ),
        }
    return results


def benchmark_pdf_structure() -> Dict[str, Any]:
    manifest = load_manifest(MANIFEST_PATH)
    spec = manifest.document("doc-vpn-user-guide")
    assert spec is not None
    loaded = load_document(spec)
    headings = []
    table_flags = []
    for block in loaded.blocks:
        headings.append(list(getattr(block, "headings", ()) or ()))
        table_flags.append(
            bool(
                getattr(block, "has_table", False)
                or getattr(block, "table_count", 0)
            )
        )
    return {
        "page_count": len(loaded.blocks),
        "sections": sorted({block.section for block in loaded.blocks}),
        "pages_with_detected_headings": sum(1 for item in headings if item),
        "detected_headings": sum(len(item) for item in headings),
        "pages_with_tables": sum(1 for flag in table_flags if flag),
    }


class _CapturingStructuredLLM:
    def __init__(self, responses: Sequence[Any]):
        self.responses = list(responses)
        self.calls = 0
        self.schema: Any = None
        self.captured_messages: List[List[Any]] = []

    def with_structured_output(self, schema: Any, **kwargs: Any):
        self.schema = schema
        return self

    def invoke(self, messages: Sequence[Any], **kwargs: Any):
        self.calls += 1
        self.captured_messages.append(list(messages))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return self.schema(**item) if isinstance(item, dict) else item


class _ScriptedChatLLM:
    def __init__(self, responses: Sequence[Any]):
        self.responses = list(responses)
        self.calls = 0

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any):
        return self

    def invoke(self, messages: Sequence[Any], **kwargs: Any):
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, AIMessage):
            return item
        return AIMessage(content=str(item))


def _plan_response() -> Dict[str, Any]:
    return {
        "goal": "Explain VPN installation",
        "tasks": [
            {
                "step": 1,
                "description": "Search the VPN knowledge base.",
                "tool_hint": "search_vpn_knowledge_base",
            }
        ],
        "requires_tools": True,
        "notes": "",
    }


def _evaluation_response() -> Dict[str, Any]:
    return {
        "score": 92,
        "passed": True,
        "issues": [],
        "evaluation_reason": "Grounded in retrieved evidence.",
        "correction_suggestions": [],
        "feedback": "Good.",
        "failed_criteria": [],
        "strengths": ["Grounded"],
        "suggested_correction": "",
        "scoring_uncertainty": "",
        "factual_correctness": 92,
        "relevance": 92,
        "rag_grounding": 92,
        "tool_selection": 92,
        "instruction_compliance": 92,
        "response_completeness": 92,
        "needs_replan": False,
    }


def benchmark_graph_prompts() -> Dict[str, Any]:
    long_content = (
        "VPN installation procedure: download the client from the Company "
        "Portal, sign in with the corporate account, approve MFA, and restart "
        "the client after installation. "
    ) * 24
    hit = RetrievalHit(
        chunk_id="chk_benchmark",
        document_id="doc-benchmark",
        title="VPN Installation Guide",
        version="1.0",
        content=long_content,
        document_access=DocumentAccess(
            tenant_id="demo", acl_tags=("employee",)
        ),
        page=1,
        section="Install",
        score=0.9,
        rank=1,
        metadata={},
        backend="memory",
    )
    kb_tool = build_kb_tool(
        __import__(
            "support_agent.rag.retrieval", fromlist=["InMemoryRetriever"]
        ).InMemoryRetriever([hit])
    )
    planner = _CapturingStructuredLLM([_plan_response()])
    executor = _ScriptedChatLLM(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "search_vpn_knowledge_base",
                        "args": {"query": "install VPN"},
                        "id": "call_benchmark",
                        "type": "tool_call",
                    }
                ],
            ),
            "Install the client from the Company Portal and approve MFA.",
        ]
    )
    judge = _CapturingStructuredLLM([_evaluation_response()])
    graph = build_agent(
        executor,
        planner,
        judge,
        [kb_tool],
        persist_evaluations=False,
    )
    with tempfile.TemporaryDirectory() as directory:
        previous_db = os.environ.get("SUPPORT_DB_PATH")
        os.environ["SUPPORT_DB_PATH"] = str(Path(directory) / "bench.db")
        try:
            config = with_access(
                RunnableConfig(
                    configurable={"thread_id": "benchmark"},
                    metadata={"benchmark": "rag-optimization"},
                ),
                ACCESS,
            )
            result = graph.invoke(
                {
                    "messages": [
                        HumanMessage(
                            content="How do I install the VPN client?"
                        )
                    ]
                },
                config=config,
            )
        finally:
            if previous_db is None:
                os.environ.pop("SUPPORT_DB_PATH", None)
            else:
                os.environ["SUPPORT_DB_PATH"] = previous_db

    planner_messages = planner.captured_messages[0]
    judge_messages = judge.captured_messages[0]
    planner_context = getattr(planner_messages[-1], "content", "")
    judge_context = getattr(judge_messages[-1], "content", "")
    return {
        "planner_calls": planner.calls,
        "executor_calls": executor.calls,
        "judge_calls": judge.calls,
        "planner_prompt_chars": sum(
            len(str(getattr(message, "content", "")))
            for message in planner_messages
        ),
        "planner_context_chars": len(str(planner_context)),
        "judge_prompt_chars": sum(
            len(str(getattr(message, "content", "")))
            for message in judge_messages
        ),
        "judge_context_chars": len(str(judge_context)),
        "planner_estimated_tokens": math.ceil(
            sum(
                len(str(getattr(message, "content", "")))
                for message in planner_messages
            )
            / 4
        ),
        "judge_estimated_tokens": math.ceil(
            sum(
                len(str(getattr(message, "content", "")))
                for message in judge_messages
            )
            / 4
        ),
        "judge_content_occurrences": str(judge_context).count(
            "VPN installation procedure"
        ),
        "final_response": result.get("final_response"),
        "passed": bool((result.get("evaluation") or {}).get("passed")),
    }


def _parse_rerank_prompt(prompt: str) -> tuple[str, List[str]]:
    query = ""
    candidates: List[str] = []
    current: Any = None
    in_candidates = False
    for line in prompt.splitlines():
        if line.startswith("Query: "):
            query = line[len("Query: ") :]
        elif line == "Candidates:":
            in_candidates = True
        elif in_candidates and line.startswith("[") and "] " in line:
            if current is not None:
                candidates.append(current)
            current = line.split("] ", 1)[1]
        elif in_candidates and current is not None:
            current += "\n" + line
    if current is not None:
        candidates.append(current)
    return query, candidates


class _ScriptedLLMRerankerLLM:
    """Deterministic offline stand-in for an LLM reranker (not a live model)."""

    def __init__(self) -> None:
        self.calls = 0
        self.prompt_chars = 0
        self.prompts: List[str] = []

    def __call__(self, prompt: str) -> str:
        self.calls += 1
        self.prompt_chars += len(prompt)
        self.prompts.append(prompt)
        query, candidates = _parse_rerank_prompt(prompt)
        query_tokens = set(rag_tokenize(query))
        scored: List[tuple[float, int]] = []
        for index, text in enumerate(candidates, start=1):
            tokens = set(rag_tokenize(text))
            overlap = len(query_tokens & tokens) / max(1, len(query_tokens))
            score = round(min(1.0, 0.15 + 0.85 * overlap), 4)
            scored.append((score, index))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return json.dumps(
            {
                "ranking": [index for _score, index in scored],
                "scores": {
                    str(index): score for score, index in scored
                },
            }
        )


class _FailingRerankLLM:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, prompt: str) -> str:
        self.calls += 1
        raise RuntimeError("scripted LLM reranker failure")


class _DeterministicCrossEncoderScorer:
    """Deterministic batch scorer standing in for a neural cross-encoder."""

    def __init__(self) -> None:
        self.calls = 0
        self.passages_scored = 0

    def __call__(self, query: str, passages: Sequence[str]) -> List[float]:
        self.calls += 1
        self.passages_scored += len(passages)
        query_tokens = set(rag_tokenize(query))
        scores: List[float] = []
        for passage in passages:
            tokens = set(rag_tokenize(passage))
            overlap = len(query_tokens & tokens) / max(1, len(query_tokens))
            coverage = (
                len(query_tokens & tokens) / max(1, len(tokens))
                if tokens
                else 0.0
            )
            scores.append(
                round(min(1.0, 0.75 * overlap + 0.25 * coverage), 4)
            )
        return scores


class _TimedRetriever:
    """Collect per-query latency and rerank telemetry during evaluation."""

    def __init__(self, retriever: Any, label: str) -> None:
        self.retriever = retriever
        self.backend = label
        self.last_backend = label
        self.latencies: List[float] = []
        self.candidate_counts: List[int] = []
        self.hit_counts: List[int] = []
        self.rerank_runs = 0
        self.rerank_fallbacks = 0
        self.rerank_reordered = 0
        self.rerank_candidate_counts: List[int] = []
        self.rerank_output_counts: List[int] = []
        self.rerank_latencies: List[float] = []
        self.prompt_chars: List[int] = []

    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> Any:
        started = time.perf_counter()
        result = self.retriever.search(query, access=access, k=k)
        self.latencies.append((time.perf_counter() - started) * 1000)
        self.candidate_counts.append(int(result.candidate_count))
        self.hit_counts.append(len(result.hits))
        rerank = getattr(result, "rerank", None)
        if isinstance(rerank, Mapping):
            self.rerank_runs += 1
            if rerank.get("fallback_used"):
                self.rerank_fallbacks += 1
            if rerank.get("reordered"):
                self.rerank_reordered += 1
            self.rerank_candidate_counts.append(
                int(rerank.get("candidate_count") or 0)
            )
            self.rerank_output_counts.append(
                int(rerank.get("output_count") or 0)
            )
            self.rerank_latencies.append(float(rerank.get("latency_ms") or 0.0))
            if rerank.get("prompt_chars"):
                self.prompt_chars.append(int(rerank["prompt_chars"]))
        self.last_backend = self.backend
        return result


def benchmark_reranking() -> Dict[str, Any]:
    """Compare no rerank, lexical, cross-encoder, and LLM reranking offline."""

    loaded_documents = _load_corpus_document_blocks()
    hits = _corpus_hits_for("recursive", loaded_documents)
    gold = load_gold_set(GOLD_PATH)
    retrieval_top_k = 20
    rerank_top_n = 10

    def _quality(report: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            key: report.get(key)
            for key in (
                "recall@1",
                "recall@3",
                "recall@5",
                "recall@10",
                "mrr",
                "ndcg@5",
                "context_precision",
                "zero_hit_rate",
                "leakage_cases",
            )
        }

    def _counts(values: Sequence[float]) -> Dict[str, Any]:
        return {
            "mean": round(statistics.fmean(values), 2) if values else 0.0,
            "max": max(values) if values else 0,
        }

    def _measure(
        retriever: Any,
        label: str,
        rerank_meta: Mapping[str, Any] | None = None,
    ) -> Dict[str, Any]:
        timed = _TimedRetriever(retriever, label)
        report = evaluate_retriever(timed, gold, access=ACCESS)
        rerank = None
        if rerank_meta is not None:
            rerank = dict(rerank_meta)
            rerank.update(
                {
                    "rerank_runs": timed.rerank_runs,
                    "reordered_queries": timed.rerank_reordered,
                    "fallback_count": timed.rerank_fallbacks,
                }
            )
            if timed.prompt_chars:
                rerank["prompt_chars_mean"] = round(
                    statistics.fmean(timed.prompt_chars), 2
                )
        return {
            "quality": _quality(report),
            "latency": _latency_summary(timed.latencies),
            "rerank_latency": (
                _latency_summary(timed.rerank_latencies)
                if timed.rerank_latencies
                else None
            ),
            "backend_candidate_count": _counts(timed.candidate_counts),
            "rerank_candidate_count": (
                _counts(timed.rerank_candidate_counts)
                if timed.rerank_candidate_counts
                else None
            ),
            "hits_per_query": (
                round(statistics.fmean(timed.hit_counts), 2)
                if timed.hit_counts
                else 0.0
            ),
            "rerank": rerank,
        }

    bases: Dict[str, Any] = {}
    factories = {
        "bm25": lambda: BM25Retriever(hits),
        "dense_hash": lambda: DenseHashRetriever(hits, dimensions=256),
    }
    for base_name, base_factory in factories.items():
        variants: Dict[str, Any] = {}

        variants["no_rerank"] = _measure(
            base_factory(), f"{base_name}:no_rerank"
        )

        lexical = RerankingRetriever(
            base_factory(),
            LexicalCrossEncoderReranker(name="lexical"),
            retrieval_top_k=retrieval_top_k,
            rerank_top_n=rerank_top_n,
            strategy="lexical",
        )
        variants["lexical"] = _measure(
            lexical,
            f"{base_name}:lexical",
            {"reranker": "lexical"},
        )

        cross_scorer = _DeterministicCrossEncoderScorer()
        cross = RerankingRetriever(
            base_factory(),
            CrossEncoderReranker(cross_scorer, name="cross_encoder"),
            retrieval_top_k=retrieval_top_k,
            rerank_top_n=rerank_top_n,
            strategy="cross_encoder",
        )
        variants["cross_encoder_scripted"] = _measure(
            cross,
            f"{base_name}:cross_encoder_scripted",
            {"reranker": "cross_encoder_scripted"},
        )
        variants["cross_encoder_scripted"]["rerank"].update(
            {
                "scorer_calls": cross_scorer.calls,
                "passages_scored": cross_scorer.passages_scored,
            }
        )

        llm_double = _ScriptedLLMRerankerLLM()
        llm = RerankingRetriever(
            base_factory(),
            LLMReranker(llm_double, name="llm"),
            retrieval_top_k=retrieval_top_k,
            rerank_top_n=rerank_top_n,
            strategy="llm",
        )
        variants["llm_scripted"] = _measure(
            llm,
            f"{base_name}:llm_scripted",
            {"reranker": "llm_scripted"},
        )
        variants["llm_scripted"]["rerank"].update(
            {
                "llm_calls": llm_double.calls,
                "prompt_chars_total": llm_double.prompt_chars,
            }
        )

        failing_double = _FailingRerankLLM()
        failing = RerankingRetriever(
            base_factory(),
            LLMReranker(failing_double, name="llm"),
            retrieval_top_k=retrieval_top_k,
            rerank_top_n=rerank_top_n,
            strategy="llm",
        )
        variants["llm_failing_fallback"] = _measure(
            failing,
            f"{base_name}:llm_failing_fallback",
            {"reranker": "llm_failing_fallback"},
        )
        variants["llm_failing_fallback"]["rerank"]["llm_calls"] = (
            failing_double.calls
        )
        bases[base_name] = variants

    return {
        "corpus_chunks": len(hits),
        "gold_cases": len(gold.get("cases") or []),
        "retrieval_top_k": retrieval_top_k,
        "rerank_top_n": rerank_top_n,
        "evidence_level": "offline-deterministic",
        "note": (
            "First-stage retrieval is deterministic BM25 or FakeEmbedding "
            "dense-hash. cross_encoder_scripted uses a deterministic batch "
            "scorer double and llm_scripted uses a scripted deterministic LLM "
            "double; these are not live neural cross-encoder or live LLM "
            "quality measurements."
        ),
        "bases": bases,
    }


def run() -> Dict[str, Any]:
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": "offline-deterministic",
        "live_evidence": False,
        "note": (
            "Uses fake-hash embeddings, scripted LLM doubles, and a synthetic "
            "manifest. Not live Gemini, LLM-provider, or pgvector evidence."
        ),
        "embedding_cache": benchmark_embedding_cache(),
        "faiss_query_embedding": benchmark_faiss_query_embedding(),
        "faiss_refresh_cache": benchmark_faiss_refresh_cache(),
        "chunking_and_retrieval": benchmark_chunking_and_retrieval(),
        "large_document_chunking": benchmark_large_document_chunking(),
        "pdf_structure": benchmark_pdf_structure(),
        "graph_prompts": benchmark_graph_prompts(),
        "reranking": benchmark_reranking(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the offline RAG optimization benchmark."
    )
    parser.add_argument("--label", default="run")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = {"label": args.label, **run()}
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
