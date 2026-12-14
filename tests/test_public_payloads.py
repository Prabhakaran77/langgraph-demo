"""Unit tests for the public payload projector."""

from __future__ import annotations

import json

from support_agent.activity import activity_from_timeline
from support_agent.public_payloads import (
    CONTRACT_VERSION,
    PublicContext,
    project_approval_request,
    project_approvals,
    project_assistant,
    project_citations,
    project_evaluation,
    project_history_turn,
    project_plan,
    project_tool,
    project_tool_timeline,
    protect_text,
)

FULL_CONTENT = (
    "Internal runbook paragraph that must stay model-facing. " * 4
    + "SENTINEL-FULL-CONTEXT-DO-NOT-EXPOSE"
)
SECRET = "SENTINEL-FULL-CONTEXT-DO-NOT-EXPOSE"


def _kb_record(**overrides):
    record = {
        "tool": "search_vpn_knowledge_base",
        "args": {"query": "install VPN", "tenant_id": "demo"},
        "result": FULL_CONTENT,
        "success": True,
        "blocked": False,
        "skipped_duplicate": False,
        "timestamp": "2026-12-12T00:00:00+00:00",
        "citations": [
            {
                "chunk_id": "chk_1",
                "document_id": "doc_1",
                "title": "VPN Guide",
                "section": "Install",
                "snippet": FULL_CONTENT[:240],
                "score": 0.9,
                "content": FULL_CONTENT,
                "document_access": {"tenant_id": "demo", "acl_tags": ["employee"]},
                "authorization": {"access_fingerprint": "secret-fingerprint"},
            }
        ],
        "retrieval": {
            "backend": "faiss",
            "k": 4,
            "latency_ms": 12.4,
            "hit_count": 1,
            "zero_hit": False,
            "top_score": 0.9,
            "authorized_hit_count": 1,
            "candidate_count": 5,
            "denied_count": 4,
            "fallback_used": False,
            "primary_error_category": "",
            "policy_version": "p0-2.1",
        },
        "authorization": {
            "policy_version": "p0-2.1",
            "access_fingerprint": "secret-fingerprint",
            "authorized_hit_count": 1,
            "denied_count": 4,
        },
    }
    record.update(overrides)
    return record


def test_contract_version_is_formalized_for_p0_3() -> None:
    assert CONTRACT_VERSION == "1.4"


def test_kb_tool_projection_never_exposes_full_context_or_internal_metadata() -> None:
    context = PublicContext()
    payload = project_tool(_kb_record(), 0, context)
    serialized = json.dumps(payload)

    assert payload["tool"] == "search_vpn_knowledge_base"
    assert payload["result_kind"] == "summary"
    assert payload["result"] == payload["summary"]
    assert "install VPN" in payload["summary"]
    assert "1 authorized source" in payload["summary"]
    assert payload["args"] == {"query": "install VPN"}
    assert payload["citations"][0]["snippet"] == FULL_CONTENT[:240]
    assert payload["evidence"][0]["snippet"] == FULL_CONTENT[:240]
    assert SECRET not in serialized
    assert "secret-fingerprint" not in serialized
    assert "document_access" not in serialized
    assert "authorized_hit_count" not in serialized
    assert "candidate_count" not in serialized
    assert payload["retrieval"] == {
        "backend": "faiss",
        "k": 4,
        "latency_ms": 12.4,
        "hit_count": 1,
        "zero_hit": False,
        "top_score": 0.9,
    }


def test_kb_tool_without_authorization_evidence_is_denied() -> None:
    record = _kb_record(authorization={})
    payload = project_tool(record, 0)

    assert payload["result_kind"] == "denied"
    assert payload["blocked"] is True
    assert payload["success"] is False
    assert payload["citations"] == []
    assert payload["evidence"] == []
    assert SECRET not in json.dumps(payload)


