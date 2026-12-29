"""Registry of the six AI Engineering Playground labs."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from . import (
    agent_engineering,
    evaluation_optimization,
    infrastructure_performance,
    llm_internals,
    memory_knowledge,
    rag_engineering,
)

LAB_MODULES: Dict[str, Any] = {
    llm_internals.LAB_ID: llm_internals,
    rag_engineering.LAB_ID: rag_engineering,
    agent_engineering.LAB_ID: agent_engineering,
    evaluation_optimization.LAB_ID: evaluation_optimization,
    memory_knowledge.LAB_ID: memory_knowledge,
    infrastructure_performance.LAB_ID: infrastructure_performance,
}

LAB_ORDER = tuple(LAB_MODULES.keys())


def lab_ids() -> List[str]:
    return list(LAB_ORDER)


def get_lab_module(lab_id: str) -> Any:
    return LAB_MODULES.get(str(lab_id or ""))


def lab_meta(lab_id: str) -> Mapping[str, Any]:
    module = LAB_MODULES[str(lab_id)]
    return module.LAB_META


def all_lab_meta() -> List[Dict[str, Any]]:
    return [dict(LAB_MODULES[lab_id].LAB_META) for lab_id in LAB_ORDER]
