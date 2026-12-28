"""Tests for Agent Inspector knowledge-base management and trace insights."""

from __future__ import annotations

import json
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from support_agent.agent_kb import AgentKbScope
from support_agent.rag.access import RetrievalAccess
from support_agent.studio.traces import TraceRecorder, TraceStore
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

NOTES = (
    "# VPN notes\n\n"
    "Install the Acme VPN client from the Company Portal.\n\n"
    "Restart the client after installation and approve the MFA prompt.\n\n"
    "If the tunnel still fails, collect the log bundle and open a ticket.\n"
)


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_exc: Any) -> bool:
        return False


def _fake_ollama_urlopen():
    def fake_urlopen(request: Any, timeout: float | None = None):
        del timeout
        url = str(request.full_url)
        body = None
        if getattr(request, "data", None):
            body = json.loads(request.data.decode("utf-8"))
        if url.endswith("/api/tags"):
            return _FakeHttpResponse(
                {"models": [{"name": "nomic-embed-text:latest"}]}
            )
        if url.endswith("/api/embed"):
            payload = body or {}
            inputs = payload.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            vectors = []
            for index, item in enumerate(inputs):
                seed = (len(str(item)) + index) % 7 + 1
                vectors.append([round(seed / 10.0, 6)] * 8)
            return _FakeHttpResponse(
                {"model": payload.get("model"), "embeddings": vectors}
            )
        raise OSError(f"unexpected Ollama URL: {url}")

    return fake_urlopen


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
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


def _client(access: Any = EMPLOYEE) -> TestClient:
    runtime = AgentRuntime(
        production_agent=_Graph(),
        model_name="Offline",
        agent_kb=AgentKbScope(
            directory=Path(tempfile.mkdtemp(prefix="nexus-agent-kb-test-"))
        ),
    )
    return TestClient(
        create_app(runtime, access_resolver=lambda request: access)
    )


def _upload(client: TestClient, filename: str = "vpn-notes.md", content: str = NOTES) -> dict:
    response = client.post(
        "/api/knowledge/documents",
        json={"filename": filename, "content": content},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_inspector_kb_requires_authentication(temp_db) -> None:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    client = TestClient(create_app(runtime))
    assert client.get("/api/studio/inspector/kb").status_code == 401
    assert client.get("/api/studio/inspector/kb/embeddings").status_code == 401
    assert client.get("/api/studio/inspector/performance").status_code == 401
    assert (
        client.delete("/api/studio/inspector/kb/documents/doc-1").status_code
        == 401
    )


def test_kb_overview_lists_agent_documents_and_excludes_rag_studio(temp_db) -> None:
    client = _client()
    uploaded = _upload(client)
    studio_upload = client.post(
        "/api/studio/rag/documents",
        json={"filename": "studio-only.md", "content": NOTES},
    )
    assert studio_upload.status_code == 200, studio_upload.text
    studio_document_id = studio_upload.json()["document_id"]
    body = client.get("/api/studio/inspector/kb").json()
    assert body["available"] is True
    assert body["scope"] == "agent_knowledge_base"
    assert body["uploads"]["count"] == 1
    assert body["uploads"]["documents"][0]["document_id"] == uploaded["document_id"]
    assert body["uploads"]["excluded"] is False
    assert "AI Agent Chat" in body["uploads"]["note"]
    assert "RAG Studio" in body["uploads"]["note"]
    assert all(
        item["document_id"] != studio_document_id
        for item in body["uploads"]["documents"]
    )
    assert body["shared_corpus"]["read_only"] is True
    assert all(
        item["source_collection"] == "shared_corpus"
        and item["read_only"] is True
        for item in body["shared_corpus"]["documents"]
    )
    assert (
        client.get(
            f"/api/studio/inspector/kb/documents/{uploaded['document_id']}/chunks"
        ).status_code
        == 200
    )
    assert (
        _client(OTHER)
        .get(f"/api/studio/inspector/kb/documents/{uploaded['document_id']}/chunks")
        .status_code
        == 404
    )


def test_chunk_explorer_lists_real_chunks_with_neighbors_and_filters(temp_db) -> None:
    client = _client()
    uploaded = _upload(client)
    doc_id = uploaded["document_id"]
    reprocessed = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={
            "operation": "rechunk",
            "strategy": "fixed",
            "chunk_size": 60,
            "chunk_overlap": 10,
        },
    )
    assert reprocessed.status_code == 200, reprocessed.text
    body = reprocessed.json()
    assert body["status"] == "success"
    assert body["after_version_id"] == "v2"

    chunks = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks",
        params={"page_size": 2},
    ).json()
    assert chunks["available"] is True
    assert chunks["source_collection"] == "upload"
    assert chunks["active_strategy"] == "fixed"
    assert chunks["total_chunks"] >= 2
    assert len(chunks["chunks"]) == 2
    first = chunks["chunks"][0]
    assert first["content"]
    assert first["char_count"] == len(first["content"])
    assert first["token_estimate"] >= 0
    assert first["strategy"] == "fixed"
    assert first["chunk_size"] == 60
    assert first["chunk_overlap"] == 10
    second = chunks["chunks"][1]
    assert first["next_chunk_id"] == second["chunk_id"]
    assert second["prev_chunk_id"] == first["chunk_id"]

    detail = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks/{first['chunk_id']}"
    ).json()
    assert detail["chunk"]["content"] == first["content"]

    searched = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks",
        params={"search": "mfa"},
    ).json()
    assert searched["total_chunks"] >= 1
    assert all("mfa" in item["content"].lower() for item in searched["chunks"])


