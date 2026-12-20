"""Integration tests for the FastAPI/SSE chat adapter.

These tests drive a real compiled LangGraph graph with scripted LLMs, then
assert on the exact events the browser receives. No network calls are made.
"""

from __future__ import annotations

import json
from typing import Any, List, Optional, Tuple

from fastapi.testclient import TestClient

from support_agent.graph import build_agent
from support_agent.web import AgentRuntime, create_app
from tests.conftest import (
    TEST_ACCESS,
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)

Event = Tuple[str, dict]


def parse_sse(body: str) -> List[Event]:
    events: List[Event] = []
    for block in body.strip().split("\n\n"):
        event = "message"
        data_lines: List[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].lstrip())
        if data_lines:
            events.append((event, json.loads("\n".join(data_lines))))
    return events


def chat(
    client: TestClient,
    session_id: str,
    message: str,
    *,
    demo_mode: Optional[bool] = None,
) -> List[Event]:
    payload: dict[str, Any] = {"session_id": session_id, "message": message}
    if demo_mode is not None:
        payload["demo_mode"] = demo_mode
    with client.stream("POST", "/api/chat", json=payload) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())
    return parse_sse(body)


def make_client(
    graph: Any,
    *,
    demo_graph: Any = None,
    default_demo_mode: bool = False,
    access_resolver: Any = None,
) -> TestClient:
    runtime = AgentRuntime(
        production_agent=graph,
        demo_agent_factory=(lambda: demo_graph) if demo_graph is not None else None,
        model_name="Scripted Gemini",
    )
    app = create_app(
        runtime,
        default_demo_mode=default_demo_mode,
        access_resolver=(
            access_resolver
            if access_resolver is not None
            else (lambda request: TEST_ACCESS)
        ),
    )
    return TestClient(app)


def new_session(client: TestClient, **payload: Any) -> dict:
    response = client.post("/api/session", json=payload)
    assert response.status_code == 200
    return response.json()


def test_verified_turn_streams_workflow_tools_and_final_answer(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=True)])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "install VPN on Windows"},
                "call_search",
            ),
            "Download the Acme VPN client, sign in, and approve the MFA prompt.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(95, feedback="Grounded in the knowledge base.")]
    )
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)

    session = new_session(client)
    assert session["session_id"]
    assert session["model"] == "Scripted Gemini"
    assert session["history"] == []
    assert session["demo_mode"] is False

    events = chat(
        client,
        session["session_id"],
        "How do I install the VPN on Windows?",
    )
    event_names = [name for name, _ in events]

    assert event_names[0] == "assistant_start"
    assert "plan" in event_names
    assert "tool" in event_names
    assert "evaluation" in event_names
    assert event_names[-1] == "final"

    final = events[-1][1]["assistant"]
    assert final["pending"] is False
    assert final["verification"] == "verified"
    assert final["verification_label"] == "Verified"
    assert final["execution_status"] == "completed"
    assert final["score"] == 95
    assert "Download the Acme VPN client" in final["content"]

    labels = [entry["label"] for entry in final["timeline"]]
    assert labels[0] == "Planning"
    assert "Searching Knowledge Base" in labels
    assert "Evaluating Response" in labels
    assert labels[-1] == "Verified"

    assert len(final["tools"]) == 1
    tool = final["tools"][0]
    assert tool["tool"] == "search_vpn_knowledge_base"
    assert tool["success"] is True
    assert tool["result"]
    assert "install VPN on Windows" in tool["args"]["query"]

    plan_event = next(data for name, data in events if name == "plan")
    assert plan_event["plan"]["tasks"]
    tool_event = next(data for name, data in events if name == "tool")
    assert tool_event["tool"]["tool"] == "search_vpn_knowledge_base"


