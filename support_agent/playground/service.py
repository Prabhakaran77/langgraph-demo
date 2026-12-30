"""Playground service: labs, experiments, runs, comparison, dashboard."""

from __future__ import annotations

import copy
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..db import PROJECT_ROOT, get_db_path
from ..rag.access import RetrievalAccess, ensure_retrieval_access
from ..rag.reranking import strategy_availability
from . import common
from .common import (
    PROGRESS_STEPS,
    as_str,
    elapsed_ms,
    now_iso,
    round4,
)
from .document_store import (
    DocumentService,
    DocumentStore,
    SessionDocumentRegistry,
    purge_persisted_document_storage,
)
from .errors import (
    PlaygroundConflictError,
    PlaygroundError,
    PlaygroundNotFoundError,
    PlaygroundUnavailableError,
    PlaygroundValidationError,
)
from .labs import LAB_ORDER, get_lab_module
from .labs.rag_engineering import RetrievalSessionStore
from .labs.rag_engineering import rerank_candidates as run_rerank_candidates
from .labs.rag_engineering import retrieve_candidates as run_retrieve_candidates
from .store import RUN_STATUSES, PlaygroundStore

JOB_KIND = "playground.execute"
MODULE_NAV_ORDER = (
    "rag",
    "rag-engineering",
    "query-transformation",
    "rag-evaluation",
    "dashboard",
    "llm-internals",
    "agent-engineering",
    "evaluation-optimization",
    "memory-knowledge",
    "infrastructure-performance",
    "workflow",
    "tools",
    "llm",
    "memory",
    "security",
    "evaluation",
    "tracing",
    "infrastructure",
    "analytics",
)
MAX_COMPARE_ITEMS = 4
MIN_COMPARE_ITEMS = 2


def _clean_tags(tags: Any) -> List[str]:
    if tags is None:
        return []
    if not isinstance(tags, (list, tuple)):
        raise PlaygroundValidationError("tags must be a list of strings.")
    cleaned: List[str] = []
    for raw in tags:
        if not isinstance(raw, str):
            raise PlaygroundValidationError("each tag must be a string.")
        value = raw.strip()
        if not value:
            continue
        if len(value) > 32:
            raise PlaygroundValidationError("each tag must be at most 32 characters.")
        if value not in cleaned:
            cleaned.append(value)
    if len(cleaned) > 12:
        raise PlaygroundValidationError("at most 12 tags are allowed.")
    return cleaned


def _clean_limit(limit: Any, *, default: int = 50, maximum: int = 200) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        value = default
    return max(1, min(maximum, value))


def _clean_optional_name(value: Any, *, default: str = "") -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise PlaygroundValidationError("name must be a string.")
    cleaned = value.strip()
    if not cleaned:
        return default
    if len(cleaned) > 120:
        raise PlaygroundValidationError("name must be at most 120 characters.")
    return cleaned


def _safe_error_detail(exc: BaseException) -> str:
    if isinstance(exc, PlaygroundError):
        return str(getattr(exc, "detail", "") or "Playground request failed.")[:1000]
    return f"Lab execution failed ({type(exc).__name__})."[:1000]


def _read_json(path: Path) -> Tuple[Optional[Mapping[str, Any]], str]:
    if not path.exists():
        return None, "Benchmark report file is missing."
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"Benchmark report could not be read ({type(exc).__name__})."
    if not isinstance(payload, Mapping):
        return None, "Benchmark report JSON is not an object."
    return payload, ""


def _benchmark_summary_main(root: Path) -> Dict[str, Any]:
    rel = "reports/rag/rag_performance_benchmark.json"
    data, error = _read_json(root / rel)
    if data is None:
        return {
            "id": "rag-performance-benchmark",
            "title": "RAG Performance Benchmark",
            "kind": "benchmark",
            "path": rel,
            "available": False,
            "reason": error,
        }
    retrieval = data.get("retrieval") if isinstance(data.get("retrieval"), Mapping) else {}
    dataset = (
        retrieval.get("dataset")
        if isinstance(retrieval.get("dataset"), Mapping)
        else {}
    )
    results: Dict[str, Any] = {}
    raw_results = retrieval.get("results") if isinstance(retrieval.get("results"), Mapping) else {}
    for strategy, row in raw_results.items():
        if not isinstance(row, Mapping):
            continue
        retrievers: Dict[str, Any] = {}
        raw_retrievers = row.get("retrievers") if isinstance(row.get("retrievers"), Mapping) else {}
        for name, metrics in raw_retrievers.items():
            if not isinstance(metrics, Mapping):
                continue
            retrievers[str(name)] = {
                "recall_at_5": metrics.get("recall@5"),
                "mrr": metrics.get("mrr"),
                "ndcg_at_5": metrics.get("ndcg@5"),
                "latency_p95_ms": metrics.get("latency_p95_ms"),
                "latency_mean_ms": metrics.get("latency_mean_ms"),
                "leakage_cases": metrics.get("leakage_cases"),
                "cases": metrics.get("cases"),
            }
        results[str(strategy)] = {
            "available": bool(row.get("available")),
            "chunk_count": int(row.get("chunk_count") or 0),
            "retrievers": retrievers,
        }
    chunking = data.get("chunking") if isinstance(data.get("chunking"), Mapping) else {}
    chunk_results: Dict[str, Any] = {}
    raw_chunks = chunking.get("results") if isinstance(chunking.get("results"), Mapping) else {}
    for pages, page_row in raw_chunks.items():
        if not isinstance(page_row, Mapping):
            continue
        strategies: Dict[str, Any] = {}
        for strategy, chunk_row in page_row.items():
            if not isinstance(chunk_row, Mapping):
                continue
            memory = chunk_row.get("memory") if isinstance(chunk_row.get("memory"), Mapping) else {}
            strategies[str(strategy)] = {
                "available": bool(chunk_row.get("available")),
                "chunk_count": int(chunk_row.get("chunk_count") or 0),
                "avg_chunk_chars": chunk_row.get("avg_chunk_chars"),
                "duration_ms": chunk_row.get("duration_ms"),
                "tracemalloc_peak_bytes": memory.get("tracemalloc_peak_bytes"),
            }
        chunk_results[str(pages)] = strategies
    embedding_cache = (
        data.get("embedding_cache")
        if isinstance(data.get("embedding_cache"), Mapping)
        else {}
    )

    def _cache_row(value: Any) -> Dict[str, Any]:
        if not isinstance(value, Mapping):
            return {}
        keys = (
            "duration_ms",
            "cache_hits",
            "cache_misses",
            "tokens_used",
            "api_calls",
            "provider_api_calls",
        )
        return {key: value.get(key) for key in keys if key in value}

    embedding = (
        data.get("embedding_evidence")
        if isinstance(data.get("embedding_evidence"), Mapping)
        else (
            embedding_cache.get("embedding")
            if isinstance(embedding_cache.get("embedding"), Mapping)
            else {}
        )
    )
    indexing = data.get("indexing") if isinstance(data.get("indexing"), Mapping) else {}

    def _index_row(value: Any) -> Dict[str, Any]:
        if not isinstance(value, Mapping):
            return {}
        keys = (
            "duration_ms",
            "chunk_count",
            "vector_count",
            "api_calls",
            "embedding_cache_hits",
            "embedding_cache_misses",
        )
        return {key: value.get(key) for key in keys if key in value}

    return {
        "id": "rag-performance-benchmark",
        "title": "RAG Performance Benchmark",
        "kind": "benchmark",
        "path": rel,
        "available": True,
        "benchmark_version": str(data.get("benchmark_version") or ""),
        "generated_at": str(data.get("generated_at") or ""),
        "environment": str(data.get("environment") or ""),
        "live_evidence": bool(data.get("live_evidence", False)),
        "not_quality_evidence": bool(data.get("not_quality_evidence", False)),
        "note": str(data.get("note") or "")[:600],
        "evidence": {
            "label": str(embedding.get("label") or ""),
            "provider": str(embedding.get("provider") or ""),
            "model": str(embedding.get("model") or ""),
            "evidence_level": str(embedding.get("evidence_level") or ""),
            "is_fake": bool(embedding.get("is_fake")),
        },
        "retrieval": {
            "dataset": {
                "version": str(dataset.get("version") or ""),
                "dataset_id": str(dataset.get("dataset_id") or ""),
                "status": str(dataset.get("status") or ""),
                "labels_reviewed": bool(dataset.get("labels_reviewed", False)),
                "case_count": int(dataset.get("case_count") or 0),
                "note": str(dataset.get("note") or "")[:400],
            },
            "k": retrieval.get("k"),
            "retrievers": list(retrieval.get("retrievers") or []),
            "results": results,
        },
        "chunking": {
            "strategies": list(chunking.get("strategies") or []),
            "page_sizes": list(chunking.get("page_sizes") or []),
            "results": chunk_results,
        },
        "embedding_cache": {
            "text_count": embedding_cache.get("text_count"),
            "unique_text_count": embedding_cache.get("unique_text_count"),
            "vectors_equal": embedding_cache.get("vectors_equal"),
            "cold": _cache_row(embedding_cache.get("cold")),
            "warm": _cache_row(embedding_cache.get("warm")),
        },
        "indexing": {
            "active_document_count": len(
                list(indexing.get("active_document_ids") or [])
            ),
            "chunk_count": indexing.get("chunk_count"),
            "document_count": indexing.get("document_count"),
            "strategy": indexing.get("strategy"),
            "initial": _index_row(indexing.get("initial")),
            "repeated": _index_row(indexing.get("repeated")),
        },
        "limitations": [
            str(item)[:260] for item in (data.get("limitations") or [])
        ][:6],
        "source_label": "Existing offline deterministic report artifact",
    }


