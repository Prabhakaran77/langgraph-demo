"""Composition root for the platform layer used by the web application.

The service object keeps every component offline by default.  Live providers are
only registered when ``allow_live`` is true *and* the corresponding credentials
exist, so importing the app never performs a network call.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from ..db import PROJECT_ROOT
from .approvals import ApprovalManager
from .audit import AuditLog
from .evaluation import (
    AnswerCase,
    CostTracker,
    RetrievalCase,
    contamination_report,
    evaluate_answers,
    evaluate_retrieval,
    release_gate,
)
from .guardrails import GuardrailPipeline
from .memory import MemoryStore
from .models import ToolSpec
from .multiagent import (
    MultiAgentOrchestrator,
    build_default_orchestrator,
    knowledge_agent,
)
from .providers import (
    ModelRouter,
    ProviderRegistry,
    UsageLedger,
    build_default_registry,
)
from .tool_registry import MCPServer, ToolRegistry

GOLD_SET_PATH = PROJECT_ROOT / "experiments" / "rag" / "gold_set_v1.json"
ANSWER_SET_PATH = PROJECT_ROOT / "experiments" / "eval" / "answer_cases_v1.json"


class AccessAwareHandler:
    """Tool handler that receives the caller's access context via ``bind``."""

    def __init__(self, handler: Any):
        self._handler = handler
        self._access: Any = None

    def bind(self, access: Any) -> None:
        self._access = access

    def invoke(self, args: Mapping[str, Any]) -> Any:
        return self._handler(dict(args), self._access)

    def run(self, args: Mapping[str, Any]) -> Any:
        return self.invoke(args)

    def __call__(self, args: Mapping[str, Any]) -> Any:
        return self.invoke(args)


@dataclass
class PlatformServices:
    """Wires the additive platform modules around the existing tools/retriever."""

    registry: ToolRegistry
    approvals: ApprovalManager
    audit: AuditLog
    memory: MemoryStore
    providers: ProviderRegistry
    router: ModelRouter
    guardrails: GuardrailPipeline
    usage: UsageLedger = field(default_factory=UsageLedger)
    costs: CostTracker = field(default_factory=lambda: CostTracker(budget_usd=0.25))
    retriever: Any = None
    orchestrator: Optional[MultiAgentOrchestrator] = None

    # -- read-only catalog -------------------------------------------------
    def capabilities(self) -> Dict[str, Any]:
        return {
            "models": self.providers.public(),
            "tools": self.registry.public(),
            "agents": (
                self.orchestrator.public_agents() if self.orchestrator else []
            ),
            "guardrails": self.guardrails.public_policy(),
            "approvals": self.approvals.summary(),
            "usage": self.usage.summary(),
            "costs": self.costs.summary(),
            "memory": self.memory.summary(),
            "audit": self.audit.summary(),
        }

    def mcp_server(self, access: Any) -> MCPServer:
        return MCPServer(self.registry, access=access)

    # -- evaluation --------------------------------------------------------
    def evaluation_report(self, *, k: int = 4) -> Dict[str, Any]:
        gold = _load_json(GOLD_SET_PATH)
        cases = _retrieval_cases(gold, self.retriever, k=k)
        retrieval = evaluate_retrieval(cases, k=k)
        answers = evaluate_answers(_answer_cases())
        high_risk = answers.get("hallucination_risk", {}).get("high", 0)
        total_answers = max(1, answers.get("cases", 0))
        measured = any(case.retrieved_ids for case in cases)
        gate = release_gate(
            {
                "recall": (
                    retrieval.get("metrics", {}).get("recall", 0.0)
                    if measured
                    else None
                ),
                "faithfulness": answers.get("metrics", {}).get("faithfulness", 0.0),
                "high_risk_ratio": high_risk / total_answers,
            }
        )
        retrieval["measured"] = measured
        contamination = contamination_report(
            [case["id"] for case in gold.get("cases", []) if "id" in case],
            [case.get("chunk_id", "") for case in gold.get("corpus", [])],
        )
        return {
            "gold_version": gold.get("version", "unknown"),
            "retrieval": retrieval,
            "answers": answers,
            "release_gate": gate,
            "contamination": contamination,
        }