def test_demo_mode_streams_failed_evaluation_then_correction_and_verified_answer(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        [
            "The VPN account is active.",
            "I can't confirm the VPN account status until it has been checked.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(96, feedback="The judge would pass this draft."),
            evaluation_response(96, feedback="The corrected draft is supported."),
        ]
    )
    demo_graph = build_agent(
        executor, planner, judge, support_tools, demo_mode=True
    )
    production_graph = build_agent(
        executor, planner, judge, support_tools, demo_mode=False
    )
    client = make_client(production_graph, demo_graph=demo_graph)

    session = new_session(client, demo_mode=True)
    assert session["demo_mode"] is True
    assert client.get("/api/health").json()["demo_available"] is True

    events = chat(
        client,
        session["session_id"],
        "Is my VPN account active?",
    )
    event_names = [name for name, _ in events]
    assert "evaluation" in event_names
    assert "correction" in event_names
    assert event_names[-1] == "final"

    evaluations = [
        data["evaluation"] for name, data in events if name == "evaluation"
    ]
    assert len(evaluations) == 2
    assert evaluations[0]["passed"] is False
    assert evaluations[0]["issues"]
    assert evaluations[1]["passed"] is True

    corrections = [
        data["correction"] for name, data in events if name == "correction"
    ]
    assert len(corrections) == 1
    assert corrections[0]["attempt"] == 1
    assert corrections[0]["max_attempts"] == 2
    assert corrections[0]["issues"]

    final = events[-1][1]["assistant"]
    assert final["demo_mode"] is True
    assert final["pending"] is False
    assert final["verification"] == "verified"
    assert final["verification_label"] == "Verified"
    assert final["correction_attempts"] == 1
    assert "active" not in final["content"].casefold()
    labels = [entry["label"] for entry in final["timeline"]]
    assert "Correcting Response" in labels
    assert labels[-1] == "Verified"


def test_judge_unavailable_marks_answer_unverified(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(["Here is the best answer I can give."])
    judge = ScriptedStructuredLLM([RuntimeError("judge API unavailable")])
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)

    session = new_session(client)
    events = chat(client, session["session_id"], "My VPN is slow.")

    evaluation = next(
        data["evaluation"] for name, data in events if name == "evaluation"
    )
    assert evaluation["verification_status"] == "unavailable"
    assert evaluation["judge_fallback"] is True

    final = events[-1][1]["assistant"]
    assert final["verification"] == "unverified"
    assert final["verification_label"] == "Unverified"
    assert final["execution_status"] == "unverified"
    assert "couldn't verify" in final["content"].casefold()
    assert final["timeline"][-1]["label"] == "Unverified"
    assert final["timeline"][-1]["status"] == "unverified"


def test_failed_evaluation_after_retries_marks_answer_failed(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        ["First unsupported draft.", "Second unsupported draft."]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(40, issues=["The answer is not grounded."]),
            evaluation_response(35, issues=["The answer is still not grounded."]),
        ]
    )
    graph = build_agent(
        executor,
        planner,
        judge,
        support_tools,
        max_correction_attempts=1,
    )
    client = make_client(graph)

    session = new_session(client)
    events = chat(client, session["session_id"], "Check my VPN account.")

    evaluations = [
        data["evaluation"] for name, data in events if name == "evaluation"
    ]
    assert len(evaluations) == 2
    assert all(evaluation["passed"] is False for evaluation in evaluations)

    final = events[-1][1]["assistant"]
    assert final["verification"] == "failed"
    assert final["verification_label"] == "Failed"
    assert final["execution_status"] == "escalated"
    assert final["correction_attempts"] == 1
    assert final["best_score"] == 40
    assert final["timeline"][-1]["label"] == "Failed"
    assert final["timeline"][-1]["status"] == "failed"
    assert all(entry["status"] != "running" for entry in final["timeline"])
    assert "escalating" in final["content"].casefold()


def test_session_history_is_returned_for_refresh(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(["Restart the VPN client after installing."])
    judge = ScriptedStructuredLLM([evaluation_response(92)])
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)

    session = new_session(client)
    chat(client, session["session_id"], "How do I restart the VPN?")

    restored = new_session(client, session_id=session["session_id"])
    assert restored["session_id"] == session["session_id"]
    assert len(restored["history"]) == 1
    turn = restored["history"][0]
    assert turn["user"] == "How do I restart the VPN?"
    assert turn["assistant"]["verification"] == "verified"
    assert "Restart the VPN client" in turn["assistant"]["content"]

    deleted = client.delete(f"/api/session/{session['session_id']}")
    assert deleted.json() == {"deleted": True}
    recreated = new_session(client, session_id=session["session_id"])
    assert recreated["history"] == []


