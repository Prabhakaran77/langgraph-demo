"""HTTP and unit tests for the additive RAG Studio surface."""

from __future__ import annotations

import base64
import json
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from support_agent.platform.services import build_platform_services
from support_agent.rag.access import AccessContextError, DocumentAccess, RetrievalAccess
from support_agent.rag.embeddings import EmbeddingError, OllamaEmbeddingProvider
from support_agent.rag.models import RetrievalHit
from support_agent.rag.retrieval import InMemoryRetriever
from support_agent.studio.rag_lab import StudioRagLab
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

VPN_NOTES = (
    "# VPN notes\n\n"
    "Install the Acme VPN client from the Company Portal.\n\n"
    "Restart the client after installation and approve the MFA prompt.\n\n"
    "If the tunnel still fails, collect the log bundle and open a ticket."
)


class _Graph:
    """The Studio endpoints never invoke the chat graph in these tests."""

    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _client(access: Any = EMPLOYEE, **kwargs: Any) -> TestClient:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    return TestClient(
        create_app(runtime, access_resolver=lambda request: access, **kwargs)
    )


def _hit() -> RetrievalHit:
    return RetrievalHit(
        chunk_id="c1",
        document_id="doc-vpn",
        title="VPN guide",
        version="1.0",
        content="Install the VPN client and approve the MFA prompt.",
        document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
        page=1,
        section="Install",
        score=0.9,
        metadata={},
        backend="memory",
    )


def _upload(client: TestClient, filename: str = "vpn-notes.md", content: str = VPN_NOTES) -> dict:
    response = client.post(
        "/api/studio/rag/documents",
        json={"filename": filename, "content": content},
    )
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Access and rate limiting
# ---------------------------------------------------------------------------


def test_rag_endpoints_require_authentication(temp_db) -> None:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    client = TestClient(create_app(runtime))

    assert client.get("/api/studio/rag").status_code == 401
    assert client.get("/api/studio/rag/vector-store").status_code == 401
    assert client.post("/api/studio/rag/session/clear").status_code == 401
    assert client.delete("/api/studio/rag/session").status_code == 401
    assert (
        client.post(
            "/api/studio/rag/documents",
            json={"filename": "a.md", "content": "# a"},
        ).status_code
        == 401
    )


def test_rag_endpoints_share_the_rate_limiter(temp_db) -> None:
    client = _client(rate_limit_per_minute=2)

    assert client.get("/api/studio/rag").status_code == 200
    assert client.get("/api/studio/rag/vector-store").status_code == 200
    blocked = client.get("/api/studio/rag")
    assert blocked.status_code == 429
    assert blocked.headers.get("retry-after")


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------


def test_markdown_upload_extracts_only_and_is_listed(temp_db) -> None:
    client = _client()
    body = _upload(client)

    assert body["uploaded"] is True
    assert body["available"] is True
    assert body["filename"] == "vpn-notes.md"
    assert body["source_type"] == "markdown"
    assert body["tenant_id"] == "demo"
    assert body["acl_tags"] == ["employee"]
    assert body["synthetic"] is True
    assert body["chunk_count"] == 0
    assert body["token_estimate"] == 0
    assert body["extracted_chars"] > 0
    assert body["extracted_token_estimate"] > 0
    assert body["chunking"]["status"] == "not_run"
    assert body["vector_count"] == 0
    assert body["process_local"] is True
    assert "Stage 2" in body["note"]

    overview = client.get("/api/studio/rag").json()
    assert overview["uploads"]["count"] == 1
    assert overview["uploads"]["documents"][0]["document_id"] == body["document_id"]
    assert overview["uploads"]["documents"][0]["chunk_count"] == 0
    assert overview["uploads"]["process_local"] is True
    # The manifest corpus is filtered by the real authorization policy.
    assert overview["corpus"]["available"] is True
    assert overview["corpus"]["policy_version"]
    assert all(
        "employee" in document["acl_tags"] or not document["acl_tags"]
        for document in overview["corpus"]["documents"]
    )


def test_text_upload_normalizes_paragraph_blocks_without_chunking(
    temp_db,
) -> None:
    client = _client()
    body = _upload(
        client,
        filename="notes.txt",
        content="First paragraph about VPN.\r\n\r\n\r\nSecond paragraph.",
    )

    assert body["source_type"] == "text"
    assert body["block_count"] == 2
    assert body["chunk_count"] == 0
    assert body["extracted_chars"] > 0
    assert body["chunking"]["status"] == "not_run"


def test_upload_validation_errors_are_422(temp_db) -> None:
    client = _client()

    unsupported = client.post(
        "/api/studio/rag/documents",
        json={"filename": "evil.exe", "content": "MZ"},
    )
    assert unsupported.status_code == 422

    empty = client.post(
        "/api/studio/rag/documents",
        json={"filename": "empty.md", "content": ""},
    )
    assert empty.status_code == 422

    both = client.post(
        "/api/studio/rag/documents",
        json={
            "filename": "both.md",
            "content": "# a",
            "content_base64": base64.b64encode(b"# a").decode(),
        },
    )
    assert both.status_code == 422

    neither = client.post(
        "/api/studio/rag/documents", json={"filename": "none.md"}
    )
    assert neither.status_code == 422

    pdf_without_base64 = client.post(
        "/api/studio/rag/documents",
        json={"filename": "doc.pdf", "content": "%PDF"},
    )
    assert pdf_without_base64.status_code == 422

    invalid_base64 = client.post(
        "/api/studio/rag/documents",
        json={"filename": "doc.pdf", "content_base64": "!!!"},
    )
    assert invalid_base64.status_code == 422

    oversized = client.post(
        "/api/studio/rag/documents",
        json={"filename": "big.md", "content": "x" * (2 * 1024 * 1024 + 1)},
    )
    assert oversized.status_code == 422
    assert "2 MB" in oversized.json()["detail"]


def test_unsafe_upload_filename_is_sanitized(temp_db) -> None:
    client = _client()
    body = _upload(client, filename="../../etc/pass wd?.md")

    assert "/" not in body["filename"]
    assert body["filename"].endswith(".md")


# ---------------------------------------------------------------------------
# Chunking playground
# ---------------------------------------------------------------------------


def test_chunking_runs_every_strategy_including_semantic(temp_db) -> None:
    client = _client()
    document = _upload(client)
    response = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document["document_id"],
            "strategies": [
                "recursive",
                "fixed",
                "structure",
                "sliding_window",
                "semantic_embedding",
                "parent_child",
                "semantic",
                "recursive",
            ],
            "chunk_size": 80,
            "chunk_overlap": 10,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["document"]["document_id"] == document["document_id"]
    assert body["requested"]["strategies"] == [
        "recursive",
        "fixed",
        "structure",
        "sliding_window",
        "semantic_embedding",
        "parent_child",
        "semantic",
    ]
    assert body["measurement"]["source"] == "real chunk_document execution"
    assert body["latency_ms"] >= 0

    by_strategy = {item["strategy"]: item for item in body["strategies"]}
    assert len(by_strategy) == 7
    for strategy in (
        "recursive",
        "fixed",
        "structure",
        "sliding_window",
        "semantic",
        "semantic_embedding",
        "parent_child",
    ):
        entry = by_strategy[strategy]
        assert entry["available"] is True, strategy
        assert entry["reason"] == "", strategy
        assert entry["chunk_count"] >= 1, strategy
        assert entry["total_chars"] > 0, strategy
        assert entry["total_tokens"] > 0, strategy
        assert entry["chunks"], strategy
        preview = entry["chunks"][0]
        assert preview["chunk_id"].startswith("chk_")
        assert preview["char_count"] > 0
        assert preview["metadata"]["heading"]
        assert "headings" in preview["metadata"]
        assert preview["metadata"]["has_table"] is False
        assert preview["metadata"]["table_count"] == 0
    parent = by_strategy["parent_child"]["chunks"][0]
    assert parent["metadata"]["parent_id"].startswith("par_")
    assert parent["parent_context_available"] is True


def test_overview_reports_every_chunking_strategy_available(temp_db) -> None:
    client = _client()
    body = client.get("/api/studio/rag").json()

    assert body["chunking"]["available"] is True
    assert body["chunking"]["fail_closed"] == []
    strategies = {
        item["strategy"]: item
        for item in body["chunking"]["strategies"]
    }
    assert "semantic" in strategies
    semantic = strategies["semantic"]
    assert semantic["available"] is True
    assert semantic["reason"] == ""
    assert semantic["default_chunk_size"] == 1200
    assert semantic["default_chunk_overlap"] == 0
    assert all(
        item["available"] is True and item["reason"] == ""
        for item in strategies.values()
    )


def test_document_detail_exposes_structure_and_chunk_metadata(temp_db) -> None:
    client = _client()
    content = (
        "# Install VPN\n\n"
        "Use the company portal.\n\n"
        "| Step | Action |\n"
        "| --- | --- |\n"
        "| 1 | Download |\n\n"
        "## Troubleshoot\n\n"
        "Collect the log bundle.\n"
    )
    document = _upload(client, filename="table-notes.md", content=content)

    detail = client.get(
        f"/api/studio/rag/documents/{document['document_id']}"
    )
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert "Install VPN" in body["structure"]["detected_headings"]
    assert "Troubleshoot" in body["structure"]["detected_headings"]
    assert body["structure"]["table_count"] >= 1
    assert body["structure"]["pages_with_tables"] >= 1
    assert any(
        block["headings"] == ["Install VPN", "Troubleshoot"]
        for block in body["blocks"]
    )
    table_block = next(
        block for block in body["blocks"] if block["has_table"]
    )
    assert table_block["headings"] == ["Install VPN"]
    assert table_block["table_count"] == 1

    chunked = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document["document_id"],
            "strategies": ["recursive"],
            "chunk_size": 200,
            "chunk_overlap": 0,
        },
    )
    assert chunked.status_code == 200, chunked.text
    previews = chunked.json()["strategies"][0]["chunks"]
    assert previews
    for preview in previews:
        metadata = preview["metadata"]
        assert metadata["heading"]
        assert "headings" in metadata
        assert metadata["has_table"] == (metadata["table_count"] > 0)
    assert any(
        preview["metadata"]["has_table"] for preview in previews
    )

    after = client.get(
        f"/api/studio/rag/documents/{document['document_id']}"
    )
    assert after.status_code == 200, after.text
    after_body = after.json()
    assert after_body["chunks"]
    assert all(
        "heading" in chunk["metadata"]
        and "headings" in chunk["metadata"]
        and "has_table" in chunk["metadata"]
        and "table_count" in chunk["metadata"]
        for chunk in after_body["chunks"]
    )
    assert any(
        chunk["metadata"]["has_table"] for chunk in after_body["chunks"]
    )


