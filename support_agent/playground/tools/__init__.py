"""Registry of the individual NEXUS Studio tool modules."""

from __future__ import annotations

from typing import Any, Dict, List

from . import (
    analytics,
    evaluation,
    infrastructure,
    llm,
    memory,
    query_transformation,
    rag,
    rag_evaluation,
    security,
    tool_explorer,
    tracing,
    workflow,
)

TOOL_MODULES: Dict[str, Any] = {
    rag.LAB_ID: rag,
    workflow.LAB_ID: workflow,
    tool_explorer.LAB_ID: tool_explorer,
    llm.LAB_ID: llm,
    memory.LAB_ID: memory,
    security.LAB_ID: security,
    evaluation.LAB_ID: evaluation,
    tracing.LAB_ID: tracing,
    infrastructure.LAB_ID: infrastructure,
    analytics.LAB_ID: analytics,
    query_transformation.LAB_ID: query_transformation,
    rag_evaluation.LAB_ID: rag_evaluation,
}

TOOL_ORDER = tuple(TOOL_MODULES.keys())


def tool_ids() -> List[str]:
    return list(TOOL_ORDER)


def get_tool_module(tool_id: str) -> Any:
    return TOOL_MODULES.get(str(tool_id or ""))


def all_tool_meta() -> List[Dict[str, Any]]:
    return [dict(TOOL_MODULES[tool_id].LAB_META) for tool_id in TOOL_ORDER]
