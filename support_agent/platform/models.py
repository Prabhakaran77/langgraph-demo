"""Shared models for the NEXUS enterprise platform layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class ModelSpec:
    name: str
    provider: str
    context_window: int
    input_cost_per_1k: float = 0.0
    output_cost_per_1k: float = 0.0
    capabilities: Tuple[str, ...] = ("chat",)
    local: bool = False
    available: bool = True

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return round(
            input_tokens / 1000.0 * self.input_cost_per_1k
            + output_tokens / 1000.0 * self.output_cost_per_1k,
            6,
        )


@dataclass(frozen=True)
class ProviderResponse:
    text: str
    model: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    risk: str = "read"
    required_tags: Tuple[str, ...] = ()
    requires_approval: bool = False
    handler: Any = None
    input_schema: Dict[str, Any] = field(default_factory=dict)

    def public(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "risk": self.risk,
            "required_tags": list(self.required_tags),
            "requires_approval": self.requires_approval,
            "input_schema": self.input_schema,
        }


@dataclass(frozen=True)
class ToolResult:
    tool: str
    ok: bool
    output: Any = None
    error: str = ""
    approval_id: str = ""
    audit_id: str = ""
    latency_ms: float = 0.0

    def public(self) -> Dict[str, Any]:
        return {
            "tool": self.tool,
            "ok": self.ok,
            "output": self.output if self.ok else None,
            "error": self.error,
            "approval_id": self.approval_id,
            "audit_id": self.audit_id,
            "latency_ms": self.latency_ms,
        }


@dataclass(frozen=True)
class AgentSpec:
    name: str
    role: str
    description: str
    tools: Tuple[str, ...] = ()
    model: str = ""
    system_prompt: str = ""
    capabilities: Tuple[str, ...] = ()

    def public(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "role": self.role,
            "description": self.description,
            "tools": list(self.tools),
            "model": self.model,
            "capabilities": list(self.capabilities),
        }


@dataclass(frozen=True)
class KnowledgeBaseSpec:
    name: str
    description: str
    backend: str = "faiss"
    tenant_id: str = "demo"
    acl_tags: Tuple[str, ...] = ("employee",)
    document_count: int = 0
    status: str = "ready"

    def public(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "backend": self.backend,
            "tenant_id": self.tenant_id,
            "acl_tags": list(self.acl_tags),
            "document_count": self.document_count,
            "status": self.status,
        }


@dataclass(frozen=True)
class ApprovalRequest:
    id: str
    tool: str
    args: Dict[str, Any]
    requester: str
    reason: str
    status: str = "pending"
    created_at: str = field(default_factory=utc_now)
    decided_at: Optional[str] = None
    decided_by: Optional[str] = None
    decision_reason: str = ""
    idempotency_key: str = ""
    tenant_id: str = ""

    def public(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "args": self.args,
            "requester": self.requester,
            "reason": self.reason,
            "status": self.status,
            "created_at": self.created_at,
            "decided_at": self.decided_at,
            "decided_by": self.decided_by,
            "decision_reason": self.decision_reason,
        }


@dataclass(frozen=True)
class AuditEvent:
    id: str
    actor: str
    action: str
    resource: str
    outcome: str
    detail: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now)

    def public(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "actor": self.actor,
            "action": self.action,
            "resource": self.resource,
            "outcome": self.outcome,
            "detail": self.detail,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class MemoryRecord:
    id: str
    session_id: str
    tenant_id: str
    principal_id: str
    role: str
    content: str
    created_at: str = field(default_factory=utc_now)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def public(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "content": self.content,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class AgentRun:
    agent: str
    query: str
    answer: str
    steps: List[Dict[str, Any]] = field(default_factory=list)
    delegated_to: Tuple[str, ...] = ()
    used_tools: Tuple[str, ...] = ()
    verified: bool = False
    failures: Tuple[Dict[str, Any], ...] = ()

    def public(self) -> Dict[str, Any]:
        return {
            "agent": self.agent,
            "query": self.query,
            "answer": self.answer,
            "steps": self.steps,
            "delegated_to": list(self.delegated_to),
            "used_tools": list(self.used_tools),
            "verified": self.verified,
            "failures": list(self.failures),
        }
