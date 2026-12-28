# NEXUS Architecture and Design Decisions

- **Version:** 0.1 (target architecture for review)
- **Date:** 2026-12-11
- **Status:** proposed; only the “Current baseline” is implemented
- **Current code-level reference:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- **Audit:** [`REPOSITORY_AUDIT.md`](REPOSITORY_AUDIT.md)

> This document is the living architecture decision record for NEXUS. It describes the target and the migration path. It does not claim that unimplemented components exist.

---

## 1. Design Principles

1. **Evolve, do not rewrite.** The existing LangGraph agent, tools, tests, and API are the compatibility baseline.
2. **Modular monolith first.** Clear modules, one deployable backend, until scale or team constraints justify services.
3. **Introduce technology on demand.** Every new component must solve a measured problem.
4. **Provider independence.** Chat, embeddings, reranking, vector storage, tracing, and secrets are interfaces.
5. **Security by construction.** Authentication, authorization, ACL filtering, and tool permissions are not add-ons.
6. **Evidence-driven.** Retrieval, prompts, frameworks, and models are compared on a shared benchmark.
7. **Observable by default.** Every request, turn, tool, retrieval, and evaluation is correlatable.
8. **Human authority over sensitive actions.** Approvals are durable and auditable.
9. **Graceful degradation.** A failed judge, retriever, or tool produces a safe terminal state, not a silent wrong answer.
10. **Backward compatibility where practical.** Migrations are phased, reversible, and covered by regression tests.

---

## 2. Current Baseline (Implemented)

```text
CLI ─┐
     ├──► LangGraph StateGraph ──► Gemini chat
Web ─┘         │
               ├──► KB tool ──► FAISS (default) / pgvector (opt-in M4)
               ├──► SQLite tools (tickets, VPN users)
               ├──► LLM judge + correction
               └──► optional LangSmith hooks

ingest_corpus.py ──► manifest + loaders + chunkers
                 └─► Gemini/fake embeddings ──► PostgreSQL + pgvector

FastAPI/SSE adapter ──► in-memory SessionStore
├── Vanilla HTML/CSS/JS UI (default fallback)
└── React + TypeScript client (opt-in preview, port 5173)

Platform layer (additive, offline by default)
├── ProviderRegistry / ModelRouter / UsageLedger
├── ToolRegistry ──► approvals + guardrails + audit + MCP
├── MemoryStore (tenant/principal scoped)
├── MultiAgentOrchestrator (knowledge/account/ticket/triage)
├── Advanced RAG (BM25, hybrid, rerank, compression, GraphRAG, CAG)
└── Evaluation (retrieval/answer metrics, contamination, release gate)
```

**Verified properties**

- `support_agent/graph.py::build_agent()` compiles planner → executor → tools → evaluator → correction → finalize.
- `support_agent/state.py` defines `AgentState` and `carry_state()`; there is no checkpointer.
- `support_agent/tools.py` exposes five tools; four mutate or read SQLite.
- `support_agent/tool_contract.py` adds typed results, policy, timeout, retry, and error categories without changing graph permissions.
- `support_agent/activity.py` emits a versioned activity contract; `support_agent/web.py` includes it on every SSE event.
- `support_agent/web.py` translates graph updates into SSE events with an in-memory session store; M4 adds `assistant.citations` and tool `citations`/`retrieval`; platform routes add catalog, evaluation, approvals, audit, memory search, MCP, readiness, and rate limiting.
- `support_agent/rag/` implements the M4 ingestion, chunking, embedding-cache, pgvector, retrieval, and citation path. FAISS remains the runtime default; pgvector is opt-in with an explicit `faiss-fallback`.
- `support_agent/rag/advanced.py` implements opt-in advanced retrieval with authorization re-checks at every stage.
- `support_agent/platform/` implements providers, routing, tool registry/MCP, approvals, memory, guardrails, audit, multi-agent orchestration, evaluation, and composition.
- `migrations/001_initial.sql` defines documents, versions, chunks, embedding cache, ingestion runs, tenant/ACL indexes, and an HNSW cosine index; Docker Compose provides `pgvector/pgvector:pg17` plus API and web services.
- `frontend/` contains the React/TS client; `npm run lint`, Vitest, and `npm run build` pass; it renders citation cards and the platform operations console.
- CI (`.github/workflows/ci.yml`) runs Ruff, secret scan, tests, evaluation gate, performance smoke, framework parity, frontend checks, and container builds.
- Tests: `282 passed, 6 skipped` by default; live and pgvector suites remain opt-in.

