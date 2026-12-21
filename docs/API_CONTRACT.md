# NEXUS API and SSE Event Contract

- **Version:** 1.4 (public/internal payload separation and deny-by-default tool projection; every event carries `contract_version`, KB results are safe summaries with approved evidence, and evaluator internals are no longer serialized)
- **Date:** 2026-12-13
- **Source of truth:** `support_agent/public_payloads.py` and `support_agent/web.py`
- **Status:** frozen for the React/TypeScript migration; additive changes only unless an ADR approves a breaking change

This document records the HTTP and Server-Sent Events (SSE) contract that the
existing vanilla UI consumes. The React client in M3 must preserve this contract
so both clients can run during the migration, with the vanilla UI kept as a
fallback.

---

## 1. Compatibility rules

1. Existing field names and event names are not renamed in place.
2. New fields may be added; clients must ignore unknown fields.
3. `POST /api/chat` remains SSE with `text/event-stream`.
4. Agent, tool, retrieval, and business logic remain backend-only.
5. The frontend never receives API keys, prompts, chain-of-thought, or raw
   LangGraph state.
6. Every chat turn carries a `request_id` and `turn_id` for log/trace joins.
7. Version 1.2 adds `assistant.citations` and tool-level `citations`/`retrieval`
   fields. Older clients must ignore these additive fields; the shape of the
   existing fields did not change.
8. Version 1.3 requires a valid retrieval access context at the HTTP boundary.
   Session and chat requests without one return HTTP 401; an existing session
   reused under a different access fingerprint returns HTTP 403. Retrieval
   results are authorization-scoped before they reach SSE, citations, or logs.
9. Version 1.4 formalizes the public projection boundary. Every SSE event plus
   the health and session responses carry `contract_version: "1.4"`. Tool
   payloads are projected through an allowlist registry; unknown tools are
   reported as `tool: "unsupported"` with no name, arguments, or output.
   Knowledge-base results are bounded summaries plus approved snippets, never
   full retrieved text. Evaluator fields `evaluation_reason`,
   `suggested_correction`, and `failed_criteria` are removed from public
   payloads while remaining available to the internal correction loop.

---

## 2. Endpoints

| Method | Path | Purpose | Response |
| --- | --- | --- | --- |
| `GET` | `/` | Serves `web/index.html` | HTML |
| `GET` | `/api/health` | Health and runtime metadata | JSON |
| `GET` | `/health` | Hidden alias of `/api/health` | JSON |
| `POST` | `/api/session` | Create or resume a session and fetch display history | JSON |
| `DELETE` | `/api/session/{session_id}` | Drop a session | JSON |
| `POST` | `/api/chat` | Run one chat turn | SSE stream |
| `POST` | `/api/chat/resume` | Approve or reject a paused tool call (admin) | SSE stream |
| `GET` | `/api/knowledge/documents` | List the agent's uploaded knowledge documents | JSON |
| `POST` | `/api/knowledge/documents` | Upload a document into the agent's knowledge base | JSON |
| `DELETE` | `/api/knowledge/documents/{document_id}` | Delete an agent knowledge document (`confirm=true`) | JSON |
| `GET` | `/api/agent/config` | Active agent profile, catalog, presets, edit permission | JSON |
| `GET` | `/api/agent/config/history` | Configuration version history | JSON |
| `GET` | `/api/agent/config/preview` | Assembled prompt templates for a version | JSON |
| `GET` | `/api/agent/config/{version}` | One configuration version | JSON |
| `POST` | `/api/agent/config` | Save a new configuration version (admin) | JSON |
| `POST` | `/api/agent/config/rollback` | Restore a version as a new active version (admin) | JSON |
| `GET` | `/api/ready` | Readiness checks for agent, sessions, platform | JSON |
| `GET` | `/api/platform/catalog` | Model/tool/agent/guardrail catalog (authenticated) | JSON |
| `GET` | `/api/platform/evaluation` | Retrieval/answer evaluation and release gate | JSON |
| `GET` | `/api/platform/approvals` | Pending approvals (admin) | JSON |
| `POST` | `/api/platform/approvals/{id}` | Approve or reject (admin) | JSON |
| `GET` | `/api/platform/audit` | Recent audit events (admin) | JSON |
| `GET` | `/api/platform/memory/search` | Scoped memory search | JSON |
| `POST` | `/api/platform/mcp` | MCP JSON-RPC endpoint bound to caller access | JSON-RPC |
| `GET` | `/static/*` | Vanilla UI assets | Static files |