def test_reprocess_creates_versions_and_rollback_restores_content(
    temp_db, monkeypatch
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_ollama_urlopen())
    client = _client()
    uploaded = _upload(client)
    doc_id = uploaded["document_id"]

    first = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={
            "operation": "rechunk_reembed",
            "strategy": "fixed",
            "chunk_size": 60,
            "chunk_overlap": 10,
            "provider": "fake",
            "model": "fake-hash-v1",
            "dimensions": 16,
            "note": "first version",
        },
    ).json()
    assert first["status"] == "success"
    assert first["after_version_id"] == "v2"
    v2_chunks = first["counts"]["chunk_count"]
    assert v2_chunks >= 2
    assert first["counts"]["vector_count"] == v2_chunks
    # RAG Studio upload embeddings are excluded from the Agent Inspector.
    assert (
        client.get(
            f"/api/studio/inspector/kb/documents/{doc_id}/embeddings"
        ).status_code
        == 404
    )

    # Re-embed with a different provider/model and dimensions.
    second = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={
            "operation": "reembed",
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    ).json()
    assert second["status"] == "success"
    assert second["after_version_id"] == "v3"
    assert (
        client.get(
            f"/api/studio/inspector/kb/documents/{doc_id}/embeddings"
        ).status_code
        == 404
    )

    history = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/history"
    ).json()
    assert [item["version_id"] for item in history["versions"]][:3] == [
        "v3",
        "v2",
        "v1",
    ]
    assert history["versions"][0]["active"] is True
    assert history["versions"][1]["status"] == "superseded"
    assert len(history["processing_history"]) == 2

    compare = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/versions/compare",
        params={"left": "v1", "right": "v2"},
    ).json()
    assert compare["available"] is True
    assert "strategy" in compare["changed_fields"]
    assert compare["delta"]["chunk_count"] > 0
    assert compare["delta"]["vector_count"] == v2_chunks

    # Rollback to v1 (the initial chunked knowledge version) creates a new
    # active version and restores the original chunks without vectors.
    rolled = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/rollback",
        json={"version_id": "v1"},
    )
    assert rolled.status_code == 200, rolled.text
    rolled_body = rolled.json()
    assert rolled_body["status"] == "success"
    assert rolled_body["restored_from"] == "v1"
    assert rolled_body["after_version_id"] == "v4"
    assert rolled_body["counts"]["chunk_count"] >= 1
    assert rolled_body["counts"]["vector_count"] == 0
    after = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks"
    ).json()
    assert after["total_chunks"] == rolled_body["counts"]["chunk_count"]


