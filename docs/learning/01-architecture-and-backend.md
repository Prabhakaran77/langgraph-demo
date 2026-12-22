# 01 — Architecture, Backend, and Request Lifecycle

> **Status:** implemented and verified offline unless a subsection says otherwise.
> **Prerequisites:** HTTP basics, JSON, Python functions and classes.
> **Reference deep dives:** [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md),
> [`docs/EXECUTION_FLOW.md`](../EXECUTION_FLOW.md),
> [`docs/CODEBASE_STRUCTURE.md`](../CODEBASE_STRUCTURE.md).

---

## 1. System architecture and component responsibilities

### 1. What is it?

A system architecture is the map of the major parts of an application and the
direction in which requests, data, and control flow between them. NEXUS is a
single Python service with a browser client, an agent graph, a retrieval layer,
a tools layer, and several persistence stores.

### 2. Why do we need it?

Without an explicit map it is impossible to know where authentication happens,
where a side effect is authorised, which data is durable, and which layer owns a
failure. The map also exposes trust boundaries: browser input, retrieved
documents, model output, and tool arguments are all untrusted in different ways.

### 3. How does it work?

A request enters the FastAPI adapter. The adapter resolves an access context,
loads or creates a session, invokes the compiled LangGraph runnable, translates
graph updates into SSE events, and persists the resulting state. The graph calls
models, tools, and retrievers; tools use SQLite; retrieval may use FAISS or
PostgreSQL/pgvector. A separate platform layer supplies approvals, audit,
memory, jobs, metrics, provider routing, MCP, and multi-agent consultation.

### 4. How does NEXUS use it?

- `web_app.py` is the executable composition root. It builds the OIDC handler (if
  configured), platform services, the durable checkpointer and operation ledger,
  the production graph, and the `AgentRuntime`.
- `support_agent/web.py` is the HTTP/SSE adapter. Its module docstring explicitly
  says it contains no agent logic.
- `support_agent/graph.py` is the orchestration layer:
  `planner → executor → approval → tools → evaluator → correction → finalize`.
- `support_agent/rag/` owns ingestion, retrieval, citations, and authorization.
- `support_agent/platform/` owns cross-cutting production concerns.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Runtime composition | `web_app.py` (`platform`, `_durable`, `production_agent`, `runtime`) |
| App factory and routes | `support_agent/web.py` (`create_app`) |
| Graph construction | `support_agent/graph.py` (`build_agent`) |
| State model | `support_agent/state.py` (`AgentState`) |
| Retrieval | `support_agent/rag/retrieval.py`, `support_agent/rag/tool.py` |
| Platform services | `support_agent/platform/services.py` (`build_platform_services`) |
| UI | `web/index.html`, `web/app.js`, `frontend/src/` |

### 6. Execution flow

```mermaid
flowchart LR
    UI["Browser UI<br/>vanilla JS or React"] -->|"HTTP + SSE"| API["FastAPI adapter<br/>support_agent/web.py"]
    API --> AUTH["Access resolution<br/>OIDC / resolver / local"]
    API --> SESS["Session store<br/>SQLite or memory"]
    API --> GRAPH["LangGraph runnable<br/>support_agent/graph.py"]
    GRAPH --> LLM["Gemini chat + judge<br/>langchain-google-genai"]
    GRAPH --> TOOLS["Tool layer<br/>support_agent/tools.py"]
    GRAPH --> RAG["Retrieval layer<br/>FAISS or pgvector"]
    TOOLS --> SQLITE[("SQLite demo DB")]
    RAG --> FAISS[("FAISS index")]
    RAG --> PG[("PostgreSQL + pgvector")]
    GRAPH --> CKPT[("LangGraph checkpoints")]
    API --> PLATFORM["Platform services<br/>approvals, audit, memory, jobs, metrics"]
    PLATFORM --> SQLITE
```

### 7. Example