### Access control

`/api/session`, `/api/chat`, `/api/chat/resume`, and `DELETE /api/session/{id}`
resolve a trusted `RetrievalAccess` at the HTTP boundary. `create_app()` accepts
an `access_resolver`; otherwise the explicit `AgentRuntime.access_context` is
used, or OIDC when configured. A loopback-only local-development identity may be
enabled explicitly for local runs. There is no anonymous fallback.

- Missing or invalid access → HTTP `401` with `{"detail": "Authentication required."}`.
- Existing session used under a different access fingerprint → HTTP `403`.
- `/api/chat/resume` requires the `admin` ACL tag; other authenticated users get
  HTTP `403`.
- Health endpoints remain public and expose no identity or retrieval content.

Chat requests never accept tenant, principal, or ACL identity in the JSON body.

### Agent knowledge base (separate from RAG Studio)

`/api/knowledge/*` is the VPN Support Agent's own document scope. It uses a
separate upload store, durable snapshot, and retrieval index from the RAG
Studio APIs (`/api/studio/rag/*`). An uploaded document is parsed by the real
loader, chunked with the configured chunker, authorized per tenant/ACL, and
searched by `search_vpn_knowledge_base` alongside the corpus. The Agent
Inspector (`/api/studio/inspector/*`) reads this scope only; RAG Studio uploads
never appear there, and agent documents never appear in RAG Studio.

### 2.1 `GET /api/health`

```json
{
  "status": "ok",
  "model": "gemini-3.1-flash-lite",
  "tracing": false,
  "demo_available": true,
  "max_correction_attempts": 2,
  "contract_version": "1.4"
}
```

### 2.2 `POST /api/session`

Request:

```json
{ "session_id": "optional-existing-id", "demo_mode": false }
```

`session_id` is at most 64 characters. `demo_mode` is optional; when omitted the
server default applies. Reusing an existing `session_id` returns the stored
display history.

Response:

```json
{
  "session_id": "hex-id",
  "history": [],
  "demo_mode": false,
  "model": "gemini-3.1-flash-lite",
  "max_correction_attempts": 2,
  "examples": ["My VPN stopped working. My name is Bob Smith."],
  "contract_version": "1.4",
  "checkpointed": true,
  "is_admin": false,
  "pending_approval": {}
}
```

`is_admin` reflects the caller's `admin` ACL tag. `pending_approval` is the
projected approval request that survives a refresh or server restart; it is `{}`
when no action is waiting. Approval argument fields are allowlisted by tool.

Each `history` item has `id`, `user`, `assistant`, and `created_at`. The
`assistant` object uses the same shape as the `final` SSE payload below.
History is re-projected through the public boundary on every read, so legacy or
manually stored records cannot expose internal tool names, full retrieved text,
or evaluator internals.

### 2.3 `DELETE /api/session/{session_id}`

```json
{ "deleted": true }
```

Deleting an unknown or expired session is idempotent and returns
`{"deleted": false}`.

### 2.4 `POST /api/chat`

Request:

```json
{
  "session_id": "hex-id",
  "message": "How do I install the VPN on Windows?",
  "demo_mode": false
}
```

`message` must be 1–8000 characters after trimming. An empty or whitespace-only
message returns HTTP `422`. Input that matches the prompt-injection/injection
guardrail policy returns HTTP `400` before the graph runs.

### 2.4.1 `POST /api/chat/resume`

Admin-only. Resumes the durable graph after an `approval_required` event:

```json
{
  "session_id": "hex-id",
  "approval_id": "approval-id-from-the-event",
  "decision": "approve",
  "reason": "optional, at most 500 characters"
}
```

`decision` must be `approve` or `reject`. The response is the same SSE contract
as `/api/chat`. If several actions are pending in one batch, the selected action
uses the requested decision and the remaining actions are rejected. No tool
runs before a valid admin decision is recorded.

