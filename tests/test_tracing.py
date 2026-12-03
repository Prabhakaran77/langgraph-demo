"""LangSmith tracing must be optional and never break the application."""

from __future__ import annotations

from support_agent.tracing import (
    annotate_run,
    configure_langsmith,
    langsmith_status,
    run_config,
)


def test_tracing_works_when_not_configured(monkeypatch):
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)
    monkeypatch.delenv("LANGCHAIN_PROJECT", raising=False)

    status = configure_langsmith()
    assert status["enabled"] is False
    assert langsmith_status()["enabled"] is False

    config = run_config(run_name="offline-test")
    assert config["run_name"] == "offline-test"
    assert config["metadata"]["langsmith_configured"] is False
    # Must be a no-op without a trace.
    annotate_run(component="test")


def test_tracing_status_and_run_metadata_when_configured(monkeypatch):
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    monkeypatch.setenv("LANGCHAIN_API_KEY", "test-key")
    monkeypatch.delenv("LANGCHAIN_PROJECT", raising=False)

    status = configure_langsmith()
    assert status["enabled"] is True
    assert status["api_key_configured"] is True
    assert status["project"] == "vpn-support-agent"

    config = run_config(run_name="traced-test", session="demo")
    assert config["metadata"]["langsmith_configured"] is True
    assert config["metadata"]["session"] == "demo"
    assert config["metadata"]["langsmith_project"] == "vpn-support-agent"
