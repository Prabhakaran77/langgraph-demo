"""Shared test fixtures: temporary SQLite DB, tools and scripted LLMs."""

from __future__ import annotations

import sqlite3
from typing import Any, Optional, Sequence

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel

from support_agent.db import ensure_base_schema, get_db_path
from support_agent.improvement import ensure_improvement_schema
from support_agent.rag.access import (
    RETRIEVAL_POLICY_VERSION,
    AccessContextError,
    RetrievalAccess,
    optional_access,
    with_access,
)
from support_agent.state import carry_state
from support_agent.tools import (
    check_vpn_user,
    create_support_ticket,
    provision_vpn_user,
    update_ticket,
)
from support_agent.tracing import run_config

TEST_ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:employee",
    acl_tags=("employee",),
)

TEST_ADMIN_ACCESS = RetrievalAccess(
    tenant_id="demo",
    principal_id="test:admin",
    acl_tags=("admin", "employee"),
)


@pytest.fixture(autouse=True)
def _isolate_live_database_env(monkeypatch):
    """Keep offline tests deterministic even when a local .env has DATABASE_URL."""

    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.fixture()
def access_context() -> RetrievalAccess:
    return TEST_ACCESS


@pytest.fixture()
def admin_access_context() -> RetrievalAccess:
    return TEST_ADMIN_ACCESS


@tool("search_vpn_knowledge_base", response_format="content_and_artifact")
def search_vpn_knowledge_base(query: str, config: RunnableConfig) -> tuple[str, dict]:
    """Search the demo VPN knowledge base."""

    access = optional_access(config)
    if access is None:
        raise AccessContextError(
            "Authenticated retrieval access is required."
        )
    content = (
        "VPN installation: download the Acme VPN client, sign in with your "
        "Acme account, and approve the MFA prompt. Restart the client after "
        f"installation. Query: {query}"
    )
    citations = [
        {
            "chunk_id": "chk_demo_vpn_install",
            "document_id": "doc_demo_vpn_guide",
            "title": "Demo VPN Guide",
            "version": "1.0",
            "section": "Installing",
            "snippet": "download the Acme VPN client",
            "score": 0.9,
        }
    ]
    retrieval = {
        "backend": "demo",
        "k": 1,
        "latency_ms": 0.0,
        "hit_count": 1,
        "zero_hit": False,
        "top_score": 0.9,
        "policy_version": RETRIEVAL_POLICY_VERSION,
        "authorized_hit_count": 1,
        "candidate_count": 1,
        "denied_count": 0,
        "fallback_used": False,
        "primary_error_category": "",
    }
    artifact = {
        "query": query,
        "citations": citations,
        "retrieval": retrieval,
        "authorization": {
            "policy_version": RETRIEVAL_POLICY_VERSION,
            "access_fingerprint": access.fingerprint(),
            "authorized_hit_count": 1,
            "denied_count": 0,
        },
    }
    return content, artifact


class ScriptedStructuredLLM:
    """Returns queued Pydantic objects for planner or judge calls."""

    def __init__(self, responses: Sequence[Any]):
        self.responses = list(responses)
        self.calls = 0
        self.schema = None

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    def invoke(self, messages, **kwargs):
        self.calls += 1
        if not self.responses:
            raise AssertionError("No scripted structured response left")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, BaseModel):
            return item
        if isinstance(item, dict):
            return self.schema(**item)
        if isinstance(item, str):
            return self.schema.model_validate_json(item)
        raise TypeError(f"Unsupported scripted response: {item!r}")


class ScriptedChatLLM:
    """Returns queued AI messages for executor calls."""

    def __init__(self, responses: Sequence[Any]):
        self.responses = list(responses)
        self.calls = 0
        self.tools = None

    def bind_tools(self, tools, **kwargs):
        self.tools = tools
        return self

    def invoke(self, messages, **kwargs):
        self.calls += 1
        if not self.responses:
            raise AssertionError("No scripted executor response left")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, AIMessage):
            return item
        if isinstance(item, dict):
            return AIMessage(**item)
        if isinstance(item, str):
            return AIMessage(content=item)
        raise TypeError(f"Unsupported scripted response: {item!r}")


def tool_call(name: str, args: dict, call_id: str = "call_1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": args,
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def plan_response(
    goal: str = "Resolve the VPN issue",
    tasks: Optional[Sequence[dict]] = None,
    requires_tools: bool = True,
) -> dict:
    return {
        "goal": goal,
        "tasks": list(
            tasks
            or [
                {
                    "step": 1,
                    "description": "Resolve the employee's VPN request.",
                    "tool_hint": None,
                }
            ]
        ),
        "requires_tools": requires_tools,
        "notes": "",
    }


def evaluation_response(
    score: int,
    passed: Optional[bool] = None,
    *,
    issues: Optional[Sequence[str]] = None,
    suggestions: Optional[Sequence[str]] = None,
    needs_replan: bool = False,
    reason: str = "Scripted evaluation.",
    feedback: Optional[str] = None,
    failed_criteria: Optional[Sequence[dict]] = None,
    strengths: Optional[Sequence[str]] = None,
    suggested_correction: str = "",
    scoring_uncertainty: str = "",
) -> dict:
    return {
        "score": score,
        "passed": score >= 80 if passed is None else passed,
        "issues": list(issues or []),
        "evaluation_reason": reason,
        "correction_suggestions": list(suggestions or []),
        "feedback": reason if feedback is None else feedback,
        "failed_criteria": list(failed_criteria or []),
        "strengths": list(strengths or []),
        "suggested_correction": suggested_correction,
        "scoring_uncertainty": scoring_uncertainty,
        "factual_correctness": score,
        "relevance": score,
        "rag_grounding": score,
        "tool_selection": score,
        "instruction_compliance": score,
        "response_completeness": score,
        "needs_replan": needs_replan,
    }


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    path = tmp_path / "support_test.db"
    monkeypatch.setenv("SUPPORT_DB_PATH", str(path))
    conn = sqlite3.connect(path)
    try:
        ensure_base_schema(conn)
        ensure_improvement_schema(conn)
        conn.executemany(
            "INSERT OR IGNORE INTO vpn_user_access (employee_name, status) VALUES (?, ?)",
            [("Alice Johnson", "active"), ("Bob Smith", "inactive")],
        )
        conn.commit()
    finally:
        conn.close()
    assert get_db_path() == path
    return path


@pytest.fixture()
def support_tools():
    return [
        search_vpn_knowledge_base,
        create_support_ticket,
        check_vpn_user,
        update_ticket,
        provision_vpn_user,
    ]


def run_turn(graph, state: dict, text: str, *, access: RetrievalAccess | None = None):
    """Invoke one user turn and return result plus carried state."""

    state = dict(state or {})
    state["messages"] = list(state.get("messages") or []) + [HumanMessage(content=text)]
    config = run_config(run_name="test-agent")
    if access is not None:
        config = with_access(config, access)
    result = graph.invoke(state, config=config)
    return result, carry_state(result)