def _benchmark_summary_optimization(root: Path, filename: str) -> Dict[str, Any]:
    rel = f"reports/rag/{filename}"
    data, error = _read_json(root / rel)
    stem = filename.replace(".json", "")
    if data is None:
        return {
            "id": f"rag-optimization-{stem}",
            "title": f"RAG Optimization ({stem})",
            "kind": "optimization",
            "path": rel,
            "available": False,
            "reason": error,
        }
    section = (
        data.get("chunking_and_retrieval")
        if isinstance(data.get("chunking_and_retrieval"), Mapping)
        else {}
    )
    strategies: Dict[str, Any] = {}
    raw_strategies = section.get("strategies") if isinstance(section.get("strategies"), Mapping) else {}
    for name, row in raw_strategies.items():
        if not isinstance(row, Mapping):
            continue
        compact: Dict[str, Any] = {
            "chunk_count": row.get("chunk_count"),
            "chunk_latency_ms": row.get("chunk_latency_ms"),
            "heading_metadata_chunks": row.get("heading_metadata_chunks"),
            "table_metadata_chunks": row.get("table_metadata_chunks"),
        }
        for retriever in ("bm25", "dense_hash_256"):
            metrics = row.get(retriever)
            if isinstance(metrics, Mapping):
                compact[retriever] = {
                    "recall_at_5": metrics.get("recall@5"),
                    "mrr": metrics.get("mrr"),
                    "ndcg_at_5": metrics.get("ndcg@5"),
                    "leakage_cases": metrics.get("leakage_cases"),
                }
        strategies[str(name)] = compact
    reranking = data.get("reranking") if isinstance(data.get("reranking"), Mapping) else {}
    return {
        "id": f"rag-optimization-{str(data.get('label') or stem)}",
        "title": f"RAG Optimization ({str(data.get('label') or stem)})",
        "kind": "optimization",
        "path": rel,
        "available": True,
        "label": str(data.get("label") or ""),
        "generated_at": str(data.get("generated_at") or ""),
        "environment": str(data.get("environment") or ""),
        "live_evidence": bool(data.get("live_evidence", False)),
        "not_quality_evidence": bool(data.get("not_quality_evidence", False)),
        "note": str(data.get("note") or "")[:500],
        "corpus_documents": section.get("corpus_documents"),
        "strategies": strategies,
        "reranking_bases": sorted(reranking.get("bases", {}).keys())
        if isinstance(reranking.get("bases"), Mapping)
        else [],
        "source_label": "Existing offline deterministic report artifact",
    }


def _benchmark_summary_playground(root: Path) -> Dict[str, Any]:
    rel = "reports/playground/playground_local_baseline.json"
    title = "AI Engineering Playground Local Baseline"
    data, error = _read_json(root / rel)
    if data is None:
        return {
            "id": "playground-local-baseline",
            "title": title,
            "kind": "playground-baseline",
            "path": rel,
            "available": False,
            "reason": error,
        }
    labs: List[Dict[str, Any]] = []
    raw_labs = data.get("labs") if isinstance(data.get("labs"), list) else []
    for raw in raw_labs:
        if not isinstance(raw, Mapping):
            continue
        primary = (
            raw.get("primary_metric")
            if isinstance(raw.get("primary_metric"), Mapping)
            else {}
        )
        evaluation = (
            raw.get("evaluation")
            if isinstance(raw.get("evaluation"), Mapping)
            else {}
        )
        labs.append(
            {
                "lab_id": str(raw.get("lab_id") or ""),
                "label": str(raw.get("label") or raw.get("lab_id") or ""),
                "primary_metric": {
                    "key": str(primary.get("key") or ""),
                    "label": str(primary.get("label") or ""),
                    "value": primary.get("value"),
                    "unit": str(primary.get("unit") or ""),
                    "evidence": str(primary.get("evidence") or ""),
                },
                "evaluation": {
                    "score": evaluation.get("score"),
                    "passed": bool(evaluation.get("passed")),
                    "summary": str(evaluation.get("summary") or "")[:300],
                },
                "evidence_kinds": [
                    str(item)
                    for item in (raw.get("evidence_kinds") or [])
                    if isinstance(item, str)
                ][:3],
                "duration_ms": raw.get("duration_ms"),
                "warnings": [
                    str(item)[:240] for item in (raw.get("warnings") or [])
                ][:4],
            }
        )
    details = (
        data.get("environment_details")
        if isinstance(data.get("environment_details"), Mapping)
        else {}
    )
    environment_details = {
        key: details.get(key)
        for key in (
            "python_version",
            "platform",
            "machine",
            "cpu_count",
            "tokenizer",
            "tokenizer_actual",
            "offline",
            "live_provider_calls",
        )
        if key in details
    }
    return {
        "id": "playground-local-baseline",
        "title": title,
        "kind": "playground-baseline",
        "path": rel,
        "available": True,
        "benchmark_version": str(data.get("benchmark_version") or ""),
        "generated_at": str(data.get("generated_at") or ""),
        "environment": str(data.get("environment") or ""),
        "environment_details": environment_details,
        "live_evidence": bool(data.get("live_evidence", False)),
        "not_quality_evidence": bool(data.get("not_quality_evidence", False)),
        "note": str(data.get("note") or "")[:600],
        "labs": labs,
        "limitations": [
            str(item)[:260] for item in (data.get("limitations") or [])
        ][:8],
        "source_label": "Committed local Playground baseline (offline)",
    }


