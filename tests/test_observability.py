"""Unit tests for request/turn correlation and usage telemetry."""

from __future__ import annotations

import logging

from support_agent.observability import (
    TurnTimer,
    log_turn_event,
    new_request_id,
    new_turn_id,
    summarize_tool_records,
    usage_totals,
)
from support_agent.tracing import run_config


def test_ids_are_prefixed_and_unique():
    assert new_request_id().startswith("req_")
    assert new_turn_id().startswith("turn_")
    assert new_request_id() != new_request_id()
    assert new_turn_id() != new_turn_id()


def test_usage_totals_aggregates_multiple_models():
    usage = {
        "gemini-flash": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        "gemini-embed": {"input_tokens": 7, "output_tokens": 0, "total_tokens": 7},
    }
    assert usage_totals(usage) == {
        "input_tokens": 17,
        "output_tokens": 5,
        "total_tokens": 22,
    }
    assert usage_totals(None) == {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
    }


def test_turn_event_log_is_structured(caplog):
    caplog.set_level(logging.INFO, logger="nexus.observability")
    timer = TurnTimer()
    record = log_turn_event(
        request_id="req_test",
        turn_id="turn_test",
        session_id="session-1",
        status="verified",
        latency_ms=timer.elapsed_ms,
        model="test-model",
        tool_calls=2,
        score=95,
        tokens={"model": {"input_tokens": 4, "output_tokens": 6, "total_tokens": 10}},
        metadata={"tool_stats": {"failed": 0}},
    )

    assert record["event"] == "turn_completed"
    assert record["request_id"] == "req_test"
    assert record["turn_id"] == "turn_test"
    assert record["input_tokens"] == 4
    assert record["output_tokens"] == 6
    assert record["total_tokens"] == 10
    assert record["score"] == 95
    assert "req_test" in caplog.text
    assert "turn_test" in caplog.text


def test_summarize_tool_records_counts_outcomes():
    stats = summarize_tool_records(
        [
            {"success": True},
            {"success": False, "blocked": True},
            {"success": True, "skipped_duplicate": True},
        ]
    )
    assert stats == {"calls": 3, "failures": 1, "blocked": 1, "duplicates": 1}


def test_run_config_carries_correlation_ids_and_callbacks():
    callback = object()
    config = run_config(
        run_name="test-observability",
        request_id="req_config",
        turn_id="turn_config",
        callbacks=[callback],
    )
    assert config["metadata"]["request_id"] == "req_config"
    assert config["metadata"]["turn_id"] == "turn_config"
    assert config["callbacks"] == [callback]
