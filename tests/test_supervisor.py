"""Supervisor/specialist consultation, delegation bounds, and recovery tests."""

from __future__ import annotations

from pathlib import Path

from support_agent.platform.approvals import ApprovalManager
from support_agent.platform.audit import AuditLog
from support_agent.platform.memory import MemoryStore
from support_agent.platform.models import AgentRun, AgentSpec
from support_agent.platform.multiagent import (
    Agent,
    AgentContext,
    MultiAgentOrchestrator,
    knowledge_agent,
    triage_agent,
)
from support_agent.platform.services import build_platform_services
from support_agent.platform.supervisor import TOOL_NAME, build_supervisor_tool
from support_agent.platform.tool_registry import ToolRegistry
from support_agent.rag.access import DocumentAccess, RetrievalAccess
from support_agent.rag.models import RetrievalHit
from support_agent.rag.retrieval import InMemoryRetriever
from support_agent.tool_contract import execute_tool

ACCESS = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)


def _hit() -> RetrievalHit:
    return RetrievalHit(
        chunk_id="c1",
        document_id="doc-vpn",
        title="VPN guide",
        version="1.0",
        content="Install the VPN client and approve the MFA prompt.",
        document_access=DocumentAccess(tenant_id="demo", acl_tags=("employee",)),
        page=1,
        section="Install",
        score=0.9,
        metadata={},
        backend="memory",
    )


def _failing_agent(name: str = "account") -> Agent:
    def handle(query: str, context: AgentContext) -> AgentRun:
        raise RuntimeError("specialist backend unavailable")

    return Agent(
        AgentSpec(name=name, role="test", description="Always fails"),
        handle,
    )


def _orchestrator(*agents: Agent, max_delegations: int = 2, audit=None):
    return MultiAgentOrchestrator(
        list(agents), max_delegations=max_delegations, audit=audit
    )


def test_consultation_is_bounded_and_recovers_from_a_failure(temp_db: Path) -> None:
    memory = MemoryStore(temp_db)
    audit = AuditLog(temp_db)
    orchestrator = _orchestrator(
        knowledge_agent(InMemoryRetriever([_hit()])),
        _failing_agent(),
        triage_agent(),
        max_delegations=1,
        audit=audit,
    )
    run = orchestrator.consult(
        "How do I install the VPN?",
        context=AgentContext(access=ACCESS, session_id="s1", memory=memory),
        specialists=["account", "triage"],
    )

    assert run.agent == "knowledge"
    assert run.delegated_to == ("account",)
    assert len(run.failures) == 1
    assert run.failures[0]["agent"] == "account"
    assert run.verified is False
    assert "Install the VPN client" in run.answer
    assert "partial" in run.answer
    assert any(step.get("agent") == "account" and step.get("ok") is False for step in run.steps)
    assert memory.list(session_id="s1", access=ACCESS)
    events = audit.list(limit=10)
    assert any(event.action == "agent.consult" for event in events)


def test_consultation_fails_safe_when_every_specialist_fails() -> None:
    orchestrator = _orchestrator(_failing_agent("knowledge"))
    run = orchestrator.consult(
        "vpn install", context=AgentContext(access=ACCESS, session_id="s1")
    )
    assert run.agent == "knowledge"
    assert run.verified is False
    assert "No specialist could complete" in run.answer
    assert run.failures


def test_consultation_keeps_side_effects_behind_approval(temp_db: Path) -> None:
    approvals = ApprovalManager(temp_db)
    registry = ToolRegistry(approvals=approvals, audit=AuditLog(temp_db))
    registry.register_callable(
        "create_support_ticket",
        lambda args: {"ticket_id": "T-100"},
        description="Create a support ticket.",
        risk="write",
    )

    from support_agent.platform.multiagent import ticket_agent

    orchestrator = _orchestrator(ticket_agent(registry))
    run = orchestrator.consult(
        "Please create a ticket for Alice for the VPN outage",
        context=AgentContext(
            access=ACCESS, session_id="s1", tools=registry
        ),
    )
    assert run.agent == "ticket"
    assert run.verified is False
    assert any(step.get("approval_id") for step in run.steps)
    assert approvals.summary()["pending"] == 1


def test_supervisor_tool_requires_access_and_returns_a_safe_artifact() -> None:
    orchestrator = _orchestrator(knowledge_agent(InMemoryRetriever([_hit()])))
    tool = build_supervisor_tool(orchestrator)
    assert tool.name == TOOL_NAME

    run = execute_tool(
        tool,
        {"query": "How do I install the VPN?", "specialists": "triage"},
        tool_call_id="call_consult",
        config={"configurable": {"access_context": ACCESS, "session_id": "s1"}},
    )
    assert run.success is True
    artifact = run.artifact
    assert artifact is not None
    assert artifact["consultation"]["agent"] == "knowledge"
    assert artifact["consultation"]["verified"] is True
    assert artifact["authorization"]["access_fingerprint"] == ACCESS.fingerprint()
    assert artifact["citations"][0]["document_id"] == "doc-vpn"

    denied = execute_tool(
        tool,
        {"query": "How do I install the VPN?"},
        tool_call_id="call_consult_no_access",
        config={"configurable": {}},
    )
    assert denied.success is False
    assert denied.category.value == "permission"


def test_platform_services_expose_supervisor_tool_and_consultation(temp_db: Path) -> None:
    services = build_platform_services(
        retriever=InMemoryRetriever([_hit()]),
        db_path=temp_db,
        discover_mcp=False,
    )
    assert services.supervisor_tool() is not None
    assert services.mcp is not None
    assert services.capabilities()["mcp_external"]["configured"] is False

    result = services.registry.call(
        TOOL_NAME,
        {"query": "How do I install the VPN?", "specialists": "triage"},
        access=ACCESS,
    )
    assert result.ok is True
    assert result.output["agent"] == "knowledge"
    assert result.audit_id

    run = services.consult(
        "How do I install the VPN?",
        access=ACCESS,
        session_id="s2",
        agent="knowledge",
    )
    assert run.agent == "knowledge"
    assert run.verified is True