Response headers:

| Header | Meaning |
| --- | --- |
| `Content-Type` | `text/event-stream` |
| `Cache-Control` | `no-cache` |
| `Connection` | `keep-alive` |
| `X-Accel-Buffering` | `no` |
| `X-Request-ID` | Correlation ID for this HTTP turn (`req_...`) |
| `X-Turn-ID` | Correlation ID for this conversation turn (`turn_...`) |

---

## 2.5 Platform endpoints (additive, authenticated)

These routes expose the M5–M13 platform layer. They do **not** change the chat
SSE event contract. All require a valid `RetrievalAccess`; admin routes require
the `admin` ACL tag and return `403` otherwise. Missing platform composition
returns `503`. Per-access rate limiting returns `429` with `Retry-After`.

| Endpoint | Contract notes |
| --- | --- |
| `GET /api/ready` | `{"status": "ready"|"degraded", "checks": {...}, "contract_version": "1.4"}` |
| `GET /api/platform/catalog` | Provider availability, tools/risk, specialist agents, guardrail policy, MCP metadata; never secrets |
| `GET /api/platform/evaluation` | Retrieval metrics (marked `measured: false` when no retriever), answer metrics, hallucination risk, contamination, release gate |
| `GET /api/platform/approvals` | Pending approval records for the caller tenant |
| `POST /api/platform/approvals/{id}` | `{"decision": "approve"|"reject"}`; `404` unknown, `409` already decided |
| `GET /api/platform/audit` | Recent redacted audit events |
| `GET /api/platform/memory/search?q=...` | Scoped by session/tenant/principal from the request, never from query parameters |
| `POST /api/platform/mcp` | JSON-RPC `initialize`, `tools/list`, `tools/call`; unknown tools return `-32601` |

The operations console in `frontend/src/components/PlatformConsole.tsx` consumes
these routes. Responses are projected and bounded; they never include prompts,
raw retrieved text, API keys, evaluator internals, or another tenant's data.

---

## 3. SSE framing

Each event uses the standard SSE format:

```text
event: <event-name>
data: <single-line JSON>

```

The JSON `data` object always includes `contract_version`, `request_id`,
`turn_id`, and `activity` for this contract version. `contract_version` is the
current string `"1.4"` and lets clients detect projection changes without
guessing from payload shape. `activity` is an additive, versioned view of the
same execution steps as `timeline`; clients may use either.

### 3.1 Event types

| Event | When | Key fields |
| --- | --- | --- |
| `assistant_start` | Immediately after the stream opens | `assistant`, `activity`, `request_id`, `turn_id`, `contract_version` |
| `status` | Planning/execution status changed | `timeline`, `activity`, `current_status`, `request_id`, `turn_id`, `contract_version` |
| `plan` | Planner produced or revised a plan | `plan`, `timeline`, `activity`, `current_status`, `contract_version` |
| `tool` | A tool call finished | `tool` (projected public payload), `timeline`, `activity`, `current_status`, `contract_version` |
| `evaluation` | The judge returned a result | `evaluation` (public fields only), `timeline`, `activity`, `current_status`, `contract_version` |
| `correction` | A failed draft is being corrected | `correction`, `timeline`, `activity`, `current_status`, `contract_version` |
| `approval_required` | A sensitive tool paused for admin approval | `approval` (projected request), `assistant`, `current_status`, `contract_version` |
| `final` | Terminal success path | `assistant` (projected, including `citations`), `session_id`, `activity`, `request_id`, `turn_id`, `contract_version` |
| `error` | Terminal failure, busy session, or internal error | `message`, projected optional `assistant`/`timeline`, `activity`, `request_id`, `turn_id`, `contract_version` |

### 3.2 `assistant` object

```json
{
  "id": "hex-id",
  "role": "assistant",
  "request_id": "req_...",
  "turn_id": "turn_...",
  "content": "Final user-facing answer",
  "pending": false,
  "verification": "verified",
  "verification_label": "Verified",
  "score": 95,
  "best_score": 95,
  "threshold": 80,
  "execution_status": "completed",
  "issues": [],
  "feedback": "",
  "timeline": [],
  "tools": [],
  "citations": [],
  "approvals": [],
  "plan": {},
  "evaluations": [],
+  "evaluation": {},
  "corrections": [],
  "correction_attempts": 0,
  "demo_mode": false,
  "created_at": "2026-12-11T12:00:00+00:00",
  "completed_at": "2026-12-11T12:00:03+00:00"
}
```