**Known constraints**

- single-process state; one Uvicorn worker; the rate limiter is in-process;
- FAISS is still the runtime default; pgvector has not passed E-04 yet;
- live E-04/E-05/E-06 and the 30-case gold-label freeze are blocked on key rotation/owner review;
- no durable graph checkpointer or cross-restart approval resume in the chat path;
- React client is opt-in until full parity and U3;
- authentication is an injected resolver seam; no identity provider or ACL admin UI ships here;
- provider adapters are contract-tested offline; no live Bedrock/Azure/Vertex call was made;
- Cloud Run, vLLM, and GPU benchmarks were not run;
- Gemini-specific chat wiring remains the default CLI path.

---

## 3. Target Context

```text
Employee / Support Agent / Admin
              │
              ▼
   React + TypeScript SPA
   (chat, citations, history, approvals, activity)
              │  HTTPS / SSE
              ▼
        FastAPI backend
   ┌──────────┼───────────────┐
   │          │               │
Agent runtime  Retrieval     Admin/Eval API
   │          │               │
   ├─ LangGraph graph          ├─ eval runner
   ├─ tools/MCP               ├─ dataset registry
   ├─ policy/approvals        └─ reports
   └─ checkpointer
              │
   ┌──────────┼───────────────┬──────────────┐
   ▼          ▼               ▼              ▼
Postgres    Redis           Neo4j         Object store
+ pgvector  (cache/queue)   (GraphRAG     (documents,
                            experiments)   artifacts)
   │
   └── model providers: Gemini / Bedrock / Azure OpenAI / Vertex AI
```

**Not all boxes are introduced at once.** Redis and Neo4j are optional until their milestones prove a need.

---

## 4. Module Boundaries

```text
backend/
  api/            HTTP routes, request/response models, SSE, auth middleware
  agent/          graph, state, routing, prompts, policies, approvals
  retrieval/      ingestion, chunking, embeddings, index, search, rerank, citations
  tools/          registry, schemas, permissions, MCP adapter, VPN tools
  persistence/    repositories, migrations, checkpointer, audit
  providers/      chat, embedding, rerank, vector store, tracer interfaces + adapters
  evaluation/     datasets, runners, metrics, judges, reports
  observability/  logging, metrics, tracing, correlation IDs
  config/         typed settings, secrets loading, environment validation
frontend/
  src/
    api/          typed client, SSE parser
    components/   chat, citations, activity, approvals, history
    state/        session and stream state
    pages/        chat, history, admin/eval (if approved)
    styles/       design tokens, responsive layout
```

**Dependency rule:** `api → agent/retrieval/tools → providers/persistence`. Domain code must not import FastAPI or provider SDKs directly.

**Public boundary:** `support_agent/public_payloads.py` sits between every HTTP/SSE response and the internal graph. It projects tools, plans, evaluations, timelines, final assistants, errors, and history through an allowlist; see ADR-011.

---

## 5. Request Flows

### 5.1 Chat turn (streaming)

```text
POST /api/chat
  → authenticate
  → load/create thread
  → append user message
  → graph.astream(stream_mode=["updates","messages"])
  → emit activity/token/citation events
  → persist turn + checkpoint
  → final event
  → client renders answer, citations, status
```

SSE event envelope (target):

```json
{
  "event": "tool | status | token | citation | approval | evaluation | final | error",
  "data": {
    "request_id": "req_...",
    "turn_id": "turn_...",
    "sequence": 4,
    "payload": {}
  }
}
```

Rules:

- monotonically increasing `sequence` per stream;
- no prompts, chain-of-thought, secrets, or raw stack traces;
- terminal event exactly once (`final` or `error`);
- reconnect uses `Last-Event-ID` or a replay endpoint;
- citations reference stable document/chunk IDs.

### 5.2 Sensitive action with approval

```text
Agent proposes action
  → policy check (role, tool, arguments, risk)
  → create approval record (pending)
  → graph interrupt
  → SSE approval event
  → UI approval card
  → POST /api/approvals/{id}/decision
  → authorize decision
  → resume graph from checkpoint
  → execute idempotently
  → audit result
```

Approvals must expire, be single-use, bind to the exact action/arguments, and survive restart.

