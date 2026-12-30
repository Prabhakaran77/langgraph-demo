"""Backend regression tests for the RAG Studio reranking demo."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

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
    return [
        RetrievalHit(
            chunk_id="chk_cafeteria",
            document_id="doc-cafeteria",
            title="Cafeteria Menu",
            version="1.0",
            content="Today's cafeteria menu includes soup, salad, and sandwiches.",
            document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
            page=2,
            section="Menu",
            score=0.95,
            metadata={"source": "cafeteria.md"},
            backend="memory",
        ),
        RetrievalHit(
            chunk_id="chk_install",
            document_id="doc-product",
            title="Widget Setup Guide",
            version="1.0",
            content=(
                "Install the desktop app from the downloads page and sign in "
                "with your workspace account."
            ),
            document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
            page=1,
            section="Installation",
            score=0.6,
            metadata={"source": "widget-setup.md"},
            backend="memory",
        ),
        RetrievalHit(
            chunk_id="chk_billing",
            document_id="doc-product",
            title="Widget Setup Guide",
            version="1.0",
            content=(
                "Open workspace settings to change billing preferences and "
                "update the payment method."
            ),
            document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
            page=3,
            section="Billing",
            score=0.2,
            metadata={"source": "widget-setup.md"},
            backend="memory",
        ),
        RetrievalHit(
            chunk_id="chk_restricted",
            document_id="doc-restricted",
            title="Restricted Runbook",
            version="1.0",
            content="ADMIN-ONLY-SECRET rate limit override code.",
            document_access=DocumentAccess(tenant_id="demo", acl_tags=("admin",)),
            page=1,
            section="Override",
            score=0.9,
            metadata={"source": "restricted.md"},
            backend="memory",
        ),
    ]


def _client(temp_db: Path) -> TestClient:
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


def test_rerank_demo_supports_all_three_strategies_with_before_after_snippets(
    temp_db,
) -> None:
    client = _client(temp_db)
    cases = {
        "lexical": {
            "reranker": "lexical",
            "fallback_used": False,
            "proxy": False,
        },
        "cross_encoder": {
            "reranker": "cross_encoder_lexical_proxy",
            "fallback_used": True,
            "proxy": True,
        },
        "llm": {
            "reranker": "llm_lexical_fallback",
            "fallback_used": True,
            "proxy": True,
        },
    }
    for strategy, expected in cases.items():
        response = client.post(
            "/api/studio/rag/retrieval/query",
            json={
                "query": "change billing settings",
                "source": "configured",
                "technique": "rerank",
                "k": 3,
                "retrieval_top_k": 5,
                "rerank_top_n": 3,
                "rerank_strategy": strategy,
            },
        )
        assert response.status_code == 200, (strategy, response.text)
        body = response.json()
        assert body["available"] is True
        assert body["backend"] == "reranked"
        # Authorization is preserved: restricted content never appears.
        serialized = str(body)
        assert "ADMIN-ONLY-SECRET" not in serialized
        assert body["rerank"]["strategy"] == strategy
        assert body["rerank"]["reranker"] == expected["reranker"]
        assert body["rerank"]["fallback_used"] is expected["fallback_used"]
        assert body["rerank"]["proxy"] is expected["proxy"]
        if strategy == "lexical":
            assert body["rerank"]["fallback_reason"] == ""
        else:
            assert body["rerank"]["fallback_reason"]
        assert body["hits"][0]["document_id"] == "doc-product"
        before = body["rerank"]["before"]
        after = body["rerank"]["after"]
        assert before and after
        for record in before + after:
            assert isinstance(record["title"], str) and record["title"]
            assert isinstance(record["snippet"], str) and record["snippet"]
            assert record["rank"] >= 1
        # Before reflects the original retrieval order; after promotes the
        # relevant billing chunk.
        assert before[0]["chunk_id"] == "chk_cafeteria"
        assert after[0]["chunk_id"] == "chk_billing"
        assert after[0]["snippet"].startswith("Open workspace settings")


def test_rerank_demo_rejects_unknown_strategy_with_422(temp_db) -> None:
    client = _client(temp_db)
    response = client.post(
        "/api/studio/rag/retrieval/query",
        json={
            "query": "change billing settings",
            "source": "configured",
            "technique": "rerank",
            "k": 3,
            "retrieval_top_k": 5,
            "rerank_top_n": 3,
            "rerank_strategy": "magic",
        },
    )
    assert response.status_code == 422
    assert "rerank_strategy" in response.json()["detail"]
