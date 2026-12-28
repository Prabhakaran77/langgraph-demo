"""Public API projection boundary.

The graph and its tools keep full retrieval results, authorization evidence,
and evaluator internals in the internal layer.  This module is the only place
that turns those internal records into the small, allowlisted objects sent to
browsers, SSE clients, and session history.

Unknown tools are denied by default.  They never expose their name, arguments,
or output through this boundary.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

CONTRACT_VERSION = "1.4"
PROJECTION_POLICY_VERSION = "p0-3.1"

SNIPPET_CHARS = 240
SUMMARY_CHARS = 400
RESULT_CHARS = 600
CONTENT_CHARS = 20_000
MAX_CITATIONS = 8
MAX_ITEMS = 10
MAX_PLAN_TASKS = 20

# Full retrieved context is redacted only when a long contiguous passage is
# echoed.  Approved citation snippets are exempt because they are intentionally
# public, bounded evidence.
REDACT_OVERLAP_CHARS = 160
REDACT_MIN_SOURCE_CHARS = 80

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SAFE_TARGETS = {"planner", "executor"}
_SAFE_RESULT_KINDS = {"summary", "legacy", "denied"}


@dataclass
class PublicContext:
    """Per-turn state used to redact internal text and retain safe snippets."""

    request_id: str = ""
    turn_id: str = ""
    sensitive_texts: List[str] = field(default_factory=list)
    allowed_snippets: List[str] = field(default_factory=list)
    blocked_terms: List[str] = field(default_factory=list)

    def note_blocked(self, value: Any) -> None:
        """Remember a tool name that must never appear in public payloads."""

        if not isinstance(value, str):
            return
        term = value.strip()
        if len(term) < 3 or term in TOOL_REGISTRY:
            return
        if term not in self.blocked_terms:
            self.blocked_terms.append(term)

    def note_sensitive(self, value: Any) -> None:
        if not isinstance(value, str):
            return
        cleaned = _clean(value, max_chars=0, collapse=False)
        if len(cleaned) < REDACT_MIN_SOURCE_CHARS:
            return
        if cleaned not in self.sensitive_texts:
            self.sensitive_texts.append(cleaned)

    def note_snippets(self, snippets: Iterable[Any]) -> None:
        for snippet in snippets:
            if not isinstance(snippet, str):
                continue
            cleaned = _clean(snippet, max_chars=SNIPPET_CHARS, collapse=True)
            if cleaned and cleaned not in self.allowed_snippets:
                self.allowed_snippets.append(cleaned)


def _strip_controls(value: str) -> str:
    return _CONTROL_CHARS.sub("", value)


def _clean(value: Any, *, max_chars: int, collapse: bool) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        if isinstance(value, (int, float, bool)):
            value = str(value)
        else:
            return ""
    text = _strip_controls(value).replace("\r\n", "\n").replace("\r", "\n")
    if collapse:
        text = " ".join(text.split())
    else:
        text = text.strip()
    if max_chars and len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text


def _is_allowed_fragment(fragment: str, context: PublicContext) -> bool:
    return any(fragment in snippet for snippet in context.allowed_snippets if snippet)


def _redact(text: str, context: PublicContext) -> str:
    if not text or not context.sensitive_texts:
        return text

    spans: List[Tuple[int, int]] = []
    for raw_source in context.sensitive_texts:
        source = _clean(raw_source, max_chars=0, collapse=False)
        if len(source) < REDACT_MIN_SOURCE_CHARS:
            continue

        start = 0
        while True:
            index = text.find(source, start)
            if index < 0:
                break
            if not _is_allowed_fragment(source, context):
                spans.append((index, index + len(source)))
            start = index + len(source)

        if len(source) < REDACT_OVERLAP_CHARS:
            continue
        matcher = difflib.SequenceMatcher(None, text, source, autojunk=False)
        for match in matcher.get_matching_blocks():
            if match.size < REDACT_OVERLAP_CHARS:
                continue
            fragment = text[match.a : match.a + match.size]
            if _is_allowed_fragment(fragment, context):
                continue
            spans.append((match.a, match.a + match.size))

    if not spans:
        return text

    spans.sort()
    merged: List[Tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    pieces: List[str] = []
    cursor = 0
    for start, end in merged:
        pieces.append(text[cursor:start])
        pieces.append("[redacted]")
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _scrub_blocked(text: str, context: PublicContext) -> str:
    for term in context.blocked_terms:
        if term in text:
            text = text.replace(term, "unsupported action")
    return text


def protect_text(
    value: Any,
    context: Optional[PublicContext],
    *,
    max_chars: int = SUMMARY_CHARS,
    collapse: bool = True,
) -> str:
    """Clean and bound public text, removing long internal-context echoes."""

    text = _clean(value, max_chars=0, collapse=collapse)
    if not text:
        return ""
    if context is not None:
        text = _redact(text, context)
        text = _scrub_blocked(text, context)
    return _clean(text, max_chars=max_chars, collapse=False)


def _positive_int(value: Any, *, default: int = 0, maximum: int = 1_000_000) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, min(maximum, number))


def _score(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(max(0.0, min(1.0, number)), 4)


def _float(value: Any, *, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _signed_int(value: Any, *, default: int = 0, minimum: int = -1) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, number)


def _timestamp(value: Any) -> str:
    return _clean(value, max_chars=64, collapse=True)


def _arg(record: Mapping[str, Any], key: str, *, max_chars: int = 200) -> str:
    args = record.get("args")
    if not isinstance(args, Mapping):
        return ""
    return protect_text(args.get(key), None, max_chars=max_chars, collapse=True)


def _public_args(
    record: Mapping[str, Any],
    allowed: Sequence[str],
    *,
    max_chars: int = 200,
) -> Dict[str, str]:
    args = record.get("args")
    if not isinstance(args, Mapping):
        return {}
    public: Dict[str, str] = {}
    for key in allowed:
        if key not in args:
            continue
        value = protect_text(args.get(key), None, max_chars=max_chars, collapse=True)
        if value:
            public[key] = value
    return public


def project_citations(
    citations: Any,
    context: Optional[PublicContext] = None,
    *,
    limit: int = MAX_CITATIONS,
) -> List[Dict[str, Any]]:
    """Return only approved citation metadata and bounded snippets."""

    if not isinstance(citations, list):
        return []
    context = context or PublicContext()
    public: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in citations:
        if not isinstance(item, Mapping):
            continue
        document_id = protect_text(
            item.get("document_id"), None, max_chars=120, collapse=True
        )
        title = protect_text(item.get("title"), None, max_chars=200, collapse=True)
        if not document_id or not title:
            continue
        chunk_id = protect_text(
            item.get("chunk_id"), None, max_chars=120, collapse=True
        )
        section = protect_text(
            item.get("section"), None, max_chars=160, collapse=True
        )
        version = protect_text(item.get("version"), None, max_chars=40, collapse=True)
        page_raw = item.get("page")
        page = (
            _positive_int(page_raw, default=0, maximum=100_000) if page_raw else None
        )
        key = chunk_id or f"{document_id}|{page}|{section}"
        if key in seen:
            continue
        seen.add(key)
        citation: Dict[str, Any] = {
            "document_id": document_id,
            "title": title,
        }
        if version:
            citation["version"] = version
        if page:
            citation["page"] = page
        if section:
            citation["section"] = section
        if chunk_id:
            citation["chunk_id"] = chunk_id
        snippet = protect_text(
            item.get("snippet"), None, max_chars=SNIPPET_CHARS, collapse=True
        )
        if snippet:
            citation["snippet"] = snippet
        score = _score(item.get("score"))
        if score is not None:
            citation["score"] = score
        public.append(citation)
        if len(public) >= limit:
            break
    context.note_snippets(
        citation.get("snippet") for citation in public if citation.get("snippet")
    )
    return public


def project_evidence(citations: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    evidence: List[Dict[str, Any]] = []
    for citation in citations:
        snippet = citation.get("snippet")
        if not isinstance(snippet, str) or not snippet:
            continue
        evidence.append(
            {
                "chunk_id": str(citation.get("chunk_id") or ""),
                "document_id": str(citation.get("document_id") or ""),
                "snippet": snippet,
                "truncated": len(snippet) >= SNIPPET_CHARS,
            }
        )
    return evidence


def _public_retrieval(value: Any) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    retrieval: Dict[str, Any] = {
        "backend": protect_text(
            value.get("backend"), None, max_chars=40, collapse=True
        ),
        "k": _positive_int(value.get("k"), default=0, maximum=20),
        "latency_ms": round(max(0.0, _float(value.get("latency_ms"))), 2),
        "hit_count": _positive_int(value.get("hit_count"), default=0, maximum=20),
        "zero_hit": bool(value.get("zero_hit")),
        "top_score": _score(value.get("top_score")),
    }
    rerank = value.get("rerank")
    if isinstance(rerank, Mapping):
        retrieval["rerank"] = {
            "enabled": bool(rerank.get("enabled")),
            "strategy": protect_text(
                rerank.get("strategy"), None, max_chars=40, collapse=True
            ),
            "reranker": protect_text(
                rerank.get("reranker"), None, max_chars=60, collapse=True
            ),
            "model": protect_text(
                rerank.get("model") or rerank.get("model_name"),
                None,
                max_chars=100,
                collapse=True,
            ),
            "candidate_count": _positive_int(
                rerank.get("candidate_count"), default=0, maximum=20
            ),
            "output_count": _positive_int(
                rerank.get("output_count"), default=0, maximum=20
            ),
            "fallback_used": bool(rerank.get("fallback_used")),
            "fallback_reason": protect_text(
                rerank.get("fallback_reason"), None, max_chars=160, collapse=True
            ),
            "fallback_reranker": protect_text(
                rerank.get("fallback_reranker"), None, max_chars=60, collapse=True
            ),
            "proxy": bool(rerank.get("proxy")),
        }
    return retrieval


def _kb_authorization_valid(record: Mapping[str, Any]) -> bool:
    authorization = record.get("authorization")
    if not isinstance(authorization, Mapping):
        return False
    fingerprint = authorization.get("access_fingerprint")
    return isinstance(fingerprint, str) and bool(fingerprint.strip())


def _denied_tool(index: int, record: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": f"tool-{index}-{_timestamp(record.get('timestamp')) or 'denied'}",
        "tool": "unsupported",
        "label": "Unsupported action",
        "summary": "This action is not available.",
        "args": {},
        "result": "This action was not executed.",
        "result_kind": "denied",
        "success": False,
        "blocked": True,
        "duplicate": False,
        "timestamp": _timestamp(record.get("timestamp")),
    }


def _tool_status(record: Mapping[str, Any]) -> str:
    if record.get("blocked"):
        return "blocked"
    if record.get("success"):
        return "success"
    return "failed"


# ---------------------------------------------------------------------------
# Per-tool projection registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolProjectionSpec:
    label: str
    phase: str
    args: Tuple[str, ...]
    summary: Callable[[Mapping[str, Any], Sequence[Mapping[str, Any]], PublicContext], str]
    failure_summary: Callable[[Mapping[str, Any], PublicContext], str]
    timeline_detail: Callable[[Mapping[str, Any], Sequence[Mapping[str, Any]]], str]


def _employee(record: Mapping[str, Any]) -> str:
    return _arg(record, "employee_name") or "the employee"


def _kb_summary(
    record: Mapping[str, Any],
    citations: Sequence[Mapping[str, Any]],
    context: PublicContext,
) -> str:
    query = _arg(record, "query") or _arg(record, "input")
    hits = len(citations)
    noun = "source" if hits == 1 else "sources"
    if query:
        return f'Searched the knowledge base for "{query}"; {hits} authorized {noun}.'
    return f"Searched the knowledge base; {hits} authorized {noun}."


def _kb_failure(record: Mapping[str, Any], context: PublicContext) -> str:
    return "The knowledge base result could not be verified."


def _kb_timeline(
    record: Mapping[str, Any], citations: Sequence[Mapping[str, Any]]
) -> str:
    query = _arg(record, "query") or _arg(record, "input")
    detail = f"Query: {query}" if query else "Knowledge base searched"
    hits = len(citations)
    if hits or record.get("success"):
        detail += f" · {hits} source{'s' if hits != 1 else ''}"
        if not hits:
            detail += " · no evidence"
    return detail


def _check_summary(
    record: Mapping[str, Any],
    citations: Sequence[Mapping[str, Any]],
    context: PublicContext,
) -> str:
    return f"Checked VPN access for {_employee(record)}."


def _check_failure(record: Mapping[str, Any], context: PublicContext) -> str:
    return f"Could not check VPN access for {_employee(record)}."


def _check_timeline(
    record: Mapping[str, Any], citations: Sequence[Mapping[str, Any]]
) -> str:
    return f"Employee: {_employee(record)}"


def _ticket_summary(
    record: Mapping[str, Any],
    citations: Sequence[Mapping[str, Any]],
    context: PublicContext,
) -> str:
    issue = _arg(record, "issue_type")
    suffix = f" ({issue})" if issue else ""
    return f"Created a support ticket for {_employee(record)}{suffix}."


def _ticket_failure(record: Mapping[str, Any], context: PublicContext) -> str:
    return "Could not create a support ticket."


def _ticket_timeline(
    record: Mapping[str, Any], citations: Sequence[Mapping[str, Any]]
) -> str:
    issue = _arg(record, "issue_type")
    return f"Issue: {issue}" if issue else ""


def _update_summary(
    record: Mapping[str, Any],
    citations: Sequence[Mapping[str, Any]],
    context: PublicContext,
) -> str:
    ticket_id = _arg(record, "ticket_id")
    status = _arg(record, "status")
    if ticket_id and status:
        return f"Updated ticket {ticket_id} to {status}."
    if ticket_id:
        return f"Updated ticket {ticket_id}."
    return "Updated the support ticket."


def _update_failure(record: Mapping[str, Any], context: PublicContext) -> str:
    return "Could not update the support ticket."


def _update_timeline(
    record: Mapping[str, Any], citations: Sequence[Mapping[str, Any]]
) -> str:
    ticket_id = _arg(record, "ticket_id")
    status = _arg(record, "status")
    return f"Ticket {ticket_id} → {status}".strip()


def _provision_summary(
    record: Mapping[str, Any],
    citations: Sequence[Mapping[str, Any]],
    context: PublicContext,
) -> str:
    return f"Provisioned VPN access for {_employee(record)}."


def _provision_failure(record: Mapping[str, Any], context: PublicContext) -> str:
    return f"Could not provision VPN access for {_employee(record)}."


def _provision_timeline(
    record: Mapping[str, Any], citations: Sequence[Mapping[str, Any]]
) -> str:
    return f"Employee: {_employee(record)}"


TOOL_REGISTRY: Dict[str, ToolProjectionSpec] = {
    "search_vpn_knowledge_base": ToolProjectionSpec(
        label="Searching Knowledge Base",
        phase="searching_knowledge_base",
        args=("query",),
        summary=_kb_summary,
        failure_summary=_kb_failure,
        timeline_detail=_kb_timeline,
    ),
    "check_vpn_user": ToolProjectionSpec(
        label="Checking VPN Account",
        phase="checking_vpn_account",
        args=("employee_name",),
        summary=_check_summary,
        failure_summary=_check_failure,
        timeline_detail=_check_timeline,
    ),
    "create_support_ticket": ToolProjectionSpec(
        label="Creating Support Ticket",
        phase="creating_support_ticket",
        args=("employee_name", "issue_type"),
        summary=_ticket_summary,
        failure_summary=_ticket_failure,
        timeline_detail=_ticket_timeline,
    ),
    "update_ticket": ToolProjectionSpec(
        label="Updating Support Ticket",
        phase="updating_support_ticket",
        args=("ticket_id", "status"),
        summary=_update_summary,
        failure_summary=_update_failure,
        timeline_detail=_update_timeline,
    ),
    "provision_vpn_user": ToolProjectionSpec(
        label="Provisioning VPN Account",
        phase="provisioning_vpn_account",
        args=("employee_name",),
        summary=_provision_summary,
        failure_summary=_provision_failure,
        timeline_detail=_provision_timeline,
    ),
}


def tool_label(name: str) -> str:
    spec = TOOL_REGISTRY.get(name)
    return spec.label if spec else "Unsupported action"


def tool_phase(name: str) -> str:
    spec = TOOL_REGISTRY.get(name)
    return spec.phase if spec else "tool"


def project_tool(
    record: Any,
    index: int,
    context: Optional[PublicContext] = None,
) -> Dict[str, Any]:
    """Project one internal tool record into the public tool contract."""

    context = context or PublicContext()
    if not isinstance(record, Mapping):
        return _denied_tool(index, {})
    tool_name = str(record.get("tool") or "")
    context.note_blocked(tool_name)
    spec = TOOL_REGISTRY.get(tool_name)
    if spec is None:
        return _denied_tool(index, record)

    raw_citations = record.get("citations") if isinstance(record.get("citations"), list) else []
    if tool_name == "search_vpn_knowledge_base":
        if not _kb_authorization_valid(record):
            summary = protect_text(
                spec.failure_summary(record, context),
                context,
                max_chars=SUMMARY_CHARS,
                collapse=True,
            )
            return {
                "id": f"tool-{index}-{_timestamp(record.get('timestamp')) or 'denied'}",
                "tool": tool_name,
                "label": spec.label,
                "summary": summary,
                "args": _public_args(record, spec.args),
                "result": summary,
                "result_kind": "denied",
                "success": False,
                "blocked": True,
                "duplicate": False,
                "timestamp": _timestamp(record.get("timestamp")),
                "citations": [],
                "evidence": [],
                "retrieval": {},
            }
        citations = project_citations(raw_citations, context)
    else:
        citations = []

    status = _tool_status(record)
    success = status == "success"
    blocked = bool(record.get("blocked")) or (
        tool_name == "search_vpn_knowledge_base" and not success
    )
    summary = (
        spec.summary(record, citations, context)
        if success
        else spec.failure_summary(record, context)
    )
    summary = protect_text(summary, context, max_chars=SUMMARY_CHARS, collapse=True)

    result_kind = "summary"
    if success and tool_name != "search_vpn_knowledge_base":
        result_kind = "legacy"
        result = protect_text(
            record.get("result"), context, max_chars=RESULT_CHARS, collapse=False
        )
        if not result:
            result = summary
    else:
        result = summary

    payload: Dict[str, Any] = {
        "id": f"tool-{index}-{_timestamp(record.get('timestamp')) or index}",
        "tool": tool_name,
        "label": spec.label,
        "summary": summary,
        "args": _public_args(record, spec.args),
        "result": result,
        "result_kind": result_kind,
        "success": success,
        "blocked": blocked,
        "duplicate": bool(record.get("skipped_duplicate")),
        "timestamp": _timestamp(record.get("timestamp")),
    }
    if tool_name == "search_vpn_knowledge_base":
        payload["citations"] = citations
        payload["evidence"] = project_evidence(citations)
        payload["retrieval"] = _public_retrieval(record.get("retrieval"))
    return payload


def _project_public_tool(
    tool: Mapping[str, Any], index: int, context: PublicContext
) -> Dict[str, Any]:
    """Re-allowlist an already projected tool object (for session history)."""

    tool_name = str(tool.get("tool") or "")
    spec = TOOL_REGISTRY.get(tool_name)
    if spec is None:
        return _denied_tool(index, tool)
    result_kind = str(tool.get("result_kind") or "summary")
    if result_kind not in _SAFE_RESULT_KINDS:
        result_kind = "summary"
    summary = protect_text(
        tool.get("summary"), context, max_chars=SUMMARY_CHARS, collapse=True
    )
    result = protect_text(
        tool.get("result"), context, max_chars=RESULT_CHARS, collapse=False
    )
    if not summary:
        summary = result or spec.label
    if not result:
        result = summary
    payload: Dict[str, Any] = {
        "id": protect_text(tool.get("id"), None, max_chars=120, collapse=True)
        or f"tool-{index}",
        "tool": tool_name,
        "label": spec.label,
        "summary": summary,
        "args": _public_args(tool, spec.args),
        "result": result,
        "result_kind": result_kind,
        "success": bool(tool.get("success")),
        "blocked": bool(tool.get("blocked")),
        "duplicate": bool(tool.get("duplicate")),
        "timestamp": _timestamp(tool.get("timestamp")),
    }
    if tool_name == "search_vpn_knowledge_base":
        citations = project_citations(tool.get("citations"), context)
        payload["citations"] = citations
        payload["evidence"] = project_evidence(citations)
        payload["retrieval"] = _public_retrieval(tool.get("retrieval"))
    return payload


def project_tool_timeline(
    record: Any, index: int, context: Optional[PublicContext] = None
) -> Dict[str, Any]:
    """Project the public timeline row for a tool record."""

    context = context or PublicContext()
    if not isinstance(record, Mapping):
        return {
            "phase": "tool",
            "label": "Unsupported action",
            "detail": "This action is not available.",
            "status": "failed",
            "kind": "tool",
            "tool": "unsupported",
        }
    tool_name = str(record.get("tool") or "")
    context.note_blocked(tool_name)
    spec = TOOL_REGISTRY.get(tool_name)
    if spec is None:
        return {
            "phase": "tool",
            "label": "Unsupported action",
            "detail": "This action is not available.",
            "status": _tool_status(record),
            "kind": "tool",
            "tool": "unsupported",
        }

    status = _tool_status(record)
    if tool_name == "search_vpn_knowledge_base" and not _kb_authorization_valid(record):
        status = "blocked"
    citations = (
        project_citations(record.get("citations"), context)
        if tool_name == "search_vpn_knowledge_base"
        and _kb_authorization_valid(record)
        else []
    )
    if status == "success":
        detail = spec.timeline_detail(record, citations)
    else:
        detail = spec.failure_summary(record, context)
    return {
        "phase": spec.phase,
        "label": spec.label,
        "detail": protect_text(detail, context, max_chars=SUMMARY_CHARS, collapse=True),
        "status": status,
        "kind": "tool",
        "tool": tool_name,
    }


# ---------------------------------------------------------------------------
# Human-in-the-loop approval projection
# ---------------------------------------------------------------------------

APPROVAL_STATUSES = {"pending", "approved", "rejected"}
APPROVAL_ARG_CHARS = 1000
APPROVAL_ARGS = {
    "search_vpn_knowledge_base": ("query",),
    "check_vpn_user": ("employee_name",),
    "create_support_ticket": ("employee_name", "issue_type", "description"),
    "update_ticket": ("ticket_id", "status", "description"),
    "provision_vpn_user": ("employee_name",),
}


def project_approvals(
    approvals: Any, context: Optional[PublicContext] = None
) -> List[Dict[str, Any]]:
    """Project pending tool approvals without exposing internal arguments.

    Only the small set of argument fields already allowed for tool activity is
    public. Unknown tools keep their approval id so an administrator can still
    reject them, but their name and arguments are never echoed back.
    """

    context = context or PublicContext()
    if not isinstance(approvals, list):
        return []
    public: List[Dict[str, Any]] = []
    for item in approvals:
        if not isinstance(item, Mapping):
            continue
        approval_id = protect_text(
            item.get("approval_id"), None, max_chars=128, collapse=True
        )
        if not approval_id:
            continue
        call_id = protect_text(item.get("call_id"), None, max_chars=128, collapse=True)
        tool_name = str(item.get("tool") or "")
        status = protect_text(item.get("status"), None, max_chars=20, collapse=True)
        if status not in APPROVAL_STATUSES:
            status = "pending"
        spec = TOOL_REGISTRY.get(tool_name)
        if spec is None:
            context.note_blocked(tool_name)
            public.append(
                {
                    "approval_id": approval_id,
                    "call_id": call_id,
                    "tool": "unsupported",
                    "label": "Unsupported action",
                    "args": {},
                    "status": status,
                    "warning": "This approval references an unknown tool.",
                }
            )
            continue
        public.append(
            {
                "approval_id": approval_id,
                "call_id": call_id,
                "tool": tool_name,
                "label": spec.label,
                "args": _public_args(
                    item,
                    APPROVAL_ARGS.get(tool_name, spec.args),
                    max_chars=APPROVAL_ARG_CHARS,
                ),
                "status": status,
            }
        )
    return public[:MAX_ITEMS]


def project_approval_request(
    payload: Any, context: Optional[PublicContext] = None
) -> Dict[str, Any]:
    """Project an interrupt payload returned by the graph."""

    if not isinstance(payload, Mapping):
        return {}
    approvals = project_approvals(payload.get("approvals"), context)
    if not approvals:
        return {}
    projected: Dict[str, Any] = {
        "type": "approval_required",
        "turn_id": protect_text(
            payload.get("turn_id"), None, max_chars=80, collapse=True
        ),
        "session_id": protect_text(
            payload.get("session_id"), None, max_chars=64, collapse=True
        ),
        "approvals": approvals,
        "count": len(approvals),
    }
    user_text = protect_text(
        payload.get("user"), None, max_chars=8000, collapse=False
    )
    if user_text:
        projected["user"] = user_text
    return projected


# ---------------------------------------------------------------------------
# Plan, evaluation, timeline, assistant and history projection
# ---------------------------------------------------------------------------


def _project_task(task: Any, index: int, context: PublicContext) -> Optional[Dict[str, Any]]:
    if not isinstance(task, Mapping):
        return None
    description = protect_text(
        task.get("description"), context, max_chars=300, collapse=True
    )
    if not description:
        return None
    hint = task.get("tool_hint")
    tool_hint = hint if isinstance(hint, str) and hint in TOOL_REGISTRY else None
    return {
        "step": _positive_int(task.get("step"), default=index + 1, maximum=100) or index + 1,
        "description": description,
        "tool_hint": tool_hint,
    }


def project_plan(update: Mapping[str, Any], context: PublicContext) -> Dict[str, Any]:
    tasks: List[Dict[str, Any]] = []
    for index, task in enumerate(update.get("execution_plan") or []):
        projected = _project_task(task, index, context)
        if projected is not None:
            tasks.append(projected)
        if len(tasks) >= MAX_PLAN_TASKS:
            break
    return {
        "goal": protect_text(
            update.get("user_goal"), context, max_chars=500, collapse=True
        ),
        "tasks": tasks,
        "summary": protect_text(
            update.get("plan_summary"), context, max_chars=1000, collapse=True
        ),
        "requires_tools": bool(update.get("plan_requires_tools")),
        "status": protect_text(
            update.get("plan_status") or "planned",
            None,
            max_chars=40,
            collapse=True,
        ),
    }


def project_plan_object(plan: Any, context: PublicContext) -> Optional[Dict[str, Any]]:
    if not isinstance(plan, Mapping):
        return None
    tasks: List[Dict[str, Any]] = []
    for index, task in enumerate(plan.get("tasks") or []):
        projected = _project_task(task, index, context)
        if projected is not None:
            tasks.append(projected)
        if len(tasks) >= MAX_PLAN_TASKS:
            break
    return {
        "goal": protect_text(plan.get("goal"), context, max_chars=500, collapse=True),
        "tasks": tasks,
        "summary": protect_text(
            plan.get("summary"), context, max_chars=1000, collapse=True
        ),
        "requires_tools": bool(plan.get("requires_tools")),
        "status": protect_text(
            plan.get("status") or "planned", None, max_chars=40, collapse=True
        ),
    }


def _failed_criteria_pairs(
    failed_criteria: Any,
    context: PublicContext,
) -> List[Tuple[str, str]]:
    """Return ``(reason, criterion label)`` pairs for public issue rewriting."""

    criteria: List[Tuple[str, str]] = []
    for item in failed_criteria or []:
        if isinstance(item, str):
            reason = item.strip()
            criterion = ""
        elif isinstance(item, Mapping):
            reason = str(item.get("reason") or "").strip()
            criterion = protect_text(
                item.get("criterion"), context, max_chars=80, collapse=True
            )
        else:
            continue
        if reason:
            criteria.append((reason, criterion))
    return criteria


def _replace_criteria_reasons(
    text: str, criteria: Sequence[Tuple[str, str]]
) -> str:
    for reason, criterion in criteria:
        if reason and reason in text:
            text = text.replace(
                reason,
                f"the {criterion} check" if criterion else "a required quality check",
            )
    return text


def _collect_failed_criteria(data: Mapping[str, Any]) -> List[Any]:
    """Collect failed criteria from top-level, singular and list evaluations."""

    collected: List[Any] = []
    for key in ("failed_criteria",):
        value = data.get(key)
        if isinstance(value, list):
            collected.extend(value)
    evaluation = data.get("evaluation")
    if isinstance(evaluation, Mapping):
        value = evaluation.get("failed_criteria")
        if isinstance(value, list):
            collected.extend(value)
    for item in data.get("evaluations") or []:
        if isinstance(item, Mapping):
            value = item.get("failed_criteria")
            if isinstance(value, list):
                collected.extend(value)
    return collected


def _public_issues(
    raw_issues: Any,
    failed_criteria: Any,
    context: PublicContext,
) -> List[str]:
    """Return bounded public issues without exposing raw failed-criteria text."""

    criteria = _failed_criteria_pairs(failed_criteria, context)
    issues = [
        protect_text(item, context, max_chars=300, collapse=True)
        for item in (raw_issues or [])
        if isinstance(item, str) and item.strip()
    ]
    safe_issues: List[str] = []
    for issue in issues:
        issue = _replace_criteria_reasons(issue, criteria)
        if issue:
            safe_issues.append(issue)
    return safe_issues[:MAX_ITEMS]


def project_evaluation(
    evaluation: Any,
    score: int,
    threshold: int,
    attempt: int,
    context: Optional[PublicContext] = None,
) -> Dict[str, Any]:
    context = context or PublicContext()
    data = evaluation if isinstance(evaluation, Mapping) else {}
    dimensions = {
        "Factual correctness": _positive_int(
            data.get("factual_correctness"), maximum=100
        ),
        "Relevance": _positive_int(data.get("relevance"), maximum=100),
        "RAG grounding": _positive_int(data.get("rag_grounding"), maximum=100),
        "Tool selection": _positive_int(data.get("tool_selection"), maximum=100),
        "Instruction compliance": _positive_int(
            data.get("instruction_compliance"), maximum=100
        ),
        "Response completeness": _positive_int(
            data.get("response_completeness"), maximum=100
        ),
    }
    safe_issues = _public_issues(
        data.get("issues"), data.get("failed_criteria"), context
    )
    return {
        "score": _positive_int(score, maximum=100),
        "passed": bool(data.get("passed")),
        "verification_status": protect_text(
            data.get("verification_status") or "unknown",
            None,
            max_chars=40,
            collapse=True,
        ),
        "threshold": _positive_int(threshold, maximum=100),
        "issues": safe_issues,
        "feedback": protect_text(
            data.get("feedback"), context, max_chars=600, collapse=True
        ),
        "judge_fallback": bool(data.get("judge_fallback")),
        "needs_replan": bool(data.get("needs_replan")),
        "dimensions": dimensions,
        "attempt": _positive_int(attempt, maximum=100),
    }


def _project_timeline(
    timeline: Any, context: PublicContext
) -> List[Dict[str, Any]]:
    if not isinstance(timeline, list):
        return []
    entries: List[Dict[str, Any]] = []
    for item in timeline:
        if not isinstance(item, Mapping):
            continue
        tool_name = str(item.get("tool") or "")
        if tool_name and tool_name not in TOOL_REGISTRY:
            tool_name = "unsupported"
        label = protect_text(item.get("label"), context, max_chars=100, collapse=True)
        detail = protect_text(item.get("detail"), context, max_chars=500, collapse=True)
        if tool_name == "unsupported":
            label = "Unsupported action"
            detail = "This action is not available."
        entry: Dict[str, Any] = {
            "id": protect_text(item.get("id"), None, max_chars=80, collapse=True),
            "phase": protect_text(
                item.get("phase") or "status", None, max_chars=60, collapse=True
            ),
            "label": label,
            "detail": detail,
            "status": protect_text(
                item.get("status") or "running", None, max_chars=20, collapse=True
            ),
            "kind": protect_text(
                item.get("kind") or "status", None, max_chars=20, collapse=True
            ),
        }
        if tool_name:
            entry["tool"] = tool_name
        attempt = item.get("attempt")
        if attempt is not None:
            entry["attempt"] = _positive_int(attempt, maximum=100)
        entries.append(entry)
    return entries


def project_timeline(
    timeline: Any, context: Optional[PublicContext] = None
) -> List[Dict[str, Any]]:
    """Return the public allowlisted form of a timeline for streaming events."""

    return _project_timeline(timeline, context or PublicContext())


def project_corrections(
    corrections: Any,
    context: PublicContext,
    failed_criteria: Any = None,
) -> List[Dict[str, Any]]:
    if not isinstance(corrections, list):
        return []
    criteria = _failed_criteria_pairs(failed_criteria, context)
    public: List[Dict[str, Any]] = []
    for item in corrections[:MAX_ITEMS]:
        if not isinstance(item, Mapping):
            continue
        target = str(item.get("target") or "")
        if target not in _SAFE_TARGETS:
            target = "executor"
        issues = _public_issues(item.get("issues"), failed_criteria, context)
        reason = protect_text(
            item.get("reason"), context, max_chars=300, collapse=True
        )
        reason = _replace_criteria_reasons(reason, criteria)
        public.append(
            {
                "attempt": _positive_int(item.get("attempt"), maximum=100),
                "max_attempts": _positive_int(
                    item.get("max_attempts"), default=2, maximum=100
                ),
                "target": target,
                "issues": issues,
                "reason": reason or "The evaluator rejected the previous draft.",
            }
        )
    return public


def project_assistant(
    assistant: Any, context: Optional[PublicContext] = None
) -> Dict[str, Any]:
    """Project an internal or already-projected assistant object."""

    context = context or PublicContext()
    data = assistant if isinstance(assistant, Mapping) else {}

    # Learn any unknown tool names before projecting free text so evaluator
    # issue strings cannot echo them back to the client.
    for tool in data.get("tools") or []:
        if isinstance(tool, Mapping):
            context.note_blocked(tool.get("tool"))
    for entry in data.get("timeline") or []:
        if isinstance(entry, Mapping):
            context.note_blocked(entry.get("tool"))

    tools: List[Dict[str, Any]] = []
    for index, tool in enumerate(data.get("tools") or []):
        if not isinstance(tool, Mapping):
            continue
        if tool.get("result_kind") in _SAFE_RESULT_KINDS:
            tools.append(_project_public_tool(tool, index, context))
        else:
            tools.append(project_tool(tool, index, context))

    evaluations = [
        project_evaluation(
            item,
            item.get("score", 0),
            item.get("threshold", 80),
            item.get("attempt", 0),
            context,
        )
        for item in (data.get("evaluations") or [])
        if isinstance(item, Mapping)
    ]

    citations = project_citations(data.get("citations"), context)

    failed_criteria = _collect_failed_criteria(data)
    issues = _public_issues(data.get("issues"), failed_criteria, context)

    payload: Dict[str, Any] = {
        "id": protect_text(data.get("id"), None, max_chars=80, collapse=True),
        "role": "assistant",
        "request_id": protect_text(
            data.get("request_id"), None, max_chars=80, collapse=True
        ),
        "turn_id": protect_text(
            data.get("turn_id"), None, max_chars=80, collapse=True
        ),
        "trace_id": protect_text(
            data.get("trace_id"), None, max_chars=80, collapse=True
        ),
        "content": protect_text(
            data.get("content"), context, max_chars=CONTENT_CHARS, collapse=False
        ),
        "pending": bool(data.get("pending")),
        "verification": protect_text(
            data.get("verification") or "pending", None, max_chars=20, collapse=True
        )
        or "pending",
        "verification_label": protect_text(
            data.get("verification_label"), None, max_chars=40, collapse=True
        )
        or "In progress",
        "score": data.get("score"),
        "best_score": data.get("best_score"),
        "threshold": _positive_int(data.get("threshold"), default=80, maximum=100),
        "execution_status": protect_text(
            data.get("execution_status"), None, max_chars=40, collapse=True
        ),
        "issues": [item for item in issues if item][:MAX_ITEMS],
        "feedback": protect_text(
            data.get("feedback"), context, max_chars=600, collapse=True
        ),
        "timeline": _project_timeline(data.get("timeline"), context),
        "tools": tools,
        "plan": project_plan_object(data.get("plan"), context),
        "evaluations": evaluations,
        "corrections": project_corrections(
            data.get("corrections"), context, failed_criteria
        ),
        "correction_attempts": _positive_int(
            data.get("correction_attempts"), maximum=100
        ),
        "demo_mode": bool(data.get("demo_mode")),
        "approvals": project_approvals(data.get("approvals"), context),
        "created_at": protect_text(
            data.get("created_at"), None, max_chars=64, collapse=True
        ),
        "completed_at": protect_text(
            data.get("completed_at"), None, max_chars=64, collapse=True
        )
        or None,
        "citations": citations,
    }
    if not payload["id"]:
        payload["id"] = "assistant"
    if payload["score"] is not None:
        payload["score"] = _positive_int(payload["score"], maximum=100)
    if payload["best_score"] is not None:
        payload["best_score"] = _signed_int(payload["best_score"], minimum=-1)
    if data.get("evaluation") is not None:
        evaluation = data.get("evaluation")
        if isinstance(evaluation, Mapping):
            payload["evaluation"] = project_evaluation(
                evaluation,
                evaluation.get("score", 0),
                evaluation.get("threshold", payload["threshold"]),
                evaluation.get("attempt", 0),
                context,
            )
    current_status = protect_text(
        data.get("current_status"), None, max_chars=200, collapse=True
    )
    if current_status:
        payload["current_status"] = current_status
    return payload


def project_history_turn(turn: Any, context: Optional[PublicContext] = None) -> Dict[str, Any]:
    """Project one stored conversation turn into the public history schema.

    History is re-projected on every read, not just when a turn is written, so a
    legacy or manually injected record cannot bypass the public boundary.
    """

    context = context or PublicContext()
    data = turn if isinstance(turn, Mapping) else {}
    assistant = project_assistant(data.get("assistant"), context)
    return {
        "id": protect_text(data.get("id"), None, max_chars=80, collapse=True),
        "user": protect_text(
            data.get("user"), None, max_chars=8000, collapse=False
        ),
        "assistant": assistant,
        "created_at": protect_text(
            data.get("created_at"), None, max_chars=64, collapse=True
        ),
    }


def project_history(
    history: Any, context: Optional[PublicContext] = None
) -> List[Dict[str, Any]]:
    """Project a complete stored history for API/session responses."""

    if not isinstance(history, list):
        return []
    context = context or PublicContext()
    return [
        project_history_turn(turn, context)
        for turn in history
        if isinstance(turn, Mapping)
    ]
