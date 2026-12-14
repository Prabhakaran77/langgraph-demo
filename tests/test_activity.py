"""Unit tests for the public activity event contract."""

from __future__ import annotations

from support_agent.activity import ACTIVITY_SCHEMA_VERSION, activity_from_timeline


def test_activity_from_timeline_is_versioned_and_correlated() -> None:
    timeline = [
        {
            "id": "tl-1",
            "phase": "tool",
            "label": "Searching Knowledge Base",
            "detail": "Query: VPN install",
            "status": "success",
            "kind": "tool",
            "timestamp": "2026-12-12T00:00:00+00:00",
            "tool": "search_vpn_knowledge_base",
        }
    ]

    events = activity_from_timeline(
        timeline, request_id="req_test", turn_id="turn_test"
    )

    assert ACTIVITY_SCHEMA_VERSION == "1.0"
    assert len(events) == 1
    event = events[0]
    assert event["schema_version"] == "1.0"
    assert event["id"] == "tl-1"
    assert event["request_id"] == "req_test"
    assert event["turn_id"] == "turn_test"
    assert event["phase"] == "tool"
    assert event["label"] == "Searching Knowledge Base"
    assert event["status"] == "success"
    assert event["metadata"] == {"tool": "search_vpn_knowledge_base"}


def test_activity_from_timeline_handles_empty_and_partial_entries() -> None:
    assert activity_from_timeline([]) == []

    events = activity_from_timeline([{"phase": "planning"}])

    assert events[0]["label"] == ""
    assert events[0]["status"] == "running"
    assert events[0]["kind"] == "status"
    assert events[0]["request_id"] == ""
