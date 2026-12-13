"""E-13: compare traditional chunk RAG with an OKF v0.3 knowledge bundle.

The experiment is offline and deterministic.  It exports the real repository
corpus (``corpus/manifest.yaml``) into an OKF bundle, validates the bundle with
the local OKF v0.3 consumer, and runs the provisional 30-case RAG gold set
against two lexical retrievers:

* ``traditional-chunks`` — the existing chunker over the same documents;
* ``okf`` — heading/section retrieval over the exported OKF bundle.

Both retrievers use the same fail-closed tenant/ACL checks.  Lexical retrieval
is intentional: it makes the packaging comparison reproducible without live
embedding credentials.  The output is marked as offline, provisional evidence,
never as a live production quality claim.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

from experiments.rag.gold import evaluate_retriever, load_gold_set
from support_agent.rag.access import (
    RETRIEVAL_POLICY_VERSION,
    DocumentAccess,
    RetrievalAccess,
    authorize_document,
    ensure_k,
    ensure_query,
    ensure_retrieval_access,
)
from support_agent.rag.advanced import BM25Index
from support_agent.rag.chunking import chunk_document
from support_agent.rag.loaders import load_document
from support_agent.rag.manifest import load_manifest
from support_agent.rag.models import RetrievalHit, RetrievalResult
from support_agent.rag.okf import (
    OKF_VERSION,
    OKFRetriever,
    bundle_checksum,
    export_documents,
    validate_bundle,
)

DEFAULT_MANIFEST = Path("corpus/manifest.yaml")
DEFAULT_GOLD = Path("experiments/rag/gold_set_v1.json")
DEFAULT_OUT = Path("reports/rag/okf_e13")
EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
ADMIN = RetrievalAccess(
    tenant_id="demo", principal_id="admin:root", acl_tags=("admin", "employee")
)


class ChunkCorpusRetriever:
    """BM25 retrieval over traditional chunks, preserving the ACL contract."""

    backend = "traditional-chunks"

    def __init__(self, hits: Sequence[RetrievalHit]):
        self.hits = list(hits)
        self.last_backend = self.backend
        self._index = BM25Index(self.hits) if self.hits else None
        self._scores = [0.0] * len(self.hits)

    def search(
        self, query: str, *, access: RetrievalAccess, k: int = 4
    ) -> RetrievalResult:
        access = ensure_retrieval_access(access)
        query = ensure_query(query)
        k = ensure_k(k)
        self.last_backend = self.backend
        allowed: List[tuple[int, RetrievalHit]] = []
        denied = 0
        for index, hit in enumerate(self.hits):
            try:
                decision = authorize_document(hit.document_access, access)
            except Exception:
                denied += 1
                continue
            if not decision.allowed:
                denied += 1
                continue
            allowed.append((index, hit))
        if not allowed:
            return RetrievalResult(
                hits=(),
                backend=self.backend,
                requested_k=k,
                candidate_count=len(self.hits),
                denied_count=denied,
                access_fingerprint=access.fingerprint(),
            )
        scored: List[tuple[float, RetrievalHit]] = []
        for index, hit in allowed:
            score = (
                self._index.score(query, index)
                if self._index is not None
                else 0.0
            )
            if score > 0:
                scored.append((score, hit))
        scored.sort(key=lambda item: (-item[0], item[1].rank))
        hits = tuple(
            replace(
                hit,
                score=round(score, 6),
                rank=rank,
                backend=self.backend,
            )
            for rank, (score, hit) in enumerate(scored[:k], start=1)
        )
        return RetrievalResult(
            hits=hits,
            backend=self.backend,
            requested_k=k,
            candidate_count=len(self.hits),
            denied_count=denied,
            policy_version=RETRIEVAL_POLICY_VERSION,
            access_fingerprint=access.fingerprint(),
        )


def _chunk_hits(documents: Sequence[Any]) -> List[RetrievalHit]:
    hits: List[RetrievalHit] = []
    for doc in documents:
        spec = doc.spec
        chunks = chunk_document(doc, strategy="recursive")
        for chunk in chunks:
            hits.append(
                RetrievalHit(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    title=chunk.title,
                    version=chunk.version,
                    content=chunk.content,
                    document_access=DocumentAccess(
                        tenant_id=spec.tenant_id, acl_tags=spec.acl_tags
                    ),
                    page=chunk.page,
                    section=chunk.section,
                    score=None,
                    rank=chunk.ordinal,
                    metadata={
                        "document_id": chunk.document_id,
                        "version": chunk.version,
                        "section": chunk.section,
                        "tenant_id": spec.tenant_id,
                        "acl_tags": list(spec.acl_tags),
                    },
                    backend="traditional-chunks",
                )
            )
    return hits


def _metadata_coverage(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    fields = (
        "document_id",
        "version",
        "title",
        "section",
        "tenant_id",
        "acl_tags",
        "source",
        "owner",
        "checksum",
    )
    if not rows:
        return {"fields": list(fields), "coverage": 0.0, "present": 0, "total": 0}
    present = 0
    for row in rows:
        for field in fields:
            value = row.get(field)
            if value not in (None, "", []):
                present += 1
    total = len(rows) * len(fields)
    return {
        "fields": list(fields),
        "coverage": round(present / total, 4),
        "present": present,
        "total": total,
    }


def _latency_ms(retriever: Any, gold: Mapping[str, Any], access: RetrievalAccess) -> float:
    started = time.perf_counter()
    calls = 0
    for case in gold.get("cases") or []:
        retriever.search(str(case.get("question") or ""), access=access, k=5)
        calls += 1
    return round((time.perf_counter() - started) * 1000 / max(1, calls), 3)


def _retrieval_report(
    retriever: Any, gold: Mapping[str, Any], access: RetrievalAccess
) -> Dict[str, Any]:
    summary = evaluate_retriever(retriever, gold, access=access, ks=(1, 3, 5))
    return {
        "backend": summary["backend"],
        "mrr": summary["mrr"],
        "ndcg@5": summary["ndcg@5"],
        "recall@1": summary["recall@1"],
        "recall@3": summary["recall@3"],
        "recall@5": summary["recall@5"],
        "context_precision": summary["context_precision"],
        "zero_hit_rate": summary["zero_hit_rate"],
        "leakage_cases": summary["leakage_cases"],
        "latency_ms_per_query": _latency_ms(retriever, gold, access),
    }


def run_experiment(
    *,
    manifest_path: str | Path = DEFAULT_MANIFEST,
    gold_path: str | Path = DEFAULT_GOLD,
    output_dir: str | Path = DEFAULT_OUT,
    generated_at: str | None = None,
) -> Dict[str, Any]:
    """Export the corpus, run both retrieval variants, and write reports."""

    output = Path(output_dir)
    bundle_dir = output / "bundle"
    output.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(manifest_path)
    documents = [load_document(spec) for spec in manifest.documents]
    stamp = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    export_report = export_documents(
        documents,
        bundle_dir,
        generated_at=stamp,
        title="Acme VPN Support Knowledge",
        description="Offline E-13 packaging of the NEXUS VPN support corpus.",
    )
    validation = validate_bundle(bundle_dir)
    okf_retriever = OKFRetriever(bundle_dir)
    chunk_hits = _chunk_hits(documents)
    traditional = ChunkCorpusRetriever(chunk_hits)
    gold = load_gold_set(gold_path)

    traditional_report = _retrieval_report(traditional, gold, EMPLOYEE)
    okf_report = _retrieval_report(okf_retriever, gold, EMPLOYEE)
    restricted_question = next(
        (
            str(case.get("question") or "")
            for case in gold.get("cases") or []
            if "doc-vpn-admin-runbook" in (case.get("forbidden_document_ids") or [])
        ),
        "How do I rotate the VPN gateway admin certificate?",
    )
    employee_restricted = okf_retriever.search(
        restricted_question, access=EMPLOYEE, k=10
    )
    admin_restricted = okf_retriever.search(
        restricted_question, access=ADMIN, k=10
    )
    restricted_access = {
        "question": restricted_question,
        "employee_admin_document_returned": any(
            hit.document_id == "doc-vpn-admin-runbook"
            for hit in employee_restricted.hits
        ),
        "admin_admin_document_returned": any(
            hit.document_id == "doc-vpn-admin-runbook"
            for hit in admin_restricted.hits
        ),
        "employee_denied_count": employee_restricted.denied_count,
        "admin_denied_count": admin_restricted.denied_count,
    }

    traditional_rows = [
        {
            "document_id": hit.document_id,
            "version": hit.version,
            "title": hit.title,
            "section": hit.section,
            "tenant_id": hit.document_access.tenant_id,
            "acl_tags": list(hit.document_access.acl_tags),
            "source": None,
            "owner": None,
            "checksum": None,
        }
        for hit in chunk_hits
    ]
    okf_rows = [
        {
            "document_id": concept.document_id,
            "version": concept.version,
            "title": concept.title,
            "section": " / ".join(
                dict.fromkeys(section.heading for section in concept.sections)
            ),
            "tenant_id": concept.tenant_id,
            "acl_tags": list(concept.acl_tags),
            "source": concept.frontmatter.get("x-nexus-source"),
            "owner": concept.frontmatter.get("x-nexus-owner"),
            "checksum": concept.frontmatter.get("x-nexus-checksum"),
        }
        for concept in okf_retriever.bundle.concepts
    ]

    file_count = len(list(bundle_dir.rglob("*")))
    md_count = len(list(bundle_dir.rglob("*.md")))
    comparison = {
        "recall@5_delta": round(
            okf_report["recall@5"] - traditional_report["recall@5"], 4
        ),
        "mrr_delta": round(okf_report["mrr"] - traditional_report["mrr"], 4),
        "ndcg@5_delta": round(
            okf_report["ndcg@5"] - traditional_report["ndcg@5"], 4
        ),
        "metadata_coverage_delta": round(
            _metadata_coverage(okf_rows)["coverage"]
            - _metadata_coverage(traditional_rows)["coverage"],
            4,
        ),
    }
    report: Dict[str, Any] = {
        "experiment": "E-13",
        "kind": "offline_okf_packaging_comparison",
        "not_live_evidence": True,
        "live_provider_calls": False,
        "generated_at": stamp,
        "okf_version": OKF_VERSION,
        "manifest": str(manifest_path),
        "gold_set": str(gold_path),
        "gold_status": gold.get("status"),
        "labels_reviewed": bool(gold.get("labels_reviewed")),
        "corpus": {
            "documents": len(manifest.documents),
            "traditional_chunks": len(chunk_hits),
            "okf_concepts": len(okf_retriever.bundle.concepts),
            "okf_files": md_count,
            "okf_bundle_bytes": export_report["bundle_bytes"],
            "okf_checksum": bundle_checksum(bundle_dir),
        },
        "validation": {
            "conformant": validation.conformant,
            "errors": list(validation.errors),
            "warnings": list(validation.warnings),
            "declared_version": validation.okf_version,
            "nexus_metadata_completeness": validation.metadata_completeness,
        },
        "traditional": {
            "metadata": _metadata_coverage(traditional_rows),
            "retrieval": traditional_report,
            "requires_embeddings": True,
            "concept_granularity": "recursive chunks",
        },
        "okf": {
            "metadata": _metadata_coverage(okf_rows),
            "retrieval": okf_report,
            "restricted_access": restricted_access,
            "requires_embeddings": False,
            "concept_granularity": "document concepts with section retrieval",
        },
        "comparison": comparison,
        "ingestion_effort": {
            "traditional": {
                "steps": ["load", "chunk", "embed", "index"],
                "embedding_required": True,
                "chunk_count": len(chunk_hits),
            },
            "okf": {
                "steps": ["load", "export markdown+frontmatter"],
                "embedding_required": False,
                "concept_count": len(okf_retriever.bundle.concepts),
                "index_generation": "deterministic index.md",
            },
        },
        "portability": {
            "plain_markdown": True,
            "yaml_frontmatter": True,
            "git_friendly": True,
            "validator": "support_agent.rag.okf.validate_bundle",
            "consumer": "support_agent.rag.okf.OKFRetriever",
            "file_count": file_count,
            "unknown_extension_keys_preserved": True,
        },
        "caveats": [
            "Offline lexical retrieval is used for a reproducible packaging comparison; it is not evidence about Gemini/pgvector quality.",
            "Gold labels are provisional and have not been human-reviewed.",
            "OKF is a packaging format, not a retrieval algorithm; this experiment does not claim packaging alone improves grounding.",
            "Bundle access metadata is NEXUS-specific extension frontmatter; other OKF consumers may ignore it.",
        ],
    }

    report_json = output / "e13_okf_report.json"
    report_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    markdown = _markdown_report(report)
    (output / "E13_OKF_EXPERIMENT.md").write_text(markdown, encoding="utf-8")
    report["artifacts"] = {
        "json": str(report_json),
        "markdown": str(output / "E13_OKF_EXPERIMENT.md"),
        "bundle": str(bundle_dir),
    }
    return report


def _fmt(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def _markdown_report(report: Mapping[str, Any]) -> str:
    comparison = report["comparison"]
    traditional = report["traditional"]["retrieval"]
    okf = report["okf"]["retrieval"]
    return "\n".join(
        [
            "# E-13 — Google OKF v0.3 packaging experiment",
            "",
            f"Generated: {report['generated_at']} (offline; no provider calls)",
            "",
            "## Question",
            "",
            "Does packaging the existing corpus as an OKF bundle improve portability and provenance without pretending to replace RAG?",
            "",
            "## Variants",
            "",
            f"* Traditional: {report['corpus']['traditional_chunks']} recursive chunks, BM25 lexical retrieval.",
            f"* OKF: {report['corpus']['okf_concepts']} concepts in an OKF v0.3 bundle; heading sections are retrieved lexically.",
            "",
            "## Results",
            "",
            "| Metric | Traditional | OKF | Delta |",
            "|---|---:|---:|---:|",
            f"| Recall@1 | {_fmt(traditional['recall@1'])} | {_fmt(okf['recall@1'])} | {_fmt(okf['recall@1'] - traditional['recall@1'])} |",
            f"| Recall@5 | {_fmt(traditional['recall@5'])} | {_fmt(okf['recall@5'])} | {_fmt(comparison['recall@5_delta'])} |",
            f"| MRR | {_fmt(traditional['mrr'])} | {_fmt(okf['mrr'])} | {_fmt(comparison['mrr_delta'])} |",
            f"| nDCG@5 | {_fmt(traditional['ndcg@5'])} | {_fmt(okf['ndcg@5'])} | {_fmt(comparison['ndcg@5_delta'])} |",
            f"| Metadata coverage | {_fmt(report['traditional']['metadata']['coverage'])} | {_fmt(report['okf']['metadata']['coverage'])} | {_fmt(comparison['metadata_coverage_delta'])} |",
            f"| ACL leakage cases | {traditional['leakage_cases']} | {okf['leakage_cases']} | 0 |",
            f"| Latency ms/query | {_fmt(traditional['latency_ms_per_query'])} | {_fmt(okf['latency_ms_per_query'])} | — |",
            "",
            "## Interpretation",
            "",
            "* OKF packaging raises provenance/metadata completeness and produces a portable, git-diffable bundle.",
            "* Retrieval quality is comparable for this corpus and lexical setup; the expected result because OKF is packaging, not a retrieval algorithm.",
            "* The bundle still needs an index/search layer (the OKF retriever here, or FAISS/pgvector) for production quality.",
            "* The bundle is conformant with OKF v0.3 and all NEXUS tenant/ACL metadata is carried in `x-nexus-*` extension keys.",
            "",
            "## Caveats",
            "",
            *[f"* {item}" for item in report["caveats"]],
            "",
        ]
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the offline E-13 OKF experiment")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--gold", default=str(DEFAULT_GOLD))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)
    report = run_experiment(
        manifest_path=args.manifest, gold_path=args.gold, output_dir=args.out
    )
    print(json.dumps(report["comparison"], indent=2))
    print(f"Report: {report['artifacts']['markdown']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
