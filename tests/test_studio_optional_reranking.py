"""Tests for optional reranking inside RAG Studio's retrieval workflow."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from support_agent.platform.models import ModelSpec, ProviderResponse
from support_agent.platform.services import build_platform_services
from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.models import RetrievalHit
from support_agent.rag.retrieval import InMemoryRetriever
from support_agent.web import AgentRuntime, create_app

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


def _hits() -> list[RetrievalHit]:
    contents = [
        ("doc-0", "Cafeteria Menu", "Cafeteria menu and parking information."),
        ("doc-1", "Parking Guide", "Parking permits are available at reception."),
        ("doc-2", "Holiday Calendar", "The office is closed on public holidays."),
        ("doc-3", "Office Hours", "The office opens at 9am on weekdays."),
        (
            "doc-4",
            "Widget Billing Guide",
            "Open workspace settings to change billing settings and payment methods.",
        ),
    ]
    hits = [
        RetrievalHit(
            chunk_id=f"chk-{index}",
            document_id=document_id,
            title=title,
            version="1.0",
            content=content,
            document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
            page=index + 1,
            section="General",
            score=0.95 - index * 0.15,
            rank=index + 1,
            metadata={"source": f"{document_id}.md", "filename": f"{document_id}.md"},
            backend="memory",
        )
        for index, (document_id, title, content) in enumerate(contents)
    ]
    hits.append(
        RetrievalHit(
            chunk_id="chk-admin",
            document_id="doc-admin",
            title="Restricted Runbook",
            version="1.0",
            content="ADMIN-ONLY-SECRET billing settings override.",
            document_access=DocumentAccess(tenant_id="demo", acl_tags=("admin",)),
            page=1,
            section="Restricted",
            score=0.99,
            rank=1,
            metadata={"source": "admin.md", "filename": "admin.md"},
            backend="memory",
        )
    )
    return hits


def _client(platform: Any = None, temp_db: Path | None = None) -> TestClient:
    if platform is None:
        assert temp_db is not None
        platform = build_platform_services(
            retriever=InMemoryRetriever(_hits()),
            db_path=temp_db,
            discover_mcp=False,
        )
    runtime = AgentRuntime(
        production_agent=_Graph(), model_name="Offline", platform=platform
    )
    return TestClient(
        create_app(runtime, access_resolver=lambda request: EMPLOYEE)
    )


def test_rag_studio_reranking_off_is_unchanged(temp_db) -> None:
    client = _client(temp_db=temp_db)
    plain = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "billing settings",
            "source": "configured",
            "technique": "basic",
            "k": 3,
        },
    )
    explicit_off = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "billing settings",
            "source": "configured",
            "technique": "basic",
            "k": 3,
            "enable_reranking": False,
            "rerank_strategy": "cross_encoder",
        },
    )
    assert plain.status_code == 200, plain.text
    assert explicit_off.status_code == 200, explicit_off.text
    plain_body = plain.json()
    off_body = explicit_off.json()
    assert "optional_reranking" not in plain_body
    assert "optional_reranking" not in off_body
    assert plain_body["rerank"] is None
    assert off_body["rerank"] is None
    assert [hit["document_id"] for hit in plain_body["hits"]] == [
        "doc-0",
        "doc-1",
        "doc-2",
    ]
    assert [hit["document_id"] for hit in off_body["hits"]] == [
        "doc-0",
        "doc-1",
        "doc-2",
    ]
    assert plain_body["backend"] == off_body["backend"]
    assert plain_body["hit_count"] == 3


def test_rag_studio_reranking_on_returns_before_and_after(temp_db) -> None:
    client = _client(temp_db=temp_db)
    response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "change billing settings",
            "source": "configured",
            "technique": "basic",
            "k": 2,
            "enable_reranking": True,
            "rerank_strategy": "lexical",
            "retrieval_top_k": 5,
            "rerank_top_n": 2,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["backend"] == "reranked"
    optional = body["optional_reranking"]
    assert optional["enabled"] is True
    assert optional["strategy"] == "lexical"
    assert optional["retrieval_top_k"] == 5
    assert optional["rerank_top_n"] == 2
    assert optional["fallback_used"] is False
    assert optional["proxy"] is False
    assert optional["initial_count"] == 5
    assert optional["final_count"] == 2

    rerank = body["rerank"]
    assert rerank["strategy"] == "lexical"
    assert rerank["fallback_used"] is False
    assert rerank["proxy"] is False
    assert [record["chunk_id"] for record in rerank["before"]] == [
        "chk-0",
        "chk-1",
        "chk-2",
        "chk-3",
        "chk-4",
    ]
    assert [record["chunk_id"] for record in rerank["after"]] == [
        "chk-4",
        "chk-0",
    ]
    assert [hit["document_id"] for hit in body["hits"]] == [
        "doc-4",
        "doc-0",
    ]
    assert body["hits"][0]["title"] == "Widget Billing Guide"
    assert body["hits"][0]["snippet"]
    assert len(body["hits"]) == 2
    # The admin-only candidate is never exposed to before/after records.
    serialized = json.dumps(body)
    assert "ADMIN-ONLY-SECRET" not in serialized
    assert "doc-admin" not in serialized


def test_rag_studio_strategy_availability_and_unavailable_errors(
    temp_db, monkeypatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ALLOW_LIVE_PROVIDER_CALLS", raising=False)
    client = _client(temp_db=temp_db)
    availability = client.get("/api/studio/rag/rerank-strategies")
    assert availability.status_code == 200, availability.text
    strategies = {item["id"]: item for item in availability.json()["strategies"]}
    assert list(strategies) == ["lexical", "cross_encoder", "llm"]
    assert strategies["lexical"]["status"] == "Ready"
    assert strategies["lexical"]["available"] is True
    assert strategies["cross_encoder"]["status"] == "Not configured"
    assert any(
        "sentence-transformers" in item
        for item in strategies["cross_encoder"]["missing"]
    )
    assert strategies["llm"]["status"] == "Not configured"
    assert any(
        "GEMINI_API_KEY" in item for item in strategies["llm"]["missing"]
    )
    for strategy in ("cross_encoder", "llm"):
        response = client.post(
            "/api/studio/rag/retrieval/query",
            json={
                "query": "change billing settings",
                "source": "configured",
                "technique": "basic",
                "enable_reranking": True,
                "rerank_strategy": strategy,
                "retrieval_top_k": 5,
                "rerank_top_n": 2,
            },
        )
        assert response.status_code == 422, response.text
        assert "is not configured" in response.json()["detail"]


def test_rag_studio_cross_encoder_executes_when_configured(
    temp_db, monkeypatch
) -> None:
    class _FakeCrossEncoder:
        model_name = "fake-cross-encoder"

        def predict(self, pairs):
            return [
                round((index + 1) / max(1, len(pairs)), 4)
                for index in range(len(pairs))
            ]

    monkeypatch.setattr(
        "support_agent.rag.reranking.create_default_cross_encoder",
        lambda model_name=None: _FakeCrossEncoder(),
    )
    client = _client(temp_db=temp_db)
    response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "change billing settings",
            "source": "configured",
            "technique": "basic",
            "k": 3,
            "enable_reranking": True,
            "rerank_strategy": "cross_encoder",
            "retrieval_top_k": 5,
            "rerank_top_n": 3,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["optional_reranking"]["fallback_used"] is False
    assert body["rerank"]["strategy"] == "cross_encoder"
    assert body["rerank"]["reranker"] == "cross_encoder"
    assert body["rerank"]["model_name"] == "fake-cross-encoder"
    assert [hit["document_id"] for hit in body["hits"]] == [
        "doc-4",
        "doc-3",
        "doc-2",
    ]


class _FakeProviders:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, list[dict[str, str]]]] = []

    def available_models(self):
        return [
            ModelSpec(
                "gemini-3.1-flash-lite",
                "gemini",
                context_window=1_000_000,
            )
        ]

    def complete(self, model, messages, **_kwargs):
        self.calls.append((str(model), [dict(item) for item in messages]))
        if self.fail:
            raise RuntimeError("provider unavailable")
        prompt = str(messages[-1].get("content") or "")
        indices = [int(value) for value in re.findall(r"^\[(\d+)\]", prompt, re.M)]
        ranking = list(reversed(indices))
        scores = {
            str(index): round(1.0 - position / max(1, len(ranking)), 4)
            for position, index in enumerate(ranking)
        }
        return ProviderResponse(
            text=json.dumps({"ranking": ranking, "scores": scores}),
            model=str(model),
            provider="gemini",
        )


def test_rag_studio_llm_executes_when_configured_and_falls_back_on_failure(
    temp_db, monkeypatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ALLOW_LIVE_PROVIDER_CALLS", "1")
    providers = _FakeProviders()
    platform = SimpleNamespace(
        providers=providers, retriever=InMemoryRetriever(_hits())
    )
    client = _client(platform=platform)
    availability = client.get("/api/studio/rag/rerank-strategies").json()
    llm = next(
        item for item in availability["strategies"] if item["id"] == "llm"
    )
    assert llm["available"] is True
    assert llm["status"] == "Ready"

    request = {
        "query": "change billing settings",
        "source": "configured",
        "technique": "basic",
        "k": 3,
        "enable_reranking": True,
        "rerank_strategy": "llm",
        "retrieval_top_k": 5,
        "rerank_top_n": 3,
    }
    response = client.post("/api/studio/rag/retrieval/query", json=request)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["optional_reranking"]["fallback_used"] is False
    assert body["rerank"]["strategy"] == "llm"
    assert body["rerank"]["reranker"] == "llm"
    assert body["rerank"]["fallback_used"] is False
    assert [hit["document_id"] for hit in body["hits"]] == [
        "doc-4",
        "doc-3",
        "doc-2",
    ]
    assert providers.calls
    assert providers.calls[0][0] == "gemini-3.1-flash-lite"

    failing_providers = _FakeProviders(fail=True)
    failing_client = _client(
        platform=SimpleNamespace(
            providers=failing_providers, retriever=InMemoryRetriever(_hits())
        )
    )
    fallback = failing_client.post(
        "/api/studio/rag/retrieval/query", json=request
    )
    assert fallback.status_code == 200, fallback.text
    fallback_body = fallback.json()
    assert fallback_body["optional_reranking"]["fallback_used"] is True
    assert fallback_body["optional_reranking"]["proxy"] is True
    assert "LLM reranking failed" in fallback_body["rerank"]["fallback_reason"]
    assert fallback_body["rerank"]["fallback_used"] is True
    assert fallback_body["rerank"]["after"]
    assert "ADMIN-ONLY-SECRET" not in json.dumps(fallback_body)


def test_rag_studio_optional_reranking_works_with_uploaded_document(
    temp_db,
) -> None:
    client = _client(temp_db=temp_db)
    upload = client.post(
        "/api/studio/rag/documents",
        json={
            "filename": "hr-policy.md",
            "content": (
                "# Employee Leave Policy\n\n"
                "## Annual leave\n"
                "Full-time employees receive 20 days of paid annual leave. "
                "Submit requests in the HR portal.\n\n"
                "## Equipment\n"
                "Employees receive a monitor, headset, and ergonomic accessories. "
                "Submit receipts within thirty days.\n\n"
                "## Travel\n"
                "Approved travel expenses are reimbursed after manager review.\n"
            ),
        },
    )
    assert upload.status_code == 200, upload.text
    document_id = upload.json()["document_id"]
    chunking = client.post(
        "/api/studio/rag/chunking/run",
        json={
            "document_id": document_id,
            "strategies": ["recursive"],
            "chunk_size": 120,
            "chunk_overlap": 10,
        },
    )
    assert chunking.status_code == 200, chunking.text
    response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "How many days of annual leave?",
            "source": "uploads",
            "technique": "basic",
            "document_id": document_id,
            "k": 2,
            "enable_reranking": True,
            "rerank_strategy": "lexical",
            "retrieval_top_k": 3,
            "rerank_top_n": 2,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert body["optional_reranking"]["enabled"] is True
    assert body["optional_reranking"]["strategy"] == "lexical"
    assert body["rerank"]["before"]
    assert body["rerank"]["after"]
    assert all(
        hit["document_id"] == document_id for hit in body["hits"]
    )
    assert any(
        "20 days of paid annual leave" in str(hit.get("snippet") or "")
        for hit in body["hits"]
    )
