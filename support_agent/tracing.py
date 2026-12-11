"""Optional LangSmith tracing helpers.

LangChain/LangGraph automatically emit traces when ``LANGCHAIN_TRACING_V2`` is
enabled. This module only validates/derives configuration and adds useful
metadata to the currently active run. Every helper is a no-op when tracing is
not configured, so the agent works fully offline.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

from langchain_core.runnables import RunnableConfig

LOGGER = logging.getLogger(__name__)
DEFAULT_PROJECT = "vpn-support-agent"


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def langsmith_status() -> Dict[str, Any]:
    return {
        "enabled": _env_flag("LANGCHAIN_TRACING_V2"),
        "api_key_configured": bool(os.getenv("LANGCHAIN_API_KEY")),
        "project": os.getenv("LANGCHAIN_PROJECT", DEFAULT_PROJECT),
    }


def configure_langsmith() -> Dict[str, Any]:
    """Normalize optional LangSmith environment variables.

    We never enable tracing implicitly and never fail when the key is absent.
    """

    status = langsmith_status()
    if status["enabled"]:
        os.environ.setdefault("LANGCHAIN_PROJECT", DEFAULT_PROJECT)
        if not status["api_key_configured"]:
            LOGGER.warning(
                "LANGCHAIN_TRACING_V2 is enabled but LANGCHAIN_API_KEY is missing; "
                "tracing will be skipped by LangChain."
            )
    return langsmith_status()


def run_config(
    run_name: str = "vpn-support-agent",
    *,
    recursion_limit: int = 60,
    callbacks: Optional[List[Any]] = None,
    **metadata: Any,
) -> RunnableConfig:
    """Build a consistent run config used by the CLI, web, and tests."""

    status = langsmith_status()
    config: RunnableConfig = {
        "run_name": run_name,
        "recursion_limit": recursion_limit,
        "tags": ["vpn-support", "autonomous-agent"],
        "metadata": {
            "langsmith_configured": status["enabled"],
            "langsmith_project": status["project"],
            "prompt_version": _prompt_version(),
            **metadata,
        },
    }
    if callbacks:
        config["callbacks"] = list(callbacks)
    return config


def _prompt_version() -> str:
    try:
        from .prompts import PROMPT_VERSION

        return PROMPT_VERSION
    except Exception:  # pragma: no cover - defensive import guard
        return "unknown"


def annotate_run(**metadata: Any) -> None:
    """Attach metadata to the active LangSmith run, if one exists."""

    if not _env_flag("LANGCHAIN_TRACING_V2"):
        return
    try:
        from langsmith.run_helpers import get_current_run_tree

        run_tree: Optional[Any] = get_current_run_tree()
        if run_tree is not None:
            run_tree.add_metadata({k: v for k, v in metadata.items() if v is not None})
    except Exception as exc:  # pragma: no cover - tracing must never break the app
        LOGGER.debug("Unable to annotate LangSmith run: %s", exc)