A user asks: *“How do I install the VPN on Windows?”* The browser calls
`POST /api/chat`. The adapter resolves `RetrievalAccess(tenant_id="demo",
principal_id="local-developer", acl_tags=("employee","admin"))`, loads the
session, streams `assistant_start`, invokes the graph, forwards `plan` and `tool`
events, and ends with `final` containing a verified answer and citations.

### 8. Trade-offs

A modular monolith is easy to run, debug, and test, and it keeps the agent, tools,
and policy in one transaction boundary. The cost is that scaling, deployment, and
fault isolation are coupled. There is no microservice boundary between chat,
retrieval, and tools; a slow or memory-heavy component can affect the whole
process. The platform modules are additive but still in-process.

### 9. Interview questions

1. **Why is this a modular monolith rather than a microservice system?**
   The graph, tools, retrieval, and persistence share process-local objects and
   a synchronous call path. A monolith keeps the demo reproducible and lets the
   security boundary be tested end to end. The modules are separated by clear
   interfaces, so extraction is possible later.
2. **Which parts are trusted boundaries?**
   Authentication (`resolve_access`), retrieval authorization (`RetrievalAccess`),
   approval verification, and public payload projection. Model output, browser
   input, and retrieved text are treated as untrusted.
3. **What would you split out first for scale?**
   Retrieval and ingestion, because they have different resource profiles and
   can use PostgreSQL/pgvector independently. The graph process would remain the
   orchestrator.

---

## 2. Modular monolith and layered architecture

### 1. What is it?

A layered architecture groups code by responsibility: transport, orchestration,
domain tools, knowledge, and infrastructure. A modular monolith keeps those
layers in one deployable but gives each a clear interface.

### 2. Why do we need it?

Layering prevents the UI from calling SQL directly, prevents the model from
bypassing authorization, and makes tests injectable. It also gives a reader a
predictable place to look for a behaviour.

### 3. How does it work?

NEXUS has five practical layers:

1. **Transport/UI** — `web/`, `frontend/src/`, and `support_agent/web.py`.
2. **Orchestration** — `support_agent/graph.py`, `state.py`, `prompts.py`.
3. **Domain tools and business rules** — `support_agent/tools.py`,
   `support_agent/tool_contract.py`, and policy checks in `graph.py`.
4. **Knowledge/RAG** — `support_agent/rag/`.
5. **Infrastructure/platform** — `support_agent/db.py`,
   `support_agent/platform/`, `support_agent/observability.py`,
   `support_agent/tracing.py`.

### 4. How does NEXUS use it?

The graph receives tools and LLM objects through dependency injection. The web
adapter receives an `AgentRuntime` and an app factory. The retrieval layer
receives an access context through `RunnableConfig`, never from a tool argument.
The platform service builder wires concrete stores around the same tool objects
used by the chat graph.

### 5. Code references

- `support_agent/web.py` (`AgentRuntime`, `create_app`)
- `support_agent/graph.py` (`build_agent`, node factories)
- `support_agent/rag/access.py` (`RetrievalAccess`, `with_access`, `require_access`)
- `support_agent/platform/services.py` (`PlatformServices`,
  `build_platform_services`)
- `tests/conftest.py` (`ScriptedChatLLM`, `ScriptedStructuredLLM`, `TEST_ACCESS`)

### 6. Execution flow

`web_app.py` constructs concrete dependencies → passes them into
`AgentRuntime`/`create_app` → `create_app` passes the compiled graph to the chat
route → the route passes access and a thread id into the graph → the graph passes
access into the KB tool → the KB tool passes it into the retriever.

### 7. Example

The same compiled graph is used by the CLI and the browser. The CLI injects a
stateless graph; `web_app.py` injects a graph compiled with a checkpointer,
approval manager, and durable operation ledger. The transport changes, not the
agent logic.

### 8. Trade-offs

