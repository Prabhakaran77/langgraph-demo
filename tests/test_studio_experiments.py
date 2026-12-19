"""Experiment persistence, access scoping, and downstream-staleness tests."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from support_agent.rag.access import RetrievalAccess
from support_agent.studio.experiments import compare_experiments
from support_agent.web import AgentRuntime, create_app

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
OTHER = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)
ADMIN = RetrievalAccess(
    tenant_id="demo", principal_id="admin:root", acl_tags=("admin", "employee")
)

BASE_CONFIG: dict = {
    "chunking": {
        "strategies": ["recursive"],
        "chunk_size": 400,
        "chunk_overlap": 40,
        "boundary_policy": "continuous",
    },
    "embedding": {
        "provider": "fake",
        "model": "fake-hash-v1",
        "dimensions": [128],
    },
    "vector_store": {"backend": "faiss"},
    "retrieval": {"k": 4, "source": "configured", "technique": "basic"},
}


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _client(access: RetrievalAccess) -> TestClient:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    return TestClient(
        create_app(runtime, access_resolver=lambda request: access)
    )


def _save(
    client: TestClient,
    *,
    name: str = "baseline",
    kind: str = "chunking",
    config: dict | None = None,
    metrics: dict | None = None,
    document_id: str = "doc-vpn-user-guide",
    status: str = "completed",
) -> dict:
    response = client.post(
        "/api/studio/experiments",
        json={
            "name": name,
            "kind": kind,
            "document_id": document_id,
            "document_title": "VPN user guide",
            "config": BASE_CONFIG if config is None else config,
            "metrics": metrics or {"chunk_count": 32},
            "status": status,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_experiment_round_trip_is_durable(temp_db) -> None:
    client = _client(EMPLOYEE)
    saved = _save(
        client,
        name="recursive 400",
        metrics={"chunk_count": 32, "avg_chars": 380.5},
    )

    assert saved["id"].startswith("exp_")
    assert saved["name"] == "recursive 400"
    assert saved["kind"] == "chunking"
    assert saved["document_id"] == "doc-vpn-user-guide"
    assert saved["config"] == BASE_CONFIG
    assert saved["metrics"]["chunk_count"] == 32
    assert saved["status"] == "completed"
    assert saved["durable"] is True
    assert saved["created_at"]

    listing = client.get("/api/studio/experiments").json()
    assert listing["available"] is True
    assert listing["count"] == 1
    assert listing["scope"] == "access_fingerprint"
    assert listing["backend"] == "sqlite"
    assert listing["experiments"][0]["id"] == saved["id"]

    detail = client.get(f"/api/studio/experiments/{saved['id']}").json()
    assert detail["experiment"]["id"] == saved["id"]

    # A new app process against the same SQLite database still sees it.
    reopened = _client(EMPLOYEE)
    assert reopened.get("/api/studio/experiments").json()["count"] == 1

    deleted = client.delete(f"/api/studio/experiments/{saved['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/api/studio/experiments").json()["count"] == 0
    assert client.get(f"/api/studio/experiments/{saved['id']}").status_code == 404
    assert client.delete(f"/api/studio/experiments/{saved['id']}").status_code == 404


def test_experiments_are_isolated_between_access_contexts(temp_db) -> None:
    saved = _save(_client(EMPLOYEE))

    other = _client(OTHER)
    assert other.get("/api/studio/experiments").json()["count"] == 0
    assert other.get(f"/api/studio/experiments/{saved['id']}").status_code == 404
    assert (
        other.get(
            "/api/studio/experiments/compare",
            params={"left": saved["id"], "right": saved["id"]},
        ).status_code
        == 404
    )
    assert (
        other.delete(f"/api/studio/experiments/{saved['id']}").status_code == 404
    )

    admin = _client(ADMIN)
    assert admin.get("/api/studio/experiments").json()["count"] == 0

    # The owner still has it.
    assert _client(EMPLOYEE).get("/api/studio/experiments").json()["count"] == 1


def test_experiment_validation(temp_db) -> None:
    client = _client(EMPLOYEE)

    empty_name = client.post(
        "/api/studio/experiments", json={"name": "", "kind": "chunking"}
    )
    assert empty_name.status_code == 422

    bad_kind = client.post(
        "/api/studio/experiments", json={"name": "x", "kind": "magic"}
    )
    assert bad_kind.status_code == 422

    bad_status = client.post(
        "/api/studio/experiments",
        json={"name": "x", "kind": "chunking", "status": "running"},
    )
    assert bad_status.status_code == 422

    bad_config = client.post(
        "/api/studio/experiments",
        json={"name": "x", "kind": "chunking", "config": ["not", "an", "object"]},
    )
    assert bad_config.status_code == 422

    oversized = client.post(
        "/api/studio/experiments",
        json={
            "name": "x",
            "kind": "chunking",
            "config": {"blob": "y" * 70_000},
        },
    )
    assert oversized.status_code == 422
    assert "limit" in oversized.json()["detail"]

    assert client.get("/api/studio/experiments").json()["count"] == 0


def _compare(client: TestClient, left: str, right: str) -> dict:
    response = client.get(
        "/api/studio/experiments/compare",
        params={"left": left, "right": right},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_compare_flags_stale_downstream_stages(temp_db) -> None:
    client = _client(EMPLOYEE)
    base = _save(client, name="base")

    same = _save(client, name="same")
    comparison = _compare(client, base["id"], same["id"])
    assert comparison["changed"] == {
        "chunking": False,
        "embedding": False,
        "vector_store": False,
        "retrieval": False,
    }
    assert comparison["stale_downstream"] == []
    assert comparison["requires_reprocessing"] is False
    assert comparison["same_document"] is True
    assert "match" in comparison["summary"].casefold()

    retrieval_config = {
        **BASE_CONFIG,
        "retrieval": {"k": 8, "source": "configured", "technique": "basic"},
    }
    retrieval = _save(client, name="k=8", config=retrieval_config)
    comparison = _compare(client, base["id"], retrieval["id"])
    assert comparison["changed"]["retrieval"] is True
    assert comparison["changed"]["chunking"] is False
    assert comparison["stale_downstream"] == ["retrieval"]

    embedding_config = {
        **BASE_CONFIG,
        "embedding": {"provider": "fake", "model": "other-model", "dimensions": [384]},
    }
    embedding = _save(client, name="other embedding", config=embedding_config)
    comparison = _compare(client, base["id"], embedding["id"])
    assert comparison["changed"]["embedding"] is True
    assert comparison["stale_downstream"] == ["embedding", "index", "retrieval"]

    chunking_config = {
        **BASE_CONFIG,
        "chunking": {**BASE_CONFIG["chunking"], "chunk_size": 800},
    }
    chunking = _save(client, name="size 800", config=chunking_config)
    comparison = _compare(client, base["id"], chunking["id"])
    assert comparison["changed"]["chunking"] is True
    assert comparison["stale_downstream"] == [
        "chunking",
        "embedding",
        "index",
        "retrieval",
    ]

    vector_config = {**BASE_CONFIG, "vector_store": {"backend": "pgvector"}}
    vector = _save(client, name="pgvector", config=vector_config)
    comparison = _compare(client, base["id"], vector["id"])
    assert comparison["changed"]["vector_store"] is True
    assert comparison["stale_downstream"] == ["index", "retrieval"]

    cross_document = _save(client, name="other doc", document_id="doc-vpn-windows")
    assert _compare(client, base["id"], cross_document["id"])["same_document"] is False


def test_compare_requires_both_experiments(temp_db) -> None:
    client = _client(EMPLOYEE)
    saved = _save(client)

    missing = client.get(
        "/api/studio/experiments/compare",
        params={"left": saved["id"], "right": "exp_missing"},
    )
    assert missing.status_code == 404

    no_params = client.get("/api/studio/experiments/compare")
    assert no_params.status_code == 422


def test_list_can_filter_by_kind(temp_db) -> None:
    client = _client(EMPLOYEE)
    _save(client, name="chunk", kind="chunking")
    _save(client, name="retrieval", kind="retrieval")

    assert client.get("/api/studio/experiments").json()["count"] == 2
    filtered = client.get(
        "/api/studio/experiments", params={"kind": "retrieval"}
    ).json()
    assert filtered["count"] == 1
    assert filtered["experiments"][0]["kind"] == "retrieval"

    bad_limit = client.get("/api/studio/experiments", params={"limit": 0})
    assert bad_limit.status_code == 422


def test_list_can_filter_by_document_and_kind(temp_db) -> None:
    client = _client(EMPLOYEE)
    first = _save(client, name="first", document_id="upload-one")
    _save(client, name="second", document_id="upload-two")
    _save(client, name="first retrieval", kind="retrieval", document_id="upload-one")

    by_document = client.get(
        "/api/studio/experiments", params={"document_id": "upload-one"}
    ).json()
    assert by_document["count"] == 2
    assert {
        item["document_id"] for item in by_document["experiments"]
    } == {"upload-one"}

    combined = client.get(
        "/api/studio/experiments",
        params={"document_id": "upload-one", "kind": "retrieval"},
    ).json()
    assert combined["count"] == 1
    assert combined["experiments"][0]["kind"] == "retrieval"

    missing = client.get(
        "/api/studio/experiments", params={"document_id": "upload-missing"}
    ).json()
    assert missing["count"] == 0

    # Filters never cross the access boundary.
    other = _client(OTHER)
    assert (
        other.get(
            "/api/studio/experiments", params={"document_id": "upload-one"}
        ).json()["count"]
        == 0
    )
    assert _client(EMPLOYEE).get(
        f"/api/studio/experiments/{first['id']}"
    ).status_code == 200


def test_delete_all_for_access_removes_only_that_callers_experiments(
    temp_db,
) -> None:
    from support_agent.studio.experiments import ExperimentStore

    store = ExperimentStore()
    alice_one = store.save(
        EMPLOYEE, name="alice one", kind="chunking", document_id="upload-a"
    )
    alice_two = store.save(
        EMPLOYEE, name="alice two", kind="retrieval", document_id="upload-b"
    )
    bob = store.save(
        OTHER, name="bob one", kind="embedding", document_id="upload-c"
    )

    assert store.delete_all_for_access(EMPLOYEE.fingerprint()) == 2
    assert store.count_for_access(EMPLOYEE.fingerprint()) == 0
    assert store.count_for_access(OTHER.fingerprint()) == 1
    assert store.get_for_access(alice_one["id"], EMPLOYEE.fingerprint()) is None
    assert store.get_for_access(alice_two["id"], EMPLOYEE.fingerprint()) is None
    assert (
        store.get_for_access(bob["id"], OTHER.fingerprint()) is not None
    )
    assert store.delete_all_for_access(EMPLOYEE.fingerprint()) == 0
    assert store.delete_all_for_access("") == 0


def test_compare_experiments_is_a_pure_function() -> None:
    left = {
        "id": "exp_a",
        "document_id": "doc-1",
        "config": {"chunking": {"chunk_size": 400}},
    }
    right = {
        "id": "exp_b",
        "document_id": "doc-1",
        "config": {"chunking": {"chunk_size": 800}},
    }

    result = compare_experiments(left, right)

    assert result["changed"]["chunking"] is True
    assert result["requires_reprocessing"] is True
    assert result["left"]["id"] == "exp_a"
    assert result["right"]["id"] == "exp_b"