def test_chat_rejects_empty_message_and_reports_busy_session(
    temp_db, support_tools
):
    planner = ScriptedStructuredLLM([])
    executor = ScriptedChatLLM([])
    judge = ScriptedStructuredLLM([])
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)

    session = new_session(client)
    empty = client.post(
        "/api/chat",
        json={"session_id": session["session_id"], "message": "   "},
    )
    assert empty.status_code == 422

    stored = client.app.state.store.get(session["session_id"])
    assert stored is not None
    stored.lock.acquire()
    try:
        events = chat(client, session["session_id"], "Hello?")
    finally:
        stored.lock.release()
    assert events[0][0] == "error"
    assert "still processing" in events[0][1]["message"]


class ExplodingGraph:
    def stream(self, *args, **kwargs):
        raise RuntimeError("simulated graph failure")


def test_agent_exception_becomes_failed_turn_without_history(
    temp_db, support_tools, caplog
):
    caplog.set_level("ERROR", logger="support_agent.web")
    client = make_client(ExplodingGraph())

    session = new_session(client)
    events = chat(client, session["session_id"], "My VPN is broken.")

    assert [name for name, _ in events] == ["assistant_start", "status", "error"]
    error = events[-1][1]
    assert "internal error" in error["message"].casefold()
    assert error["trace_id"]
    assistant = error["assistant"]
    assert assistant["pending"] is False
    assert assistant["verification"] == "failed"
    assert assistant["verification_label"] == "Failed"
    assert assistant["execution_status"] == "error"
    assert assistant["issues"] == ["The agent encountered an internal error."]
    assert assistant["timeline"][-1]["label"] == "Agent error"
    assert assistant["timeline"][-1]["status"] == "failed"
    assert all(entry["status"] != "running" for entry in assistant["timeline"])

    # The detailed exception (with a stack trace) is kept in the backend log,
    # associated with the request, turn and trace identifiers.
    failed = [
        record
        for record in caplog.records
        if record.name == "support_agent.web"
        and "Chat turn failed" in record.getMessage()
    ]
    assert failed
    message = failed[0].getMessage()
    assert f"request_id={error['request_id']}" in message
    assert f"turn_id={error['turn_id']}" in message
    assert f"trace_id={error['trace_id']}" in message
    assert "category=internal_error" in message
    assert failed[0].exc_info is not None
    assert "simulated graph failure" not in json.dumps(error)

    restored = new_session(client, session_id=session["session_id"])
    assert restored["history"] == []


class ProviderDownGraph:
    def stream(self, *args, **kwargs):
        from support_agent.platform.providers import ProviderUnavailable

        raise ProviderUnavailable("upstream gemini secret-detail")


def test_provider_failure_is_classified_without_leaking_details(
    temp_db, support_tools, caplog
):
    caplog.set_level("ERROR", logger="support_agent.web")
    client = make_client(ProviderDownGraph())

    session = new_session(client)
    events = chat(client, session["session_id"], "Hi")

    assert events[-1][0] == "error"
    error = events[-1][1]
    assert "temporarily unavailable" in error["message"].casefold()
    assert error["assistant"]["issues"] == [
        "The AI provider is temporarily unavailable."
    ]
    assert "secret-detail" not in json.dumps(error)
    assert any(
        "category=provider_unavailable" in record.getMessage()
        for record in caplog.records
        if record.name == "support_agent.web"
    )


def test_demo_mode_without_demo_graph_returns_error(temp_db, support_tools):
    planner = ScriptedStructuredLLM([])
    executor = ScriptedChatLLM([])
    judge = ScriptedStructuredLLM([])
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph, demo_graph=None)

    session = new_session(client, demo_mode=True)
    events = chat(client, session["session_id"], "Is my VPN account active?")

    assert events[-1][0] == "error"
    assert "internal error" in events[-1][1]["message"].casefold()
    assert events[-1][1]["assistant"]["verification"] == "failed"


