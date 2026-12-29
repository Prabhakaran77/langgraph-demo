"""Start the browser chat UI for the existing LangGraph support agent.

Usage:
    python web_app.py
    # or, for development with auto-reload:
    uvicorn web_app:app --reload

The agent, Gemini client, FAISS retriever and tools are the exact objects
created by :mod:`tech_support_agent`; this module only adds an HTTP/SSE layer.
"""

from __future__ import annotations

import atexit
import os
from urllib.parse import urlsplit

import tech_support_agent as support_agent
from support_agent.agent_config import AgentConfigStore
from support_agent.agent_kb import AgentKbScope
from support_agent.platform.checkpoint import checkpoint_status, create_checkpointer
from support_agent.platform.deployment import (
    deployment_environment,
    is_non_local_environment,
    validate_auth_configuration,
    validate_persistence_configuration,
)
from support_agent.platform.idempotency import get_operation_ledger
from support_agent.platform.metrics import configure_telemetry
from support_agent.platform.oidc import OIDCAuth, OIDCSettings
from support_agent.platform.services import build_platform_services
from support_agent.rag.access import AccessContextError, RetrievalAccess
from support_agent.rag.agent_kb import AgentKnowledgeRetriever
from support_agent.rag.retrieval import FaissRetriever
from support_agent.tracing import langsmith_status
from support_agent.web import AgentRuntime, create_app

# OIDC is opt-in through explicit environment configuration. Invalid settings
# abort startup instead of silently running with a weaker auth mode.
_oidc_settings = OIDCSettings.from_env()
_oidc_auth = OIDCAuth(_oidc_settings) if _oidc_settings is not None else None
_telemetry = configure_telemetry()
_environment = deployment_environment()
_non_local = is_non_local_environment({"NEXUS_ENV": _environment})


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _local_dev_requested() -> bool:
    """Return whether the trusted local development identity may be used.

    The fallback is only active for a loopback bind unless an operator opts in
    explicitly (for example in the local Docker Compose stack). A deployment
    binding to 0.0.0.0 with no identity provider therefore still fails closed.
    """

    host = (os.getenv("WEB_HOST") or "127.0.0.1").strip().lower()
    raw = os.getenv("NEXUS_LOCAL_DEV")
    if raw is None or not raw.strip():
        return host in {"127.0.0.1", "localhost", "::1", ""}
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _local_dev_explicit() -> bool:
    raw = os.getenv("NEXUS_LOCAL_DEV")
    return bool(raw and raw.strip().lower() in {"1", "true", "yes", "on"})


def _loopback_hostname(value: str) -> bool:
    host = (value or "").strip().lower()
    if not host:
        return False
    if host.startswith("["):
        host = host.split("]", 1)[0].lstrip("[")
    elif host.count(":") == 1:
        host = host.rsplit(":", 1)[0]
    return host in {"127.0.0.1", "localhost", "::1"}


def _loopback_request(request) -> bool:
    """Reject proxy/remote requests when the automatic local fallback is used."""

    if request.headers.get("x-forwarded-for") or request.headers.get("forwarded"):
        return False
    client = getattr(request, "client", None)
    if client is None or not _loopback_hostname(getattr(client, "host", "")):
        return False
    host_header = request.headers.get("host") or ""
    try:
        hostname = urlsplit(f"//{host_header}").hostname or ""
    except ValueError:
        return False
    return _loopback_hostname(hostname)


try:
    local_access = None if _non_local else support_agent.local_access_from_env()
except AccessContextError:
    local_access = None

_auto_local_fallback = False
if (
    not _non_local
    and local_access is None
    and _oidc_auth is None
    and _local_dev_requested()
):
    _local_tags = tuple(
        part.strip()
        for part in (os.getenv("NEXUS_LOCAL_ACL_TAGS") or "employee,admin").split(",")
        if part.strip()
    )
    local_access = RetrievalAccess(
        tenant_id=(os.getenv("NEXUS_LOCAL_TENANT_ID") or "demo").strip(),
        principal_id=(os.getenv("NEXUS_LOCAL_PRINCIPAL_ID") or "local-developer").strip(),
        acl_tags=_local_tags,
    )
    _auto_local_fallback = not _local_dev_explicit()

validate_auth_configuration(
    environment=_environment,
    oidc_configured=_oidc_auth is not None,
    local_dev_explicit=_local_dev_explicit(),
    cookie_secure=(
        _oidc_settings.cookie_secure if _oidc_settings is not None else True
    ),
    allow_http_issuer=(
        _oidc_settings.allow_http_issuer if _oidc_settings is not None else False
    ),
)