def test_chunking_rejects_unknown_strategy_and_foreign_document(temp_db) -> None:
    client = _client()
    document = _upload(client)

    unknown = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": document["document_id"], "strategies": ["bogus"]},
    )
    assert unknown.status_code == 422

    empty = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": document["document_id"], "strategies": []},
    )
    assert empty.status_code == 422

    missing = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": "upload-does-not-exist", "strategies": ["recursive"]},
    )
    assert missing.status_code == 404

    shared = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": "doc-vpn-user-guide", "strategies": ["recursive"]},
    )
    assert shared.status_code == 422
    assert "uploaded in this session" in shared.json()["detail"]


def test_uploads_are_scoped_to_the_access_fingerprint(temp_db) -> None:
    current = {"access": EMPLOYEE}
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: current["access"])
    )
    document = _upload(client)

    current["access"] = OTHER
    overview = client.get("/api/studio/rag").json()
    assert overview["uploads"]["count"] == 0
    foreign = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": document["document_id"], "strategies": ["recursive"]},
    )
    assert foreign.status_code == 404
    uploads_only = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "vpn", "source": "uploads"},
    )
    assert uploads_only.status_code == 200
    assert uploads_only.json()["available"] is False

    # The owner can still see their own upload.
    current["access"] = EMPLOYEE
    assert client.get("/api/studio/rag").json()["uploads"]["count"] == 1


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------


def test_embedding_compare_measures_offline_and_reports_live_unavailable(
    temp_db, monkeypatch
) -> None:
    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = _client()

    response = client.post(
        "/api/studio/rag/embedding/compare",
        json={
            "texts": ["Restart the VPN client", "The VPN tunnel is down"],
            "query": "restart vpn",
            "dimensions": [64, 128],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["source"] == "request"
    assert body["sample_count"] == 2
    assert body["process_local"] is True

    offline = [item for item in body["candidates"] if item["provider"] == "fake"]
    live = [item for item in body["candidates"] if item["provider"] == "gemini"]
    assert [item["dimensions"] for item in offline] == [64, 128]
    for item in offline:
        assert item["available"] is True
        assert item["live"] is False
        assert item["offline_probe"] is True
        assert len(item["similarities"]) == 2
        assert item["vector_bytes_estimate"] == item["dimensions"] * 4
        assert item["latency_ms"] >= 0
    assert len(live) == 1
    assert live[0]["available"] is False
    assert live[0]["live"] is False
    assert "ALLOW_LIVE_PROVIDER_CALLS" in live[0]["reason"]


def test_embedding_compare_uses_active_stage_two_chunks_for_an_upload(
    temp_db, monkeypatch
) -> None:
    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    client = _client()
    document = _upload(client)

    before_chunking = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": document["document_id"], "dimensions": [32]},
    )
    assert before_chunking.status_code == 422
    assert "Stage 2 chunking" in before_chunking.json()["detail"]

    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document["document_id"],
            "strategies": ["recursive"],
            "chunk_size": 80,
            "chunk_overlap": 10,
        },
    )
    assert chunking.status_code == 200, chunking.text
    chunk_count = chunking.json()["persisted"]["chunk_count"]

    response = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": document["document_id"], "dimensions": [32]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "document"
    assert body["document"]["document_id"] == document["document_id"]
    assert body["sample_count"] == min(8, chunk_count)
    assert body["persisted"]["document_id"] == document["document_id"]
    assert body["vector_count"] == min(8, chunk_count)
    assert body["document"]["vector_count"] == body["vector_count"]
    assert body["document"]["embedding"]["status"] == "completed"
    assert body["document"]["indexing"]["vector_store"] == "session"

    shared = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": "doc-vpn-user-guide", "dimensions": [32]},
    )
    assert shared.status_code == 422
    assert "shared corpus" in shared.json()["detail"]

    missing = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": "upload-missing", "dimensions": [32]},
    )
    assert missing.status_code == 404


def test_embedding_compare_validation(temp_db) -> None:
    client = _client()

    missing_source = client.post(
        "/api/studio/rag/embedding/compare", json={"dimensions": [64]}
    )
    assert missing_source.status_code == 422

    too_small = client.post(
        "/api/studio/rag/embedding/compare",
        json={"texts": ["a"], "dimensions": [1]},
    )
    assert too_small.status_code == 422

    too_many = client.post(
        "/api/studio/rag/embedding/compare",
        json={
            "texts": ["a"],
            "dimensions": [8, 16, 32, 64, 128, 256],
        },
    )
    assert too_many.status_code == 422

    too_many_texts = client.post(
        "/api/studio/rag/embedding/compare",
        json={"texts": [f"sample {index}" for index in range(9)]},
    )
    assert too_many_texts.status_code == 422


# ---------------------------------------------------------------------------
# Vector store inspection
# ---------------------------------------------------------------------------


class _FakeIndex:
    ntotal = 3
    d = 8


class _FakeVectorStore:
    def __init__(self) -> None:
        self.index = _FakeIndex()
        self.docstore = SimpleNamespace(
            _dict={
                "1": SimpleNamespace(
                    page_content="employee chunk",
                    metadata={
                        "tenant_id": "demo",
                        "acl_tags": ["employee"],
                        "metadata_schema_version": 1,
                        "document_id": "doc-employee",
                        "chunk_id": "chk-1",
                        "title": "Employee VPN guide",
                        "version": "1.0",
                    },
                ),
                "2": SimpleNamespace(
                    page_content="admin chunk",
                    metadata={
                        "tenant_id": "demo",
                        "acl_tags": ["admin"],
                        "metadata_schema_version": 1,
                        "document_id": "doc-admin",
                        "chunk_id": "chk-2",
                        "title": "Admin runbook",
                        "version": "2.0",
                    },
                ),
                "3": SimpleNamespace(
                    page_content="other tenant chunk",
                    metadata={
                        "tenant_id": "other",
                        "acl_tags": ["employee"],
                        "metadata_schema_version": 1,
                        "document_id": "doc-other",
                        "chunk_id": "chk-3",
                        "title": "Other tenant",
                        "version": "1.0",
                    },
                ),
            }
        )


class _FakeRetriever:
    backend = "fake"

    def __init__(self) -> None:
        self.vectorstore = _FakeVectorStore()

    def search(self, query: str, *, access: RetrievalAccess, k: int = 4):
        raise AssertionError("vector inspection must not execute a query")


def test_vector_store_filters_index_records_by_authorization(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    lab = StudioRagLab(
        retriever=_FakeRetriever(),
        project_root=tmp_path,
        manifest_path=tmp_path / "missing-manifest.yaml",
    )

    employee = lab.vector_store(EMPLOYEE)
    assert employee["available"] is True
    assert employee["read_only"] is True
    faiss = employee["faiss"]
    assert faiss["available"] is True
    assert faiss["index"] == {"total_vectors": 3, "dimension": 8}
    assert faiss["accessible_document_count"] == 1
    assert faiss["accessible_chunk_count"] == 1
    assert faiss["denied_chunk_count"] == 2
    assert faiss["scanned_chunks"] == 3
    assert [item["document_id"] for item in faiss["documents"]] == ["doc-employee"]
    assert faiss["chunk_count"] == 1
    assert faiss["chunks"][0]["chunk_id"] == "chk-1"
    assert faiss["chunks"][0]["document_id"] == "doc-employee"
    assert faiss["chunks"][0]["tenant_id"] == "demo"
    assert faiss["chunks"][0]["acl_tags"] == ["employee"]
    assert faiss["chunks"][0]["content_preview"] == "employee chunk"
    assert faiss["chunks_truncated"] is False
    assert faiss["embedding"]["dimension"] == 8
    assert faiss["vectors"]["available"] is False
    assert "FAISS index" in faiss["vectors"]["reason"]
    assert employee["pgvector"]["available"] is False
    assert "DATABASE_URL" in employee["pgvector"]["reason"]

    admin = lab.vector_store(ADMIN)
    assert admin["faiss"]["accessible_document_count"] == 2
    assert admin["faiss"]["chunk_count"] == 2
    assert {
        item["document_id"] for item in admin["faiss"]["documents"]
    } == {"doc-admin", "doc-employee"}


def test_vector_store_reports_upload_state_and_missing_faiss(temp_db, monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    client = _client()
    document = _upload(client)

    body = client.get("/api/studio/rag/vector-store").json()

    assert body["available"] is True
    assert body["faiss"]["available"] is False
    assert "reason" in body["faiss"]
    assert body["uploads"]["available"] is True
    assert body["uploads"]["count"] == 1
    assert body["uploads"]["chunk_count"] == document["chunk_count"] == 0
    assert body["uploads"]["documents"][0]["document_id"] == document["document_id"]
    assert body["session"]["available"] is True
    assert body["session"]["scope"] == "access_fingerprint"
    assert body["session"]["vector_count"] == 0
    assert body["session"]["documents"] == []
    assert body["policy_version"]


def test_vector_store_reports_session_vectors_from_stage_three(
    temp_db, monkeypatch
) -> None:
    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    client = _client()
    document = _upload(client)
    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document["document_id"],
            "strategies": ["recursive"],
            "chunk_size": 80,
            "chunk_overlap": 10,
        },
    )
    assert chunking.status_code == 200, chunking.text

    before_embedding = client.get("/api/studio/rag/vector-store").json()
    assert before_embedding["session"]["vector_count"] == 0
    assert before_embedding["uploads"]["chunk_count"] >= 1

    embedded = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": document["document_id"], "dimensions": [16]},
    )
    assert embedded.status_code == 200, embedded.text
    vector_count = embedded.json()["vector_count"]
    assert vector_count >= 1

    body = client.get("/api/studio/rag/vector-store").json()
    session = body["session"]
    assert session["vector_count"] == vector_count
    assert session["document_count"] == 1
    session_document = session["documents"][0]
    assert session_document["document_id"] == document["document_id"]
    assert session_document["vector_count"] == vector_count
    assert session_document["embedding"]["status"] == "completed"
    assert session_document["workflow_embedding"]["dimensions"] == 16
    record = session_document["vectors"][0]
    assert record["chunk_id"].startswith("chk_")
    assert record["dimensions"] == 16
    assert len(record["vector_preview"]) == 12
    assert record["vector_norm"] > 0
    assert record["content_preview"]
    # The shared stores remain read-only and separate from session vectors.
    assert body["faiss"]["available"] is False
    assert body["pgvector"]["available"] is False


# ---------------------------------------------------------------------------
# Retrieval playground
# ---------------------------------------------------------------------------