def test_unknown_tool_is_denied_without_name_args_or_output() -> None:
    record = {
        "tool": "mystery_internal_tool",
        "args": {"secret_arg": "ARG-SENTINEL"},
        "result": "UNKNOWN-TOOL-OUTPUT-SENTINEL",
        "success": True,
    }
    payload = project_tool(record, 3)
    timeline = project_tool_timeline(record, 3)
    serialized = json.dumps({"tool": payload, "timeline": timeline})

    assert payload["tool"] == "unsupported"
    assert payload["label"] == "Unsupported action"
    assert payload["args"] == {}
    assert payload["result_kind"] == "denied"
    assert payload["blocked"] is True
    assert timeline["tool"] == "unsupported"
    assert "mystery_internal_tool" not in serialized
    assert "ARG-SENTINEL" not in serialized
    assert "UNKNOWN-TOOL-OUTPUT-SENTINEL" not in serialized


def test_known_legacy_tool_result_is_bounded_and_args_are_allowlisted() -> None:
    record = {
        "tool": "create_support_ticket",
        "args": {
            "employee_name": "Bob Smith",
            "issue_type": "VPN",
            "description": "PRIVATE-DESCRIPTION",
        },
        "result": "T-123456 created",
        "success": True,
        "blocked": False,
        "skipped_duplicate": False,
        "timestamp": "2026-12-12T00:00:00+00:00",
    }
    payload = project_tool(record, 1)
    serialized = json.dumps(payload)

    assert payload["result_kind"] == "legacy"
    assert payload["args"] == {"employee_name": "Bob Smith", "issue_type": "VPN"}
    assert "PRIVATE-DESCRIPTION" not in serialized
    assert payload["result"] == "T-123456 created"


def test_evaluation_projection_drops_internal_reasoning_and_redacts_context() -> None:
    context = PublicContext()
    context.note_sensitive(FULL_CONTENT)
    evaluation = {
        "score": 90,
        "passed": True,
        "threshold": 80,
        "verification_status": "verified",
        "issues": ["Evidence: " + FULL_CONTENT],
        "feedback": "Feedback: " + FULL_CONTENT,
        "evaluation_reason": "INTERNAL-REASON-SENTINEL",
        "suggested_correction": "INTERNAL-CORRECTION-SENTINEL",
        "failed_criteria": [
            {"criterion": "grounding", "reason": "INTERNAL-CRITERION-SENTINEL"}
        ],
        "factual_correctness": 90,
        "relevance": 90,
        "rag_grounding": 90,
        "tool_selection": 90,
        "instruction_compliance": 90,
        "response_completeness": 90,
        "judge_fallback": False,
        "needs_replan": False,
    }
    payload = project_evaluation(evaluation, 90, 80, 1, context)
    serialized = json.dumps(payload)

    assert "[redacted]" in payload["feedback"]
    assert "[redacted]" in payload["issues"][0]
    assert "evaluation_reason" not in payload
    assert "suggested_correction" not in payload
    assert "failed_criteria" not in payload
    assert "INTERNAL-REASON-SENTINEL" not in serialized
    assert "INTERNAL-CORRECTION-SENTINEL" not in serialized
    assert "INTERNAL-CRITERION-SENTINEL" not in serialized


def test_plan_projection_drops_unknown_tool_hints_and_extra_fields() -> None:
    context = PublicContext()
    plan = project_plan(
        {
            "user_goal": "Fix VPN",
            "execution_plan": [
                {
                    "step": 1,
                    "description": "Search the guide",
                    "tool_hint": "search_vpn_knowledge_base",
                    "internal_note": "PRIVATE-PLAN-NOTE",
                },
                {
                    "step": 2,
                    "description": "Use a secret tool",
                    "tool_hint": "mystery_tool",
                },
            ],
            "plan_summary": "Two steps",
            "plan_requires_tools": True,
            "plan_status": "planned",
            "planner_prompt": "PRIVATE-PROMPT",
        },
        context,
    )
    serialized = json.dumps(plan)

    assert plan["tasks"][0]["tool_hint"] == "search_vpn_knowledge_base"
    assert plan["tasks"][1]["tool_hint"] is None
    assert "PRIVATE-PLAN-NOTE" not in serialized
    assert "PRIVATE-PROMPT" not in serialized