### 5.3 Document ingestion

```text
Source connector
  → parse/clean
  → metadata + ACL + version
  → chunk
  → embed
  → upsert into pgvector
  → update manifest
  → invalidate caches
  → record lineage
```

Reindexing must be idempotent by document version/checksum. Retrieval must filter by tenant/ACL **before** ranking or immediately after with a mandatory post-check.

### 5.4 Evaluation run

```text
Dataset version
  → isolated runner (model + retrieval snapshot)
  → capture traces, tool calls, citations
  → deterministic checks + judge + human labels
  → metrics + failure taxonomy
  → compare to baseline
  → gate release
```

---

## 6. Data Model (Target)

| Entity | Key fields |
| --- | --- |
| `tenant` | id, name, status |
| `user` | id, tenant_id, email, roles, status |
| `conversation` | id, tenant_id, user_id, title, created_at, updated_at |
| `message` | id, conversation_id, role, content, created_at, trace_id |
| `turn` | id, conversation_id, request_id, status, latency_ms, token counts |
| `document` | id, tenant_id, source, title, version, checksum, acl_tags, owner |
| `chunk` | id, document_id, ordinal, content, page/section, embedding, metadata |
| `citation` | id, message_id, chunk_id, snippet, rank, score |
| `tool_call` | id, turn_id, tool_name, arguments, result, status, idempotency_key |
| `approval` | id, turn_id, action, arguments_hash, status, decided_by, expires_at |
| `ticket` | existing domain fields + tenant/audit fields |
| `vpn_user` | existing domain fields + tenant/audit fields |
| `eval_dataset` | id, version, description, checksum |
| `eval_case` | id, dataset_id, turns, expected tools/answers, tags |
| `eval_run` | id, dataset_id, commit, model, config, metrics, status |
| `audit_event` | id, tenant_id, actor, action, resource, timestamp, metadata |

**Database:** PostgreSQL for relational + pgvector. SQLite remains for deterministic unit tests and local fallback until migration parity is proven.

**M4 implemented tables:** `documents`, `document_versions`, `chunks`,
`embedding_cache`, and `ingestion_runs` in `migrations/001_initial.sql`. The
remaining entities are target-state and arrive with later milestones (durable
messages/citations at M7, auth/tenancy at M12).

---

## 7. Agent Architecture

### 7.1 Graph nodes

| Node | Responsibility | Deterministic guarantees |
| --- | --- | --- |
| Planner | Produce a bounded plan | Schema validation, fallback plan |
| Executor | Choose tools or draft | Tool allowlist, iteration budget |
| Tools | Validate and execute | Consent, prerequisites, idempotency |
| Retrieval | Retrieve, filter, cite | ACL filter, source contract |
| Evaluator | Judge groundedness/policy | Deterministic blockers override judge |
| Correction | Repair/replan | Bounded attempts |
| Approval | Pause for human decision | Durable interrupt, exact-action binding |
| Finalize | Terminal answer | Explicit status: completed/escalated/unverified/failed |

### 7.2 State

- Short-term: LangGraph checkpoint per `thread_id` (conversation).
- Durable business state: approvals, consent, idempotency ledger, audit.
- Long-term memory: only if a support use case requires it; must be user-scoped and deletable.
- Never store secrets or full prompts containing sensitive data without retention policy.

### 7.3 Stopping conditions

- max executor/tool rounds;
- max correction attempts;
- max retrieval loops;
- wall-clock timeout;
- token/cost budget;
- explicit success predicate;
- policy denial;
- human denial.

All terminal states are explicit and observable.

---

## 8. Retrieval Architecture

```text
Query
  → query analysis (rewrite/decompose/route)
  → ACL/tenant filters
  → hybrid candidates (dense + BM25)
  → fusion
  → rerank
  → context selection/compression
  → citation-bearing context
  → generator
  → grounding check
```

The diagram is the target state. M4 implements the dense-retrieval subset below;
hybrid, fusion, rerank, compression, query transformation, and GraphRAG remain
M5/M6.

### 8.1 Implemented M4 path

```text
corpus/manifest.yaml
  → loaders (PDF page text, Markdown headings, HTML boilerplate removal)
  → cleaning + section metadata
  → chunker (fixed | recursive | heading | sentence | structure | sliding_window | parent_child | semantic)
  → content-hash embedding cache
  → documents / document_versions / chunks (PostgreSQL + pgvector)
  → query embedding
  → tenant + ACL filter in SQL before top-k
  → cosine top-k
  → citation builder (chunk/document/page/section/snippet/score)
  → KB tool content + artifact
  → SSE tool/final payloads + history
```

