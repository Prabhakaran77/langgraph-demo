"""Evaluation Lab: real local datasets and offline evaluation execution."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..db import PROJECT_ROOT
from .errors import StudioBackendError

GOLD_SET_REL = "experiments/rag/gold_set_v1.json"
ANSWER_SET_REL = "experiments/eval/answer_cases_v1.json"


def _clip(value: Any, limit: int = 400) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _load_dataset(path: Path) -> Tuple[Optional[Mapping[str, Any]], str]:
    if not path.exists():
        return None, "Dataset file is missing from the repository."
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"Dataset could not be read ({type(exc).__name__})."
    if not isinstance(payload, Mapping):
        return None, "Dataset JSON must be an object."
    return payload, ""


def _gold_summary(
    project_root: Path,
) -> Dict[str, Any]:
    path = project_root / GOLD_SET_REL
    data, error = _load_dataset(path)
    if data is None:
        return {
            "available": False,
            "reason": error,
            "path": GOLD_SET_REL,
            "cases": [],
            "case_count": 0,
        }
    raw_cases = data.get("cases")
    cases: List[Dict[str, Any]] = []
    if isinstance(raw_cases, Sequence) and not isinstance(raw_cases, (str, bytes)):
        for item in raw_cases:
            if not isinstance(item, Mapping):
                continue
            expected: List[Dict[str, Any]] = []
            for entry in item.get("expected") or []:
                if not isinstance(entry, Mapping):
                    continue
                expected.append(
                    {
                        "document_id": str(entry.get("document_id") or ""),
                        "section": str(entry.get("section") or ""),
                        **(
                            {"page": entry.get("page")}
                            if isinstance(entry.get("page"), int)
                            else {}
                        ),
                    }
                )
            cases.append(
                {
                    "id": str(item.get("id") or ""),
                    "question": _clip(item.get("question"), 400),
                    "expected": expected,
                    "tags": [
                        str(tag) for tag in (item.get("tags") or []) if tag
                    ],
                    "forbidden_document_ids": [
                        str(doc)
                        for doc in (item.get("forbidden_document_ids") or [])
                        if doc
                    ],
                }
            )
    coverage = data.get("coverage")
    return {
        "available": True,
        "reason": "",
        "path": GOLD_SET_REL,
        "version": str(data.get("version") or ""),
        "dataset_id": str(data.get("dataset_id") or ""),
        "status": str(data.get("status") or ""),
        "labels_reviewed": bool(data.get("labels_reviewed", False)),
        "created": str(data.get("created") or ""),
        "manifest": str(data.get("manifest") or ""),
        "notes": _clip(data.get("notes"), 600),
        "coverage": dict(coverage) if isinstance(coverage, Mapping) else {},
        "case_count": len(cases),
        "cases": cases,
    }


def _answer_summary(project_root: Path) -> Dict[str, Any]:
    path = project_root / ANSWER_SET_REL
    data, error = _load_dataset(path)
    if data is None:
        return {
            "available": False,
            "reason": error,
            "path": ANSWER_SET_REL,
            "cases": [],
            "case_count": 0,
        }
    raw_cases = data.get("cases")
    cases: List[Dict[str, Any]] = []
    if isinstance(raw_cases, Sequence) and not isinstance(raw_cases, (str, bytes)):
        for item in raw_cases:
            if not isinstance(item, Mapping):
                continue
            cases.append(
                {
                    "question": _clip(item.get("question"), 300),
                    "answer_preview": _clip(item.get("answer"), 300),
                    "context_preview": _clip(item.get("context"), 300),
                    "expected_terms": [
                        str(term)
                        for term in (item.get("expected_terms") or [])
                        if term
                    ],
                }
            )
    return {
        "available": True,
        "reason": "",
        "path": ANSWER_SET_REL,
        "version": str(data.get("version") or ""),
        "notes": _clip(data.get("notes"), 400),
        "case_count": len(cases),
        "cases": cases,
    }


def inspect_datasets(project_root: Optional[Path] = None) -> Dict[str, Any]:
    root = Path(project_root) if project_root is not None else PROJECT_ROOT
    gold = _gold_summary(root)
    answers = _answer_summary(root)
    available = bool(gold["available"] or answers["available"])
    reasons = [
        part
        for part in (
            f"gold set: {gold['reason']}" if not gold["available"] else "",
            f"answer set: {answers['reason']}" if not answers["available"] else "",
        )
        if part
    ]
    return {
        "available": available,
        "reason": "; ".join(reasons),
        "gold_set": gold,
        "answer_cases": answers,
        "note": (
            "Datasets are read directly from repository JSON files; previews "
            "are clipped and no provider calls are made."
        ),
    }


def evaluation_report(runtime: Any, *, k: int = 4) -> Dict[str, Any]:
    platform = getattr(runtime, "platform", None)
    if platform is None:
        return {
            "available": False,
            "reason": "Platform evaluation services are not configured on this runtime.",
            "k": k,
        }
    try:
        report = platform.evaluation_report(k=k)
    except Exception as exc:  # noqa: BLE001 - injectable platform may fail
        raise StudioBackendError(
            f"Evaluation report failed ({type(exc).__name__})."
        ) from exc
    return {
        "available": True,
        "reason": "",
        **report,
        "k": k,
        "evidence": "offline-local",
        "live": False,
        "note": "Computed offline by the platform evaluator from local datasets.",
    }


def run_evaluation(runtime: Any, *, k: int = 4) -> Dict[str, Any]:
    platform = getattr(runtime, "platform", None)
    if platform is None:
        return {
            "available": False,
            "reason": "Platform evaluation services are not configured on this runtime.",
            "k": k,
        }
    started = time.perf_counter()
    try:
        report = platform.evaluation_report(k=k)
    except Exception as exc:  # noqa: BLE001 - report safe failure
        raise StudioBackendError(
            f"Evaluation run failed ({type(exc).__name__})."
        ) from exc
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    return {
        "available": True,
        "reason": "",
        **report,
        "k": k,
        "evidence": "offline-local",
        "live": False,
        "measured": {
            "duration_ms": duration_ms,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": "platform.evaluation_report",
            "k": k,
        },
    }