def test_retrieval_over_uploads_executes_real_queries(temp_db) -> None:
    client = _client()
    document = _upload(client)
    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": document["document_id"], "strategies": ["recursive"]},
    )
    assert chunking.status_code == 200, chunking.text

    basic = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "restart VPN client", "source": "uploads", "k": 3},
    )
    assert basic.status_code == 200, basic.text
    body = basic.json()
    assert body["available"] is True
    assert body["source"] == "uploads"
    assert body["sources_used"] == ["uploads"]
    assert body["scope"]["restricted"] is False
    assert body["backend"] == "uploads-bm25"
    assert body["hit_count"] >= 1
    assert body["zero_hit"] is False
    assert body["policy_version"]
    assert body["hits"][0]["document_id"] == document["document_id"]
    assert body["hits"][0]["snippet"]
    assert body["hits"][0]["rank"] == 1

    hybrid = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "VPN client", "source": "uploads", "technique": "hybrid"},
    )
    assert hybrid.status_code == 200, hybrid.text
    assert hybrid.json()["available"] is True
    assert hybrid.json()["backend"] == "hybrid"

    rewrite = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "VPN client", "source": "uploads", "technique": "rewrite"},
    )
    assert rewrite.status_code == 200
    assert rewrite.json()["rewritten_query"]

    decompose = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "VPN client restart", "source": "uploads", "technique": "decompose"},
    )
    assert decompose.status_code == 200
    assert decompose.json()["subqueries"]


def test_retrieval_requires_active_chunks_for_uploads(temp_db) -> None:
    client = _client()
    document = _upload(client)

    unchunked = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "restart VPN client", "source": "uploads"},
    )
    assert unchunked.status_code == 200
    body = unchunked.json()
    assert body["available"] is False
    assert "active chunks" in body["reason"]
    assert "Stage 2 chunking" in body["reason"]

    scoped = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "restart VPN client",
            "source": "uploads",
            "document_id": document["document_id"],
        },
    )
    assert scoped.status_code == 200
    assert scoped.json()["available"] is False
    assert scoped.json()["scope"]["kind"] == "upload"
    assert scoped.json()["scope"]["restricted"] is True


def test_retrieval_reports_unavailable_sources_and_validation(temp_db) -> None:
    client = _client()

    configured = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "vpn", "source": "configured"},
    )
    assert configured.status_code == 200
    assert configured.json()["available"] is False
    assert "Configured retriever" in configured.json()["reason"]

    uploads = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "vpn", "source": "uploads"},
    )
    assert uploads.status_code == 200
    assert uploads.json()["available"] is False

    both = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "vpn", "source": "both"},
    )
    assert both.status_code == 200
    assert both.json()["available"] is False

    bad_source = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "vpn", "source": "elsewhere"},
    )
    assert bad_source.status_code == 422

    _upload(client)
    bad_technique = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "vpn", "source": "uploads", "technique": "magic"},
    )
    assert bad_technique.status_code == 422

    empty_query = client.post(
        "/api/studio/rag/retrieval/query", json={"query": "   "}
    )
    assert empty_query.status_code == 422

    bad_k = client.post(
        "/api/studio/rag/retrieval/query", json={"query": "vpn", "k": 0}
    )
    assert bad_k.status_code == 422


def test_retrieval_uses_the_configured_platform_retriever(temp_db) -> None:
    platform = build_platform_services(
        retriever=InMemoryRetriever([_hit()]),
        db_path=Path(temp_db),
        discover_mcp=False,
    )
    runtime = AgentRuntime(
        production_agent=_Graph(), model_name="Offline", platform=platform
    )
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    )

    overview = client.get("/api/studio/rag").json()
    assert overview["retrieval"]["configured"] is True

    response = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "install vpn", "source": "configured", "k": 2},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["sources_used"] == ["configured"]
    assert body["hit_count"] == 1
    assert body["hits"][0]["document_id"] == "doc-vpn"

    client_upload = _upload(client)
    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": client_upload["document_id"],
            "strategies": ["recursive"],
        },
    )
    assert chunking.status_code == 200, chunking.text
    both = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "install vpn", "source": "both"},
    ).json()
    assert both["available"] is True
    assert both["sources_used"] == ["configured", "uploads"]
    assert both["backend"] == "combined"
    assert client_upload["document_id"]


def test_access_error_is_401_not_a_studio_payload(temp_db) -> None:
    def deny(request):
        raise AccessContextError("no auth")

    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    client = TestClient(create_app(runtime, access_resolver=deny))

    response = client.get("/api/studio/rag")
    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required."


# ---------------------------------------------------------------------------
# Document processing explorer
# ---------------------------------------------------------------------------


def test_document_detail_for_an_upload_reports_real_blocks(temp_db) -> None:
    client = _client()
    document = _upload(client)

    response = client.get(f"/api/studio/rag/documents/{document['document_id']}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["document"]["document_id"] == document["document_id"]
    assert body["original"]["filename"] == "vpn-notes.md"
    assert body["original"]["source_type"] == "markdown"
    assert body["original"]["path_available"] is True
    assert body["extracted"]["block_count"] >= 1
    assert body["extracted"]["total_chars"] > 0
    assert body["extracted"]["token_estimate"] > 0
    assert body["normalization"]["applied"] is True
    assert body["normalization"]["structured_chars"] == body["extracted"]["total_chars"]
    assert body["normalization"]["page_diagnostics"] is False
    assert body["structure"]["section_count"] >= 1
    assert body["blocks"]
    first = body["blocks"][0]
    assert first["index"] == 1
    assert first["char_count"] > 0
    assert first["text"]
    assert body["pdf_pages"] == []
    assert body["blocks_truncated"] is False
    assert body["process_local"] is True


def test_document_detail_for_the_pdf_reports_pages_and_removed_lines(temp_db) -> None:
    client = _client()
    from pypdf import PdfReader

    pdf_path = Path(__file__).resolve().parents[1] / "vpn_user_guide.pdf"
    page_count = len(PdfReader(str(pdf_path)).pages)

    page = client.get("/api/studio/rag/documents/doc-vpn-user-guide")
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["original"]["source_type"] == "pdf"
    assert body["pdf_error"] == ""
    assert len(body["pdf_pages"]) == page_count
    assert body["pdf_pages"][0]["page"] == 1
    assert [item["page"] for item in body["pdf_pages"]] == list(
        range(1, page_count + 1)
    )
    assert any(item["removed_line_count"] > 0 for item in body["pdf_pages"])
    for item in body["pdf_pages"]:
        assert item["section"]
        assert item["raw_line_count"] >= item["kept_line_count"]
        assert item["removed_line_count"] == (
            item["raw_line_count"] - item["kept_line_count"]
        )
        assert item["cleaned_chars"] >= 0
        assert isinstance(item["removed_lines"], list)
    assert body["normalization"]["page_diagnostics"] is True
    assert isinstance(body["normalization"]["removed_pdf_lines"], int)
    assert body["structure"]["page_count"] == page_count


def test_document_detail_enforces_access(temp_db) -> None:
    current = {"access": EMPLOYEE}
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: current["access"])
    )
    document = _upload(client)

    # The admin-only corpus runbook is hidden from an employee.
    assert (
        client.get("/api/studio/rag/documents/doc-vpn-admin-runbook").status_code
        == 404
    )
    assert (
        client.get("/api/studio/rag/documents/not-a-document").status_code == 404
    )

    current["access"] = OTHER
    assert (
        client.get(f"/api/studio/rag/documents/{document['document_id']}").status_code
        == 404
    )


# ---------------------------------------------------------------------------
# Boundary policy, embedding previews, retrieval stages
# ---------------------------------------------------------------------------


MULTI_BLOCK = (
    "# First section\n\n"
    + "alpha " * 80
    + "\n\n# Second section\n\n"
    + "beta " * 80
)


def test_chunking_boundary_policy_is_explicit(temp_db) -> None:
    client = _client()
    document = _upload(client, filename="sections.md", content=MULTI_BLOCK)

    continuous = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document["document_id"],
            "strategies": ["fixed"],
            "chunk_size": 120,
            "chunk_overlap": 20,
            "boundary_policy": "continuous",
        },
    )
    page_aware = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document["document_id"],
            "strategies": ["fixed"],
            "chunk_size": 120,
            "chunk_overlap": 20,
            "boundary_policy": "page_aware",
        },
    )
    assert continuous.status_code == 200, continuous.text
    assert page_aware.status_code == 200, page_aware.text
    continuous_chunks = continuous.json()["strategies"][0]["chunks"]
    page_aware_chunks = page_aware.json()["strategies"][0]["chunks"]
    assert continuous.json()["requested"]["boundary_policy"] == "continuous"
    assert page_aware.json()["requested"]["boundary_policy"] == "page_aware"
    assert continuous_chunks[0]["metadata"]["offset_scope"] == "document"
    assert page_aware_chunks[0]["metadata"]["offset_scope"] == "block"
    assert page_aware_chunks[0]["metadata"]["block_index"] == 1
    assert {item["metadata"]["block_index"] for item in page_aware_chunks} == {1, 2}
    # Continuous mode can fill the first window across the section boundary.
    assert continuous_chunks[0]["char_count"] >= page_aware_chunks[0]["char_count"]

    invalid = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document["document_id"],
            "strategies": ["fixed"],
            "boundary_policy": "magic",
        },
    )
    assert invalid.status_code == 422


def test_embedding_compare_returns_actual_vector_previews(temp_db, monkeypatch) -> None:
    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    client = _client()

    body = client.post(
        "/api/studio/rag/embedding/compare",
        json={"texts": ["restart the vpn client", "vpn tunnel down"], "dimensions": [32]},
    ).json()

    assert body["tokenization"]["available"] is False
    assert "token" in body["tokenization"]["reason"].casefold()
    assert "first 8 dimensions" in body["vector_preview_note"]
    fake = next(item for item in body["candidates"] if item["provider"] == "fake")
    assert len(fake["vector_preview"]) == 8
    assert len(fake["query_vector_preview"]) == 8
    assert all(-1.0 <= value <= 1.0 for value in fake["vector_preview"])
    assert fake["dimensions"] == 32


def test_retrieval_reports_lifecycle_stages_for_uploads(temp_db) -> None:
    client = _client()
    document = _upload(client)
    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": document["document_id"], "strategies": ["recursive"]},
    )
    assert chunking.status_code == 200, chunking.text

    body = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "restart VPN client", "source": "uploads"},
    ).json()

    assert body["available"] is True
    assert body["query_processing"]["original"] == "restart VPN client"
    assert body["query_processing"]["technique"] == "basic"
    assert body["query_processing"]["backend"] == "uploads-bm25"
    assert body["embedding"]["available"] is False
    assert body["embedding"]["backend"] == "bm25"
    assert "does not embed" in body["embedding"]["reason"]
    assert body["authorization"]["authorized_hits"] == body["hit_count"]
    assert body["authorization"]["policy_version"] == body["policy_version"]
    assert body["score_summary"]["interpretation"]
    assert body["score_summary"]["max"] == body["score_summary"]["top"]


