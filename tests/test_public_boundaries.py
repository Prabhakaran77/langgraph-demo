"""End-to-end security tests for the P0-3 public projection boundary.

These tests exercise every public exposure surface that does not require a live
database or model: SSE tool/evaluation/final events, session history reads, and
the error path.  They intentionally build legacy/raw records containing internal
sentinels so a regression in the boundary is easy to detect.
"""

from __future__ import annotations

import json

from support_agent.graph import build_agent
from support_agent.public_payloads import CONTRACT_VERSION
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

INTERNAL_SENTINELS = (
    "FULL-CONTEXT-SENTINEL",
    "EVAL-REASON-SENTINEL",
    "CRITERIA-SENTINEL",
    "SUGGEST-SENTINEL",
    "TOOL-OUTPUT-SENTINEL",
    "ARG-SENTINEL",
    "FINGERPRINT-SENTINEL",
    "RETRIEVED-SENTINEL",
    "MESSAGE-SENTINEL",
    "TIMELINE-SENTINEL",
    "EXCEPTION-SENTINEL",
)


def _legacy_assistant() -> dict:
    return {
        "id": "legacy-a",
        "role": "assistant",
        "content": "Legacy answer",
        "pending": False,
        "verification": "verified",
        "verification_label": "Verified",
        "score": 95,
        "best_score": 95,
        "threshold": 80,
        "execution_status": "completed",
        "issues": [],
        "feedback": "Safe feedback",
        "timeline": [
            {
                "id": "tl-1",
                "phase": "tool",
                "label": "Searching Knowledge Base",
                "detail": "Query: vpn",
                "status": "success",
                "kind": "tool",
                "tool": "mystery_tool",
                "internal_debug": "TIMELINE-SENTINEL",
            }
        ],
        "tools": [
            {
                "tool": "mystery_tool",
                "args": {"secret_arg": "ARG-SENTINEL"},
                "result": "TOOL-OUTPUT-SENTINEL",
                "success": True,
            },
            {
                "tool": "search_vpn_knowledge_base",
                "args": {"query": "vpn", "tenant_id": "demo"},
                "result": "FULL-CONTEXT-SENTINEL",
                "success": True,
                "citations": [
                    {
                        "document_id": "doc-1",
                        "title": "VPN Guide",
                        "chunk_id": "chk-1",
                        "snippet": "Approved snippet",
                        "content": "FULL-CONTEXT-SENTINEL",
                        "document_access": {"tenant_id": "demo"},
                        "authorization": {"access_fingerprint": "FINGERPRINT-SENTINEL"},
                    }
                ],
                "retrieval": {
                    "backend": "faiss",
                    "k": 4,
                    "hit_count": 1,
                    "authorized_hit_count": 1,
                    "candidate_count": 9,
                    "denied_count": 8,
                },
                "authorization": {"access_fingerprint": "FINGERPRINT-SENTINEL"},
            },
        ],
        "evaluations": [
            {
                "score": 95,
                "passed": True,
                "threshold": 80,
                "verification_status": "verified",
                "issues": [],
                "feedback": "Safe feedback",
                "evaluation_reason": "EVAL-REASON-SENTINEL",
                "failed_criteria": [
                    {"criterion": "grounding", "reason": "CRITERIA-SENTINEL"}
                ],
                "suggested_correction": "SUGGEST-SENTINEL",
            }
        ],
        "corrections": [],
        "correction_attempts": 0,
        "demo_mode": False,
        "created_at": "2026-12-12T00:00:00+00:00",
        "completed_at": "2026-12-12T00:00:01+00:00",
        "citations": [],
        "messages": ["MESSAGE-SENTINEL"],
        "retrieved_context": [{"content": "RETRIEVED-SENTINEL"}],
        "access_fingerprint": "FINGERPRINT-SENTINEL",
    }


def test_session_history_reprojects_legacy_records_through_the_boundary() -> None:
    client = make_client(object())
    session = new_session(client)
    stored = client.app.state.store.get(session["session_id"])
    assert stored is not None
    stored.history.append(
        {
            "id": "legacy-turn",
            "user": "Legacy question",
            "assistant": _legacy_assistant(),
            "created_at": "2026-12-12T00:00:00+00:00",
        }
    )

    response = client.post(
        "/api/session", json={"session_id": session["session_id"]}
    )
    assert response.status_code == 200
    payload = response.json()
    serialized = json.dumps(payload)

    assert payload["contract_version"] == CONTRACT_VERSION == "1.4"
    turn = payload["history"][0]
    assistant = turn["assistant"]

    unknown, kb = assistant["tools"]
    assert unknown["tool"] == "unsupported"
    assert unknown["result_kind"] == "denied"
    assert unknown["args"] == {}
    assert kb["tool"] == "search_vpn_knowledge_base"
    assert kb["result_kind"] == "summary"
    assert kb["result"] == kb["summary"]
    assert kb["citations"][0]["snippet"] == "Approved snippet"
    assert kb["retrieval"] == {
        "backend": "faiss",
        "k": 4,
        "latency_ms": 0.0,
        "hit_count": 1,
        "zero_hit": False,
        "top_score": None,
    }

    assert "messages" not in assistant
    assert "retrieved_context" not in assistant
    assert "access_fingerprint" not in assistant
    assert "evaluation_reason" not in assistant["evaluations"][0]
    assert "failed_criteria" not in assistant["evaluations"][0]
    assert "suggested_correction" not in assistant["evaluations"][0]
    assert "internal_debug" not in assistant["timeline"][0]

    for sentinel in INTERNAL_SENTINELS:
        assert sentinel not in serialized, sentinel


