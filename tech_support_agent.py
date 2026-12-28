"""Entry point for the autonomous Acme Corp VPN support agent.

The original tools and business rules are preserved, but the single chatbot
loop has been replaced by a planner/executor/evaluator/correction graph. Run:

    python tech_support_agent.py

Set ``LANGCHAIN_TRACING_V2=true``, ``LANGCHAIN_API_KEY`` and
``LANGCHAIN_PROJECT`` to enable optional LangSmith tracing.

Runtime objects (the chat model, embeddings, FAISS vector store, retriever,
tools, bound model, and compiled graph) are created lazily on first use so
importing this module (or importing helpers such as ``_profile_tools``) never
requires provider credentials. Module attributes keep their original names for
backwards compatibility, resolved through PEP 562 ``__getattr__``.
"""

import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional, Sequence

from dotenv import load_dotenv

load_dotenv(override=True)

from support_agent.agent_config import AgentProfile
from support_agent.db import get_db_path
from support_agent.graph import build_agent
from support_agent.improvement import register_prompt_version
from support_agent.observability import (
    TurnTimer,
    log_turn_event,
    new_request_id,
    new_turn_id,
    summarize_tool_records,
    usage_totals,
)
from support_agent.prompts import PROMPT_VERSION, SYSTEM_PROMPT, prompt_set_for_profile
from support_agent.rag import build_runtime_kb_tool
from support_agent.rag.access import (
    AccessContextError,
    RetrievalAccess,
    with_access,
)
from support_agent.rag.settings import RagSettings
from support_agent.state import carry_state
from support_agent.tools import (
    DEFAULT_SUPPORT_TOOLS,
    build_kb_tool,
    check_vpn_user,
    create_support_ticket,
    provision_vpn_user,
    update_ticket,
)
from support_agent.tracing import configure_langsmith, langsmith_status, run_config

if TYPE_CHECKING:  # pragma: no cover - lazy exports resolved via __getattr__
    agent: Any
    llm: Any
    llm_with_tools: Any

# Re-exported for backwards compatibility with the original single-loop demo.
__all__ = [
    "DEFAULT_SUPPORT_TOOLS",
    "SYSTEM_PROMPT",
    "agent",
    "build_demo_agent",
    "build_web_agent",
    "build_kb_tool",
    "check_vpn_user",
    "create_support_ticket",
    "demo_self_correction_requested",
    "llm",
    "llm_with_tools",
    "main",
    "provision_vpn_user",
    "update_ticket",
]

configure_langsmith()

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = get_db_path()

# Gemini chat model settings. Values are resolved when the model is created so
# importing this module has no side effects and respects runtime env changes.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
# Verified working with tool calling + structured output during implementation.
# Override with GEMINI_MODEL if your account prefers another available model.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "minimal").strip()

_UNSET = object()
_lazy_state: dict[str, Any] = {}
_prompt_version_registered = False


def _gemini_api_key() -> Optional[str]:
    return os.getenv("GEMINI_API_KEY") or GEMINI_API_KEY


def _gemini_model() -> str:
    return os.getenv("GEMINI_MODEL") or GEMINI_MODEL


def _gemini_thinking_level() -> str:
    value = os.getenv("GEMINI_THINKING_LEVEL")
    if value is None:
        return GEMINI_THINKING_LEVEL
    return value.strip()


def _lazy_value(name: str, factory):
    value = _lazy_state.get(name, _UNSET)
    if value is _UNSET:
        value = factory()
        _lazy_state[name] = value
    globals().setdefault(name, value)
    return value


def _create_llm() -> Any:
    from langchain_google_genai import ChatGoogleGenerativeAI

    kwargs: dict[str, Any] = {
        "model": _gemini_model(),
        "api_key": _gemini_api_key(),
        "timeout": 60,
        "max_retries": 2,
    }
    # Some newer Gemini models reject "minimal"; set GEMINI_THINKING_LEVEL=""
    # to omit it.
    thinking_level = _gemini_thinking_level()
    if thinking_level:
        kwargs["thinking_level"] = thinking_level
    return ChatGoogleGenerativeAI(**kwargs)


def _get_llm() -> Any:
    return _lazy_value("llm", _create_llm)


def _create_embeddings() -> Any:
    from support_agent.rag.faiss_index import build_runtime_embeddings

    return build_runtime_embeddings(api_key=_gemini_api_key())


def _get_embeddings() -> Any:
    return _lazy_value("embeddings", _create_embeddings)