`verification` values: `verified`, `unverified`, `failed`, or `pending` while
the turn is running. `execution_status` values include `completed`, `unverified`,
`escalated`, and `error`.

### 3.3 `plan` object

```json
{
  "goal": "Resolve the VPN installation question",
  "tasks": [{"step": 1, "description": "...", "tool_hint": null}],
  "summary": "1. ...",
  "requires_tools": true,
  "status": "planned"
}
```

### 3.4 `tool` object

```json
{
  "id": "tool-0-2026-12-11T12:00:01+00:00",
  "tool": "search_vpn_knowledge_base",
  "label": "Searching Knowledge Base",
  "summary": "Searched the knowledge base for \"install VPN\"; 1 authorized source.",
  "args": {"query": "install VPN"},
  "result": "Searched the knowledge base for \"install VPN\"; 1 authorized source.",
  "result_kind": "summary",
  "success": true,
  "blocked": false,
  "duplicate": false,
  "timestamp": "2026-12-11T12:00:01+00:00",
  "citations": [
    {
      "document_id": "doc-vpn-windows",
      "title": "VPN Client Setup — Windows",
      "version": "1.0",
      "chunk_id": "chk_...",
      "section": "Installing the client",
      "snippet": "Run the installer as an administrator...",
      "score": 0.82
    }
  ],
  "evidence": [
    {
      "chunk_id": "chk_...",
      "document_id": "doc-vpn-windows",
      "snippet": "Run the installer as an administrator...",
      "truncated": false
    }
  ],
  "retrieval": {
    "backend": "pgvector",
    "k": 4,
    "latency_ms": 12.4,
    "hit_count": 1,
    "zero_hit": false,
    "top_score": 0.82
  }
}
```

`tool`, `label`, `args`, and `summary` are derived from an allowlisted
per-tool projection registry. `result_kind` is one of:

| Value | Meaning |
| --- | --- |
| `summary` | Bounded, backend-written summary (always used for the KB tool) |
| `legacy` | Bounded non-KB tool output kept for compatibility |
| `denied` | The tool was blocked, unauthorized, or not recognized |

Unknown tools are denied by default: the public payload is
`{"tool": "unsupported", "label": "Unsupported action", "args": {},
"result": "This action was not executed.", "result_kind": "denied",
"success": false, "blocked": true}`. Their original name, arguments, and output
are never serialized.

`citations`, `evidence`, and `retrieval` are present on
`search_vpn_knowledge_base` tool events. Non-retrieval tools do not include
them. `retrieval` is reduced to the public counters shown above; candidate
counts, denial counts, authorization fingerprints, and raw access metadata are
not serialized. `retrieval.backend` may be `faiss`, `pgvector`, or
`faiss-fallback`. Fallback is disabled by default and is only possible for an
explicitly enabled transient primary failure; fallback results are re-authorized
before use. Full retrieved chunk text never appears in `result`, `summary`, or
`evidence`; `evidence` contains only the same bounded snippets found in
`citations`.

### 3.5 `evaluation` object

```json
{
  "score": 95,
  "passed": true,
  "verification_status": "verified",
  "threshold": 80,
  "issues": [],
  "feedback": "Grounded in the knowledge base.",
  "judge_fallback": false,
  "needs_replan": false,
  "dimensions": {
    "Factual correctness": 95,
    "Relevance": 95,
    "RAG grounding": 95,
    "Tool selection": 95,
    "Instruction compliance": 95,
    "Response completeness": 95
  },
  "attempt": 0
}
```

Version 1.4 removes `evaluation_reason`, `suggested_correction`, and the raw
`failed_criteria` list from the public evaluation object. These internal fields
remain in graph state and drive replanning/correction. Any issue text that
mirrors a failed criterion is rewritten to reference the criterion label (for
example, "the grounding check") instead of the raw internal reason. Unknown tool
names appearing in issue text are also scrubbed to "unsupported action".

