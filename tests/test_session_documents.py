"""Tests for session-only, module-scoped NEXUS Studio document management."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from support_agent.playground.document_store import (
    LEGACY_DOCUMENT_TABLES,
    DocumentStore,
    purge_persisted_document_storage,
)
from support_agent.playground.errors import PlaygroundNotFoundError
from support_agent.playground.service import PlaygroundService
from support_agent.rag.access import RetrievalAccess
from support_agent.rag.settings import RagSettings
from support_agent.studio.rag_lab import StudioRagLab
from support_agent.web import AgentRuntime, create_app

ALICE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
BOB = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)

HR_POLICY = """# Employee Leave Policy

## Annual leave
Full-time employees receive 20 days of paid annual leave each year.
"""

PRODUCT_DOC = """# Widget Cloud API

## Rate limits
The default rate limit is 600 requests per minute.
"""


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _service(tmp_path: Path) -> PlaygroundService:
    return PlaygroundService(
        runtime=None, platform=None, db_path=tmp_path / "studio.sqlite3"
    )


def _client(access: RetrievalAccess = ALICE) -> TestClient:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    return TestClient(
        create_app(runtime, access_resolver=lambda request: access)
    )


def test_purge_legacy_document_storage_drops_only_studio_document_tables(
    tmp_path,
) -> None:
    db_path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(db_path)
    for table in LEGACY_DOCUMENT_TABLES:
        conn.execute(f'CREATE TABLE "{table}" (id TEXT PRIMARY KEY, value TEXT)')
        conn.execute(f'INSERT INTO "{table}" VALUES (?, ?)', ("1", "stale"))
    conn.execute("CREATE TABLE tickets (id TEXT PRIMARY KEY, subject TEXT)")
    conn.execute("INSERT INTO tickets VALUES ('T-1', 'Keep me')")
    conn.commit()
    conn.close()

    report = purge_persisted_document_storage(db_path)
    assert sorted(report["tables_dropped"]) == sorted(LEGACY_DOCUMENT_TABLES)
    assert report["rows_removed"] == len(LEGACY_DOCUMENT_TABLES)

    conn = sqlite3.connect(db_path)
    remaining = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert not (remaining & set(LEGACY_DOCUMENT_TABLES))
    assert "tickets" in remaining
    assert conn.execute("SELECT subject FROM tickets").fetchone()[0] == "Keep me"
    conn.close()


def test_document_store_never_writes_a_database_file(tmp_path) -> None:
    db_path = tmp_path / "never-created.sqlite3"
    store = DocumentStore(db_path)
    assert store.db_path is None
    assert not db_path.exists()


def test_every_playground_starts_empty_and_samples_still_work(tmp_path) -> None:
    service = _service(tmp_path)
    for module_id in (
        "rag-engineering",
        "query-transformation",
        "rag-evaluation",
        "llm-internals",
        "agent-engineering",
    ):
        assert service.list_documents(ALICE, module_id=module_id)["count"] == 0
        assert service.list_datasets(ALICE, module_id=module_id)["count"] == 0
    # Modules that support sample/demo mode still execute without uploads.
    run = service.execute_lab(
        ALICE, "rag-engineering", config={}, async_mode=False
    )["run"]
    assert run["status"] == "succeeded", run.get("error")
    assert run["result"]["result"]["input_source"] == "builtin_sample"


def test_module_document_collections_are_independent(tmp_path) -> None:
    service = _service(tmp_path)
    hr_doc = service.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="rag-engineering",
    )["document"]
    product_doc = service.upload_document(
        ALICE,
        filename="widget-cloud-api.md",
        content=PRODUCT_DOC,
        module_id="rag-evaluation",
    )["document"]
    query_doc = service.upload_document(
        ALICE,
        filename="notes.md",
        content="# Notes\\n\\nQuery transformation notes.",
        module_id="query-transformation",
    )["document"]

    assert [
        item["filename"]
        for item in service.list_documents(ALICE, module_id="rag-engineering")[
            "documents"
        ]
    ] == ["hr-policy.md"]
    assert [
        item["filename"]
        for item in service.list_documents(ALICE, module_id="rag-evaluation")[
            "documents"
        ]
    ] == ["widget-cloud-api.md"]
    assert [
        item["filename"]
        for item in service.list_documents(
            ALICE, module_id="query-transformation"
        )["documents"]
    ] == ["notes.md"]

    # Selecting another module's document fails closed.
    with pytest.raises(PlaygroundNotFoundError):
        service.get_document(
            ALICE, product_doc["id"], module_id="rag-engineering"
        )
    with pytest.raises(PlaygroundNotFoundError):
        service.execute_lab(
            ALICE,
            "rag-engineering",
            config={"query": "rate limit", "document_ids": [product_doc["id"]]},
            async_mode=False,
        )
    with pytest.raises(PlaygroundNotFoundError):
        service.execute_lab(
            ALICE,
            "rag-evaluation",
            config={"query": "annual leave", "document_ids": [hr_doc["id"]]},
            async_mode=False,
        )
    with pytest.raises(PlaygroundNotFoundError):
        service.get_document(
            ALICE, query_doc["id"], module_id="rag-evaluation"
        )

    run = service.execute_lab(
        ALICE,
        "rag-engineering",
        config={
            "query": "How many days of annual leave?",
            "document_ids": [hr_doc["id"]],
        },
        async_mode=False,
    )["run"]
    assert run["status"] == "succeeded", run.get("error")
    serialized = json.dumps(run, default=str)
    assert "20 days of paid annual leave" in serialized
    assert "600 requests per minute" not in serialized

    dataset = service.create_dataset(
        ALICE,
        name="Product benchmark",
        items=[{"input": "What is the rate limit?", "expected": "600 per minute"}],
        module_id="rag-evaluation",
    )["dataset"]
    assert service.list_datasets(ALICE, module_id="rag-evaluation")["count"] == 1
    assert service.list_datasets(ALICE, module_id="query-transformation")["count"] == 0
    assert dataset["id"].startswith("pg_ds_")


def test_clear_module_and_session_only_affect_target_scopes(tmp_path) -> None:
    service = _service(tmp_path)
    service.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="rag-engineering",
        session_id="session-1",
    )
    service.upload_document(
        ALICE,
        filename="widget-cloud-api.md",
        content=PRODUCT_DOC,
        module_id="rag-evaluation",
        session_id="session-1",
    )
    service.upload_document(
        ALICE,
        filename="other-session.md",
        content="# Other session",
        module_id="rag-evaluation",
        session_id="session-2",
    )
    service.upload_document(
        BOB,
        filename="bob.md",
        content="# Bob document",
        module_id="rag-evaluation",
        session_id="session-1",
    )

    cleared_module = service.clear_module_documents(
        ALICE, session_id="session-1", module_id="rag-engineering"
    )
    assert cleared_module["cleared"] is True
    assert (
        service.list_documents(
            ALICE, session_id="session-1", module_id="rag-engineering"
        )["count"]
        == 0
    )
    assert (
        service.list_documents(
            ALICE, session_id="session-1", module_id="rag-evaluation"
        )["count"]
        == 1
    )
    assert (
        service.list_documents(
            ALICE, session_id="session-2", module_id="rag-evaluation"
        )["count"]
        == 1
    )
    assert (
        service.list_documents(
            BOB, session_id="session-1", module_id="rag-evaluation"
        )["count"]
        == 1
    )

    # A fresh upload in the cleared module works.
    fresh = service.upload_document(
        ALICE,
        filename="fresh.md",
        content="# Fresh",
        module_id="rag-engineering",
        session_id="session-1",
    )["document"]
    assert (
        service.get_document(
            ALICE,
            fresh["id"],
            module_id="rag-engineering",
            session_id="session-1",
        )["document"]["filename"]
        == "fresh.md"
    )

    # Clearing the session removes both modules for that session only.
    cleared_session = service.clear_session_documents(
        ALICE, session_id="session-1"
    )
    assert cleared_session["cleared"] is True
    assert (
        service.list_documents(
            ALICE, session_id="session-1", module_id="rag-engineering"
        )["count"]
        == 0
    )
    assert (
        service.list_documents(
            ALICE, session_id="session-1", module_id="rag-evaluation"
        )["count"]
        == 0
    )
    assert (
        service.list_documents(
            ALICE, session_id="session-2", module_id="rag-evaluation"
        )["count"]
        == 1
    )
    assert (
        service.list_documents(
            BOB, session_id="session-1", module_id="rag-evaluation"
        )["count"]
        == 1
    )


def test_session_documents_do_not_survive_service_restart(tmp_path) -> None:
    db_path = tmp_path / "studio.sqlite3"
    first = PlaygroundService(runtime=None, platform=None, db_path=db_path)
    first.upload_document(
        ALICE,
        filename="hr-policy.md",
        content=HR_POLICY,
        module_id="rag-engineering",
        session_id="browser-session",
    )
    assert (
        first.list_documents(
            ALICE, module_id="rag-engineering", session_id="browser-session"
        )["count"]
        == 1
    )
    second = PlaygroundService(runtime=None, platform=None, db_path=db_path)
    assert (
        second.list_documents(
            ALICE, module_id="rag-engineering", session_id="browser-session"
        )["count"]
        == 0
    )
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        conn.close()
        assert not (tables & set(LEGACY_DOCUMENT_TABLES))


def test_http_documents_are_scoped_by_session_and_module(temp_db) -> None:
    client = _client()
    s1_rag = {
        "X-Studio-Session-Id": "browser-s1",
        "X-Studio-Module-Id": "rag-engineering",
    }
    s1_eval = {
        "X-Studio-Session-Id": "browser-s1",
        "X-Studio-Module-Id": "rag-evaluation",
    }
    s2_rag = {
        "X-Studio-Session-Id": "browser-s2",
        "X-Studio-Module-Id": "rag-engineering",
    }
    uploaded = client.post(
        "/api/playground/documents",
        headers=s1_rag,
        json={"filename": "hr-policy.md", "content": HR_POLICY},
    )
    assert uploaded.status_code == 200, uploaded.text
    document_id = uploaded.json()["document"]["id"]
    assert client.get("/api/playground/documents", headers=s1_rag).json()["count"] == 1
    assert (
        client.get("/api/playground/documents", headers=s1_eval).json()["count"] == 0
    )
    assert (
        client.get("/api/playground/documents", headers=s2_rag).json()["count"] == 0
    )
    assert (
        client.get(f"/api/playground/documents/{document_id}", headers=s1_eval).status_code
        == 404
    )
    assert (
        client.get(f"/api/playground/documents/{document_id}", headers=s2_rag).status_code
        == 404
    )
    executed = client.post(
        "/api/playground/labs/rag-engineering/execute",
        headers=s1_rag,
        json={
            "config": {
                "query": "How many days of annual leave?",
                "document_ids": [document_id],
            },
            "async": False,
        },
    )
    assert executed.status_code == 200, executed.text
    assert executed.json()["run"]["status"] == "succeeded"

    # Clearing the module removes only that module's documents.
    cleared = client.delete("/api/playground/documents", headers=s1_rag)
    assert cleared.status_code == 200
    assert cleared.json()["cleared"] is True
    assert client.get("/api/playground/documents", headers=s1_rag).json()["count"] == 0

    # A fresh session can upload and then clear every module with /session.
    client.post(
        "/api/playground/documents",
        headers=s1_eval,
        json={"filename": "product.md", "content": PRODUCT_DOC},
    )
    assert client.get("/api/playground/documents", headers=s1_eval).json()["count"] == 1
    session_cleared = client.delete("/api/playground/session", headers=s1_eval)
    assert session_cleared.status_code == 200
    assert session_cleared.json()["cleared"] is True
    assert client.get("/api/playground/documents", headers=s1_eval).json()["count"] == 0


def test_rag_studio_uploads_are_session_scoped_and_not_persisted(temp_db) -> None:
    client = _client()
    session_one = {"X-Studio-Session-Id": "studio-tab-1"}
    session_two = {"X-Studio-Session-Id": "studio-tab-2"}
    upload = client.post(
        "/api/studio/rag/documents",
        headers=session_one,
        json={
            "filename": "product-guide.md",
            "content": "# Product Guide\n\nSession-only content.",
        },
    )
    assert upload.status_code == 200, upload.text
    assert client.get("/api/studio/rag", headers=session_one).json()["uploads"]["count"] == 1
    assert client.get("/api/studio/rag", headers=session_two).json()["uploads"]["count"] == 0
    cleared = client.post("/api/studio/rag/session/clear", headers=session_one)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["cleared"] is True
    assert client.get("/api/studio/rag", headers=session_one).json()["uploads"]["count"] == 0


def test_rag_studio_disables_persistent_vector_storage() -> None:
    lab = StudioRagLab(settings=RagSettings(database_url="postgresql://example/db"))
    store, reason = lab._pgvector_store()
    assert store is None
    assert "Session-only" in reason
