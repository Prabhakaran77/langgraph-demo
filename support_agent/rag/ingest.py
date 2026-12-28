"""Offline-first corpus ingestion orchestration."""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .chunking import chunk_document
from .embeddings import EmbeddingProvider, resolve_embedding_dimensions
from .loaders import load_document
from .manifest import load_manifest, manifest_summary
from .models import Chunk
from .store import PgVectorStore


def _git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except Exception:
        return ""


def _new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"ing_{stamp}_{uuid.uuid4().hex[:8]}"


def ingest_manifest(
    manifest_path: str | Path,
    *,
    store: Optional[PgVectorStore],
    embedder: Optional[EmbeddingProvider],
    strategy: str = "recursive",
    dry_run: bool = False,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    report_dir: str | Path | None = "reports/ingestion",
) -> Dict[str, Any]:
    manifest = load_manifest(manifest_path)
    active_documents = manifest.active_documents
    run_id = _new_run_id()
    started = time.perf_counter()
    if not dry_run and (store is None or embedder is None):
        raise ValueError("store and embedder are required for a non-dry ingestion run")
    embedding_dim = (
        int(getattr(embedder, "dimensions", 0) or 0)
        if embedder is not None
        else 0
    )
    if not dry_run and store is not None and embedder is not None:
        # Probe undiscovered providers and reject a store/model dimension
        # mismatch before recording a run or writing any vectors.
        embedding_dim = resolve_embedding_dimensions(
            embedder,
            expected_dimensions=(
                int(getattr(store, "dimension", 0) or 0) or None
            ),
        )
        store.start_ingestion_run(
            run_id=run_id,
            strategy=strategy,
            model=embedder.model,
            dimension=embedding_dim,
            git_commit=_git_commit(),
        )

    document_reports: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    total_chunks = 0
    total_tokens = 0

    for spec in active_documents:
        document_started = time.perf_counter()
        try:
            loaded = load_document(spec)
            chunks = chunk_document(
                loaded,
                strategy=strategy,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                embedder=embedder,
            )
            total_chunks += len(chunks)
            total_tokens += sum(chunk.token_estimate for chunk in chunks)
            result: Dict[str, Any] = {
                "status": "planned" if dry_run else "pending",
                "chunks": len(chunks),
                "pages": len({chunk.page for chunk in chunks if chunk.page}),
                "sections": len({chunk.section for chunk in chunks}),
            }
            if not dry_run and store is not None and embedder is not None:
                embeddings = store.cached_embeddings(
                    [chunk.content for chunk in chunks], embedder
                )
                result = {
                    **result,
                    **store.upsert_document(
                        loaded,
                        chunks,
                        embeddings,
                        strategy=strategy,
                        model=embedder.model,
                        dimension=embedding_dim,
                        corpus_version=manifest.version,
                    ),
                }
            result.update(
                {
                    "document_id": spec.id,
                    "title": spec.title,
                    "source": spec.source,
                    "source_type": spec.source_type,
                    "version": spec.version,
                    "duration_ms": round(
                        (time.perf_counter() - document_started) * 1000, 2
                    ),
                }
            )
            document_reports.append(result)
        except Exception as exc:
            error = {
                "document_id": spec.id,
                "error": type(exc).__name__,
                "message": str(exc)[:400],
            }
            errors.append(error)
            document_reports.append(
                {
                    "document_id": spec.id,
                    "title": spec.title,
                    "status": "failed",
                    "error": error,
                    "duration_ms": round(
                        (time.perf_counter() - document_started) * 1000, 2
                    ),
                }
            )

    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    if errors and len(errors) == len(active_documents):
        status = "failed"
    elif errors:
        status = "partial"
    else:
        status = "completed"

    report = {
        "run_id": run_id,
        "status": "dry_run" if dry_run else status,
        "dry_run": dry_run,
        "manifest": manifest_summary(manifest),
        "manifest_path": str(manifest_path),
        "strategy": strategy,
        "embedding_provider": getattr(embedder, "model", "none"),
        "embedding_dim": embedding_dim,
        "document_count": len(active_documents),
        "ingested_documents": sum(
            1
            for item in document_reports
            if item.get("status") in {"inserted", "unchanged", "planned"}
        ),
        "chunk_count": total_chunks,
        "embedding_tokens": total_tokens,
        "duration_ms": duration_ms,
        "documents": document_reports,
        "errors": errors,
    }

    if not dry_run and store is not None:
        store.finish_ingestion_run(
            run_id,
            status=status,
            document_count=len(active_documents),
            chunk_count=total_chunks,
            embedding_tokens=total_tokens,
            errors=errors,
        )
    if report_dir:
        output = Path(report_dir)
        output.mkdir(parents=True, exist_ok=True)
        (output / f"{run_id}.json").write_text(
            json.dumps(report, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
    return report


def load_gold_set(path: str | Path) -> Dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise ValueError("gold set must contain a cases list")
    return payload


def chunks_to_records(chunks: List[Chunk]) -> List[Dict[str, Any]]:
    return [
        {
            "chunk_id": chunk.chunk_id,
            "document_id": chunk.document_id,
            "version": chunk.version,
            "ordinal": chunk.ordinal,
            "page": chunk.page,
            "section": chunk.section,
            "token_estimate": chunk.token_estimate,
            "content": chunk.content,
        }
        for chunk in chunks
    ]
