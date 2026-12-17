"""HTTP and unit tests for the additive RAG Studio surface."""

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

from fastapi.testclient import TestClient

from support_agent.platform.services import build_platform_services
from support_agent.rag.access import AccessContextError, DocumentAccess, RetrievalAccess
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


def test_markdown_upload_is_chunked_and_listed(temp_db) -> None:
    client = _client()
    body = _upload(client)

    assert body["uploaded"] is True
    assert body["available"] is True
    assert body["filename"] == "vpn-notes.md"
    assert body["source_type"] == "markdown"
    assert body["tenant_id"] == "demo"
    assert body["acl_tags"] == ["employee"]
    assert body["synthetic"] is True
    assert body["chunk_count"] >= 1
    assert body["token_estimate"] > 0
    assert body["process_local"] is True
    assert "this process only" in body["note"]

    overview = client.get("/api/studio/rag").json()
    assert overview["uploads"]["count"] == 1
    assert overview["uploads"]["documents"][0]["document_id"] == body["document_id"]
    assert overview["uploads"]["process_local"] is True
    # The manifest corpus is filtered by the real authorization policy.
    assert overview["corpus"]["available"] is True
    assert overview["corpus"]["policy_version"]
    assert all(
        "employee" in document["acl_tags"] or not document["acl_tags"]
        for document in overview["corpus"]["documents"]
    )


def test_text_upload_normalizes_paragraph_blocks(temp_db) -> None:
    client = _client()
    body = _upload(
        client,
        filename="notes.txt",
        content="First paragraph about VPN.\r\n\r\n\r\nSecond paragraph.",
    )

    assert body["source_type"] == "text"
    assert body["block_count"] == 2
    assert body["chunk_count"] >= 2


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


def test_chunking_runs_every_strategy_and_semantic_fails_closed(temp_db) -> None:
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
    semantic = by_strategy["semantic"]
    assert semantic["available"] is False
    assert "not implemented" in semantic["reason"]
    assert semantic["chunks"] == []
    for strategy in (
        "recursive",
        "fixed",
        "structure",
        "sliding_window",
        "semantic_embedding",
        "parent_child",
    ):
        entry = by_strategy[strategy]
        assert entry["available"] is True, strategy
        assert entry["chunk_count"] >= 1, strategy
        assert entry["total_chars"] > 0, strategy
        assert entry["total_tokens"] > 0, strategy
        assert entry["chunks"], strategy
        preview = entry["chunks"][0]
        assert preview["chunk_id"].startswith("chk_")
        assert preview["char_count"] > 0
    parent = by_strategy["parent_child"]["chunks"][0]
    assert parent["metadata"]["parent_id"].startswith("par_")
    assert parent["parent_context_available"] is True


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


def test_embedding_compare_can_use_an_uploaded_document(temp_db, monkeypatch) -> None:
    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    client = _client()
    document = _upload(client)

    body = client.post(
        "/api/studio/rag/embedding/compare",
        json={"document_id": document["document_id"], "dimensions": [32]},
    ).json()

    assert body["source"] == "document"
    assert body["document"]["document_id"] == document["document_id"]
    assert body["sample_count"] >= 1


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
    assert employee["pgvector"]["available"] is False
    assert "DATABASE_URL" in employee["pgvector"]["reason"]

    admin = lab.vector_store(ADMIN)
    assert admin["faiss"]["accessible_document_count"] == 2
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
    assert body["uploads"]["chunk_count"] == document["chunk_count"]
    assert body["uploads"]["documents"][0]["document_id"] == document["document_id"]
    assert body["policy_version"]


# ---------------------------------------------------------------------------
# Retrieval playground
# ---------------------------------------------------------------------------


def test_retrieval_over_uploads_executes_real_queries(temp_db) -> None:
    client = _client()
    document = _upload(client)

    basic = client.post(
        "/api/studio/rag/retrieval/query",
        json={"query": "restart VPN client", "source": "uploads", "k": 3},
    )
    assert basic.status_code == 200, basic.text
    body = basic.json()
    assert body["available"] is True
    assert body["source"] == "uploads"
    assert body["sources_used"] == ["uploads"]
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