def test_protect_text_redacts_internal_context_but_allows_approved_snippets() -> None:
    context = PublicContext()
    context.note_sensitive(FULL_CONTENT)
    context.note_snippets([FULL_CONTENT[:240]])

    allowed = protect_text(FULL_CONTENT[:240], context, max_chars=1000, collapse=False)
    blocked = protect_text(FULL_CONTENT, context, max_chars=2000, collapse=False)

    assert allowed == FULL_CONTENT[:240]
    assert SECRET not in blocked
    assert "[redacted]" in blocked


def test_citation_projection_keeps_only_approved_metadata() -> None:
    citation = {
        "document_id": "doc_1",
        "title": "VPN Guide",
        "chunk_id": "chk_1",
        "snippet": "A" * 500,
        "content": FULL_CONTENT,
        "document_access": {"tenant_id": "demo"},
        "authorization": {"access_fingerprint": "fingerprint"},
        "metadata": {"internal": "value"},
        "score": 0.8,
    }
    payload = project_citations([citation])[0]
    serialized = json.dumps(payload)

    assert len(payload["snippet"]) <= 240
    assert "content" not in payload
    assert "document_access" not in payload
    assert "authorization" not in payload
    assert "metadata" not in payload
    assert SECRET not in serialized


def test_failed_criteria_echoes_are_scrubbed_across_legacy_sources() -> None:
    payload = project_assistant(
        {
            "issues": ["CRITERIA-SENTINEL"],
            "evaluations": [
                {
                    "score": 40,
                    "passed": False,
                    "failed_criteria": [
                        {"criterion": "grounding", "reason": "CRITERIA-SENTINEL"}
                    ],
                }
            ],
            "corrections": [
                {
                    "attempt": 1,
                    "max_attempts": 2,
                    "target": "executor",
                    "issues": ["CRITERIA-SENTINEL"],
                    "reason": "CRITERIA-SENTINEL",
                }
            ],
        }
    )
    serialized = json.dumps(payload)

    assert "CRITERIA-SENTINEL" not in serialized
    assert payload["issues"] == ["the grounding check"]
    assert payload["corrections"][0]["issues"] == ["the grounding check"]
    assert payload["corrections"][0]["reason"] == "the grounding check"


def test_assistant_and_history_projection_are_allowlisted() -> None:
    assistant = {
        "id": "a1",
        "role": "assistant",
        "content": "Answer",
        "pending": False,
        "verification": "verified",
        "verification_label": "Verified",
        "score": 95,
        "best_score": -1,
        "threshold": 80,
        "execution_status": "completed",
        "issues": [],
        "feedback": "",
        "timeline": [
            {
                "id": "tl-1",
                "phase": "tool",
                "label": "Searching Knowledge Base",
                "detail": "Query: VPN",
                "status": "success",
                "kind": "tool",
                "tool": "search_vpn_knowledge_base",
                "internal_debug": "PRIVATE-TIMELINE-FIELD",
            }
        ],
        "tools": [project_tool(_kb_record(), 0)],
        "plan": None,
        "evaluations": [],
        "corrections": [],
        "correction_attempts": 0,
        "demo_mode": False,
        "created_at": "2026-12-12T00:00:00+00:00",
        "completed_at": None,
        "citations": [],
        "messages": ["PRIVATE-MESSAGE"],
        "retrieved_context": [{"content": FULL_CONTENT}],
        "access_fingerprint": "secret-fingerprint",
    }
    payload = project_assistant(assistant)
    history = project_history_turn({"id": "t1", "user": "Hi", "assistant": assistant})
    serialized = json.dumps({"assistant": payload, "history": history})

    assert payload["best_score"] == -1
    assert "internal_debug" not in serialized
    assert "PRIVATE-TIMELINE-FIELD" not in serialized
    assert "PRIVATE-MESSAGE" not in serialized
    assert "retrieved_context" not in serialized
    assert "access_fingerprint" not in serialized
    assert "secret-fingerprint" not in serialized