def test_retrieval_reports_embedding_limitation_for_configured_retriever(temp_db) -> None:
    platform = build_platform_services(
        retriever=InMemoryRetriever([_hit()]),
        db_path=Path(temp_db),
        discover_mcp=False,
    )
    runtime = AgentRuntime(
        production_agent=_Graph(), model_name="Offline", platform=platform
    )
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    )

    body = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "install vpn", "source": "configured"},
    ).json()

    assert body["available"] is True
    assert body["embedding"]["available"] is False
    assert "vector store" in body["embedding"]["reason"].casefold()


def test_pdf_page_diagnostics_reports_empty_pages(tmp_path) -> None:
    from pypdf import PdfWriter

    from support_agent.rag.loaders import LoaderError, load_pdf, pdf_page_diagnostics
    from support_agent.rag.models import DocumentSpec

    path = tmp_path / "blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with path.open("wb") as handle:
        writer.write(handle)
    spec = DocumentSpec(
        id="doc-blank",
        title="Blank PDF",
        source="blank.pdf",
        source_type="pdf",
        version="1.0",
        path=path,
    )

    report = pdf_page_diagnostics(spec, path)
    assert len(report) == 1
    assert report[0]["page"] == 1
    assert report[0]["text"] == ""
    assert report[0]["cleaned_chars"] == 0
    assert report[0]["removed_line_count"] == 0

    with pytest.raises(LoaderError, match="no extractable text"):
        load_pdf(spec, path)


def test_uploaded_unicode_text_survives_the_loader(temp_db) -> None:
    client = _client()
    document = _upload(
        client,
        filename="unicode.md",
        content="# Ünïcode guide\n\n✅ Café setup with e\u0301 and 日本語 text.",
    )

    body = client.get(
        f"/api/studio/rag/documents/{document['document_id']}"
    ).json()
    joined = "\n".join(block["text"] for block in body["blocks"])
    assert "Ünïcode guide" in "\n".join(body["structure"]["sections"])
    assert "Café" in joined
    assert "日本語" in joined
    assert body["structure"]["section_count"] >= 1


# ---------------------------------------------------------------------------
# Ingestion transparency: lifecycle, folder uploads, chunk inspection
# ---------------------------------------------------------------------------


def test_upload_reports_measured_lifecycle_and_honest_embedding_status(
    temp_db,
) -> None:
    client = _client()
    body = _upload(client)

    stages = [stage["stage"] for stage in body["lifecycle"]]
    assert stages == ["received", "parsed", "stored"]
    for stage in body["lifecycle"]:
        assert stage["status"] == "completed"
        assert stage["duration_ms"] is not None and stage["duration_ms"] >= 0
        assert stage["started_at"] and stage["ended_at"]
        assert stage["error"] is None
    assert body["durations"]["parse_ms"] is not None
    assert body["durations"]["chunk_ms"] is None
    assert body["durations"]["total_ms"] >= 0
    assert body["chunk_count"] == 0
    assert body["extracted_chars"] > 0
    assert body["extracted_token_estimate"] > 0
    assert body["chunking"]["status"] == "not_run"
    # Nothing is faked: uploads are parsed only; no chunking or embedding yet.
    assert body["embedding"]["status"] == "not_run"
    assert body["embedding"]["dimensions"] is None
    assert "Stage 3" in body["embedding"]["reason"]
    assert body["indexing"]["status"] == "not_indexed"
    assert body["indexing"]["backend"] == "none"
    assert body["indexing"]["vector_store"] == "none"
    assert body["section_count"] >= 1
    assert body["page_count"] == 0  # Markdown blocks carry no page numbers.


def test_batch_upload_processes_every_file_and_reports_partial_failures(
    temp_db,
) -> None:
    client = _client()
    response = client.post(
        "/api/studio/rag/documents/batch",
        json={
            "documents": [
                {"filename": "first.md", "content": VPN_NOTES},
                {"filename": "evil.exe", "content": "MZ"},
                {
                    "filename": "bad.pdf",
                    "content_base64": base64.b64encode(
                        b"%PDF-1.4 not a real pdf"
                    ).decode(),
                },
                {
                    "filename": "second.txt",
                    "content": "MFA prompt fails.\r\n\r\nRestart the VPN client.",
                },
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["process_local"] is True
    folder = body["folder"]
    assert folder["received"] == 4
    assert folder["succeeded"] == 2
    assert folder["failed"] == 2
    assert folder["total_bytes"] > 0
    assert folder["duration_ms"] >= 0
    assert "does not stop the folder" in folder["note"]

    results = body["documents"]
    assert results[0]["uploaded"] is True
    assert results[0]["lifecycle"][-1]["stage"] == "stored"
    assert results[1]["uploaded"] is False
    assert results[1]["error"]["stage"] == "validation"
    assert "Unsupported file type" in results[1]["error"]["message"]
    assert results[2]["uploaded"] is False
    assert results[2]["error"]["stage"] == "parsed"
    failed_stage = next(
        stage for stage in results[2]["lifecycle"] if stage["status"] == "failed"
    )
    assert failed_stage["stage"] == "parsed"
    assert failed_stage["error"]
    assert results[3]["uploaded"] is True

    overview = client.get("/api/studio/rag").json()
    assert overview["uploads"]["count"] == 2
    assert overview["uploads"]["documents"][0]["embedding"]["status"] == "not_run"


def test_batch_upload_validates_folder_limits(temp_db) -> None:
    client = _client()

    empty = client.post(
        "/api/studio/rag/documents/batch", json={"documents": []}
    )
    assert empty.status_code == 422

    too_many = client.post(
        "/api/studio/rag/documents/batch",
        json={
            "documents": [
                {"filename": f"{index}.md", "content": "# a"}
                for index in range(21)
            ]
        },
    )
    assert too_many.status_code == 422

    oversized = client.post(
        "/api/studio/rag/documents/batch",
        json={
            "documents": [
                {"filename": f"{index}.md", "content": "x" * 1_000_000}
                for index in range(11)
            ]
        },
    )
    assert oversized.status_code == 422
    assert "10 MB" in oversized.json()["detail"]


def test_batch_uploads_are_scoped_to_the_access_fingerprint(temp_db) -> None:
    current = {"access": EMPLOYEE}
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: current["access"])
    )

    response = client.post(
        "/api/studio/rag/documents/batch",
        json={"documents": [{"filename": "scoped.md", "content": VPN_NOTES}]},
    )
    assert response.status_code == 200, response.text
    uploaded = response.json()["documents"][0]
    assert uploaded["tenant_id"] == "demo"
    assert uploaded["acl_tags"] == ["employee"]

    current["access"] = OTHER
    assert client.get("/api/studio/rag").json()["uploads"]["count"] == 0
    assert (
        client.get(f"/api/studio/rag/documents/{uploaded['document_id']}")
        .status_code
        == 404
    )


def test_document_detail_exposes_upload_chunks_and_configurable_text(
    temp_db,
) -> None:
    client = _client()
    long_paragraph = "word " * 900
    document = _upload(
        client,
        filename="long.md",
        content=f"# Long section\n\n{long_paragraph}",
    )

    before = client.get(
        f"/api/studio/rag/documents/{document['document_id']}"
    ).json()
    assert before["chunk_count"] == 0
    assert before["chunks"] == []

    chunked = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document["document_id"],
            "strategies": ["fixed"],
            "chunk_size": 120,
            "chunk_overlap": 20,
        },
    )
    assert chunked.status_code == 200, chunked.text
    assert chunked.json()["persisted"]["active_strategy"] == "fixed"

    default = client.get(
        f"/api/studio/rag/documents/{document['document_id']}"
    ).json()
    assert default["chunk_count"] == chunked.json()["persisted"]["chunk_count"] >= 1
    assert default["chunks"]
    assert default["chunks_truncated"] is False
    assert default["document"]["chunking"]["status"] == "completed"
    assert default["document"]["chunking"]["active_strategy"] == "fixed"
    assert default["document"]["chunking"]["chunk_size"] == 120
    chunk = default["chunks"][0]
    assert chunk["chunk_id"].startswith("chk_")
    assert chunk["ordinal"] >= 0
    assert chunk["section"] == "Long section"
    assert chunk["content"]
    assert chunk["char_count"] > 0
    assert isinstance(chunk["metadata"], dict)
    assert default["lifecycle"]
    assert default["indexing"]["status"] == "not_indexed"
    assert default["indexing"]["backend"] == "none"
    assert any(block["text_truncated"] for block in default["blocks"])

    full = client.get(
        f"/api/studio/rag/documents/{document['document_id']}?text_limit=20000"
    ).json()
    assert full["text_limit"] == 20000
    assert not any(block["text_truncated"] for block in full["blocks"])

    invalid = client.get(
        f"/api/studio/rag/documents/{document['document_id']}?text_limit=10"
    )
    assert invalid.status_code == 422


def test_text_upload_keeps_the_original_sample_next_to_normalized_blocks(
    temp_db,
) -> None:
    client = _client()
    original = "First   paragraph.\r\n\r\n\r\nSecond paragraph."
    document = _upload(client, filename="raw.txt", content=original)

    detail = client.get(
        f"/api/studio/rag/documents/{document['document_id']}"
    ).json()

    assert detail["normalization"]["original_sample"] == original
    assert [block["text"] for block in detail["blocks"]] == [
        "First paragraph.",
        "Second paragraph.",
    ]
    assert detail["chunks"] == []
    assert detail["chunk_count"] == 0

    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": document["document_id"], "strategies": ["recursive"]},
    )
    assert chunking.status_code == 200, chunking.text
    after = client.get(
        f"/api/studio/rag/documents/{document['document_id']}"
    ).json()
    assert after["chunks"]
    assert after["normalization"]["original_sample"] == original


# ---------------------------------------------------------------------------
# Full vectors, Ollama local embeddings, FAISS reconstruction, full flow
# ---------------------------------------------------------------------------


class _FakeHttpResponse:
    def __init__(self, payload: Any) -> None:
        self._body = (
            payload.encode("utf-8")
            if isinstance(payload, str)
            else json.dumps(payload).encode("utf-8")
        )

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


def _ollama_vector(text: str, dimensions: int = 8) -> list[float]:
    seed = sum(ord(char) for char in text) % 7
    return [
        round((((seed + index) % 5) - 2) * 0.25, 6)
        for index in range(dimensions)
    ]


def _fake_ollama_urlopen(
    *,
    models: list[str] | None = None,
    calls: list[dict[str, Any]] | None = None,
):
    available_models = models if models is not None else ["nomic-embed-text:latest"]

    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        method = request.get_method()
        body = None
        if getattr(request, "data", None):
            body = json.loads(request.data.decode("utf-8"))
        if calls is not None:
            calls.append({"url": url, "method": method, "body": body})
        if url.endswith("/api/tags"):
            return _FakeHttpResponse(
                {"models": [{"name": name} for name in available_models]}
            )
        if url.endswith("/api/embed"):
            payload = body or {}
            inputs = payload.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            return _FakeHttpResponse(
                {
                    "model": payload.get("model"),
                    "embeddings": [_ollama_vector(str(item)) for item in inputs],
                }
            )
        raise OSError(f"unexpected Ollama URL: {url}")

    return fake_urlopen


