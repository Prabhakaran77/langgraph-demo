"""Deterministic multi-agent orchestration with delegation and memory."""

from __future__ import annotations

from dataclasses import dataclass
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

from ..rag.access import RetrievalAccess, ensure_retrieval_access
from ..rag.advanced import AdvancedRagPipeline
from ..rag.citations import build_citations, format_context
from ..rag.retrieval import SearchRetriever
from .memory import MemoryStore
from .models import AgentRun, AgentSpec
from .providers import ProviderRegistry
from .tool_registry import ToolRegistry


@dataclass
class AgentContext:
    access: RetrievalAccess
    session_id: str = ""
    memory: Optional[MemoryStore] = None
    tools: Optional[ToolRegistry] = None
    providers: Optional[ProviderRegistry] = None
    model: str = "deterministic-local"
    history: Tuple[str, ...] = ()


@dataclass
class Agent:
    spec: AgentSpec
    handler: Callable[[str, AgentContext], AgentRun]

    def handle(self, query: str, context: AgentContext) -> AgentRun:
        return self.handler(query, context)


class SpecialistRouter:
    """Keyword/capability router; replaceable with an LLM planner later."""

    def __init__(self, rules: Optional[Mapping[str, Sequence[str]]] = None):
        self.rules = dict(
            rules
            or {
                "knowledge": ("vpn", "install", "troubleshoot", "policy", "guide", "error"),
                "account": ("access", "account", "status", "reactivate", "disabled"),
                "ticket": ("ticket", "escalate", "create", "update", "open a case"),
            }
        )

    def candidates(self, query: str, agents: Iterable[Agent]) -> List[str]:
        """Return available agents ranked by keyword relevance."""

        names = {agent.spec.name for agent in agents}
        lowered = str(query or "").casefold()
        scores = [
            (
                name,
                sum(1 for keyword in keywords if keyword in lowered),
            )
            for name, keywords in self.rules.items()
            if name in names
        ]
        ranked = [
            name
            for name, score in sorted(
                scores, key=lambda item: (-item[1], item[0])
            )
            if score > 0
        ]
        for fallback in ("knowledge", "triage"):
            if fallback in names and fallback not in ranked:
                ranked.append(fallback)
        ranked.extend(sorted(names - set(ranked)))
        return ranked

    def route(self, query: str, agents: Iterable[Agent]) -> str:
        agents = list(agents)
        ranked = self.candidates(query, agents)
        return ranked[0] if ranked else ""