### 3.6 `correction` object

```json
{
  "attempt": 1,
  "max_attempts": 2,
  "target": "executor",
  "issues": ["The draft claims a ticket was created without tool evidence."],
  "reason": "The evaluator rejected the previous draft."
}
```

### 3.7 Timeline entries

```json
{
  "id": "tl-1",
  "phase": "planning",
  "label": "Planning",
  "detail": "Building a plan for your request",
  "status": "running",
  "kind": "status"
}
```

`status` values: `running`, `success`, `passed`, `failed`, `blocked`,
`unverified`, or `verified`. `kind` values: `status`, `tool`, `evaluation`,
`correction`, or `verification`.

### 3.8 Activity events

`activity` is the versioned, machine-readable form of the timeline. It is
derived from the same backend execution steps; it is not a second source of
truth.

```json
[
  {
    "schema_version": "1.0",
    "id": "tl-1",
    "request_id": "req_...",
    "turn_id": "turn_...",
    "phase": "tool",
    "label": "Searching Knowledge Base",
    "detail": "Query: install VPN",
    "status": "success",
    "kind": "tool",
    "timestamp": "2026-12-11T12:00:01+00:00",
    "metadata": {"tool": "search_vpn_knowledge_base"}
  }
]
```

Unknown timeline fields are retained in `metadata`, so adding a field does not
break older clients. Activity never contains prompts, chain-of-thought, tool
secrets, or raw LangGraph state.

### 3.9 Citations and retrieval metadata

Citations are derived by the backend from retrieved chunks at query time. They
are not model-generated text and must never be fabricated.

```json
{
  "document_id": "doc-vpn-windows",
  "title": "VPN Client Setup — Windows",
  "version": "1.0",
  "page": 3,
  "section": "Installing the client",
  "chunk_id": "chk_...",
  "snippet": "Run the installer as an administrator...",
  "score": 0.82
}
```

| Field | Meaning |
| --- | --- |
| `document_id` | Stable manifest/document identifier |
| `title` | Display title |
| `version` | Document version string |
| `page` | PDF page number; omitted when the source has no page |
| `section` | Heading or section label; may be omitted |
| `chunk_id` | Stable chunk identifier |
| `snippet` | Bounded excerpt (up to 240 characters) |
| `score` | Retrieval score when the backend provides one |

`assistant.citations` is deduplicated by `chunk_id` (or document/page/section
when no chunk ID is available) and is also returned in stored session history.
A zero-hit retrieval returns an explicit no-evidence context, `citations: []`,
and `retrieval.zero_hit: true`; it does not invent sources.

### 3.10 `approval_required` payload

```json
{
  "contract_version": "1.4",
  "type": "approval_required",
  "turn_id": "1",
  "session_id": "hex-id",
  "user": "The user message that triggered the pause",
  "approvals": [
    {
      "approval_id": "approval-id",
      "call_id": "call-id",
      "tool": "create_support_ticket",
      "label": "Creating Support Ticket",
      "args": {
        "employee_name": "Alice",
        "issue_type": "VPN",
        "description": "Cannot connect"
      },
      "status": "pending"
    }
  ],
  "count": 1
}
```

Only allowlisted argument fields are exposed. Unknown tools are projected as
`unsupported` with empty arguments; their name, arguments, and output never
cross the public boundary. The same projected request appears in
`assistant.approvals` and in `POST /api/session` as `pending_approval`.

---

## 4. Error behavior

| Condition | Behavior |
| --- | --- |
| Empty message | HTTP `422` before the stream opens |
| Guardrail-blocked input | HTTP `400` before the stream opens; no turn is stored |
| Missing/invalid access context | HTTP `401` before the stream opens |
| Non-admin approval resume | HTTP `403` before the stream opens |
| Session reused with a different access fingerprint | HTTP `403` before the stream opens |
| Session already processing | One `error` event: "The agent is still processing the previous message." |
| Agent exception | One terminal `error` event with `assistant.verification="failed"`; the message is generic and exception text/stack details are never serialized; no history entry is stored |
| Demo mode requested without a demo graph | Terminal `error` event; no history entry |
| Judge unavailable | `evaluation.verification_status="unavailable"`; final `assistant.verification="unverified"` |
| Repeated evaluation failure | Final `assistant.verification="failed"` with escalating copy |