def _clear_embedding_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ALLOW_LIVE_PROVIDER_CALLS",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENAI_API_KEY",
        "OLLAMA_EMBEDDING_MODEL",
        "OLLAMA_BASE_URL",
        "OLLAMA_HOST",
        "EMBEDDING_PROVIDER",
        "EMBEDDING_MODEL",
        "EMBEDDING_DIM",
        "EMBEDDING_ADAPTER",
        "DATABASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_embedding_compare_returns_complete_vectors(temp_db, monkeypatch) -> None:
    _clear_embedding_env(monkeypatch)
    client = _client()

    body = client.post(
        "/api/studio/rag/embedding/compare",
        json={
            "texts": ["restart the vpn client", "vpn tunnel down"],
            "query": "restart vpn",
            "dimensions": [16, 24],
        },
    ).json()

    offline = [item for item in body["candidates"] if item["provider"] == "fake"]
    assert [item["dimensions"] for item in offline] == [16, 24]
    for candidate in offline:
        dimensions = candidate["dimensions"]
        assert len(candidate["vector_values"]) == dimensions
        assert len(candidate["query_vector_values"]) == dimensions
        assert candidate["vector_preview"] == candidate["vector_values"][:8]
        assert (
            candidate["query_vector_preview"]
            == candidate["query_vector_values"][:8]
        )
        assert all(
            isinstance(value, (int, float))
            for value in candidate["vector_values"]
        )
        assert all(
            round(value, 6) == value
            for value in candidate["vector_values"]
            + candidate["query_vector_values"]
        )
        assert candidate["vector_norm"] > 0
    assert not any(item["provider"] == "ollama" for item in body["candidates"])


def test_ollama_provider_uses_embed_api_and_discovers_dimensions(
    monkeypatch,
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _fake_ollama_urlopen(calls=calls),
    )

    provider = OllamaEmbeddingProvider(
        "nomic-embed-text", base_url="http://127.0.0.1:11434"
    )
    vectors = provider.embed_documents(["install the vpn", "restart the tunnel"])
    query = provider.embed_query("how do I install the vpn")

    assert len(vectors) == 2
    assert all(len(vector) == 8 for vector in vectors)
    assert len(query) == 8
    assert provider.dimensions == 8
    assert vectors[0] == _ollama_vector("install the vpn")
    assert query == _ollama_vector("how do I install the vpn")
    embed_calls = [call for call in calls if call["url"].endswith("/api/embed")]
    assert len(embed_calls) == 2
    assert embed_calls[0]["method"] == "POST"
    assert embed_calls[0]["body"] == {
        "model": "nomic-embed-text",
        "input": ["install the vpn", "restart the tunnel"],
    }
    assert embed_calls[1]["body"]["input"] == ["how do I install the vpn"]


def test_ollama_provider_falls_back_to_legacy_embeddings_endpoint(
    monkeypatch,
) -> None:
    paths: list[str] = []

    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        paths.append(url)
        if url.endswith("/api/embed"):
            raise OSError("404 not found")
        if url.endswith("/api/embeddings"):
            body = json.loads(request.data.decode("utf-8"))
            return _FakeHttpResponse(
                {"embedding": _ollama_vector(str(body["prompt"]), 6)}
            )
        raise OSError(f"unexpected URL: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    provider = OllamaEmbeddingProvider("legacy-model")

    vectors = provider.embed_documents(["alpha", "beta"])

    assert paths.count("http://127.0.0.1:11434/api/embed") == 1
    assert paths.count("http://127.0.0.1:11434/api/embeddings") == 2
    assert len(vectors) == 2
    assert provider.dimensions == 6


def test_ollama_provider_fails_closed_on_malformed_vectors(monkeypatch) -> None:
    def non_finite_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if url.endswith("/api/embed"):
            body = json.loads(request.data.decode("utf-8"))
            inputs = body.get("input") or []
            return _FakeHttpResponse(
                {"embeddings": [[float("nan")] * 4 for _ in inputs]}
            )
        return _FakeHttpResponse({"embedding": [float("nan"), 1.0]})

    monkeypatch.setattr(urllib.request, "urlopen", non_finite_urlopen)
    provider = OllamaEmbeddingProvider("broken-model")

    with pytest.raises(EmbeddingError, match="non-finite"):
        provider.embed_documents(["hello"])

    def malformed_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        if url.endswith("/api/embed"):
            body = json.loads(request.data.decode("utf-8"))
            inputs = body.get("input") or []
            return _FakeHttpResponse(
                {"embeddings": [[float("nan")] * 4 for _ in inputs]}
            )
        if url.endswith("/api/embeddings"):
            return _FakeHttpResponse({"embedding": ["not-a-number", 1.0]})
        raise OSError(f"unexpected URL: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", malformed_urlopen)
    with pytest.raises(EmbeddingError, match="malformed embedding vector"):
        provider.embed_documents(["hello"])


def test_ollama_status_is_absent_by_default_and_reports_configuration(
    monkeypatch,
) -> None:
    _clear_embedding_env(monkeypatch)

    absent = StudioRagLab._ollama_embedding_status()
    assert absent["available"] is False
    assert absent["configured"] is False
    assert "no local ollama" in absent["reason"].casefold()

    monkeypatch.setenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _fake_ollama_urlopen(calls=calls),
    )
    available = StudioRagLab._ollama_embedding_status()
    assert available["available"] is True
    assert available["configured"] is True
    assert available["model"] == "nomic-embed-text"
    assert available["reason"] == ""
    assert calls[0]["url"] == "http://127.0.0.1:11434/api/tags"
    assert calls[0]["method"] == "GET"

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _fake_ollama_urlopen(models=["other-model:latest"]),
    )
    missing_model = StudioRagLab._ollama_embedding_status()
    assert missing_model["available"] is False
    assert missing_model["configured"] is True
    assert "not pulled" in missing_model["reason"]

    def unreachable(*_args: Any, **_kwargs: Any):
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    offline = StudioRagLab._ollama_embedding_status()
    assert offline["available"] is False
    assert offline["configured"] is True
    assert "Could not reach Ollama" in offline["reason"]

    # The generic EMBEDDING_MODEL setting resolves the same model as settings.
    monkeypatch.delenv("OLLAMA_EMBEDDING_MODEL", raising=False)
    monkeypatch.setenv("EMBEDDING_MODEL", "nomic-embed-text")
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama_urlopen())
    aligned = StudioRagLab._ollama_embedding_status()
    assert aligned["available"] is True
    assert aligned["configured"] is True
    assert aligned["model"] == "nomic-embed-text"


def test_embedding_compare_reports_live_local_ollama_when_reachable(
    temp_db, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    monkeypatch.setenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _fake_ollama_urlopen(calls=calls),
    )
    client = _client()

    overview = client.get("/api/studio/rag").json()
    assert overview["embeddings"]["ollama"]["available"] is True
    assert overview["embeddings"]["ollama"]["configured"] is True
    assert overview["embeddings"]["ollama"]["model"] == "nomic-embed-text"

    body = client.post(
        "/api/studio/rag/embedding/compare",
        json={
            "texts": ["install the vpn client", "restart the vpn client"],
            "query": "how do I install the vpn",
            "dimensions": [16],
        },
    ).json()

    ollama = next(
        item for item in body["candidates"] if item["provider"] == "ollama"
    )
    assert ollama["available"] is True, ollama["reason"]
    assert ollama["live"] is True
    assert ollama["model"] == "nomic-embed-text"
    assert ollama["dimensions"] == 8
    assert len(ollama["vector_values"]) == 8
    assert len(ollama["query_vector_values"]) == 8
    assert ollama["vector_values"] == _ollama_vector("install the vpn client")
    assert ollama["query_vector_values"] == _ollama_vector(
        "how do I install the vpn"
    )
    assert ollama["vector_preview"] == ollama["vector_values"][:8]
    assert len(ollama["similarities"]) == 2
    assert ollama["vector_bytes_estimate"] == 8 * 4
    assert ollama["storage_bytes_estimate"] == 8 * 4 * 2
    assert "Ollama" in ollama["note"]
    assert sum(
        1 for call in calls if call["url"].endswith("/api/embed")
    ) == 2


class _ReconstructingIndex:
    ntotal = 3
    d = 4

    def __init__(self) -> None:
        self.calls: list[int] = []

    def reconstruct(self, position: int) -> list[float]:
        self.calls.append(position)
        return [float(position), 0.25, -0.5, 1.0]


class _ReconstructingVectorStore(_FakeVectorStore):
    def __init__(self) -> None:
        super().__init__()
        self.index = _ReconstructingIndex()
        self.index_to_docstore_id = {0: "1", 1: "2", 2: "3"}
        self.embedding_function = SimpleNamespace(model="fake-hash-v1")


class _ReconstructingRetriever(_FakeRetriever):
    def __init__(self) -> None:
        self.vectorstore = _ReconstructingVectorStore()


