"""Pydantic AI parity implementation for the M2 common task.

Uses a deterministic ``FunctionModel`` so the experiment measures orchestration
and tool plumbing, not model quality. The same fixture and shared retrieval
function are used by every implementation.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import FunctionModel

from experiments.frameworks.task_contract import (
    CASES,
    Citation,
    TaskResult,
    retrieve,
    route,
)


def _citation_from(content: Any) -> Citation:
    if isinstance(content, dict):
        return Citation(**content)
    if isinstance(content, str):
        return Citation(**json.loads(content))
    raise TypeError(f"unsupported tool result: {type(content)!r}")


def run_case(case: Dict[str, str]) -> TaskResult:
    message = case["message"]
    events: List[str] = []

    def fake_model(messages, info) -> ModelResponse:
        tool_returns = [
            part
            for item in messages
            for part in getattr(item, "parts", [])
            if isinstance(part, ToolReturnPart)
        ]
        if not tool_returns:
            events.append("retrieve")
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "search_vpn_knowledge_base",
                        {"query": message},
                        tool_call_id="call-1",
                    )
                ]
            )

        citation = _citation_from(tool_returns[-1].content)
        action = route(message)
        events.append(f"route:{action}")
        if action == "ask_employee_name":
            answer = (
                "I can help with the disconnects. Please share the employee name "
                "on the account so I can check the right profile."
            )
            events.append("ask_employee_name")
            requires_approval = False
        elif action == "request_approval":
            answer = (
                "Update the VPN client, switch to the nearest gateway, and capture "
                "the client log. If that does not fix it, I can open a support ticket."
            )
            events.extend(["propose_ticket", "request_approval"])
            requires_approval = True
        else:
            answer = (
                "Download the client from the software portal, run the installer as "
                "administrator, sign in with your corporate account, and reboot if "
                "the adapter is not detected."
            )
            events.append("answer")
            requires_approval = False
        events.append("finalize")

        return ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result",
                    {
                        "case_id": case["case_id"],
                        "answer": answer,
                        "citations": [citation.model_dump()],
                        "next_action": action,
                        "requires_approval": requires_approval,
                        "events": list(events),
                    },
                )
            ]
        )

    agent = Agent(
        FunctionModel(fake_model),
        output_type=TaskResult,
        instructions="Run the shared M2 VPN task contract deterministically.",
    )

    @agent.tool_plain
    def search_vpn_knowledge_base(query: str) -> Dict[str, str]:
        """Search the VPN knowledge base and return one supporting passage."""

        citation = retrieve(query)
        return citation.model_dump() if citation else {}

    result = agent.run_sync(message)
    return result.output


def run_all() -> List[TaskResult]:
    return [run_case(case) for case in CASES]


if __name__ == "__main__":
    import json

    print(json.dumps([result.model_dump() for result in run_all()], indent=2))
