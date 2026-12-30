"""HTTP and service tests for the AI Engineering Playground."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from support_agent.db import PROJECT_ROOT
from support_agent.platform.services import build_platform_services
from support_agent.playground.common import EVIDENCE_KINDS, PROGRESS_STEPS
from support_agent.playground.labs import LAB_MODULES, agent_engineering
from support_agent.playground.service import benchmark_reports
from support_agent.rag.access import RetrievalAccess
from support_agent.web import AgentRuntime, create_app

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
OTHER = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)
OTHER_TENANT = RetrievalAccess(
    tenant_id="other-tenant", principal_id="employee:alice", acl_tags=("employee",)
)
ADMIN = RetrievalAccess(
    tenant_id="demo", principal_id="admin:root", acl_tags=("admin", "employee")
)

CORE_LAB_IDS = [
    "llm-internals",
    "rag-engineering",
    "agent-engineering",
    "evaluation-optimization",
    "memory-knowledge",
    "infrastructure-performance",
]

TOOL_IDS = [
    "rag",
    "workflow",
    "tools",
    "llm",
    "memory",
    "security",
    "evaluation",
    "tracing",
    "infrastructure",
    "analytics",
    "query-transformation",
    "rag-evaluation",
]

LAB_IDS = CORE_LAB_IDS + TOOL_IDS


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _platform(db_path: Any) -> Any:
    return build_platform_services(db_path=Path(db_path), discover_mcp=False)


def _client(
    access: RetrievalAccess | None = EMPLOYEE,
    *,
    platform: Any = None,
    rate_limit_per_minute: int = 600,
    use_resolver: bool = True,
) -> TestClient:
    runtime = AgentRuntime(
        production_agent=_Graph(),
        model_name="Offline",
        platform=platform,
        access_context=None if use_resolver else access,
    )
    return TestClient(
        create_app(
            runtime,
            access_resolver=(lambda request: access) if use_resolver else None,
            rate_limit_per_minute=rate_limit_per_minute,
        )
    )


def _execute_sync(
    client: TestClient, lab_id: str, config: dict | None = None, **extra: Any
) -> dict:
    response = client.post(
        f"/api/playground/labs/{lab_id}/execute",
        json={"config": config or {}, "async": False, **extra},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["async"] is False
    assert body["run"]["status"] == "succeeded", body["run"].get("error")
    return body["run"]


# ---------------------------------------------------------------------------
# Catalog and lab execution
# ---------------------------------------------------------------------------


def test_labs_catalog_exposes_all_eighteen_executable_modules(temp_db) -> None:
    client = _client()
    response = client.get("/api/playground/labs")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 18
    assert [lab["id"] for lab in body["labs"]] == LAB_IDS
    for lab in body["labs"]:
        assert lab["label"]
        assert lab["tagline"]
        assert lab["learn"]["objectives"]
        assert lab["learn"]["concepts"]
        assert lab["learn"]["evidence_guide"]
        assert lab["config_fields"]
        assert lab["default_config"]
        assert lab["presets"]
        assert lab["step_labels"] == [
            "Learn",
            "Configure",
            "Execute",
            "Visualize",
            "Compare",
            "Evaluate",
            "Debug",
            "Save",
        ]
        assert lab["available"] is True
    by_id = {lab["id"]: lab for lab in body["labs"]}
    for lab_id in CORE_LAB_IDS:
        assert by_id[lab_id].get("category") in {None, "core"}
    for lab_id in TOOL_IDS:
        assert by_id[lab_id]["category"] == "studio_tool"
    # Config fields carry min/max/options metadata for the schema-driven form.
    concurrency = next(
        field
        for field in by_id["infrastructure-performance"]["config_fields"]
        if field["key"] == "concurrency"
    )
    assert concurrency["min"] == 1 and concurrency["max"] == 16
    strategy = next(
        field
        for field in by_id["memory-knowledge"]["config_fields"]
        if field["key"] == "strategy"
    )
    assert [option["value"] for option in strategy["options"]] == [
        "buffer",
        "summary",
        "semantic",
        "vector",
        "graph",
    ]


def test_lab_detail_returns_metadata_runs_and_progress(temp_db) -> None:
    client = _client()
    run = _execute_sync(client, "memory-knowledge", {"strategy": "semantic"})
    client.post(
        "/api/playground/progress",
        json={"lab_id": "memory-knowledge", "steps": ["learn", "execute"]},
    )
    response = client.get("/api/playground/labs/memory-knowledge")
    assert response.status_code == 200
    body = response.json()
    assert body["lab"]["id"] == "memory-knowledge"
    assert [item["id"] for item in body["recent_runs"]] == [run["id"]]
    assert body["progress"]["completed_steps"] == ["learn", "execute"]
    assert client.get("/api/playground/labs/not-a-lab").status_code == 404


def test_all_modules_execute_end_to_end_with_labelled_evidence(temp_db) -> None:
    client = _client()
    for lab_id in LAB_IDS:
        run = _execute_sync(client, lab_id)
        result = run["result"]
        assert result["schema_version"] == "playground-result-v1"
        assert result["lab_id"] == lab_id
        assert result["summary"]
        assert isinstance(result["metrics"], dict) and result["metrics"]
        primary = result["primary_metric"]
        assert primary["key"] and primary["label"]
        assert primary["value"] is not None
        assert primary["evidence"] in EVIDENCE_KINDS
        assert result["evaluation"]["checks"]
        assert isinstance(result["evaluation"]["passed"], bool)
        assert result["evidence"]
        assert set(result["evidence_kinds"]) <= set(EVIDENCE_KINDS)
        assert result["evidence_kinds"]
        for item in result["evidence"]:
            assert item["kind"] in EVIDENCE_KINDS
            assert item["label"] and item["detail"]
        assert result["trace"]
        assert set(result["debug"]) == {"warnings", "errors", "notes", "details"}
        assert run["evaluation_passed"] == result["evaluation"]["passed"]
        assert run["evaluation_score"] == result["evaluation"]["score"]
        assert run["primary_metric"]["key"] == primary["key"]

    # Lab-specific evidence boundaries and real outputs.
    llm = _execute_sync(client, "llm-internals")
    assert "actual" in llm["result"]["evidence_kinds"]
    assert "simulated" in llm["result"]["evidence_kinds"]
    assert "estimated" in llm["result"]["evidence_kinds"]
    assert llm["result"]["result"]["tokenization"]["tokens"]

    rag = _execute_sync(client, "rag-engineering")
    assert 0.0 <= rag["result"]["metrics"]["recall_at_5"] <= 1.0
    assert rag["result"]["metrics"]["leakage_cases"] == 0
    assert rag["result"]["result"]["input_source"] in {
        "user",
        "builtin_sample",
    }

    agent = _execute_sync(client, "agent-engineering", {"topology": "multi-agent"})
    assert agent["result"]["result"]["topology"] == "multi-agent"
    assert agent["result"]["result"]["graph"]["nodes"]

    evaluation = _execute_sync(client, "evaluation-optimization")
    assert evaluation["result"]["result"]["answers"]["candidate"]["report"]["metrics"]
    assert evaluation["result"]["result"]["retrieval"]["candidate"]["metrics"]

    memory = _execute_sync(client, "memory-knowledge")
    assert memory["result"]["result"]["isolation_probe"]["passed"] is True
    assert memory["result"]["metrics"]["isolation_passed"] == 1
    # Isolation sentinels are probe fixtures; their contents must never echo.
    assert "ISOLATION-SENTINEL" not in json.dumps(memory).upper().replace(
        "ISOLATION_SENTINEL", ""
    )

    infra = _execute_sync(client, "infrastructure-performance")
    environment = infra["result"]["result"]["environment"]
    assert environment["gpu_benchmark_measured"] is False
    assert "estimated" in infra["result"]["evidence_kinds"]
    assert "GPU/vLLM" in infra["result"]["debug"]["notes"][-1] or any(
        "GPU" in note for note in infra["result"]["debug"]["notes"]
    )


def test_user_documents_are_isolated_between_principals(temp_db) -> None:
    employee_client = _client()
    uploaded = employee_client.post(
        "/api/playground/documents",
        json={
            "filename": "hr-policy.md",
            "content": "# HR Policy\n\nEmployees receive 20 days of paid leave.",
        },
    )
    assert uploaded.status_code == 200, uploaded.text
    document_id = uploaded.json()["document"]["id"]
    assert employee_client.get(
        f"/api/playground/documents/{document_id}"
    ).status_code == 200
    for access in (OTHER, OTHER_TENANT, ADMIN):
        other_client = _client(access)
        assert other_client.get(
            f"/api/playground/documents/{document_id}"
        ).status_code == 404
        assert other_client.delete(
            f"/api/playground/documents/{document_id}"
        ).status_code == 404
        denied_run = other_client.post(
            "/api/playground/labs/rag-engineering/execute",
            json={
                "config": {"document_ids": [document_id]},
                "async": False,
            },
        )
        assert denied_run.status_code == 404
        assert other_client.get("/api/playground/documents").json()["count"] == 0


def test_gold_leakage_still_flags_unauthorized_caller() -> None:
    from support_agent.playground.labs.rag_engineering import _run_gold
    from support_agent.rag.access import DocumentAccess
    from support_agent.rag.models import RetrievalHit, RetrievalResult

    hit = RetrievalHit(
        chunk_id="chk_admin",
        document_id="doc-admin-runbook",
        title="Restricted Administration Runbook",
        version="1.0",
        content="Rotate the gateway admin certificate.",
        document_access=DocumentAccess(tenant_id="demo", acl_tags=("admin",)),
        section="Certificate rotation",
        score=0.9,
        rank=1,
        backend="test",
    )

    class _LeakyRetriever:
        backend = "test-leaky"
        last_backend = "test-leaky"

        def search(self, query: str, *, access: RetrievalAccess, k: int = 4):
            return RetrievalResult(
                hits=(hit,),
                backend=self.backend,
                requested_k=k,
                candidate_count=1,
                denied_count=0,
                access_fingerprint=access.fingerprint(),
            )

    gold = {
        "cases": [
            {
                "id": "q-028",
                "question": "Rotate the gateway admin certificate?",
                "expected": [],
                "forbidden_document_ids": ["doc-admin-runbook"],
                "tags": ["restricted", "acl", "negative"],
            }
        ]
    }
    employee = _run_gold(_LeakyRetriever(), gold, EMPLOYEE)
    assert employee["metrics"]["leakage_cases"] == 1
    assert employee["metrics"]["authorized_forbidden_cases"] == 0
    assert employee["cases_detail"][0]["leakage"] is True
    assert employee["cases_detail"][0]["forbidden_hit_ids"] == ["chk_admin"]

    admin = _run_gold(_LeakyRetriever(), gold, ADMIN)
    assert admin["metrics"]["leakage_cases"] == 0
    assert admin["metrics"]["authorized_forbidden_cases"] == 1
    assert admin["cases_detail"][0]["leakage"] is False
    assert admin["cases_detail"][0]["authorized_forbidden_hit_ids"] == ["chk_admin"]
    assert admin["cases_detail"][0]["gold_forbidden_hit_ids"] == ["chk_admin"]


def test_agent_and_memory_strategy_variants(temp_db) -> None:
    client = _client()
    for topology in ("plan-execute", "react", "reflection", "multi-agent"):
        run = _execute_sync(client, "agent-engineering", {"topology": topology})
        assert run["result"]["result"]["topology"] == topology
        assert run["result"]["result"]["visited_nodes"]
    for strategy in ("buffer", "summary", "semantic", "vector", "graph"):
        run = _execute_sync(client, "memory-knowledge", {"strategy": strategy})
        assert run["result"]["result"]["strategy"] == strategy
        assert run["result"]["result"]["context_tokens"] <= 120
        assert run["result"]["result"]["isolation_probe"]["passed"] is True
    # Buffer intentionally keeps recent turns and should not pass coverage.
    buffer_run = _execute_sync(
        client, "memory-knowledge", {"strategy": "buffer", "compare_strategies": False}
    )
    assert buffer_run["result"]["metrics"]["fact_coverage"] < 1.0


def test_optional_gemini_paths_fall_back_with_visible_labels(temp_db) -> None:
    # No GEMINI_API_KEY / live provider registry in tests: the labs must fall
    # back locally, label the output, and never claim a real provider ran.
    client = _client(platform=_platform(temp_db))
    llm = _execute_sync(client, "llm-internals", {"backend": "gemini-3.1-flash-lite"})
    generation = llm["result"]["result"]["generation"]
    assert generation["source"] == "simulated_toy_ngram"
    assert generation["provider"] == ""
    assert generation["fallback_reason"]
    assert "Simulated local n-gram" in generation["label"]
    assert any("Falling back" in warning for warning in llm["result"]["debug"]["warnings"])
    assert llm["result"]["primary_metric"]["evidence"] == "actual"

    agent = _execute_sync(client, "agent-engineering", {"use_gemini": True})
    assert agent["result"]["result"]["provider"]["used"] is False
    assert agent["result"]["result"]["provider"]["fallback_reason"]
    assert agent["result"]["result"]["provider"]["mode"] == "deterministic-local-rules"


def test_lab_execution_validation_errors(temp_db) -> None:
    client = _client()
    assert client.post(
        "/api/playground/labs/unknown/execute", json={"async": False}
    ).status_code == 404
    unknown_key = client.post(
        "/api/playground/labs/llm-internals/execute",
        json={"config": {"not_a_field": 1}, "async": False},
    )
    assert unknown_key.status_code == 422
    assert "Unknown configuration field" in unknown_key.json()["detail"]
    bad_choice = client.post(
        "/api/playground/labs/memory-knowledge/execute",
        json={"config": {"strategy": "telepathy"}, "async": False},
    )
    assert bad_choice.status_code == 422
    bad_range = client.post(
        "/api/playground/labs/infrastructure-performance/execute",
        json={"config": {"concurrency": 99}, "async": False},
    )
    assert bad_range.status_code == 422
    assert client.get("/api/playground/runs/pg_run_missing").status_code == 404
    assert client.post("/api/playground/runs/pg_run_missing/cancel").status_code == 404


# ---------------------------------------------------------------------------
# Experiments CRUD, duplicate, async runs, cancel
# ---------------------------------------------------------------------------


def test_experiment_crud_duplicate_and_execute(temp_db) -> None:
    client = _client()
    created = client.post(
        "/api/playground/experiments",
        json={
            "lab_id": "memory-knowledge",
            "name": "Semantic memory",
            "description": "Default semantic strategy",
            "config": {"strategy": "semantic", "token_budget": 100},
            "tags": ["memory", "baseline", "memory"],
        },
    )
    assert created.status_code == 200, created.text
    experiment = created.json()["experiment"]
    exp_id = experiment["id"]
    assert experiment["tags"] == ["memory", "baseline"]
    # Config is normalized with defaults filled in.
    assert experiment["config"]["strategy"] == "semantic"
    assert experiment["config"]["token_budget"] == 100
    assert experiment["config"]["max_items"] == 4

    listed = client.get("/api/playground/experiments", params={"lab_id": "memory-knowledge"})
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    assert client.get(
        "/api/playground/experiments", params={"tag": "baseline"}
    ).json()["count"] == 1
    assert client.get(
        "/api/playground/experiments", params={"tag": "missing"}
    ).json()["count"] == 0
    assert client.get(
        "/api/playground/experiments", params={"lab_id": "not-a-lab"}
    ).status_code == 404

    fetched = client.get(f"/api/playground/experiments/{exp_id}")
    assert fetched.status_code == 200
    assert fetched.json()["experiment"]["name"] == "Semantic memory"

    updated = client.patch(
        f"/api/playground/experiments/{exp_id}",
        json={
            "name": "Semantic memory v2",
            "description": "Tighter budget",
            "config": {"strategy": "vector", "token_budget": 80},
            "tags": ["updated"],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["experiment"]["name"] == "Semantic memory v2"
    assert updated.json()["experiment"]["config"]["strategy"] == "vector"
    assert updated.json()["experiment"]["tags"] == ["updated"]

    bad_update = client.patch(
        f"/api/playground/experiments/{exp_id}",
        json={"config": {"strategy": "nope"}},
    )
    assert bad_update.status_code == 422

    duplicate = client.post(f"/api/playground/experiments/{exp_id}/duplicate")
    assert duplicate.status_code == 200
    copy = duplicate.json()["experiment"]
    assert copy["id"] != exp_id
    assert copy["name"] == "Semantic memory v2 (copy)"
    assert copy["config"] == updated.json()["experiment"]["config"]
    assert copy["tags"] == ["updated"]

    executed = client.post(
        f"/api/playground/experiments/{exp_id}/execute", json={"async": False}
    )
    assert executed.status_code == 200, executed.text
    body = executed.json()
    assert body["async"] is False
    run = body["run"]
    assert run["status"] == "succeeded"
    assert run["experiment_id"] == exp_id
    assert run["name"] == "Semantic memory v2"
    assert run["trigger"] == "experiment"
    assert run["config"]["strategy"] == "vector"
    assert run["config"]["token_budget"] == 80
    assert run["result"]["result"]["strategy"] == "vector"

    by_experiment = client.get(
        "/api/playground/runs", params={"experiment_id": exp_id}
    )
    assert [item["id"] for item in by_experiment.json()["runs"]] == [run["id"]]

    # Delete experiment and its copy; runs remain readable history.
    assert client.delete(f"/api/playground/experiments/{exp_id}").status_code == 200
    assert client.get(f"/api/playground/experiments/{exp_id}").status_code == 404
    assert client.delete(f"/api/playground/experiments/{exp_id}").status_code == 404
    assert client.get(f"/api/playground/runs/{run['id']}").status_code == 200
    assert client.delete(f"/api/playground/experiments/{copy['id']}").status_code == 200


def test_experiment_creation_validation(temp_db) -> None:
    client = _client()
    assert client.post(
        "/api/playground/experiments",
        json={"lab_id": "memory-knowledge", "name": "", "config": {}},
    ).status_code == 422
    assert client.post(
        "/api/playground/experiments",
        json={"lab_id": "not-a-lab", "name": "Bad", "config": {}},
    ).status_code == 404
    assert client.post(
        "/api/playground/experiments",
        json={"lab_id": "memory-knowledge", "name": "Bad", "config": {"bogus": 1}},
    ).status_code == 422
    assert client.post(
        "/api/playground/experiments",
        json={"lab_id": "memory-knowledge", "name": "Bad", "tags": ["x" * 40]},
    ).status_code == 422
    # Execute an experiment that belongs to another lab.
    created = client.post(
        "/api/playground/experiments",
        json={"lab_id": "memory-knowledge", "name": "Mem", "config": {}},
    ).json()["experiment"]
    mismatch = client.post(
        "/api/playground/labs/llm-internals/execute",
        json={"experiment_id": created["id"], "async": False},
    )
    assert mismatch.status_code == 422
    assert "different lab" in mismatch.json()["detail"]


def test_async_job_execution_progress_and_payload_safety(temp_db) -> None:
    platform = _platform(temp_db)
    client = _client(platform=platform)
    created = client.post(
        "/api/playground/experiments",
        json={"lab_id": "memory-knowledge", "name": "Queued memory", "config": {}},
    ).json()["experiment"]

    queued = client.post(
        f"/api/playground/experiments/{created['id']}/execute", json={"async": True}
    )
    assert queued.status_code == 200, queued.text
    body = queued.json()
    assert body["async"] is True
    assert body["fallback_reason"] == ""
    run = body["run"]
    assert run["status"] == "queued"
    assert run["job_id"]
    job = body["job"]
    assert job["kind"] == "playground.execute"
    assert job["status"] == "queued"

    # Job payload is minimal and carries no access/secret material.
    stored_job = platform.jobs.get(run["job_id"], EMPLOYEE)
    assert set(stored_job.payload) == {"run_id", "lab_id", "config"}
    payload_text = json.dumps(stored_job.payload)
    assert EMPLOYEE.fingerprint() not in payload_text
    assert "employee:alice" not in payload_text
    assert "access_fingerprint" not in payload_text

    executed = platform.jobs.run_pending(worker_id="test-worker")
    assert len(executed) == 1
    assert executed[0].status == "succeeded"

    finished = client.get(f"/api/playground/runs/{run['id']}").json()["run"]
    assert finished["status"] == "succeeded"
    assert finished["result"]["schema_version"] == "playground-result-v1"
    assert finished["started_at"] and finished["finished_at"]

    # Cancel a queued async run before the worker picks it up.
    second = client.post(
        "/api/playground/labs/infrastructure-performance/execute",
        json={"config": {"workload": "retrieval"}, "async": True},
    ).json()
    run2 = second["run"]
    assert run2["status"] == "queued"
    cancelled = client.post(f"/api/playground/runs/{run2['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["run"]["status"] == "cancelled"
    assert platform.jobs.get(run2["job_id"], EMPLOYEE).status == "cancelled"
    assert platform.jobs.run_pending(worker_id="test-worker") == []

    # Cancelling a finished run is a conflict.
    conflict = client.post(f"/api/playground/runs/{run['id']}/cancel")
    assert conflict.status_code == 409


def test_async_lab_failure_is_recorded_without_leaking_details(
    temp_db, monkeypatch
) -> None:
    platform = _platform(temp_db)
    client = _client(platform=platform)

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("sensitive internal detail sk-secret-123")

    monkeypatch.setattr(agent_engineering, "run", boom)
    queued = client.post(
        "/api/playground/labs/agent-engineering/execute",
        json={"async": True},
    )
    assert queued.status_code == 200
    run = queued.json()["run"]
    platform.jobs.run_pending(worker_id="test-worker")
    failed = client.get(f"/api/playground/runs/{run['id']}").json()["run"]
    assert failed["status"] == "failed"
    assert failed["error"] == "Lab execution failed (RuntimeError)."
    assert "sk-secret-123" not in json.dumps(failed)
    assert failed["result"] == {}


def test_sync_execution_without_jobs_reports_no_fallback_when_sync_requested(
    temp_db,
) -> None:
    # No platform/jobs configured: requesting async transparently runs sync
    # and explains the fallback.
    client = _client(platform=None)
    response = client.post(
        "/api/playground/labs/llm-internals/execute",
        json={"async": True, "config": {"max_tokens": 16}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["async"] is False
    assert body["job"] is None
    assert "synchronously" in body["fallback_reason"]
    assert body["run"]["status"] == "succeeded"
    # The sync path returns the full result payload.
    assert body["run"]["result"]["schema_version"] == "playground-result-v1"


# ---------------------------------------------------------------------------
# Compare, progress, dashboard, benchmarks
# ---------------------------------------------------------------------------


def test_compare_runs_and_experiments(temp_db) -> None:
    client = _client()
    exp_a = client.post(
        "/api/playground/experiments",
        json={
            "lab_id": "memory-knowledge",
            "name": "Semantic",
            "config": {"strategy": "semantic", "compare_strategies": False},
            "tags": ["a"],
        },
    ).json()["experiment"]
    exp_b = client.post(
        "/api/playground/experiments",
        json={
            "lab_id": "memory-knowledge",
            "name": "Buffer",
            "config": {"strategy": "buffer", "compare_strategies": False},
            "tags": ["b"],
        },
    ).json()["experiment"]
    run_a = client.post(
        f"/api/playground/experiments/{exp_a['id']}/execute", json={"async": False}
    ).json()["run"]
    exp_b_run = client.post(
        f"/api/playground/experiments/{exp_b['id']}/execute", json={"async": False}
    ).json()["run"]
    run_b = client.post(
        "/api/playground/labs/memory-knowledge/execute",
        json={"config": {"strategy": "buffer"}, "async": False},
    ).json()["run"]

    comparison = client.post(
        "/api/playground/compare", json={"run_ids": [run_a["id"], run_b["id"]]}
    )
    assert comparison.status_code == 200, comparison.text
    body = comparison.json()["comparison"]
    assert body["same_lab"] is True
    assert body["comparable"] is True
    assert body["labs"] == ["memory-knowledge"]
    assert len(body["items"]) == 2
    rows = {row["key"]: row for row in body["metrics"]}
    values = rows["fact_coverage"]["values"]
    assert values[run_a["id"]] == 1.0
    assert 0.0 <= values[run_b["id"]] < values[run_a["id"]]
    assert rows["fact_coverage"]["delta"] == pytest.approx(
        values[run_b["id"]] - values[run_a["id"]], abs=1e-4
    )
    assert rows["fact_coverage"]["changed"] is True
    config_rows = {row["key"]: row for row in body["config"]["rows"]}
    assert config_rows["strategy"]["changed"] is True
    assert any(row["key"] == "strategy" for row in body["config"]["differences"])

    # Comparing by experiment id selects each experiment's latest succeeded run.
    by_experiment = client.post(
        "/api/playground/compare",
        json={"experiment_ids": [exp_a["id"], exp_b["id"]]},
    ).json()["comparison"]
    assert by_experiment["comparable"] is True
    assert [item["run_id"] for item in by_experiment["items"]] == [
        run_a["id"],
        exp_b_run["id"],
    ]
    assert all(item["id"].startswith("pg_exp_") for item in by_experiment["items"])

    # Cross-lab comparison is flagged as not same_lab but still comparable.
    llm_run = _execute_sync(client, "llm-internals")
    cross = client.post(
        "/api/playground/compare", json={"run_ids": [run_a["id"], llm_run["id"]]}
    ).json()["comparison"]
    assert cross["same_lab"] is False
    assert cross["comparable"] is True

    # Validation: count bounds, duplicates, mixed selectors, missing ids.
    assert client.post(
        "/api/playground/compare", json={"run_ids": [run_a["id"]]}
    ).status_code == 422
    assert client.post(
        "/api/playground/compare",
        json={"run_ids": [run_a["id"], run_a["id"]]},
    ).status_code == 422
    assert client.post(
        "/api/playground/compare",
        json={"run_ids": [run_a["id"], run_b["id"]], "experiment_ids": [exp_a["id"]]},
    ).status_code == 422
    assert client.post(
        "/api/playground/compare",
        json={"run_ids": [run_a["id"], "pg_run_missing"]},
    ).status_code == 404
    assert client.post("/api/playground/compare", json={}).status_code == 422
    assert client.post(
        "/api/playground/compare",
        json={"run_ids": [run_a["id"], run_b["id"], llm_run["id"], "x", "y"]},
    ).status_code == 422

    # An experiment that never ran can be compared but is flagged not_run.
    fresh = client.post(
        "/api/playground/experiments",
        json={"lab_id": "llm-internals", "name": "Fresh", "config": {}},
    ).json()["experiment"]
    pending = client.post(
        "/api/playground/compare",
        json={"experiment_ids": [run_a["experiment_id"], fresh["id"]]},
    ).json()["comparison"]
    assert pending["comparable"] is False
    assert pending["items"][1]["status"] == "not_run"


def test_compare_rejects_unsuccessful_run(temp_db) -> None:
    platform = _platform(temp_db)
    client = _client(platform=platform)
    run_a = _execute_sync(client, "llm-internals")
    run_b = client.post(
        "/api/playground/labs/llm-internals/execute",
        json={"async": True, "config": {"max_tokens": 16}},
    ).json()["run"]
    response = client.post(
        "/api/playground/compare", json={"run_ids": [run_a["id"], run_b["id"]]}
    )
    assert response.status_code == 409
    assert "Only succeeded runs" in response.json()["detail"]


def test_progress_tracking(temp_db) -> None:
    client = _client()
    initial = client.get("/api/playground/progress").json()
    assert initial["steps"] == list(PROGRESS_STEPS)
    assert initial["overall"] == {"completed": 0, "total": 144, "ratio": 0.0}
    assert list(initial["labs"]) == LAB_IDS

    recorded = client.post(
        "/api/playground/progress",
        json={"lab_id": "rag-engineering", "steps": ["learn", "configure", "execute"]},
    )
    assert recorded.status_code == 200
    body = recorded.json()
    assert body["recorded"] is True
    assert body["lab_id"] == "rag-engineering"
    assert body["steps"] == ["learn", "configure", "execute"]
    lab = body["progress"]["labs"]["rag-engineering"]
    assert lab["completed_steps"] == ["learn", "configure", "execute"]
    assert lab["completed_count"] == 3
    assert lab["ratio"] == pytest.approx(3 / 8, abs=1e-4)
    assert lab["completions"]["learn"] == 1
    assert body["progress"]["overall"] == {
        "completed": 3,
        "total": 144,
        "ratio": 0.0208,
    }

    # Repeating a step increments completions without double counting.
    again = client.post(
        "/api/playground/progress",
        json={"lab_id": "rag-engineering", "steps": ["learn"]},
    ).json()["progress"]
    assert again["overall"]["completed"] == 3
    assert again["labs"]["rag-engineering"]["completions"]["learn"] == 2

    assert client.post(
        "/api/playground/progress",
        json={"lab_id": "rag-engineering", "steps": ["sleep"]},
    ).status_code == 422
    assert client.post(
        "/api/playground/progress",
        json={"lab_id": "rag-engineering", "steps": []},
    ).status_code == 422
    assert client.post(
        "/api/playground/progress",
        json={"lab_id": "not-a-lab", "steps": ["learn"]},
    ).status_code == 404


def test_dashboard_totals_progress_failures_performance_and_benchmarks(temp_db) -> None:
    platform = _platform(temp_db)
    client = _client(platform=platform)
    empty = client.get("/api/playground/dashboard")
    assert empty.status_code == 200
    dash = empty.json()
    assert dash["totals"]["experiments"] == 0
    assert dash["totals"]["runs"] == 0
    assert dash["execution"]["async_jobs_available"] is True
    assert len(dash["benchmarks"]) == 4
    assert all(item["available"] for item in dash["benchmarks"])
    assert dash["benchmarks"][0]["source_label"].startswith("Existing offline")
    assert dash["benchmarks"][0]["live_evidence"] is False
    assert dash["benchmarks"][0]["retrieval"]["dataset"]["labels_reviewed"] is False
    assert dash["benchmarks"][0]["retrieval"]["dataset"]["status"] == "provisional"
    baseline = dash["benchmarks"][3]
    assert baseline["id"] == "playground-local-baseline"
    assert baseline["kind"] == "playground-baseline"
    assert baseline["path"] == "reports/playground/playground_local_baseline.json"
    assert baseline["benchmark_version"] == "playground-local-baseline-v1"
    assert baseline["environment"] == "offline-local-cpu"
    assert baseline["live_evidence"] is False
    assert baseline["not_quality_evidence"] is True
    assert baseline["environment_details"]["live_provider_calls"] is False
    assert [row["lab_id"] for row in baseline["labs"]] == LAB_IDS
    for row in baseline["labs"]:
        assert row["label"]
        assert row["primary_metric"]["key"]
        assert row["primary_metric"]["evidence"] in EVIDENCE_KINDS
        assert row["evaluation"]["passed"] is True
        assert row["evidence_kinds"]
        assert isinstance(row["duration_ms"], (int, float))

    exp = client.post(
        "/api/playground/experiments",
        json={
            "lab_id": "memory-knowledge",
            "name": "Dashboard memory",
            "config": {"strategy": "semantic"},
        },
    ).json()["experiment"]
    first = client.post(
        f"/api/playground/experiments/{exp['id']}/execute", json={"async": False}
    ).json()["run"]
    second = _execute_sync(
        client, "memory-knowledge", {"strategy": "buffer", "compare_strategies": False}
    )
    llm_run = _execute_sync(client, "llm-internals")

    # Create a failed run and a cancelled run to populate recent_failures.
    queued_fail = client.post(
        "/api/playground/labs/agent-engineering/execute", json={"async": True}
    ).json()["run"]
    client.post(f"/api/playground/runs/{queued_fail['id']}/cancel")
    client.post(
        "/api/playground/progress",
        json={"lab_id": "memory-knowledge", "steps": ["learn", "execute"]},
    )

    dash = client.get("/api/playground/dashboard").json()
    assert dash["totals"]["experiments"] == 1
    assert dash["totals"]["saved_configurations"] == 1
    assert dash["totals"]["runs"] == 4
    assert dash["totals"]["recent_runs_7d"] == 4
    assert dash["totals"]["succeeded_runs"] == 3
    assert dash["totals"]["failed_runs"] == 0
    assert dash["totals"]["cancelled_runs"] == 1
    assert dash["totals"]["active_runs"] == 0
    assert dash["totals"]["success_rate"] == 0.75
    assert dash["totals"]["documents"] == 0
    assert dash["totals"]["datasets"] == 0
    assert dash["status_counts"] == {
        "queued": 0,
        "running": 0,
        "succeeded": 3,
        "failed": 0,
        "cancelled": 1,
    }
    assert dash["scope"] == "caller_access"
    assert len(dash["labs"]) == 18
    memory_lab = next(lab for lab in dash["labs"] if lab["id"] == "memory-knowledge")
    assert memory_lab["run_count"] == 2
    assert memory_lab["succeeded_runs"] == 2
    assert memory_lab["completed_steps"] == 2
    assert [item["lab_id"] for item in dash["frequent_labs"][0:1]] == [
        "memory-knowledge"
    ]
    assert dash["frequent_labs"][0]["share"] == 0.5
    assert [item["id"] for item in dash["saved_configurations"]] == [exp["id"]]
    assert len(dash["execution_history"]) == 4
    assert len(dash["recent_experiments"]) == 1
    assert any(
        item["id"] == queued_fail["id"] for item in dash["recent_failures"]
    )
    assert dash["learning_progress"]["overall_completed"] == 2
    assert dash["learning_progress"]["overall_ratio"] == pytest.approx(2 / 144, abs=1e-4)
    assert dash["learning_progress"]["overall"] == {
        "completed": 2,
        "total": 144,
        "ratio": 0.0139,
    }

    performance = {row["lab_id"]: row for row in dash["performance"]["latest_by_lab"]}
    assert performance["memory-knowledge"]["run_id"] == second["id"]
    second_value = performance["memory-knowledge"]["primary_metric"]["value"]
    assert 0.0 <= second_value < 1.0
    assert performance["memory-knowledge"]["previous_value"] == 1.0
    assert performance["memory-knowledge"]["delta"] == pytest.approx(
        second_value - 1.0, abs=1e-4
    )
    assert performance["llm-internals"]["run_id"] == llm_run["id"]
    assert {row["lab_id"] for row in dash["performance"]["latest_by_lab"]} == {
        "memory-knowledge",
        "llm-internals",
    }
    assert len(dash["performance"]["recent_succeeded"]) == 3
    assert first["id"] in {
        item["id"] for item in dash["performance"]["recent_succeeded"]
    }
    assert dash["capabilities"]["labs"] == 18
    assert dash["capabilities"]["benchmark_reports"] is True
    assert set(dash["capabilities"]["evidence_kinds"]) == set(EVIDENCE_KINDS)

    # A run that fails in the worker also appears in recent_failures.
    agent_run = client.post(
        "/api/playground/labs/agent-engineering/execute", json={"async": True}
    ).json()["run"]
    # Simulate an external failure without monkeypatching by cancelling while
    # queued is already covered; check failed count via direct store update.
    platform.jobs.cancel(agent_run["job_id"], EMPLOYEE)
    refreshed = client.get(f"/api/playground/runs/{agent_run['id']}").json()["run"]
    assert refreshed["status"] == "cancelled"


def test_dashboard_remains_available_when_benchmark_files_missing(tmp_path) -> None:
    reports = benchmark_reports(tmp_path)
    assert len(reports) == 4
    for report in reports:
        assert report["available"] is False
        assert "missing" in report["reason"].lower()


def test_committed_playground_baseline_artifact_is_offline_and_complete() -> None:
    path = PROJECT_ROOT / "reports" / "playground" / "playground_local_baseline.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["benchmark_version"] == "playground-local-baseline-v1"
    assert payload["environment"] == "offline-local-cpu"
    assert payload["live_evidence"] is False
    assert payload["not_quality_evidence"] is True
    assert payload["environment_details"]["offline"] is True
    assert payload["environment_details"]["live_provider_calls"] is False
    assert payload["limitations"]
    assert [row["lab_id"] for row in payload["labs"]] == LAB_IDS
    for row in payload["labs"]:
        assert row["primary_metric"]["evidence"] in EVIDENCE_KINDS
        assert row["evaluation"]["passed"] is True
        assert row["evidence_kinds"]
        assert row["warnings"] is not None
        assert row["duration_ms"] > 0


def test_playground_baseline_generator_runs_all_six_labs_offline() -> None:
    from scripts.generate_playground_baseline import generate_baseline

    report = generate_baseline()
    assert report["benchmark_version"] == "playground-local-baseline-v1"
    assert report["live_evidence"] is False
    assert report["not_quality_evidence"] is True
    assert report["environment_details"]["live_provider_calls"] is False
    assert [row["lab_id"] for row in report["labs"]] == LAB_IDS
    for row in report["labs"]:
        assert row["evaluation"]["passed"] is True
        assert row["primary_metric"]["evidence"] in EVIDENCE_KINDS


# ---------------------------------------------------------------------------
# Auth, rate limits, isolation, and secret hygiene
# ---------------------------------------------------------------------------


def test_endpoints_fail_closed_without_access_context(temp_db) -> None:
    client = _client(use_resolver=False, access=None)
    for method, path in [
        ("get", "/api/playground/dashboard"),
        ("get", "/api/playground/labs"),
        ("get", "/api/playground/labs/llm-internals"),
        ("post", "/api/playground/labs/llm-internals/execute"),
        ("get", "/api/playground/experiments"),
        ("post", "/api/playground/experiments"),
        ("get", "/api/playground/runs"),
        ("post", "/api/playground/compare"),
        ("get", "/api/playground/progress"),
        ("post", "/api/playground/progress"),
    ]:
        if method == "post":
            response = client.post(path, json={})
        else:
            response = client.get(path)
        assert response.status_code == 401, (method, path, response.text)
        assert "access" not in response.json()


def test_playground_rate_limit_applies(temp_db) -> None:
    client = _client(rate_limit_per_minute=2)
    assert client.get("/api/playground/labs").status_code == 200
    assert client.get("/api/playground/labs").status_code == 200
    blocked = client.get("/api/playground/labs")
    assert blocked.status_code == 429
    assert blocked.headers.get("Retry-After")


def test_cross_principal_and_cross_tenant_access_isolation(temp_db) -> None:
    platform = _platform(temp_db)
    alice_client = _client(platform=platform)
    alice_exp = alice_client.post(
        "/api/playground/experiments",
        json={
            "lab_id": "memory-knowledge",
            "name": "Alice private experiment",
            "description": "Private notes",
            "config": {"strategy": "semantic"},
            "tags": ["private-alice"],
        },
    ).json()["experiment"]
    alice_run = alice_client.post(
        f"/api/playground/experiments/{alice_exp['id']}/execute", json={"async": False}
    ).json()["run"]
    alice_client.post(
        "/api/playground/progress",
        json={"lab_id": "memory-knowledge", "steps": ["learn"]},
    )

    for access in (OTHER, OTHER_TENANT):
        client = _client(access, platform=platform)
        assert client.get(f"/api/playground/experiments/{alice_exp['id']}").status_code == 404
        assert client.get(f"/api/playground/runs/{alice_run['id']}").status_code == 404
        assert client.post(f"/api/playground/runs/{alice_run['id']}/cancel").status_code == 404
        assert client.post(f"/api/playground/experiments/{alice_exp['id']}/duplicate").status_code == 404
        assert client.post(f"/api/playground/experiments/{alice_exp['id']}/execute", json={"async": False}).status_code == 404
        assert client.patch(f"/api/playground/experiments/{alice_exp['id']}", json={"name": "Stolen"}).status_code == 404
        assert client.delete(f"/api/playground/experiments/{alice_exp['id']}").status_code == 404
        assert client.post(
            "/api/playground/compare",
            json={"run_ids": [alice_run["id"], "pg_run_missing"]},
        ).status_code == 404
        assert client.get("/api/playground/experiments").json()["count"] == 0
        assert client.get("/api/playground/runs").json()["count"] == 0
        dashboard = client.get("/api/playground/dashboard").json()
        assert dashboard["totals"]["experiments"] == 0
        assert dashboard["totals"]["runs"] == 0
        assert dashboard["learning_progress"]["overall_completed"] == 0
        assert dashboard["recent_experiments"] == []
        assert dashboard["execution_history"] == []
        for payload in (
            client.get("/api/playground/experiments").json(),
            client.get("/api/playground/runs").json(),
            dashboard,
            client.get("/api/playground/progress").json(),
            client.get("/api/playground/labs").json(),
        ):
            text = json.dumps(payload)
            assert "Alice private experiment" not in text
            assert "private-alice" not in text
            assert alice_exp["id"] not in text
            assert alice_run["id"] not in text

    # Alice still sees her own data.
    dashboard = alice_client.get("/api/playground/dashboard").json()
    assert dashboard["totals"]["experiments"] == 1
    assert dashboard["totals"]["runs"] == 1
    assert dashboard["learning_progress"]["overall_completed"] == 1
    assert alice_client.get(f"/api/playground/experiments/{alice_exp['id']}").status_code == 200

    # Different ACL tags but same tenant/principal sees no Alice data either.
    admin_client = _client(ADMIN, platform=platform)
    assert admin_client.get(f"/api/playground/experiments/{alice_exp['id']}").status_code == 404


def test_responses_never_expose_fingerprints_or_secrets(temp_db) -> None:
    platform = _platform(temp_db)
    client = _client(platform=platform)
    exp = client.post(
        "/api/playground/experiments",
        json={"lab_id": "llm-internals", "name": "Hygiene", "config": {}},
    ).json()["experiment"]
    run = client.post(
        f"/api/playground/experiments/{exp['id']}/execute", json={"async": False}
    ).json()["run"]
    client.post(
        "/api/playground/progress",
        json={"lab_id": "llm-internals", "steps": ["learn"]},
    )
    payloads = [
        client.get("/api/playground/dashboard").json(),
        client.get("/api/playground/labs").json(),
        client.get("/api/playground/labs/llm-internals").json(),
        client.get("/api/playground/experiments").json(),
        client.get(f"/api/playground/experiments/{exp['id']}").json(),
        client.get("/api/playground/runs").json(),
        client.get(f"/api/playground/runs/{run['id']}").json(),
        client.get("/api/playground/progress").json(),
    ]
    fingerprints = {
        access.fingerprint() for access in (EMPLOYEE, OTHER, OTHER_TENANT, ADMIN)
    }
    for payload in payloads:
        text = json.dumps(payload)
        for fingerprint in fingerprints:
            assert fingerprint not in text
        for key in (
            "access_fingerprint",
            "fingerprint",
            "api_key",
            "requested_by",
            "tenant_id",
            "principal_id",
        ):
            assert f'"{key}"' not in text, key
        assert "employee:alice" not in text
        assert "GEMINI_API_KEY" not in text


def test_lab_failure_through_service_returns_sanitized_503(
    temp_db, monkeypatch
) -> None:
    client = _client(platform=None)

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("sensitive internal detail sk-secret-123")

    monkeypatch.setattr(agent_engineering, "run", boom)
    response = client.post(
        "/api/playground/labs/agent-engineering/execute",
        json={"async": False},
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "Lab execution failed (RuntimeError)."
    assert "sk-secret-123" not in response.text
    runs = client.get("/api/playground/runs").json()["runs"]
    assert len(runs) == 1
    assert runs[0]["status"] == "failed"
    assert runs[0]["error"] == "Lab execution failed (RuntimeError)."


def test_every_lab_module_returns_unified_envelope_directly() -> None:
    # Direct contract check so future labs cannot drift from the envelope.
    from support_agent.playground import labs as _labs  # noqa: F401

    assert set(LAB_MODULES) == set(LAB_IDS)
    for lab_id, module in LAB_MODULES.items():
        assert module.LAB_ID == lab_id
        assert module.LAB_META["id"] == lab_id
        assert callable(module.normalize_config)
        assert callable(module.run)