def _create_vectorstore() -> Any:
    from langchain_community.vectorstores import FAISS

    from support_agent.rag.faiss_index import (
        DEFAULT_EMBEDDING_MODEL,
        index_freshness,
        refresh_faiss_index,
    )

    embeddings = _get_embeddings()
    index_dir = BASE_DIR / "faiss_index"
    manifest_path = BASE_DIR / "corpus" / "manifest.yaml"
    index_stale, index_stale_reason = index_freshness(
        index_dir,
        manifest_path,
        embedding_model=str(
            getattr(embeddings, "model", DEFAULT_EMBEDDING_MODEL)
        ),
    )
    if index_stale:
        auto_refresh = (
            os.getenv("NEXUS_AUTO_REFRESH_KB") or ""
        ).strip().lower() in {"1", "true", "yes", "on"}
        if auto_refresh:
            refresh_faiss_index(
                manifest_path=manifest_path,
                index_dir=index_dir,
                embeddings=embeddings,
            )
        else:
            logging.getLogger(__name__).warning(
                "Knowledge base index is stale: %s Run "
                "`python build_knowledge_base.py` to refresh it.",
                index_stale_reason,
            )
    vectorstore = FAISS.load_local(
        str(index_dir),
        embeddings,
        allow_dangerous_deserialization=True,
    )
    vector_settings = RagSettings.from_env()
    if vector_settings.database_url:
        logging.getLogger(__name__).info(
            "Upload vector storage: PostgreSQL + pgvector configured "
            "(schema=%s, dimension=%s).",
            vector_settings.schema,
            vector_settings.embedding_dim,
        )
    else:
        logging.getLogger(__name__).warning(
            "Upload vector storage: DATABASE_URL is not configured. RAG Studio "
            "upload vectors will be temporary process memory and pgvector "
            "similarity search will be unavailable."
        )
    return vectorstore


def _get_vectorstore() -> Any:
    return _lazy_value("vectorstore", _create_vectorstore)


def _create_retriever() -> Any:
    return _get_vectorstore().as_retriever(search_kwargs={"k": 4})


def _get_retriever() -> Any:
    return _lazy_value("retriever", _create_retriever)


def _create_kb_tool() -> Any:
    # FAISS remains the default. Set RETRIEVAL_BACKEND=pgvector to opt in; a
    # configured FAISS store remains the safe fallback when pgvector is unavailable.
    return build_runtime_kb_tool(_get_vectorstore(), rerank_llm=_get_llm())


def _get_kb_tool() -> Any:
    return _lazy_value("kb_tool", _create_kb_tool)


def _create_tools() -> list[Any]:
    return [_get_kb_tool(), *DEFAULT_SUPPORT_TOOLS]


def _get_tools() -> list[Any]:
    return _lazy_value("tools", _create_tools)


def _create_llm_with_tools() -> Any:
    return _get_llm().bind_tools(_get_tools())


def _get_llm_with_tools() -> Any:
    return _lazy_value("llm_with_tools", _create_llm_with_tools)


def _register_prompt_version() -> None:
    global _prompt_version_registered
    if _prompt_version_registered:
        return
    _prompt_version_registered = True
    try:
        register_prompt_version(
            PROMPT_VERSION,
            {
                "model": _gemini_model(),
                "evaluation_threshold": 80,
                "max_correction_attempts": 2,
                "max_tool_iterations": 6,
                "retriever_k": 4,
            },
            notes="Initial autonomous planner/executor/evaluator/correction configuration.",
        )
    except Exception:
        # Analytics storage must never prevent the agent from starting.
        pass


def _create_agent() -> Any:
    _register_prompt_version()
    llm_instance = _get_llm()
    return build_agent(
        executor_llm=llm_instance,
        planner_llm=llm_instance,
        judge_llm=llm_instance,
        tools=_get_tools(),
    )


def _get_agent() -> Any:
    return _lazy_value("agent", _create_agent)


class _LazyVectorStore:
    """Resolve the FAISS vector store only when retrieval actually uses it."""

    def __init__(self, factory):
        self._factory = factory
        self._resolved: Any = None

    def _resolve(self) -> Any:
        if self._resolved is None:
            self._resolved = self._factory()
        return self._resolved

    def __getattr__(self, name: str) -> Any:
        return getattr(self._resolve(), name)

    def __repr__(self) -> str:
        state = "resolved" if self._resolved is not None else "uninitialized"
        return f"<LazyVectorStore {state}>"


_lazy_vectorstore = _LazyVectorStore(_get_vectorstore)


