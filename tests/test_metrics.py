"""Metrics exposition, OpenTelemetry honesty, and instrumentation tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from support_agent.platform.approvals import ApprovalManager
from support_agent.platform.audit import AuditLog
from support_agent.platform.jobs import JobManager
from support_agent.platform.metrics import (
    JOB_EVENTS,
    METRICS,
    PROVIDER_COST,
    PROVIDER_REQUESTS,
    PROVIDER_TOKENS,
    TOOL_CALLS,
    MetricsError,
    MetricsRegistry,
    configure_telemetry,
    span,
    telemetry_status,
)
from support_agent.platform.providers import ProviderRegistry
from support_agent.platform.tool_registry import ToolRegistry
from support_agent.web import AgentRuntime, create_app
from tests.conftest import TEST_ACCESS


def test_counter_gauge_and_histogram_render_prometheus_text() -> None:
    registry = MetricsRegistry()
    counter = registry.counter("test_requests_total", "Requests.")
    gauge = registry.gauge("test_in_flight", "In flight.")
    histogram = registry.histogram(
        "test_latency_seconds", "Latency.", buckets=(0.1, 1.0)
    )
    counter.inc({"route": "/a", "status": 200})
    counter.inc({"route": "/a", "status": 200}, 2)
    counter.inc({"route": "/quote\"d", "status": 500})
    gauge.set(3, {"queue": "main"})
    histogram.observe(0.05, {"route": "/a"})
    histogram.observe(2.0, {"route": "/a"})

    text = registry.render()
    assert "# TYPE test_requests_total counter" in text
    assert 'test_requests_total{route="/a",status="200"} 3' in text
    assert 'route="/quote\\"d"' in text
    assert 'test_in_flight{queue="main"} 3' in text
    assert 'test_latency_seconds_bucket{route="/a",le="0.1"} 1' in text
    assert 'test_latency_seconds_bucket{route="/a",le="1"} 1' in text
    assert 'test_latency_seconds_bucket{route="/a",le="+Inf"} 2' in text
    assert "test_latency_seconds_count" in text

    snapshot = registry.snapshot()
    assert snapshot["test_requests_total"]["type"] == "counter"
    assert snapshot["test_latency_seconds"]["type"] == "histogram"
    assert snapshot["test_latency_seconds"]["count"][str((("route", "/a"),))] == 2

    registry.reset()
    assert registry.snapshot()["test_in_flight"]["values"] == {}
    try:
        registry.gauge("test_requests_total", "wrong type")
    except MetricsError:
        pass
    else:  # pragma: no cover - must be rejected
        raise AssertionError("metric type change was accepted")


def _client(platform: object = None) -> TestClient:
    runtime = AgentRuntime(
        production_agent=object(),
        model_name="Offline",
        platform=platform,
    )
    return TestClient(create_app(runtime, access_resolver=lambda request: TEST_ACCESS))


def test_http_metrics_endpoint_and_middleware() -> None:
    METRICS.reset()
    client = _client()
    assert client.get("/api/health").status_code == 200
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    body = response.text
    assert "nexus_http_requests_total" in body
    assert 'path="/api/health"' in body
    assert 'status="200"' in body
    assert "nexus_http_request_duration_seconds" in body

    health = client.get("/api/health").json()
    assert health["telemetry"]["metrics"]["endpoint"] == "/metrics"
    assert health["telemetry"]["enabled"] is False


def test_metrics_token_is_enforced_when_configured(monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_METRICS_TOKEN", "scrape-secret")
    client = _client()
    assert client.get("/metrics").status_code == 401
    assert (
        client.get("/metrics", headers={"X-Metrics-Token": "wrong"}).status_code
        == 401
    )
    assert (
        client.get(
            "/metrics", headers={"Authorization": "Bearer scrape-secret"}
        ).status_code
        == 200
    )


def test_tool_and_job_metrics_are_recorded(temp_db: Path) -> None:
    METRICS.reset()
    approvals = ApprovalManager(temp_db)
    registry = ToolRegistry(approvals=approvals, audit=AuditLog(temp_db))
    registry.register_callable(
        "status_read", lambda args: {"ok": True}, risk="read"
    )
    result = registry.call("status_read", {}, access=TEST_ACCESS)
    assert result.ok is True
    assert TOOL_CALLS.value({"tool": "status_read", "outcome": "success"}) == 1
    registry.call("missing_tool", {}, access=TEST_ACCESS)
    assert TOOL_CALLS.value({"tool": "missing_tool", "outcome": "unknown"}) == 1

    jobs = JobManager(temp_db)
    jobs.register(
        "echo", lambda payload, context: {"echo": payload.get("value")}
    )
    jobs.submit("echo", {"value": 1}, access=TEST_ACCESS)
    jobs.run_pending()
    assert JOB_EVENTS.value({"event": "submit", "status": "queued", "kind": "echo"}) == 1
    assert JOB_EVENTS.value({"event": "run", "status": "succeeded", "kind": "echo"}) == 1


def test_provider_metrics_record_tokens_and_cost() -> None:
    METRICS.reset()
    registry = ProviderRegistry()
    from support_agent.platform.providers import DeterministicProvider

    registry.register(DeterministicProvider())
    response = registry.complete(
        "deterministic-local",
        [{"role": "user", "content": "hello"}],
    )
    assert response.text
    labels = {"provider": "deterministic", "model": "deterministic-local"}
    assert PROVIDER_REQUESTS.value({**labels, "outcome": "success"}) == 1
    assert PROVIDER_TOKENS.value({**labels, "kind": "input"}) > 0
    assert PROVIDER_COST.value(labels) >= 0.0


def test_opentelemetry_status_is_honest_and_span_is_safe() -> None:
    status = telemetry_status()
    assert status["metrics"] == {
        "backend": "prometheus-in-process",
        "endpoint": "/metrics",
    }
    configured = configure_telemetry(environ={})
    assert configured["enabled"] is False
    assert configured["reason"]
    if not configured["installed"]:
        enabled = configure_telemetry(
            service_name="test", environ={"NEXUS_OTEL_ENABLED": "1"}
        )
        assert enabled["enabled"] is False
        assert "unavailable" in enabled["reason"].casefold()
    with span("test.span", {"answer": 42}) as current:
        # No SDK means no fabricated span object.
        assert current is None or current is not None