Layering adds indirection and more files. In a small demo, importing a database
helper directly would be shorter. The benefit is testability and a single
authorization boundary. The risk is “layering by folder” without enforcement;
NEXUS relies on tests and code review rather than an import-linter.

### 9. Interview questions

1. **Where is the boundary between the web adapter and the agent?**
   The adapter owns HTTP, sessions, SSE framing, access resolution, rate limiting,
   and public projection. The graph owns planning, tool selection, evaluation,
   correction, and finalization.
2. **How does dependency injection help tests?**
   `build_agent` accepts planner, executor, and judge LLMs plus tools. Tests pass
   scripted LLMs, so no live API call is needed.
3. **Which layer enforces retrieval authorization?**
   The retriever and the graph boundary. The adapter creates the identity; it
   does not authorize individual documents.

---

## 3. End-to-end request lifecycle

### 1. What is it?

The request lifecycle is the ordered set of steps from a user action to a
rendered answer, including validation, authentication, graph execution, streaming,
persistence, and error handling.

### 2. Why do we need it?

Most agent bugs are lifecycle bugs: a missing access context, a lost turn id, a
side effect executed twice after a retry, or a response persisted before it is
final. A lifecycle view makes those boundaries explicit.

### 3. How does it work?

For `POST /api/chat`:

1. Pydantic validates `ChatRequest` (`session_id`, `message`, `demo_mode`).
2. `message.strip()` rejects empty input with HTTP 422.
3. `resolve_access` returns a `RetrievalAccess` or raises HTTP 401.
4. The rate limiter checks the access fingerprint (default 120/minute).
5. Guardrails inspect the message and may return HTTP 400.
6. The session is loaded or created and bound to the access fingerprint.
7. `_stream_turn` acquires the per-session lock, emits `assistant_start` and
   `status`, and builds a LangGraph config with access, session id, request id,
   turn id, and tracing callbacks.
8. The graph streams `updates` and `values`; `TurnRecorder` projects node updates
   into `plan`, `tool`, `evaluation`, `correction`, and `status` events.
9. On completion, `recorder.finalize` produces the public assistant record;
   `carry_state` selects the next-turn subset, `store.save` persists the
   session, and history is appended.
10. `final` is emitted. If an approval interrupt occurred, `approval_required`
    is emitted instead and the graph is left resumable.

### 4. How does NEXUS use it?

The lifecycle is implemented in `support_agent/web.py` (`chat`, `_stream_turn`,
`TurnRecorder`) and `support_agent/graph.py` (nodes and routing). A separate
`POST /api/chat/resume` path starts from a persisted interrupt and uses
`Command(resume=...)`.

### 5. Code references

- `support_agent/web.py`: `ChatRequest`, `chat`, `_stream_turn`, `TurnRecorder`,
  `chat_resume`.
- `support_agent/graph.py`: `planner_node`, `executor_node`, `approval_node`,
  `tools_node`, `evaluator_node`, `correction_node`, `finalize_node`.
- `support_agent/state.py`: `carry_state`.
- Public projection: `support_agent/public_payloads.py`.

### 6. Execution flow

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser
    participant A as FastAPI adapter
    participant S as Session store
    participant G as LangGraph
    participant R as Retriever
    participant T as Tools
    participant J as Judge
    U->>A: POST /api/chat
    A->>A: Validate + resolve access + rate limit
    A->>S: get_or_create(session_id, access fingerprint)
    A-->>U: assistant_start, status
    A->>G: stream({messages}, config with access)
    G->>G: planner
    G->>R: KB tool (if planned)
    R-->>G: authorized hits + citations
    G->>T: side-effect tools (if planned and allowed)
    T-->>G: results / blocked / failure
    G->>J: structured evaluation
    J-->>G: score, issues, pass/fail
    alt evaluation fails and attempts remain
        G->>G: correction (executor or planner)
    else pass or limit
        G->>G: finalize
    end
    G-->>A: node updates + final values
    A-->>U: plan / tool / evaluation / correction / final
    A->>S: carry_state + history