def _load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _retrieval_cases(
    gold: Mapping[str, Any], retriever: Any, *, k: int
) -> list[RetrievalCase]:
    cases: list[RetrievalCase] = []
    access = None
    if retriever is not None:
        from ..rag.access import RetrievalAccess

        access = RetrievalAccess(
            tenant_id="demo", principal_id="evaluation", acl_tags=("employee",)
        )
    for case in gold.get("cases", []):
        if not isinstance(case, Mapping):
            continue
        query = str(case.get("question") or "")
        expected = case.get("expected") or []
        relevant = tuple(
            _label(item.get("document_id"), item.get("section"))
            for item in expected
            if isinstance(item, Mapping)
        )
        retrieved: tuple[str, ...] = ()
        if retriever is not None and access is not None and query:
            try:
                result = retriever.search(query, access=access, k=k)
            except Exception:
                result = None
            if result is not None:
                retrieved = tuple(
                    _label(hit.document_id, hit.section) for hit in result.hits
                )
        cases.append(
            RetrievalCase(
                query=query,
                relevant_ids=relevant,
                retrieved_ids=retrieved,
            )
        )
    return cases


def _label(document_id: Any, section: Any) -> str:
    return f"{document_id or ''}|{section or ''}".casefold()


def _answer_cases() -> list[AnswerCase]:
    data = _load_json(ANSWER_SET_PATH)
    return [
        AnswerCase(
            question=str(case.get("question") or ""),
            answer=str(case.get("answer") or ""),
            context=str(case.get("context") or ""),
            expected_terms=tuple(case.get("expected_terms") or ()),
        )
        for case in data.get("cases", [])
        if isinstance(case, Mapping)
    ]


def build_platform_services(
    *,
    tools: Sequence[Any] = (),
    retriever: Any = None,
    db_path: Optional[Path] = None,
    allow_live: bool = False,
) -> PlatformServices:
    audit = AuditLog(db_path)
    approvals = ApprovalManager(db_path)
    memory = MemoryStore(db_path)
    guardrails = GuardrailPipeline()
    registry = ToolRegistry(approvals=approvals, audit=audit, guardrails=guardrails)
    if tools:
        registry.register_langchain(tools)
    _register_kb_tool(registry, retriever)
    providers = build_default_registry(allow_live=allow_live)
    router = ModelRouter(providers)
    orchestrator = None
    if retriever is not None:
        orchestrator = build_default_orchestrator(retriever, registry)
        orchestrator.agents["knowledge"] = knowledge_agent(retriever)
    return PlatformServices(
        registry=registry,
        approvals=approvals,
        audit=audit,
        memory=memory,
        providers=providers,
        router=router,
        guardrails=guardrails,
        retriever=retriever,
        orchestrator=orchestrator,
    )


def _register_kb_tool(registry: ToolRegistry, retriever: Any) -> None:
    if retriever is None:
        return
    try:
        from ..rag.tool import TOOL_DESCRIPTION, TOOL_NAME
    except Exception:  # pragma: no cover - import guard only
        return

    def handler(args: Mapping[str, Any], access: Any) -> Any:
        result = retriever.search(
            str(args.get("query") or ""),
            access=access,
            k=int(args.get("k") or 4),
        )
        return {
            "hits": [
                {
                    "chunk_id": hit.chunk_id,
                    "document_id": hit.document_id,
                    "title": hit.title,
                    "page": hit.page,
                    "section": hit.section,
                    "snippet": hit.content[:240],
                }
                for hit in result.hits
            ]
        }

    registry.register(
        ToolSpec(
            name=TOOL_NAME,
            description=TOOL_DESCRIPTION,
            risk="read",
            required_tags=("employee",),
            requires_approval=False,
            handler=AccessAwareHandler(handler),
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string"}, "k": {"type": "integer"}},
                "required": ["query"],
            },
        )
    )
