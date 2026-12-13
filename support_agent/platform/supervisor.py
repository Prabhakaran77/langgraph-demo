"""Chat-facing supervisor tool for bounded specialist consultation.

The tool is a normal LangChain ``StructuredTool`` with
``response_format="content_and_artifact"`` so the graph's existing tool
contract (content + machine-readable artifact) is preserved.  Authentication
comes exclusively from the trusted ``RunnableConfig`` access context; there is
no anonymous fallback.  The artifact is intentionally explicit about which
specialists ran, which failed, and whether any approval is pending.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from ..rag.access import AccessContextError, optional_access
from .multiagent import AgentContext, MultiAgentOrchestrator

TOOL_NAME = "consult_specialist"
TOOL_DESCRIPTION = (
    "Coordinate the NEXUS specialist agents for a complex VPN request. "
    "Route to the best specialist and optionally consult named specialists "
    "(knowledge, account, ticket, triage) with bounded delegation. Returns "
    "authorized evidence, delegation details, failures, and any pending "
    "human approvals. Use this when a request spans multiple specialties."
)


class ConsultSpecialistInput(BaseModel):
    query: str = Field(
        ...,
        description="The employee's complete request or a focused sub-question.",
    )
    specialists: str = Field(
        default="",
        description=(
            "Optional comma-separated specialist names to consult in addition "
            "to the routed specialist, for example 'account,ticket'."
        ),
    )


def build_supervisor_tool(
    orchestrator: MultiAgentOrchestrator,
    *,
    default_session_id: str = "platform",
) -> StructuredTool:
    """Build the ``consult_specialist`` tool for graph/chat use."""

    def consult_specialist(
        query: str,
        specialists: str = "",
        config: RunnableConfig = None,
    ) -> Tuple[str, Dict[str, Any]]:
        access = optional_access(config)
        if access is None:
            raise AccessContextError(
                "Authenticated access is required to consult specialists."
            )
        configurable = dict((config or {}).get("configurable") or {})
        session_id = str(
            configurable.get("session_id")
            or configurable.get("thread_id")
            or default_session_id
        )
        names = [
            part.strip()
            for part in str(specialists or "").replace(";", ",").split(",")
            if part.strip()
        ]
        context = AgentContext(access=access, session_id=session_id)
        run = orchestrator.consult(query, context=context, specialists=names)
        approvals = [
            {
                "tool": step.get("tool"),
                "approval_id": step.get("approval_id"),
            }
            for step in run.steps
            if step.get("approval_id")
        ]
        citations = [
            citation
            for step in run.steps
            for citation in (step.get("citations") or [])
            if isinstance(citation, dict)
        ]
        content = run.answer
        if approvals:
            content = (
                f"{content}\n\nHuman approval is pending for "
                f"{len(approvals)} sensitive action(s); no side effect has run."
            )
        if run.failures:
            content = (
                f"{content}\n\nSpecialist failures: "
                + ", ".join(str(item.get("agent")) for item in run.failures)
            )
        artifact = {
            "consultation": {
                "agent": run.agent,
                "delegated_to": list(run.delegated_to),
                "consulted": list(dict.fromkeys([run.agent, *run.delegated_to])),
                "verified": run.verified,
                "failures": [dict(item) for item in run.failures],
                "approvals": approvals,
                "steps": run.steps,
                "used_tools": list(run.used_tools),
            },
            "citations": citations,
            "authorization": {
                "access_fingerprint": access.fingerprint(),
                "tenant_id": access.tenant_id,
                "principal_id": access.principal_id,
            },
        }
        return content, artifact

    return StructuredTool.from_function(
        func=consult_specialist,
        name=TOOL_NAME,
        description=TOOL_DESCRIPTION,
        args_schema=ConsultSpecialistInput,
        response_format="content_and_artifact",
    )