def test_sse_tool_and_evaluation_events_are_projected_with_contract_version(
    temp_db, support_tools
) -> None:
    planner = ScriptedStructuredLLM([plan_response(requires_tools=True)])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "mystery_tool",
                {"secret_arg": "ARG-SENTINEL"},
                "call_unknown",
            ),
            "Safe final answer.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                95,
                feedback="Safe feedback.",
                reason="EVAL-REASON-SENTINEL",
                failed_criteria=[
                    {"criterion": "grounding", "reason": "CRITERIA-SENTINEL"}
                ],
                suggested_correction="SUGGEST-SENTINEL",
            )
        ]
    )
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)
    session = new_session(client)

    events = chat(client, session["session_id"], "Use an unknown tool.")
    serialized = json.dumps(events)

    for _name, data in events:
        assert data["contract_version"] == CONTRACT_VERSION

    tool_event = next(data for name, data in events if name == "tool")
    assert tool_event["tool"]["tool"] == "unsupported"
    assert tool_event["tool"]["result_kind"] == "denied"
    assert tool_event["tool"]["args"] == {}
    assert tool_event["tool"]["success"] is False

    evaluation_event = next(
        data for name, data in events if name == "evaluation"
    )
    assert "evaluation_reason" not in evaluation_event["evaluation"]
    assert "failed_criteria" not in evaluation_event["evaluation"]
    assert "suggested_correction" not in evaluation_event["evaluation"]

    final = events[-1][1]["assistant"]
    assert final["tools"][0]["tool"] == "unsupported"
    assert final["tools"][0]["result_kind"] == "denied"
    assert "mystery_tool" not in serialized
    for sentinel in (
        "ARG-SENTINEL",
        "TOOL-OUTPUT-SENTINEL",
        "EVAL-REASON-SENTINEL",
        "CRITERIA-SENTINEL",
        "SUGGEST-SENTINEL",
    ):
        assert sentinel not in serialized, sentinel


def test_kb_tool_never_exposes_full_retrieved_context_in_sse_or_history(
    temp_db, support_tools
) -> None:
    content = (
        "Use the Company Portal to download the VPN client. " * 8
        + "FULL-CONTEXT-SENTINEL"
    )
    hit = RetrievalHit(
        chunk_id="chk_windows",
        document_id="doc-vpn-windows",
        title="VPN Client Setup — Windows",
        version="1.0",
        content=content,
        document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
        section="Installing the client",
        score=0.91,
        rank=1,
        metadata={"tenant_id": "demo", "acl_tags": ["employee"]},
        backend="memory",
    )
    kb_tool = build_kb_tool(InMemoryRetriever([hit]))
    tools = [kb_tool, *support_tools[1:]]
    planner = ScriptedStructuredLLM([plan_response(requires_tools=True)])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "install VPN"},
                "call_search",
            ),
            "Install the client from the Company Portal.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(94)])
    client = make_client(build_agent(executor, planner, judge, tools))
    session = new_session(client)

    events = chat(client, session["session_id"], "How do I install the VPN?")
    serialized = json.dumps(events)
    tool_event = next(data for name, data in events if name == "tool")
    tool = tool_event["tool"]

    assert tool["result_kind"] == "summary"
    assert tool["result"] == tool["summary"]
    expected_snippet = content[:239].rstrip() + "…"
    assert tool["citations"][0]["snippet"] == expected_snippet
    assert "FULL-CONTEXT-SENTINEL" not in serialized
    assert "FULL-CONTEXT-SENTINEL" not in tool["result"]
    assert "authorization" not in tool
    assert "authorized_hit_count" not in tool["retrieval"]

    restored = client.post(
        "/api/session", json={"session_id": session["session_id"]}
    ).json()
    history_serialized = json.dumps(restored)
    assert "FULL-CONTEXT-SENTINEL" not in history_serialized
    assert restored["history"][-1]["assistant"]["citations"][0][
        "chunk_id"
    ] == "chk_windows"


class _ExplodingGraph:
    def stream(self, *args, **kwargs):
        raise RuntimeError("EXCEPTION-SENTINEL: internal stack detail")


def test_error_event_does_not_expose_exception_text(temp_db, support_tools) -> None:
    client = make_client(_ExplodingGraph())
    session = new_session(client)

    events = chat(client, session["session_id"], "My VPN is broken.")
    body = json.dumps(events)

    assert events[-1][0] == "error"
    assert "EXCEPTION-SENTINEL" not in body
    assert "internal error" in events[-1][1]["message"].casefold()
    assistant = events[-1][1]["assistant"]
    for internal in (
        "messages",
        "retrieved_context",
        "draft_response",
        "best_response",
        "correction_instructions",
        "evaluation_reason",
    ):
        assert internal not in assistant