```

### 7. Example

The golden path for *“My VPN stopped working. My name is Bob Smith.”* is:
planner → executor emits `create_support_ticket` → tools creates `T-…` and
records consent state → evaluator checks the ticket id and consent question →
finalize. The next turn *“Yes, please check it”* can run `check_vpn_user`
because the pending consent turn is earlier than the current turn.

### 8. Trade-offs

The lifecycle is synchronous inside the graph and streamed to the client. This is
simple to reason about but means a long-running turn holds a session lock and a
worker thread. Token-level streaming is not implemented; events are emitted at
node and tool boundaries. A production system might add a queue, token streaming,
and a distributed session lock.

### 9. Interview questions

1. **Where is the turn id computed?**
   `new_turn_id()` in the adapter; the graph also derives a human turn id from
   the number of `HumanMessage` objects for policy checks.
2. **What happens if the client disconnects mid-stream?**
   The generator is closed; the `finally` block releases the session lock and
   attempts to persist the session. The graph may have partially executed, which
   is why durable operation records and checkpoints matter.
3. **Why does the adapter send `values` as well as `updates`?**
   `updates` drives incremental UI events; `values` provides the final state used
   by `finalize` and `carry_state`.

---

## 4. Frontend–backend communication

### 1. What is it?

The browser talks to the backend over HTTP JSON for session and platform calls,
and over Server-Sent Events (SSE) for a chat turn.

### 2. Why do we need it?

SSE gives one-way server push over ordinary HTTP, works with proxies and
browsers, and is simpler than WebSockets for a request-scoped stream. The chat
turn is initiated by a POST, so the server needs to stream a response body rather
than open a bidirectional channel.

### 3. How does it work?

`POST /api/chat` returns `text/event-stream`. Each event is framed as:

```text
event: tool
data: {"tool": {...}, "contract_version": "1.4", ...}