def test_vector_store_reconstructs_authorized_faiss_vectors_only(
    tmp_path, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    lab = StudioRagLab(
        retriever=_ReconstructingRetriever(),
        project_root=tmp_path,
        manifest_path=tmp_path / "missing-manifest.yaml",
    )

    employee = lab.vector_store(EMPLOYEE)
    employee_faiss = employee["faiss"]
    assert employee_faiss["available"] is True
    assert employee_faiss["vectors"]["available"] is True
    assert "FAISS index" in employee_faiss["vectors"]["reason"]
    assert len(employee_faiss["chunks"]) == 1
    chunk = employee_faiss["chunks"][0]
    assert chunk["vector_values"] == [0.0, 0.25, -0.5, 1.0]
    assert chunk["vector_preview"] == [0.0, 0.25, -0.5, 1.0]
    assert chunk["vector_dimension"] == 4
    assert employee_faiss["embedding"]["model"] == "fake-hash-v1"
    # Unauthorized admin and other-tenant records are never reconstructed.
    index = lab.retriever.vectorstore.index
    assert index.calls == [0]

    admin = lab.vector_store(ADMIN)
    admin_faiss = admin["faiss"]
    assert admin_faiss["vectors"]["available"] is True
    assert admin_faiss["chunk_count"] == 2
    assert admin_faiss["chunks"][0]["vector_values"] == [0.0, 0.25, -0.5, 1.0]
    assert admin_faiss["chunks"][1]["vector_values"] == [
        1.0,
        0.25,
        -0.5,
        1.0,
    ]
    assert index.calls == [0, 0, 1]

    # A dimension mismatch or missing reconstruct fails closed.
    assert StudioRagLab._reconstruct_faiss_vector(index, 0, 8) is None
    assert StudioRagLab._reconstruct_faiss_vector(SimpleNamespace(), 0, 4) is None


def test_full_upload_chunk_embed_vector_retrieval_flow_is_honest(
    temp_db, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    client = _client()

    # 1. Upload: extraction only; no chunking, embeddings, or indexing yet.
    upload = _upload(client)
    document_id = upload["document_id"]
    assert upload["uploaded"] is True
    assert upload["chunk_count"] == 0
    assert upload["chunking"]["status"] == "not_run"
    assert upload["extracted_chars"] > 0
    assert upload["embedding"]["status"] == "not_run"
    assert upload["indexing"]["status"] == "not_indexed"
    assert upload["indexing"]["backend"] == "none"
    assert upload["indexing"]["vector_store"] == "none"

    # 2. Stage 2 chunking persists active chunks for the uploaded document.
    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document_id,
            "strategies": ["fixed", "recursive", "sentence", "heading"],
            "chunk_size": 80,
            "chunk_overlap": 10,
        },
    )
    assert chunking.status_code == 200, chunking.text
    chunking_body = chunking.json()
    assert chunking_body["persisted"]["active_strategy"] == "fixed"
    assert chunking_body["persisted"]["chunk_count"] >= 1
    assert chunking_body["persisted"]["downstream_invalidated"] is False
    assert chunking_body["persisted"]["chunk_config"]["chunk_size"] == 80
    strategies = {
        item["strategy"]: item for item in chunking_body["strategies"]
    }
    assert set(strategies) == {"fixed", "recursive", "sentence", "heading"}
    for name, entry in strategies.items():
        assert entry["available"] is True, name
        assert entry["chunk_count"] >= 1
        assert entry["total_chars"] > 0
        assert entry["chunks"][0]["content"]

    detail = client.get(
        f"/api/studio/rag/documents/{document_id}"
    ).json()
    assert detail["chunks"]
    assert detail["chunks"][0]["content"]
    assert detail["document"]["chunking"]["status"] == "completed"
    assert detail["document"]["chunking"]["active_strategy"] == "fixed"
    assert detail["document"]["chunking"]["chunk_size"] == 80
    assert detail["document"]["chunking"]["strategies"] == [
        "fixed",
        "recursive",
        "sentence",
        "heading",
    ]
    assert detail["indexing"]["status"] == "not_indexed"

    # 3. Stage 3 embeddings use the persisted Stage 2 chunks of this document.
    embeddings = client.post(
        "/api/studio/rag/embedding/compare",
        json={
            "document_id": document_id,
            "query": "How do I install the VPN client?",
            "dimensions": [32, 64],
        },
    )
    assert embeddings.status_code == 200, embeddings.text
    embedding_body = embeddings.json()
    assert embedding_body["available"] is True
    assert embedding_body["source"] == "document"
    assert embedding_body["sample_count"] == min(8, detail["chunk_count"])
    assert embedding_body["persisted"]["document_id"] == document_id
    assert embedding_body["vector_count"] == embedding_body["sample_count"]
    assert embedding_body["document"]["embedding"]["status"] == "completed"
    assert embedding_body["document"]["vector_count"] == embedding_body["vector_count"]
    fake_candidates = [
        item
        for item in embedding_body["candidates"]
        if item["provider"] == "fake"
    ]
    assert [item["dimensions"] for item in fake_candidates] == [32, 64]
    for candidate in fake_candidates:
        assert len(candidate["vector_values"]) == candidate["dimensions"]
        assert len(candidate["query_vector_values"]) == candidate["dimensions"]
        assert candidate["similarities"]
    gemini = next(
        item
        for item in embedding_body["candidates"]
        if item["provider"] == "gemini"
    )
    assert gemini["available"] is False
    assert "ALLOW_LIVE_PROVIDER_CALLS" in gemini["reason"]
    assert not any(
        item["provider"] == "ollama"
        for item in embedding_body["candidates"]
    )

    # 4. Vector storage shows Stage 3 session vectors separately from FAISS.
    vector_store = client.get("/api/studio/rag/vector-store").json()
    assert vector_store["available"] is True
    assert vector_store["faiss"]["available"] is False
    assert vector_store["faiss"]["reason"]
    assert vector_store["pgvector"]["available"] is False
    assert vector_store["uploads"]["count"] == 1
    assert (
        vector_store["uploads"]["documents"][0]["document_id"] == document_id
    )
    assert vector_store["uploads"]["chunk_count"] == detail["chunk_count"]
    assert vector_store["session"]["vector_count"] == embedding_body["vector_count"]
    session_document = vector_store["session"]["documents"][0]
    assert session_document["document_id"] == document_id
    assert session_document["vector_count"] == embedding_body["vector_count"]
    assert session_document["vectors"][0]["content_preview"]

    # 5. Changing Stage 2 configuration invalidates embeddings and downstream.
    rechunked = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document_id,
            "strategies": ["fixed"],
            "chunk_size": 40,
            "chunk_overlap": 5,
        },
    )
    assert rechunked.status_code == 200, rechunked.text
    assert rechunked.json()["persisted"]["downstream_invalidated"] is True
    assert rechunked.json()["persisted"]["chunk_config"]["chunk_size"] == 40
    after_change = client.get("/api/studio/rag/vector-store").json()
    assert after_change["session"]["vector_count"] == 0
    assert after_change["session"]["documents"] == []
    detail_after = client.get(
        f"/api/studio/rag/documents/{document_id}"
    ).json()
    assert detail_after["document"]["embedding"]["status"] == "not_run"
    assert detail_after["document"]["vector_count"] == 0
    assert detail_after["document"]["chunking"]["chunk_size"] == 40
    assert detail_after["chunks"]

    reembedded = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": document_id, "dimensions": [32]},
    )
    assert reembedded.status_code == 200, reembedded.text
    reembedded_body = reembedded.json()
    assert reembedded_body["vector_count"] == min(
        8, rechunked.json()["persisted"]["chunk_count"]
    )
    final_store = client.get("/api/studio/rag/vector-store").json()
    assert final_store["session"]["vector_count"] == reembedded_body["vector_count"]

    # 6. Retrieval: scoped BM25 search over the current document's chunks.
    retrieval = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "install VPN client",
            "source": "uploads",
            "k": 3,
            "document_id": document_id,
        },
    )
    assert retrieval.status_code == 200, retrieval.text
    retrieval_body = retrieval.json()
    assert retrieval_body["available"] is True
    assert retrieval_body["scope"]["document_id"] == document_id
    assert retrieval_body["scope"]["kind"] == "upload"
    assert retrieval_body["scope"]["restricted"] is True
    assert retrieval_body["backend"] == "uploads-bm25"
    assert retrieval_body["hit_count"] >= 1
    assert retrieval_body["hits"][0]["document_id"] == document_id
    assert retrieval_body["hits"][0]["snippet"]
    assert retrieval_body["embedding"]["available"] is False
    assert retrieval_body["embedding"]["backend"] == "bm25"
    assert "does not embed" in retrieval_body["embedding"]["reason"]
    assert (
        retrieval_body["authorization"]["authorized_hits"]
        == retrieval_body["hit_count"]
    )


def test_retrieval_document_scope_filters_uploads_and_never_leaks_other_documents(
    temp_db,
) -> None:
    current = {"access": EMPLOYEE}
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    app = create_app(runtime, access_resolver=lambda request: current["access"])
    client = TestClient(app)

    vpn = _upload(
        client,
        filename="vpn.md",
        content="# VPN\n\nRestart the VPN client and approve the MFA prompt.",
    )
    printer = _upload(
        client,
        filename="printer.md",
        content="# Printer\n\nLoad paper into tray two before printing.",
    )
    unchunked = _upload(
        client,
        filename="other.md",
        content="# Other\n\nA different document entirely.",
    )
    for document in (vpn, printer):
        response = client.post(
            "/api/studio/rag/chunking/run",
            json={
                "document_id": document["document_id"],
                "strategies": ["fixed"],
                "chunk_size": 200,
                "chunk_overlap": 0,
            },
        )
        assert response.status_code == 200, response.text

    wrong_terms = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "load paper into tray two",
            "source": "uploads",
            "document_id": vpn["document_id"],
            "k": 5,
        },
    )
    assert wrong_terms.status_code == 200, wrong_terms.text
    wrong_body = wrong_terms.json()
    assert wrong_body["available"] is True
    assert wrong_body["scope"]["document_id"] == vpn["document_id"]
    assert wrong_body["scope"]["kind"] == "upload"
    assert wrong_body["scope"]["restricted"] is True
    assert wrong_body["hits"] == []
    assert wrong_body["zero_hit"] is True

    scoped = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "load paper tray two",
            "source": "uploads",
            "document_id": printer["document_id"],
            "k": 5,
        },
    )
    assert scoped.status_code == 200, scoped.text
    scoped_body = scoped.json()
    assert scoped_body["hit_count"] >= 1
    assert {
        hit["document_id"] for hit in scoped_body["hits"]
    } == {printer["document_id"]}

    both = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "VPN client MFA",
            "source": "both",
            "document_id": vpn["document_id"],
        },
    )
    assert both.status_code == 200, both.text
    both_body = both.json()
    assert both_body["available"] is True
    assert both_body["sources_used"] == ["uploads"]
    assert both_body["notes"]
    assert all(
        hit["document_id"] == vpn["document_id"] for hit in both_body["hits"]
    )

    unchunked_response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "different document",
            "source": "uploads",
            "document_id": unchunked["document_id"],
        },
    )
    assert unchunked_response.status_code == 200
    assert unchunked_response.json()["available"] is False
    assert "Stage 2 chunking" in unchunked_response.json()["reason"]

    invalid_source = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "VPN",
            "source": "configured",
            "document_id": vpn["document_id"],
        },
    )
    assert invalid_source.status_code == 422
    assert "uploaded document" in invalid_source.json()["detail"]

    current["access"] = OTHER
    foreign = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "VPN",
            "source": "uploads",
            "document_id": vpn["document_id"],
        },
    )
    assert foreign.status_code == 404


