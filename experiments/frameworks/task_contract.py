"""Shared M2 framework-parity contract.

The contract is deliberately deterministic: every framework receives the same
three fixtures, the same keyword retriever, and the same routing rules. This
isolates orchestration, state, tools, events, and packaging from model quality,
which is measured separately in E-01 and M9.

It is not a replacement for the production VPN agent. It is a small, frozen
task that every framework can run offline.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

NextAction = Literal["answer", "ask_employee_name", "request_approval"]

KB: List[Dict[str, str]] = [
    {
        "id": "kb-vpn-disconnect",
        "title": "VPN disconnects repeatedly",
        "text": (
            "If the VPN disconnects repeatedly, update the client, switch to the "
            "nearest gateway, and capture the client log before opening a ticket. "
            "Repeated failures on the same account usually need a support ticket."
        ),
        "source": "vpn-guide.md#disconnects",
    },
    {
        "id": "kb-vpn-install-windows",
        "title": "Install the VPN on Windows",
        "text": (
            "Download the VPN client from the software portal, run the installer "
            "as administrator, sign in with your corporate account, and reboot if "
            "the adapter is not detected."
        ),
        "source": "vpn-guide.md#install-windows",
    },
    {
        "id": "kb-vpn-account",
        "title": "VPN account status",
        "text": (
            "Active employees can use the VPN. Inactive or locked accounts must be "
            "checked before provisioning or reactivation."
        ),
        "source": "vpn-guide.md#account-status",
    },
]

CASES: List[Dict[str, str]] = [
    {
        "case_id": "disconnect-with-name",
        "message": "My VPN keeps disconnecting. My name is Alice Johnson.",
        "expected_next_action": "request_approval",
        "expected_source": "vpn-guide.md#disconnects",
        "expects_ticket_proposal": "true",
    },
    {
        "case_id": "missing-name",
        "message": "My VPN keeps disconnecting.",
        "expected_next_action": "ask_employee_name",
        "expected_source": "vpn-guide.md#disconnects",
        "expects_ticket_proposal": "false",
    },
    {
        "case_id": "install-windows",
        "message": "How do I install the VPN on Windows?",
        "expected_next_action": "answer",
        "expected_source": "vpn-guide.md#install-windows",
        "expects_ticket_proposal": "false",
    },
]


class Citation(BaseModel):
    source: str
    title: str
    snippet: str


class TaskResult(BaseModel):
    case_id: str
    answer: str
    citations: List[Citation] = Field(default_factory=list)
    next_action: NextAction
    requires_approval: bool = False
    events: List[str] = Field(default_factory=list)


def retrieve(message: str) -> Optional[Citation]:
    """Return the highest-scoring KB passage using a transparent lexical score.

    The score ignores stopwords, matches token prefixes (so ``disconnecting``
    matches ``disconnects``), and weights title terms. It is deliberately simple
    and identical for every framework so the comparison isolates orchestration.
    """

    query_tokens = set(_content_tokens(message))
    best: Optional[Dict[str, Any]] = None
    best_score = 0
    for entry in KB:
        title_tokens = set(_content_tokens(entry["title"]))
        body_tokens = set(_content_tokens(entry["text"]))
        score = 0
        for token in query_tokens:
            if _matches(token, title_tokens):
                score += 3
            elif _matches(token, body_tokens):
                score += 1
        if score > best_score:
            best = entry
            best_score = score
    if best is None:
        return None
    return Citation(
        source=best["source"],
        title=best["title"],
        snippet=best["text"],
    )


def route(message: str) -> NextAction:
    """Deterministic routing shared by every implementation."""

    lowered = message.casefold()
    if any(word in lowered for word in ("install", "download", "setup")):
        return "answer"
    if "disconnect" in lowered:
        if detect_employee_name(message):
            return "request_approval"
        return "ask_employee_name"
    return "answer"


def detect_employee_name(message: str) -> Optional[str]:
    match = re.search(
        r"\b(?:my name is|i am|i'm|this is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b",
        message,
        re.IGNORECASE,
    )
    return match.group(1).strip() if match else None


def expected_result(case: Dict[str, str]) -> Dict[str, Any]:
    return {
        "case_id": case["case_id"],
        "next_action": case["expected_next_action"],
        "expected_source": case["expected_source"],
        "requires_approval": case["expected_next_action"] == "request_approval",
    }


def validate_result(result: TaskResult, case: Dict[str, str]) -> List[str]:
    """Return a list of contract violations; empty means the case passed."""

    failures: List[str] = []
    if result.case_id != case["case_id"]:
        failures.append(f"case_id mismatch: {result.case_id}")
    if result.next_action != case["expected_next_action"]:
        failures.append(
            f"next_action={result.next_action} expected={case['expected_next_action']}"
        )
    if not any(c.source == case["expected_source"] for c in result.citations):
        failures.append(f"missing citation {case['expected_source']}")
    if result.requires_approval != (case["expected_next_action"] == "request_approval"):
        failures.append("requires_approval does not match next_action")
    if not result.answer.strip():
        failures.append("empty answer")
    if not result.events:
        failures.append("no activity events")
    if case["expects_ticket_proposal"] == "true":
        if not any(event in {"propose_ticket", "request_approval"} for event in result.events):
            failures.append("no ticket proposal event")
    if case["expects_ticket_proposal"] == "false":
        if "create_ticket" in result.events:
            failures.append("unexpected ticket creation")
    return failures


def count_code_lines(path: Path) -> int:
    """Count non-blank, non-comment lines as a rough LOC comparison."""

    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        count += 1
    return count


def _tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "before", "by", "can", "do",
    "for", "from", "how", "i", "if", "in", "is", "it", "my", "not", "of", "on",
    "or", "please", "the", "to", "with", "your", "you", "keeps",
}


def _content_tokens(text: str) -> List[str]:
    return [
        token for token in _tokens(text)
        if len(token) > 2 and token not in STOPWORDS
    ]


def _matches(token: str, candidates: set[str]) -> bool:
    prefix = token[:6]
    return any(candidate.startswith(prefix) or prefix.startswith(candidate[:6]) for candidate in candidates)