Semantic chunking (`semantic` and `semantic_embedding`) is implemented by
`chunk_document` using the configured embedding provider: callers can inject
an `embedder`/`embedding_provider` or pass `RagSettings`; with no provider
configured, legacy calls use the deterministic offline hash probe and label it
in chunk metadata (`semantic_fallback_used=true`,
`semantic_fallback_reason`). Provider failures for an injected/configured
provider raise `ChunkingError` instead of silently falling back. FAISS remains
the default backend; `RETRIEVAL_BACKEND=pgvector` opts in and a configured
FAISS store is used only as an explicit `faiss-fallback` when the primary
fails.

Reranking is opt-in. `RERANK_STRATEGY=cross_encoder` uses an injected scorer
or lazily loads the optional `sentence-transformers` CrossEncoder model; when
unavailable or failing, the deterministic lexical proxy is used and the
fallback is exposed in `result.rerank` metadata (`fallback_used`,
`fallback_reason`, `fallback_reranker`, `proxy`).

**Citation contract**

```json
{
  "document_id": "doc_123",
  "title": "VPN User Guide",
  "version": "2026.1",
  "page": 12,
  "section": "Troubleshooting",
  "chunk_id": "chunk_456",
  "snippet": "...",
  "score": 0.82
}
```

No factual KB claim may be presented without a citation when retrieval is required. Ticket/account claims require a matching tool result.

**Index strategy:** the M4 migration creates a pgvector HNSW cosine index over
`vector(1536)`. FAISS remains the runtime default until E-04 and G4; IVFFlat and
FAISS comparisons are still pending. Embedding model, dimension, strategy, and
content hash are stored with each version/chunk; a model or dimension change
requires a reindex.

**GraphRAG/KAG:** optional experiment on a narrow VPN entity graph. Not on the critical path.

---

## 9. Provider Interfaces

```python
class ChatModel(Protocol):
    async def invoke(messages, tools=None, response_schema=None) -> ChatResult: ...
    async def stream(messages, tools=None) -> AsyncIterator[ChatChunk]: ...

class EmbeddingModel(Protocol):
    async def embed_documents(texts: list[str]) -> list[list[float]]: ...
    async def embed_query(text: str) -> list[float]: ...

class Reranker(Protocol):
    async def rerank(query: str, documents: list[str], top_k: int) -> list[RerankResult]: ...

class VectorStore(Protocol):
    async def upsert(chunks, vectors, metadata) -> None: ...
    async def search(vector, top_k, filters) -> list[SearchHit]: ...

class Tracer(Protocol):
    def start_span(name, attributes) -> Span: ...
```

Adapters: Gemini, OpenAI-compatible, AWS Bedrock, Azure OpenAI, GCP Vertex AI. Contract tests verify normalized errors, streaming, tool calls, and token usage.

---

