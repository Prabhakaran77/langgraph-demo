"""Shared helpers for the ten individual NEXUS Studio tool modules."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

from ..documents import serialize_chunk
from ..errors import PlaygroundValidationError

STEP_LABELS = [
    "Learn",
    "Configure",
    "Execute",
    "Visualize",
    "Compare",
    "Evaluate",
    "Debug",
    "Save",
]


def tool_meta(
    *,
    tool_id: str,
    label: str,
    tagline: str,
    description: str,
    icon: str,
    objectives: Sequence[str],
    concepts: Sequence[Mapping[str, str]],
    evidence_guide: Sequence[str],
    capabilities: Sequence[str],
    notes: Sequence[str],
    fields: Sequence[Mapping[str, Any]],
    defaults: Mapping[str, Any],
    presets: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    return {
        "id": tool_id,
        "label": label,
        "tagline": tagline,
        "description": description,
        "icon": icon,
        "category": "studio_tool",
        "step_labels": list(STEP_LABELS),
        "learn": {
            "objectives": list(objectives),
            "concepts": [dict(concept) for concept in concepts],
            "evidence_guide": list(evidence_guide),
        },
        "config_fields": [dict(item) for item in fields],
        "default_config": dict(defaults),
        "presets": [dict(preset) for preset in presets],
        "capabilities": list(capabilities),
        "notes": list(notes),
    }


def require_documents(documents: Any) -> Any:
    if documents is None:
        raise PlaygroundValidationError(
            "Document service is unavailable for this module."
        )
    return documents


def document_summaries(documents: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            "id": doc["id"],
            "filename": doc["filename"],
            "title": doc["title"],
            "source_type": doc.get("source_type"),
            "version": doc.get("version"),
            "synthetic": bool(doc.get("synthetic")),
        }
        for doc in documents
    ]


def hit_summaries(hits: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    return [serialize_chunk(hit) for hit in hits]


def text_of(document: Mapping[str, Any]) -> str:
    return str(document.get("text") or "")
