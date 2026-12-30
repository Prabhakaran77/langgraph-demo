"""Regression tests: original RAG Studio and Playground stay independent."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from support_agent.rag.access import RetrievalAccess
from support_agent.web import AgentRuntime, create_app

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _client() -> TestClient:
    runtime = AgentRuntime(production_agent=_Graph(), model_name="Offline")
    return TestClient(
        create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    )


def _upload_studio_document(
    client: TestClient, filename: str = "hr-policy.md", content: str = ""
) -> dict:
    response = client.post(
        "/api/studio/rag/documents",
        json={
            "filename": filename,
            "content": content
            or (
                "# Employee Leave Policy\n\n"
                "Full-time employees receive 20 days of paid annual leave.\n\n"
                "Sick leave must be reported to your manager before the shift."
            ),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _upload_playground_document(
    client: TestClient,
    filename: str = "product-docs.md",
    content: str = "",
) -> dict:
    response = client.post(
        "/api/playground/documents",
        json={
            "filename": filename,
            "content": content
            or (
                "# Widget Cloud API\n\n"
                "## Rate limits\n"
                "The default rate limit is 600 requests per minute.\n\n"
                "## Webhooks\n"
                "Webhook deliveries retry three times with exponential backoff."
            ),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["document"]


def test_rag_studio_and_playground_documents_are_storage_separated(
    temp_db,
) -> None:
    client = _client()
    client.headers.update({"X-Studio-Module-Id": "rag-engineering"})

    studio_document = _upload_studio_document(client)
    studio_id = studio_document["document_id"]
    studio_overview = client.get("/api/studio/rag").json()
    assert studio_overview["uploads"]["count"] == 1
    assert (
        studio_overview["uploads"]["documents"][0]["document_id"] == studio_id
    )

    # RAG Studio uploads never appear in Playground storage.
    playground_list = client.get("/api/playground/documents").json()
    assert playground_list["count"] == 0
    assert client.get(f"/api/playground/documents/{studio_id}").status_code == 404

    playground_document = _upload_playground_document(client)
    playground_id = playground_document["id"]
    assert client.get("/api/playground/documents").json()["count"] == 1

    # Playground uploads never appear in RAG Studio's upload store.
    studio_overview = client.get("/api/studio/rag").json()
    assert studio_overview["uploads"]["count"] == 1
    assert [
        item["document_id"] for item in studio_overview["uploads"]["documents"]
    ] == [studio_id]
    assert client.get(f"/api/studio/rag/documents/{playground_id}").status_code == 404

    # Chunking in RAG Studio does not touch Playground's document record.
    studio_before = client.get(
        f"/api/studio/rag/documents/{studio_id}"
    ).json()
    chunked = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": studio_id,
            "strategies": ["fixed"],
            "chunk_size": 100,
            "chunk_overlap": 10,
        },
    )
    assert chunked.status_code == 200, chunked.text
    assert chunked.json()["persisted"]["chunk_count"] >= 1
    playground_after_chunk = client.get(
        f"/api/playground/documents/{playground_id}"
    ).json()["document"]
    assert playground_after_chunk["chunk_count"] == playground_document["chunk_count"]
    assert studio_before["document"]["chunking"]["status"] == "not_run"
    assert (
        client.get(f"/api/studio/rag/documents/{studio_id}").json()["document"][
            "chunking"
        ]["status"]
        == "completed"
    )

    # Playground RAG Engineering uses only the user-selected Playground document.
    rag_run = client.post(
        "/api/playground/labs/rag-engineering/execute",
        json={
            "config": {
                "document_ids": [playground_id],
                "query": "What is the default rate limit?",
                "strategy": "hybrid_rerank",
            },
            "async": False,
        },
    )
    assert rag_run.status_code == 200, rag_run.text
    run = rag_run.json()["run"]
    assert run["status"] == "succeeded", run.get("error")
    assert run["result"]["result"]["input_source"] == "user"
    assert run["lineage"]["documents"][0]["id"] == playground_id
    run_text = str(run["result"])
    assert "600 requests per minute" in run_text
    assert "20 days of paid annual leave" not in run_text
    assert client.get("/api/studio/rag").json()["uploads"]["count"] == 1

    # Clearing RAG Studio's session does not delete Playground documents.
    cleared = client.post("/api/studio/rag/session/clear")
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["cleared"] is True
    assert client.get(f"/api/playground/documents/{playground_id}").status_code == 200
    after_clear_run = client.post(
        "/api/playground/labs/rag-engineering/execute",
        json={
            "config": {
                "document_ids": [playground_id],
                "query": "How many times do webhooks retry?",
            },
            "async": False,
        },
    )
    assert after_clear_run.status_code == 200
    assert after_clear_run.json()["run"]["status"] == "succeeded"

    # Deleting Playground documents does not delete RAG Studio uploads.
    new_studio = _upload_studio_document(client, filename="policy-v2.md")
    assert client.delete(f"/api/playground/documents/{playground_id}").status_code == 200
    studio_overview = client.get("/api/studio/rag").json()
    assert studio_overview["uploads"]["count"] == 1
    assert studio_overview["uploads"]["documents"][0]["document_id"] == new_studio[
        "document_id"
    ]


def test_rag_studio_upload_chunk_embed_vector_store_and_rerank_work(
    temp_db, monkeypatch
) -> None:
    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    client = _client()
    uploaded = _upload_studio_document(
        client,
        filename="product-guide.md",
        content=(
            "# Widget Cloud API\n\n"
            "## Authentication\n"
            "Every request includes an API key in the Authorization header.\n\n"
            "## Rate limits\n"
            "The default rate limit is 600 requests per minute.\n\n"
            "## Webhooks\n"
            "Webhook deliveries retry three times with exponential backoff."
        ),
    )
    document_id = uploaded["document_id"]

    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document_id,
            "strategies": ["fixed", "recursive", "heading"],
            "chunk_size": 120,
            "chunk_overlap": 20,
        },
    )
    assert chunking.status_code == 200, chunking.text
    chunk_count = chunking.json()["persisted"]["chunk_count"]
    assert chunk_count >= 1

    embeddings = client.post(
        "/api/studio/rag/embedding/compare",
        json={
            "document_id": document_id,
            "query": "What is the default rate limit?",
            "dimensions": [32, 64],
        },
    )
    assert embeddings.status_code == 200, embeddings.text
    embedding_body = embeddings.json()
    assert embedding_body["available"] is True
    assert embedding_body["source"] == "document"
    assert embedding_body["vector_count"] >= 1

    vector_store = client.get("/api/studio/rag/vector-store").json()
    assert vector_store["available"] is True
    assert vector_store["uploads"]["count"] == 1
    assert vector_store["uploads"]["chunk_count"] == chunk_count
    assert vector_store["session"]["vector_count"] == embedding_body["vector_count"]
    assert (
        vector_store["uploads"]["documents"][0]["document_id"] == document_id
    )

    retrieval = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "default rate limit",
            "source": "uploads",
            "technique": "rerank",
            "k": 3,
            "retrieval_top_k": 4,
            "rerank_top_n": 2,
            "document_id": document_id,
        },
    )
    assert retrieval.status_code == 200, retrieval.text
    body = retrieval.json()
    assert body["available"] is True
    assert body["technique"] == "rerank"
    assert body["backend"] == "reranked"
    assert body["hit_count"] >= 1
    assert body["hits"][0]["document_id"] == document_id
    assert body["rerank"]["strategy"] == "lexical"
    assert body["rerank"]["fallback_used"] is False
    assert body["rerank"]["output_count"] == body["hit_count"]

    # Playground storage stayed empty throughout the RAG Studio workflow.
    assert client.get("/api/playground/documents").json()["count"] == 0