## 10. API Surface (Target)

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/sessions` | Create/restore a conversation |
| GET | `/api/v1/sessions` | List conversations for the user |
| GET | `/api/v1/sessions/{id}` | Load messages/citations |
| DELETE | `/api/v1/sessions/{id}` | Delete conversation |
| POST | `/api/v1/chat` | Stream a turn |
| POST | `/api/v1/approvals/{id}/decision` | Approve/deny an action |
| GET | `/api/v1/approvals/{id}` | Approval status |
| GET | `/api/v1/health` | Liveness/readiness |
| GET | `/api/v1/documents` | Admin document inventory |
| POST | `/api/v1/documents` | Ingest/upload (admin) |
| POST | `/api/v1/evaluations` | Run an eval (admin) |
| GET | `/api/v1/evaluations/{id}` | Eval report |

Current `/api/session` and `/api/chat` remain as compatibility aliases until the React client and tests migrate.

---

## 11. Frontend Architecture

- **Stack:** React + TypeScript + Vite. Styling uses custom CSS design tokens in
  M3; Tailwind remains deferred until component volume or team workflow justifies
  it.
- **Status:** M3 React shell implemented in `frontend/` as an opt-in preview;
  G3 approved. The vanilla UI remains the default until full parity/U3.
- **State:** local stream state + server-backed in-memory sessions; the browser
  stores only session/conversation identifiers and display metadata, never
  secrets or model credentials.
- **Streaming:** `fetch` + an incremental SSE parser; ordered events; abort and
  retry. Automatic stream resume is not implemented yet; the user retries the
  last turn after a transport failure.
- **Components:** chat shell, message bubbles, safe Markdown, ActivityTimeline,
  ToolActivity, PlanView, verification badges, CitationList (M4), history
  sidebar, error/retry, welcome examples, and responsive composer.
- **Accessibility:** semantic labels, keyboard send, Escape/⌘K handling, focus
  styles, reduced-motion support. A full audit remains in U3.
- **Security:** no raw HTML injection; safe URL allowlist; markdown rendered as
  React text nodes; no prompts, tokens, or chain-of-thought in the client.
- **Fallback:** `web/` remains unchanged at port 8000; Vite proxies `/api`,
  `/health`, and `/static` so both clients share one backend.

---

## 12. Security Architecture

| Control | Design |
| --- | --- |
| Identity | OIDC/SSO-compatible auth; short-lived sessions |
| Authorization | Role + tool permissions; object-level checks |
| Document ACL | Mandatory tenant/ACL filters in every retrieval path |
| Prompt injection | Treat retrieved text as untrusted; tool allowlist; approvals; output validation |
| Secrets | Managed secret store; no secrets in images, logs, or frontend |
| PII | Minimize, redact logs/traces, retention/deletion policy |
| Tool execution | Schema validation, least privilege, idempotency, audit |
| Rate limits | Per user/tenant; protect model and tools |
| Audit | Who/what/when/result for sensitive actions |
| Supply chain | Pinned dependencies, image scanning, CI checks |

Threat model is completed in M12; this table is the design baseline.

---

## 13. Deployment Architecture

```text
GitHub Actions
  → lint + deterministic tests + eval smoke
  → build backend/frontend images
  → push to artifact registry
  → deploy Cloud Run (staging → production)
  → health/readiness checks
  → rollback on failure

Cloud Run backend ──► managed Postgres/pgvector
                   ──► secret manager
                   ──► model providers
