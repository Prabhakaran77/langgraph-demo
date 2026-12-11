"""LangGraph parity implementation for the M2 common task.

This is intentionally small: it proves the framework can express the shared
contract (retrieve -> route -> ask/propose/answer -> structured result) without
depending on a live model. The production graph in ``support_agent/graph.py``
remains the real baseline.
"""

from __future__ import annotations

from typing import Dict, List, TypedDict

from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from experiments.frameworks.task_contract import (
    CASES,
    Citation,
    TaskResult,
    retrieve,
    route,
)


class ParityState(TypedDict, total=False):
    case_id: str
    message: str
    answer: str
    citations: List[Citation]
    next_action: str
    requires_approval: bool
    events: List[str]


@tool
def search_vpn_knowledge_base(query: str) -> Dict[str, str]:
    """Search the VPN knowledge base and return one supporting passage."""

    citation = retrieve(query)
    if citation is None:
        return {}
    return citation.model_dump()


def retrieve_node(state: ParityState) -> Dict[str, object]:
    result = search_vpn_knowledge_base.invoke({"query": state["message"]})
    citation = Citation(**result) if result else None
    return {
        "citations": [citation] if citation else [],
        "events": state.get("events", []) + ["retrieve"],
    }


def route_node(state: ParityState) -> Dict[str, object]:
    action = route(state["message"])
    return {
        "next_action": action,
        "events": state.get("events", []) + [f"route:{action}"],
    }


def ask_name_node(state: ParityState) -> Dict[str, object]:
    return {
        "answer": (
            "I can help with the disconnects. Please share the employee name on "
            "the account so I can check the right profile."
        ),
        "events": state.get("events", []) + ["ask_employee_name"],
    }


def propose_ticket_node(state: ParityState) -> Dict[str, object]:
    return {
        "answer": (
            "Update the VPN client, switch to the nearest gateway, and capture the "
            "client log. If that does not fix it, I can open a support ticket."
        ),
        "requires_approval": True,
        "events": state.get("events", []) + ["propose_ticket", "request_approval"],
    }


def answer_node(state: ParityState) -> Dict[str, object]:
    return {
        "answer": (
            "Download the client from the software portal, run the installer as "
            "administrator, sign in with your corporate account, and reboot if the "
            "adapter is not detected."
        ),
        "events": state.get("events", []) + ["answer"],
    }


def finalize_node(state: ParityState) -> Dict[str, object]:
    return {"events": state.get("events", []) + ["finalize"]}


def build_parity_graph():
    builder = StateGraph(ParityState)
    builder.add_node("retrieve", retrieve_node)
    builder.add_node("route", route_node)
    builder.add_node("ask_name", ask_name_node)
    builder.add_node("propose_ticket", propose_ticket_node)
    builder.add_node("answer", answer_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "retrieve")
    builder.add_edge("retrieve", "route")
    builder.add_conditional_edges(
        "route",
        lambda state: state["next_action"],
        {
            "ask_employee_name": "ask_name",
            "request_approval": "propose_ticket",
            "answer": "answer",
        },
    )
    builder.add_edge("ask_name", "finalize")
    builder.add_edge("propose_ticket", "finalize")
    builder.add_edge("answer", "finalize")
    builder.add_edge("finalize", END)
    return builder.compile()


GRAPH = build_parity_graph()


def run_case(case: Dict[str, str]) -> TaskResult:
    state = GRAPH.invoke(
        {
            "case_id": case["case_id"],
            "message": case["message"],
            "citations": [],
            "events": [],
        }
    )
    return TaskResult(
        case_id=state["case_id"],
        answer=state["answer"],
        citations=state.get("citations") or [],
        next_action=state["next_action"],
        requires_approval=bool(state.get("requires_approval")),
        events=state.get("events") or [],
    )


def run_all() -> List[TaskResult]:
    return [run_case(case) for case in CASES]


if __name__ == "__main__":
    import json

    print(json.dumps([result.model_dump() for result in run_all()], indent=2))
