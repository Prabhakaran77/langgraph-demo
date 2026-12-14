"""LlamaIndex Workflow parity implementation for the M2 common task.

The workflow uses explicit events and steps, a ``FunctionTool`` for retrieval,
and a deterministic routing branch. No LLM is called; this isolates the
framework's orchestration and event model from model quality.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from llama_index.core.tools import FunctionTool
from llama_index.core.workflow import Event, StartEvent, StopEvent, Workflow, step

from experiments.frameworks.task_contract import (
    CASES,
    Citation,
    TaskResult,
    retrieve,
    route,
)

SEARCH_TOOL = FunctionTool.from_defaults(
    fn=lambda query: (
        citation.model_dump() if (citation := retrieve(query)) else {}
    ),
    name="search_vpn_knowledge_base",
    description="Search the VPN knowledge base and return one supporting passage.",
)


class RouteEvent(Event):
    case_id: str
    message: str
    citation: Dict[str, str]
    events: List[str]


class AskNameEvent(Event):
    case_id: str
    message: str
    citation: Dict[str, str]
    events: List[str]


class ProposeTicketEvent(Event):
    case_id: str
    message: str
    citation: Dict[str, str]
    events: List[str]


class AnswerEvent(Event):
    case_id: str
    message: str
    citation: Dict[str, str]
    events: List[str]


def _result(
    case_id: str,
    answer: str,
    citation: Dict[str, str],
    next_action: str,
    requires_approval: bool,
    events: List[str],
) -> TaskResult:
    return TaskResult(
        case_id=case_id,
        answer=answer,
        citations=[Citation(**citation)],
        next_action=next_action,
        requires_approval=requires_approval,
        events=events + ["finalize"],
    )


class ParityWorkflow(Workflow):
    @step
    async def retrieve_step(self, ev: StartEvent) -> RouteEvent:
        message = str(ev.message)
        case_id = str(ev.case_id)
        output = SEARCH_TOOL.call(query=message)
        citation = output.raw_output or {}
        return RouteEvent(
            case_id=case_id,
            message=message,
            citation=citation,
            events=["retrieve"],
        )

    @step
    async def route_step(
        self, ev: RouteEvent
    ) -> AskNameEvent | ProposeTicketEvent | AnswerEvent:
        action = route(ev.message)
        events = ev.events + [f"route:{action}"]
        if action == "ask_employee_name":
            return AskNameEvent(
                case_id=ev.case_id,
                message=ev.message,
                citation=ev.citation,
                events=events,
            )
        if action == "request_approval":
            return ProposeTicketEvent(
                case_id=ev.case_id,
                message=ev.message,
                citation=ev.citation,
                events=events,
            )
        return AnswerEvent(
            case_id=ev.case_id,
            message=ev.message,
            citation=ev.citation,
            events=events,
        )

    @step
    async def ask_name(self, ev: AskNameEvent) -> StopEvent:
        answer = (
            "I can help with the disconnects. Please share the employee name on "
            "the account so I can check the right profile."
        )
        return StopEvent(
            result=_result(
                ev.case_id,
                answer,
                ev.citation,
                "ask_employee_name",
                False,
                ev.events + ["ask_employee_name"],
            )
        )

    @step
    async def propose_ticket(self, ev: ProposeTicketEvent) -> StopEvent:
        answer = (
            "Update the VPN client, switch to the nearest gateway, and capture the "
            "client log. If that does not fix it, I can open a support ticket."
        )
        return StopEvent(
            result=_result(
                ev.case_id,
                answer,
                ev.citation,
                "request_approval",
                True,
                ev.events + ["propose_ticket", "request_approval"],
            )
        )

    @step
    async def answer_question(self, ev: AnswerEvent) -> StopEvent:
        answer = (
            "Download the client from the software portal, run the installer as "
            "administrator, sign in with your corporate account, and reboot if the "
            "adapter is not detected."
        )
        return StopEvent(
            result=_result(
                ev.case_id,
                answer,
                ev.citation,
                "answer",
                False,
                ev.events + ["answer"],
            )
        )


def run_case(case: Dict[str, str]) -> TaskResult:
    async def _run() -> TaskResult:
        workflow = ParityWorkflow(timeout=10)
        handler = workflow.run(case_id=case["case_id"], message=case["message"])
        return await handler

    return asyncio.run(_run())


def run_all() -> List[TaskResult]:
    return [run_case(case) for case in CASES]


if __name__ == "__main__":
    import json

    print(json.dumps([result.model_dump() for result in run_all()], indent=2))
