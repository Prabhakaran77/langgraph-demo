"""Composition root for the platform layer used by the web application.

The service object keeps every component offline by default.  Live providers are
only registered when ``allow_live`` is true *and* the corresponding credentials
exist, so importing the app never performs a network call.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from ..db import PROJECT_ROOT
from ..rag.access import ensure_retrieval_access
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
from .jobs import JobContext, JobManager
from .llm_perf import (
    InMemoryResponseCache,
    LLMBudget,
    LLMExecutor,
    SQLiteResponseCache,
    vllm_status,
)
from .mcp_http import MCPFederation
from .memory import MemoryStore
from .metrics import RETRIEVAL_QUERIES
from .models import ToolSpec
from .multiagent import (
    AgentContext,
    AgentRun,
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
from .supervisor import build_supervisor_tool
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
    llm: Optional[LLMExecutor] = None
    usage: UsageLedger = field(default_factory=UsageLedger)
    costs: CostTracker = field(default_factory=lambda: CostTracker(budget_usd=0.25))
    retriever: Any = None
    orchestrator: Optional[MultiAgentOrchestrator] = None
    mcp: Optional[MCPFederation] = None
    jobs: Optional[JobManager] = None
    ingestion_store: Any = None
    ingestion_embedder: Any = None

    # -- read-only catalog -------------------------------------------------
    def capabilities(self, *, tenant_id: Optional[str] = None) -> Dict[str, Any]:
        return {
            "models": self.providers.public(),
            "llm": (
                self.llm.public()
                if self.llm is not None
                else {"cache_enabled": False, "routing": {}, "live": False}
            ),
            "vllm": vllm_status(),
            "tools": self.registry.public(),
            "agents": (
                self.orchestrator.public_agents() if self.orchestrator else []
            ),
            "guardrails": self.guardrails.public_policy(),
            "approvals": self.approvals.summary(tenant_id=tenant_id),
            "usage": self.usage.summary(),
            "costs": self.costs.summary(),
            "memory": self.memory.summary(),
            "audit": self.audit.summary(),
            "jobs": (
                {
                    "enabled": True,
                    "kinds": self.jobs.kinds(),
                    "worker": self.jobs.worker_status(),
                }
                if self.jobs is not None
                else {"enabled": False, "kinds": [], "worker": {"running": False}}
            ),
            "mcp_external": (
                self.mcp.status()
                if self.mcp is not None
                else {
                    "configured": False,
                    "initialized": False,
                    "servers": [],
                    "tools": [],
                    "tool_count": 0,
                    "errors": {},
                }
            ),
        }

    def mcp_server(self, access: Any) -> MCPServer:
        return MCPServer(self.registry, access=access)

    def supervisor_tool(self) -> Any:
        """Return the chat-callable supervisor tool, or ``None`` offline."""

        if self.orchestrator is None:
            return None
        return build_supervisor_tool(self.orchestrator)

    def consult(
        self,
        query: str,
        *,
        access: Any,
        session_id: str = "",
        specialists: Sequence[str] = (),
        agent: str = "",
    ) -> AgentRun:
        """Run a bounded supervisor consultation for an HTTP caller."""

        if self.orchestrator is None:
            raise RuntimeError("Specialist orchestration is not configured.")
        return self.orchestrator.consult(
            query,
            context=AgentContext(
                access=access,
                session_id=session_id,
                memory=self.memory,
                tools=self.registry,
                providers=self.providers,
            ),
            specialists=specialists,
            agent=agent,
        )

    # -- provider-independent LLM execution --------------------------------
    def complete_llm(
        self,
        task: str,
        messages: Sequence[Mapping[str, str]],
        *,
        access: Any,
        cache_scope: str = "",
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> Dict[str, Any]:
        """Run a budgeted, routed, optionally cached completion for an admin.

        This is the platform-level provider path, not the LangGraph demo chat
        path. Callers must be administrators because an arbitrary prompt can
        consume paid quota. The cache defaults to a per-principal scope so a
        response can never be reused across tenants or users by accident.
        """

        access = ensure_retrieval_access(access)
        if "admin" not in set(access.acl_tags):
            raise PermissionError("administrator role required for LLM tasks")
        if self.llm is None:
            raise RuntimeError("LLM execution is not configured.")
        scope = str(cache_scope or "").strip() or (
            f"{access.tenant_id}:{access.principal_id}"
        )
        result = self.llm.complete(
            task,
            messages,
            cache_scope=scope,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        request_id = uuid.uuid4().hex
        self.usage.record(request_id, result.response)
        self.costs.add(
            task=str(task),
            model=result.response.model,
            input_tokens=result.response.input_tokens,
            output_tokens=result.response.output_tokens,
            cost_usd=result.response.cost_usd,
        )
        public = result.public()
        public["request_id"] = request_id
        public["usage"] = self.usage.summary()
        return public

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

    # -- asynchronous job handlers ----------------------------------------
    def run_evaluation_job(
        self, payload: Mapping[str, Any], context: JobContext
    ) -> Dict[str, Any]:
        """Run the offline evaluation report as a durable job."""

        context.check()
        raw_k = str(payload.get("k") or 4)
        try:
            k = max(1, min(20, int(raw_k)))
        except (TypeError, ValueError):
            k = 4
        context.progress("evaluating retrieval and answer quality")
        report = self.evaluation_report(k=k)
        context.check()
        context.progress("evaluation complete")
        return {
            "report": report,
            "evidence": "offline-local",
            "live": False,
            "k": k,
        }

    def run_ingestion_job(
        self, payload: Mapping[str, Any], context: JobContext
    ) -> Dict[str, Any]:
        """Plan or execute manifest ingestion.

        A dry run performs real loading/chunking against the local manifest and
        records per-document counts without writing to a vector store. A live
        run is only allowed when a configured pgvector store and embedding
        provider were supplied; otherwise the job fails closed rather than
        pretending an index was updated.
        """

        from ..rag.ingest import ingest_manifest

        context.check()
        manifest_path = str(
            payload.get("manifest_path")
            or os.getenv("NEXUS_INGEST_MANIFEST")
            or PROJECT_ROOT / "corpus" / "manifest.yaml"
        )
        dry_run = payload.get("dry_run")
        if dry_run is None:
            dry_run = self.ingestion_store is None
        dry_run = bool(dry_run)
        if not dry_run and (
            self.ingestion_store is None or self.ingestion_embedder is None
        ):
            raise RuntimeError(
                "live ingestion requires a configured pgvector store and "
                "embedding provider; use dry_run=true for local validation"
            )
        context.progress(
            f"{'planning' if dry_run else 'ingesting'} {manifest_path}"
        )
        report = ingest_manifest(
            manifest_path,
            store=self.ingestion_store,
            embedder=self.ingestion_embedder,
            strategy=str(payload.get("strategy") or "recursive"),
            dry_run=dry_run,
            report_dir=payload.get("report_dir"),
        )
        context.check()
        context.progress("ingestion complete")
        return {
            "report": report,
            "manifest_path": manifest_path,
            "evidence": "offline-dry-run" if dry_run else "live-pgvector",
            "live": not dry_run,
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
    mcp_federation: Optional[MCPFederation] = None,
    discover_mcp: bool = True,
    ingestion_store: Any = None,
    ingestion_embedder: Any = None,
    llm_cache_path: Optional[Path] = None,
) -> PlatformServices:
    audit = AuditLog(db_path)
    approvals = ApprovalManager(db_path)
    memory = MemoryStore(db_path)
    jobs = JobManager(db_path, audit=audit)
    guardrails = GuardrailPipeline()
    registry = ToolRegistry(approvals=approvals, audit=audit, guardrails=guardrails)
    if tools:
        registry.register_langchain(tools)
    _register_kb_tool(registry, retriever)
    providers = build_default_registry(allow_live=allow_live)
    router = ModelRouter(providers)
    cache = None
    if os.getenv("NEXUS_LLM_CACHE", "").strip().lower() in {"1", "true", "yes", "on"}:
        if llm_cache_path is not None:
            cache = SQLiteResponseCache(llm_cache_path)
        else:
            cache = InMemoryResponseCache()
    try:
        budget = LLMBudget(
            max_cost_usd=float(os.getenv("NEXUS_LLM_BUDGET_USD") or 0.25),
            max_total_tokens=int(os.getenv("NEXUS_LLM_TOKEN_BUDGET") or 200_000),
            max_latency_ms=float(
                os.getenv("NEXUS_LLM_LATENCY_BUDGET_MS") or 30_000
            ),
        )
    except (TypeError, ValueError):
        budget = LLMBudget()
    llm = LLMExecutor(
        providers,
        router,
        cache=cache,
        budget=budget,
        default_cache_scope=str(os.getenv("NEXUS_LLM_CACHE_SCOPE") or ""),
    )
    orchestrator = None
    if retriever is not None:
        orchestrator = build_default_orchestrator(
            retriever, registry, audit=audit
        )
        orchestrator.agents["knowledge"] = knowledge_agent(retriever)
        _register_supervisor_tool(
            registry, orchestrator, memory=memory, audit=audit
        )
    federation = mcp_federation
    if federation is None and discover_mcp:
        try:
            federation = MCPFederation.from_env(registry=registry, audit=audit)
        except Exception as exc:
            # Invalid/unreachable external configuration must be visible in
            # health/catalog output and must never block local tools.
            federation = MCPFederation(audit=audit)
            federation.errors["configuration"] = (
                f"{type(exc).__name__}: {exc}"
            )
    if federation is None:
        federation = MCPFederation(audit=audit)
    services = PlatformServices(
        registry=registry,
        approvals=approvals,
        audit=audit,
        memory=memory,
        providers=providers,
        router=router,
        guardrails=guardrails,
        llm=llm,
        retriever=retriever,
        orchestrator=orchestrator,
        mcp=federation,
        jobs=jobs,
        ingestion_store=ingestion_store,
        ingestion_embedder=ingestion_embedder,
    )
    jobs.register("evaluation", services.run_evaluation_job)
    jobs.register("ingestion", services.run_ingestion_job)
    # A previous process may have died while a job was running. Mark those
    # records as interrupted so an operator can inspect side effects and retry.
    jobs.recover_stale()
    return services


def _register_supervisor_tool(
    registry: ToolRegistry,
    orchestrator: MultiAgentOrchestrator,
    *,
    memory: MemoryStore,
    audit: AuditLog,
) -> None:
    from .supervisor import TOOL_DESCRIPTION, TOOL_NAME

    def handler(args: Mapping[str, Any], access: Any) -> Any:
        specialists = args.get("specialists") or ()
        if isinstance(specialists, str):
            specialists = [
                part.strip() for part in specialists.split(",") if part.strip()
            ]
        run = orchestrator.consult(
            str(args.get("query") or ""),
            context=AgentContext(
                access=access,
                session_id=str(args.get("session_id") or "platform")[:64],
                memory=memory,
                tools=registry,
            ),
            specialists=tuple(specialists or ()),
        )
        return run.public()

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
                "properties": {
                    "query": {"type": "string"},
                    "specialists": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["query"],
            },
        )
    )


def _register_kb_tool(registry: ToolRegistry, retriever: Any) -> None:
    if retriever is None:
        return
    try:
        from ..rag.tool import TOOL_DESCRIPTION, TOOL_NAME
    except Exception:  # pragma: no cover - import guard only
        return

    def handler(args: Mapping[str, Any], access: Any) -> Any:
        try:
            result = retriever.search(
                str(args.get("query") or ""),
                access=access,
                k=int(args.get("k") or 4),
            )
        except Exception:
            RETRIEVAL_QUERIES.inc({"tool": "knowledge_base", "outcome": "error"})
            raise
        RETRIEVAL_QUERIES.inc({"tool": "knowledge_base", "outcome": "success"})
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
