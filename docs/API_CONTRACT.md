# NEXUS API and SSE Event Contract

- **Version:** 1.3 (fail-closed retrieval access, HTTP 401/403 semantics, and authorization-scoped retrieval metadata; 1.2 remains compatible for authorized callers)
- **Date:** 2026-12-12
- **Source of truth:** `support_agent/web.py`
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
| `GET` | `/static/*` | Vanilla UI assets | Static files |

### Access control

`/api/session`, `/api/chat`, and `DELETE /api/session/{id}` resolve a trusted
`RetrievalAccess` at the HTTP boundary. `create_app()` accepts an
`access_resolver`; otherwise the explicit `AgentRuntime.access_context` is
used. There is no anonymous fallback.

- Missing or invalid access → HTTP `401` with `{"detail": "Authentication required."}`.
- Existing session used under a different access fingerprint → HTTP `403`.
- Health endpoints remain public and expose no identity or retrieval content.

Chat requests never accept tenant, principal, or ACL identity in the JSON body.

### 2.1 `GET /api/health`

```json
{
  "status": "ok",
  "model": "gemini-3.1-flash-lite",
  "tracing": false,
  "demo_available": true,
  "max_correction_attempts": 2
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
  "examples": ["My VPN stopped working. My name is Bob Smith."]
}
```

Each `history` item has `id`, `user`, `assistant`, and `created_at`. The
`assistant` object uses the same shape as the `final` SSE payload below.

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
message returns HTTP `422`.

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

## 3. SSE framing

Each event uses the standard SSE format:

```text
event: <event-name>
data: <single-line JSON>

```

The JSON `data` object always includes `request_id`, `turn_id`, and
`activity` for this contract version. `activity` is an additive, versioned view
of the same execution steps as `timeline`; clients may use either.

### 3.1 Event types

| Event | When | Key fields |
| --- | --- | --- |
| `assistant_start` | Immediately after the stream opens | `assistant`, `activity`, `request_id`, `turn_id` |
| `status` | Planning/execution status changed | `timeline`, `activity`, `current_status`, `request_id`, `turn_id` |
| `plan` | Planner produced or revised a plan | `plan`, `timeline`, `activity`, `current_status` |
| `tool` | A tool call finished | `tool` (with `citations`/`retrieval` for the KB tool), `timeline`, `activity`, `current_status` |
| `evaluation` | The judge returned a result | `evaluation`, `timeline`, `activity`, `current_status` |
| `correction` | A failed draft is being corrected | `correction`, `timeline`, `activity`, `current_status` |
| `final` | Terminal success path | `assistant` (including `citations`), `session_id`, `activity`, `request_id`, `turn_id` |
| `error` | Terminal failure, busy session, or internal error | `message`, optional `assistant`/`timeline`, `activity`, `request_id`, `turn_id` |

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
  "plan": {},
  "evaluations": [],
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
  "args": {"query": "install VPN"},
  "result": "Retrieved knowledge-base text",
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
  "retrieval": {
    "backend": "pgvector",
    "k": 4,
    "latency_ms": 12.4,
    "hit_count": 1,
    "zero_hit": false,
    "top_score": 0.82,
    "policy_version": "p0-2.1",
    "authorized_hit_count": 1,
    "candidate_count": 4,
    "denied_count": 3,
    "fallback_used": false,
    "primary_error_category": ""
  }
}
```

`citations` and `retrieval` are present on
`search_vpn_knowledge_base` tool events. Non-retrieval tools do not include
them. `retrieval.backend` may be `faiss`, `pgvector`, or `faiss-fallback`.
Fallback is disabled by default and is only possible for an explicitly enabled
transient primary failure; fallback results are re-authorized before use.
Authorization evidence (access fingerprint and raw access metadata) is not
serialized to clients.

### 3.5 `evaluation` object

```json
{
  "score": 95,
  "passed": true,
  "verification_status": "verified",
  "threshold": 80,
  "issues": [],
  "feedback": "Grounded in the knowledge base.",
  "evaluation_reason": "Grounded in the knowledge base.",
  "judge_fallback": false,
  "needs_replan": false,
  "failed_criteria": [],
  "suggested_correction": "",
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

---

## 4. Error behavior

| Condition | Behavior |
| --- | --- |
| Empty message | HTTP `422` before the stream opens |
| Missing/invalid access context | HTTP `401` before the stream opens |
| Session reused with a different access fingerprint | HTTP `403` before the stream opens |
| Session already processing | One `error` event: "The agent is still processing the previous message." |
| Agent exception | One terminal `error` event with `assistant.verification="failed"`; no history entry is stored |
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
- `tests/test_retrieval_graph_boundary.py` covers graph authorization-artifact
  verification (including denial of content-only KB tools) and cross-turn
  access binding.
- `tests/test_retrieval_sql_policy.py` covers pgvector predicates, ordering, and
  returned-row post-checks.
- `tests/test_rag_pgvector.py` is the opt-in PostgreSQL integration test for
  migrations, health, ingestion, search, and ACL exclusion (requires
  `TEST_DATABASE_URL`).
- `tests/test_activity.py` covers the versioned activity contract.
- `tests/test_tool_contract.py` covers policy, retry, timeout, and error
  taxonomy.
- `tests/test_observability.py` covers structured telemetry helpers.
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
