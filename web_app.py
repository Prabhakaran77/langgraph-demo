"""Start the browser chat UI for the existing LangGraph support agent.

Usage:
    python web_app.py
    # or, for development with auto-reload:
    uvicorn web_app:app --reload

The agent, Gemini client, FAISS retriever and tools are the exact objects
created by :mod:`tech_support_agent`; this module only adds an HTTP/SSE layer.
"""

from __future__ import annotations

import os

import tech_support_agent as support_agent
from support_agent.platform.services import build_platform_services
from support_agent.rag.access import AccessContextError
from support_agent.rag.retrieval import FaissRetriever
from support_agent.tracing import langsmith_status
from support_agent.web import AgentRuntime, create_app

try:
    local_access = support_agent.local_access_from_env()
except AccessContextError:
    local_access = None

try:
    platform_retriever = FaissRetriever(vectorstore=support_agent.vectorstore)
except Exception:
    platform_retriever = None

platform = build_platform_services(
    tools=support_agent.tools,
    retriever=platform_retriever,
)

runtime = AgentRuntime(
    production_agent=support_agent.agent,
    demo_agent_factory=support_agent.build_demo_agent,
    model_name=support_agent.GEMINI_MODEL,
    tracing_enabled=langsmith_status()["enabled"],
    access_context=local_access,
    platform=platform,
)

app = create_app(
    runtime,
    default_demo_mode=support_agent.demo_self_correction_requested(),
)


def main() -> None:
    import uvicorn

    host = os.getenv("WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WEB_PORT", "8000"))
    print(f"Acme VPN Support chat UI: http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
