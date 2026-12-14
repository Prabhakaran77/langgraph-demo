# 05 — Frontend, API, and the SSE Lifecycle

> **Status:** the vanilla client and the public HTTP/SSE contract are
> implemented and verified offline. The React client is an opt-in preview with
> lint/test/build coverage, but it does not yet have in-chat approval cards or
> full durable-history parity. Token-level streaming is not implemented.
> **Prerequisites:** HTTP, JSON, Server-Sent Events (SSE), browser `fetch`, and
> basic React state.
> **Reference deep dives:** [`docs/API_CONTRACT.md`](../API_CONTRACT.md),
> [`frontend/README.md`](../../frontend/README.md),
> [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md).

---

## Status at a glance

| Capability | Status | Notes |
| --- | --- | --- |
| Vanilla HTML/CSS/JS client | **Implemented and verified offline** | Default UI, no build step |
| React + TypeScript + Vite client | **Implemented and verified offline** | Opt-in preview |
| SSE streamed turn | **Implemented and verified offline** | `POST /api/chat` |
| Typed workflow timeline | **Implemented and verified offline** | `timeline` and `activity` |
| Plan and tool cards | **Implemented and verified offline** | Bounded public payloads |
| Citations and evidence | **Implemented and verified offline** | Backend-derived, not model-generated |
| In-chat approval cards | **Implemented and verified offline (vanilla)** | React parity missing |
| Durable history restore | **Implemented and verified offline (vanilla)** | React uses the same API |
| Stop a stream | **Implemented and verified offline** | Client aborts the HTTP request |
| Automatic stream resume | **Not implemented** | Refresh restores history, not an in-flight stream |
| Token-level streaming | **Not implemented** | Events are node/tool granularity |
| Full accessibility audit | **Planned / deferred** | Basic keyboard and focus behavior exists |
| Multi-tab session coordination | **Not implemented** | Last writer wins on session state |

