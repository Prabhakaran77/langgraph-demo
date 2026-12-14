"""Unit tests for the typed tool contract and execution policy."""

from __future__ import annotations

import time
from typing import Any

import pytest
from pydantic import ValidationError

from support_agent.rag.access import (
    AccessContextError,
    RetrievalAuthorizationError,
    RetrievalConfigurationError,
    RetrievalPermanentError,
    RetrievalProgrammingError,
    RetrievalSchemaError,
    RetrievalTimeoutError,
    RetrievalTransientError,
    RetrievalValidationError,
)
from support_agent.tool_contract import (
    ErrorCategory,
    ToolKind,
    ToolPolicy,
    classify_exception,
    execute_tool,
    tool_policy,
    validate_tool_results,
)


class FakeTool:
    """Minimal tool with configurable failures for policy tests."""

    def __init__(
        self,
        name: str,
        *,
        failures: int = 0,
        error: BaseException | None = None,
        value: str = "ok",
    ) -> None:
        self.name = name
        self.failures = failures
        self.error = error or ConnectionError("connection reset by peer")
        self.value = value
        self.calls = 0

    def invoke(self, args: dict[str, Any]) -> str:
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error
        return self.value


class SlowTool:
    name = "search_vpn_knowledge_base"

    def invoke(self, args: dict[str, Any]) -> str:
        time.sleep(0.08)
        return "too late"


def test_tool_policy_classifies_read_only_and_side_effect_tools() -> None:
    search = tool_policy("search_vpn_knowledge_base")
    assert search.kind is ToolKind.READ_ONLY
    assert search.max_retries == 1
    assert search.requires_consent is False

    ticket = tool_policy("create_support_ticket")
    assert ticket.kind is ToolKind.SIDE_EFFECT
    assert ticket.max_retries == 0
    assert ticket.requires_consent is False

    status = tool_policy("check_vpn_user")
    assert status.kind is ToolKind.SIDE_EFFECT
    assert status.requires_consent is True

    custom = tool_policy("custom_test_tool")
    assert custom.kind is ToolKind.READ_ONLY
    assert custom.max_retries == 0


def test_read_only_tool_retries_a_transient_failure() -> None:
    tool = FakeTool("search_vpn_knowledge_base", failures=1)

    run = execute_tool(tool, {"query": "install VPN"})

    assert run.success is True
    assert run.attempts == 2
    assert run.kind is ToolKind.READ_ONLY
    assert run.value == "ok"
    assert tool.calls == 2


def test_side_effect_tool_is_never_retried() -> None:
    tool = FakeTool("create_support_ticket", failures=1)

    run = execute_tool(tool, {"employee_name": "Alice Johnson"})

    assert run.success is False
    assert run.attempts == 1
    assert run.kind is ToolKind.SIDE_EFFECT
    assert run.category is ErrorCategory.TRANSIENT
    assert tool.calls == 1


def test_timeout_is_classified_and_bounded() -> None:
    policy = ToolPolicy(
        name="search_vpn_knowledge_base",
        kind=ToolKind.READ_ONLY,
        timeout_seconds=0.01,
        max_retries=0,
    )

    run = execute_tool(SlowTool(), {"query": "slow"}, policy=policy)

    assert run.success is False
    assert run.timed_out is True
    assert run.category is ErrorCategory.TIMEOUT
    assert run.attempts == 1
    assert run.uncertain is False


class SlowSideEffectTool:
    name = "create_support_ticket"

    def __init__(self) -> None:
        self.calls = 0

    def invoke(self, args: dict[str, Any]) -> str:
        self.calls += 1
        time.sleep(0.08)
        return "T-100"


def test_side_effect_timeout_is_uncertain_and_never_retried() -> None:
    tool = SlowSideEffectTool()
    policy = ToolPolicy(
        name="create_support_ticket",
        kind=ToolKind.SIDE_EFFECT,
        timeout_seconds=0.01,
        max_retries=3,
    )

    run = execute_tool(tool, {"employee_name": "Alice"}, policy=policy)

    assert run.success is False
    assert run.timed_out is True
    assert run.uncertain is True
    assert run.category is ErrorCategory.TIMEOUT
    assert run.attempts == 1
    assert tool.calls == 1


def test_side_effect_policy_never_retries_even_when_permissive() -> None:
    tool = FakeTool("provision_vpn_user", failures=1)
    policy = ToolPolicy(
        name="provision_vpn_user",
        kind=ToolKind.SIDE_EFFECT,
        timeout_seconds=5.0,
        max_retries=5,
    )

    run = execute_tool(tool, {"employee_name": "Alice"}, policy=policy)

    assert run.success is False
    assert run.uncertain is False
    assert run.attempts == 1
    assert tool.calls == 1


@pytest.mark.parametrize(
    ("error", "category"),
    [
        (TimeoutError("too slow"), ErrorCategory.TIMEOUT),
        (PermissionError("forbidden"), ErrorCategory.PERMISSION),
        (ValueError("bad argument"), ErrorCategory.VALIDATION),
        (FileNotFoundError("no ticket"), ErrorCategory.NOT_FOUND),
        (RuntimeError("connection refused"), ErrorCategory.TRANSIENT),
        (RuntimeError("unexpected"), ErrorCategory.INTERNAL),
        (AccessContextError("missing"), ErrorCategory.PERMISSION),
        (RetrievalAuthorizationError("denied"), ErrorCategory.PERMISSION),
        (RetrievalPermanentError("denied"), ErrorCategory.PERMISSION),
        (RetrievalValidationError("bad"), ErrorCategory.VALIDATION),
        (RetrievalTransientError("temporary"), ErrorCategory.TRANSIENT),
        (RetrievalTimeoutError("slow"), ErrorCategory.TIMEOUT),
        (RetrievalConfigurationError("config"), ErrorCategory.INTERNAL),
        (RetrievalSchemaError("schema"), ErrorCategory.INTERNAL),
        (RetrievalProgrammingError("bug"), ErrorCategory.INTERNAL),
    ],
)
def test_classify_exception_returns_stable_categories(
    error: BaseException, category: ErrorCategory
) -> None:
    assert classify_exception(error) is category


def test_validate_tool_results_accepts_public_records() -> None:
    records = [
        {
            "tool": "search_vpn_knowledge_base",
            "success": True,
            "args": {"query": "VPN"},
            "result": "answer",
            "attempts": 1,
        }
    ]

    validated = validate_tool_results(records)

    assert validated[0].tool == "search_vpn_knowledge_base"
    assert validated[0].success is True
    assert validated[0].attempts == 1


def test_validate_tool_results_rejects_incomplete_records() -> None:
    with pytest.raises(ValidationError):
        validate_tool_results([{"tool": "search_vpn_knowledge_base"}])