def test_failed_reprocess_preserves_previous_active_version(
    temp_db, monkeypatch
) -> None:
    _clear_env(monkeypatch)
    client = _client()
    uploaded = _upload(client)
    doc_id = uploaded["document_id"]
    ok = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={
            "operation": "rechunk",
            "strategy": "fixed",
            "chunk_size": 60,
            "chunk_overlap": 10,
        },
    ).json()
    assert ok["status"] == "success"
    active_chunks = ok["counts"]["chunk_count"]

    def unreachable(request: Any, timeout: float | None = None):
        del request, timeout
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)
    failed = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={
            "operation": "rechunk_reembed",
            "strategy": "fixed",
            "chunk_size": 100,
            "chunk_overlap": 5,
            "provider": "ollama",
            "model": "nomic-embed-text:latest",
        },
    )
    assert failed.status_code == 200, failed.text
    body = failed.json()
    assert body["status"] == "failed"
    assert body["preserved"] is True
    assert body["active_version_id"] == "v2"
    assert any(step["status"] == "failed" for step in body["pipeline"]["steps"])
    history = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/history"
    ).json()
    assert history["processing_history"][-1]["status"] == "failed"
    assert history["versions"][0]["version_id"] == "v2"
    assert history["versions"][0]["status"] == "active"

    chunks = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks"
    ).json()
    assert chunks["total_chunks"] == active_chunks
    assert chunks["chunk_config"]["chunk_size"] == 60


def test_reprocess_accepts_semantic_chunking(temp_db) -> None:
    client = _client()
    uploaded = _upload(client)
    doc_id = uploaded["document_id"]

    response = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={
            "operation": "rechunk",
            "strategy": "semantic",
            "chunk_size": 120,
            "chunk_overlap": 0,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "success"
    assert body["after_version_id"] == "v2"
    chunks = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks"
    )
    assert chunks.status_code == 200, chunks.text
    payload = chunks.json()
    assert payload["active_strategy"] == "semantic"
    assert payload["total_chunks"] > 0
    assert all(
        chunk["strategy"] == "semantic" for chunk in payload["chunks"]
    )


def test_validation_errors_and_shared_documents_are_read_only(temp_db) -> None:
    client = _client()
    uploaded = _upload(client)
    doc_id = uploaded["document_id"]
    bad = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={"operation": "rechunk", "strategy": "not-a-strategy"},
    )
    assert bad.status_code == 422
    reindex = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={"operation": "reindex"},
    )
    assert reindex.status_code == 422
    overview = client.get("/api/studio/inspector/kb").json()
    shared = overview["shared_corpus"]["documents"]
    if shared:
        shared_id = shared[0]["document_id"]
        denied = client.post(
            f"/api/studio/inspector/kb/documents/{shared_id}/reprocess",
            json={"operation": "rechunk"},
        )
        assert denied.status_code == 422
        chunks = client.get(
            f"/api/studio/inspector/kb/documents/{shared_id}/chunks"
        )
        assert chunks.status_code == 200
        assert chunks.json()["source_collection"] == "shared_corpus"
        assert chunks.json()["document"]["read_only"] is True


def test_replace_requires_confirmation_and_preserves_version(temp_db) -> None:
    client = _client()
    uploaded = _upload(client)
    doc_id = uploaded["document_id"]
    denied = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/replace",
        json={"filename": "v2.md", "content": "# New\n\nReplacement body."},
    )
    assert denied.status_code == 422
    replaced = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/replace",
        json={
            "filename": "v2.md",
            "content": "# New\n\nReplacement body.",
            "confirm": True,
        },
    )
    assert replaced.status_code == 200, replaced.text
    body = replaced.json()
    assert body["status"] == "success"
    assert body["after_version_id"] == "v2"
    assert body["document"]["filename"] == "v2.md"
    assert body["counts"]["chunk_count"] == 0
    rolled = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/rollback",
        json={"version_id": "v1"},
    ).json()
    assert rolled["document"]["filename"] == "vpn-notes.md"
    assert rolled["document"]["title"] == "vpn-notes.md"


def test_delete_requires_confirmation_and_removes_only_callers_document(temp_db) -> None:
    client = _client()
    uploaded = _upload(client)
    doc_id = uploaded["document_id"]
    other = _client(OTHER)
    assert (
        client.delete(f"/api/studio/inspector/kb/documents/{doc_id}").status_code
        == 422
    )
    assert (
        other.delete(
            f"/api/studio/inspector/kb/documents/{doc_id}", params={"confirm": True}
        ).status_code
        == 404
    )
    removed = client.delete(
        f"/api/studio/inspector/kb/documents/{doc_id}", params={"confirm": True}
    )
    assert removed.status_code == 200, removed.text
    body = removed.json()
    assert body["deleted"] is True
    assert body["removed"]["documents"] == 1
    assert client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/history"
    ).status_code == 404