```

The vanilla client uses `fetch` and reads `response.body.getReader()`; the React
client does the same in `frontend/src/api/client.ts`. Both parse blocks separated
by a blank line. The server disables buffering with `Cache-Control: no-cache`,
`Connection: keep-alive`, and `X-Accel-Buffering: no`.

### 4. How does NEXUS use it?

- `support_agent/web.py:_sse` serialises one event and appends the contract
  version.
- `web/app.js` handles `assistant_start`, `status`, `plan`, `tool`, `evaluation`,
  `correction`, `approval_required`, `final`, and `error`.
- `frontend/src/api/client.ts:parseEventBlock` implements the same parser with a
  known-event allowlist.
- `web/contract.js` and `frontend/src/api/normalize.ts` re-apply public
  allowlists before rendering.

### 5. Code references

`support_agent/web.py` (`_sse`, `_stream_turn`), `web/app.js`
(`streamTurn`/`processBlock`), `web/contract.js`, `frontend/src/api/client.ts`,
`frontend/src/hooks/useChat.ts`.

### 6. Execution flow

Browser `fetch` → response body reader → incremental text decode → split on
`\n\n` → parse `event:` and `data:` lines → JSON parse → allowlist/normalise →
React state or DOM update.

### 7. Example

A tool event contains a public tool summary, not the raw SQLite result. The
client shows a tool card with the tool name, allowlisted arguments, a short
summary, status, and any citations. The raw tool output never reaches the DOM.

### 8. Trade-offs

SSE is easy to operate but one-way and text-based. It cannot acknowledge or
cancel a tool call at the protocol level; cancellation is an `AbortController`
on the HTTP request. Reconnection does not automatically resume a turn; the UI
offers retry. Token-level streaming is not implemented.

### 9. Interview questions

1. **Why not WebSockets?**
   The interaction is request-scoped and server-to-client only. SSE uses normal
   HTTP, works with the existing POST endpoint, and is simpler to secure.
2. **How is SSE different from a long-poll?**
   The connection stays open and the server writes multiple events as the graph
   progresses.
3. **What makes an SSE event safe to render?**
   The server projects it through `public_payloads.py`; the client re-applies an
   allowlist. Neither trusts raw graph state.

---

## 5. Configuration and dependency management

### 1. What is it?

Configuration is the set of environment values that select models, databases,
auth mode, feature flags, and limits. Dependency management is the pinned set of
libraries that provide those capabilities.

### 2. Why do we need it?

The same code must run offline with fake providers, locally with SQLite and
Gemini, and optionally with PostgreSQL/pgvector or OIDC. Configuration keeps
those choices out of code. Pinning makes builds reproducible.

### 3. How does it work?

`requirements.txt` is the canonical pinned install list; `pyproject.toml`
mirrors it for packaging. `python-dotenv` loads `.env`. Modules read env at call
time when tests need to override values (for example `SUPPORT_DB_PATH`). Settings
objects validate ranges and fail closed on unsafe combinations.

### 4. How does NEXUS use it?

- `RagSettings.from_env` validates retrieval backend, embedding provider,
  dimensions, and fallback.
- `OIDCSettings.from_env` returns `None` when OIDC is not configured and raises on
  invalid settings.
- `web_app.py` reads `NEXUS_DURABLE_EXECUTION` (default on), `NEXUS_HITL_ENABLED`
  (default on when durable), and `NEXUS_HITL_TOOLS`.
- `build_platform_services` reads LLM cache, budget, MCP, and provider settings.

### 5. Code references

`requirements.txt`, `pyproject.toml`, `.env.example`,
`support_agent/rag/settings.py`, `support_agent/platform/oidc.py`,
`web_app.py`, `support_agent/platform/services.py`,
`support_agent/platform/checkpoint.py`.

### 6. Execution flow

Process start → `.env` loaded by `tech_support_agent.py` → `web_app.py` reads
flags → settings objects validate → concrete objects built → app created.

### 7. Example

`RETRIEVAL_BACKEND=pgvector` selects PostgreSQL, but `EMBEDDING_PROVIDER` defaults
to `gemini`, and live embedding calls are blocked unless
`ALLOW_LIVE_PROVIDER_CALLS=1`. Selecting `EMBEDDING_PROVIDER=ollama` uses local
Ollama embeddings (no live-call gate) and probes the real model dimension
before ingestion. A misconfigured live path fails at startup or on first use;
it does not silently fall back.

### 8. Trade-offs

Environment variables are simple but easy to drift. There is no central schema
validator for every flag, and some values are read in multiple modules. Pinning
improves reproducibility but creates upgrade work. Secrets must never be
committed; `.env` is gitignored.

### 9. Interview questions

1. **Why is `requirements.txt` canonical when `pyproject.toml` also exists?**
   The repository keeps a pinned install list for the demo and mirrors it for
   packaging. Drift is a known maintenance risk.
2. **How does the app avoid a silent fallback from pgvector to FAISS?**
   `RETRIEVAL_FALLBACK_ENABLED` defaults to false, and `build_retriever` only
   wraps the primary in `FallbackRetriever` when explicitly enabled.
3. **Where would you add a new setting?**
   In the relevant settings dataclass or env reader, with validation and a test;
   document it in `.env.example` and the README.

---

## 6. Python architecture, FastAPI, and request validation

### 1. What is it?

FastAPI is a Python web framework built on Starlette and Pydantic. It maps Python
functions to HTTP routes and validates request bodies and query parameters using
type hints.

### 2. Why do we need it?

It gives typed request validation, automatic OpenAPI docs, streaming responses,
and a small surface for a synchronous agent. NEXUS does not need a separate RPC
framework or a Node backend.

### 3. How does it work?

`create_app` constructs a `FastAPI` instance, mounts static files, registers
routes with decorators, and defines Pydantic models such as `ChatRequest`,
`SessionRequest`, `ResumeRequest`, and `ApprovalDecisionRequest`. Invalid JSON or
missing fields produce HTTP 422 before the handler runs.

### 4. How does NEXUS use it?

Routes are grouped into:

- health/auth/session/chat;
- platform catalog, orchestration, evaluation, LLM completion;
- jobs, approvals, audit, memory, MCP.

The app factory is injectable: tests pass an `AgentRuntime` with a scripted graph
and optionally an access resolver. The production entry point passes the real
Gemini/FAISS graph.

### 5. Code references

`support_agent/web.py` (`create_app`, request models), `web_app.py`,
`docs/API_CONTRACT.md`.

### 6. Execution flow

HTTP request → Starlette routing → Pydantic validation → handler → response or
`StreamingResponse`.

### 7. Example

`POST /api/chat` with `{"message": ""}` returns 422 with
`"Message cannot be empty."` before the graph is invoked. `POST /api/chat` with
no access context returns 401 from `resolve_access`.

### 8. Trade-offs

FastAPI's automatic validation is excellent for JSON APIs, but streaming
generators and SSE require manual framing. The app uses synchronous handlers, so
FastAPI runs them in a thread pool; that is simple but can exhaust threads under
high concurrency.

### 9. Interview questions

1. **Where does request validation happen?**
   Pydantic models plus explicit checks in handlers (for example empty message).
2. **Why does `create_app` take an `AgentRuntime` instead of constructing one?**
   It makes the app testable and separates composition from transport.
3. **What does `/docs` expose?**
   OpenAPI documentation for the HTTP routes; SSE payload details live in
   `docs/API_CONTRACT.md`.

---

## 7. Middleware, dependency injection, and request validation

### 1. What is it?

Middleware wraps every request. Dependency injection supplies collaborators from
outside a function. Request validation rejects malformed input before business
logic runs.

### 2. Why do we need it?

Cross-cutting concerns (metrics, auth, rate limits) should not be repeated in
every route. Injection lets tests replace the model, retriever, and stores.
Validation prevents malformed data from reaching the graph.

### 3. How does it work?

- `@app.middleware("http") observe_http` increments in-flight requests, records
  Prometheus-style counters/histograms, and measures latency.
- `resolve_access` is a closure inside `create_app`; it chooses OIDC, a trusted
  resolver, or the local context.
- `enforce_rate_limit` uses `RateLimiter` keyed by access fingerprint.
- `require_admin` checks the `admin` ACL tag for approval decisions.
- Pydantic models validate JSON; handlers add semantic checks.

### 4. How does NEXUS use it?

`create_app` accepts `access_resolver`, `oidc_auth`, `rate_limit_per_minute`,
`session_backend`, `durable_sessions`, and `session_store`. This is constructor
injection at the app boundary. The graph uses constructor injection for LLMs and
tools.

### 5. Code references

`support_agent/web.py` (`observe_http`, `resolve_access`, `enforce_rate_limit`,
`require_admin`, request models), `support_agent/platform/metrics.py`.

### 6. Execution flow

Request → `observe_http` → route handler → `resolve_access` → `enforce_rate_limit`
→ semantic validation → graph/tool call → response → middleware records status
and duration.

### 7. Example

A spoofed `Host` header or a forwarded request does not receive the automatic
loopback identity. `web_app.py:_loopback_request` rejects `X-Forwarded-For`,
`Forwarded`, non-loopback client addresses, and non-loopback `Host` values.

### 8. Trade-offs

Middleware is global and can hide ordering assumptions. The auth logic is
centralised but not a standard FastAPI dependency, so a new route must remember
to call `resolve_access`. Tests cover the main routes; a production review should
enforce it structurally.

### 9. Interview questions

1. **Why key the rate limiter by access fingerprint rather than IP?**
   It protects per authenticated identity and avoids shared NAT penalties.
2. **What happens when OIDC is configured but the cookie is missing?**
   `resolve_access_from_request` raises an auth error and the adapter returns 401;
   it never falls back to the local identity.
3. **Is the rate limiter distributed?**
   No. It is process-local. A multi-instance deployment needs a shared store.

---

## 8. Async programming and concurrency

### 1. What is it?

Async programming lets one thread interleave I/O-bound work. Concurrency is
doing multiple things at once, whether through threads, processes, or async
tasks.

### 2. Why do we need it?

A chat server handles multiple users and long model calls. It must not let one
user's turn corrupt another's session state, and it should not block the event
loop while a synchronous agent runs.

### 3. How does it work?

NEXUS uses synchronous FastAPI route functions and synchronous LangGraph
execution. FastAPI runs synchronous handlers in a thread pool. The chat endpoint
returns a `StreamingResponse` backed by a synchronous generator; Starlette
iterates it in a worker thread. Each `ChatSession` has a `threading.Lock`, and
`_stream_turn` uses `acquire(blocking=False)` to reject a concurrent turn on the
same session with an SSE `error`.

The platform job manager adds a bounded background worker with atomic SQLite
claims (`BEGIN IMMEDIATE`), heartbeats, cancellation, and retry state.

### 4. How does NEXUS use it?

- Session lock: one active turn per session in one process.
- Thread pool: synchronous graph and tools.
- Background jobs: ingestion and evaluation run outside the request path when
  submitted through `/api/platform/jobs`.
- Observability middleware is `async def` and wraps the request.

### 5. Code references

`support_agent/web.py` (`_stream_turn`, `ChatSession.lock`, `SessionStore`),
`support_agent/platform/jobs.py` (`JobManager`, `_claim_next`, worker),
`support_agent/platform/metrics.py`.

### 6. Execution flow

Two users → two thread-pool workers → two sessions → two graph runs. Two requests
for the same session → first acquires the lock, second receives
`"The agent is still processing the previous message."`.

### 7. Example

The self-correction demo and a normal turn cannot run simultaneously on the same
session. A different session can run concurrently, subject to thread and provider
limits.

### 8. Trade-offs

Threads are simple for synchronous libraries, but they do not scale to thousands
of concurrent streams. The process-local lock does not coordinate multiple
Uvicorn workers. Durable checkpoints and the operation ledger protect state and
side effects, but two workers could still race on the same session. Production
deployment should use one worker or an external session lock/queue.

### 9. Interview questions

1. **Why not make the whole graph async?**
   The LangChain/LangGraph tools and SQLite helpers are synchronous; wrappers
   would add complexity without removing provider latency.
2. **What does the operation ledger protect against?**
   A repeated side effect after a retry or restart. It is keyed by session, turn,
   tool, and argument hash.
3. **What is still unsafe with multiple workers?**
   The per-session `threading.Lock` is process-local. Two workers could process
   the same session concurrently unless an external lock is added.

---

## 9. Error handling and API response contracts

### 1. What is it?

An error contract defines which failures become HTTP status codes, which become
SSE error events, and which are contained inside the graph as evaluation or
tool failures.

### 2. Why do we need it?

Users need actionable feedback. Clients need stable shapes. Security requires
that internal exceptions, prompts, tool output, and stack traces never leak.

### 3. How does it work?

- Validation errors → HTTP 422 (FastAPI) or 400 for blocked input.
- Missing/invalid access → 401.
- Session access mismatch → 403.
- Missing session/approval → 404.
- Approval conflict → 409.
- Rate limit → 429 with `Retry-After`.
- Platform unavailable → 503.
- Graph/runtime failure → SSE `error` event with a public assistant record.
- Tool failure → recorded in graph state and surfaced as a failed/blocked tool
  card, not an HTTP error, because the turn can still recover.

### 4. How does NEXUS use it?

`_stream_turn` wraps the graph in `try/except`. On an exception it logs the type
(not the raw payload), builds a safe failure assistant record, emits `error`, and
closes any running timeline rows. The public projection layer redacts internal
text and bounds lengths.

### 5. Code references

`support_agent/web.py` (`HTTPException` sites, `_stream_turn` except block),
`support_agent/public_payloads.py` (`protect_text`, `project_assistant`),
`docs/API_CONTRACT.md`.

### 6. Execution flow

Exception in graph → caught by `_stream_turn` → public assistant with
`verification="failed"`, `execution_status="error"` → SSE `error` → session saved
in `finally`.

### 7. Example

An invalid Gemini key does not crash the UI. In the demo self-correction path it
can still show a correction attempt; otherwise the turn ends as a failed,
unverified response. The client shows an error banner and a retry action.

### 8. Trade-offs

Containing errors inside the stream preserves the UI session but can hide
operational problems from HTTP monitoring. Metrics and structured logs carry the
signal. Generic messages avoid leaking secrets but can make debugging harder;
`request_id` and `turn_id` correlate the user report with logs.

### 9. Interview questions

1. **Why is a tool failure not an HTTP 500?**
   The agent can recover, ask for missing fields, or escalate. HTTP status
   describes the request, not the agent's internal attempt.
2. **What does the client receive for a judge outage?**
   A final answer with `verification="unverified"` and an escalation note, not a
   false “verified” badge.
3. **Where are exception details kept?**
   In logs with redaction, keyed by request/turn id; not in public SSE payloads.

---

## 10. Health checks and readiness checks

### 1. What is it?

A health check reports whether the process is alive. A readiness check reports
whether it can serve traffic with its required dependencies.

### 2. Why do we need it?

Containers and load balancers need a cheap liveness probe and a stricter
readiness signal. A process can be alive but unable to reach its session store,
checkpointer, or platform composition.

### 3. How does it work?

- `GET /api/health` and `GET /health` return status, model, tracing, demo
  availability, platform availability, contract version, checkpointed flag,
  session store type, auth mode, telemetry, job worker status, and MCP server
  count.
- `GET /api/ready` checks `agent`, `sessions`, and `platform`, returns
  `ready`/`degraded`, and includes checkpoint, jobs, telemetry, and MCP status.
- `GET /metrics` exposes Prometheus text; optionally protected by
  `NEXUS_METRICS_TOKEN`.

### 4. How does NEXUS use it?

The Dockerfile healthcheck calls `/api/health`. Docker Compose waits for the
Postgres healthcheck before starting the API, and for the API healthcheck before
starting the web container. Readiness is the better signal for a load balancer.

### 5. Code references

`support_agent/web.py` (`health`, `ready`, `prometheus_metrics`),
`Dockerfile`, `compose.yaml`, `support_agent/platform/checkpoint.py`
(`checkpoint_status`), `support_agent/platform/metrics.py`.

### 6. Execution flow

Container start → healthcheck polls `/api/health` → orchestrator marks healthy →
traffic may be routed → `/api/ready` verifies composition.

### 7. Example

If the production agent fails to construct, the app does not start. If the
platform is absent in a test app, `/api/ready` reports `degraded` because the
`platform` check is false.

### 8. Trade-offs

Health endpoints are intentionally shallow and do not call Gemini or PostgreSQL
on every request. That avoids cascading failures but can mark a process ready
while an external provider is down. Provider failures are handled per turn.

### 9. Interview questions

1. **Why not call the model in `/api/health`?**
   It would be slow, costly, and could take down all instances during a provider
   outage. Health should be cheap.
2. **What is the difference between `ready` and `health` here?**
   `health` is liveness plus descriptive metadata; `ready` checks that the agent,
   session store, and platform are composed.
3. **How would you add a database readiness check?**
   Add a bounded `SELECT 1` to the readiness checks, with a timeout and a
   dependency-free fallback status.