def test_retrieval_document_scope_filters_shared_corpus_and_excludes_uploads(
    temp_db,
) -> None:
    pdf_hit = RetrievalHit(
        chunk_id="c-pdf",
        document_id="doc-vpn-user-guide",
        title="VPN Client 6.8 or higher for Windows User Guide",
        version="2020.10",
        content="Install the VPN client from the company portal.",
        document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
        page=1,
        section="Install",
        backend="memory",
    )
    inactive_hit = RetrievalHit(
        chunk_id="c-mac",
        document_id="doc-vpn-macos",
        title="VPN Client Setup — macOS",
        version="1.0",
        content="Install the macOS VPN client from the company portal.",
        document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
        page=1,
        section="Install",
        backend="memory",
    )
    platform = build_platform_services(
        retriever=InMemoryRetriever([pdf_hit, inactive_hit]),
        db_path=Path(temp_db),
        discover_mcp=False,
    )
    runtime = AgentRuntime(
        production_agent=_Graph(), model_name="Offline", platform=platform
    )
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    )
    upload = _upload(client)
    assert (
        client.post(
            "/api/studio/rag/chunking/run",
            json={"document_id": upload["document_id"], "strategies": ["recursive"]},
        ).status_code
        == 200
    )

    scoped = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "install VPN client",
            "source": "configured",
            "document_id": "doc-vpn-user-guide",
            "k": 5,
        },
    )
    assert scoped.status_code == 200, scoped.text
    scoped_body = scoped.json()
    assert scoped_body["available"] is True
    assert scoped_body["scope"]["kind"] == "shared_corpus"
    assert scoped_body["scope"]["document_id"] == "doc-vpn-user-guide"
    assert scoped_body["hit_count"] == 1
    assert scoped_body["hits"][0]["document_id"] == "doc-vpn-user-guide"

    both = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "install VPN client",
            "source": "both",
            "document_id": "doc-vpn-user-guide",
        },
    )
    assert both.status_code == 200, both.text
    both_body = both.json()
    assert both_body["sources_used"] == ["configured"]
    assert all(
        hit["document_id"] == "doc-vpn-user-guide" for hit in both_body["hits"]
    )
    assert any("Document scope restricts" in note for note in both_body["notes"])

    uploads_source = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "VPN",
            "source": "uploads",
            "document_id": "doc-vpn-user-guide",
        },
    )
    assert uploads_source.status_code == 200
    assert uploads_source.json()["available"] is False
    assert "shared-corpus" in uploads_source.json()["reason"]

    inactive = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "VPN",
            "source": "configured",
            "document_id": "doc-vpn-windows",
        },
    )
    assert inactive.status_code == 404


def test_chunking_run_is_scoped_to_current_session_uploads(temp_db) -> None:
    current = {"access": EMPLOYEE}
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    app = create_app(runtime, access_resolver=lambda request: current["access"])
    client = TestClient(app)
    document = _upload(client)

    shared = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": "doc-vpn-user-guide", "strategies": ["recursive"]},
    )
    assert shared.status_code == 422
    assert "uploaded in this session" in shared.json()["detail"]

    inactive = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": "doc-vpn-windows", "strategies": ["recursive"]},
    )
    assert inactive.status_code == 404

    current["access"] = OTHER
    foreign = client.post(
        "/api/studio/rag/chunking/run",
        json={"document_id": document["document_id"], "strategies": ["recursive"]},
    )
    assert foreign.status_code == 404


def test_clear_session_removes_only_callers_rag_artifacts_and_preserves_shared_and_other_callers(
    temp_db,
) -> None:
    current = {"access": EMPLOYEE}
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    app = create_app(runtime, access_resolver=lambda request: current["access"])
    client = TestClient(app)
    studio = app.state.studio

    vpn = _upload(client, filename="vpn.md", content=VPN_NOTES)
    assert (
        client.post(
            "/api/studio/rag/chunking/run",
            json={"document_id": vpn["document_id"], "strategies": ["recursive"]},
        ).status_code
        == 200
    )
    embedding = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": vpn["document_id"], "dimensions": [16]},
    )
    assert embedding.status_code == 200, embedding.text
    vector_count = embedding.json()["vector_count"]
    assert vector_count >= 1
    detail = client.get(
        f"/api/studio/rag/documents/{vpn['document_id']}"
    ).json()
    chunk_count = detail["chunk_count"]
    assert chunk_count >= 1
    saved = client.post(
        "/api/studio/experiments",
        json={
            "name": "alice chunking",
            "kind": "chunking",
            "document_id": vpn["document_id"],
            "config": {"chunking": {"strategy": "recursive"}},
            "metrics": {"chunk_count": chunk_count},
        },
    )
    assert saved.status_code == 200, saved.text
    temp_files = list(
        studio.rag.uploads.temp_dir().glob(f"{vpn['document_id']}*")
    )
    assert temp_files

    corpus_before = client.get("/api/studio/rag").json()["corpus"][
        "document_count"
    ]
    assert corpus_before >= 1

    # Another caller has their own upload, chunks, embeddings, and experiment.
    current["access"] = OTHER
    other = _upload(
        client,
        filename="bob.txt",
        content="Load paper into tray two before printing.",
    )
    assert (
        client.post(
            "/api/studio/rag/chunking/run",
            json={"document_id": other["document_id"], "strategies": ["recursive"]},
        ).status_code
        == 200
    )
    other_embedding = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": other["document_id"], "dimensions": [16]},
    )
    assert other_embedding.status_code == 200, other_embedding.text
    other_vectors = other_embedding.json()["vector_count"]
    assert (
        client.post(
            "/api/studio/experiments",
            json={
                "name": "bob retrieval",
                "kind": "retrieval",
                "document_id": other["document_id"],
            },
        ).status_code
        == 200
    )

    # Clear Alice's session only.
    current["access"] = EMPLOYEE
    cleared = client.post("/api/studio/rag/session/clear")
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["cleared"] is True
    assert body["scope"] == "access_fingerprint"
    assert body["errors"] == []
    removed = body["removed"]
    assert removed["uploaded_documents"] == 1
    assert removed["extracted_documents"] == 1
    assert removed["chunks"] == chunk_count
    assert removed["embeddings"] == 1
    assert removed["vectors"] == vector_count
    assert removed["experiments"] == 1
    assert removed["temp_files"] >= 1
    assert body["preserved"]["shared_corpus_documents"] == corpus_before
    assert body["preserved"]["other_callers"] is True
    assert "preserved" in body["preserved"]["note"].casefold()
    assert all(not path.exists() for path in temp_files)

    overview = client.get("/api/studio/rag").json()
    assert overview["uploads"]["count"] == 0
    assert overview["uploads"]["documents"] == []
    assert overview["corpus"]["document_count"] == corpus_before
    vector_store = client.get("/api/studio/rag/vector-store").json()
    assert vector_store["session"]["vector_count"] == 0
    assert vector_store["session"]["documents"] == []
    assert client.get("/api/studio/experiments").json()["count"] == 0
    assert (
        client.get(f"/api/studio/rag/documents/{vpn['document_id']}").status_code
        == 404
    )
    # Shared corpus documents remain accessible after clearing.
    assert client.get("/api/studio/rag/documents/doc-vpn-user-guide").status_code == 200

    # Bob's data is untouched.
    current["access"] = OTHER
    assert client.get("/api/studio/rag").json()["uploads"]["count"] == 1
    assert client.get("/api/studio/experiments").json()["count"] == 1
    bob_store = client.get("/api/studio/rag/vector-store").json()
    assert bob_store["session"]["vector_count"] == other_vectors
    assert (
        client.get(f"/api/studio/rag/documents/{other['document_id']}").status_code
        == 200
    )

    # DELETE alias clears Bob's session and an empty clear is idempotent.
    alias = client.delete("/api/studio/rag/session")
    assert alias.status_code == 200, alias.text
    alias_body = alias.json()
    assert alias_body["cleared"] is True
    assert alias_body["removed"]["uploaded_documents"] == 1
    assert alias_body["removed"]["experiments"] == 1
    assert client.get("/api/studio/rag").json()["uploads"]["count"] == 0
    assert client.get("/api/studio/experiments").json()["count"] == 0
    again = client.delete("/api/studio/rag/session")
    assert again.status_code == 200
    assert again.json()["cleared"] is True
    assert again.json()["removed"]["uploaded_documents"] == 0


def test_clear_session_fails_closed_on_partial_temp_deletion(
    temp_db, monkeypatch
) -> None:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    app = create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    client = TestClient(app)
    studio = app.state.studio
    upload = _upload(client)
    assert (
        client.post(
            "/api/studio/rag/chunking/run",
            json={"document_id": upload["document_id"], "strategies": ["recursive"]},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/studio/rag/embedding/compare",
            json={"document_id": upload["document_id"], "dimensions": [16]},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/studio/experiments",
            json={
                "name": "will be deleted",
                "kind": "chunking",
                "document_id": upload["document_id"],
            },
        ).status_code
        == 200
    )
    original_unlink = Path.unlink

    def failing_unlink(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.name.startswith(upload["document_id"]):
            raise OSError("permission denied at /private/secret/uploads")
        original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", failing_unlink)
    response = client.post("/api/studio/rag/session/clear")
    assert response.status_code == 500
    body = response.json()
    assert body["cleared"] is False
    assert body["errors"] == ["A temporary uploaded file could not be removed."]
    assert body["detail"]
    assert "secret" not in response.text.casefold()
    assert "permission" not in response.text.casefold()
    assert body["removed"]["uploaded_documents"] == 1
    assert body["removed"]["vectors"] >= 1
    assert body["removed"]["experiments"] == 1
    # In-memory session data is still gone so refresh shows a clean workspace.
    assert client.get("/api/studio/rag").json()["uploads"]["count"] == 0
    assert client.get("/api/studio/experiments").json()["count"] == 0
    for leftover in studio.rag.uploads.temp_dir().glob(
        f"{upload['document_id']}*"
    ):
        original_unlink(leftover)


def test_clear_session_fails_closed_if_experiment_deletion_fails(
    temp_db, monkeypatch
) -> None:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    app = create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    client = TestClient(app)
    studio = app.state.studio
    upload = _upload(client)
    assert upload["uploaded"] is True

    def fail_delete(_fingerprint: str) -> int:
        raise RuntimeError("sqlite locked at /private/secret.db")

    monkeypatch.setattr(
        studio.experiments, "delete_all_for_access", fail_delete
    )
    response = client.post("/api/studio/rag/session/clear")
    assert response.status_code == 500
    body = response.json()
    assert body["cleared"] is False
    assert body["errors"] == ["Saved experiments could not be cleared."]
    assert body["detail"]
    assert "/private/secret" not in response.text
    assert body["removed"]["uploaded_documents"] == 1
    assert body["removed"]["experiments"] == 0
    assert client.get("/api/studio/rag").json()["uploads"]["count"] == 0


def _upload_and_chunk_for_semantic(client: TestClient) -> str:
    uploaded = _upload(client)
    document_id = str(uploaded["document_id"])
    chunked = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document_id,
            "strategies": ["recursive"],
            "chunk_size": 80,
            "chunk_overlap": 10,
        },
    )
    assert chunked.status_code == 200, chunked.text
    return document_id