def _configure_logging() -> None:
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def demo_self_correction_requested(argv: list[str] | None = None) -> bool:
    """Demo mode is off unless the flag or environment variable is set."""

    args = list(sys.argv[1:] if argv is None else argv)
    if "--demo-self-correction" in args:
        return True
    return os.getenv("SUPPORT_DEMO_SELF_CORRECTION", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


# Backwards-compatible private alias used by earlier versions.
_demo_self_correction_requested = demo_self_correction_requested


def local_access_from_env(environ: dict[str, str] | None = None) -> RetrievalAccess:
    """Build the explicit local principal used by the CLI and local web app.

    There is no anonymous or demo fallback. A deployment that authenticates
    users through a real provider replaces this trusted resolver at the web
    boundary and passes the resulting ``RetrievalAccess`` into the graph.
    """

    env = environ if environ is not None else os.environ
    tenant = (env.get("RETRIEVAL_TENANT_ID") or "").strip()
    principal = (env.get("RETRIEVAL_PRINCIPAL_ID") or "").strip()
    tags = tuple(
        part.strip()
        for part in (env.get("RETRIEVAL_ACL_TAGS") or "").split(",")
        if part.strip()
    )
    missing = [
        name
        for name, value in (
            ("RETRIEVAL_TENANT_ID", tenant),
            ("RETRIEVAL_PRINCIPAL_ID", principal),
            ("RETRIEVAL_ACL_TAGS", tags),
        )
        if not value
    ]
    if missing:
        raise AccessContextError(
            "Authenticated retrieval access is required. Set "
            + ", ".join(missing)
            + " to an explicit tenant, principal, and ACL tag list."
        )
    return RetrievalAccess(
        tenant_id=tenant,
        principal_id=principal,
        acl_tags=tags,
    )


def build_demo_agent(**overrides):
    """Build the demo graph that intentionally fails one evaluation first."""

    llm_instance = _get_llm()
    _register_prompt_version()
    kwargs = dict(
        executor_llm=llm_instance,
        planner_llm=llm_instance,
        judge_llm=llm_instance,
        tools=_get_tools(),
        demo_mode=True,
    )
    kwargs.update(overrides)
    return build_agent(**kwargs)


def build_web_agent(
    *,
    checkpointer=None,
    approval_manager=None,
    operation_ledger=None,
    hitl_enabled: bool = False,
    hitl_tools: Sequence[str] | None = None,
    demo_mode: bool = False,
    extra_tools: Sequence[Any] = (),
    kb_retriever: Any = None,
    profile: AgentProfile | None = None,
    profile_version: int = 0,
):
    """Build the durable graph used by the web runtime.

    The CLI keeps the original stateless graph for backwards compatibility and
    short-lived terminal sessions. The web runtime passes an explicit
    checkpoint saver, durable operation ledger and approval manager so a
    restarted process can resume interrupted workflows and cannot repeat a
    sensitive side effect. ``extra_tools`` adds platform tools such as the
    supervisor consultation without changing the CLI tool set.
    ``kb_retriever`` adds the agent's own uploaded-document source.
    ``profile`` selects the configured instructions, tools, knowledge sources,
    and model; without it the original VPN configuration is used unchanged.
    """

    _register_prompt_version()
    if profile is None:
        selected_kb_tool = _get_kb_tool()
        llm_instance = _get_llm()
        if kb_retriever is not None:
            selected_kb_tool = build_runtime_kb_tool(
                _get_vectorstore(),
                extra_retriever=kb_retriever,
                rerank_llm=llm_instance,
            )
        return build_agent(
            executor_llm=llm_instance,
            planner_llm=llm_instance,
            judge_llm=llm_instance,
            tools=[selected_kb_tool, *DEFAULT_SUPPORT_TOOLS, *extra_tools],
            checkpointer=checkpointer,
            approval_manager=approval_manager,
            operation_ledger=operation_ledger,
            hitl_enabled=hitl_enabled,
            hitl_tools=hitl_tools,
            demo_mode=demo_mode,
        )

    selected_llm = build_llm_for_profile(profile)
    selected_tools = [
        *_profile_tools(
            profile, kb_retriever=kb_retriever, rerank_llm=selected_llm
        ),
        *extra_tools,
    ]
    return build_agent(
        executor_llm=selected_llm,
        planner_llm=selected_llm,
        judge_llm=selected_llm,
        tools=selected_tools,
        checkpointer=checkpointer,
        approval_manager=approval_manager,
        operation_ledger=operation_ledger,
        hitl_enabled=hitl_enabled,
        hitl_tools=hitl_tools,
        demo_mode=demo_mode,
        prompt_set=prompt_set_for_profile(profile, config_version=profile_version),
    )


def build_llm_for_profile(profile: AgentProfile) -> Any:
    """Create the chat model for a profile, validating provider support."""

    if profile.provider not in {"google", "gemini"}:
        raise ValueError(
            f"The provider {profile.provider!r} is not implemented in this "
            "deployment; only the Google Gemini chat integration is available."
        )
    from langchain_google_genai import ChatGoogleGenerativeAI

    kwargs: dict[str, Any] = {
        "model": profile.model or _gemini_model(),
        "api_key": _gemini_api_key(),
        "timeout": 60,
        "max_retries": 2,
    }
    if profile.temperature is not None:
        kwargs["temperature"] = float(profile.temperature)
    if profile.max_output_tokens is not None:
        kwargs["max_output_tokens"] = int(profile.max_output_tokens)
    thinking_level = _gemini_thinking_level()
    if thinking_level:
        kwargs["thinking_level"] = thinking_level
    return ChatGoogleGenerativeAI(**kwargs)


def _profile_tools(
    profile: AgentProfile,
    *,
    kb_retriever: Any = None,
    rerank_llm: Any = None,
) -> list[Any]:
    """Select implemented tools for a profile.

    Tool enablement never bypasses the tools' own authorization, validation,
    consent checks, or the graph's business-rule guards.
    """

    enabled = set(profile.enabled_tools)
    selected: list[Any] = []
    if profile.use_knowledge and "search_vpn_knowledge_base" in enabled:
        sources = set(profile.knowledge_sources)
        if sources == {"agent_documents"}:
            if kb_retriever is None:
                raise ValueError(
                    "Agent knowledge-base retrieval is not configured for this runtime."
                )
            selected.append(build_kb_tool(kb_retriever, k=RagSettings.from_env().k))
        else:
            settings = RagSettings.from_env()
            configured_rerank_llm = rerank_llm
            if (
                configured_rerank_llm is None
                and settings.rerank_enabled
                and settings.rerank_strategy == "llm"
            ):
                configured_rerank_llm = _get_llm()
            selected.append(
                build_runtime_kb_tool(
                    _lazy_vectorstore,
                    settings=settings,
                    extra_retriever=(
                        kb_retriever if "agent_documents" in sources else None
                    ),
                    rerank_llm=configured_rerank_llm,
                )
            )
    if profile.use_tools:
        for tool in DEFAULT_SUPPORT_TOOLS:
            if tool.name in enabled:
                selected.append(tool)
    return selected


def main() -> None:
    _configure_logging()
    tracing = langsmith_status()
    demo_mode = demo_self_correction_requested()
    try:
        access = local_access_from_env()
    except AccessContextError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    runnable = _get_agent()
    if demo_mode:
        runnable = build_demo_agent()
    print("Autonomous VPN support agent ready. Type 'quit' to exit.")
    if demo_mode:
        print(
            "Demo self-correction is ON. The first executor attempt uses the "
            "temporary wrong prompt and does not call tools. The evaluator "
            "rejects the unsupported active-account claim, then the retry uses "
            "the production executor prompt. An invalid Gemini key does not "
            "skip that correction."
        )
    print(f"Gemini model: {_gemini_model()}")
    print(
        "Retrieval access: "
        f"tenant={access.tenant_id} principal={access.principal_id} "
        f"acl={','.join(access.acl_tags)}"
    )
    if tracing["enabled"]:
        print(f"LangSmith tracing enabled (project: {tracing['project']}).")
    else:
        print("LangSmith tracing disabled (set LANGCHAIN_TRACING_V2=true to enable).")
    print()

    state = {"messages": []}
    request_id = new_request_id()
    while True:
        try:
            user_input = input("You: ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if user_input.strip().lower() in ("quit", "exit"):
            break
        from langchain_core.callbacks import UsageMetadataCallbackHandler
        from langchain_core.messages import HumanMessage

        turn_id = new_turn_id()
        timer = TurnTimer()
        usage = UsageMetadataCallbackHandler()
        state["messages"] = list(state.get("messages") or []) + [
            HumanMessage(content=user_input)
        ]
        result = runnable.invoke(
            state,
            config=with_access(
                run_config(
                    run_name="vpn-support-cli",
                    request_id=request_id,
                    turn_id=turn_id,
                    callbacks=[usage],
                ),
                access,
            ),
        )
        state = carry_state(result)
        response = result.get("final_response") or (
            result["messages"][-1].text if result.get("messages") else ""
        )
        turn_records = [
            record
            for record in result.get("tool_results") or []
            if record.get("turn_id") == result.get("current_turn")
        ]
        log_turn_event(
            request_id=request_id,
            turn_id=turn_id,
            session_id="cli",
            status=str(result.get("execution_status") or "unknown"),
            latency_ms=timer.elapsed_ms,
            model=_gemini_model(),
            tool_calls=summarize_tool_records(turn_records)["calls"],
            score=(result.get("evaluation") or {}).get("score"),
            tokens=usage_totals(usage.usage_metadata),
            error=result.get("error") or None,
        )
        print("Agent:", response, "\n")


_LAZY_FACTORIES = {
    "agent": _get_agent,
    "embeddings": _get_embeddings,
    "kb_tool": _get_kb_tool,
    "llm": _get_llm,
    "llm_with_tools": _get_llm_with_tools,
    "retriever": _get_retriever,
    "tools": _get_tools,
    "vectorstore": _get_vectorstore,
}


def __getattr__(name: str) -> Any:
    factory = _LAZY_FACTORIES.get(name)
    if factory is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = factory()
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_FACTORIES))


if __name__ == "__main__":
    main()