class MultiAgentOrchestrator:
    def __init__(
        self,
        agents: Iterable[Agent],
        *,
        router: Optional[SpecialistRouter] = None,
        max_delegations: int = 2,
        audit: Any = None,
    ):
        self.agents: Dict[str, Agent] = {agent.spec.name: agent for agent in agents}
        self.router = router or SpecialistRouter()
        self.max_delegations = max(0, int(max_delegations))
        self.audit = audit

    def public_agents(self) -> List[Dict[str, Any]]:
        return [agent.spec.public() for agent in self.agents.values()]

    def route(self, query: str) -> str:
        return self.router.route(query, self.agents.values())

    def _audit_consultation(
        self,
        *,
        context: AgentContext,
        target: str,
        consulted: Sequence[str],
        failures: Sequence[Mapping[str, Any]],
        outcome: str,
    ) -> None:
        if self.audit is None:
            return
        try:
            self.audit.record(
                actor=context.access.principal_id,
                action="agent.consult",
                resource=target or "unrouted",
                outcome=outcome,
                detail={
                    "session_id": context.session_id,
                    "consulted": list(consulted),
                    "failure_count": len(failures),
                    "failure_agents": [
                        str(item.get("agent") or "") for item in failures
                    ],
                },
            )
        except Exception:  # pragma: no cover - audit must not break chat
            pass

    def consult(
        self,
        query: str,
        *,
        context: AgentContext,
        specialists: Sequence[str] = (),
        max_delegations: Optional[int] = None,
        agent: str = "",
    ) -> AgentRun:
        """Run a bounded supervisor → specialist consultation.

        The routed specialist always runs.  Additional specialists are only
        consulted when explicitly named and within the delegation budget.
        ``agent`` overrides routing with a known specialist name.
        A specialist exception is captured as a failure and does not abort the
        consultation, so a partial answer is still returned with evidence about
        what failed.  Side effects remain behind the normal tool registry
        permission/approval gate.
        """

        context.access = ensure_retrieval_access(context.access)
        limit = self.max_delegations
        if max_delegations is not None:
            limit = max(0, min(limit, int(max_delegations)))
        target = agent if agent in self.agents else self.route(query)
        target = target or next(iter(self.agents), "")
        if not target:
            return AgentRun(
                agent="",
                query=query,
                answer="No specialist agents are configured.",
                verified=False,
            )

        ordered: List[str] = [target]
        requested = [
            str(name).strip()
            for name in specialists
            if str(name).strip() and str(name).strip() in self.agents
        ]
        for name in requested:
            if name not in ordered and len(ordered) < 1 + limit:
                ordered.append(name)

        failures: List[Dict[str, Any]] = []
        steps: List[Dict[str, Any]] = []
        consulted: List[str] = []
        used_tools: List[str] = []
        primary_run: Optional[AgentRun] = None
        last_success: Optional[AgentRun] = None
        for name in ordered:
            agent = self.agents.get(name)
            if agent is None:
                continue
            try:
                run = agent.handle(query, context)
            except Exception as exc:
                failures.append(
                    {
                        "agent": name,
                        "error_type": type(exc).__name__,
                        "message": str(exc)[:300],
                    }
                )
                steps.append(
                    {
                        "step": "specialist",
                        "agent": name,
                        "ok": False,
                        "error": f"{type(exc).__name__}: specialist failed",
                    }
                )
                continue
            consulted.append(name)
            last_success = run
            if name == target and primary_run is None:
                primary_run = run
            steps.extend(
                {**step, "agent": name}
                if isinstance(step, Mapping)
                else {"step": "specialist", "agent": name, "detail": step}
                for step in run.steps
            )
            used_tools.extend(run.used_tools)

        final = primary_run or last_success
        if final is None:
            answer = (
                "No specialist could complete the request. "
                "Please try again or escalate to the IT team."
            )
            verified = False
        else:
            answer = final.answer
            verified = final.verified and not failures
            if failures:
                answer = (
                    f"{answer}\n\nSome specialist checks failed; the answer above "
                    "is partial. A retry or human review may be required."
                )
        run = AgentRun(
            agent=target,
            query=query,
            answer=answer,
            steps=steps,
            delegated_to=tuple(ordered[1:]),
            used_tools=tuple(dict.fromkeys(used_tools)),
            verified=verified,
            failures=tuple(failures),
        )
        if context.memory is not None and context.session_id:
            try:
                context.memory.add(
                    session_id=context.session_id,
                    access=context.access,
                    role="episode",
                    content=f"Q: {query}\nA: {answer[:2000]}",
                    metadata={
                        "agent": target,
                        "mode": "consultation",
                        "consulted": consulted,
                        "used_tools": list(run.used_tools),
                        "failures": list(failures),
                    },
                )
            except Exception:  # pragma: no cover - memory must not break chat
                pass
        self._audit_consultation(
            context=context,
            target=target,
            consulted=consulted,
            failures=failures,
            outcome=(
                "success"
                if not failures
                else ("partial" if final is not None else "failed")
            ),
        )
        return run

    def run(
        self,
        query: str,
        *,
        context: AgentContext,
        agent: str = "",
        delegate: Sequence[str] = (),
    ) -> AgentRun:
        context.access = ensure_retrieval_access(context.access)
        selected = agent or self.route(query)
        target = self.agents.get(selected)
        if target is None:
            raise ValueError(f"unknown agent {selected!r}")
        run = target.handle(query, context)
        delegated: List[str] = []
        used_tools = list(run.used_tools)
        steps = list(run.steps)
        current = run
        for name in list(delegate)[: self.max_delegations]:
            if name not in self.agents or name == selected:
                continue
            delegated.append(name)
            current = self.agents[name].handle(query, context)
            steps.extend(current.steps)
            used_tools.extend(current.used_tools)
        if context.memory is not None and context.session_id:
            context.memory.add(
                session_id=context.session_id,
                access=context.access,
                role="episode",
                content=f"Q: {query}\nA: {current.answer[:2000]}",
                metadata={
                    "agent": selected,
                    "delegated_to": delegated,
                    "used_tools": used_tools,
                },
            )
        return AgentRun(
            agent=selected,
            query=query,
            answer=current.answer,
            steps=steps,
            delegated_to=tuple(delegated),
            used_tools=tuple(dict.fromkeys(used_tools)),
            verified=current.verified,
        )