Cloud Run frontend ──► backend API
```

Local development uses Docker Compose once M11 introduces it. Before that, the existing `.venv` + local SQLite workflow remains supported.

---

## 14. Architecture Decision Records (Proposed)

### ADR-001 — Keep LangGraph as the orchestration baseline

**Status:** proposed.
**Context:** Existing graph, tests, streaming, and team familiarity.
**Decision:** Keep LangGraph unless M2 comparison shows a material advantage elsewhere.
**Consequences:** Explicit state and checkpoints; some framework lock-in; must abstract providers.

### ADR-002 — Modular monolith before services

**Status:** proposed.
**Context:** Small team, single domain, early stage.
**Decision:** One backend deployable with clear modules.
**Consequences:** Simpler operations; must enforce module boundaries; revisit at load/team thresholds.

### ADR-003 — Postgres + pgvector for RAG

**Status:** accepted for M4 implementation; FAISS remains default until G4.
**Context:** Need relational metadata, ACLs, and vectors.
**Decision:** Adopt at M4; keep FAISS fallback during migration.
**Consequences:** One datastore; index tuning; migration work.

### ADR-004 — Durable checkpointer and approvals at M7

**Status:** proposed.
**Context:** In-memory sessions lose state and approvals.
**Decision:** Add LangGraph checkpointer + durable approval/idempotency records.
**Consequences:** Restart safety; schema/migration work; multi-worker readiness.

### ADR-005 — Redis only when measured

**Status:** proposed.
**Context:** Cache/queue temptation.
**Decision:** Defer until M6/M11 evidence.
**Consequences:** Avoids premature complexity; may add later.

### ADR-006 — Neo4j only for GraphRAG/KAG experiment

**Status:** proposed.
**Context:** Graph retrieval is optional.
**Decision:** Isolated experiment; not a core dependency.
**Consequences:** Contains operational cost; avoids graph lock-in.

### ADR-007 — React/TypeScript replaces vanilla UI after parity

**Status:** accepted (2026-12-11; shell implemented, cutover pending).
**Context:** Enterprise UI requirements.
**Decision:** Build React client against existing SSE API; keep vanilla fallback.
**Consequences:** Two UIs temporarily; parity tests; no big-bang rewrite. The
React shell is opt-in until G3 and remaining parity items are approved.

### ADR-008 — Do not rewrite Git history in M0; rotate credentials instead

**Status:** accepted (2026-12-11).
**Context:** `.env` and an OpenAI-compatible key were committed in earlier
history. Untracking the file does not remove the historical blob.
**Decision:** Rotate/revoke the exposed Gemini/OpenAI-compatible keys first and
keep the current history. A `git filter-repo` rewrite is deferred until the
repository owner explicitly approves coordination, force-push, and clone
migration. No secret values are recorded in this decision.
**Consequences:** Rotation removes the security value of the old blobs; history
still technically contains them. Any future history rewrite needs an approved
change record and a re-clone notice. CI should fail if a secret is introduced.
**Evidence:** `REQUIREMENTS_CHECKLIST.md` HYG-01–HYG-10, `PROGRESS.md` risk
register, and the current-tree secret scan.

### ADR-009 — Correlation IDs and JSON turn telemetry are part of the API

**Status:** accepted (2026-12-11).
**Context:** M0 requires request/turn IDs plus token and latency logging, and M9
needs traces that join evaluation, tool, and HTTP records.
**Decision:** Generate `req_*` and `turn_*` IDs at the web/CLI boundary, attach
them to `run_config` metadata, SSE payloads, response headers, and one JSON
`turn_completed` log record. Token totals come from LangChain usage metadata.
**Consequences:** Log consumers get a stable schema; scripted/offline models
report zero tokens; LangSmith and local logs share correlation IDs.
**Evidence:** `support_agent/observability.py`, `support_agent/web.py`,
`tests/test_observability.py`, `docs/API_CONTRACT.md`.

### ADR-010 — Keep LangGraph as the orchestration baseline after M2

**Status:** accepted (2026-12-11).
**Context:** E-02 compared seven frameworks against one frozen deterministic
VPN task. Three were task-runnable; all seven installed and imported. The
weighted matrix is in `experiments/frameworks/README.md`.
**Decision:** Keep LangGraph for production. Do not rewrite the planner,
executor, tools, evaluator, or correction loop for M3–M13 unless a concrete
blocker is demonstrated. Use Pydantic AI as the reference typed-agent
alternative and LlamaIndex Workflows as the reference event-driven alternative
for future experiments.
**Consequences:** NEXUS keeps its existing tests, SSE contract, and graph
investment. The team accepts LangGraph's concepts and dependency surface.
Framework churn is bounded; any switch requires a new ADR with task-level
evidence, a migration plan, and a parallel-run period.
**Evidence:** `reports/m2_framework_parity_2026-12-11.json`,
`experiments/frameworks/README.md`, `tests/test_framework_parity.py`,
`EXPERIMENTS.md` E-02.

### ADR-011 — Separate public and internal payloads at one projection boundary

**Status:** accepted (2026-12-12).
**Context:** The graph, tools, and evaluator need raw retrieved context,
authorization evidence, tool arguments/results, and judge internals to reason
and self-correct. Browsers, SSE clients, and stored display history need only a
small, stable, user-safe view. Serializing graph state directly leaked internal
tool names, full knowledge-base text, access fingerprints, and evaluator
reasons.
**Decision:** All browser-facing payloads pass through
`support_agent/public_payloads.py`. That module owns the `contract_version`
(1.4), per-tool projection registry, deny-by-default handling for unknown tools,
bounded KB summaries with approved citation/evidence snippets, evaluator field
removal, text redaction, and history re-projection. SSE events, final
assistants, error payloads, health/session responses, and history reads call
this boundary; the graph and evaluator keep the full internal records. The
React and vanilla clients render only the projected schema.
**Consequences:** Internal changes no longer automatically become public
schema. New tools must be registered explicitly or they are reported as
`unsupported`. Adding a public field is additive; removing one requires a
contract version bump and an ADR. Public issue text is rewritten when it mirrors
a failed criterion or an unknown tool name. Tests must assert on the public
boundary, not internal graph dictionaries.
**Evidence:** `support_agent/public_payloads.py`, `support_agent/web.py`,
`docs/API_CONTRACT.md` v1.4, `tests/test_public_payloads.py`,
`tests/test_public_boundaries.py`, and ADR-009 correlation fields.

### ADR-012 — Add platform capabilities as an additive package, not a graph rewrite

**Status:** accepted (2026-12-13).
**Context:** M5–M12 require advanced RAG, provider abstraction, MCP, approvals,
memory, multi-agent orchestration, guardrails, audit, evaluation, and deployment.
The production planner/executor/evaluator/correction graph already satisfies the
user-facing VPN workflow and the P0-1/P0-2/P0-3 guarantees.
**Decision:** Put new capabilities in `support_agent/platform/` and
`support_agent/rag/advanced.py`, composed by `platform/services.py`. The web app
receives an optional `PlatformServices` object and exposes catalog, evaluation,
approval, audit, memory, and MCP endpoints. The compiled graph remains the only
answer path for `/api/chat`. Advanced retrieval is opt-in and used for platform
experiments, not silently substituted into the KB tool.
**Consequences:** Existing workflows and tests remain valid. Platform code can
evolve independently as long as it consumes the same authorized
`RetrievalAccess` and `RetrievalHit` contracts. A future migration can promote
advanced retrieval or the orchestrator with an ADR and parity evidence.
**Evidence:** `support_agent/platform/`, `tests/test_platform.py`,
`tests/test_web_platform.py`, `docs/PLATFORM_MODULES.md`.

### ADR-013 — Deny-by-default tool authorization with exact-match approvals

**Status:** accepted (2026-12-13).
**Context:** Tool calls can mutate VPN accounts and support tickets. Unknown
tools, missing ACLs, guardrail violations, and stale approvals must never reach
a handler.
**Decision:** The tool registry checks, in order: unknown tool → required ACL →
guardrails → approval → execution → audit. Approvals bind the tool name and exact
argument map, are idempotent, and can only transition once from `pending`.
MCP binds the authenticated access context at server construction and never
accepts it from the client.
**Consequences:** New tools must declare risk and tags; write tools default to
approval. Approval IDs are not transferable between tools or arguments. Every
outcome produces an audit event when an audit log is configured.
**Evidence:** `support_agent/platform/tool_registry.py`,
`support_agent/platform/approvals.py`, `tests/test_platform.py`,
`tests/test_web_platform.py`.

### ADR-014 — Fail-closed web controls: auth boundary, rate limit, readiness

**Status:** accepted (2026-12-13).
**Context:** Platform endpoints expose operational data and approval actions. The
demo also needs a bounded, observable request path without introducing a full
identity provider.
**Decision:** `access_resolver` remains the trusted authentication boundary.
Missing context returns 401; session fingerprint mismatches return 403; admin
endpoints require the `admin` tag. A per-access fixed-window limiter protects
chat and sensitive platform routes and returns 429 with `Retry-After`.
`/api/ready` reports agent, session, and platform composition checks separately
from liveness. Secrets stay server-side; public payload projection remains the
only browser boundary.
**Consequences:** Production should replace the in-process limiter with a shared
store and integrate a real identity provider at the same resolver seam. The
controls are intentionally composable and independently testable.
**Evidence:** `support_agent/web.py`, `tests/test_web_platform.py`,
`tests/test_web_access.py`, `docs/SECURITY_GOVERNANCE.md`.

---

## 15. Migration Plan

| Phase | Change | Rollback |
| --- | --- | --- |
| M0 | Git hygiene, baseline metrics, API snapshot | Revert commit; keys rotated separately |
| M3 | Typed tools, React shell | Keep vanilla UI; feature flag |
| M4 | pgvector + citations | FAISS adapter remains default until parity |
| M7 | Checkpointer + approvals | SQLite/in-memory fallback for local tests |
| M11 | Docker/Cloud Run/Postgres | Previous image + managed DB snapshot |
| M12 | Auth/ACL/security | Feature flag; deny-by-default fallback |
| M13 | Full integration | Tagged release + rollback image |

**Compatibility rule:** current CLI and `/api/session` + `/api/chat` remain until their replacements pass the same tests.

---

## 16. Open Questions

1. Which auth provider/SSO will the demo use?
2. Is multi-tenancy required for the demo, or only role-based access?
3. Which cloud region and data-residency constraints apply?
4. Is Neo4j available/desired for the GraphRAG experiment?
5. What is the acceptable p95 latency and cost per task?
6. Which document sources are in scope beyond the VPN PDF?
7. Is human approval required for ticket updates, or only creation/provisioning?
8. What retention period applies to conversations and traces?

These are resolved before the relevant milestone, not guessed now.
