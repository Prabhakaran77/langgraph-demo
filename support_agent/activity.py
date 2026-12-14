"""Machine-readable activity events derived from the UI timeline.

The timeline has always been structured; this module makes the contract explicit
and versioned so the React client, tests, and future trace exporters can consume
the same events without scraping labels.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

from pydantic import BaseModel, Field

ACTIVITY_SCHEMA_VERSION = "1.0"


class ActivityEvent(BaseModel):
    """One observable step in a turn."""

    schema_version: str = ACTIVITY_SCHEMA_VERSION
    id: str
    request_id: str = ""
    turn_id: str = ""
    phase: str
    label: str
    detail: str = ""
    status: str
    kind: str = "status"
    timestamp: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


def activity_from_timeline(
    timeline: Iterable[Dict[str, Any]],
    *,
    request_id: str = "",
    turn_id: str = "",
) -> List[Dict[str, Any]]:
    """Convert recorder timeline entries into public activity events.

    Only the documented public timeline fields are exposed.  Arbitrary entries
    added to the internal timeline are never copied into public metadata.
    """

    events: List[Dict[str, Any]] = []
    for entry in timeline:
        metadata: Dict[str, Any] = {}
        tool = entry.get("tool")
        if isinstance(tool, str) and tool:
            metadata["tool"] = tool
        attempt = entry.get("attempt")
        if attempt is not None:
            try:
                metadata["attempt"] = max(0, int(attempt))
            except (TypeError, ValueError):
                pass
        event = ActivityEvent(
            id=str(entry.get("id") or ""),
            request_id=request_id,
            turn_id=turn_id,
            phase=str(entry.get("phase") or "status"),
            label=str(entry.get("label") or ""),
            detail=str(entry.get("detail") or "")[:500],
            status=str(entry.get("status") or "running"),
            kind=str(entry.get("kind") or "status"),
            timestamp=str(entry.get("timestamp") or ""),
            metadata=metadata,
        )
        events.append(event.model_dump())
    return events