The status vocabulary is defined in the
[learning-guide index](README.md#status-labels-used-everywhere).

---

## 1. Two clients, one public contract

### 1. What is it?

NEXUS has a dependency-free vanilla client (`web/`) and an opt-in React preview
(`frontend/`). Both consume the same FastAPI backend and the same SSE event
contract. The backend, not either client, owns graph execution, retrieval
authorization, tool policy, and public projection.

### 2. Why do we need it?

A stable contract lets the project migrate to a richer UI without rewriting the
agent or maintaining two backends. Keeping the vanilla client as the default
also means the demo still works if Node, a bundler, or the React build is
unavailable.

### 3. How does it work?

```text
web/index.html + app.js + contract.js ─┐
                                       ├── HTTP/SSE ── FastAPI ── LangGraph
frontend/src (React + Vite) ───────────┘
```

The backend projects internal records through
`support_agent/public_payloads.py`. The vanilla client re-applies an allowlist in
`web/contract.js`; the React client re-applies normalizers in
`frontend/src/api/normalize.ts`. The contract version is `1.4`; additive changes
are allowed, breaking renames are not.

### 4. How does NEXUS use it?

`web_app.py` serves the vanilla UI at `/` and the static assets. The React
client runs on Vite's development server and proxies `/api`, `/health`, and
`/static` to the backend. The backend does not know which client is connected;
both receive the same projected payloads.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Vanilla markup and styles | `web/index.html`, `web/styles.css` |
| Vanilla behavior | `web/app.js` |
| Vanilla allowlist | `web/contract.js` |
| React entry point | `frontend/src/main.tsx`, `frontend/src/App.tsx` |
| React API/streaming | `frontend/src/api/client.ts` |
| React state | `frontend/src/hooks/useChat.ts` |
| Backend projection | `support_agent/public_payloads.py` |
| Contract document | `docs/API_CONTRACT.md` |

### 6. Execution flow

1. The browser loads the vanilla UI or the Vite-served React app.
2. The client creates or restores a session.
3. A user message triggers `POST /api/chat`.
4. The backend streams projected events.
5. The client reduces events into an assistant message.
6. A terminal event closes the turn.

### 7. Example

A developer opens `http://127.0.0.1:8000` and uses the vanilla client. Another
developer runs `npm run dev` in `frontend/` and opens port 5173. Both see the
same conversation when they use the same session id and identity; neither can
see internal prompts or raw graph state.

### 8. Trade-offs

Two clients double the UI maintenance and test surface. The contract and shared
normalizers reduce the risk, but parity gaps remain. The React client provides a
more maintainable component model; the vanilla client is immediately runnable
and has the more complete approval flow today.

### 9. Interview questions

1. **Why keep the vanilla client after building React?**
   It is the fallback and the reference implementation of the contract. It also
   avoids a Node toolchain requirement for the core demo.
2. **Who enforces the public payload boundary?**
   The backend projection is authoritative; client allowlists are defense in
   depth.
3. **What does “frozen contract” mean?**
   Field names and event names are not renamed in place. New fields may be
   added, and clients must ignore what they do not know.

---

## 2. Session bootstrap and durable history

### 1. What is it?

A session is the conversation container. Bootstrapping loads an existing session
or creates a new one, then reconstructs the display history from the server's
projected turns.

### 2. Why do we need it?

The browser needs a stable id across refreshes, and the server needs to bind that
id to an access context. History cannot be trusted from localStorage because it
may be stale, tampered with, or projected under an older policy. The server must
be the source of truth.

### 3. How does it work?

`POST /api/session` accepts an optional `session_id` and `demo_mode`. The backend
resolves access, binds the fingerprint, loads or creates the durable session, and
returns:

- `session_id`
- `demo_mode`
- `model`
- `max_correction_attempts`
- `is_admin`
- `history`
- `pending_approval`
- contract metadata

The vanilla client stores only the session id and demo preference in browser
storage. On boot it reopens the session and rebuilds messages from
`history`; if a pending approval exists, it also renders an approval card.

### 4. How does NEXUS use it?

The vanilla client calls `initSession()` on boot and before the first message.
The React client's `useChat` bootstraps a session and stores a conversation index
locally for its sidebar. The session row is durable in SQLite, so a server
restart does not erase history.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Session endpoint | `support_agent/web.py` (`/api/session`) |
| Durable session store | `support_agent/platform/sessions.py` |
| Vanilla bootstrap | `web/app.js` (`initSession`) |
| React bootstrap | `frontend/src/hooks/useChat.ts` (`ensureSession`, `boot`) |
| React API call | `frontend/src/api/client.ts` (`openSession`) |

### 6. Execution flow

1. Read a stored session id, if any.
2. `POST /api/session`.
3. The backend resolves identity and checks the fingerprint.
4. It loads or creates the session.
5. It projects history and any pending approval.
6. The client replaces its message list with the projected history.
7. The composer becomes available.

### 7. Example

A user refreshes after a completed turn. The client sends the stored session id.
The server returns both user and assistant turns from `web_sessions`, with
citations and verification status. The client does not re-run the graph.

### 8. Trade-offs

Server-side history is durable and policy-controlled, but every boot costs a
request and a projection pass. Browser storage is convenient for the session id
but is not authoritative. A stale session id after TTL pruning results in a new
session; the UI should handle that gracefully.

### 9. Interview questions

1. **Why not store the whole conversation in localStorage?**
   It can be tampered with, becomes stale, and may contain data the server would
   now deny. The server must re-project history.
2. **What is `is_admin` used for?**
   The UI uses it to decide whether to show approval actions. The server still
   enforces the admin role on the resume route.
3. **What happens if the session expired?**
   The store prunes it, and a new session is created. The prior history is not
   silently resurrected.

---

## 3. SSE transport and framing

### 1. What is it?

Server-Sent Events is a one-way streaming protocol over HTTP. The server sends
named events with JSON data; the browser reads them incrementally from the
response body. NEXUS uses `POST /api/chat` with `text/event-stream`, not the
browser's `EventSource` API, because the request needs a JSON body.

### 2. Why do we need it?

A support turn can take seconds and involves planning, retrieval, tools,
evaluation, and correction. Waiting for one final JSON response hides progress
and makes the UI feel broken. SSE lets the server push status immediately while
keeping a simple HTTP request/response lifecycle.

### 3. How does it work?

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant C as Client
    participant A as FastAPI
    participant G as LangGraph
    participant T as Tools / Retrieval

    U->>C: Send message
    C->>A: POST /api/chat (JSON)
    A->>A: resolve access, rate limit, guardrails
    A->>G: stream(updates + values)
    A-->>C: assistant_start
    G->>G: planner
    A-->>C: plan
    G->>T: tool call
    T-->>G: result
    A-->>C: tool
    G->>G: evaluator
    A-->>C: evaluation
    alt failed and attempts remain
        G->>G: correction
        A-->>C: correction
    end
    G-->>A: final state
    A-->>C: final
    C-->>U: Render answer, citations, timeline
```

The response headers disable caching and proxy buffering and include
`X-Request-ID` and `X-Turn-ID`. Each frame is:

```text
event: <name>
data: <single-line JSON>

```

Every data object carries `contract_version`, `request_id`, `turn_id`, and,
where applicable, `timeline`, `activity`, and `current_status`.

### 4. How does NEXUS use it?

The backend's `TurnRecorder` converts LangGraph node updates into events. The
generator yields `_sse(event, payload)` strings. The vanilla client reads the
body with `response.body.getReader()` and a `TextDecoder`; the React client uses
the same technique in `streamChat()`. Neither uses `EventSource`, so both can
send a POST body and an `AbortSignal`.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| SSE frame encoder | `support_agent/web.py` (`_sse`) |
| Event recorder | `support_agent/web.py` (`TurnRecorder`) |
| Stream generator | `support_agent/web.py` (chat generator) |
| Vanilla parser | `web/app.js` (`streamTurn`, `processBlock`) |
| React parser | `frontend/src/api/client.ts` (`parseEventBlock`, `streamChat`) |

### 6. Execution flow

1. The client sends a JSON request and keeps the response body reader.
2. The server resolves access and validates input before opening the stream.
3. It yields `assistant_start`.
4. Node updates produce `plan`, `tool`, `evaluation`, and `correction`.
5. A terminal `final`, `approval_required`, or `error` ends the turn.
6. The client cancels the reader on stop or unmount.

### 7. Example

A knowledge-base turn streams:

```text
event: assistant_start
data: {"assistant":{...},"contract_version":"1.4",...}

event: plan
data: {"plan":{...},"timeline":[...],"contract_version":"1.4",...}

event: tool
data: {"tool":{"tool":"search_vpn_knowledge_base",...},"timeline":[...],...}

event: final
data: {"assistant":{...},"session_id":"...","contract_version":"1.4"}
```

The UI updates after each frame instead of waiting for the final answer.

### 8. Trade-offs

SSE is simpler than WebSockets and works through most proxies with buffering
disabled. It is one-way, so approvals use a second POST. Corporate proxies can
still buffer or time out long streams. The current events are node-level, not
token-level, so the UI shows phases rather than a typing effect.

### 9. Interview questions

1. **Why not use `EventSource`?**
   `EventSource` only supports GET and cannot send the JSON body or custom
   headers this API needs. `fetch` plus a stream reader is the right fit.
2. **Why disable proxy buffering?**
   Otherwise the proxy may hold frames until the response ends, defeating
   progressive rendering.
3. **What makes a turn terminal?**
   `final`, `approval_required`, or `error`. The client must not leave a
   placeholder spinning after one of these.

---

## 4. Event reduction and client state

### 1. What is it?

Event reduction is the process of folding each SSE event into a single assistant
message object. The client keeps one source of truth per turn: content,
verification, timeline, plan, tools, citations, evaluations, corrections, and
approvals.

### 2. Why do we need it?

Events arrive incrementally and may repeat timeline entries. Rendering each event
as a separate message would produce a fragmented UI. A reducer gives a stable
message id, merges repeated tools by id, deduplicates citations, and keeps the
composer state consistent.

### 3. How does it work?

```mermaid
stateDiagram-v2
    [*] --> Pending: user sends
    Pending --> Planning: assistant_start
    Planning --> Executing: plan / tool
    Executing --> Evaluating: evaluation
    Evaluating --> Correcting: failed + attempts remain
    Correcting --> Executing: correction
    Evaluating --> Completed: verified
    Evaluating --> Unverified: judge unavailable
    Evaluating --> Failed: attempts exhausted
    Executing --> AwaitingApproval: approval_required
    AwaitingApproval --> Executing: approved resume
    AwaitingApproval --> Failed: rejected
    Pending --> Error: HTTP/SSE error
    Planning --> Stopped: user abort
```

Each event patches the assistant by id. Timeline arrays replace the prior
timeline because the backend sends the complete current view. Tools are upserted
by id; citations are merged by `chunk_id` or document/page/section. Terminal
events set `pending=false` and clear the composer status.

### 4. How does NEXUS use it?

The vanilla client keeps a `state.messages` array and calls `renderAll()` after
each event. The React client uses `patchAssistant()` inside `useChat`, updating
the placeholder message with functional `setMessages`. Both keep the pending
assistant id stable across events.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Vanilla event switch | `web/app.js` (`applyEvent`) |
| Vanilla assistant shape | `web/app.js` (`createPendingAssistant`, `normalizeAssistant`) |
| React event switch | `frontend/src/hooks/useChat.ts` (`streamTurn`) |
| React patch helper | `frontend/src/hooks/useChat.ts` (`patchAssistant`) |
| React types | `frontend/src/api/types.ts` |

### 6. Execution flow

1. Create a pending assistant message.
2. Push the user message and placeholder.
3. On `assistant_start`, adopt the server id and correlation ids.
4. On each event, patch the matching message.
5. Merge citations and tools without duplicates.
6. On terminal events, stop the pending state.
7. On failure, mark running timeline rows failed.

### 7. Example

A tool event arrives twice for the same call id (running, then success). The
client replaces the existing tool entry rather than appending a duplicate. The
timeline shows one row moving from `running` to `success`.

### 8. Trade-offs

A single mutable assistant object is simple to render but easy to corrupt if an
event handler forgets to clear `pending`. Full timeline replacement is
idempotent but sends more data than a delta. React's immutable updates are
safer but more verbose; the vanilla client relies on disciplined mutation and a
full re-render.

### 9. Interview questions

1. **Why replace the timeline instead of appending deltas?**
   The backend already maintains the complete ordered view; replacement avoids
   drift when a node updates an earlier entry.
2. **How are citations deduplicated?**
   By `chunk_id`, falling back to document/page/section when no chunk id exists.
3. **What must every terminal path do?**
   Set `pending=false`, clear the status, and close any running timeline rows.

---

## 5. Timeline and activity

### 1. What is it?

The timeline is the human-readable sequence of phases in a turn: planning,
searching, checking an account, evaluating, correcting, and finalizing.
`activity` is the machine-readable projection of the same steps.

### 2. Why do we need it?

Users need to know what the agent is doing and why a turn is slow. Operators need
structured steps for debugging and metrics. A timeline also makes correction and
approval states visible instead of hiding them behind a spinner.

### 3. How does it work?

Each entry has `id`, `phase`, `label`, `detail`, `status`, `kind`, and optional
tool/attempt fields. Statuses include `running`, `success`, `passed`, `failed`,
`blocked`, `unverified`, and `verified`. `activity_from_timeline()` adds
`schema_version`, request/turn ids, timestamps, and metadata.

The backend sends the full timeline on every event. The client renders icons and
colors from status and kind, not from free text.

### 4. How does NEXUS use it?

`TurnRecorder` starts a planning row, closes it when the plan arrives, adds tool
rows per call, adds evaluation rows per attempt, and adds correction rows. On an
early error it calls `close_running()` so no row is left spinning. The vanilla
client renders the timeline in a collapsible panel; React has
`ActivityTimeline.tsx`.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Timeline construction | `support_agent/web.py` (`TurnRecorder`) |
| Activity projection | `support_agent/activity.py` (`activity_from_timeline`) |
| Public bounds | `support_agent/public_payloads.py` (`project_timeline`) |
| Vanilla rendering | `web/app.js` (`renderTimeline`, `timelineGlyph`) |
| React rendering | `frontend/src/components/ActivityTimeline.tsx` |

### 6. Execution flow

1. The turn starts a planning row.
2. The planner update closes planning and opens the next step.
3. Tool results add or update tool rows.
4. The evaluator adds an evaluation row.
5. Correction adds a correction row and routes back.
6. Finalization closes remaining rows and sets the verification badge.

### 7. Example

A failed first answer shows:

```text
✓ Planning
✓ Searching Knowledge Base
✓ Evaluating Response — score 62, passed false
↻ Correcting Response — attempt 1 of 2
✓ Evaluating Response — score 91, passed true
✓ Verified
```

### 8. Trade-offs

Detailed timelines increase payload size and UI complexity. They also expose
implementation phases that a user may not need. NEXUS keeps labels friendly and
puts technical detail behind a collapsible panel. Activity is additive, so a
client can ignore it and use `timeline`.

### 9. Interview questions

1. **Why keep both `timeline` and `activity`?**
   `timeline` is for display; `activity` is a versioned, structured contract for
   clients and tests.
2. **What happens to running rows on an error?**
   They are closed as failed/blocked so the UI does not show an infinite spinner.
3. **Does the timeline contain chain-of-thought?**
   No. It contains phase labels, tool names, bounded details, and statuses.

---

## 6. Plan and tool activity

### 1. What is it?

The plan is the planner's ordered task list. Tool activity is the record of each
tool call, its allowlisted arguments, its bounded result, and whether it
succeeded, failed, was blocked, or was a duplicate.

### 2. Why do we need it?

The plan explains the agent's intended approach. Tool activity gives the user and
operator an audit trail of what actually happened. Together they make the agent
reviewable rather than a black box.

### 3. How does it work?

The planner emits an `ExecutionPlan` with a goal, tasks, optional tool hints, and
whether tools are required. `project_plan()` bounds the tasks and exposes only
safe fields. Tool records pass through `project_tool()`: known tools only,
allowlisted args per tool, bounded summaries, and approved citations. Internal
error text and raw retrieval context are not serialized.

### 4. How does NEXUS use it?

The vanilla client renders the plan in a collapsible section and each tool in a
card with status, arguments, result summary, and citations. React has `PlanView`
and `ToolActivity` components. Both hide the raw graph state.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Plan projection | `support_agent/public_payloads.py` (`project_plan`) |
| Tool projection | `support_agent/public_payloads.py` (`project_tool`) |
| Vanilla plan/tool UI | `web/app.js` (`renderPlan`, `renderTools`, `renderToolItem`) |
| React plan/tool UI | `frontend/src/components/PlanView.tsx`, `ToolActivity.tsx` |
| Tool allowlists | `web/contract.js`, `frontend/src/api/normalize.ts` |

### 6. Execution flow

1. The planner emits a plan update.
2. The backend projects and streams it.
3. The executor calls a tool.
4. The tools node records the result.
5. The backend projects the tool and streams it.
6. The client upserts the tool card.
7. The evaluator uses the same evidence internally.

### 7. Example

A user asks to reactivate Bob Smith's VPN. The plan lists “Check Bob Smith's VPN
account” and “Reactivate if inactive.” The tool card shows
`check_vpn_user({"employee_name":"Bob Smith"})` and a summary “Account inactive;
reactivated.” The raw SQL and internal row data are not sent.

### 8. Trade-offs

Allowlisting arguments improves safety but can hide debugging context. Friendly
labels improve UX but can diverge from the internal tool name if not tested. The
plan can also be wrong; it is a proposal, not proof that the tool ran.

### 9. Interview questions

1. **Why show tool arguments at all?**
   They let a user or approver verify what the agent is about to do. NEXUS shows
   only an allowlist, not arbitrary model-generated fields.
2. **What does `duplicate: true` mean?**
   The operation ledger replayed a prior result instead of executing the side
   effect again.
3. **Is the plan authoritative?**
   No. The executor may choose different tools; the timeline and tool records
   show what actually happened.

---

## 7. Citations and evidence

### 1. What is it?

A citation is a structured reference to a retrieved chunk: document id, title,
version, page, section, chunk id, bounded snippet, and score. Evidence is the
approved snippet attached to a tool result.

### 2. Why do we need it?

Citations let the user verify an answer and distinguish grounded knowledge from
model memory. They also make retrieval failures visible: a zero-hit search must
show no sources rather than invented ones.

### 3. How does it work?

The retrieval layer builds `RetrievalHit` objects. `build_citations()` normalizes
and deduplicates them. The KB tool returns a citation artifact. The graph
re-checks authorization evidence, and the public projection caps the number and
length of citations. The client merges citations by chunk id and renders them
under the answer.

### 4. How does NEXUS use it?

The vanilla client renders source cards with title, section, page, snippet, and
score. React has `CitationList.tsx`. A zero-hit result produces
`citations: []` and `retrieval.zero_hit: true`; the UI should not show a source
card.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Citation construction | `support_agent/rag/citations.py` (`build_citations`) |
| Public citation projection | `support_agent/public_payloads.py` (`project_citations`) |
| Vanilla rendering | `web/app.js` (`renderSources`) |
| React rendering | `frontend/src/components/CitationList.tsx` |
| Contract | `docs/API_CONTRACT.md` §3.9 |

### 6. Execution flow

1. The KB tool retrieves authorized hits.
2. Citations are built from the hits.
3. The graph records them with the tool result.
4. The backend projects bounded public citations.
5. The client merges and renders them.
6. The answer text may reference `[S1]`, `[S2]`, and so on.

### 7. Example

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

The UI shows one source card. The model did not invent the snippet; it came from
the retrieved chunk.

### 8. Trade-offs

Citations can create false confidence if the retrieved chunk is irrelevant. The
snippet is bounded, so it may omit surrounding context. Scores are
backend-specific and not comparable across FAISS and pgvector. Citations prove
provenance, not correctness.

### 9. Interview questions

1. **Are citations generated by the model?**
   No. They are derived from retrieved chunks by the backend.
2. **What should a zero-hit retrieval show?**
   No citations and an explicit no-evidence signal; never fabricated sources.
3. **Why deduplicate citations?**
   The same chunk can appear in multiple tool results or correction attempts.

---

## 8. Approval cards and resume

### 1. What is it?

An approval card is the UI for a paused sensitive tool. It shows the tool,
allowlisted arguments, a warning, and approve/reject actions for administrators.
Resuming sends the decision to `/api/chat/resume`.

### 2. Why do we need it?

The backend can pause the graph, but a human needs a clear, low-friction way to
review the exact action. The UI must not let a non-admin approve, and it must not
hide the arguments behind a generic “continue” button.

### 3. How does it work?

The backend emits `approval_required` with a projected approval request. The
vanilla client stores it in `state.pendingApproval`, renders a card, and disables
the composer until it is resolved. Approve/reject calls `streamTurn` on
`/api/chat/resume` with the session id, approval id, decision, and optional
reason. The response is another SSE stream, because resume continues the graph.

### 4. How does NEXUS use it?

The vanilla client checks `state.isAdmin` before showing actions.
`resumeApproval()` keeps the prior card state so a failed resume can restore it.
On success, the graph either finishes or pauses again for another approval. The
React preview has a platform approval queue in `PlatformConsole`, but its chat
stream parser does not handle `approval_required`, so it cannot render in-chat
approval cards yet.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Approval request projection | `support_agent/public_payloads.py` (`project_approval_request`) |
| Backend resume | `support_agent/web.py` (`/api/chat/resume`) |
| Vanilla card | `web/app.js` (`renderApprovals`, `resumeApproval`) |
| Vanilla admin check | `web/app.js` (`state.isAdmin`) |
| React platform queue | `frontend/src/components/PlatformConsole.tsx` |
| React stream parser gap | `frontend/src/api/client.ts` (`knownEvents`) |

### 6. Execution flow

1. The graph pauses and emits `approval_required`.
2. The client stores the pending request and renders the card.
3. The composer is blocked.
4. An administrator approves or rejects.
5. The client posts to `/api/chat/resume`.
6. The backend verifies admin, session, approval id, tool, and args.
7. The graph resumes or terminates.
8. The client renders the next events.

### 7. Example

The card shows:

```text
Human approval required
provision_vpn_user
{"employee_name": "Dana Lee"}
[Approve & resume] [Reject]
```

A non-admin sees the waiting state and the explanation that an administrator must
decide. The server would return 403 if a non-admin called the resume route
directly.

### 8. Trade-offs

Cards add UI complexity and require durable state. The React parity gap is a
real limitation, not a cosmetic one. Approval is only as good as the reviewer's
attention; the UI should show exact arguments and avoid overwhelming approvers
with low-risk actions.

### 9. Interview questions

1. **Why does resume return SSE instead of JSON?**
   It continues the same graph and can produce tools, evaluation, another
   approval, or a final answer.
2. **Why check `isAdmin` in the UI if the server enforces it?**
   To avoid showing actions that will fail. The server remains authoritative.
3. **What happens if multiple approvals are pending?**
   The current client targets the first action; the documented behavior rejects
   the remaining actions if a batch decision is used. The UI should make the
   selected action explicit.

---

## 9. Stop, retry, errors, and reconnects

### 1. What is it?

These are the client-side controls for an interrupted or failed turn. Stop
aborts the HTTP stream. Retry sends the last user message again. Errors render a
failure state. Reconnect restores the session and history after a network or
server interruption.

### 2. Why do we need it?

Streams can stall, users change their minds, and servers can restart. Without
explicit controls, the UI can leave a placeholder spinning forever or silently
duplicate a message.

### 3. How does it work?

The client uses an `AbortController` per turn. Stop calls `abort()`, marks the
assistant as stopped, and closes running timeline rows. The vanilla client's
`streamTurn` throws if the stream ends without a terminal event. Retry resends
the last user text. Reconnect calls `/api/session` to restore server-side
history and pending approvals.

### 4. How does NEXUS use it?

The vanilla client has a stop control and a retry path; the React client has
`stop()` and `retry()` in `useChat`. A failed turn is marked `failed`, not
`verified`. The UI never turns a transport error into a successful answer.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Vanilla stop/error handling | `web/app.js` (`sendMessage`, `streamTurn`, `failRunningTimeline`) |
| Vanilla reconnect | `web/app.js` (`initSession`) |
| React stop/retry | `frontend/src/hooks/useChat.ts` (`stop`, `retry`) |
| React abort | `frontend/src/hooks/useChat.ts` (`AbortController`) |
| Terminal error contract | `docs/API_CONTRACT.md` §4 |

### 6. Execution flow

1. Start a turn with an `AbortController`.
2. On stop, abort the fetch and mark the assistant stopped.
3. On a transport error, mark failed and show a generic message.
4. On retry, resend the last user message.
5. On reconnect, reopen the session and restore history.
6. If an approval is pending, restore that state instead of resending.

### 7. Example

A user closes a laptop mid-turn. The stream aborts. On return, the client reopens
the session; the server may have completed the turn or may have no history entry
if the turn failed. The UI shows the server truth rather than a local guess.

### 8. Trade-offs

Aborting the client does not necessarily cancel the server-side graph. The
server may continue and persist a turn, so reconnect can reveal an answer the
user thought they stopped. A true cancellation protocol would need a server-side
cancel token and graph interruption.

### 9. Interview questions

1. **Does aborting `fetch` stop the LangGraph run?**
   Not reliably. It closes the client connection; the server may continue.
2. **Why is a transport error not an unverified answer?**
   There may be no answer at all. The UI should show a failure, not a verification
   badge.
3. **What is the safest recovery after a network error?**
   Reopen the session and read the server's projected history and pending state.

---

## 10. Vanilla client implementation

### 1. What is it?

The vanilla client is a dependency-free HTML/CSS/JavaScript application in
`web/`. It uses DOM APIs directly, keeps a single `state` object, and re-renders
messages after each event.

### 2. Why do we need it?

It is the default UI, requires no build step, and is easy to run in a fresh
clone. It is also a reference for the contract and for approval handling.

### 3. How does it work?

`web/index.html` defines the shell and templates. `web/app.js` owns state,
fetching, SSE parsing, rendering, event binding, and approval resume.
`web/contract.js` normalizes public payloads and applies allowlists. Rendering
uses `textContent` for plain text and a small Markdown renderer for headings,
lists, code, emphasis, and safe links.

### 4. How does NEXUS use it?

`web_app.py` serves the static files at `/`. The client stores the session id and
demo preference in browser storage, restores history from the server, and renders
the workflow timeline, plan, tools, citations, verification badge, and approval
cards.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Shell | `web/index.html` |
| Styles | `web/styles.css` |
| State and behavior | `web/app.js` |
| Contract helpers | `web/contract.js` |
| Static serving | `support_agent/web.py` (`/`, `StaticFiles`) |

### 6. Execution flow

1. `boot()` binds events and calls `initSession()`.
2. `sendMessage()` pushes the user message and a pending assistant.
3. `streamChat()` reads SSE frames.
4. `applyEvent()` patches the assistant.
5. `renderAll()` updates the DOM.
6. Approval cards call `resumeApproval()`.

### 7. Example

The timeline is rendered with a status glyph and label. Tool cards can be
expanded to show allowlisted arguments and a bounded result. Citations appear
below the answer with page/section metadata.

### 8. Trade-offs

No build step means no framework overhead and no dependency supply chain, but
manual DOM updates and a hand-written Markdown renderer are harder to maintain.
The vanilla client has the most complete approval flow today; React is the
long-term maintainability path.

### 9. Interview questions

1. **How does the vanilla client avoid XSS?**
   Plain text uses `textContent`; the Markdown renderer escapes text and
   restricts links to safe schemes.
2. **Where is state stored?**
   In a single in-memory `state` object, with only the session id and demo
   preference in browser storage.
3. **Why not re-fetch history after every event?**
   The SSE events already carry the current projected turn; re-fetching would add
   latency and race with the stream.

---

## 11. React preview implementation

### 1. What is it?

The React client is a TypeScript + Vite application in `frontend/`. It splits the
UI into components, uses a `useChat` hook for state and streaming, and includes a
platform operations console.

### 2. Why do we need it?

React provides a component model, typed props, and a testable state layer for a
larger UI. The migration is intentionally incremental so the vanilla client can
remain the fallback.

### 3. How does it work?

`App.tsx` composes the header, sidebar, message list, composer, and optional
platform console. `useChat` owns sessions, messages, streaming, demo mode, and
local conversation summaries. `api/client.ts` implements JSON calls and SSE
parsing. `api/normalize.ts` applies public allowlists and types. Components
render the timeline, plan, tools, citations, Markdown, errors, and status.

### 4. How does NEXUS use it?

The React client runs through Vite and proxies API calls to the backend. It
shares the session and SSE contract. The platform console reads
`/api/platform/catalog`, `/api/platform/approvals`, `/api/platform/audit`, and
`/api/platform/evaluation`.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| App composition | `frontend/src/App.tsx` |
| Chat state | `frontend/src/hooks/useChat.ts` |
| HTTP/SSE | `frontend/src/api/client.ts` |
| Normalizers | `frontend/src/api/normalize.ts` |
| Message list | `frontend/src/components/MessageList.tsx` |
| Timeline | `frontend/src/components/ActivityTimeline.tsx` |
| Tools | `frontend/src/components/ToolActivity.tsx` |
| Citations | `frontend/src/components/CitationList.tsx` |
| Plan | `frontend/src/components/PlanView.tsx` |
| Platform console | `frontend/src/components/PlatformConsole.tsx` |

### 6. Execution flow

1. `main.tsx` mounts `App`.
2. `useChat` bootstraps a session.
3. `send()` starts `streamTurn()`.
4. `streamChat()` parses events and calls `onEvent`.
5. The hook patches the pending assistant.
6. Components re-render from props.
7. The platform console loads its own JSON data when opened.

### 7. Example

The message list shows a pending assistant, then a plan card, a tool card, an
evaluation badge, citations, and the final answer. The sidebar stores conversation
summaries locally and can switch between sessions.

### 8. Trade-offs

React improves structure and testability but adds a build toolchain and a second
client to keep in parity. The current parser does not include
`approval_required` in its known events, and the chat UI lacks approval cards;
the platform console can decide approvals but does not resume the graph. These
are documented gaps, not hidden behavior.

### 9. Interview questions

1. **What is the React client missing for HITL parity?**
   Parsing `approval_required`, rendering in-chat cards, and calling
   `/api/chat/resume` with the pending approval id.
2. **How does React avoid trusting the server payload?**
   It normalizes through `normalize.ts`, which applies tool and argument
   allowlists and drops unknown fields.
3. **Why keep a local conversation index?**
   It powers the sidebar. The server remains the source of truth for messages and
   history.

---

## 12. Client allowlists and normalizers

### 1. What is it?

A client allowlist is a second projection layer that copies only known fields
from a server payload into the UI model. It is not a substitute for backend
projection; it is defense in depth.

### 2. Why do we need it?

A compromised or buggy server, a proxy-injected field, or an older backend could
send more than the UI expects. Allowlisting keeps unknown fields out of the DOM
and makes the client resilient to additive contract changes.

### 3. How does it work?

`web/contract.js` defines known tools, result kinds, approval statuses, and
per-tool argument allowlists. It normalizes citations, evidence, retrieval
metadata, plans, tools, evaluations, corrections, and approvals.
`frontend/src/api/normalize.ts` does the same for TypeScript types. Unknown tool
names become `unsupported`; unknown fields are dropped.

### 4. How does NEXUS use it?

Every SSE tool and history tool passes through a normalizer before rendering.
The vanilla client also normalizes approval requests and allowlisted approval
arguments. The React normalizers are covered by Vitest tests.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Vanilla allowlists | `web/contract.js` |
| Vanilla tests | `web/contract.test.js`, `tests/test_web_ui.py` |
| React normalizers | `frontend/src/api/normalize.ts` |
| React tests | `frontend/src/api/normalize.test.ts` |
| Backend policy | `support_agent/public_payloads.py` |

### 6. Execution flow

1. Parse the JSON frame.
2. Normalize the event payload.
3. Drop unknown tools/fields.
4. Bound strings and arrays.
5. Render only the normalized model.
6. On history restore, normalize again.

### 7. Example

A tool payload includes `{"tool":"internal_debug_dump","args":{"secret":"..."}}`.
The normalizer maps the name to `unsupported` and removes the arguments. The UI
shows “Unsupported action” and never renders the secret.

### 8. Trade-offs

Allowlists require maintenance when the contract adds a field. A field missing
from the allowlist silently disappears, which can look like a backend bug.
Keeping the backend and client allowlists in sync is part of the contract test
suite.

### 9. Interview questions

1. **Why not trust the backend completely?**
   Defense in depth. A client-side allowlist also protects against accidental
   over-sharing from an older or misconfigured server.
2. **What happens to an unknown tool?**
   It becomes `unsupported` with empty arguments and no output.
3. **How are allowlists tested?**
   Backend boundary tests and frontend normalizer tests cover known/unknown
   tools and fields.

---

## 13. Safe rendering and XSS

### 1. What is it?

Safe rendering ensures model output, retrieved snippets, tool results, and
citations cannot execute script or navigate to dangerous URLs. It covers HTML
escaping, Markdown rendering, and link schemes.

### 2. Why do we need it?

The agent handles untrusted user text and retrieved documents. If the UI inserted
that text with `innerHTML`, a document could execute script in the user's
session. A support agent with admin approval rights is a high-value target.

### 3. How does it work?

The vanilla client uses `textContent` for plain text. Its small Markdown renderer
escapes HTML before applying inline formatting. Links are restricted to safe
schemes. The React `Markdown.tsx` renders text nodes and components rather than
raw HTML; `safeExternalUrl()` rejects unsafe protocols. Neither client renders
model-generated HTML.

### 4. How does NEXUS use it?

Citation snippets, tool summaries, issue text, and final answers all flow through
the safe renderer. The public projection also strips control characters and
bounds lengths. The backend's `public_payloads.py` is the first line; the client
renderer is the last.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Vanilla escaping/Markdown | `web/app.js` (`escapeHtml`, `renderInlineMarkdown`, `renderMarkdown`) |
| React safe links | `frontend/src/lib/format.ts` (`safeExternalUrl`) |
| React Markdown | `frontend/src/components/Markdown.tsx` |
| Backend control-char filter | `support_agent/public_payloads.py` (`_CONTROL_CHARS`) |

### 6. Execution flow

1. Receive projected text.
2. Escape or render as text nodes.
3. Apply a small set of Markdown constructs.
4. Validate link protocols.
5. Insert into the DOM.
6. Never execute embedded HTML or scripts.

### 7. Example

A retrieved document contains `<img src=x onerror=alert(1)>`. The renderer shows
the literal text or a safe code block; it does not create an image element with
an event handler.

### 8. Trade-offs

A custom Markdown renderer supports less syntax than a full parser. That is
intentional: a smaller surface is easier to secure. React's JSX escaping helps,
but `dangerouslySetInnerHTML` must remain unused. Link validation can reject
legitimate unusual schemes.

### 9. Interview questions

1. **Why not use a full Markdown-to-HTML library with sanitization?**
   It is a valid alternative, but NEXUS keeps a small renderer to reduce the
   attack surface and dependency risk.
2. **Where is the most dangerous place for XSS in this app?**
   Anywhere model or retrieved text is inserted as HTML, especially near admin
   approval controls.
3. **Does React make XSS impossible?**
   No. It escapes text by default, but unsafe HTML injection, unsafe URLs, and
   DOM APIs can still create vulnerabilities.

---

## 14. Endpoint map and operations console

### 1. What is it?

The endpoint map is the set of HTTP routes the clients use: session/chat,
authentication, health, metrics, and the platform administration API.

### 2. Why do we need it?

The chat UI is only one consumer. Operators need readiness, metrics, approvals,
audit, jobs, memory, and MCP access. Separating public chat routes from admin
routes keeps authorization explicit.

### 3. How does it work?

| Route | Method | Purpose | Access |
| --- | --- | --- | --- |
| `/` | GET | Vanilla chat UI | Public |
| `/api/health` | GET | Liveness and capabilities | Public |
| `/api/ready` | GET | Readiness and checkpoint status | Public |
| `/metrics` | GET | Prometheus metrics | Public or bearer token |
| `/api/session` | POST | Create/restore session | Authenticated |
| `/api/chat` | POST | SSE turn | Authenticated |
| `/api/chat/resume` | POST | Resume an approval | Admin |
| `/api/auth/config` | GET | Auth mode metadata | Public |
| `/api/auth/me` | GET | Current identity | Authenticated |
| `/auth/login` | GET | Start OIDC login | Public |
| `/auth/callback` | GET | OIDC callback | Public |
| `/auth/logout` | POST/GET | Clear cookie | Public (no server revocation) |
| `/api/platform/catalog` | GET | Capabilities | Authenticated |
| `/api/platform/orchestrate` | POST | Multi-agent orchestration | Authenticated |
| `/api/platform/evaluation` | GET | Evaluation metrics | Authenticated |
| `/api/platform/llm/complete` | POST | Provider completion | Admin |
| `/api/platform/jobs` | GET/POST | Job list/create | Admin |
| `/api/platform/jobs/{id}` | GET | Job status | Admin |
| `/api/platform/jobs/{id}/cancel` | POST | Cancel job | Admin |
| `/api/platform/jobs/{id}/retry` | POST | Retry job | Admin |
| `/api/platform/approvals` | GET | Approval queue | Admin |
| `/api/platform/approvals/{id}` | POST | Decide approval | Admin |
| `/api/platform/audit` | GET | Audit events | Admin |
| `/api/platform/memory/search` | POST | Scoped memory search | Authenticated |
| `/api/platform/mcp` | POST | MCP JSON-RPC | Authenticated |

The exact request/response schemas live in
[`docs/API_CONTRACT.md`](../API_CONTRACT.md); this table is a navigation aid.

### 4. How does NEXUS use it?

The vanilla client uses session/chat and the auth routes. The React platform
console uses catalog, approvals, audit, evaluation, and jobs. The deployment uses
health, readiness, and metrics. Admin routes enforce the `admin` tag server-side.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Route definitions | `support_agent/web.py` |
| Contract | `docs/API_CONTRACT.md` |
| React platform API | `frontend/src/api/platform.ts` |
| React console | `frontend/src/components/PlatformConsole.tsx` |
| Health/readiness | `support_agent/web.py` (`/api/health`, `/api/ready`) |

### 6. Execution flow

1. Public routes serve the UI and liveness.
2. Session/chat routes resolve access and rate-limit.
3. Auth routes implement OIDC.
4. Platform routes check platform availability and admin tags.
5. Readiness reports dependency status.
6. Metrics expose low-cardinality counters and histograms.

### 7. Example

The React console lists pending approvals and audit events. An administrator
approves one through `/api/platform/approvals/{id}`. That decision is recorded,
but resuming the graph still requires `/api/chat/resume`; the console and chat
flows are intentionally separate.

### 8. Trade-offs

A broad admin API increases surface area and requires consistent authorization.
Public health/readiness endpoints are useful for orchestration but must not leak
secrets. Metrics are process-local, so a multi-instance deployment must scrape
each instance.

### 9. Interview questions

1. **Which routes are admin-only?**
   Approval decisions, audit, jobs, and direct provider completion. Chat resume
   is also admin-only.
2. **Why separate `/api/health` and `/api/ready`?**
   Liveness answers “is the process up?”; readiness answers “can it serve?”
   including sessions, platform, checkpoint, and telemetry state.
3. **Why is `/metrics` optionally token-protected?**
   Metrics can reveal traffic patterns; an operator can require a bearer token
   without breaking local Prometheus scraping.

---

## 15. Known UI gaps and accessibility

### 1. What is it?

This section records the honest limits of the current clients: missing React
approval parity, no automatic stream resume, no token-level streaming, limited
multi-tab coordination, and incomplete accessibility verification.

### 2. Why do we need it?

A UI that looks complete but silently drops an approval event is dangerous.
Documenting gaps prevents demos from implying capabilities that do not exist and
gives the next engineer a concrete backlog.

### 3. How does it work?

| Gap | Impact | Status |
| --- | --- | --- |
| React parser omits `approval_required` | React chat cannot show/resume in-chat HITL | **Partial** |
| React platform console decides but does not resume | Approval decision is recorded; graph remains paused until resume | **Partial** |
| No automatic stream resume | Refresh restores history, not an in-flight turn | **Planned** |
| No token-level streaming | UI shows phases, not a typing effect | **Planned** |
| Process-local session lock | Two workers/tabs can race on one session | **Known limitation** |
| No full accessibility audit | Keyboard/focus basics exist; WCAG verification absent | **Planned** |
| Markdown subset | Some formatting is shown literally | **By design** |

### 4. How does NEXUS use it?

The vanilla client is the supported approval path. The React preview is labelled
opt-in and should be demonstrated with that limitation stated. The contract tests
cover the vanilla event flow; React has normalizer tests and a build gate.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| React known events | `frontend/src/api/client.ts` (`knownEvents`) |
| React platform decisions | `frontend/src/api/platform.ts` (`decideApproval`) |
| Vanilla resume | `web/app.js` (`resumeApproval`) |
| Frontend limitations | `frontend/README.md` |

### 6. Execution flow

1. A user opens the React preview.
2. A sensitive tool pauses.
3. The backend emits `approval_required`.
4. The React parser ignores the unknown event.
5. The turn appears stuck or incomplete.
6. The user must switch to the vanilla UI or use the platform API plus a resume
   call.

### 7. Example

A demo that requires ticket-creation approval should use the vanilla UI. A React
demo should either avoid HITL tools or state that approval resume is not yet
wired into the chat client.

### 8. Trade-offs

Shipping a partial React preview early validates the component architecture, but
it creates a parity burden and a risk of misleading demos. The safer approach is
to keep the vanilla client as the default and gate the React client as a preview
until approval and history parity are complete.

### 9. Interview questions

1. **What is the highest-risk frontend gap?**
   The React chat client silently ignoring `approval_required`, which can make a
   paused sensitive action look like a failed turn.
2. **Does the backend rely on the client for security?**
   No. Admin checks, session binding, and tool approval verification are
   server-side.
3. **What would you implement next for parity?**
   Parse and render `approval_required`, call `/api/chat/resume`, and add
   end-to-end tests for approve/reject paths.

---

## Chapter summary

The frontend is a projection consumer, not a second source of truth. The backend
streams bounded events, the clients fold them into a stable message model, and
the same contract supports a dependency-free default UI and a React preview. The
main gaps are explicit: React HITL parity, automatic stream resume, token-level
streaming, and accessibility verification.
