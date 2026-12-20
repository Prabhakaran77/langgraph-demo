"""Execution-trace capture, privacy, scoping, and failure-isolation tests."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, List, Tuple

from fastapi.testclient import TestClient

from support_agent.graph import build_agent
from support_agent.rag.access import RetrievalAccess
from support_agent.studio.traces import TraceRecorder, TraceStore
from support_agent.web import AgentRuntime, create_app
from tests.conftest import (
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)

EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)
OTHER = RetrievalAccess(
    tenant_id="demo", principal_id="employee:bob", acl_tags=("employee",)
)

Event = Tuple[str, dict]


class _Graph:
    def invoke(self, *_args: Any, **_kwargs: Any) -> dict:
        return {"messages": []}


class ExplodingGraph:
    def stream(self, *args: Any, **kwargs: Any):
        raise RuntimeError("simulated graph failure")


def _recorder(
    store: TraceStore | None = None, fingerprint: str = "fp-1"
) -> TraceRecorder:
    return TraceRecorder(
        store if store is not None else TraceStore(),
        access_fingerprint=fingerprint,
        session_id="s-1",
        request_id="req-1",
        turn_id="turn-1",
        model="Offline",
    )


# ---------------------------------------------------------------------------
# Recorder internals
# ---------------------------------------------------------------------------


def test_callback_and_node_update_spans_are_aggregated() -> None:
    store = TraceStore()
    recorder = _recorder(store, "fp-1")

    handler = recorder.callback_handler
    assert handler.raise_error is False
    handler.on_chain_start(
        {"name": "planner"},
        {"messages": ["PROMPT-SENTINEL"]},
        run_id="node-1",
        metadata={"langgraph_node": "planner"},
    )
    handler.on_chain_end({"plan": "OUTPUT-SENTINEL"}, run_id="node-1")
    handler.on_llm_start(
        {"name": "ChatModel"},
        ["PROMPT-SENTINEL"],
        run_id="llm-1",
        invocation_params={"model": "local-model"},
    )
    handler.on_llm_end(
        SimpleNamespace(
            llm_output={
                "token_usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                }
            },
            generations=None,
        ),
        run_id="llm-1",
    )
    handler.on_tool_start(
        {"name": "search_vpn_knowledge_base"},
        "TOOL-ARG-SENTINEL",
        run_id="tool-1",
    )
    handler.on_tool_end("TOOL-OUTPUT-SENTINEL", run_id="tool-1")
    # Streamed node updates fall back to a span when no callback fired.
    recorder.record_node_update(
        "executor",
        {"messages": ["UPDATE-SENTINEL"], "internal": {"secret": "VALUE-SENTINEL"}},
    )
    recorder.record_node_update("__interrupt__", {"value": "IGNORED"})
    recorder.finish(
        "success",
        assistant={
            "verification": "verified",
            "execution_status": "completed",
            "score": 95,
            "best_score": 95,
            "threshold": 80,
            "correction_attempts": 1,
            "citations": [{"chunk_id": "c1"}],
        },
    )

    detail = store.get_for_access(recorder.trace_id, "fp-1")
    assert detail is not None
    assert detail["status"] == "success"
    assert detail["verification"] == "verified"
    assert detail["execution_status"] == "completed"
    assert detail["score"] == 95
    assert detail["threshold"] == 80
    assert detail["correction_attempts"] == 1
    assert detail["citations"] == 1
    assert detail["node_count"] == 2  # planner callback + executor update
    assert detail["llm_calls"] == 1
    assert detail["tool_calls"] == 1
    assert detail["token_totals"] == {
        "input_tokens": 10,
        "output_tokens": 5,
        "total_tokens": 15,
    }
    assert all(span["status"] != "running" for span in detail["spans"])
    assert all(span["ended_at"] for span in detail["spans"])
    llm_span = next(span for span in detail["spans"] if span["kind"] == "llm")
    assert llm_span["attributes"]["model"] == "local-model"
    assert llm_span["attributes"]["prompt_count"] == 1
    assert llm_span["attributes"]["prompt_chars"] == len("PROMPT-SENTINEL")

    serialized = json.dumps(detail)
    assert detail["debug"]["llm"]["calls"][0]["messages"][0]["content"] == (
        "PROMPT-SENTINEL"
    )
    for sentinel in (
        "OUTPUT-SENTINEL",
        "TOOL-ARG-SENTINEL",
        "TOOL-OUTPUT-SENTINEL",
        "UPDATE-SENTINEL",
        "VALUE-SENTINEL",
    ):
        assert sentinel not in serialized


def test_canonical_tool_records_replace_callback_fallback() -> None:
    recorder = _recorder()

    recorder.on_tool_start("run-1", "search_vpn_knowledge_base")
    recorder.on_tool_end("run-1")
    recorder.record_node_update(
        "tools",
        {
            "tool_results": [
                {"tool": "create_support_ticket", "success": True, "duration_ms": 12.5},
                {
                    "tool": "provision_vpn_user",
                    "success": False,
                    "blocked": True,
                    "error_category": "approval_required",
                    "duration_ms": 3.0,
                },
            ]
        },
    )
    recorder.finish("success")

    detail = recorder._store.get_for_access(recorder.trace_id, "fp-1")
    assert detail is not None
    tool_spans = [span for span in detail["spans"] if span["kind"] == "tool"]
    assert [span["name"] for span in tool_spans] == [
        "create_support_ticket",
        "provision_vpn_user",
    ]
    assert all(span["source"] == "node_update" for span in tool_spans)
    assert tool_spans[0]["status"] == "success"
    assert tool_spans[0]["attributes"]["success"] is True
    assert tool_spans[1]["status"] == "blocked"
    assert tool_spans[1]["attributes"]["blocked"] is True
    assert tool_spans[1]["attributes"]["error_category"] == "approval_required"
    assert detail["tool_calls"] == 2


def test_trace_store_scopes_records_by_access_fingerprint() -> None:
    store = TraceStore()
    first = _recorder(store, "fp-1")
    first.finish("success")
    second = _recorder(store, "fp-2")
    second.finish("error", error_type="RuntimeError")

    own = store.list_for_access("fp-1")
    assert [item["trace_id"] for item in own] == [first.trace_id]
    assert own[0]["status"] == "success"
    assert store.get_for_access(first.trace_id, "fp-1") is not None
    assert store.get_for_access(first.trace_id, "fp-2") is None
    assert store.get_for_access(second.trace_id, "fp-1") is None
    assert store.count_for_access("fp-1") == 1
    assert store.count_for_access("fp-2") == 1
    assert store.count_for_access("") == 0
    assert store.list_for_access("") == []
    stats = store.stats()
    assert stats["stored"] == 2
    assert stats["process_local"] is True


def test_trace_store_is_bounded_and_evicts_oldest() -> None:
    store = TraceStore(max_traces=2)

    recorders = [_recorder(store, "fp-1") for _ in range(3)]
    for recorder in recorders:
        recorder.finish("success")

    assert store.stats()["stored"] == 2
    assert store.get_for_access(recorders[0].trace_id, "fp-1") is None
    assert store.get_for_access(recorders[1].trace_id, "fp-1") is not None
    assert store.get_for_access(recorders[2].trace_id, "fp-1") is not None


def test_finish_is_idempotent_and_closes_running_spans() -> None:
    recorder = _recorder()

    recorder.on_node_start("executor", "run-1")
    recorder.finish("cancelled")
    cancelled = recorder._store.get_for_access(recorder.trace_id, "fp-1")
    assert cancelled is not None
    assert cancelled["status"] == "cancelled"
    assert cancelled["spans"][0]["status"] == "cancelled"
    assert cancelled["spans"][0]["ended_at"]

    recorder.finish("error", error_type="ValueError")
    still_cancelled = recorder._store.get_for_access(recorder.trace_id, "fp-1")
    assert still_cancelled is not None
    assert still_cancelled["status"] == "cancelled"
    assert still_cancelled["error_type"] is None


def test_awaiting_approval_and_busy_statuses_are_recorded() -> None:
    approval = _recorder()
    approval.finish("awaiting_approval", approval_required=True)
    snapshot = approval._store.get_for_access(approval.trace_id, "fp-1")
    assert snapshot is not None
    assert snapshot["status"] == "awaiting_approval"
    assert snapshot["approval_required"] is True

    busy = _recorder()
    busy.finish("busy", error_type="session_busy")
    busy_snapshot = busy._store.get_for_access(busy.trace_id, "fp-1")
    assert busy_snapshot is not None
    assert busy_snapshot["status"] == "busy"
    assert busy_snapshot["error_type"] == "session_busy"
    assert busy_snapshot["finished_at"]


def test_callback_handler_ignores_malformed_events() -> None:
    recorder = _recorder()
    handler = recorder.callback_handler

    # None of these may raise, and none may leak exception text.
    handler.on_chain_start(None, None, run_id=None)
    handler.on_chain_end(None, run_id=None)
    handler.on_chain_error(ValueError("SECRET-ERROR"), run_id="missing")
    handler.on_llm_start(None, [], run_id=None)
    handler.on_llm_end(None, run_id=None)
    handler.on_llm_error(RuntimeError("SECRET-ERROR"), run_id="missing")
    handler.on_tool_start(None, None, run_id=None)
    handler.on_tool_end(None, run_id=None)
    handler.on_tool_error(ValueError("SECRET-ERROR"), run_id="missing")
    handler.on_chat_model_start(None, [], run_id=None)

    recorder.finish("error", error_type="RuntimeError")
    detail = recorder._store.get_for_access(recorder.trace_id, "fp-1")
    assert detail is not None
    assert "SECRET-ERROR" not in json.dumps(detail)


# ---------------------------------------------------------------------------
# Chat integration over HTTP
# ---------------------------------------------------------------------------


def _parse_sse(body: str) -> List[Event]:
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


def _chat(client: TestClient, session_id: str, message: str) -> List[Event]:
    with client.stream(
        "POST",
        "/api/chat",
        json={"session_id": session_id, "message": message},
    ) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    return _parse_sse(body)


def _verified_graph(support_tools: Any, *, query: str = "install VPN") -> Any:
    planner = ScriptedStructuredLLM([plan_response(requires_tools=True)])
    executor = ScriptedChatLLM(
        [
            tool_call("search_vpn_knowledge_base", {"query": query}, "call_1"),
            "Install the Acme VPN client and approve the MFA prompt.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(95)])
    return build_agent(executor, planner, judge, support_tools)


def _client(graph: Any, access: Any = EMPLOYEE) -> TestClient:
    runtime = AgentRuntime(production_agent=graph, model_name="Scripted Gemini")
    return TestClient(
        create_app(runtime, access_resolver=lambda request: access)
    )


def test_chat_turn_is_captured_as_an_access_scoped_trace(
    temp_db, support_tools
) -> None:
    current = {"access": EMPLOYEE}
    runtime = AgentRuntime(
        production_agent=_verified_graph(support_tools),
        model_name="Scripted Gemini",
    )
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: current["access"])
    )
    session_id = client.post("/api/session", json={}).json()["session_id"]

    events = _chat(client, session_id, "How do I install the VPN?")
    assert events[-1][0] == "final"

    listing = client.get("/api/studio/traces")
    assert listing.status_code == 200
    body = listing.json()
    assert body["available"] is True
    assert body["scope"] == "access_fingerprint"
    assert body["process_local"] is True
    assert body["count"] == 1
    summary = body["traces"][0]
    assert summary["session_id"] == session_id
    assert summary["surface"] == "chat"
    assert summary["request_id"]
    assert summary["turn_id"]
    assert summary["status"] == "success"
    assert summary["verification"] == "verified"
    assert summary["score"] == 95
    assert summary["node_count"] >= 1
    assert summary["span_count"] >= 1
    assert summary["duration_ms"] is not None
    assert summary["finished_at"]

    detail = client.get(f"/api/studio/traces/{summary['trace_id']}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["trace"]["trace_id"] == summary["trace_id"]
    assert detail_body["trace"]["spans"]
    for span in detail_body["trace"]["spans"]:
        assert span["kind"] in {"node", "llm", "tool"}
        assert span["started_at"]
        assert span["ended_at"]
        assert span["duration_ms"] >= 0
        assert isinstance(span["attributes"], dict)

    current["access"] = OTHER
    assert client.get("/api/studio/traces").json()["count"] == 0
    assert (
        client.get(f"/api/studio/traces/{summary['trace_id']}").status_code == 404
    )


def test_trace_captures_redacted_debug_data(
    temp_db, support_tools, monkeypatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "env-secret-value-1234567890")
    query_sentinel = "QUERY-SENTINEL-9f3a"
    answer_sentinel = "ANSWER-SENTINEL-9f3a"
    user_sentinel = "USER-MESSAGE-SENTINEL-9f3a"
    planner = ScriptedStructuredLLM([plan_response(requires_tools=True)])
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": query_sentinel},
                "call_1",
            ),
            answer_sentinel,
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(90)])
    client = _client(build_agent(executor, planner, judge, support_tools))
    session_id = client.post("/api/session", json={}).json()["session_id"]

    _chat(
        client,
        session_id,
        f"{user_sentinel} sk-live-SECRETKEY1234567890 env-secret-value-1234567890",
    )

    traces = client.get("/api/studio/traces").json()["traces"]
    detail = client.get(f"/api/studio/traces/{traces[0]['trace_id']}").json()
    debug = detail["trace"]["debug"]
    serialized = json.dumps(detail)

    assert user_sentinel in debug["query"]["original"]
    assert query_sentinel in debug["query"]["retrieval_queries"]
    assert debug["retrieval"]["runs"]
    assert debug["context"]["runs"]
    assert answer_sentinel in serialized
    assert debug["attempts"]
    assert answer_sentinel in debug["attempts"][0]["response_evaluated"]

    assert "sk-live-SECRETKEY1234567890" not in serialized
    assert "env-secret-value-1234567890" not in serialized
    assert "[redacted]" in serialized


def test_trace_captures_rejected_and_corrected_attempts(
    temp_db, support_tools
) -> None:
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(["FIRST-DRAFT", "SECOND-DRAFT"])
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(
                40,
                passed=False,
                issues=["Not grounded"],
                feedback="Add support evidence.",
                failed_criteria=[
                    {"criterion": "RAG grounding", "reason": "No evidence"}
                ],
            ),
            evaluation_response(95, passed=True),
        ]
    )
    client = _client(build_agent(executor, planner, judge, support_tools))
    session_id = client.post("/api/session", json={}).json()["session_id"]

    _chat(client, session_id, "How do I install the VPN client?")

    traces = client.get("/api/studio/traces").json()["traces"]
    detail = client.get(f"/api/studio/traces/{traces[0]['trace_id']}").json()
    debug = detail["trace"]["debug"]
    assert len(debug["attempts"]) == 2
    first, second = debug["attempts"]
    assert first["status"] == "rejected"
    assert first["response_evaluated"] == "FIRST-DRAFT"
    assert first["evaluation"]["issues"] == ["Not grounded"]
    assert first["retry_triggered"] is True
    assert debug["corrections"]
    assert debug["corrections"][0]["previous_response"] == "FIRST-DRAFT"
    assert debug["corrections"][0]["feedback"]
    assert second["status"] == "accepted"
    assert second["response_evaluated"] == "SECOND-DRAFT"


def test_failed_turn_records_an_error_trace(temp_db) -> None:
    client = _client(ExplodingGraph())
    session_id = client.post("/api/session", json={}).json()["session_id"]

    events = _chat(client, session_id, "My VPN is broken.")
    assert events[-1][0] == "error"

    traces = client.get("/api/studio/traces").json()["traces"]
    assert len(traces) == 1
    assert traces[0]["status"] == "error"
    assert traces[0]["error_type"] == "RuntimeError"
    assert "simulated graph failure" not in json.dumps(traces)

    # A failed execution stays inspectable: the trace records an explicit
    # error stage tagged with the category and the message trace ID.
    detail = client.get(f"/api/studio/traces/{traces[0]['trace_id']}").json()
    stages = detail["trace"]["stages"]
    error_stages = [stage for stage in stages if stage["stage"] == "error"]
    assert error_stages
    assert error_stages[0]["status"] == "failed"
    assert error_stages[0]["errors"] == ["internal_error: RuntimeError"]
    assert error_stages[0]["metadata"]["error_category"] == "internal_error"
    assert error_stages[0]["metadata"]["trace_id"] == traces[0]["trace_id"]
    assert "simulated graph failure" not in json.dumps(detail)


def test_busy_session_records_a_busy_trace(temp_db) -> None:
    client = _client(_Graph())
    session_id = client.post("/api/session", json={}).json()["session_id"]

    stored = client.app.state.store.get(session_id)
    assert stored is not None
    stored.lock.acquire()
    try:
        events = _chat(client, session_id, "Hello?")
    finally:
        stored.lock.release()
    assert events[0][0] == "error"

    traces = client.get("/api/studio/traces").json()["traces"]
    assert len(traces) == 1
    assert traces[0]["status"] == "busy"
    assert traces[0]["error_type"] == "session_busy"


def test_trace_failure_never_breaks_chat(temp_db, support_tools, monkeypatch) -> None:
    client = _client(_verified_graph(support_tools))

    def explode(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("trace backend down")

    monkeypatch.setattr(client.app.state.studio, "begin_chat_trace", explode)
    session_id = client.post("/api/session", json={}).json()["session_id"]

    events = _chat(client, session_id, "How do I install the VPN?")
    assert events[-1][0] == "final"
    assert client.get("/api/studio/traces").json()["count"] == 0


def test_node_updates_record_state_changes_routing_and_retrieval_facts() -> None:
    recorder = _recorder()

    recorder.record_node_update(
        "planner", {"plan": {"goal": "x"}, "messages": ["SECRET"]}
    )
    recorder.record_node_update(
        "executor", {"messages": ["SECRET"], "draft_response": "SECRET"}
    )
    recorder.record_node_update(
        "tools",
        {
            "tool_results": [
                {
                    "tool": "search_vpn_knowledge_base",
                    "args": {"query": "SECRET QUERY", "k": 4},
                    "result": "SECRET TOOL OUTPUT",
                    "success": True,
                    "duration_ms": 8.0,
                    "retrieval": {
                        "backend": "faiss",
                        "k": 4,
                        "hit_count": 2,
                        "zero_hit": False,
                        "top_score": 0.87,
                        "authorized_hit_count": 2,
                        "candidate_count": 5,
                        "denied_count": 1,
                        "policy_version": "1.0",
                    },
                    "authorization": {
                        "policy_version": "1.0",
                        "authorized_hit_count": 2,
                        "denied_count": 1,
                    },
                    "citations": [
                        {
                            "document_id": "doc-1",
                            "title": "VPN guide",
                            "page": 3,
                            "section": "Install",
                            "chunk_id": "chk-1",
                            "score": 0.87,
                            "snippet": "SECRET CHUNK TEXT",
                        }
                    ],
                }
            ],
            "messages": ["SECRET"],
        },
    )
    recorder.finish("success")

    detail = recorder._store.get_for_access(recorder.trace_id, "fp-1")
    assert detail is not None
    node_spans = {
        span["name"]: span for span in detail["spans"] if span["kind"] == "node"
    }
    assert node_spans["planner"]["attributes"]["route_from"] == "start"
    assert node_spans["executor"]["attributes"]["route_from"] == "planner"
    assert node_spans["tools"]["attributes"]["route_from"] == "executor"

    planner_changes = node_spans["planner"]["attributes"]["state_changes"]
    assert planner_changes["plan"]["change"] == "added"
    assert planner_changes["plan"]["kind"] == "dict"
    assert planner_changes["messages"]["kind"] == "list"
    executor_changes = node_spans["executor"]["attributes"]["state_changes"]
    assert executor_changes["messages"]["change"] == "updated"
    assert executor_changes["draft_response"]["change"] == "added"

    tool_span = next(span for span in detail["spans"] if span["kind"] == "tool")
    attributes = tool_span["attributes"]
    assert attributes["backend"] == "faiss"
    assert attributes["hit_count"] == 2
    assert attributes["top_score"] == 0.87
    assert attributes["candidate_count"] == 5
    assert attributes["denied_count"] == 1
    assert attributes["authorized_hit_count"] == 2
    assert attributes["citation_count"] == 1
    assert attributes["citations"][0]["document_id"] == "doc-1"
    assert attributes["arg_keys"] == ["k", "query"]
    assert attributes["result_chars"] == len("SECRET TOOL OUTPUT")

    debug = detail["debug"]
    assert debug["retrieval"]["runs"][0]["query"] == "SECRET QUERY"
    assert "SECRET TOOL OUTPUT" in debug["context"]["runs"][0]["combined"]
    assert debug["retrieval"]["runs"][0]["citations"][0]["document_id"] == "doc-1"
    serialized = json.dumps(detail)
    assert '"SECRET"' not in serialized