def _local_access_resolver(request):
    if not _auto_local_fallback:
        return local_access
    if not _loopback_request(request):
        raise AccessContextError("local development identity requires loopback")
    return local_access

try:
    platform_retriever = FaissRetriever(vectorstore=support_agent.vectorstore)
except Exception:
    platform_retriever = None

# The agent's own knowledge base is a separate document scope with its own
# durable snapshot. It never shares storage or retrieval with RAG Studio.
agent_kb = AgentKbScope()
agent_kb.restore()
agent_kb_retriever = AgentKnowledgeRetriever(
    agent_kb.records_for_index,
    support_agent.embeddings,
)

platform = build_platform_services(
    tools=support_agent.tools,
    retriever=platform_retriever,
    allow_live=_env_flag("ALLOW_LIVE_PROVIDER_CALLS"),
)
_supervisor_tool = platform.supervisor_tool()
_extra_tools = [_supervisor_tool] if _supervisor_tool is not None else []

# Durable execution is enabled by default. An operator can opt out only for a
# local, explicitly ephemeral run; the production container never sets this.
_durable = os.getenv("NEXUS_DURABLE_EXECUTION", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
validate_persistence_configuration(
    environment=_environment,
    durable_execution=_durable,
    durable_sessions=_durable,
)
_checkpointer = create_checkpointer() if _durable else None
_operation_ledger = get_operation_ledger() if _durable else None
_hitl_enabled = _durable and os.getenv("NEXUS_HITL_ENABLED", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
_hitl_tools = tuple(
    part.strip()
    for part in (os.getenv("NEXUS_HITL_TOOLS") or "").split(",")
    if part.strip()
)

# Versioned agent configuration lives in its own SQLite database. Every save
# creates a new immutable version; requests keep the graph they started with.
agent_config = AgentConfigStore()


def build_agent_for_config(config_version, demo_mode: bool = False):
    return support_agent.build_web_agent(
        checkpointer=_checkpointer,
        approval_manager=platform.approvals if _hitl_enabled else None,
        operation_ledger=_operation_ledger,
        hitl_enabled=_hitl_enabled,
        hitl_tools=_hitl_tools or None,
        demo_mode=demo_mode,
        extra_tools=_extra_tools,
        kb_retriever=agent_kb_retriever,
        profile=config_version.profile,
        profile_version=config_version.version,
    )


_initial_config = agent_config.active()
production_agent = build_agent_for_config(_initial_config)

runtime = AgentRuntime(
    production_agent=production_agent,
    demo_agent_factory=(
        lambda: build_agent_for_config(agent_config.active(), demo_mode=True)
    ),
    model_name=str(_initial_config.profile.model),
    tracing_enabled=langsmith_status()["enabled"],
    access_context=None if _oidc_auth is not None else local_access,
    platform=platform,
    checkpointer=_checkpointer,
    checkpointed=_checkpointer is not None,
    environment=_environment,
    agent_kb=agent_kb,
    agent_config=agent_config,
    agent_factory=build_agent_for_config,
)

app = create_app(
    runtime,
    access_resolver=_local_access_resolver if _auto_local_fallback else None,
    default_demo_mode=support_agent.demo_self_correction_requested(),
    durable_sessions=_durable,
    oidc_auth=_oidc_auth,
)

# The job worker is intentionally in-process for the single-instance
# deployment. Claims are transactional, so a dedicated worker service can use
# the same loop later. Operators can disable it with NEXUS_JOBS_WORKER=0 when
# running workers separately.
_jobs_worker_enabled = os.getenv("NEXUS_JOBS_WORKER", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
if _jobs_worker_enabled and platform.jobs is not None:
    platform.jobs.start_worker()
    atexit.register(platform.jobs.stop_worker)


def main() -> None:
    import uvicorn

    host = os.getenv("WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WEB_PORT", "8000"))
    print(f"Acme VPN Support chat UI: http://{host}:{port}")
    print(f"Durable execution: {checkpoint_status(_checkpointer)}")
    if _oidc_auth is not None:
        print("Authentication: OIDC")
    elif local_access is not None:
        print(
            "Authentication: local development identity "
            f"({local_access.principal_id}; acl={','.join(local_access.acl_tags)})"
        )
    else:
        print(
            "Authentication: not configured. API requests will fail closed with 401. "
            "Set OIDC or RETRIEVAL_* environment values."
        )
    print(
        "OpenTelemetry: "
        + (
            f"enabled ({_telemetry.get('exporter')})"
            if _telemetry.get("enabled")
            else f"disabled ({_telemetry.get('reason')})"
        )
    )
    print("Press Ctrl+C to stop.")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