def benchmark_reports(root: Path) -> List[Dict[str, Any]]:
    return [
        _benchmark_summary_main(root),
        _benchmark_summary_optimization(root, "rag_optimization_baseline.json"),
        _benchmark_summary_optimization(root, "rag_optimization_after.json"),
        _benchmark_summary_playground(root),
    ]


class PlaygroundService:
    """Composes labs, access-scoped persistence, jobs, and dashboard data."""

    def __init__(
        self,
        *,
        runtime: Any = None,
        platform: Any = None,
        store: Optional[PlaygroundStore] = None,
        project_root: Path = PROJECT_ROOT,
        db_path: Optional[Path | str] = None,
    ) -> None:
        self.runtime = runtime
        self.platform = platform if platform is not None else getattr(runtime, "platform", None)
        self.jobs = getattr(self.platform, "jobs", None) if self.platform is not None else None
        self.project_root = Path(project_root)
        resolved_db: Any = db_path
        if resolved_db is None and self.jobs is not None:
            resolved_db = getattr(self.jobs, "db_path", None)
        if resolved_db is None and self.platform is not None:
            memory = getattr(self.platform, "memory", None)
            resolved_db = getattr(memory, "db_path", None)
        if resolved_db is None:
            resolved_db = get_db_path()
        self.store = store or PlaygroundStore(resolved_db)
        document_db = getattr(self.store, "db_path", None) or resolved_db
        purge_persisted_document_storage(document_db)
        self._document_registry = SessionDocumentRegistry()
        self.documents = DocumentService(DocumentStore())
        self.documents.run_store = self.store
        self.retrieval_sessions = RetrievalSessionStore()
        if self.jobs is not None:
            self.register_jobs()



    def _documents_for(
        self,
        access: RetrievalAccess,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> DocumentService:
        return self._document_registry.for_scope(
            access, session_id=session_id, module_id=module_id
        )

    def clear_session_documents(
        self, access: RetrievalAccess, *, session_id: str = ""
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        removed = self._document_registry.clear_session(
            access, session_id=session_id
        )
        return {
            "cleared": True,
            "documents_removed": int(removed),
            "scope": "session_access",
        }

    def clear_module_documents(
        self,
        access: RetrievalAccess,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        removed = self._document_registry.clear_module(
            access, session_id=session_id, module_id=module_id
        )
        return {
            "cleared": True,
            "module_id": module_id,
            "documents_removed": int(removed),
        }

    def shutdown(self) -> None:
        self._document_registry.clear_all()

    # -- two-action reranking demo ----------------------------------------
    def rerank_strategy_availability(self) -> Dict[str, Any]:
        return strategy_availability(self.platform)

    def retrieve_rerank_candidates(
        self,
        access: RetrievalAccess,
        *,
        config: Optional[Mapping[str, Any]] = None,
        session_id: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        if config is not None and not isinstance(config, Mapping):
            raise PlaygroundValidationError("config must be an object.")
        scoped_documents = self._documents_for(
            access, session_id=session_id, module_id="rag-engineering"
        )
        payload, hits = run_retrieve_candidates(
            config or {}, access=access, documents=scoped_documents
        )
        token = self.retrieval_sessions.save(
            access, payload, hits, session_id=session_id
        )
        payload["retrieval_id"] = token
        return {"available": True, "action": "retrieve", "retrieval": payload}

    def rerank_retrieved_candidates(
        self,
        access: RetrievalAccess,
        *,
        retrieval_id: str,
        rerank_strategy: Any = "lexical",
        session_id: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        session = self.retrieval_sessions.get(
            access, retrieval_id, session_id=session_id
        )
        payload = run_rerank_candidates(
            session,
            rerank_strategy=rerank_strategy,
            access=access,
            platform=self.platform,
        )
        return {"available": True, "action": "rerank", "rerank": payload}

    def delete_retrieval_session(
        self, access: RetrievalAccess, retrieval_id: str, *, session_id: str = ""
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        deleted = self.retrieval_sessions.delete(
            access, retrieval_id, session_id=session_id
        )
        return {"deleted": bool(deleted), "retrieval_id": str(retrieval_id)}

    # -- documents and datasets ------------------------------------------
    def list_documents(
        self,
        access: RetrievalAccess,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).list_documents(access)

    def get_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        include_chunks: bool = True,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).get_document(access, document_id, include_chunks=include_chunks)

    def upload_document(
        self,
        access: RetrievalAccess,
        *,
        filename: Any,
        content: Optional[str] = None,
        content_base64: Optional[str] = None,
        chunk_strategy: str = "recursive",
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        process_embeddings: bool = True,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        document = self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).upload_document(
            access,
            filename=filename,
            content=content,
            content_base64=content_base64,
            chunk_strategy=chunk_strategy,
            chunk_size=int(chunk_size) if chunk_size is not None else 800,
            chunk_overlap=int(chunk_overlap)
            if chunk_overlap is not None
            else 120,
            process_embeddings=process_embeddings,
        )
        return {"document": document}

    def upload_documents_batch(
        self,
        access: RetrievalAccess,
        documents: Sequence[Mapping[str, Any]],
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).upload_batch(access, documents)

    def delete_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).delete_document(access, document_id)

    def reprocess_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        chunk_strategy: Optional[str] = None,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        process_embeddings: bool = True,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).reprocess_document(
            access,
            document_id,
            chunk_strategy=chunk_strategy,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            process_embeddings=process_embeddings,
        )

    def query_document(
        self,
        access: RetrievalAccess,
        document_id: str,
        *,
        query: str,
        strategy: str = "hybrid",
        top_k: int = 5,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        from .documents import (
            normalize_retrieval_strategy,
            retrieve_chunks,
            serialize_chunk,
        )

        access = ensure_retrieval_access(access)
        scoped_documents = self._documents_for(
            access, session_id=session_id, module_id=module_id
        )
        document = scoped_documents.store.get_document(
            access, document_id, include_chunks=False
        )
        if document is None:
            raise PlaygroundNotFoundError("Document not found.")
        if not str(query or "").strip():
            raise PlaygroundValidationError("query is required.")
        normalized = normalize_retrieval_strategy(strategy)
        chunks = scoped_documents.store.chunks_for_documents(
            access, [document_id]
        )
        for chunk in chunks:
            chunk["document_title"] = document["title"] or document["filename"]
        hits = retrieve_chunks(
            chunks, query, strategy=normalized, top_k=top_k
        )
        return {
            "document_id": document_id,
            "query": query,
            "strategy": normalized,
            "top_k": top_k,
            "hits": [serialize_chunk(hit) for hit in hits],
            "hit_count": len(hits),
        }

    def list_datasets(
        self,
        access: RetrievalAccess,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).list_datasets(access)

    def get_dataset(
        self,
        access: RetrievalAccess,
        dataset_id: str,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).get_dataset(access, dataset_id)

    def create_dataset(
        self,
        access: RetrievalAccess,
        *,
        name: Any,
        description: str = "",
        kind: str = "qa",
        items: Any = None,
        document_ids: Optional[Sequence[str]] = None,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).create_dataset(
            access,
            name=name,
            description=description,
            kind=kind,
            items=items,
            document_ids=list(document_ids or []),
        )

    def attach_dataset_documents(
        self,
        access: RetrievalAccess,
        dataset_id: str,
        document_ids: Sequence[str],
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).attach_documents(access, dataset_id, document_ids)

    def delete_dataset(
        self,
        access: RetrievalAccess,
        dataset_id: str,
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        return self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).delete_dataset(access, dataset_id)

    # -- metadata ----------------------------------------------------------
    def _meta(self, lab_id: str) -> Dict[str, Any]:
        module = get_lab_module(lab_id)
        if module is None:
            raise PlaygroundNotFoundError("Playground lab not found.")
        meta = copy.deepcopy(dict(module.LAB_META))
        meta["available"] = True
        meta["supports_async"] = self.jobs is not None
        return meta

    def list_labs(self) -> Dict[str, Any]:
        labs = [self._meta(lab_id) for lab_id in LAB_ORDER]
        return {
            "labs": labs,
            "count": len(labs),
            "async_jobs_available": self.jobs is not None,
        }


    def list_modules(self) -> Dict[str, Any]:
        """Return the 17 NEXUS Studio navigation entries in fixed sidebar order."""

        entries: Dict[str, Dict[str, Any]] = {
            "dashboard": {
                "id": "dashboard",
                "label": "AI Engineering Dashboard",
                "description": "Experiments, runs, progress, and benchmarks",
                "icon": "grid",
                "category": "dashboard",
                "executable": False,
                "endpoint": "/api/playground/dashboard",
            }
        }
        for lab_id in LAB_ORDER:
            meta = self._meta(lab_id)
            entries[lab_id] = {
                "id": lab_id,
                "label": meta.get("label", lab_id),
                "description": meta.get("tagline", ""),
                "tagline": meta.get("tagline", ""),
                "icon": meta.get("icon", ""),
                "category": meta.get("category", "core"),
                "executable": True,
                "endpoint": f"/api/playground/labs/{lab_id}/execute",
            }
        entries["rag"].update(
            {
                "label": "RAG Studio",
                "description": "Upload, chunk, embed, retrieve",
                "endpoint": "/api/studio/rag",
                "category": "studio_tool",
                "executable": True,
            }
        )
        modules = [entries[module_id] for module_id in MODULE_NAV_ORDER]
        return {"modules": modules, "count": len(modules)}

    def lab_detail(self, access: RetrievalAccess, lab_id: str) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        meta = self._meta(lab_id)
        runs = self._list_runs_internal(access, lab_id=lab_id, limit=10)
        experiments = self.store.list_experiments(access, lab_id=lab_id, limit=20)
        progress = self.get_progress(access)["labs"].get(lab_id, {})
        return {
            "lab": meta,
            "recent_runs": runs,
            "experiments": experiments,
            "progress": progress,
        }

    # -- jobs --------------------------------------------------------------
    def register_jobs(self) -> bool:
        if self.jobs is None:
            return False
        self.jobs.register(JOB_KIND, self._run_job, replace=True)
        return True

    def _run_lab(
        self,
        lab_id: str,
        config: Mapping[str, Any],
        access: RetrievalAccess,
        *,
        session_id: str = "",
    ) -> Dict[str, Any]:
        module = get_lab_module(lab_id)
        if module is None:
            raise PlaygroundNotFoundError("Playground lab not found.")
        documents = self._documents_for(
            access, session_id=session_id, module_id=lab_id
        )
        result = module.run(
            config,
            access=access,
            platform=self.platform,
            project_root=self.project_root,
            documents=documents,
        )
        if not isinstance(result, dict):
            raise PlaygroundUnavailableError("Lab returned an invalid result payload.")
        return result

    def _run_job(self, payload: Mapping[str, Any], context: Any) -> Dict[str, Any]:
        run_id = str(payload.get("run_id") or "")
        access = context.access
        run = self.store.get_run(access, run_id, include_result=False)
        if run is None:
            raise PlaygroundNotFoundError("Playground run not found for job.")
        try:
            context.check()
            context.progress("running playground lab")
            self.store.mark_run_running(run_id)
            started = time.perf_counter()
            result = self._run_lab(
                run["lab_id"],
                run["config"],
                access,
                session_id=str(payload.get("session_id") or ""),
            )
            context.check()
            duration = float(result.get("duration_ms") or elapsed_ms(started))
            self.store.complete_run(run_id, result=result, duration_ms=duration)
            context.progress("playground lab complete")
            return {
                "run_id": run_id,
                "lab_id": run["lab_id"],
                "status": "succeeded",
                "summary": str(result.get("summary") or ""),
            }
        except Exception as exc:
            self.store.fail_run(
                run_id,
                error=_safe_error_detail(exc),
                cancelled=bool(context.cancelled()) or type(exc).__name__ == "JobCancelled",
            )
            raise

    # -- experiments -------------------------------------------------------
    def _validate_config(self, lab_id: str, config: Any) -> Dict[str, Any]:
        module = get_lab_module(lab_id)
        if module is None:
            raise PlaygroundNotFoundError("Playground lab not found.")
        if config is None:
            config = {}
        if not isinstance(config, Mapping):
            raise PlaygroundValidationError("config must be an object.")
        return dict(module.normalize_config(dict(config)))

    def create_experiment(
        self,
        access: RetrievalAccess,
        *,
        lab_id: str,
        name: str,
        description: str = "",
        config: Optional[Mapping[str, Any]] = None,
        tags: Any = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._meta(lab_id)
        clean_name = as_str(name, "name", min_len=1, max_len=120)
        clean_description = as_str(
            description if description is not None else "",
            "description",
            min_len=0,
            max_len=500,
        )
        normalized = self._validate_config(lab_id, config)
        clean_tags = _clean_tags(tags)
        experiment = self.store.create_experiment(
            access,
            lab_id=lab_id,
            name=clean_name,
            description=clean_description,
            config=normalized,
            tags=clean_tags,
        )
        return {"experiment": experiment}

    def list_experiments(
        self,
        access: RetrievalAccess,
        *,
        lab_id: Optional[str] = None,
        tag: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        if lab_id:
            self._meta(lab_id)
        records = self.store.list_experiments(
            access, lab_id=lab_id, limit=_clean_limit(limit, default=50, maximum=500)
        )
        if tag:
            needle = str(tag).strip().casefold()
            records = [
                item
                for item in records
                if any(str(value).casefold() == needle for value in item["tags"])
            ]
        return {"experiments": records, "count": len(records)}

    def get_experiment(self, access: RetrievalAccess, experiment_id: str) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        experiment = self.store.get_experiment(access, experiment_id)
        if experiment is None:
            raise PlaygroundNotFoundError("Saved experiment not found.")
        return {"experiment": experiment}

    def update_experiment(
        self,
        access: RetrievalAccess,
        experiment_id: str,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        config: Optional[Mapping[str, Any]] = None,
        tags: Any = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        existing = self.store.get_experiment(access, experiment_id)
        if existing is None:
            raise PlaygroundNotFoundError("Saved experiment not found.")
        updates: Dict[str, Any] = {}
        if name is not None:
            updates["name"] = as_str(name, "name", min_len=1, max_len=120)
        if description is not None:
            updates["description"] = as_str(
                description, "description", min_len=0, max_len=500
            )
        if config is not None:
            updates["config"] = self._validate_config(existing["lab_id"], config)
        if tags is not None:
            updates["tags"] = _clean_tags(tags)
        updated = self.store.update_experiment(
            access,
            experiment_id,
            name=updates.get("name"),
            description=updates.get("description"),
            config=updates.get("config"),
            tags=updates.get("tags"),
        )
        if updated is None:
            raise PlaygroundNotFoundError("Saved experiment not found.")
        return {"experiment": updated}

    def delete_experiment(
        self, access: RetrievalAccess, experiment_id: str
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        existing = self.store.get_experiment(access, experiment_id)
        if existing is None:
            raise PlaygroundNotFoundError("Saved experiment not found.")
        deleted = self.store.delete_experiment(access, experiment_id)
        if not deleted:
            raise PlaygroundNotFoundError("Saved experiment not found.")
        return {"deleted": True, "id": existing["id"]}

    def duplicate_experiment(
        self, access: RetrievalAccess, experiment_id: str
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        existing = self.store.get_experiment(access, experiment_id)
        if existing is None:
            raise PlaygroundNotFoundError("Saved experiment not found.")
        name = f"{existing['name']} (copy)"[:120]
        duplicate = self.store.create_experiment(
            access,
            lab_id=existing["lab_id"],
            name=name,
            description=existing["description"],
            config=existing["config"],
            tags=existing["tags"],
        )
        return {"experiment": duplicate}


    def _lineage_for_config(
        self,
        access: RetrievalAccess,
        config: Mapping[str, Any],
        *,
        session_id: str = "",
        module_id: str = "default",
    ) -> Dict[str, Any]:
        """Capture selected document/dataset versions before execution."""

        document_ids = config.get("document_ids")
        if not isinstance(document_ids, (list, tuple)):
            document_ids = []
        ids = [str(item) for item in document_ids if str(item)]
        dataset_id = str(config.get("dataset_id") or "")
        if not ids and not dataset_id:
            return {
                "documents": [],
                "dataset": None,
                "source": "builtin_sample_or_input",
                "captured_at": now_iso(),
            }
        snapshot = self._documents_for(
            access, session_id=session_id, module_id=module_id
        ).lineage(access, document_ids=ids, dataset_id=dataset_id)
        snapshot["source"] = "user"
        return snapshot

    # -- execution ---------------------------------------------------------
    def _compact_job(self, job: Any) -> Dict[str, Any]:
        return {
            "id": str(getattr(job, "id", "")),
            "kind": str(getattr(job, "kind", "")),
            "status": str(getattr(job, "status", "")),
            "progress": str(getattr(job, "progress", "") or ""),
            "error": str(getattr(job, "error", "") or ""),
            "attempts": int(getattr(job, "attempts", 0) or 0),
            "max_attempts": int(getattr(job, "max_attempts", 0) or 0),
            "created_at": str(getattr(job, "created_at", "") or ""),
            "updated_at": str(getattr(job, "updated_at", "") or ""),
        }

    def execute_lab(
        self,
        access: RetrievalAccess,
        lab_id: str,
        *,
        config: Optional[Mapping[str, Any]] = None,
        experiment_id: str = "",
        name: str = "",
        async_mode: bool = True,
        trigger: str = "manual",
        session_id: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._meta(lab_id)
        provided = dict(config or {}) if isinstance(config, Mapping) else config
        if config is not None and not isinstance(config, Mapping):
            raise PlaygroundValidationError("config must be an object.")
        experiment: Optional[Dict[str, Any]] = None
        if experiment_id:
            experiment = self.store.get_experiment(access, str(experiment_id))
            if experiment is None:
                raise PlaygroundNotFoundError("Saved experiment not found.")
            if experiment["lab_id"] != lab_id:
                raise PlaygroundValidationError(
                    "Experiment belongs to a different lab than the execute request."
                )
            merged = {**experiment["config"], **dict(provided or {})}
            normalized = self._validate_config(lab_id, merged)
        else:
            normalized = self._validate_config(lab_id, provided or {})
        run_name = _clean_optional_name(
            name,
            default=(experiment["name"] if experiment else ""),
        )
        lineage = self._lineage_for_config(
            access,
            normalized,
            session_id=session_id,
            module_id=lab_id,
        )
        run = self.store.create_run(
            access,
            lab_id=lab_id,
            config=normalized,
            experiment_id=(experiment["id"] if experiment else ""),
            name=run_name,
            trigger=trigger if trigger in {"manual", "experiment"} else "manual",
            status="queued",
            lineage=lineage,
        )
        run_id = run["id"]

        if async_mode and self.jobs is not None:
            try:
                job_payload: Dict[str, Any] = {
                    "run_id": run_id,
                    "lab_id": lab_id,
                    "config": normalized,
                }
                if session_id:
                    job_payload["session_id"] = session_id
                job = self.jobs.submit(
                    JOB_KIND,
                    job_payload,
                    access=access,
                    idempotency_key=f"playground-run-{run_id}",
                    max_attempts=1,
                )
            except Exception as exc:
                detail = f"Could not queue async run: {type(exc).__name__}."
                self.store.fail_run(run_id, error=detail)
                raise PlaygroundUnavailableError(detail) from exc
            self.store.attach_job(run_id, job.id)
            refreshed = self.store.get_run(access, run_id, include_result=False) or run
            return {
                "run": refreshed,
                "async": True,
                "job": self._compact_job(job),
                "fallback_reason": "",
            }

        fallback_reason = ""
        if async_mode and self.jobs is None:
            fallback_reason = (
                "Async job queue is unavailable in this runtime; executed synchronously."
            )
        self.store.mark_run_running(run_id)
        started = time.perf_counter()
        try:
            result = self._run_lab(
                lab_id, normalized, access, session_id=session_id
            )
        except Exception as exc:
            self.store.fail_run(run_id, error=_safe_error_detail(exc))
            if isinstance(exc, PlaygroundError):
                raise
            raise PlaygroundUnavailableError(_safe_error_detail(exc)) from exc
        duration = float(result.get("duration_ms") or elapsed_ms(started))
        self.store.complete_run(run_id, result=result, duration_ms=duration)
        finished = self.store.get_run(access, run_id, include_result=True) or run
        return {
            "run": finished,
            "async": False,
            "job": None,
            "fallback_reason": fallback_reason,
        }

    def execute_experiment(
        self,
        access: RetrievalAccess,
        experiment_id: str,
        *,
        name: str = "",
        async_mode: bool = True,
        session_id: str = "",
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        experiment = self.store.get_experiment(access, experiment_id)
        if experiment is None:
            raise PlaygroundNotFoundError("Saved experiment not found.")
        return self.execute_lab(
            access,
            experiment["lab_id"],
            config={},
            experiment_id=experiment["id"],
            name=name or experiment["name"],
            async_mode=async_mode,
            trigger="experiment",
            session_id=session_id,
        )

    # -- runs --------------------------------------------------------------
    def _reconcile_run(
        self, access: RetrievalAccess, run: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        if run is None or self.jobs is None:
            return run
        if run.get("status") not in {"queued", "running"}:
            return run
        job_id = str(run.get("job_id") or "")
        if not job_id:
            return run
        try:
            job = self.jobs.get(job_id, access)
        except Exception:  # noqa: BLE001 - job record may be unavailable
            return run
        status = str(getattr(job, "status", ""))
        if status == "cancelled":
            self.store.fail_run(
                run["id"], error="Job was cancelled.", cancelled=True
            )
            return self.store.get_run(access, run["id"], include_result=True)
        if status in {"failed", "interrupted"}:
            self.store.fail_run(
                run["id"],
                error=str(getattr(job, "error", "") or "Job failed.")[:1000],
            )
            return self.store.get_run(access, run["id"], include_result=True)
        return run

    def _list_runs_internal(
        self,
        access: RetrievalAccess,
        *,
        lab_id: Optional[str] = None,
        status: Optional[str] = None,
        experiment_id: Optional[str] = None,
        limit: int = 50,
        include_result: bool = False,
    ) -> List[Dict[str, Any]]:
        if status is not None:
            normalized = str(status).strip().lower()
            if normalized not in RUN_STATUSES:
                raise PlaygroundValidationError(
                    f"status must be one of: {', '.join(RUN_STATUSES)}."
                )
        if lab_id:
            self._meta(lab_id)
        runs = self.store.list_runs(
            access,
            lab_id=lab_id,
            status=status,
            experiment_id=experiment_id,
            limit=limit,
            include_result=include_result,
        )
        reconciled: List[Dict[str, Any]] = []
        for run in runs:
            if run.get("status") in {"queued", "running"} and run.get("job_id"):
                updated = self._reconcile_run(access, run)
                if updated is not None and not include_result:
                    updated.pop("result", None)
                    reconciled.append(updated)
                    continue
                if updated is not None:
                    reconciled.append(updated)
                    continue
            reconciled.append(run)
        return reconciled

    def list_runs(
        self,
        access: RetrievalAccess,
        *,
        lab_id: Optional[str] = None,
        status: Optional[str] = None,
        experiment_id: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        runs = self._list_runs_internal(
            access,
            lab_id=lab_id,
            status=status,
            experiment_id=experiment_id,
            limit=_clean_limit(limit, default=50, maximum=200),
        )
        return {"runs": runs, "count": len(runs)}

    def get_run(
        self,
        access: RetrievalAccess,
        run_id: str,
        *,
        include_result: bool = True,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        run = self.store.get_run(access, run_id, include_result=include_result)
        if run is None:
            raise PlaygroundNotFoundError("Playground run not found.")
        run = self._reconcile_run(access, run) or run
        if not include_result:
            run = dict(run)
            run.pop("result", None)
        return {"run": run}

    def cancel_run(self, access: RetrievalAccess, run_id: str) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        run = self.store.get_run(access, run_id, include_result=False)
        if run is None:
            raise PlaygroundNotFoundError("Playground run not found.")
        run = self._reconcile_run(access, run) or run
        if run["status"] not in {"queued", "running"}:
            raise PlaygroundConflictError(
                f"Run is already {run['status']} and cannot be cancelled."
            )
        job_id = str(run.get("job_id") or "")
        if self.jobs is not None and job_id:
            try:
                self.jobs.cancel(job_id, access)
            except Exception:  # noqa: BLE001 - reconcile actual run state below
                pass
            refreshed = self._reconcile_run(
                access, self.store.get_run(access, run_id, include_result=False)
            )
            if refreshed is not None and refreshed["status"] in {
                "succeeded",
                "failed",
                "cancelled",
            }:
                if refreshed["status"] == "succeeded":
                    return {
                        "run": self.get_run(access, run_id, include_result=False)["run"]
                    }
                return {"run": refreshed}
        self.store.fail_run(run_id, error="Cancelled by user.", cancelled=True)
        return {"run": self.get_run(access, run_id, include_result=False)["run"]}

    # -- progress ----------------------------------------------------------
    def get_progress(self, access: RetrievalAccess) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        rows = self.store.list_progress(access)
        by_lab: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            by_lab.setdefault(row["lab_id"], []).append(row)
        labs: Dict[str, Any] = {}
        completed_total = 0
        for lab_id in LAB_ORDER:
            meta = get_lab_module(lab_id).LAB_META
            lab_rows = by_lab.get(lab_id, [])
            step_map = {row["step"]: row for row in lab_rows}
            completed_steps = [
                step for step in PROGRESS_STEPS if step in step_map
            ]
            completions = {
                step: int(step_map[step]["completions"])
                for step in PROGRESS_STEPS
                if step in step_map
            }
            completed_total += len(completed_steps)
            timestamps = [
                row["last_completed_at"]
                for row in lab_rows
                if row.get("last_completed_at")
            ]
            labs[lab_id] = {
                "lab_id": lab_id,
                "label": str(meta.get("label") or lab_id),
                "completed_steps": completed_steps,
                "completed_count": len(completed_steps),
                "total_steps": len(PROGRESS_STEPS),
                "ratio": round4(len(completed_steps) / len(PROGRESS_STEPS)),
                "completions": completions,
                "last_completed_at": max(timestamps) if timestamps else "",
            }
        total = len(LAB_ORDER) * len(PROGRESS_STEPS)
        return {
            "steps": list(PROGRESS_STEPS),
            "labs": labs,
            "overall": {
                "completed": completed_total,
                "total": total,
                "ratio": round4(completed_total / total) if total else 0.0,
            },
        }

    def record_progress(
        self,
        access: RetrievalAccess,
        lab_id: str,
        steps: Sequence[str],
        *,
        merge: bool = False,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        self._meta(lab_id)
        raw_steps = [steps] if isinstance(steps, str) else list(steps or [])
        cleaned: List[str] = []
        for raw in raw_steps:
            if not isinstance(raw, str):
                raise PlaygroundValidationError("each progress step must be a string.")
            step = raw.strip().lower()
            if step not in PROGRESS_STEPS:
                raise PlaygroundValidationError(
                    f"step must be one of: {', '.join(PROGRESS_STEPS)}."
                )
            if step not in cleaned:
                cleaned.append(step)
        if not cleaned:
            raise PlaygroundValidationError("at least one progress step is required.")
        self.store.record_progress(access, lab_id, cleaned)
        return {
            "recorded": True,
            "lab_id": lab_id,
            "steps": cleaned,
            "progress": self.get_progress(access),
        }

    # -- comparison --------------------------------------------------------
    def _compare_item_from_run(
        self, run: Mapping[str, Any], *, kind: str = "run"
    ) -> Dict[str, Any]:
        result = run.get("result") if isinstance(run.get("result"), Mapping) else {}
        evaluation = (
            result.get("evaluation")
            if isinstance(result.get("evaluation"), Mapping)
            else {}
        )
        meta = get_lab_module(str(run.get("lab_id") or ""))
        return {
            "kind": kind,
            "id": str(run["id"]),
            "run_id": str(run["id"]),
            "experiment_id": str(run.get("experiment_id") or ""),
            "lab_id": str(run.get("lab_id") or ""),
            "lab_label": str((meta.LAB_META if meta else {}).get("label") or ""),
            "name": str(run.get("name") or ""),
            "status": str(run.get("status") or ""),
            "summary": str(run.get("summary") or ""),
            "metrics": dict(run.get("metrics") or {}),
            "primary_metric": dict(run.get("primary_metric") or {}),
            "evaluation": {
                "score": run.get("evaluation_score"),
                "passed": run.get("evaluation_passed"),
                "summary": str(evaluation.get("summary") or ""),
            },
            "evidence_kinds": list(result.get("evidence_kinds") or []),
            "duration_ms": float(run.get("duration_ms") or 0.0),
            "config": dict(run.get("config") or {}),
            "created_at": str(run.get("created_at") or ""),
            "finished_at": str(run.get("finished_at") or ""),
            "result_available": bool(run.get("result")),
        }

    def compare(
        self,
        access: RetrievalAccess,
        *,
        run_ids: Optional[Sequence[str]] = None,
        experiment_ids: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        clean_runs = [str(item).strip() for item in (run_ids or []) if str(item).strip()]
        clean_experiments = [
            str(item).strip() for item in (experiment_ids or []) if str(item).strip()
        ]
        if clean_runs and clean_experiments:
            raise PlaygroundValidationError(
                "Provide either run_ids or experiment_ids, not both."
            )
        if not clean_runs and not clean_experiments:
            raise PlaygroundValidationError(
                "Provide 2-4 run_ids or experiment_ids to compare."
            )
        selected_ids = clean_runs or clean_experiments
        if len(selected_ids) < MIN_COMPARE_ITEMS or len(selected_ids) > MAX_COMPARE_ITEMS:
            raise PlaygroundValidationError(
                f"Select between {MIN_COMPARE_ITEMS} and {MAX_COMPARE_ITEMS} items to compare."
            )
        if len(set(selected_ids)) != len(selected_ids):
            raise PlaygroundValidationError("Duplicate comparison ids are not allowed.")

        items: List[Dict[str, Any]] = []
        if clean_runs:
            for run_id in clean_runs:
                run = self.store.get_run(access, run_id, include_result=True)
                if run is None:
                    raise PlaygroundNotFoundError(
                        f"Playground run not found: {run_id}"
                    )
                run = self._reconcile_run(access, run) or run
                if run.get("status") != "succeeded":
                    raise PlaygroundConflictError(
                        f"Only succeeded runs can be compared; {run_id} is {run.get('status')}."
                    )
                items.append(self._compare_item_from_run(run, kind="run"))
        else:
            for experiment_id in clean_experiments:
                experiment = self.store.get_experiment(access, experiment_id)
                if experiment is None:
                    raise PlaygroundNotFoundError(
                        f"Saved experiment not found: {experiment_id}"
                    )
                latest = self.store.list_runs(
                    access,
                    experiment_id=experiment_id,
                    status="succeeded",
                    limit=1,
                    include_result=True,
                )
                item = {
                    "kind": "experiment",
                    "id": experiment["id"],
                    "run_id": "",
                    "experiment_id": experiment["id"],
                    "lab_id": experiment["lab_id"],
                    "lab_label": str(
                        get_lab_module(experiment["lab_id"]).LAB_META.get("label") or ""
                    ),
                    "name": experiment["name"],
                    "status": "not_run",
                    "summary": "",
                    "metrics": {},
                    "primary_metric": {},
                    "evaluation": None,
                    "evidence_kinds": [],
                    "duration_ms": 0.0,
                    "config": dict(experiment["config"]),
                    "created_at": "",
                    "finished_at": "",
                    "result_available": False,
                }
                if latest:
                    run_item = self._compare_item_from_run(latest[0], kind="experiment")
                    run_item["id"] = experiment["id"]
                    run_item["experiment_id"] = experiment["id"]
                    run_item["name"] = experiment["name"] or run_item["name"]
                    item = run_item
                items.append(item)

        metric_keys: List[str] = []
        for item in items:
            for key in item["metrics"]:
                if key not in metric_keys:
                    metric_keys.append(key)
        metric_rows: List[Dict[str, Any]] = []
        for key in sorted(metric_keys):
            values = {item["id"]: item["metrics"].get(key) for item in items}
            present = [value for value in values.values() if value is not None]
            changed = len({json.dumps(value, sort_keys=True) for value in present}) > 1
            delta: Any = None
            first, second = values.get(items[0]["id"]), values.get(items[1]["id"])
            if (
                isinstance(first, (int, float))
                and isinstance(second, (int, float))
                and not isinstance(first, bool)
                and not isinstance(second, bool)
            ):
                delta = round4(second - first)
            metric_rows.append(
                {
                    "key": key,
                    "values": values,
                    "delta": delta,
                    "changed": changed,
                }
            )
        config_keys: List[str] = []
        for item in items:
            for key in item["config"]:
                if key not in config_keys:
                    config_keys.append(key)
        config_rows: List[Dict[str, Any]] = []
        for key in config_keys:
            values = {item["id"]: item["config"].get(key) for item in items}
            serialized = {
                json.dumps(value, sort_keys=True, default=str)
                for value in values.values()
            }
            config_rows.append(
                {
                    "key": key,
                    "values": values,
                    "changed": len(serialized) > 1,
                }
            )
        differences = [row for row in config_rows if row["changed"]]
        labs = sorted({item["lab_id"] for item in items})
        comparable = all(item["status"] == "succeeded" for item in items)
        summaries = []
        for item in items:
            primary = item.get("primary_metric") or {}
            if item["status"] == "succeeded" and primary:
                summaries.append(
                    f"{item['name'] or item['id']}: {primary.get('label', '')}="
                    f"{primary.get('value')}{(' ' + str(primary.get('unit'))) if primary.get('unit') else ''}"
                )
            else:
                summaries.append(f"{item['name'] or item['id']}: {item['status']}")
        return {
            "comparison": {
                "items": items,
                "same_lab": len(labs) == 1,
                "labs": labs,
                "comparable": comparable,
                "metrics": metric_rows,
                "config": {
                    "configs": {item["id"]: item["config"] for item in items},
                    "differences": differences,
                    "rows": config_rows,
                },
                "summary": "Comparison of "
                + str(len(items))
                + " item(s): "
                + "; ".join(summaries)
                + ".",
                "note": (
                    "Metric deltas show the second item minus the first item where "
                    "both values are numeric; different labs may report different "
                    "primary metric units."
                ),
                "generated_at": now_iso(),
            }
        }

    # -- dashboard ---------------------------------------------------------
    def _performance_from_runs(
        self, succeeded: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        latest: Dict[str, Dict[str, Any]] = {}
        previous: Dict[str, Dict[str, Any]] = {}
        for run in succeeded:
            lab_id = str(run.get("lab_id") or "")
            if lab_id not in latest:
                latest[lab_id] = dict(run)
            elif lab_id not in previous:
                previous[lab_id] = dict(run)
        rows: List[Dict[str, Any]] = []
        for lab_id in LAB_ORDER:
            if lab_id not in latest:
                continue
            run = latest[lab_id]
            prior = previous.get(lab_id)
            primary = dict(run.get("primary_metric") or {})
            current_value = primary.get("value")
            prior_primary = dict((prior or {}).get("primary_metric") or {})
            prior_value = prior_primary.get("value")
            delta = None
            if (
                isinstance(current_value, (int, float))
                and isinstance(prior_value, (int, float))
                and not isinstance(current_value, bool)
                and not isinstance(prior_value, bool)
            ):
                delta = round4(float(current_value) - float(prior_value))
            rows.append(
                {
                    "lab_id": lab_id,
                    "lab_label": str(
                        get_lab_module(lab_id).LAB_META.get("label") or lab_id
                    ),
                    "run_id": run["id"],
                    "name": str(run.get("name") or ""),
                    "primary_metric": primary,
                    "previous_value": prior_value,
                    "delta": delta,
                    "evaluation_score": run.get("evaluation_score"),
                    "evaluation_passed": run.get("evaluation_passed"),
                    "duration_ms": float(run.get("duration_ms") or 0.0),
                    "created_at": str(run.get("created_at") or ""),
                }
            )
        return rows

    def dashboard(
        self, access: RetrievalAccess, *, session_id: Optional[str] = None
    ) -> Dict[str, Any]:
        access = ensure_retrieval_access(access)
        counts = self.store.aggregate_counts(access)
        lab_status = self.store.lab_status_counts(access)
        recent_experiments = self.store.list_experiments(access, limit=10)
        recent_runs = self._list_runs_internal(access, limit=12)
        failed_runs = self._list_runs_internal(access, status="failed", limit=6)
        cancelled_runs = self._list_runs_internal(
            access, status="cancelled", limit=4
        )
        recent_failures = sorted(
            [*failed_runs, *cancelled_runs],
            key=lambda item: str(item.get("created_at") or ""),
            reverse=True,
        )[:8]
        succeeded_runs = self._list_runs_internal(
            access, status="succeeded", limit=60
        )
        progress = self.get_progress(access)
        benchmarks = benchmark_reports(self.project_root)
        scoped_counts = self._document_registry.counts(
            access, session_id=session_id
        )
        document_total = int(scoped_counts.get("documents") or 0)
        dataset_total = int(scoped_counts.get("datasets") or 0)

        status_counts = counts.get("status_counts", {})
        total_runs = int(counts.get("total_runs") or 0)
        succeeded_count = int(status_counts.get("succeeded") or 0)
        failed_count = int(status_counts.get("failed") or 0)
        cancelled_count = int(status_counts.get("cancelled") or 0)
        active_count = int(status_counts.get("queued") or 0) + int(
            status_counts.get("running") or 0
        )
        finished_count = succeeded_count + failed_count + cancelled_count
        success_rate = (
            round4(succeeded_count / finished_count) if finished_count else 0.0
        )
        recent_cutoff = (
            datetime.now(timezone.utc) - timedelta(days=7)
        ).strftime("%Y-%m-%d")
        recent_runs_7d = sum(
            1
            for run in recent_runs
            if str(run.get("created_at") or "")[:10] >= recent_cutoff
        )

        labs_payload: List[Dict[str, Any]] = []
        for lab_id in LAB_ORDER:
            meta = get_lab_module(lab_id).LAB_META
            statuses = lab_status.get(lab_id, {})
            lab_total = sum(int(value) for value in statuses.values())
            lab_succeeded = int(statuses.get("succeeded") or 0)
            lab_failed = int(statuses.get("failed") or 0)
            lab_finished = lab_succeeded + lab_failed + int(statuses.get("cancelled") or 0)
            lab_progress = progress["labs"].get(lab_id, {})
            labs_payload.append(
                {
                    "id": lab_id,
                    "label": str(meta.get("label") or lab_id),
                    "tagline": str(meta.get("tagline") or ""),
                    "icon": str(meta.get("icon") or ""),
                    "run_count": lab_total,
                    "succeeded_runs": lab_succeeded,
                    "failed_runs": lab_failed,
                    "success_rate": round4(lab_succeeded / lab_finished)
                    if lab_finished
                    else 0.0,
                    "completed_steps": lab_progress.get("completed_count", 0),
                    "total_steps": len(PROGRESS_STEPS),
                    "progress_ratio": lab_progress.get("ratio", 0.0),
                }
            )

        frequent_labs = sorted(
            [
                {
                    "lab_id": row["id"],
                    "label": row["label"],
                    "run_count": row["run_count"],
                    "share": round4(row["run_count"] / total_runs) if total_runs else 0.0,
                }
                for row in labs_payload
                if row["run_count"] > 0
            ],
            key=lambda item: (-item["run_count"], item["lab_id"]),
        )
        performance = self._performance_from_runs(succeeded_runs)
        worker = {}
        if self.jobs is not None:
            try:
                status = self.jobs.worker_status()
                worker = {
                    "running": bool(status.get("running")),
                    "poll_seconds": status.get("poll_seconds"),
                }
            except Exception:  # noqa: BLE001 - dashboard must remain available
                worker = {"running": False, "poll_seconds": None}

        return {
            "generated_at": now_iso(),
            "scope": "caller_access",
            "totals": {
                "experiments": int(counts.get("total_experiments") or 0),
                "saved_configurations": int(counts.get("total_experiments") or 0),
                "runs": total_runs,
                "recent_runs_7d": recent_runs_7d,
                "succeeded_runs": succeeded_count,
                "failed_runs": failed_count,
                "cancelled_runs": cancelled_count,
                "active_runs": active_count,
                "success_rate": success_rate,
                "documents": document_total,
                "datasets": dataset_total,
            },
            "status_counts": {
                status: int(status_counts.get(status) or 0)
                for status in RUN_STATUSES
            },
            "labs": labs_payload,
            "recent_experiments": recent_experiments,
            "saved_configurations": recent_experiments,
            "execution_history": recent_runs,
            "recent_runs": recent_runs,
            "recent_failures": recent_failures,
            "frequent_labs": frequent_labs,
            "performance": {
                "latest_by_lab": performance,
                "recent_succeeded": [
                    {
                        "id": run["id"],
                        "lab_id": run["lab_id"],
                        "name": str(run.get("name") or ""),
                        "summary": str(run.get("summary") or ""),
                        "primary_metric": run.get("primary_metric") or {},
                        "evaluation_score": run.get("evaluation_score"),
                        "evaluation_passed": run.get("evaluation_passed"),
                        "duration_ms": float(run.get("duration_ms") or 0.0),
                        "created_at": str(run.get("created_at") or ""),
                    }
                    for run in succeeded_runs[:12]
                ],
            },
            "learning_progress": {
                **progress,
                "overall_completed": progress["overall"]["completed"],
                "overall_total": progress["overall"]["total"],
                "overall_ratio": progress["overall"]["ratio"],
            },
            "benchmarks": benchmarks,
            "execution": {
                "async_jobs_available": self.jobs is not None,
                "worker": worker,
                "active_runs": active_count,
                "mode": "async_jobs" if self.jobs is not None else "sync_only",
                "note": (
                    "Runs execute through the durable platform job queue when "
                    "available; otherwise the API executes synchronously."
                ),
            },
            "capabilities": {
                "labs": len(LAB_ORDER),
                "evidence_kinds": list(common.EVIDENCE_KINDS),
                "experiments_crud": True,
                "comparison": True,
                "progress_tracking": True,
                "benchmark_reports": any(item.get("available") for item in benchmarks),
            },
            "note": (
                "All counts and histories are scoped to the caller's access "
                "context. Benchmark artifacts are existing offline deterministic "
                "reports and are labeled accordingly."
            ),
        }
