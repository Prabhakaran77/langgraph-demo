"""SSE contract tests for citation and retrieval evidence."""

from __future__ import annotations

from support_agent.graph import build_agent
from support_agent.rag import (
    DocumentAccess,
    InMemoryRetriever,
    RetrievalHit,
    build_kb_tool,
)
from tests.conftest import (
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)
from tests.test_web_ui import chat, make_client, new_session

SEARCH_QUERY = "How do I install the VPN client on Windows?"


def _hit(chunk_id: str = "chk_windows_install") -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id="doc-vpn-windows",
        title="VPN Client Setup — Windows",
        version="1.0",
        content=(
            "Open the Company Portal, download the VPN client, run the "
            "installer as an administrator, and restart the device."
        ),
        document_access=DocumentAccess(
            tenant_id="demo", acl_tags=("employee",)
        ),
        page=None,
        section="Installing the client",
        score=0.91,
        rank=1,
        metadata={"tenant_id": "demo", "acl_tags": ["employee"]},
        backend="memory",
    )


def _graph(support_tools, hits):
    kb_tool = build_kb_tool(InMemoryRetriever(hits))
    tools = [kb_tool, *support_tools[1:]]
    planner = ScriptedStructuredLLM([plan_response(requires_tools=True)])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": SEARCH_QUERY},
                "call_search",
            ),
            "Download the client from the Company Portal, run it as an "
            "administrator, and restart the device.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(94)])
    return build_agent(executor, planner, judge, tools)


def test_final_payload_and_history_include_citations(temp_db, support_tools):
    client = make_client(_graph(support_tools, [_hit()]))
    session = new_session(client)

    events = chat(client, session["session_id"], SEARCH_QUERY)
    tool_event = next(data for name, data in events if name == "tool")
    final = events[-1][1]["assistant"]

    assert tool_event["tool"]["citations"][0]["chunk_id"] == "chk_windows_install"
    assert tool_event["tool"]["retrieval"]["backend"] == "memory"
    assert tool_event["tool"]["retrieval"]["hit_count"] == 1
    assert final["citations"][0]["document_id"] == "doc-vpn-windows"
    assert final["citations"][0]["section"] == "Installing the client"
    assert final["citations"][0]["title"] == "VPN Client Setup — Windows"

    search_entry = next(
        entry
        for entry in final["timeline"]
        if entry.get("label") == "Searching Knowledge Base"
    )
    assert "1 source" in search_entry["detail"]

    history = client.post(
        "/api/session", json={"session_id": session["session_id"]}
    ).json()["history"]
    assert history[-1]["assistant"]["citations"][0]["chunk_id"] == (
        "chk_windows_install"
    )


def test_zero_hit_turn_reports_no_evidence_and_no_citations(temp_db, support_tools):
    client = make_client(_graph(support_tools, []))
    session = new_session(client)

    events = chat(client, session["session_id"], SEARCH_QUERY)
    tool_event = next(data for name, data in events if name == "tool")
    final = events[-1][1]["assistant"]

    assert tool_event["tool"]["citations"] == []
    assert tool_event["tool"]["retrieval"]["zero_hit"] is True
    assert final["citations"] == []
    search_entry = next(
        entry
        for entry in final["timeline"]
        if entry.get("label") == "Searching Knowledge Base"
    )
    assert "no evidence" in search_entry["detail"]


def test_restricted_document_is_never_cited_or_forwarded(temp_db, support_tools):
    restricted = RetrievalHit(
        chunk_id="chk_admin_runbook",
        document_id="doc-vpn-admin-runbook",
        title="Admin Runbook",
        version="1.0",
        content="SECRET-ADMIN-CERTIFICATE-ROTATION",
        document_access=DocumentAccess(tenant_id="demo", acl_tags=("admin",)),
        section="Gateway certificate rotation",
        score=0.99,
        rank=1,
        backend="memory",
    )
    client = make_client(_graph(support_tools, [restricted, _hit()]))
    session = new_session(client)

    events = chat(client, session["session_id"], SEARCH_QUERY)
    tool_event = next(data for name, data in events if name == "tool")
    final = events[-1][1]["assistant"]

    assert [c["chunk_id"] for c in tool_event["tool"]["citations"]] == [
        "chk_windows_install"
    ]
    assert [c["chunk_id"] for c in final["citations"]] == [
        "chk_windows_install"
    ]
    assert "SECRET-ADMIN-CERTIFICATE-ROTATION" not in tool_event["tool"]["result"]
    assert "SECRET-ADMIN-CERTIFICATE-ROTATION" not in final["content"]
    assert "doc-vpn-admin-runbook" not in str(final["citations"])