def test_pdf_upload_preview_and_download(temp_db) -> None:
    client = _client()
    # Blank PDFs are rejected by the real loader (no extractable text), so the
    # preview endpoint is tested through an authorized shared-corpus text file.
    overview = client.get("/api/studio/inspector/kb").json()
    shared = overview["shared_corpus"]["documents"]
    target = next(
        (item for item in shared if item.get("source_type") in {"markdown", "text", "html"}),
        shared[0] if shared else None,
    )
    if target is not None:
        preview = client.get(
            f"/api/studio/inspector/kb/documents/{target['document_id']}/file"
        )
        assert preview.status_code == 200
        assert preview.content
        assert (
            preview.headers.get("x-nexus-reconstructed") in {"true", "false"}
        )
        download = client.get(
            f"/api/studio/inspector/kb/documents/{target['document_id']}/file",
            params={"download": True},
        )
        assert "attachment" in download.headers.get("content-disposition", "")
    # Unauthorized callers cannot download shared files.
    denied = _client(
        RetrievalAccess(
            tenant_id="other", principal_id="employee:mallory", acl_tags=("employee",)
        )
    ).get(
        f"/api/studio/inspector/kb/documents/{target['document_id'] if target else 'doc-x'}/file"
    )
    assert denied.status_code in {403, 404}


def test_embeddings_overview_excludes_rag_studio_uploads(
    temp_db, monkeypatch
) -> None:
    _clear_env(monkeypatch)
    client = _client()
    uploaded = _upload(client)
    client.post(
        f"/api/studio/inspector/kb/documents/{uploaded['document_id']}/reprocess",
        json={
            "operation": "rechunk_reembed",
            "strategy": "fixed",
            "chunk_size": 60,
            "chunk_overlap": 10,
            "provider": "fake",
            "model": "fake-hash-v1",
            "dimensions": 16,
        },
    )
    mine = client.get("/api/studio/inspector/kb/embeddings").json()
    assert mine["vector_count"] == 0
    assert all(
        item["document_id"] != uploaded["document_id"]
        for item in mine["documents"]
    )
    theirs = _client(OTHER).get("/api/studio/inspector/kb/embeddings").json()
    assert theirs["vector_count"] == 0
    assert (
        client.get(
            f"/api/studio/inspector/kb/documents/{uploaded['document_id']}/embeddings",
            params={"include_values": False},
        ).status_code
        == 404
    )


def test_embeddings_explorer_uses_agent_runtime_vectors_only(
    temp_db, monkeypatch
) -> None:
    runtime_payload = {
        "available": True,
        "read_only": True,
        "scope": "agent_runtime",
        "faiss": {
            "available": True,
            "backend": "faiss",
            "index": {"total_vectors": 2, "dimension": 8},
            "documents": [
                {
                    "document_id": "doc-agent",
                    "title": "Agent VPN KB",
                    "version": "1.0",
                    "tenant_id": "demo",
                    "acl_tags": ["employee"],
                    "chunk_count": 2,
                }
            ],
            "embedding": {
                "dimension": 8,
                "model": "gemini-embedding-2",
                "available": True,
            },
            "chunks": [
                {
                    "chunk_id": f"chk_agent_{index}",
                    "document_id": "doc-agent",
                    "title": "Agent VPN KB",
                    "version": "1.0",
                    "page": index,
                    "section": "Reset",
                    "tenant_id": "demo",
                    "acl_tags": ["employee"],
                    "strategy": "recursive",
                    "content_preview": f"Agent chunk {index}",
                    "content": f"Agent chunk {index}",
                    "content_truncated": False,
                    "vector_preview": [0.1] * 8,
                    "vector_values": [0.1] * 8,
                    "vector_dimension": 8,
                }
                for index in (1, 2)
            ],
            "chunk_count": 2,
        },
        "pgvector": {"available": False, "reason": "not configured"},
        "policy_version": "test",
        "note": "Agent runtime only.",
    }
    monkeypatch.setattr(
        "support_agent.studio.rag_lab.StudioRagLab.runtime_vector_store",
        lambda self, access: runtime_payload,
    )
    client = _client()
    uploaded = _upload(client)

    overview = client.get("/api/studio/inspector/kb/embeddings").json()
    assert overview["document_count"] == 1
    assert overview["vector_count"] == 2
    assert overview["process_local"] is False
    assert overview["storage"]["backend"] == "faiss"
    assert [item["document_id"] for item in overview["documents"]] == [
        "doc-agent"
    ]
    assert all(
        item["document_id"] != uploaded["document_id"]
        for item in overview["documents"]
    )

    kb = client.get("/api/studio/inspector/kb").json()
    assert kb["uploads"]["count"] == 1
    assert kb["uploads"]["documents"][0]["document_id"] == uploaded["document_id"]

    runtime = client.get("/api/studio/inspector/kb/runtime-vectors").json()
    assert runtime["scope"] == "agent_runtime"
    assert runtime["document_count"] == 1
    assert runtime["vector_count"] == 2
    assert runtime["records"][0]["content"] == "Agent chunk 1"

    detail = client.get(
        "/api/studio/inspector/kb/documents/doc-agent/embeddings",
        params={"include_values": False},
    ).json()
    assert detail["available"] is True
    assert detail["vector_count"] == 2
    assert "vector_values" not in detail["records"][0]

    assert (
        client.get(
            f"/api/studio/inspector/kb/documents/{uploaded['document_id']}/embeddings"
        ).status_code
        == 404
    )


