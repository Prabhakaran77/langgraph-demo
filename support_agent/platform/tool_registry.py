"""Tool registry, permission/approval enforcement, and an in-process MCP server."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from ..rag.access import RetrievalAccess, ensure_retrieval_access
from .approvals import ApprovalError, ApprovalManager
from .audit import AuditLog
from .guardrails import GuardrailPipeline
from .metrics import TOOL_CALLS
from .models import ToolResult, ToolSpec

READ_RISK = {"read"}
WRITE_RISK = {"write", "destructive"}


class ToolPermissionError(RuntimeError):
    code = "tool_permission_denied"


class ToolNotFound(RuntimeError):
    code = "tool_not_found"


def _call_handler(handler: Any, args: Mapping[str, Any], access: Any = None) -> Any:
    if handler is None:
        raise RuntimeError("tool has no handler")
    if access is not None and hasattr(handler, "bind"):
        handler.bind(access)
    if hasattr(handler, "invoke"):
        return handler.invoke(dict(args))
    if hasattr(handler, "run"):
        return handler.run(dict(args))
    if callable(handler):
        return handler(dict(args))
    raise RuntimeError("tool handler is not callable")


@dataclass
class ToolRegistry:
    approvals: Optional[ApprovalManager] = None
    audit: Optional[AuditLog] = None
    guardrails: GuardrailPipeline = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self._tools: Dict[str, ToolSpec] = {}
        if self.guardrails is None:
            self.guardrails = GuardrailPipeline()

    def register(self, spec: ToolSpec) -> None:
        if not spec.name:
            raise ValueError("tool name is required")
        if spec.risk not in READ_RISK | WRITE_RISK:
            raise ValueError(f"unknown tool risk {spec.risk!r}")
        self._tools[spec.name] = spec

    def register_callable(
        self,
        name: str,
        handler: Callable[[Mapping[str, Any]], Any],
        *,
        description: str = "",
        risk: str = "read",
        required_tags: Sequence[str] = (),
        requires_approval: Optional[bool] = None,
        input_schema: Optional[Mapping[str, Any]] = None,
    ) -> ToolSpec:
        spec = ToolSpec(
            name=name,
            description=description or name,
            risk=risk,
            required_tags=tuple(required_tags),
            requires_approval=(
                risk in WRITE_RISK if requires_approval is None else requires_approval
            ),
            handler=handler,
            input_schema=dict(input_schema or {}),
        )
        self.register(spec)
        return spec

    def register_langchain(self, tools: Iterable[Any]) -> List[ToolSpec]:
        specs: List[ToolSpec] = []
        for tool in tools:
            name = str(getattr(tool, "name", "") or getattr(tool, "__name__", ""))
            if not name:
                continue
            risk = "write" if name in {
                "create_support_ticket",
                "update_ticket",
                "provision_vpn_user",
                "check_vpn_user",
            } else "read"
            schema = getattr(tool, "args_schema", None)
            input_schema: Dict[str, Any] = {}
            if schema is not None and hasattr(schema, "model_json_schema"):
                input_schema = schema.model_json_schema()
            spec = ToolSpec(
                name=name,
                description=str(getattr(tool, "description", "") or name),
                risk=risk,
                required_tags=("employee",),
                requires_approval=risk in WRITE_RISK,
                handler=tool,
                input_schema=input_schema,
            )
            self.register(spec)
            specs.append(spec)
        return specs

    def get(self, name: str) -> ToolSpec:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise ToolNotFound(f"unknown tool {name!r}") from exc

    def public(self) -> List[Dict[str, Any]]:
        return [spec.public() for spec in sorted(self._tools.values(), key=lambda s: s.name)]

    def _audit(
        self,
        *,
        actor: str,
        tool: str,
        outcome: str,
        detail: Mapping[str, Any],
    ) -> str:
        if self.audit is None:
            return ""
        event = self.audit.record(
            actor=actor,
            action="tool.call",
            resource=tool,
            outcome=outcome,
            detail=detail,
        )
        return event.id

    def call(
        self,
        name: str,
        args: Mapping[str, Any],
        *,
        access: RetrievalAccess,
        actor: str = "",
        approval_id: str = "",
    ) -> ToolResult:
        started = time.perf_counter()
        access = ensure_retrieval_access(access)
        actor = actor or access.principal_id
        try:
            spec = self.get(name)
        except ToolNotFound:
            TOOL_CALLS.inc({"tool": str(name)[:80], "outcome": "unknown"})
            self._audit(actor=actor, tool=name, outcome="denied", detail={"reason": "unknown_tool"})
            return ToolResult(tool=name, ok=False, error="unknown tool")

        required = set(spec.required_tags)
        if required and not required.intersection(access.acl_tags):
            TOOL_CALLS.inc({"tool": str(name)[:80], "outcome": "denied"})
            audit_id = self._audit(
                actor=actor,
                tool=name,
                outcome="denied",
                detail={"reason": "missing_acl", "required_tags": sorted(required)},
            )
            return ToolResult(
                tool=name,
                ok=False,
                error="permission denied",
                audit_id=audit_id,
            )

        guard = self.guardrails.inspect(" ".join(str(value) for value in args.values()))
        if not guard.allowed:
            TOOL_CALLS.inc({"tool": str(name)[:80], "outcome": "blocked"})
            audit_id = self._audit(
                actor=actor,
                tool=name,
                outcome="blocked",
                detail={"reason": list(guard.reasons)},
            )
            return ToolResult(
                tool=name,
                ok=False,
                error="blocked by guardrails",
                audit_id=audit_id,
            )

        approval: Optional[Any] = None
        if spec.requires_approval:
            if not approval_id:
                if self.approvals is None:
                    TOOL_CALLS.inc(
                        {"tool": str(name)[:80], "outcome": "approval_required"}
                    )
                    return ToolResult(tool=name, ok=False, error="approval required")
                request = self.approvals.request(
                    tool=name,
                    args=dict(args),
                    requester=actor,
                    reason=f"{name} requires human approval",
                    tenant_id=access.tenant_id,
                )
                audit_id = self._audit(
                    actor=actor,
                    tool=name,
                    outcome="pending_approval",
                    detail={"approval_id": request.id},
                )
                TOOL_CALLS.inc(
                    {"tool": str(name)[:80], "outcome": "approval_required"}
                )
                return ToolResult(
                    tool=name,
                    ok=False,
                    error="approval required",
                    approval_id=request.id,
                    audit_id=audit_id,
                )
            if self.approvals is None:
                TOOL_CALLS.inc(
                    {"tool": str(name)[:80], "outcome": "approval_required"}
                )
                return ToolResult(tool=name, ok=False, error="approval required")
            try:
                approval = self.approvals.verify(
                    approval_id, tool=name, args=args, tenant_id=access.tenant_id
                )
            except ApprovalError as exc:
                TOOL_CALLS.inc(
                    {"tool": str(name)[:80], "outcome": "approval_denied"}
                )
                audit_id = self._audit(
                    actor=actor,
                    tool=name,
                    outcome="denied",
                    detail={"reason": exc.code, "approval_id": approval_id},
                )
                return ToolResult(
                    tool=name,
                    ok=False,
                    error=str(exc),
                    approval_id=approval_id,
                    audit_id=audit_id,
                )

        try:
            output = _call_handler(spec.handler, args, access)
        except Exception as exc:
            TOOL_CALLS.inc({"tool": str(name)[:80], "outcome": "error"})
            audit_id = self._audit(
                actor=actor,
                tool=name,
                outcome="error",
                detail={"error_type": type(exc).__name__},
            )
            return ToolResult(
                tool=name,
                ok=False,
                error=f"{type(exc).__name__}: tool execution failed",
                approval_id=approval_id,
                audit_id=audit_id,
            )
        audit_id = self._audit(
            actor=actor,
            tool=name,
            outcome="success",
            detail={"approval_id": approval.id if approval else "", "risk": spec.risk},
        )
        TOOL_CALLS.inc({"tool": str(name)[:80], "outcome": "success"})
        return ToolResult(
            tool=name,
            ok=True,
            output=output,
            approval_id=approval_id,
            audit_id=audit_id,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )


@dataclass
class MCPServer:
    """In-process MCP-compatible JSON-RPC handler.

    A network transport can wrap :meth:`handle` without changing tool semantics.
    Authorization is bound at construction, never supplied by the client.
    """

    registry: ToolRegistry
    access: RetrievalAccess
    actor: str = ""
    server_name: str = "nexus-tools"
    server_version: str = "1.0"

    def __post_init__(self) -> None:
        self.access = ensure_retrieval_access(self.access)

    def _response(self, request_id: Any, result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _error(self, request_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }

    def handle(self, request: Mapping[str, Any]) -> Dict[str, Any]:
        request_id = request.get("id")
        method = str(request.get("method") or "")
        params = request.get("params") if isinstance(request.get("params"), Mapping) else {}
        if method == "initialize":
            return self._response(
                request_id,
                {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {
                        "name": self.server_name,
                        "version": self.server_version,
                    },
                    "capabilities": {"tools": {"listChanged": False}},
                },
            )
        if method == "tools/list":
            return self._response(request_id, {"tools": self.registry.public()})
        if method == "tools/call":
            name = str(params.get("name") or "")
            arguments = params.get("arguments") if isinstance(params.get("arguments"), Mapping) else {}
            result = self.registry.call(
                name,
                arguments,
                access=self.access,
                actor=self.actor or self.access.principal_id,
                approval_id=str(params.get("approval_id") or ""),
            )
            if not result.ok and result.error == "unknown tool":
                return self._error(request_id, -32601, "tool not found")
            return self._response(request_id, result.public())
        return self._error(request_id, -32601, "method not found")


class MCPClient:
    def __init__(self, server: MCPServer):
        self.server = server
        self._request_id = 0

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def initialize(self) -> Dict[str, Any]:
        return self.server.handle(
            {"jsonrpc": "2.0", "id": self._next_id(), "method": "initialize", "params": {}}
        )

    def list_tools(self) -> List[Dict[str, Any]]:
        response = self.server.handle(
            {"jsonrpc": "2.0", "id": self._next_id(), "method": "tools/list", "params": {}}
        )
        return list(response.get("result", {}).get("tools", []))

    def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any],
        *,
        approval_id: str = "",
    ) -> Dict[str, Any]:
        response = self.server.handle(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/call",
                "params": {
                    "name": name,
                    "arguments": dict(arguments),
                    "approval_id": approval_id,
                },
            }
        )
        return response.get("result") or response.get("error") or {}