def test_multi_turn_session_keeps_tool_cards_turn_scoped(temp_db, support_tools):
    planner = ScriptedStructuredLLM(
        [plan_response(requires_tools=True), plan_response(requires_tools=True)]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "install VPN"},
                "call_turn_1",
            ),
            "Install the VPN client and sign in.",
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "restart VPN"},
                "call_turn_2",
            ),
            "Restart the VPN client after installation.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(92), evaluation_response(91)]
    )
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)

    session = new_session(client)
    first_events = chat(client, session["session_id"], "How do I install the VPN?")
    second_events = chat(
        client, session["session_id"], "How do I restart the VPN?"
    )

    first = first_events[-1][1]["assistant"]
    second = second_events[-1][1]["assistant"]
    assert len(first["tools"]) == 1
    assert len(second["tools"]) == 1
    assert second["tools"][0]["args"]["query"] == "restart VPN"
    assert "Restart the VPN client" in second["content"]
    assert [
        entry["label"] for entry in second["timeline"]
    ].count("Searching Knowledge Base") == 1

    restored = new_session(client, session_id=session["session_id"])
    assert len(restored["history"]) == 2
    assert [turn["user"] for turn in restored["history"]] == [
        "How do I install the VPN?",
        "How do I restart the VPN?",
    ]


def test_default_demo_mode_applies_and_can_be_overridden(temp_db, support_tools):
    planner = ScriptedStructuredLLM([])
    executor = ScriptedChatLLM([])
    judge = ScriptedStructuredLLM([])
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(
        graph,
        demo_graph=graph,
        default_demo_mode=True,
    )

    assert new_session(client)["demo_mode"] is True
    assert new_session(client, demo_mode=False)["demo_mode"] is False


def test_turn_events_carry_request_and_turn_ids(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(["Restart the VPN client after installing."])
    judge = ScriptedStructuredLLM([evaluation_response(92)])
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)

    session = new_session(client)
    payload = {"session_id": session["session_id"], "message": "How do I restart?"}
    with client.stream("POST", "/api/chat", json=payload) as response:
        request_id = response.headers["x-request-id"]
        turn_id = response.headers["x-turn-id"]
        events = parse_sse("".join(response.iter_text()))

    assert request_id.startswith("req_")
    assert turn_id.startswith("turn_")
    assert events[0][1]["request_id"] == request_id
    assert events[0][1]["turn_id"] == turn_id
    assert events[-1][1]["request_id"] == request_id
    assert events[-1][1]["turn_id"] == turn_id
    assert events[-1][1]["assistant"]["request_id"] == request_id
    assert events[-1][1]["assistant"]["turn_id"] == turn_id
    for _name, data in events:
        assert data.get("request_id") == request_id
        assert data.get("turn_id") == turn_id


def test_streamed_events_include_versioned_activity(temp_db, support_tools):
    planner = ScriptedStructuredLLM([plan_response(requires_tools=True)])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "install VPN on Windows"},
                "call_search",
            ),
            "Install the client, sign in, and approve the MFA prompt.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(91, feedback="Grounded and complete.")]
    )
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)
    session = new_session(client)

    events = chat(client, session["session_id"], "How do I install the VPN?")

    for _name, data in events:
        activity = data.get("activity")
        assert isinstance(activity, list)
        for entry in activity:
            assert entry["schema_version"] == "1.0"
            assert entry["request_id"] == data["request_id"]
            assert entry["turn_id"] == data["turn_id"]
        if "timeline" in data:
            assert len(activity) == len(data["timeline"])

    labels = [entry["label"] for entry in events[-1][1]["activity"]]
    assert labels[0] == "Planning"
    assert "Searching Knowledge Base" in labels
    assert "Evaluating Response" in labels
    assert labels[-1] == "Verified"


def test_index_and_health_endpoints(temp_db, support_tools):
    planner = ScriptedStructuredLLM([])
    executor = ScriptedChatLLM([])
    judge = ScriptedStructuredLLM([])
    graph = build_agent(executor, planner, judge, support_tools)
    client = make_client(graph)

    index = client.get("/")
    assert index.status_code == 200
    assert "VPN Support Agent" in index.text
    assert "/static/contract.js" in index.text
    assert "/static/app.js" in index.text

    contract = client.get("/static/contract.js")
    assert contract.status_code == 200
    assert "NexusContract" in contract.text

    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["model"] == "Scripted Gemini"
    assert health["demo_available"] is False
    assert health["max_correction_attempts"] == 2
    assert health["contract_version"] == "1.4"
