"""Durable execution, restart safety, and graph-level HITL tests (offline)."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from support_agent.db import init_database
from support_agent.graph import build_agent
from support_agent.platform.approvals import ApprovalManager
from support_agent.platform.checkpoint import (
    PostgresCheckpointSaver,
    SQLiteCheckpointSaver,
)
from support_agent.platform.idempotency import DurableOperationLedger, operation_key
from support_agent.platform.services import build_platform_services
from support_agent.platform.sessions import DurableSessionStore
from support_agent.tools import create_support_ticket
from support_agent.web import AgentRuntime, create_app
from tests.conftest import (
    TEST_ADMIN_ACCESS,
    ScriptedChatLLM,
    ScriptedStructuredLLM,
    evaluation_response,
    plan_response,
    tool_call,
)

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")


def _ticket_count(db_path: Path) -> int:
    conn = sqlite3.connect(str(db_path))
    try:
        return int(conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
    finally:
        conn.close()


def test_sqlite_checkpoint_survives_reopen_and_resumes_interrupt(tmp_path: Path) -> None:
    from typing import TypedDict

    class State(TypedDict, total=False):
        value: str
        answer: str

    path = tmp_path / "checkpoints.db"

    def step(state: State) -> dict:
        return {"value": state.get("value", "") + "-a"}

    def ask(state: State) -> dict:
        from langgraph.types import interrupt

        answer = interrupt({"question": "approve", "value": state.get("value")})
        return {"answer": answer}

    builder = StateGraph(State)
    builder.add_node("step", step)
    builder.add_node("ask", ask)
    builder.add_edge(START, "step")
    builder.add_edge("step", "ask")
    builder.add_edge("ask", END)
    graph = builder.compile(checkpointer=SQLiteCheckpointSaver(path))
    config = {"configurable": {"thread_id": "durable-thread"}}
    for _ in graph.stream({"value": "v"}, config, stream_mode=["updates"]):
        pass
    assert graph.get_state(config).next == ("ask",)

    reopened = SQLiteCheckpointSaver(path)
    graph2 = builder.compile(checkpointer=reopened)
    for _ in graph2.stream(Command(resume="yes"), config, stream_mode=["updates"]):
        pass
    state = graph2.get_state(config)
    assert state.values["value"] == "v-a"
    assert state.values["answer"] == "yes"
    assert reopened.get_tuple(config) is not None


def test_postgres_checkpointer_initializes_shared_lock(monkeypatch) -> None:
    """Regression: PostgresCheckpointSaver skipped the lock initialization.

    ``PostgresCheckpointSaver.__init__`` deliberately does not call
    ``SQLiteCheckpointSaver.__init__`` (which expects a file path), but the
    shared query logic still uses the re-entrant lock created there. Without
    it, the first ``get_tuple`` of every chat turn raised AttributeError.
    """

    from support_agent.platform import checkpoint as checkpoint_module

    if checkpoint_module.psycopg is None:  # pragma: no cover - dependency guard
        pytest.skip("psycopg is not installed")

    class _FakeCursor:
        def fetchone(self):
            return None

        def fetchall(self):
            return []

    class _FakeConnection:
        def execute(self, *args, **kwargs):
            return _FakeCursor()

    @contextmanager
    def fake_connect(self):
        yield _FakeConnection()

    monkeypatch.setattr(
        checkpoint_module.PostgresCheckpointSaver, "_connect", fake_connect
    )
    saver = PostgresCheckpointSaver("postgresql://unused/db")
    assert saver._lock is not None
    # The exact call the graph makes before its first node runs.
    assert saver.get_tuple({"configurable": {"thread_id": "missing"}}) is None


@pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"
)
def test_postgres_checkpoint_roundtrip_survives_reopen() -> None:
    from typing import TypedDict

    import psycopg

    class State(TypedDict, total=False):
        value: str

    def step(state: State) -> dict:
        return {"value": state.get("value", "") + "-done"}

    schema = f"checkpoint_test_{uuid.uuid4().hex[:10]}"
    saver = PostgresCheckpointSaver(TEST_DATABASE_URL, schema=schema)
    try:
        builder = StateGraph(State)
        builder.add_node("step", step)
        builder.add_edge(START, "step")
        builder.add_edge("step", END)
        graph = builder.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": "pg-thread"}}
        graph.invoke({"value": "v"}, config)
        assert graph.get_state(config).values["value"] == "v-done"

        reopened = PostgresCheckpointSaver(TEST_DATABASE_URL, schema=schema)
        assert reopened.get_tuple(config) is not None
        assert reopened.get_tuple(
            {"configurable": {"thread_id": "pg-thread"}}
        ).checkpoint["channel_values"]["value"] == "v-done"
    finally:
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


def test_durable_session_survives_store_reopen(tmp_path: Path) -> None:
    db = tmp_path / "sessions.db"
    store = DurableSessionStore(db)
    session = store.get_or_create("s1", access_fingerprint="fp")
    session.state = {"messages": ["hello"], "pending_consent_action": "check_vpn_user"}
    session.history = [{"id": "t1", "user": "hello"}]
    store.save(session)

    reopened = DurableSessionStore(db)
    loaded = reopened.get("s1")
    assert loaded is not None
    assert loaded.state["pending_consent_action"] == "check_vpn_user"
    assert loaded.history[0]["user"] == "hello"
    assert reopened.delete("s1") is True
    assert reopened.get("s1") is None


def test_operation_ledger_is_atomic_and_restart_safe(tmp_path: Path) -> None:
    path = tmp_path / "operations.db"
    ledger = DurableOperationLedger(path)
    key = operation_key(
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )
    first, claimed = ledger.begin(
        key=key,
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )
    assert claimed is True
    assert first.status == "in_progress"

    reopened = DurableOperationLedger(path)
    second, claimed_again = reopened.begin(
        key=key,
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )
    assert claimed_again is False
    assert second.status == "in_progress"

    reopened.complete(key, result="ticket T-123")
    third, claimed_third = DurableOperationLedger(path).begin(
        key=key,
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )
    assert claimed_third is False
    assert third.status == "completed"
    assert third.result == "ticket T-123"


def test_operation_ledger_uncertain_outcome_blocks_automatic_replay(
    tmp_path: Path,
) -> None:
    path = tmp_path / "operations.db"
    ledger = DurableOperationLedger(path)
    key = operation_key(
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )
    ledger.begin(
        key=key,
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )

    ledger.uncertain(key, error="timed out; external outcome unknown")

    record, claimed = DurableOperationLedger(path).begin(
        key=key,
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )
    assert claimed is False
    assert record.status == "uncertain"
    assert "unknown" in record.error
    assert record.result == ""


def test_recover_stale_marks_interrupted_operations_uncertain(tmp_path: Path) -> None:
    path = tmp_path / "operations.db"
    ledger = DurableOperationLedger(path)
    key = operation_key(
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )
    ledger.begin(
        key=key,
        session_id="s1",
        turn_id=1,
        tool="create_support_ticket",
        args={"employee_name": "Alice"},
    )

    assert ledger.recover_stale(older_than_seconds=1) == 0
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE platform_operations SET updated_at = ? WHERE operation_key = ?",
            (0.0, key),
        )

    recovered = DurableOperationLedger(path)
    assert recovered.recover_stale(older_than_seconds=1) == 1
    record = recovered.get(key)
    assert record is not None
    assert record.status == "uncertain"
    assert recovered.summary()["uncertain"] == 1


def test_graph_replays_completed_side_effect_after_restart(
    temp_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPPORT_DB_PATH", str(temp_db))
    init_database(temp_db)
    ledger = DurableOperationLedger(temp_db.with_name("operations.db"))

    def build(executor: ScriptedChatLLM, planner: ScriptedStructuredLLM, judge: ScriptedStructuredLLM):
        return build_agent(
            executor,
            planner,
            judge,
            [create_support_ticket],
            operation_ledger=ledger,
        )

    config = {
        "configurable": {"session_id": "restart-session", "thread_id": "restart-session"},
        "metadata": {"session_id": "restart-session"},
    }
    first = build(
        ScriptedChatLLM(
            [
                tool_call(
                    "create_support_ticket",
                    {
                        "employee_name": "Alice",
                        "issue_type": "VPN",
                        "description": "cannot connect",
                    },
                    "c1",
                ),
                "I created ticket T-1.",
            ]
        ),
        ScriptedStructuredLLM([plan_response()]),
        ScriptedStructuredLLM([evaluation_response(92)]),
    )
    first.invoke(
        {"messages": [("user", "Create a ticket for Alice for VPN access")]},
        config,
    )
    assert _ticket_count(temp_db) == 1

    # A new graph process starts with no in-memory state. The durable ledger
    # must replay the prior result and must not create a second ticket.
    second = build(
        ScriptedChatLLM(
            [
                tool_call(
                    "create_support_ticket",
                    {
                        "employee_name": "Alice",
                        "issue_type": "VPN",
                        "description": "cannot connect",
                    },
                    "c2",
                ),
                "Ticket already exists.",
            ]
        ),
        ScriptedStructuredLLM([plan_response()]),
        ScriptedStructuredLLM([evaluation_response(92)]),
    )
    result = second.invoke(
        {"messages": [("user", "Create a ticket for Alice for VPN access")]},
        config,
    )
    assert _ticket_count(temp_db) == 1
    records = [
        item
        for item in result.get("tool_results", [])
        if item.get("tool") == "create_support_ticket"
    ]
    assert records and records[-1]["skipped_duplicate"] is True
    assert "T-" in records[-1]["result"]


def test_graph_hitl_rejects_sensitive_tool_without_execution(
    temp_db: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SUPPORT_DB_PATH", str(temp_db))
    init_database(temp_db)
    checkpointer = SQLiteCheckpointSaver(tmp_path / "hitl-checkpoints.db")
    approvals = ApprovalManager(temp_db)
    graph = build_agent(
        ScriptedChatLLM(
            [
                tool_call(
                    "create_support_ticket",
                    {
                        "employee_name": "Alice",
                        "issue_type": "VPN",
                        "description": "cannot connect",
                    },
                    "c1",
                ),
                "I could not create the ticket.",
            ]
        ),
        ScriptedStructuredLLM([plan_response()]),
        ScriptedStructuredLLM([evaluation_response(20, passed=False)]),
        [create_support_ticket],
        checkpointer=checkpointer,
        hitl_enabled=True,
        hitl_tools=["create_support_ticket"],
        approval_manager=approvals,
    )
    config = {"configurable": {"thread_id": "reject-thread", "session_id": "reject-thread"}}
    for _ in graph.stream(
        {"messages": [("user", "Create a ticket for Alice for VPN access")]},
        config,
        stream_mode=["updates"],
    ):
        pass
    pending = approvals.list_for_session("reject-thread", status="pending")
    assert len(pending) == 1
    approvals.reject(pending[0].id, decided_by="admin", reason="not allowed")
    for _ in graph.stream(
        Command(resume={"decisions": [{"approval_id": pending[0].id, "decision": "reject"}]}),
        config,
        stream_mode=["updates"],
    ):
        pass
    assert _ticket_count(temp_db) == 0


def test_web_resume_completes_after_admin_approval(
    temp_db: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SUPPORT_DB_PATH", str(temp_db))
    init_database(temp_db)
    checkpointer = SQLiteCheckpointSaver(tmp_path / "web-checkpoints.db")
    sessions = DurableSessionStore(tmp_path / "web-sessions.db", checkpointer=checkpointer)
    approvals = ApprovalManager(temp_db)
    platform = build_platform_services(db_path=temp_db)
    platform.approvals = approvals
    graph = build_agent(
        ScriptedChatLLM(
            [
                tool_call(
                    "create_support_ticket",
                    {
                        "employee_name": "Alice",
                        "issue_type": "VPN",
                        "description": "cannot connect",
                    },
                    "c1",
                ),
                "Ticket created successfully.",
            ]
        ),
        ScriptedStructuredLLM([plan_response()]),
        ScriptedStructuredLLM([evaluation_response(92)]),
        [create_support_ticket],
        checkpointer=checkpointer,
        hitl_enabled=True,
        hitl_tools=["create_support_ticket"],
        approval_manager=approvals,
    )
    runtime = AgentRuntime(
        production_agent=graph,
        model_name="Offline",
        platform=platform,
        checkpointer=checkpointer,
        checkpointed=True,
    )
    client = TestClient(
        create_app(
            runtime,
            access_resolver=lambda request: TEST_ADMIN_ACCESS,
            session_store=sessions,
        )
    )
    session_id = client.post("/api/session", json={}).json()["session_id"]
    chat = client.post(
        "/api/chat",
        json={"session_id": session_id, "message": "Create a ticket for Alice"},
    )
    assert chat.status_code == 200
    assert "approval_required" in chat.text
    assert "idempotency_key" not in chat.text
    pending = approvals.list_for_session(session_id, status="pending")
    assert len(pending) == 1
    session_state = client.post(
        "/api/session", json={"session_id": session_id}
    ).json()
    assert session_state["is_admin"] is True
    assert session_state["pending_approval"]["approvals"][0]["tool"] == (
        "create_support_ticket"
    )
    assert session_state["pending_approval"]["approvals"][0]["args"] == {
        "employee_name": "Alice",
        "issue_type": "VPN",
        "description": "cannot connect",
    }
    assert "idempotency_key" not in json.dumps(session_state)

    resumed = client.post(
        "/api/chat/resume",
        json={
            "session_id": session_id,
            "approval_id": pending[0].id,
            "decision": "approve",
            "reason": "verified",
        },
    )
    assert resumed.status_code == 200
    assert "event: final" in resumed.text
    assert _ticket_count(temp_db) == 1
    stored = sessions.get(session_id)
    assert stored is not None and len(stored.history) == 1


def test_web_resume_rejects_foreign_session(
    temp_db: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SUPPORT_DB_PATH", str(temp_db))
    init_database(temp_db)
    approvals = ApprovalManager(temp_db)
    platform = build_platform_services(db_path=temp_db)
    platform.approvals = approvals
    approvals.request(
        tool="create_support_ticket",
        args={},
        requester="employee",
        reason="test",
        idempotency_key="graph:other-session:1:c1",
        tenant_id="demo",
    )
    pending = approvals.list_for_session("other-session", status="pending")[0]
    runtime = AgentRuntime(
        production_agent=object(),
        model_name="Offline",
        platform=platform,
    )
    client = TestClient(
        create_app(runtime, access_resolver=lambda request: TEST_ADMIN_ACCESS)
    )
    response = client.post(
        "/api/chat/resume",
        json={
            "session_id": "attacker-session",
            "approval_id": pending.id,
            "decision": "approve",
        },
    )
    assert response.status_code == 403