def test_retrieval_uses_session_vectors_with_the_stored_model(
    temp_db, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama_urlopen())
    client = _client()
    document_id = _upload_and_chunk_for_semantic(client)

    generated = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert generated.status_code == 200, generated.text
    generated_body = generated.json()
    assert generated_body["provider"] == "ollama"
    assert generated_body["dimensions"] == 8
    assert generated_body["persisted"]["vector_count"] >= 1

    retrieval = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "install the vpn client",
            "source": "uploads",
            "k": 3,
            "document_id": document_id,
        },
    )
    assert retrieval.status_code == 200, retrieval.text
    body = retrieval.json()
    assert body["available"] is True
    assert body["backend"] == "uploads-semantic"
    assert body["scope"]["document_id"] == document_id
    assert body["embedding"]["available"] is True
    assert body["embedding"]["model_id"] == "ollama:nomic-embed-text:latest"
    assert body["embedding"]["dimensions"] == 8
    assert body["hits"]
    assert body["hits"][0]["backend"] == "uploads-semantic"
    assert any("stored session model" in note for note in body["notes"])

    unscoped = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "install the vpn client", "source": "uploads", "k": 3},
    )
    assert unscoped.status_code == 200, unscoped.text
    unscoped_body = unscoped.json()
    assert unscoped_body["backend"] == "uploads-semantic"
    assert unscoped_body["embedding"]["model_id"] == (
        "ollama:nomic-embed-text:latest"
    )


def test_embedding_generation_fails_closed_without_fake_fallback(
    temp_db, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    client = _client()
    document_id = _upload_and_chunk_for_semantic(client)

    def unreachable(request: Any, timeout: float | None = None):
        del request, timeout
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    response = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert response.status_code == 422
    assert "Ollama" in response.json()["detail"]

    store = client.get("/api/studio/rag/vector-store").json()
    assert store["session"]["vector_count"] == 0
    detail = client.get(f"/api/studio/rag/documents/{document_id}").json()
    assert detail["document"]["embedding"]["status"] == "not_run"
    assert detail["document"]["vector_count"] == 0


def test_retrieval_rejects_query_vectors_from_a_different_model(
    temp_db, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama_urlopen())
    client = _client()
    document_id = _upload_and_chunk_for_semantic(client)
    generated = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert generated.status_code == 200, generated.text

    def mismatched_query_model(
        provider: str,
        model: str,
        texts: list[str],
        *,
        dimensions: int | None = None,
    ) -> dict[str, Any]:
        del provider, model, dimensions
        return {
            "provider": "fake",
            "provider_label": "Offline hash probe",
            "model": "fake-hash-v1",
            "model_id": "fake:fake-hash-v1",
            "dimensions": 8,
            "vectors": [[0.0] * 8 for _ in texts],
            "vector_previews": [[0.0] * 8 for _ in texts],
            "norms": [0.0 for _ in texts],
            "observed_unit_length": False,
            "latency_ms": 0.1,
            "explanation": {},
            "offline_probe": True,
        }

    monkeypatch.setattr(
        "support_agent.studio.rag_lab.generate_embeddings",
        mismatched_query_model,
    )
    response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "install the vpn client",
            "source": "uploads",
            "document_id": document_id,
        },
    )
    assert response.status_code == 502
    assert "did not match" in response.json()["detail"]

    def mismatched_query_dimensions(
        provider: str,
        model: str,
        texts: list[str],
        *,
        dimensions: int | None = None,
    ) -> dict[str, Any]:
        del dimensions
        return {
            "provider": provider,
            "provider_label": "Ollama (local)",
            "model": model,
            "model_id": f"{provider}:{model}",
            "dimensions": 4,
            "vectors": [[0.0] * 4 for _ in texts],
            "vector_previews": [[0.0] * 4 for _ in texts],
            "norms": [0.0 for _ in texts],
            "observed_unit_length": False,
            "latency_ms": 0.1,
            "explanation": {},
            "offline_probe": False,
        }

    monkeypatch.setattr(
        "support_agent.studio.rag_lab.generate_embeddings",
        mismatched_query_dimensions,
    )
    dimension_response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "install the vpn client",
            "source": "uploads",
            "document_id": document_id,
        },
    )
    assert dimension_response.status_code == 502
    assert "dimension did not match" in dimension_response.json()["detail"]


def test_retrieval_fails_explicitly_when_query_embedding_fails(
    temp_db, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama_urlopen())
    client = _client()
    document_id = _upload_and_chunk_for_semantic(client)
    generated = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": document_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert generated.status_code == 200, generated.text

    def unreachable(*_args: Any, **_kwargs: Any):
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "install the vpn client",
            "source": "uploads",
            "document_id": document_id,
        },
    )
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "Query embedding failed" in detail
    assert "No fake-hash or lexical fallback was used" in detail


def test_retrieval_rejects_mixed_embedding_models_between_uploads(
    temp_db, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama_urlopen())
    client = _client()
    first_id = _upload_and_chunk_for_semantic(client)
    second_id = _upload_and_chunk_for_semantic(client)
    for document_id, model in (
        (first_id, "nomic-embed-text:latest"),
        (second_id, "mxbai-embed-large:latest"),
    ):
        generated = client.post(
            "/api/studio/rag/embedding/generate",
            json={
                "document_id": document_id,
                "provider": "ollama",
                "model": model,
            },
        )
        assert generated.status_code == 200, generated.text

    unscoped = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "install the vpn client", "source": "uploads"},
    )
    assert unscoped.status_code == 502
    assert "different embedding models" in unscoped.json()["detail"]

    scoped = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "install the vpn client",
            "source": "uploads",
            "document_id": first_id,
        },
    )
    assert scoped.status_code == 200, scoped.text
    scoped_body = scoped.json()
    assert scoped_body["backend"] == "uploads-semantic"
    assert scoped_body["embedding"]["model_id"] == (
        "ollama:nomic-embed-text:latest"
    )
    assert scoped_body["embedding"]["dimensions"] == 8


def test_retrieval_rejects_partial_real_embedding_coverage(
    temp_db, monkeypatch
) -> None:
    _clear_embedding_env(monkeypatch)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama_urlopen())
    client = _client()
    embedded_id = _upload_and_chunk_for_semantic(client)
    _upload_and_chunk_for_semantic(client)
    generated = client.post(
        "/api/studio/rag/embedding/generate",
        json={
            "document_id": embedded_id,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert generated.status_code == 200, generated.text

    unscoped = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "install the vpn client", "source": "uploads"},
    )
    assert unscoped.status_code == 502
    assert "others do not" in unscoped.json()["detail"]


def test_stage_reads_restore_persisted_results_without_reprocessing(
    temp_db, monkeypatch
) -> None:
    """Navigating back and forth must only read persisted stage results."""

    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    client = _client()
    document = _upload(client)
    doc_id = document["document_id"]

    chunked = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": doc_id,
            "strategies": ["recursive"],
            "chunk_size": 80,
            "chunk_overlap": 10,
        },
    )
    assert chunked.status_code == 200, chunked.text
    embedded = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": doc_id, "dimensions": [16]},
    )
    assert embedded.status_code == 200, embedded.text
    vector_count = embedded.json()["vector_count"]
    assert vector_count >= 1

    first_detail = client.get(f"/api/studio/rag/documents/{doc_id}").json()
    first_store = client.get("/api/studio/rag/vector-store").json()
    chunk_ids = [item["chunk_id"] for item in first_detail["chunks"]]
    stored_ids = [
        item["chunk_id"]
        for item in first_store["session"]["documents"][0]["vectors"]
    ]
    assert chunk_ids
    assert stored_ids
    assert first_detail["document"]["chunking"]["active_strategy"] == "recursive"
    assert first_detail["document"]["chunking"]["chunk_size"] == 80
    assert first_detail["document"]["chunking"]["chunk_overlap"] == 10
    vectors_updated_at = first_detail["document"]["chunking"]["updated_at"]

    # Navigating away and back (including a refresh) only re-reads state.
    for _ in range(3):
        detail = client.get(f"/api/studio/rag/documents/{doc_id}").json()
        store = client.get("/api/studio/rag/vector-store").json()
        assert [item["chunk_id"] for item in detail["chunks"]] == chunk_ids
        assert detail["document"]["chunking"]["chunk_size"] == 80
        assert detail["document"]["chunking"]["updated_at"] == vectors_updated_at
        assert store["session"]["vector_count"] == vector_count
        assert [
            item["chunk_id"]
            for item in store["session"]["documents"][0]["vectors"]
        ] == stored_ids


def test_retrieval_rerank_technique_configures_top_k_and_top_n(temp_db) -> None:
    hits = [
        RetrievalHit(
            chunk_id=f"chk_{index}",
            document_id=(
                "doc-password" if index == 4 else f"doc-other-{index}"
            ),
            title=(
                "VPN Password Guide"
                if index == 4
                else f"Unrelated Guide {index}"
            ),
            version="1.0",
            content=(
                "Reset the VPN password from the identity portal."
                if index == 4
                else f"Cafeteria and parking note {index}."
            ),
            document_access=DocumentAccess(
                tenant_id="demo", acl_tags=("employee",)
            ),
            page=index + 1,
            section="Password Reset" if index == 4 else "General",
            score=0.95 - index * 0.1,
            metadata={"source": f"doc-{index}.md"},
            backend="memory",
        )
        for index in range(6)
    ]
    platform = build_platform_services(
        retriever=InMemoryRetriever(hits),
        db_path=Path(temp_db),
        discover_mcp=False,
    )
    runtime = AgentRuntime(
        production_agent=_Graph(), model_name="Offline", platform=platform
    )
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    )
    response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "reset vpn password",
            "source": "configured",
            "technique": "rerank",
            "k": 5,
            "retrieval_top_k": 6,
            "rerank_top_n": 2,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["technique"] == "rerank"
    assert body["backend"] == "reranked"
    assert body["hit_count"] == 2
    assert len(body["hits"]) == 2
    assert body["hits"][0]["document_id"] == "doc-password"
    assert body["hits"][0]["page"] == 5
    assert body["hits"][0]["section"] == "Password Reset"
    assert body["authorization"]["authorized_hits"] == 2
    rerank = body["rerank"]
    assert rerank["strategy"] == "lexical"
    assert rerank["retrieval_top_k"] == 6
    assert rerank["rerank_top_n"] == 2
    assert rerank["candidate_count"] == 6
    assert rerank["candidate_k"] == 6
    assert rerank["output_count"] == 2
    assert rerank["fallback_used"] is False
    assert rerank["after"][0]["chunk_id"] == "chk_4"
    assert rerank["before"][0]["chunk_id"] == "chk_0"

    bad = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "reset vpn password",
            "source": "configured",
            "technique": "rerank",
            "retrieval_top_k": 21,
        },
    )
    assert bad.status_code == 422