def knowledge_agent(
    retriever: SearchRetriever,
    *,
    name: str = "knowledge",
    pipeline: Optional[AdvancedRagPipeline] = None,
) -> Agent:
    def handle(query: str, context: AgentContext) -> AgentRun:
        result = (
            pipeline.search(query, access=context.access, k=4, history=context.history)
            if pipeline is not None
            else retriever.search(query, access=context.access, k=4)
        )
        citations = build_citations(result.hits)
        answer = format_context(result.hits)
        return AgentRun(
            agent=name,
            query=query,
            answer=answer,
            steps=[
                {
                    "step": "retrieve",
                    "backend": result.backend,
                    "hits": len(result.hits),
                    "citations": citations,
                }
            ],
            verified=bool(result.hits),
        )

    return Agent(
        AgentSpec(
            name=name,
            role="retrieval-specialist",
            description="Searches authorized VPN knowledge and cites sources.",
            tools=("search_vpn_knowledge_base",),
            capabilities=("retrieval", "citations"),
        ),
        handle,
    )


def account_agent(tools: ToolRegistry, *, name: str = "account") -> Agent:
    def handle(query: str, context: AgentContext) -> AgentRun:
        result = tools.call(
            "check_vpn_user",
            {"employee_name": _employee_from(query)},
            access=context.access,
            actor=context.access.principal_id,
        )
        answer = (
            str(result.output)
            if result.ok
            else f"Account check could not run: {result.error}"
        )
        return AgentRun(
            agent=name,
            query=query,
            answer=answer,
            steps=[{"step": "tool", "tool": "check_vpn_user", "ok": result.ok}],
            used_tools=("check_vpn_user",),
            verified=result.ok,
        )

    return Agent(
        AgentSpec(
            name=name,
            role="account-specialist",
            description="Checks and reactivates VPN account access with approval.",
            tools=("check_vpn_user",),
            capabilities=("account", "tools"),
        ),
        handle,
    )


def ticket_agent(tools: ToolRegistry, *, name: str = "ticket") -> Agent:
    def handle(query: str, context: AgentContext) -> AgentRun:
        result = tools.call(
            "create_support_ticket",
            {
                "employee_name": _employee_from(query),
                "issue_type": "VPN",
                "description": query,
            },
            access=context.access,
            actor=context.access.principal_id,
        )
        answer = (
            str(result.output)
            if result.ok
            else (
                f"Approval required: {result.approval_id}"
                if result.approval_id
                else f"Ticket creation could not run: {result.error}"
            )
        )
        return AgentRun(
            agent=name,
            query=query,
            answer=answer,
            steps=[
                {
                    "step": "tool",
                    "tool": "create_support_ticket",
                    "ok": result.ok,
                    "approval_id": result.approval_id,
                }
            ],
            used_tools=("create_support_ticket",),
            verified=result.ok,
        )

    return Agent(
        AgentSpec(
            name=name,
            role="ticket-specialist",
            description="Creates or updates support tickets with human approval.",
            tools=("create_support_ticket", "update_ticket"),
            capabilities=("tickets", "tools", "approval"),
        ),
        handle,
    )


def triage_agent(*, name: str = "triage") -> Agent:
    def handle(query: str, context: AgentContext) -> AgentRun:
        return AgentRun(
            agent=name,
            query=query,
            answer=(
                "I can route this to knowledge, account, or ticket specialists. "
                "Please include the VPN error and the employee name."
            ),
            steps=[{"step": "route", "query": query}],
            verified=False,
        )

    return Agent(
        AgentSpec(
            name=name,
            role="triage",
            description="Routes ambiguous requests to a specialist agent.",
            capabilities=("routing",),
        ),
        handle,
    )


def build_default_orchestrator(
    retriever: SearchRetriever,
    tools: ToolRegistry,
    *,
    pipeline: Optional[AdvancedRagPipeline] = None,
    audit: Any = None,
) -> MultiAgentOrchestrator:
    return MultiAgentOrchestrator(
        [
            knowledge_agent(retriever, pipeline=pipeline),
            account_agent(tools),
            ticket_agent(tools),
            triage_agent(),
        ],
        audit=audit,
    )


def synthesize_answer(
    registry: ProviderRegistry,
    *,
    query: str,
    context_text: str,
    model: str = "deterministic-local",
) -> str:
    messages = [
        {
            "role": "system",
            "content": "Answer only from the supplied authorized context. Be concise.",
        },
        {"role": "user", "content": f"Question: {query}\n\nContext:\n{context_text}"},
    ]
    response = registry.complete(model, messages, max_tokens=512)
    return response.text


def _employee_from(query: str) -> str:
    words = [word.strip(" ,.") for word in str(query or "").split()]
    for index, word in enumerate(words):
        if word.casefold() in {"name", "for", "is"} and index + 1 < len(words):
            candidate = words[index + 1]
            if candidate[:1].isupper():
                return candidate
    for word in words:
        if word[:1].isupper() and word.casefold() not in {"vpn", "i"}:
            return word
    return "the employee"