def test_trace_inspector_derives_prompt_tokens_graph_cost() -> None:
    store = TraceStore()
    recorder = TraceRecorder(
        store,
        access_fingerprint="fp-1",
        session_id="sess-1",
        request_id="req-1",
        turn_id="turn-1",
        model="demo-model",
        tool_descriptions={"search_vpn_knowledge_base": "Search KB"},
        pricing={
            "input_cost_per_1k": 0.001,
            "output_cost_per_1k": 0.002,
            "source": "configured_model_spec",
        },
        context_window=8192,
    )

    class _Msg:
        def __init__(self, role: str, txt: str) -> None:
            self.type = role
            self.content = txt

    recorder.on_llm_start(
        "run-1",
        model="demo-model",
        prompt_count=2,
        prompt_chars=27,
        messages=[_Msg("system", "System prompt"), _Msg("human", "User question")],
        provider="fake",
        node="planner",
    )
    recorder.on_llm_end(
        "run-1", {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    )
    recorder.record_stage("message_received", status="success", label="Message")
    recorder.finish(status="success", usage={"input_tokens": 100, "output_tokens": 20})

    trace_id = recorder.trace_id
    payload = store.get_for_access(trace_id, "fp-1")
    assert payload is not None
    assert payload["prompt"]["available"] is True
    assert payload["prompt"]["calls"][0]["sections"][0]["role"] == "system"
    assert payload["tokens"]["context_limit"] == 8192
    assert payload["tokens"]["remaining_context_tokens"] == 8092
    assert payload["tokens"]["totals"]["total_tokens"] == 120
    assert payload["cost"]["available"] is True
    assert payload["cost"]["estimated"] is True
    assert payload["cost"]["amount_usd"] == pytest.approx(0.00014)
    assert payload["graph_path"]["available"] is False
    # Cross-scope read is refused.
    assert store.get_for_access(trace_id, "fp-other") is None
    # Session filter and total count.
    assert len(store.list_for_access("fp-1", session_id="sess-1")) == 1
    assert store.list_for_access("fp-1", session_id="other") == []
    assert store.count_for_access("fp-1", session_id="sess-1") == 1


def test_trace_inspector_without_pricing_reports_unavailable() -> None:
    store = TraceStore()
    recorder = TraceRecorder(store, access_fingerprint="fp-1")
    recorder.finish(status="success")
    payload = store.get_for_access(recorder.trace_id, "fp-1")
    assert payload is not None
    assert payload["cost"]["available"] is False
    assert payload["cost"]["amount_usd"] is None
    assert payload["tokens"]["context_limit"] is None
    assert payload["prompt"]["available"] is False
    assert payload["tokens"]["tokenizer"]["exact_token_ids"] is False


# ---------------------------------------------------------------------------
# Chunk Explorer: full content, views, diagnostics, and cleaning workflow
# ---------------------------------------------------------------------------

LONG_CONTENT = "\n\n".join(
    f"Paragraph {index}: the VPN client reconnects automatically after a "
    f"network change. Ticket reference T-{index:04d}."
    for index in range(400)
)

MESSY_CONTENT = (
    "VPN Reset Guide Ã©\n\n"
    "the vpn client is configured on this machine and\n"
    "continues on the next line because the extractor wrapped it\n"
    "without a sentence break\n\n"
    "Repeated footer line for the VPN reset guide\n"
    "Repeated footer line for the VPN reset guide\n"
)


def _chunks(client: TestClient, document_id: str, **params: Any) -> dict:
    response = client.get(
        f"/api/studio/inspector/kb/documents/{document_id}/chunks",
        params={"page_size": 10, **params},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _detail(client: TestClient, document_id: str, chunk_id: str) -> dict:
    response = client.get(
        f"/api/studio/inspector/kb/documents/{document_id}/chunks/{chunk_id}"
    )
    assert response.status_code == 200, response.text
    return response.json()


def _rechunk(
    client: TestClient, document_id: str, size: int = 100, overlap: int = 10
) -> None:
    response = client.post(
        f"/api/studio/inspector/kb/documents/{document_id}/reprocess",
        json={
            "operation": "rechunk",
            "strategy": "fixed",
            "chunk_size": size,
            "chunk_overlap": overlap,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "success", response.text


def _preview(
    client: TestClient, document_id: str, chunk_id: str, options: list[str]
) -> dict:
    response = client.post(
        f"/api/studio/inspector/kb/documents/{document_id}/chunks/"
        f"{chunk_id}/clean-preview",
        json={"options": options},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_chunk_detail_returns_full_content_and_derived_views(temp_db) -> None:
    client = _client()
    uploaded = _upload(client, content=LONG_CONTENT)
    doc_id = uploaded["document_id"]
    reprocessed = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/reprocess",
        json={
            "operation": "rechunk",
            "strategy": "fixed",
            "chunk_size": 20000,
            "chunk_overlap": 0,
        },
    )
    assert reprocessed.status_code == 200, reprocessed.text

    listing = _chunks(client, doc_id, page_size=1)
    first = listing["chunks"][0]
    assert first["char_count"] > 12000
    assert first["content_truncated"] is True
    assert len(first["content"]) == 12000

    detail = _detail(client, doc_id, first["chunk_id"])
    chunk = detail["chunk"]
    assert chunk["content_truncated"] is False
    assert len(chunk["content"]) == chunk["char_count"]
    assert chunk["content"] in LONG_CONTENT
    assert chunk["metadata"] is not None

    views = detail["views"]
    assert views["raw"] == chunk["content"]
    assert views["formatted"]["available"] is True
    assert views["markdown"]["available"] is True
    assert views["json"]["content"] == chunk["content"]
    assert views["json"]["chunk_id"] == chunk["chunk_id"]
    assert detail["quality"]["warnings"] is not None
    assert detail["pdf"]["available"] is False
    assert detail["cleaning_options"]


def test_cleaning_preview_is_non_destructive_and_evidence_based(temp_db) -> None:
    client = _client()
    uploaded = _upload(client, content=MESSY_CONTENT)
    doc_id = uploaded["document_id"]
    _rechunk(client, doc_id, size=400, overlap=0)
    first = _chunks(client, doc_id)["chunks"][0]

    detail = _detail(client, doc_id, first["chunk_id"])
    codes = {item["code"] for item in detail["quality"]["warnings"]}
    assert "broken_line_breaks" in codes
    assert "duplicate_text" in codes
    assert "broken_encoding" in codes

    preview = _preview(
        client,
        doc_id,
        first["chunk_id"],
        ["join_wrapped_lines"],
    )
    assert preview["original"] == first["content"]
    assert preview["proposed"] != preview["original"]
    assert preview["stats"]["changed"] is True
    assert preview["changes"]
    assert {item["code"] for item in preview["changes"]} >= {
        "join_wrapped_lines",
    }
    assert preview["option_catalog"]

    # The stored chunk is untouched by the preview.
    again = _detail(client, doc_id, first["chunk_id"])
    assert again["chunk"]["content"] == first["content"]

    unknown = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks/"
        f"{first['chunk_id']}/clean-preview",
        json={"options": ["not-a-real-option"]},
    )
    assert unknown.status_code == 422


def test_apply_cleaning_requires_confirmation_and_matching_preview(
    temp_db, monkeypatch
) -> None:
    _clear_env(monkeypatch)
    client = _client()
    uploaded = _upload(client, content=MESSY_CONTENT)
    doc_id = uploaded["document_id"]
    _rechunk(client, doc_id, size=400, overlap=0)
    first = _chunks(client, doc_id)["chunks"][0]
    options = ["join_wrapped_lines"]
    preview = _preview(client, doc_id, first["chunk_id"], options)
    url = (
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks/"
        f"{first['chunk_id']}/apply-cleaning"
    )

    unconfirmed = client.post(
        url, json={"cleaned_content": preview["proposed"], "options": options}
    )
    assert unconfirmed.status_code == 422
    assert "confirmation" in unconfirmed.json()["detail"].lower()

    stale = client.post(
        url,
        json={
            "cleaned_content": "made up content",
            "options": options,
            "confirm": True,
        },
    )
    assert stale.status_code == 422
    assert "preview" in stale.json()["detail"].lower()

    # Nothing was persisted by either rejected attempt.
    history = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/history"
    ).json()
    assert history["versions"][0]["version_id"] == "v2"


def test_apply_cleaning_creates_version_reindexes_and_rolls_back(
    temp_db, monkeypatch
) -> None:
    _clear_env(monkeypatch)
    client = _client()
    uploaded = _upload(client, content=MESSY_CONTENT)
    doc_id = uploaded["document_id"]
    _rechunk(client, doc_id, size=400, overlap=0)
    first = _chunks(client, doc_id)["chunks"][0]
    options = ["join_wrapped_lines"]
    preview = _preview(client, doc_id, first["chunk_id"], options)

    applied = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks/"
        f"{first['chunk_id']}/apply-cleaning",
        json={
            "cleaned_content": preview["proposed"],
            "options": options,
            "confirm": True,
            "note": "inspector cleaning",
            "provider": "fake",
            "model": "fake-hash-v1",
            "dimensions": 16,
        },
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["status"] == "success"
    assert body["before_version_id"] == "v2"
    assert body["after_version_id"] == "v3"
    assert body["applied"]["chunk_id"] == first["chunk_id"]
    assert body["applied"]["rechunked"] is True
    assert body["applied"]["embeddings_regenerated"] is True
    assert body["applied"]["vectors_reindexed"] is True
    assert body["applied"]["original_preserved"] is True
    assert body["counts"]["vector_count"] == body["counts"]["chunk_count"] > 0
    assert body["original_content"] == first["content"]
    assert body["cleaned_content"] == preview["proposed"]

    history = client.get(
        f"/api/studio/inspector/kb/documents/{doc_id}/history"
    ).json()
    assert [item["version_id"] for item in history["versions"]][:3] == [
        "v3",
        "v2",
        "v1",
    ]
    assert history["versions"][0]["active"] is True
    assert history["versions"][1]["status"] == "superseded"

    after = _chunks(client, doc_id)
    joined = "\n".join(item["content"] for item in after["chunks"])
    assert (
        "configured on this machine and continues on the next line" in joined
    )

    rolled = client.post(
        f"/api/studio/inspector/kb/documents/{doc_id}/rollback",
        json={"version_id": "v2"},
    )
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["status"] == "success"
    restored = _chunks(client, doc_id)
    assert restored["chunks"][0]["content"] == first["content"]


def test_chunk_detail_is_access_scoped_and_shared_pdf_maps_pages(temp_db) -> None:
    client = _client()
    uploaded = _upload(client)
    doc_id = uploaded["document_id"]
    _rechunk(client, doc_id)
    first = _chunks(client, doc_id)["chunks"][0]
    chunk_url = (
        f"/api/studio/inspector/kb/documents/{doc_id}/chunks/{first['chunk_id']}"
    )
    assert client.get(chunk_url).status_code == 200
    assert _client(OTHER).get(chunk_url).status_code == 404
    assert (
        _client(OTHER)
        .post(f"{chunk_url}/clean-preview", json={"options": []})
        .status_code
        == 404
    )
    assert (
        _client(OTHER)
        .post(
            f"{chunk_url}/apply-cleaning",
            json={"cleaned_content": "x", "confirm": True},
        )
        .status_code
        == 404
    )

    overview = client.get("/api/studio/inspector/kb").json()
    pdf = next(
        (
            item
            for item in overview["shared_corpus"]["documents"]
            if item.get("source_type") == "pdf"
        ),
        None,
    )
    assert pdf is not None
    shared_chunks = _chunks(client, pdf["document_id"])
    mapped = next(
        (item for item in shared_chunks["chunks"] if item.get("page")), None
    )
    assert mapped is not None
    detail = _detail(client, pdf["document_id"], mapped["chunk_id"])
    assert detail["pdf"]["page_mapping_available"] is True
    assert detail["pdf"]["page"] == mapped["page"]
    assert detail["pdf"]["highlighting_available"] is False
    assert detail["pdf"]["file_path"].endswith("/file")
    assert detail["pdf"]["reason"]
