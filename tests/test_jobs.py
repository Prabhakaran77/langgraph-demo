"""Durable job queue, retry/cancel/recovery, and HTTP integration tests."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from support_agent.platform.jobs import (
    JobConflict,
    JobManager,
    JobNotFound,
    JobTransientError,
    JobValidationError,
)
from support_agent.platform.services import build_platform_services
from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.models import RetrievalHit
from support_agent.rag.retrieval import InMemoryRetriever
from support_agent.web import AgentRuntime, create_app
from tests.conftest import TEST_ACCESS, TEST_ADMIN_ACCESS

OTHER_TENANT = RetrievalAccess(
    tenant_id="globex", principal_id="admin:globex", acl_tags=("admin", "employee")
)


class FakeClock:
    def __init__(self, now: float = 1_800_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _manager(db_path: Path, **kwargs: Any) -> JobManager:
    return JobManager(db_path, **kwargs)


def _register_echo(manager: JobManager) -> None:
    def echo(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
        context.heartbeat()
        return {
            "echo": payload.get("value"),
            "tenant_id": context.access.tenant_id,
            "progress": context.job.id,
        }

    manager.register("echo", echo)


def test_jobs_persist_and_are_idempotent_per_tenant(temp_db: Path) -> None:
    manager = _manager(temp_db)
    _register_echo(manager)

    first = manager.submit(
        "echo",
        {"value": 1},
        access=TEST_ADMIN_ACCESS,
        idempotency_key="req-1",
    )
    duplicate = manager.submit(
        "echo",
        {"value": 999},
        access=TEST_ADMIN_ACCESS,
        idempotency_key="req-1",
    )
    other = manager.submit(
        "echo",
        {"value": 2},
        access=OTHER_TENANT,
        idempotency_key="req-1",
    )
    assert first.id == duplicate.id
    assert first.payload == {"value": 1}
    assert other.id != first.id
    assert other.tenant_id == "globex"

    reopened = _manager(temp_db)
    _register_echo(reopened)
    stored = reopened.get(first.id, TEST_ADMIN_ACCESS)
    assert stored.status == "queued"
    assert stored.attempts == 0
    assert stored.idempotency_key == "req-1"

    with pytest.raises(JobNotFound):
        reopened.get(first.id, OTHER_TENANT)
    with pytest.raises(JobNotFound):
        reopened.cancel(first.id, OTHER_TENANT)
    assert [job.id for job in reopened.list(OTHER_TENANT)] == [other.id]
    assert [job.id for job in reopened.list(TEST_ADMIN_ACCESS)] == [first.id]


def test_job_executes_with_tenant_context_and_progress(temp_db: Path) -> None:
    manager = _manager(temp_db)
    _register_echo(manager)
    manager.submit("echo", {"value": "hi"}, access=TEST_ADMIN_ACCESS)

    executed = manager.run_pending(worker_id="test-worker")
    assert len(executed) == 1
    final = executed[0]
    assert final.status == "succeeded"
    assert final.attempts == 1
    assert final.result["echo"] == "hi"
    assert final.result["tenant_id"] == "demo"
    assert final.finished_at
    assert final.worker_id == "test-worker"

    summary = manager.summary(TEST_ADMIN_ACCESS)
    assert summary["counts"]["succeeded"] == 1
    assert manager.list(TEST_ADMIN_ACCESS, status="succeeded")


def test_failure_is_sanitized_and_operator_retry_succeeds(temp_db: Path) -> None:
    manager = _manager(temp_db)
    calls = {"count": 0}

    def flaky(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("backend unavailable\nwith details")
        return {"attempt": calls["count"]}

    manager.register("flaky", flaky)
    job = manager.submit("flaky", {}, access=TEST_ADMIN_ACCESS, max_attempts=3)
    failed = manager.run_pending()[0]
    assert failed.status == "failed"
    assert failed.error.startswith("RuntimeError:")
    assert "\n" not in failed.error
    assert failed.attempts == 1

    queued = manager.retry(job.id, TEST_ADMIN_ACCESS)
    assert queued.status == "queued"
    assert queued.error == ""
    done = manager.run_pending()[0]
    assert done.status == "succeeded"
    assert done.attempts == 2
    assert done.result == {"attempt": 2}


def test_retry_budget_and_invalid_transitions_are_rejected(temp_db: Path) -> None:
    manager = _manager(temp_db)

    def always_fail(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
        raise ValueError("nope")

    manager.register("always_fail", always_fail)
    job = manager.submit("always_fail", {}, access=TEST_ADMIN_ACCESS, max_attempts=1)
    manager.run_pending()
    with pytest.raises(JobConflict):
        manager.retry(job.id, TEST_ADMIN_ACCESS)

    def ok(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
        return {"ok": True}

    manager.register("ok", ok)
    done = manager.submit("ok", {}, access=TEST_ADMIN_ACCESS)
    manager.run_pending()
    with pytest.raises(JobConflict):
        manager.retry(done.id, TEST_ADMIN_ACCESS)
    with pytest.raises(JobConflict):
        manager.cancel(done.id, TEST_ADMIN_ACCESS)
    with pytest.raises(JobValidationError):
        manager.submit("ghost", {}, access=TEST_ADMIN_ACCESS)
    with pytest.raises(JobValidationError):
        manager.submit("ok", {"bad": object()}, access=TEST_ADMIN_ACCESS)
    with pytest.raises(JobValidationError):
        manager.list(TEST_ADMIN_ACCESS, status="bogus")


def test_transient_failure_requeues_until_retry_budget(temp_db: Path) -> None:
    clock = FakeClock()
    manager = _manager(temp_db, clock=clock)
    calls = {"count": 0}

    def transient(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
        calls["count"] += 1
        if calls["count"] < 2:
            raise JobTransientError("rate limited", retry_in=30)
        return {"attempt": calls["count"]}

    manager.register("transient", transient)
    job = manager.submit("transient", {}, access=TEST_ADMIN_ACCESS, max_attempts=2)
    first = manager.run_pending()[0]
    assert first.status == "queued"
    assert first.attempts == 1
    assert "rate limited" in first.error
    assert manager.run_pending() == []

    clock.now += 31
    second = manager.run_pending()[0]
    assert second.id == job.id
    assert second.status == "succeeded"
    assert second.attempts == 2


def test_transient_failure_exhausts_budget(temp_db: Path) -> None:
    clock = FakeClock()
    manager = _manager(temp_db, clock=clock)

    def always_transient(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
        raise JobTransientError("still unavailable", retry_in=0)

    manager.register("always_transient", always_transient)
    manager.submit(
        "always_transient", {}, access=TEST_ADMIN_ACCESS, max_attempts=1
    )
    failed = manager.run_pending()[0]
    assert failed.status == "failed"
    assert failed.attempts == 1
    assert "still unavailable" in failed.error


def test_queued_and_running_jobs_can_be_cancelled(temp_db: Path) -> None:
    manager = _manager(temp_db)
    _register_echo(manager)
    queued = manager.submit("echo", {}, access=TEST_ADMIN_ACCESS)
    cancelled = manager.cancel(queued.id, TEST_ADMIN_ACCESS)
    assert cancelled.status == "cancelled"
    assert cancelled.cancel_requested is True
    assert manager.run_pending() == []

    started = threading.Event()
    release = threading.Event()

    def blocking(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
        started.set()
        assert release.wait(timeout=5)
        context.check()
        return {"should_not": "finish"}

    manager.register("blocking", blocking)
    running_job = manager.submit("blocking", {}, access=TEST_ADMIN_ACCESS)
    thread = threading.Thread(target=manager.run_pending, daemon=True)
    thread.start()
    assert started.wait(timeout=5)
    requested = manager.cancel(running_job.id, TEST_ADMIN_ACCESS)
    assert requested.status == "running"
    assert requested.cancel_requested is True
    release.set()
    thread.join(timeout=5)
    final = manager.get(running_job.id, TEST_ADMIN_ACCESS)
    assert final.status == "cancelled"
    assert final.result == {}


def test_stale_worker_recovery_and_retry(temp_db: Path) -> None:
    clock = FakeClock()
    manager = _manager(temp_db, clock=clock)
    _register_echo(manager)
    job = manager.submit("echo", {"value": "recover"}, access=TEST_ADMIN_ACCESS)
    claimed = manager._claim_next("dead-worker")
    assert claimed is not None and claimed.status == "running"

    clock.now += 5
    assert manager.recover_stale(stale_after_seconds=10) == []
    recovered = manager.recover_stale(stale_after_seconds=1)
    assert [item.id for item in recovered] == [job.id]
    interrupted = manager.get(job.id, TEST_ADMIN_ACCESS)
    assert interrupted.status == "interrupted"
    assert "heartbeat" in interrupted.error

    manager.retry(job.id, TEST_ADMIN_ACCESS)
    done = manager.run_pending()[0]
    assert done.status == "succeeded"
    assert done.result["echo"] == "recover"


def test_background_worker_processes_and_stops(temp_db: Path) -> None:
    manager = _manager(temp_db, poll_seconds=0.05)
    _register_echo(manager)
    job = manager.submit("echo", {"value": "worker"}, access=TEST_ADMIN_ACCESS)
    assert manager.start_worker(name="test-jobs") is True
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            record = manager.get(job.id, TEST_ADMIN_ACCESS)
            if record.status == "succeeded":
                break
            time.sleep(0.05)
        assert manager.get(job.id, TEST_ADMIN_ACCESS).status == "succeeded"
    finally:
        assert manager.stop_worker() is True
    assert manager.worker_status()["running"] is False


def _client_and_services(temp_db: Path) -> tuple[TestClient, Any]:
    platform = build_platform_services(db_path=temp_db, discover_mcp=False)
    runtime = AgentRuntime(
        production_agent=object(), model_name="Offline", platform=platform
    )
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: TEST_ADMIN_ACCESS)
    )
    return client, platform


def test_job_http_api_is_admin_only_and_tenant_scoped(temp_db: Path) -> None:
    client, platform = _client_and_services(temp_db)

    submitted = client.post(
        "/api/platform/jobs",
        json={
            "kind": "evaluation",
            "payload": {"k": 3},
            "idempotency_key": "eval-1",
            "max_attempts": 2,
        },
    )
    assert submitted.status_code == 202
    job = submitted.json()
    assert job["status"] == "queued"
    again = client.post(
        "/api/platform/jobs",
        json={
            "kind": "evaluation",
            "payload": {"k": 3},
            "idempotency_key": "eval-1",
        },
    )
    assert again.json()["id"] == job["id"]

    assert (
        client.post(
            "/api/platform/jobs", json={"kind": "ghost", "payload": {}}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/platform/jobs", json={"kind": "evaluation", "payload": {}}
        ).status_code
        == 202
    )

    platform.jobs.run_pending()
    listing = client.get("/api/platform/jobs")
    assert listing.status_code == 200
    body = listing.json()
    assert len(body["items"]) == 2
    assert body["summary"]["counts"]["succeeded"] == 2
    assert "evaluation" in body["kinds"]

    detail = client.get(f"/api/platform/jobs/{job['id']}")
    assert detail.status_code == 200
    assert detail.json()["result"]["evidence"] == "offline-local"
    assert detail.json()["result"]["live"] is False
    assert client.get("/api/platform/jobs/missing").status_code == 404

    # Employee access is denied before tenant scoping is even considered.
    employee = TestClient(
        create_app(
            AgentRuntime(
                production_agent=object(),
                model_name="Offline",
                platform=platform,
            ),
            access_resolver=lambda request: TEST_ACCESS,
        )
    )
    assert employee.get("/api/platform/jobs").status_code == 403
    assert (
        employee.post(
            "/api/platform/jobs", json={"kind": "evaluation", "payload": {}}
        ).status_code
        == 403
    )

    # A different tenant sees nothing and cannot address the job id.
    globex = TestClient(
        create_app(
            AgentRuntime(
                production_agent=object(),
                model_name="Offline",
                platform=platform,
            ),
            access_resolver=lambda request: OTHER_TENANT,
        )
    )
    assert globex.get("/api/platform/jobs").json()["items"] == []
    assert globex.get(f"/api/platform/jobs/{job['id']}").status_code == 404
    assert (
        globex.post(f"/api/platform/jobs/{job['id']}/cancel").status_code == 404
    )


def test_evaluation_job_runs_the_real_offline_report(temp_db: Path) -> None:
    hit = RetrievalHit(
        chunk_id="c1",
        document_id="doc-vpn-windows",
        title="Windows VPN",
        version="1.0",
        content="Install the VPN client and approve the MFA prompt.",
        document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
        page=1,
        section="Installing the client",
        score=0.9,
        metadata={},
        backend="memory",
    )
    platform = build_platform_services(
        retriever=InMemoryRetriever([hit]),
        db_path=temp_db,
        discover_mcp=False,
    )
    job = platform.jobs.submit(
        "evaluation", {"k": 3}, access=TEST_ADMIN_ACCESS
    )
    final = platform.jobs.run_pending()[0]
    assert final.id == job.id
    assert final.status == "succeeded"
    result = final.result
    assert result["evidence"] == "offline-local"
    assert result["live"] is False
    assert result["report"]["gold_version"] == "rag-gold-v1"
    assert "release_gate" in result["report"]
    assert result["report"]["retrieval"]["k"] == 3


def test_ingestion_job_dry_run_and_live_fail_closed(
    temp_db: Path, tmp_path: Path
) -> None:
    platform = build_platform_services(db_path=temp_db, discover_mcp=False)
    report_dir = tmp_path / "ingestion-reports"
    job = platform.jobs.submit(
        "ingestion",
        {"dry_run": True, "report_dir": str(report_dir)},
        access=TEST_ADMIN_ACCESS,
    )
    final = platform.jobs.run_pending()[0]
    assert final.id == job.id
    assert final.status == "succeeded"
    report = final.result["report"]
    assert report["status"] == "dry_run"
    assert report["document_count"] > 0
    assert report["chunk_count"] > 0
    assert final.result["live"] is False
    assert list(report_dir.glob("ing_*.json"))

    live = platform.jobs.submit(
        "ingestion",
        {"dry_run": False},
        access=TEST_ADMIN_ACCESS,
    )
    failed = platform.jobs.run_pending()[0]
    assert failed.id == live.id
    assert failed.status == "failed"
    assert "requires a configured pgvector store" in failed.error


def test_http_cancel_and_retry_paths(temp_db: Path) -> None:
    client, platform = _client_and_services(temp_db)

    def fail_once(payload: Dict[str, Any], context: Any) -> Dict[str, Any]:
        if context.job.attempts == 1:
            raise RuntimeError("first attempt fails")
        return {"retried": True}

    platform.jobs.register("retryable", fail_once)
    job = client.post(
        "/api/platform/jobs", json={"kind": "retryable", "payload": {}}
    ).json()
    platform.jobs.run_pending()
    assert client.get(f"/api/platform/jobs/{job['id']}").json()["status"] == "failed"

    retried = client.post(f"/api/platform/jobs/{job['id']}/retry", json={})
    assert retried.status_code == 200
    assert retried.json()["status"] == "queued"
    platform.jobs.run_pending()
    assert (
        client.get(f"/api/platform/jobs/{job['id']}").json()["status"]
        == "succeeded"
    )
    assert (
        client.post(f"/api/platform/jobs/{job['id']}/cancel").status_code == 409
    )

    pending = client.post(
        "/api/platform/jobs", json={"kind": "retryable", "payload": {}}
    ).json()
    cancelled = client.post(f"/api/platform/jobs/{pending['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert (
        client.post(f"/api/platform/jobs/{pending['id']}/retry").status_code
        == 200
    )
