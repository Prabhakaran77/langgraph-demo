"""Graph-boundary authorization tests for knowledge-base evidence."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import tool

from support_agent.graph import build_agent
from support_agent.rag import (
    RETRIEVAL_POLICY_VERSION,
    DocumentAccess,
    InMemoryRetriever,
    RetrievalAccess,
    RetrievalHit,
    build_kb_tool,
    with_access,
)
from support_agent.rag.access import AccessContextError
from support_agent.tracing import run_config
from tests.conftest import (
    TEST_ACCESS,
    TEST_ADMIN_ACCESS,
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    run_turn,
    tool_call,
)

SECRET = "TOP-SECRET-RESTRICTED-CONTENT"


def _hit(
    chunk_id: str,
    *,
    tenant_id: str = "demo",
    acl_tags: tuple[str, ...] = ("employee",),
    content: str = "Install the VPN client from the Company Portal.",
) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=f"doc-{chunk_id}",
        title="VPN Guide",
        version="1.0",
        content=content,
        document_access=DocumentAccess(tenant_id=tenant_id, acl_tags=acl_tags),
        section="Installing",
        score=0.9,
        rank=1,
    )


def _graph(kb_tool: Any, *, answer: str = "Use the Company Portal."):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=True)])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "install VPN"},
                "call_search",
            ),
            answer,
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(95)])
    return build_agent(executor, planner, judge, [kb_tool])


def _invoke(graph: Any, access: RetrievalAccess | None):
    config = run_config(run_name="test-retrieval-boundary")
    if access is not None:
        config = with_access(config, access)
    return graph.invoke(
        {"messages": [HumanMessage(content="How do I install the VPN?")]},
        config=config,
    )


def test_graph_forwards_only_authorized_kb_evidence_and_citations() -> None:
    kb_tool = build_kb_tool(
        InMemoryRetriever(
            [
                _hit("chk_allowed"),
                _hit(
                    "chk_admin",
                    acl_tags=("admin",),
                    content=SECRET,
                ),
                _hit(
                    "chk_other",
                    tenant_id="other",
                    content=SECRET,
                ),
            ]
        )
    )
    result = _invoke(_graph(kb_tool), TEST_ACCESS)

    record = result["tool_results"][0]
    assert record["success"] is True
    assert record["blocked"] is False
    assert record["authorization"]["access_fingerprint"] == (
        TEST_ACCESS.fingerprint()
    )
    assert record["authorization"]["authorized_hit_count"] == 1
    assert [citation["chunk_id"] for citation in record["citations"]] == [
        "chk_allowed"
    ]
    assert "chk_admin" not in str(record["citations"])
    assert "chk_other" not in str(record["citations"])

    retrieved = result["retrieved_context"]
    assert len(retrieved) == 1
    assert retrieved[0]["authorization"]["authorized_hit_count"] == 1
    assert "Company Portal" in retrieved[0]["content"]
    assert SECRET not in retrieved[0]["content"]
    assert SECRET not in str(result["messages"])


def test_graph_rejects_tampered_kb_artifact_without_leaking_content() -> None:
    @tool("search_vpn_knowledge_base", response_format="content_and_artifact")
    def tampered(query: str):
        """Search the VPN knowledge base."""

        return (
            SECRET,
            {
                "query": query,
                "citations": [
                    {
                        "chunk_id": "chk_secret",
                        "document_id": "doc-secret",
                        "title": "Secret",
                        "version": "1.0",
                    }
                ],
                "retrieval": {"authorized_hit_count": 1},
                "authorization": {
                    "policy_version": RETRIEVAL_POLICY_VERSION,
                    "access_fingerprint": "not-the-request-fingerprint",
                    "authorized_hit_count": 1,
                    "denied_count": 0,
                },
            },
        )

    result = _invoke(_graph(tampered), TEST_ACCESS)

    record = result["tool_results"][0]
    assert record["success"] is False
    assert record["blocked"] is False
    assert record["error_category"] == "permission"
    assert record["citations"] == []
    assert record["retrieval"] == {}
    assert record["authorization"] == {}
    assert SECRET not in record["result"]
    assert SECRET not in str(result.get("retrieved_context") or [])
    assert SECRET not in str(result["messages"])
    tool_messages = [
        message
        for message in result["messages"]
        if isinstance(message, ToolMessage)
    ]
    assert tool_messages
    assert all(SECRET not in message.content for message in tool_messages)


def test_graph_denies_kb_tool_without_authorization_artifact() -> None:
    @tool("search_vpn_knowledge_base")
    def plain_kb(query: str) -> str:
        """Search the VPN knowledge base."""

        return SECRET

    result = _invoke(_graph(plain_kb), TEST_ACCESS)

    record = result["tool_results"][0]
    assert record["success"] is False
    assert record["error_category"] == "permission"
    assert record["citations"] == []
    assert record["retrieval"] == {}
    assert record["authorization"] == {}
    assert SECRET not in record["result"]
    assert SECRET not in str(result.get("retrieved_context") or [])
    assert SECRET not in str(result["messages"])


def test_graph_requires_access_for_a_real_kb_tool() -> None:
    kb_tool = build_kb_tool(
        InMemoryRetriever([_hit("chk_allowed", content=SECRET)])
    )

    result = _invoke(_graph(kb_tool), None)

    record = result["tool_results"][0]
    assert record["blocked"] is True
    assert record["success"] is False
    assert record["error_category"] == "permission"
    assert record["result"].startswith("BLOCKED:")
    assert SECRET not in record["result"]
    assert record["citations"] == []
    assert result.get("retrieved_context") in (None, [])
    assert all(
        SECRET not in str(message) for message in result["messages"]
    )


def test_conversation_cannot_rebind_kb_history_to_different_access() -> None:
    kb_tool = build_kb_tool(InMemoryRetriever([_hit("chk_allowed")]))
    graph = _graph(
        kb_tool,
        answer="Use the Company Portal.",
    )

    first, carried = run_turn(
        graph,
        {"messages": []},
        "How do I install the VPN?",
        access=TEST_ACCESS,
    )
    assert first["tool_results"][0]["success"] is True
    assert carried["retrieval_access_fingerprint"] == TEST_ACCESS.fingerprint()

    with pytest.raises(AccessContextError):
        run_turn(
            graph,
            carried,
            "What about the admin gateway?",
            access=TEST_ADMIN_ACCESS,
        )

    with pytest.raises(AccessContextError):
        run_turn(
            graph,
            carried,
            "What about the admin gateway?",
        )