def test_activity_metadata_is_allowlisted() -> None:
    events = activity_from_timeline(
        [
            {
                "id": "tl-1",
                "phase": "tool",
                "label": "Searching Knowledge Base",
                "detail": "Query: VPN",
                "status": "success",
                "kind": "tool",
                "tool": "search_vpn_knowledge_base",
                "attempt": "2",
                "internal_debug": "PRIVATE-TIMELINE-FIELD",
                "result": "PRIVATE-RESULT",
            }
        ],
        request_id="req",
        turn_id="turn",
    )

    assert events[0]["metadata"] == {
        "tool": "search_vpn_knowledge_base",
        "attempt": 2,
    }
    assert "PRIVATE" not in json.dumps(events)


def test_approval_projection_keeps_only_allowed_fields() -> None:
    payload = project_approval_request(
        {
            "type": "approval_required",
            "turn_id": "turn-1",
            "session_id": "session-1",
            "user": "Please provision VPN access for Alice",
            "approvals": [
                {
                    "approval_id": "appr-1",
                    "call_id": "call-1",
                    "tool": "provision_vpn_user",
                    "args": {
                        "employee_name": "Alice",
                        "tenant_id": "demo",
                        "acl_tags": ["internal"],
                        "secret": "ARG-SENTINEL",
                    },
                    "status": "pending",
                    "idempotency_key": "INTERNAL-KEY",
                }
            ],
            "internal_state": "INTERNAL-STATE",
        }
    )

    assert payload["turn_id"] == "turn-1"
    assert payload["user"].startswith("Please provision")
    assert payload["count"] == 1
    assert payload["approvals"][0]["args"] == {"employee_name": "Alice"}
    serialized = json.dumps(payload)
    assert "ARG-SENTINEL" not in serialized
    assert "INTERNAL-KEY" not in serialized
    assert "INTERNAL-STATE" not in serialized


def test_unknown_approval_tool_is_withheld() -> None:
    approvals = project_approvals(
        [
            {
                "approval_id": "appr-2",
                "tool": "mystery_sensitive_tool",
                "args": {"employee_name": "ARG-SENTINEL"},
                "status": "pending",
            }
        ]
    )

    assert len(approvals) == 1
    assert approvals[0]["tool"] == "unsupported"
    assert approvals[0]["args"] == {}
    assert "unknown tool" in approvals[0]["warning"]


def test_approval_descriptions_are_visible_to_admins_but_bounded() -> None:
    description = "VPN drops after the update. " * 30
    payload = project_approval_request(
        {
            "approvals": [
                {
                    "approval_id": "appr-desc",
                    "tool": "create_support_ticket",
                    "args": {
                        "employee_name": "Alice",
                        "issue_type": "VPN",
                        "description": description,
                    },
                    "status": "pending",
                }
            ]
        }
    )

    projected = payload["approvals"][0]["args"]["description"]
    assert projected == description.strip()
    assert len(projected) > 200
    longer = project_approval_request(
        {
            "approvals": [
                {
                    "approval_id": "appr-long",
                    "tool": "create_support_ticket",
                    "args": {"description": "x" * 2000},
                    "status": "pending",
                }
            ]
        }
    )["approvals"][0]["args"]["description"]
    assert len(longer) == 1000


def test_assistant_projection_includes_safe_approval_metadata() -> None:
    payload = project_assistant(
        {
            "id": "assistant-approval",
            "pending": False,
            "verification": "pending",
            "execution_status": "awaiting_approval",
            "approvals": [
                {
                    "approval_id": "appr-3",
                    "tool": "create_support_ticket",
                    "args": {
                        "employee_name": "Bob",
                        "issue_type": "VPN",
                        "description": "Cannot connect",
                        "internal_note": "INTERNAL-SENTINEL",
                    },
                    "status": "pending",
                }
            ],
        }
    )

    assert payload["execution_status"] == "awaiting_approval"
    assert payload["approvals"][0]["args"] == {
        "employee_name": "Bob",
        "issue_type": "VPN",
        "description": "Cannot connect",
    }
    assert "INTERNAL-SENTINEL" not in json.dumps(payload)
