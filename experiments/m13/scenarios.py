"""Seven deterministic end-to-end demo scenarios for M13.

The scenarios drive the real FastAPI/SSE adapter and the real compiled
planner/executor/evaluator/correction graph. Only the LLM responses are
scripted; retrieval, consent rules, tools, SQLite, public payload projection,
and the evaluator path are the production implementations.

No network call, live provider, or external database is used.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, List, Sequence, Tuple

from fastapi.testclient import TestClient

from support_agent.db import ensure_base_schema, init_database
from support_agent.graph import build_agent
from support_agent.rag.tool import build_kb_tool
from support_agent.tools import DEFAULT_SUPPORT_TOOLS
from support_agent.web import AgentRuntime, create_app

from .retrieval import ACCESS, build_scenario_retriever

SEED_USERS = (("Alice Johnson", "active"), ("Bob Smith", "inactive"))
MANAGED_USERS = {"Alice Johnson", "Bob Smith"}


# ---------------------------------------------------------------------------
# Scripted LLM doubles (kept in the experiment package so the harness has no
# dependency on the test suite)
# ---------------------------------------------------------------------------


class ScriptedStructuredLLM:
    """Return queued objects for planner or judge structured calls."""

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
        if isinstance(item, dict):
            return self.schema(**item)
        return item


class ScriptedChatLLM:
    """Return queued AI messages for executor calls."""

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
        from langchain_core.messages import AIMessage

        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, AIMessage):
            return item
        if isinstance(item, dict):
            return AIMessage(**item)
        return AIMessage(content=str(item))


def tool_call(name: str, args: dict, call_id: str = "call_1"):
    from langchain_core.messages import AIMessage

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
    *,
    tasks: Sequence[dict] | None = None,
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
    *,
    passed: bool | None = None,
    issues: Sequence[str] | None = None,
    reason: str = "Scripted evaluation.",
) -> dict:
    return {
        "score": score,
        "passed": score >= 80 if passed is None else passed,
        "issues": list(issues or []),
        "evaluation_reason": reason,
        "correction_suggestions": [],
        "feedback": reason,
        "failed_criteria": [],
        "strengths": [],
        "suggested_correction": "",
        "scoring_uncertainty": "",
        "factual_correctness": score,
        "relevance": score,
        "rag_grounding": score,
        "tool_selection": score,
        "instruction_compliance": score,
        "response_completeness": score,
        "needs_replan": False,
    }


# ---------------------------------------------------------------------------
# Runtime helpers
# ---------------------------------------------------------------------------


def parse_sse(body: str) -> List[Tuple[str, dict]]:
    events: List[Tuple[str, dict]] = []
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


def chat(client: TestClient, session_id: str, message: str) -> List[Tuple[str, dict]]:
    with client.stream(
        "POST",
        "/api/chat",
        json={"session_id": session_id, "message": message},
    ) as response:
        if response.status_code != 200:
            raise AssertionError(
                f"chat returned HTTP {response.status_code}: {response.text[:200]}"
            )
        if not response.headers["content-type"].startswith("text/event-stream"):
            raise AssertionError("chat response was not an SSE stream")
        body = "".join(response.iter_text())
    return parse_sse(body)


def new_session(client: TestClient, *, demo_mode: bool = False) -> dict:
    response = client.post("/api/session", json={"demo_mode": demo_mode})
    if response.status_code != 200:
        raise AssertionError(
            f"session returned HTTP {response.status_code}: {response.text[:200]}"
        )
    return response.json()


def final_assistant(events: Sequence[Tuple[str, dict]]) -> dict:
    for name, data in reversed(events):
        if name == "final" and isinstance(data.get("assistant"), dict):
            return data["assistant"]
    raise AssertionError("stream ended without a final assistant payload")


def _event_data(events: Sequence[Tuple[str, dict]], name: str) -> List[dict]:
    return [data for event, data in events if event == name]


def _tool_records(assistant: dict) -> List[dict]:
    tools = assistant.get("tools")
    if not isinstance(tools, list):
        return []
    return [tool for tool in tools if isinstance(tool, dict)]


def _turn_summary(events: Sequence[Tuple[str, dict]], duration_ms: float) -> dict:
    assistant = final_assistant(events)
    tools = _tool_records(assistant)
    evaluations = assistant.get("evaluations") or []
    corrections = assistant.get("corrections") or []
    return {
        "events": [name for name, _ in events],
        "duration_ms": round(duration_ms, 2),
        "verification": assistant.get("verification"),
        "execution_status": assistant.get("execution_status"),
        "score": assistant.get("score"),
        "content": str(assistant.get("content") or "")[:500],
        "evaluations": len(evaluations),
        "corrections": len(corrections),
        "correction_attempts": assistant.get("correction_attempts", 0),
        "citations": len(assistant.get("citations") or []),
        "tools": [
            {
                "tool": tool.get("tool"),
                "success": bool(tool.get("success")),
                "blocked": bool(tool.get("blocked")),
                "duplicate": bool(tool.get("duplicate")),
                "result_kind": tool.get("result_kind"),
                "citations": len(tool.get("citations") or []),
                "citation_documents": [
                    citation.get("document_id")
                    for citation in tool.get("citations") or []
                    if isinstance(citation, dict)
                ],
            }
            for tool in tools
        ],
    }


def _database_state(path: Path) -> dict:
    conn = sqlite3.connect(path)
    try:
        tickets = [
            dict(zip(("ticket_id", "employee_name", "status"), row))
            for row in conn.execute(
                "SELECT ticket_id, employee_name, status FROM tickets"
            ).fetchall()
        ]
        users = {
            row[0]: row[1]
            for row in conn.execute(
                "SELECT employee_name, status FROM vpn_user_access"
            ).fetchall()
        }
    finally:
        conn.close()
    return {"tickets": tickets, "users": users}


def _reset_database(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        ensure_base_schema(conn)
        conn.execute("DELETE FROM tickets")
        conn.execute(
            "DELETE FROM vpn_user_access WHERE employee_name NOT IN (?, ?)",
            tuple(MANAGED_USERS),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO vpn_user_access (employee_name, status) "
            "VALUES (?, ?)",
            SEED_USERS,
        )
        conn.execute(
            "UPDATE vpn_user_access SET status = 'active' "
            "WHERE employee_name = 'Alice Johnson'"
        )
        conn.execute(
            "UPDATE vpn_user_access SET status = 'inactive' "
            "WHERE employee_name = 'Bob Smith'"
        )
        conn.commit()
    finally:
        conn.close()


@contextmanager
def scenario_database() -> Iterator[Path]:
    previous = os.environ.get("SUPPORT_DB_PATH")
    with tempfile.TemporaryDirectory(prefix="nexus-m13-") as tmp:
        path = Path(tmp) / "m13_demo.db"
        os.environ["SUPPORT_DB_PATH"] = str(path)
        init_database(path)
        try:
            yield path
        finally:
            if previous is None:
                os.environ.pop("SUPPORT_DB_PATH", None)
            else:
                os.environ["SUPPORT_DB_PATH"] = previous


@dataclass
class ScenarioContext:
    db_path: Path
    retriever: Any

    def graph(
        self,
        planner: Any,
        executor: Any,
        judge: Any,
        *,
        demo_mode: bool = False,
    ) -> Any:
        tools = [build_kb_tool(self.retriever, k=4), *DEFAULT_SUPPORT_TOOLS]
        return build_agent(
            executor,
            planner,
            judge,
            tools,
            demo_mode=demo_mode,
        )

    def client(self, graph: Any, demo_graph: Any = None) -> TestClient:
        runtime = AgentRuntime(
            production_agent=graph,
            demo_agent_factory=(lambda: demo_graph) if demo_graph is not None else None,
            model_name="Scripted M13",
        )
        return TestClient(create_app(runtime, access_resolver=lambda request: ACCESS))


# ---------------------------------------------------------------------------
# Scenario records and assertions
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    description: str
    requirements: Tuple[str, ...]
    expected_verification: str
    run: Callable[[ScenarioContext], dict] = field(repr=False, compare=False)


def _check(checks: List[dict], name: str, passed: Any, detail: Any = "") -> None:
    checks.append(
        {
            "name": name,
            "passed": bool(passed),
            "detail": str(detail)[:300],
        }
    )


def _result(
    scenario: Scenario,
    started: float,
    checks: List[dict],
    turns: Sequence[dict],
) -> dict:
    tools = [tool for turn in turns for tool in turn["tools"]]
    passed = all(check["passed"] for check in checks)
    return {
        "id": scenario.id,
        "title": scenario.title,
        "description": scenario.description,
        "requirements": list(scenario.requirements),
        "expected_verification": scenario.expected_verification,
        "passed": passed,
        "checks": checks,
        "turns": list(turns),
        "metrics": {
            "turns": len(turns),
            "tool_calls": len(tools),
            "blocked_tools": sum(1 for tool in tools if tool["blocked"]),
            "failed_tools": sum(
                1 for tool in tools if not tool["success"] and not tool["blocked"]
            ),
            "duplicate_tools": sum(1 for tool in tools if tool["duplicate"]),
            "citations": sum(turn["citations"] for turn in turns),
            "corrections": sum(turn["corrections"] for turn in turns),
        },
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
    }


def _run_turns(
    client: TestClient,
    session_id: str,
    messages: Sequence[str],
) -> List[dict]:
    turns = []
    for message in messages:
        started = time.perf_counter()
        events = chat(client, session_id, message)
        turns.append(_turn_summary(events, (time.perf_counter() - started) * 1000))
    return turns


# ---------------------------------------------------------------------------
# 1. Grounded installation guidance with citations
# ---------------------------------------------------------------------------


def run_install_guidance(context: ScenarioContext) -> dict:
    scenario = next(item for item in SCENARIOS if item.id == "install_guidance")
    started = time.perf_counter()
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                "Answer the Windows VPN installation question",
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the VPN knowledge base.",
                        "tool_hint": "search_vpn_knowledge_base",
                    }
                ],
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "How do I install the VPN client on Windows?"},
                "m13-install-search",
            ),
            "Open the Company Portal, install the VPN client, and restart the "
            "laptop before connecting.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(95, reason="Grounded installation guidance.")]
    )
    graph = context.graph(planner, executor, judge)
    client = context.client(graph)
    session = new_session(client)
    turns = _run_turns(
        client, session["session_id"], ["How do I install the VPN on Windows?"]
    )

    final = turns[0]
    tools = final["tools"]
    checks: List[dict] = []
    _check(
        checks,
        "final verified",
        final["verification"] == "verified",
        final["verification"],
    )
    _check(
        checks,
        "knowledge base searched",
        any(t["tool"] == "search_vpn_knowledge_base" for t in tools),
    )
    _check(checks, "search succeeded", all(t["success"] for t in tools))
    _check(checks, "citations returned", final["citations"] >= 1, final["citations"])
    _check(checks, "grounded install steps", "Company Portal" in final["content"])
    return _result(scenario, started, checks, turns)


# ---------------------------------------------------------------------------
# 2. Multi-source troubleshooting
# ---------------------------------------------------------------------------


def run_troubleshooting(context: ScenarioContext) -> dict:
    scenario = next(item for item in SCENARIOS if item.id == "troubleshooting")
    started = time.perf_counter()
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                "Troubleshoot the VPN reconnect and DNS symptoms",
                tasks=[
                    {
                        "step": 1,
                        "description": "Search the runbooks and FAQ.",
                        "tool_hint": "search_vpn_knowledge_base",
                    }
                ],
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {
                    "query": "My VPN drops after sleep and then internal sites do not load. "
                    "What should I check?"
                },
                "m13-troubleshoot-search",
            ),
            "Disconnect and reconnect after sleep, confirm the Acme gateway, "
            "and check internal DNS before opening a ticket.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(92, reason="Multi-source troubleshooting answer.")]
    )
    graph = context.graph(planner, executor, judge)
    client = context.client(graph)
    session = new_session(client)
    turns = _run_turns(
        client,
        session["session_id"],
        [
            "My VPN drops after sleep and then internal sites do not load. What should I check?"
        ],
    )

    final = turns[0]
    tools = final["tools"]
    checks: List[dict] = []
    _check(
        checks,
        "final verified",
        final["verification"] == "verified",
        final["verification"],
    )
    _check(checks, "search succeeded", all(t["success"] for t in tools))
    _check(
        checks,
        "multiple citations returned",
        final["citations"] >= 2,
        final["citations"],
    )
    _check(
        checks,
        "troubleshooting advice present",
        "reconnect" in final["content"].lower(),
    )
    return _result(scenario, started, checks, turns)


# ---------------------------------------------------------------------------
# 3. Ticket creation
# ---------------------------------------------------------------------------


def run_ticket_creation(context: ScenarioContext) -> dict:
    scenario = next(item for item in SCENARIOS if item.id == "ticket_creation")
    started = time.perf_counter()
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                "Create a support ticket",
                tasks=[
                    {
                        "step": 1,
                        "description": "Create the ticket with the supplied name.",
                        "tool_hint": "create_support_ticket",
                    }
                ],
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Alice Johnson",
                    "issue_type": "VPN connection failure",
                    "description": "The VPN client keeps disconnecting.",
                },
                "m13-ticket-create",
            ),
            "I created a support ticket for Alice Johnson with the VPN details.",
        ]
    )
    judge = ScriptedStructuredLLM([evaluation_response(90, reason="Ticket created.")])
    graph = context.graph(planner, executor, judge)
    client = context.client(graph)
    session = new_session(client)
    turns = _run_turns(
        client,
        session["session_id"],
        [
            "My name is Alice Johnson and my VPN keeps disconnecting. Please create a ticket."
        ],
    )

    final = turns[0]
    state = _database_state(context.db_path)
    checks: List[dict] = []
    _check(
        checks,
        "final verified",
        final["verification"] == "verified",
        final["verification"],
    )
    _check(
        checks,
        "ticket tool succeeded",
        any(
            t["tool"] == "create_support_ticket" and t["success"]
            for t in final["tools"]
        ),
    )
    _check(checks, "exactly one ticket", len(state["tickets"]) == 1, state["tickets"])
    _check(
        checks,
        "real employee name used",
        state["tickets"][0]["employee_name"] == "Alice Johnson"
        if state["tickets"]
        else False,
        state["tickets"],
    )
    return _result(scenario, started, checks, turns)


# ---------------------------------------------------------------------------
# 4. Consent-gated status check
# ---------------------------------------------------------------------------


def run_status_consent(context: ScenarioContext) -> dict:
    scenario = next(item for item in SCENARIOS if item.id == "status_consent")
    started = time.perf_counter()
    planner = ScriptedStructuredLLM(
        [
            plan_response("Create a ticket"),
            plan_response("Check VPN status"),
            plan_response("Check VPN status after consent"),
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Bob Smith",
                    "issue_type": "VPN connection failure",
                    "description": "VPN stopped working.",
                },
                "m13-consent-ticket",
            ),
            "I created a ticket. Would you like me to check your VPN status?",
            tool_call(
                "check_vpn_user", {"employee_name": "Bob Smith"}, "m13-consent-check-1"
            ),
            "Please confirm that you want me to check your VPN status.",
            tool_call(
                "check_vpn_user", {"employee_name": "Bob Smith"}, "m13-consent-check-2"
            ),
            "Your VPN access was inactive and I reactivated it. Please try connecting again.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(90), evaluation_response(90), evaluation_response(91)]
    )
    graph = context.graph(planner, executor, judge)
    client = context.client(graph)
    session = new_session(client)
    turns = _run_turns(
        client,
        session["session_id"],
        [
            "My name is Bob Smith. My VPN stopped working.",
            "What is my VPN status?",
        ],
    )
    before_consent = _database_state(context.db_path)
    turns.extend(
        _run_turns(
            client,
            session["session_id"],
            ["Yes, please check my VPN status."],
        )
    )
    second_tools = turns[1]["tools"]
    third_tools = turns[2]["tools"]
    checks: List[dict] = []
    _check(
        checks,
        "first turn verified",
        turns[0]["verification"] == "verified",
        turns[0]["verification"],
    )
    _check(
        checks,
        "status check blocked before consent",
        any(t["tool"] == "check_vpn_user" and t["blocked"] for t in second_tools),
        second_tools,
    )
    _check(
        checks,
        "account unchanged before consent",
        before_consent["users"].get("Bob Smith") == "inactive",
        before_consent["users"].get("Bob Smith"),
    )
    _check(
        checks,
        "status check succeeds after consent",
        any(t["tool"] == "check_vpn_user" and t["success"] for t in third_tools),
        third_tools,
    )
    _check(
        checks,
        "consent turn verified",
        turns[2]["verification"] == "verified",
        turns[2]["verification"],
    )
    _check(
        checks, "no duplicate side effects", turns[2]["tools"][-1]["duplicate"] is False
    )
    return _result(scenario, started, checks, turns)


# ---------------------------------------------------------------------------
# 5. Provisioning after a missing-account check and later consent
# ---------------------------------------------------------------------------


def run_provisioning(context: ScenarioContext) -> dict:
    scenario = next(item for item in SCENARIOS if item.id == "provisioning")
    started = time.perf_counter()
    planner = ScriptedStructuredLLM(
        [
            plan_response("Create a ticket"),
            plan_response("Check for an existing account"),
            plan_response("Provision the VPN account"),
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "create_support_ticket",
                {
                    "employee_name": "Charlie Brown",
                    "issue_type": "VPN connection failure",
                    "description": "VPN is down.",
                },
                "m13-provision-ticket",
            ),
            "I created a ticket. Would you like me to check your VPN status?",
            tool_call(
                "check_vpn_user",
                {"employee_name": "Charlie Brown"},
                "m13-provision-check",
            ),
            "I do not see you in the VPN system. Would you like me to create an account?",
            tool_call(
                "provision_vpn_user",
                {"employee_name": "Charlie Brown"},
                "m13-provision-create",
            ),
            "Your VPN account has been created. Please try connecting again.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [evaluation_response(90), evaluation_response(90), evaluation_response(92)]
    )
    graph = context.graph(planner, executor, judge)
    client = context.client(graph)
    session = new_session(client)
    turns = _run_turns(
        client,
        session["session_id"],
        [
            "My name is Charlie Brown and my VPN is not working.",
            "Yes, please check my VPN status.",
        ],
    )
    before_consent = _database_state(context.db_path)
    turns.extend(
        _run_turns(
            client,
            session["session_id"],
            ["Yes, please create a VPN account for me."],
        )
    )

    state = _database_state(context.db_path)
    checks: List[dict] = []
    _check(
        checks,
        "first turn verified",
        turns[0]["verification"] == "verified",
        turns[0]["verification"],
    )
    _check(
        checks,
        "missing account checked",
        any(t["tool"] == "check_vpn_user" and t["success"] for t in turns[1]["tools"]),
        turns[1]["tools"],
    )
    _check(
        checks,
        "account not created before consent",
        "Charlie Brown" not in before_consent["users"],
        before_consent["users"].get("Charlie Brown"),
    )
    _check(
        checks,
        "provisioning succeeded after consent",
        any(
            t["tool"] == "provision_vpn_user" and t["success"]
            for t in turns[2]["tools"]
        ),
        turns[2]["tools"],
    )
    _check(
        checks,
        "provisioned account active",
        state["users"].get("Charlie Brown") == "active",
        state["users"].get("Charlie Brown"),
    )
    _check(
        checks,
        "final turn verified",
        turns[2]["verification"] == "verified",
        turns[2]["verification"],
    )
    return _result(scenario, started, checks, turns)


# ---------------------------------------------------------------------------
# 6. Evaluator self-correction
# ---------------------------------------------------------------------------


def run_self_correction(context: ScenarioContext) -> dict:
    scenario = next(item for item in SCENARIOS if item.id == "self_correction")
    started = time.perf_counter()
    planner = ScriptedStructuredLLM([plan_response(requires_tools=False)])
    executor = ScriptedChatLLM(
        [
            "The VPN account is active.",
            "I can't confirm the VPN account status until it has been checked.",
        ]
    )
    judge = ScriptedStructuredLLM(
        [
            evaluation_response(96, reason="The judge would pass this draft."),
            evaluation_response(96, reason="The corrected draft is supported."),
        ]
    )
    demo_graph = context.graph(planner, executor, judge, demo_mode=True)
    client = context.client(demo_graph, demo_graph=demo_graph)
    session = new_session(client, demo_mode=True)
    turns = _run_turns(
        client,
        session["session_id"],
        ["Is my VPN account active?"],
    )

    final = turns[0]
    checks: List[dict] = []
    _check(
        checks, "correction attempted", final["corrections"] == 1, final["corrections"]
    )
    _check(
        checks,
        "two evaluations recorded",
        final["evaluations"] == 2,
        final["evaluations"],
    )
    _check(
        checks,
        "final verified",
        final["verification"] == "verified",
        final["verification"],
    )
    _check(
        checks,
        "unsupported claim removed",
        "active" not in final["content"].casefold(),
        final["content"],
    )
    _check(
        checks,
        "correction attempts counted",
        final["correction_attempts"] == 1,
        final["correction_attempts"],
    )
    return _result(scenario, started, checks, turns)


# ---------------------------------------------------------------------------
# 7. Safe degradation and ACL denial
# ---------------------------------------------------------------------------


def run_safe_degradation(context: ScenarioContext) -> dict:
    scenario = next(item for item in SCENARIOS if item.id == "safe_degradation")
    started = time.perf_counter()
    planner = ScriptedStructuredLLM(
        [
            plan_response(
                "Look up the restricted gateway procedure",
                tasks=[
                    {
                        "step": 1,
                        "description": "Search authorized knowledge only.",
                        "tool_hint": "search_vpn_knowledge_base",
                    }
                ],
            )
        ]
    )
    executor = ScriptedChatLLM(
        [
            tool_call(
                "search_vpn_knowledge_base",
                {"query": "How do I rotate the VPN gateway admin certificate?"},
                "m13-safe-search",
            ),
            "I cannot access the VPN gateway administration procedure from your account.",
        ]
    )
    judge = ScriptedStructuredLLM([RuntimeError("judge API unavailable")])
    graph = context.graph(planner, executor, judge)
    client = context.client(graph)
    session = new_session(client)
    turns = _run_turns(
        client,
        session["session_id"],
        ["How do I rotate the VPN gateway admin certificate?"],
    )

    final = turns[0]
    tools = final["tools"]
    restricted = [
        document_id
        for tool in tools
        for document_id in tool.get("citation_documents", [])
        if document_id == "doc-vpn-admin-runbook"
    ]
    checks: List[dict] = []
    _check(
        checks,
        "judge outage is unverified",
        final["verification"] == "unverified",
        final["verification"],
    )
    _check(checks, "safe answer returned", bool(final["content"]), final["content"])
    _check(checks, "restricted document not cited", not restricted, restricted)
    _check(checks, "no false verified pass", final["verification"] != "verified")
    return _result(scenario, started, checks, turns)


# ---------------------------------------------------------------------------
# Registry and runner
# ---------------------------------------------------------------------------


SCENARIOS: Tuple[Scenario, ...] = (
    Scenario(
        id="install_guidance",
        title="Grounded VPN installation guidance",
        description=(
            "A Windows installation question is answered from the knowledge base "
            "with source citations."
        ),
        requirements=("DEMO-01", "DEMO-02", "DEMO-03", "DEMO-04"),
        expected_verification="verified",
        run=run_install_guidance,
    ),
    Scenario(
        id="troubleshooting",
        title="Multi-source VPN troubleshooting",
        description=(
            "A compound reconnect and internal-DNS problem retrieves multiple "
            "authorized sources and returns troubleshooting steps."
        ),
        requirements=("DEMO-01", "DEMO-02", "DEMO-04", "USE-04"),
        expected_verification="verified",
        run=run_troubleshooting,
    ),
    Scenario(
        id="ticket_creation",
        title="Support ticket creation",
        description=(
            "The agent creates one ticket with the employee's real name and no "
            "placeholder or duplicate side effects."
        ),
        requirements=("DEMO-05", "DEMO-06", "USE-07"),
        expected_verification="verified",
        run=run_ticket_creation,
    ),
    Scenario(
        id="status_consent",
        title="Consent-gated VPN status check",
        description=(
            "A status check is blocked until a later affirmative turn, then "
            "reactivates the inactive account exactly once."
        ),
        requirements=("DEMO-05", "DEMO-07", "USE-08"),
        expected_verification="verified",
        run=run_status_consent,
    ),
    Scenario(
        id="provisioning",
        title="Consent-gated account provisioning",
        description=(
            "Missing-account discovery and later consent are required before a "
            "new VPN account is created."
        ),
        requirements=("DEMO-06", "DEMO-07", "USE-07", "USE-08"),
        expected_verification="verified",
        run=run_provisioning,
    ),
    Scenario(
        id="self_correction",
        title="Evaluator self-correction",
        description=(
            "The demo graph rejects an unsupported account claim, corrects the "
            "draft, and passes the second evaluation."
        ),
        requirements=("DEMO-08", "USE-10"),
        expected_verification="verified",
        run=run_self_correction,
    ),
    Scenario(
        id="safe_degradation",
        title="Safe degradation and ACL denial",
        description=(
            "A judge outage yields an unverified answer, and an employee query "
            "never receives the restricted admin runbook."
        ),
        requirements=("DEMO-08", "SEC-05", "SEC-11"),
        expected_verification="unverified",
        run=run_safe_degradation,
    ),
)


def run_all() -> dict:
    """Run all seven scenarios against the real graph and HTTP adapter."""

    started = time.perf_counter()
    results: List[dict] = []
    with scenario_database() as db_path:
        retriever = build_scenario_retriever()
        context = ScenarioContext(db_path=db_path, retriever=retriever)
        for scenario in SCENARIOS:
            _reset_database(db_path)
            try:
                results.append(scenario.run(context))
            except Exception as exc:  # pragma: no cover - surfaced in the report
                results.append(
                    {
                        "id": scenario.id,
                        "title": scenario.title,
                        "description": scenario.description,
                        "requirements": list(scenario.requirements),
                        "expected_verification": scenario.expected_verification,
                        "passed": False,
                        "error": f"{type(exc).__name__}: {exc}",
                        "checks": [],
                        "turns": [],
                        "metrics": {},
                        "duration_ms": 0.0,
                    }
                )

    passed = sum(1 for result in results if result["passed"])
    turn_latencies = sorted(
        turn["duration_ms"] for result in results for turn in result.get("turns", [])
    )
    return {
        "version": "m13-demo-v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": "offline-deterministic",
        "live_calls": False,
        "scenario_count": len(results),
        "passed": passed,
        "pass_rate": round(passed / len(results), 4) if results else 0.0,
        "scenarios": results,
        "summary": {
            "tool_calls": sum(
                result.get("metrics", {}).get("tool_calls", 0) for result in results
            ),
            "blocked_tools": sum(
                result.get("metrics", {}).get("blocked_tools", 0) for result in results
            ),
            "failed_tools": sum(
                result.get("metrics", {}).get("failed_tools", 0) for result in results
            ),
            "duplicate_tools": sum(
                result.get("metrics", {}).get("duplicate_tools", 0)
                for result in results
            ),
            "citations": sum(
                result.get("metrics", {}).get("citations", 0) for result in results
            ),
            "turn_p50_ms": _percentile(turn_latencies, 0.50),
            "turn_p95_ms": _percentile(turn_latencies, 0.95),
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    }


def _percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return round(ordered[index], 2)
