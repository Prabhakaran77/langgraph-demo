"""Gold-set validation and retrieval metrics for M4/E-04.

The metrics are deterministic and work with any ``SearchRetriever``. Live
experiments must supply a pgvector retriever with rotated Gemini credentials;
offline tests use ``InMemoryRetriever``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence

from support_agent.rag.access import RetrievalAccess
from support_agent.rag.manifest import Manifest
from support_agent.rag.models import RetrievalHit
from support_agent.rag.retrieval import SearchRetriever

DEFAULT_KS = (1, 3, 5, 10)
EXPECTED_CASES = 30


def load_gold_set(path: str | Path) -> Dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("gold set must be a JSON object")
    return payload


def validate_gold_set(
    payload: Mapping[str, Any],
    manifest: Manifest,
    *,
    expected_cases: int = EXPECTED_CASES,
) -> List[str]:
    """Return human-readable validation errors; an empty list means valid."""

    errors: List[str] = []
    cases = payload.get("cases")
    if not isinstance(cases, list):
        return ["cases must be a list"]
    if len(cases) != expected_cases:
        errors.append(
            f"expected {expected_cases} cases, found {len(cases)}"
        )
    if not payload.get("version"):
        errors.append("version is required")
    if not payload.get("dataset_id"):
        errors.append("dataset_id is required")

    document_ids = {document.id for document in manifest.documents}
    seen: set[str] = set()
    for index, case in enumerate(cases):
        field = f"cases[{index}]"
        if not isinstance(case, Mapping):
            errors.append(f"{field} must be an object")
            continue
        case_id = str(case.get("id") or "")
        if not case_id:
            errors.append(f"{field}.id is required")
        elif case_id in seen:
            errors.append(f"duplicate case id: {case_id}")
        seen.add(case_id)
        if not str(case.get("question") or "").strip():
            errors.append(f"{field}.question is required")
        if not isinstance(case.get("tags"), list):
            errors.append(f"{field}.tags must be a list")

        expected = case.get("expected")
        if not isinstance(expected, list):
            errors.append(f"{field}.expected must be a list")
            expected = []
        for j, label in enumerate(expected):
            label_field = f"{field}.expected[{j}]"
            if not isinstance(label, Mapping):
                errors.append(f"{label_field} must be an object")
                continue
            document_id = str(label.get("document_id") or "")
            if document_id not in document_ids:
                errors.append(
                    f"{label_field}.document_id is not in the manifest: "
                    f"{document_id!r}"
                )
            if not str(label.get("section") or "").strip():
                errors.append(f"{label_field}.section is required")
            page = label.get("page")
            if page is not None and (
                not isinstance(page, int) or page <= 0
            ):
                errors.append(f"{label_field}.page must be a positive integer")

        forbidden = case.get("forbidden_document_ids") or []
        if not isinstance(forbidden, list):
            errors.append(f"{field}.forbidden_document_ids must be a list")
            forbidden = []
        for document_id in forbidden:
            if document_id not in document_ids:
                errors.append(
                    f"{field}.forbidden_document_ids references an unknown "
                    f"document: {document_id!r}"
                )
        if forbidden and expected:
            errors.append(
                f"{field} cannot require and forbid the same evidence"
            )
    return errors


def _normalize(value: str) -> str:
    return " ".join(str(value or "").casefold().split())


def hit_matches(hit: RetrievalHit, expected: Mapping[str, Any]) -> bool:
    if hit.document_id != expected.get("document_id"):
        return False
    section = _normalize(expected.get("section") or "")
    if section and section not in _normalize(hit.section):
        return False
    page = expected.get("page")
    if page is not None and hit.page != page:
        return False
    return True


def _first_relevant_rank(
    hits: Sequence[RetrievalHit], expected: Sequence[Mapping[str, Any]]
) -> int:
    for rank, hit in enumerate(hits, start=1):
        if any(hit_matches(hit, label) for label in expected):
            return rank
    return 0


def _ndcg(
    hits: Sequence[RetrievalHit],
    expected: Sequence[Mapping[str, Any]],
    k: int,
) -> float:
    flags = [
        1.0 if any(hit_matches(hit, label) for label in expected) else 0.0
        for hit in hits[:k]
    ]
    if not flags:
        return 0.0
    dcg = sum(flag / math.log2(index + 2) for index, flag in enumerate(flags))
    ideal_count = min(len(expected), len(flags))
    ideal = sum(1.0 / math.log2(index + 2) for index in range(ideal_count))
    return dcg / ideal if ideal else 0.0


def evaluate_retriever(
    retriever: SearchRetriever,
    gold_set: Mapping[str, Any],
    *,
    access: RetrievalAccess,
    ks: Iterable[int] = DEFAULT_KS,
) -> Dict[str, Any]:
    """Run the gold set and return recall, MRR, nDCG, precision, and leakage.

    ``access`` is mandatory: metrics must never run under an implicit or
    anonymous tenant/ACL identity.
    """

    cutoffs = sorted({int(k) for k in ks})
    max_k = max(cutoffs)
    cases = gold_set.get("cases") or []
    rows: List[Dict[str, Any]] = []
    positive = 0

    for case in cases:
        expected = case.get("expected") or []
        forbidden = set(case.get("forbidden_document_ids") or [])
        result = retriever.search(
            str(case.get("question") or ""),
            access=access,
            k=max_k,
        )
        hits = list(result.hits)
        forbidden_hits = [
            hit.chunk_id for hit in hits if hit.document_id in forbidden
        ]
        row: Dict[str, Any] = {
            "id": case.get("id"),
            "question": case.get("question"),
            "backend": getattr(
                retriever, "last_backend", getattr(retriever, "backend", "")
            ),
            "hit_count": len(hits),
            "zero_hit": not hits,
            "leakage": bool(forbidden_hits),
            "forbidden_hit_ids": forbidden_hits,
            "top_hits": [
                {
                    "chunk_id": hit.chunk_id,
                    "document_id": hit.document_id,
                    "section": hit.section,
                    "page": hit.page,
                    "score": hit.score,
                }
                for hit in hits[:max_k]
            ],
        }
        if expected:
            positive += 1
            rank = _first_relevant_rank(hits, expected)
            row["first_relevant_rank"] = rank
            row["reciprocal_rank"] = round(1.0 / rank, 4) if rank else 0.0
            for k in cutoffs:
                row[f"recall@{k}"] = 1.0 if 0 < rank <= k else 0.0
            row["ndcg@5"] = round(_ndcg(hits, expected, 5), 4)
            relevant = sum(
                1
                for hit in hits[:max_k]
                if any(hit_matches(hit, label) for label in expected)
            )
            row["context_precision"] = round(
                relevant / len(hits[:max_k]), 4
            ) if hits else 0.0
        rows.append(row)

    positives = [row for row in rows if "reciprocal_rank" in row]
    summary: Dict[str, Any] = {
        "backend": getattr(
            retriever, "last_backend", getattr(retriever, "backend", "")
        ),
        "cases": len(rows),
        "positive_cases": positive,
        "negative_cases": len(rows) - positive,
        "leakage_cases": sum(1 for row in rows if row["leakage"]),
        "zero_hit_rate": round(
            sum(1 for row in rows if row["zero_hit"]) / len(rows), 4
        ) if rows else 0.0,
        "mrr": round(
            sum(row["reciprocal_rank"] for row in positives) / positive, 4
        ) if positive else 0.0,
        "ndcg@5": round(
            sum(row["ndcg@5"] for row in positives) / positive, 4
        ) if positive else 0.0,
        "context_precision": round(
            sum(row["context_precision"] for row in positives) / positive, 4
        ) if positive else 0.0,
        "cases_detail": rows,
    }
    for k in cutoffs:
        summary[f"recall@{k}"] = round(
            sum(row[f"recall@{k}"] for row in positives) / positive, 4
        ) if positive else 0.0
    return summary