---

## 5. Compatibility test references

- `tests/test_web_ui.py` asserts event ordering, payload fields, activity
  correlation, history, busy-session behavior, error handling, and correlation
  IDs.
- `tests/test_web_citations.py` asserts final-payload/history citations and the
  zero-hit no-evidence path.
- `tests/test_rag_retrieval.py` covers the retriever adapters, strict access
  validation, tenant/ACL filters, final-k authorization, transient-only
  fallback, citations, and error mapping.
- `tests/test_web_access.py` covers HTTP 401/403 behavior and session access
  binding.
- `tests/test_durable_execution.py` covers checkpoint restart, graph HITL
  interrupts, admin resume, and projected pending approvals.
- `tests/test_public_payloads.py` covers approval argument allowlisting and
  unknown-tool withholding.
- `tests/test_retrieval_graph_boundary.py` covers graph authorization-artifact
  verification (including denial of content-only KB tools) and cross-turn
  access binding.
- `tests/test_retrieval_sql_policy.py` covers pgvector predicates, ordering, and
  returned-row post-checks.
- `tests/test_rag_pgvector.py` is the opt-in PostgreSQL integration test for
  migrations, health, ingestion, search, and ACL exclusion (requires
  `TEST_DATABASE_URL`).
- `tests/test_activity.py` covers the versioned activity contract.
- `tests/test_public_payloads.py` covers the allowlisted projection registry,
  unknown-tool denial, KB summary/evidence projection, and evaluator-field
  removal.
- `tests/test_public_boundaries.py` is the end-to-end security regression suite:
  it injects legacy/raw history, streams unknown tools and evaluator internals,
  and asserts that SSE events, final payloads, history reads, and error paths
  never expose internal sentinels.
- `frontend/src/api/normalize.test.ts` (Vitest) and `web/contract.test.js`
  (Node test runner) assert the client-side allowlists independently.
- `tests/test_tool_contract.py` covers policy, retry, timeout, and error
  taxonomy.
- `tests/test_observability.py` covers structured telemetry helpers.
- `tests/test_web_platform.py` covers authentication (401), admin enforcement
  (403), absent-platform behavior (503), readiness, rate limiting (429), MCP, and
  approval decisions for the platform routes.
- `tests/test_platform.py` covers the provider registry, guardrails, audit,
  memory isolation, approvals, tool registry/MCP, multi-agent routing, and
  evaluation metrics.
- `support_agent/regression.py` runs the fixed evaluation dataset.

Any breaking change to this contract requires an ADR in `ARCHITECTURE.md` and a
parallel-run period for the legacy UI.

---

## 6. Version history

| Version | Date | Change |
| --- | --- | --- |
| 1.0 | 2026-12-11 | Frozen M0 compatibility baseline |
| 1.1 | 2026-12-12 | Additive versioned `activity` arrays on every SSE event; activity tests |
| 1.2 | 2026-12-12 | Additive `assistant.citations`, KB tool `citations`/`retrieval`, zero-hit evidence path, and citation tests |
| 1.3 | 2026-12-12 | Fail-closed retrieval access at the HTTP boundary (401/403), authorization-scoped citations/retrieval, and access-binding tests |
| 1.4 | 2026-12-13 | Public/internal payload separation: allowlisted tool projection, deny-by-default unknown tools, bounded KB summaries/evidence, removal of evaluator internals, `contract_version` on every event/response, and history re-projection |
| 1.4 + platform addendum | 2026-12-13 | Additive `/api/ready` and `/api/platform/*` routes (catalog, evaluation, approvals, audit, memory search, MCP). Chat and SSE shapes are unchanged; platform responses are authenticated and admin-gated |
| 1.4 + HITL addendum | 2026-12-14 | Additive `approval_required` SSE event, `POST /api/chat/resume`, `assistant.approvals`, session `is_admin`/`pending_approval`, and allowlisted approval arguments. Existing frames remain compatible; contract version stays 1.4 |
