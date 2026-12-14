# Autonomous VPN Support Agent

An autonomous, self-evaluating IT support agent for Acme Corp VPN issues. It
keeps the original LangGraph/LangChain/Gemini/FAISS/SQLite demo capabilities
(knowledge-base retrieval, ticket creation, VPN status checks/reactivation,
account provisioning, ticket updates) and adds structured planning, dynamic
tool execution, LLM-as-a-Judge evaluation, bounded self-correction and
replanning, optional LangSmith tracing, and a human-reviewed continuous
improvement pipeline. M4 adds an opt-in multi-source RAG path (PDF, Markdown,
HTML), PostgreSQL + pgvector storage, and structured source citations while
keeping the existing FAISS index as the default runtime retrieval backend.
Retrieval is fail-closed: every knowledge-base query requires an authenticated
tenant/principal/ACL context, and the optional pgvector → FAISS fallback is
disabled by default.

## Documentation

Detailed, code-level documentation lives in [`docs/`](docs/):

- [Project Overview](docs/PROJECT_OVERVIEW.md) — purpose, capabilities, architecture, limitations.
- [Codebase Structure](docs/CODEBASE_STRUCTURE.md) — every important file, module, symbol, and dependency.
- [Architecture](docs/ARCHITECTURE.md) — LLM, orchestration, RAG, tools, persistence, and observability layers.
- [API and SSE Contract](docs/API_CONTRACT.md) — frozen HTTP/SSE compatibility baseline for the UI migration.
- [Execution Flow](docs/EXECUTION_FLOW.md) — startup through planning, tools, evaluation, correction, and the next turn.
- [Business Logic](docs/BUSINESS_LOGIC.md) — ticket, VPN, consent, update, and duplicate-prevention rules.
- [State and Data Flow](docs/STATE_AND_DATA_FLOW.md) — `AgentState`, reducers, `carry_state()`, and persistence boundaries.
- [Components and Integrations](docs/COMPONENTS_AND_INTEGRATIONS.md) — external dependencies and internal module contracts.
- [Prompts and Evaluation](docs/PROMPTS_AND_EVALUATION.md) — prompts, judge dimensions, thresholds, correction, and escalation.
- [Testing and Regression](docs/TESTING_AND_REGRESSION.md) — fixtures, test inventory, live tests, regression harness, gaps.
- [Setup and Operations](docs/SETUP_AND_OPERATIONS.md) — fresh-clone setup, configuration, troubleshooting, and limitations.

### NEXUS programme documents

The implementation roadmap and living evidence live at the repository root:

- [Requirements Checklist](REQUIREMENTS_CHECKLIST.md) — every requirement, milestone, gate, and evidence link.
- [Progress Dashboard](PROGRESS.md) — current milestone, approvals, baseline metrics, risks, and session log.
- [Learning Roadmap](LEARNING_ROADMAP.md) — topic order, dependencies, and topic-to-feature mapping.
- [Concepts](CONCEPTS.md) — concept cards answering the 12 required questions.
- [Target Architecture](ARCHITECTURE.md) — ADRs and the incremental migration path.
- [M4 RAG Design](docs/M4_RAG_DESIGN.md) — approved design, implementation evidence, and E-04/E-05/E-06 plan.
- [M13 Integration and Benchmark](docs/M13_INTEGRATION_BENCHMARK.md) — seven-scenario demo, retrieval comparison, gate, and offline limits.
- [Hands-On Labs](HANDS_ON.md) — walkthroughs and review checkpoints.
- [Experiments](EXPERIMENTS.md) — experiment protocol, registry, and results.
- [Debugging](DEBUGGING.md) — failure taxonomy and runbooks.
- [Interview Questions](INTERVIEW_QUESTIONS.md) — interview-ready explanations.
- [Repository Audit](REPOSITORY_AUDIT.md) — verified Phase 0 baseline.


## Architecture

```text
START
  │
  ▼
Planner ──────────────► Executor ◄──────────────┐
                          │  │                 │
                tool call │  │ no tool calls   │
                          ▼  │                 │
                        Tools│                 │
                          │  │                 │
                          └──┘                 │
                          │                    │
                          ▼                    │
                      Evaluator                │
                       │     │                 │
                 pass  │     │ fail, attempts  │
                       │     │ remaining       │
                       │     ▼                 │
                       │  Correction ──────────┤
                       │     │                 │
                       │     └── replan ───────┘
                       ▼
                    Finalize
                       │
                       ▼
                      END
```

| Node | Responsibility |
| --- | --- |
| **Planner** | Turns the latest user message into a structured `ExecutionPlan` (goal, ordered tasks, tool hints, whether tools are required). Falls back to a safe single-task plan if structured output fails. |
| **Executor** | ReAct-style loop that chooses tools dynamically, can run multiple tool rounds, and produces the user-facing draft when done. |
| **Tools** | Validates business rules, runs tools, records results/failures, enforces consent and side-effect idempotency. |
| **Evaluator** | Gemini LLM-as-a-Judge with structured output. Scores correctness, relevance, RAG grounding, tool selection, instruction compliance, and completeness. |
| **Correction** | Consumes judge issues/suggestions, removes the rejected draft, and routes to the executor or back to the planner. |
| **Finalize** | Returns the verified passing answer, the best available answer with an escalation note, or an explicit unverified escalation. |

The compiled graph is a standard LangGraph runnable built by
`support_agent.graph.build_agent()`. All LLM dependencies are injectable so the
test suite uses scripted models and never calls an API.

## Execution flow

1. The CLI appends a `HumanMessage` to the carried conversation state.
2. The planner resets per-turn evaluation fields and produces a plan. A replan
   keeps the same turn and increments `replan_count`.
3. The executor either calls tools or writes a draft answer.
4. Tool calls are policy-checked before execution and recorded with turn-scoped
   idempotency keys. Completed side effects are replayed from the ledger rather
   than re-run.
5. The evaluator judges the draft against the plan, conversation, tool results,
   retrieved knowledge-base context, failures, consent state, and completed
   operations.
6. On failure, the correction node either re-executes or replans, up to the
   configured limit.
7. Finalize returns the response and sets `execution_status`.

### Limits

| Limit | Default | Configured in |
| --- | --- | --- |
| Passing score | `80 / 100` | `build_agent(evaluation_threshold=...)` |
| Correction attempts | `2` | `build_agent(max_correction_attempts=...)` |
| Executor tool rounds | `6` | `build_agent(max_tool_iterations=...)` |
| LangGraph recursion limit | `60` | `support_agent.tracing.run_config()` |

## Project layout

```text
support_agent/
  graph.py         Planner/executor/tools/evaluator/correction/finalize graph
  state.py         Typed LangGraph state + carry_state() multi-turn helper
  prompts.py       Versioned planner/executor/judge prompts and business rules
  tools.py         SQLite tools and knowledge-base retriever tool
  rag/             M4 ingestion, chunking, embeddings, pgvector, retrieval, citations
  db.py            SQLite connection/schema helpers
  improvement.py   Evaluation history, failure analysis, suggestions
  regression.py    Fixed-dataset regression harness
  tracing.py       Optional LangSmith configuration/metadata
  web.py           FastAPI/SSE chat adapter, session store, UI event translation
tech_support_agent.py   Real LLM/FAISS wiring, compatibility exports, CLI
web_app.py              Browser chat UI entry point (real agent runtime)
web/                    Dependency-free HTML/CSS/JS chat client
main.py                 Convenience entry point (`python main.py`)
init_db.py              Additive SQLite schema setup
build_knowledge_base.py Rebuilds the FAISS index from vpn_user_guide.pdf
migrate_faiss_index.py  Adds/restores tenant/ACL/document metadata offline
ingest_corpus.py        M4 corpus ingestion into PostgreSQL + pgvector
compose.yaml            Local pgvector/pg17 Docker Compose service
migrations/            Plain-SQL pgvector schema migrations
corpus/                m4-corpus-v1 manifest + synthetic Markdown/HTML docs
experiments/rag/       Gold set and deterministic retrieval metrics
experiments/m13/       Seven-scenario demo, retrieval comparison, full offline gate
eval_dataset.json       Fixed regression scenarios
tests/                  Deterministic tests + opt-in live integration tests
```

## Requirements

- Python **3.10+** (the project is validated on Python 3.12).
- A Gemini API key.
- The committed `faiss_index/` directory, or the ability to rebuild it from
  `vpn_user_guide.pdf`.
- Optional for M4 pgvector work: Docker Desktop/Compose (or an existing
  PostgreSQL instance with pgvector).

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env          # then fill in GEMINI_API_KEY
python init_db.py             # creates/upgrades support_demo.db
python tech_support_agent.py  # or: python main.py
```

The CLI and local web app also require an explicit retrieval identity:
`RETRIEVAL_TENANT_ID`, `RETRIEVAL_PRINCIPAL_ID`, and `RETRIEVAL_ACL_TAGS`.
`.env.example` provides a local `demo`/`employee,admin` example. The CLI fails
closed if any of the three values is missing. For a loopback-only web server
with no OIDC configuration, `web_app.py` falls back to the explicitly local
`NEXUS_LOCAL_*` identity (default principal `local-developer`, ACL
`employee,admin`) so the UI works out of the box; a non-loopback bind without
`NEXUS_LOCAL_DEV=1` still fails closed with HTTP 401. The local Compose stack
opts in explicitly. Never enable this fallback in production.

`support_demo.db` is generated and intentionally **not** tracked. Running
`python init_db.py` creates it and seeds the demo users:

- Alice Johnson — active
- Bob Smith — inactive (exercised by the reactivation path)
- Any other name — not found (exercised by the provisioning path)

`init_db.py` is additive: it uses `CREATE TABLE IF NOT EXISTS` and
`INSERT OR IGNORE`, so existing tickets and VPN users are preserved.

`faiss_index/` **is** intentionally committed because it lets the demo run
without rebuilding embeddings. Rebuild it only when the source PDF changes:

```bash
python build_knowledge_base.py
```

`build_knowledge_base.py` only emits the PDF text/vector index. The committed
index also carries tenant/ACL/document/version/chunk metadata from
`corpus/manifest.yaml`; after a rebuild, restore it without touching vectors or
calling a provider:

```bash
python migrate_faiss_index.py --manifest corpus/manifest.yaml --apply
```

The migration preserves the original under a timestamped `faiss_index.backup-*`
directory and writes a journal plus `reports/rag/faiss_metadata_migration_*.json`.
Backup, candidate, journal, and failed-attempt artifacts are gitignored. Use
`--rollback <backup> --journal <journal>` or `--recover <journal>` after an
interruption.

### Optional M4 pgvector setup

FAISS remains the default. To exercise the M4 PostgreSQL + pgvector path
locally, put a local database password in `.env` (never commit it), then:

```bash
docker compose up -d
# once:
docker compose exec postgres createdb -U nexus nexus_test

export DATABASE_URL="postgresql://nexus:<local-password>@127.0.0.1:5432/nexus"
export TEST_DATABASE_URL="postgresql://nexus:<local-password>@127.0.0.1:5432/nexus_test"
export EMBEDDING_PROVIDER=fake EMBEDDING_DIM=1536 RETRIEVAL_BACKEND=pgvector
export RETRIEVAL_TENANT_ID=demo RETRIEVAL_PRINCIPAL_ID=local-employee RETRIEVAL_ACL_TAGS=employee

python ingest_corpus.py --dry-run
python ingest_corpus.py --embedding-provider fake
python ingest_corpus.py --stats
pytest -o addopts='' -q tests/test_rag_pgvector.py
```

The fake provider is for plumbing tests only. Live Gemini ingestion requires
rotated keys and explicit `--allow-live`; E-04/E-05/E-06 remain blocked until
then. Set `RETRIEVAL_BACKEND=faiss` (the default) to keep the original runtime
path.

## Environment configuration

Copy `.env.example` to `.env`. Never commit `.env`.

```dotenv
GEMINI_API_KEY=your-gemini-api-key

# Optional
# GEMINI_MODEL=gemini-3.1-flash-lite
# GEMINI_THINKING_LEVEL=minimal
# SUPPORT_DB_PATH=./support_demo.db
# LOG_LEVEL=INFO

# Optional M4 RAG/pgvector (FAISS remains the default)
# DATABASE_URL=postgresql://nexus:<local-password>@127.0.0.1:5432/nexus
# TEST_DATABASE_URL=postgresql://nexus:<local-password>@127.0.0.1:5432/nexus_test
# RETRIEVAL_BACKEND=faiss
# RETRIEVAL_FALLBACK_ENABLED=false
# RETRIEVAL_K=4
# RAG_SCHEMA=nexus
# RAG_CHUNK_STRATEGY=recursive
# EMBEDDING_PROVIDER=gemini
# EMBEDDING_ADAPTER=google
# EMBEDDING_MODEL=gemini-embedding-2
# EMBEDDING_DIM=1536

# Required explicit identity for the CLI and local web app
# RETRIEVAL_TENANT_ID=demo
# RETRIEVAL_PRINCIPAL_ID=local-employee
# RETRIEVAL_ACL_TAGS=employee

# Loopback-only local web identity fallback (OIDC and RETRIEVAL_* take priority)
# Leave empty for automatic loopback-only use; set 1 only for an explicit local
# opt-in such as the local Compose stack. Never enable in production.
# NEXUS_LOCAL_DEV=
# NEXUS_LOCAL_TENANT_ID=demo
# NEXUS_LOCAL_PRINCIPAL_ID=local-developer
# NEXUS_LOCAL_ACL_TAGS=employee,admin

# Human-in-the-loop approvals. Defaults to provision_vpn_user,update_ticket.
# Add create_support_ticket to require an administrator before ticket creation.
# NEXUS_HITL_ENABLED=1
# NEXUS_HITL_TOOLS=

# Optional retrieval and LLM performance controls
# NEXUS_RAG_CACHE=0
# NEXUS_RAG_CACHE_ENTRIES=128
# NEXUS_LLM_CACHE=0
# NEXUS_LLM_BUDGET_USD=0.25
# NEXUS_LLM_TOKEN_BUDGET=200000
```

The default chat model is `gemini-3.1-flash-lite`; it was verified end-to-end
during implementation with tool calling, FAISS retrieval, and structured judge
output. Model availability changes over time. Some newer Gemini models reject
`thinking_level="minimal"`; set `GEMINI_THINKING_LEVEL=` (empty) or choose a
compatible model via `GEMINI_MODEL`.

## Retrieval authorization and fallback

Knowledge-base content is authorized before it can reach a prompt, a tool
message, a citation, or the UI:

- A trusted boundary constructs `RetrievalAccess(tenant_id, principal_id,
  acl_tags)` and passes it through `RunnableConfig.configurable["access_context"]`.
  Identity is never accepted from model tool arguments or the chat request.
- The tenant must match exactly. ACL tags use set-intersection (OR) semantics.
  Missing, empty, or malformed tenant/ACL metadata denies the document; it is
  never treated as public.
- The CLI and local web app build the identity from the explicit
  `RETRIEVAL_TENANT_ID`, `RETRIEVAL_PRINCIPAL_ID`, and `RETRIEVAL_ACL_TAGS`
  variables and fail closed when any is missing.
- A deployed web app should pass a trusted `access_resolver` to `create_app()`.
  Missing or invalid access returns HTTP 401. A session is bound to the access
  fingerprint that created it; reuse with a different identity returns HTTP 403.
- The graph re-checks the KB tool's authorization evidence before accepting
  content or citations. A conversation cannot be rebound to a different access
  context across turns.

`RETRIEVAL_FALLBACK_ENABLED` defaults to `false`. Even when enabled, FAISS is
used only for an explicitly transient primary failure (for example a timeout or
temporary unavailability). Authorization, configuration, schema, validation,
and programming failures never fall back. Fallback results are re-authorized
with the same request access before use.

## Running the agent

```bash
python tech_support_agent.py
# or
python main.py
```

Example conversation:

```text
You: My VPN stopped working. My name is Bob Smith.
Agent: ...creates a ticket, gives the ticket ID, and asks whether it may check
       the VPN account status.
You: Yes, please check it.
Agent: ...checks the account, reactivates it if inactive, and asks you to retry.
You: It works now.
Agent: ...updates the ticket to resolved.
```

## Chat UI

The browser UI runs the same compiled agent as the CLI — there is no mock
backend and no hardcoded answer path.

```bash
source .venv/bin/activate
python web_app.py
# open http://127.0.0.1:8000

# Start with the self-correction toggle already on:
python web_app.py --demo-self-correction
```

`WEB_HOST` and `WEB_PORT` override the defaults (`127.0.0.1:8000`). For
development, `uvicorn web_app:app --reload` also works.

Sensitive tools pause for administrator approval when durable execution and
HITL are enabled (the default). The default approval set is
`provision_vpn_user,update_ticket`; ticket creation remains protected by the
consent/business rules without a separate admin approval. To also require
administrator approval before `create_support_ticket`, set:

```bash
NEXUS_HITL_TOOLS=create_support_ticket python web_app.py
```

The local loopback identity includes the `admin` tag; real deployments must
resolve roles from their identity provider.

### React client (opt-in preview)

A React + TypeScript + Vite client lives in [`frontend/`](frontend/). It uses the
same backend and SSE contract; G3 approved it as an opt-in preview, and the
vanilla UI remains the default until full parity/U3.

```bash
# terminal 1: backend
source .venv/bin/activate
python web_app.py

# terminal 2: React client
cd frontend
npm install
npm run dev
# http://localhost:5173
```

Vite proxies `/api`, `/health`, and `/static` to `http://127.0.0.1:8000`, so no
API key or base URL is needed in the browser. See `frontend/README.md` for
lint/build commands and known gaps (React approval cards and durable history).
The served vanilla UI already supports durable history and approvals.

What the UI shows per turn:

- **Workflow timeline** — Planning, Searching Knowledge Base, Checking VPN
  Account, Evaluating Response, Correcting Response, and the final status.
- **Collapsible plan and tool activity** — every tool call, its arguments, its
  result, and whether it succeeded, failed, or was blocked.
- **Source citations** — knowledge-base answers show document title, section,
  page when available, snippet, and score. Citations come from retrieved chunks,
  not from the model.
- **Verification badge** — **Verified** (judge passed at/above threshold),
  **Unverified** (judge unavailable), or **Failed** (evaluation failed or the
  turn escalated after retries).
- **Self-correction demo toggle** — when enabled, each turn uses the demo
  graph. Its first executor attempt deliberately claims an unverified account
  status, the evaluator rejects it, and the retry is shown with the correction
  attempt and second evaluation. The production graph is unaffected.
- **Conversation history** — retained in memory for the browser session and
  restored after a page refresh via `POST /api/session`.
- **Human approval cards** — when a sensitive tool is configured for HITL, the
  turn pauses before execution. Administrators see the exact allowlisted
  arguments and can approve or reject with an optional reason; the decision
  resumes the durable graph. Non-admin users see a waiting state only.

How it is wired:

- `web_app.py` builds an `AgentRuntime` from `tech_support_agent.agent` and
  `build_demo_agent()`, and supplies the explicit local retrieval identity.
- `support_agent/web.py` resolves access for every session/chat request,
  appends the user message, calls
  `graph.stream(state, config=with_access(run_config(...), access), stream_mode=["updates", "values"])`,
  translates node updates into SSE events, then persists the turn with
  `carry_state()`.
- The default frontend is vanilla HTML/CSS/JS in `web/`; there is no build step
  and no external CDN dependency. The opt-in React client is in `frontend/` and
  talks to the same API through the Vite proxy.

HTTP/SSE endpoints:

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Chat UI. |
| `GET /api/health` | Model, tracing, and demo availability. |
| `POST /api/session` | Create or restore a session; returns display history. |
| `POST /api/chat` | Run one turn and stream `assistant_start`, `status`, `plan`, `tool`, `evaluation`, `correction`, `final`, or `error` events. |
| `DELETE /api/session/{id}` | Drop a conversation. |

Session and chat endpoints fail closed with HTTP 401 when no valid access
context is available, and HTTP 403 when an existing session is reused with a
different access fingerprint.

Sessions are **process-local and in-memory** (6-hour TTL, 200-session cap).
Restarting the server clears them, and the adapter must run as a single worker;
the existing agent has no durable checkpointer either. Use one Uvicorn worker
for the demo.

## Tools and capabilities

| Tool | Purpose | Safety rule |
| --- | --- | --- |
| `search_vpn_knowledge_base` | RAG search over the VPN user guide and M4 corpus, returning cited context. | Read-only. Requires authenticated tenant/principal/ACL access; returns only authorized hits and re-checked citations. |
| `create_support_ticket` | Create a ticket. | Requires the employee's real name supplied by the user; placeholder names are blocked. |
| `check_vpn_user` | Check status and reactivate inactive users. | Requires an existing ticket and explicit consent recorded in a later turn. |
| `provision_vpn_user` | Create a VPN account for a missing employee. | Requires a prior check that found no account plus explicit consent in a later turn. |
| `update_ticket` | Change ticket status and append a note. | Cannot run in the same turn as check/provision. |

## Consent, safety, and duplicate prevention

Consent and business rules are enforced in code, not only in prompts:

1. A ticket requires a real employee name supplied by the user. Placeholder
   names (`employee`, `user`, `customer`, etc.) are rejected before SQL insert.
2. `check_vpn_user` requires an existing ticket **and** affirmative consent
   recorded after the agent asked, in a later user turn.
3. `provision_vpn_user` requires a prior check that found no account **and**
   explicit affirmative consent in a later turn.
4. `update_ticket` is blocked in the same turn as a status check or
   provisioning.
5. Side-effect operations are tracked with turn-scoped idempotency keys. If a
   correction retry repeats a ticket creation, reactivation, provisioning, or
   ticket update, the cached result is returned and SQLite is not mutated
   again.
6. A decline clears the pending consent action.
7. Tool-reported IDs, statuses, and names are preserved by prompt rules and
   checked by the judge.

## Evaluation and correction behaviour

The judge returns structured output:

```json
{
  "score": 92,
  "passed": true,
  "issues": [],
  "evaluation_reason": "Grounded in retrieved installation steps and complete.",
  "correction_suggestions": [],
  "factual_correctness": 95,
  "relevance": 95,
  "rag_grounding": 90,
  "tool_selection": 95,
  "instruction_compliance": 100,
  "response_completeness": 88,
  "needs_replan": false
}
```

Behaviour:

- `passed` is forced to `false` when the score is below the threshold, even if
  the model says `true`.
- Empty drafts and executor errors are added as issues. **Implementation gap:**
  the evaluator sets `passed=False` for them, but the later pass recomputation
  only re-checks the judge's flag, verification status, and threshold, so a
  high-scoring judge response could still pass. See
  [Prompts and Evaluation](docs/PROMPTS_AND_EVALUATION.md).
- A failure triggers correction if attempts remain. Correction removes the
  rejected draft and routes to the executor or planner.
- Planning/tool-selection problems (or `needs_replan`) route back to the planner.
- After the correction limit, finalize returns the highest-scoring response
  seen and appends an escalation note.

### Judge unavailable: explicit UNVERIFIED state

An LLM judge outage is **not** a pass. When the judge call fails (timeout,
quota, malformed structured output, etc.):

- `evaluation.verification_status` becomes `"unavailable"`;
- `evaluation.passed` is `false`;
- the score is `0` because the answer is unverified, not merely weak;
- routing goes straight to finalize instead of wasting correction attempts;
- `execution_status` becomes `"unverified"`;
- the final answer carries an explicit escalation note.

Only a real judge decision can produce `verification_status: "verified"` and
`execution_status: "completed"`.

## State management and persistence limitations

`AgentState` carries conversation messages, goal, plan/tasks, current step,
tool results, retrieved context, draft/final response, evaluation and feedback,
correction attempts, best response, execution status, consent state, active
tickets, completed operations, tool failures, and executor errors.

`carry_state()` keeps only the fields needed between CLI turns: messages, audit
collections, consent state, active tickets, completed operations, and the turn
counter. Ephemeral evaluation/plan fields are reset by the planner on a new
user turn.

**Important limitation:** there is no checkpointer or durable conversation
store. Conversation state survives only:

- within one process, and
- only when the caller explicitly passes the previous state (the CLI and
  regression harness use `carry_state()` for this).

If a new process starts, the conversation, pending consent, and completed
operation ledger are gone. SQLite persists tickets, VPN users, evaluation
history, and regression results, but **not** graph state. A restart therefore
cannot prevent a repeated side effect across processes. Add a LangGraph
checkpointer (for example the SQLite checkpointer) if durable sessions are
required.

## Observability

Tracing is disabled by default and the agent works without it.

```dotenv
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=your-langsmith-api-key
LANGCHAIN_PROJECT=vpn-support-agent
```

When enabled, LangSmith captures graph/node execution, tool calls and failures,
judge decisions, correction attempts, side-effect operations, and final status.
`support_agent/tracing.py` attaches metadata to the active run.

Application logs are emitted for planner decisions, executor iterations, tool
success/failure/duplication, evaluator decisions, corrections, and final
status. Set `LOG_LEVEL=DEBUG` for more detail. Logs intentionally avoid user
message text, tool arguments/results, API keys, and tokens; exceptions are
redacted before logging.

LangSmith itself records prompts/messages when tracing is enabled, so review
your data-retention policy before enabling it on real employee conversations.

## Self-improvement pipeline

Every judge result and tool call is written to SQLite on a best-effort basis; an
analytics failure never breaks a support conversation:

- `evaluation_history` — score, pass flag, issues, suggestions, dimensions, tool
  calls/failures, retrieval usage, prompt version, plan, response.
- `tool_events` — per-call success/failure and error.
- `improvement_suggestions` — human-reviewable proposed changes.
- `prompt_versions` — prompt/config metadata.
- `regression_runs` — fixed-dataset results for candidate configurations.

Generate a report:

```bash
python -m support_agent.improvement
python -m support_agent.improvement --json
python -m support_agent.improvement --limit 500
```

Suggestions start in `proposed` status:

```bash
python -m support_agent.improvement --approve 3
python -m support_agent.improvement --reject 4
```

Nothing automatically edits prompts or production code. A proposed change must
be implemented as a candidate, run against the fixed dataset, reviewed, and
approved.

### Regression testing a candidate prompt/configuration

```bash
python -m support_agent.regression
python -m support_agent.regression --dataset eval_dataset.json
python -m support_agent.regression --config-version candidate-v2
```

Each case can assert required tools, forbidden tools, final response content,
final status, and evaluation pass/fail. Results are stored in `regression_runs`.
The live run requires a Gemini key and makes real model calls; unit tests use
mocked models.

### Versioning and rollback

- `PROMPT_VERSION` in `support_agent/prompts.py` identifies the active prompt
  configuration and is stored with evaluation/regression results.
- `register_prompt_version()` records model/threshold/retry configuration.
- Keep candidate prompts behind review; compare their `regression_runs` pass
  rate against the current version before approval.
- To roll back, revert the prompt/config commit and re-run
  `python -m support_agent.regression`; historical results remain available.

## Testing

```bash
source .venv/bin/activate
pytest -q
```

The deterministic suite uses scripted/mocked LLMs and temporary SQLite
databases. It covers:

- Planner → executor → RAG tool → evaluator flow.
- Multi-round tool execution and planner-guided tool selection.
- Planner structured-output failure fallback.
- Tool success, tool exceptions, and blocked calls.
- Missing/incomplete tool-result correction.
- Evaluation pass/fail and threshold enforcement.
- Judge/API unavailability and malformed judge output → **unverified**, never a
  false pass.
- Executor API error/timeout retries and escalation.
- Correction followed by a successful re-evaluation.
- Replanning after planning/tool-execution failures.
- Retry-limit exhaustion, best-response selection, and escalation.
- Consent enforcement, consent decline, and placeholder-name rejection.
- Duplicate side-effect prevention during correction retries.
- Conversation state propagation, `carry_state()`, and the no-checkpointer
  persistence limitation.
- Empty/invalid requests and graceful API error handling.
- Improvement history, suggestions, regression harness, and tracing no-ops.
- FastAPI/SSE chat adapter: streamed workflow events, tool cards,
  Verified/Unverified/Failed mapping, demo correction retry, empty-message and
  busy-session handling, and history restoration after refresh.
- M4 RAG: manifest validation, PDF/Markdown/HTML loaders, cleaning, chunking,
  deterministic IDs, citation dedupe/snippets, FAISS adapter/fallback, retrieval
  ACL filters, zero-hit behavior, and SSE citation/history payloads.
- P0-2 fail-closed retrieval: strict access validation, tenant/ACL filtering in
  FAISS/pgvector/in-memory adapters, SQL-before-ranking predicates, post-checks,
  authorization-artifact verification at the graph boundary (content-only KB
  tools are denied), HTTP 401/403 behavior, session access binding, and the
  transient-only fallback matrix.
- P0-3 public/internal payloads: a single projection boundary for SSE, final,
  error, health/session, and history payloads; deny-by-default unknown tools;
  bounded KB summaries with approved citation snippets; removal of evaluator
  internals; `contract_version: "1.4"` on every event; React and vanilla
  allowlists; and security regression tests.
- M5–M13 platform: advanced retrieval stages with ACL re-checks; provider
  routing and offline adapters; deny-by-default tool registry and MCP; durable
  approvals and scoped memory; guardrails/DLP; audit; multi-agent routing;
  evaluation metrics and release gates; performance benchmarks; readiness and
  rate limiting; repository secret scanning.
- M13 integration: seven end-to-end scenarios through the real graph and SSE
  adapter, a six-variant retrieval comparison, performance aggregation, and a
  single gate covering evaluation, consent, duplicate side effects, safe
  degradation, ACL denial, and recall floor.

### Platform and roadmap tests

```bash
.venv/bin/pytest -o addopts='' -q tests/test_rag_advanced.py \
  tests/test_platform.py tests/test_web_platform.py \
  tests/test_eval_smoke.py tests/test_perf_benchmark.py \
  tests/test_security_scan.py tests/test_m13_integration.py
```

These are offline: deterministic providers, in-memory retrieval, temporary
databases. No live provider or cloud call is made.

### M13 end-to-end demo and benchmark

```bash
# Seven real-graph scenarios with scripted LLM responses
.venv/bin/python -c "from experiments.m13.scenarios import run_all; print(run_all()['passed'])"

# Full offline benchmark: quality gate, six retrieval variants, demo, performance
.venv/bin/python experiments/m13/benchmark.py --check \
  --json-out reports/m13_integration_2026-12-13.json

# CI-friendly gate without the performance section
.venv/bin/python experiments/m13/benchmark.py --skip-perf --check
```

The committed report shows 7/7 scenarios, 0 duplicate or failed tools, 0 ACL
leakage, 1 expected pre-consent block, and NEXUS recall@5 `0.7407` versus the
dense baseline `0.5926`. The run is explicitly offline
(`quality_evidence: false`): it exercises the real graph, HTTP/SSE adapter,
tools, consent rules, retrieval authorization, evaluator/correction loop, and
public projection, but uses scripted LLM responses and `fake-hash-v1`
embeddings. See
[docs/M13_INTEGRATION_BENCHMARK.md](docs/M13_INTEGRATION_BENCHMARK.md).

### M4 RAG and pgvector tests

```bash
# default: fake embeddings, no database required
pytest -q

# opt-in PostgreSQL integration tests (schema fixtures isolate themselves)
TEST_DATABASE_URL="postgresql://nexus:<local-password>@127.0.0.1:5432/nexus_test" \
  pytest -q tests/test_rag_pgvector.py
```

Current results: `282 passed, 6 skipped` without `TEST_DATABASE_URL`; the
PostgreSQL suite was not rerun for this work because this environment has no
test database. The M4 offline ingestion produced 9 documents,
96 chunks, 14,523 estimated tokens, and 0 errors with `fake-hash-v1`; the report
is `reports/ingestion/ing_20261212T062209Z_77d2499c.json`. Fake-embedding
rankings are not retrieval-quality evidence. Live E-04/E-05/E-06 are blocked
until keys are rotated.

### Live Gemini/FAISS checks

These make real API calls and are skipped by default:

```bash
RUN_LIVE_TESTS=1 pytest -q tests/test_live_integrations.py
```

They validate:

- Gemini chat completion;
- FAISS similarity retrieval through the configured Gemini embeddings;
- a full one-turn graph run with real planning, retrieval, execution, and
  judge verification.

During implementation `RUN_LIVE_TESTS=1 pytest -q tests/test_live_integrations.py`
reported **2 passed**. The live one-turn knowledge-base scenario completed with
`gemini-3.1-flash-lite` (verified evaluation, score 100, RAG tool used). If the
model is overloaded or unavailable, the test reports the API error; it is not
counted as a pass. **This is pre-rotation evidence only:** the exposed keys have
not been rotated, so live-provider results are marked unverified and must be
re-run after rotation.

## Repository hygiene and security

- `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `.idea/`, and `*.db` are ignored and
  are no longer tracked. Local copies are preserved.
- `.env.example` is the safe template.
- `faiss_index/` and `vpn_user_guide.pdf` are intentionally tracked assets.
- `support_demo.db` is generated by `init_db.py`.
- The pinned dependencies in `requirements.txt` are mirrored in
  `pyproject.toml`; keep the two in sync.

**Security action required by the repository owner:** an `.env` file containing
non-empty API-key assignments was previously committed. Removing it from the
working tree/index does not remove it from Git history. Revoke and rotate the
exposed Gemini/OpenAI (and any other) keys in the provider consoles. History
rewriting/force-pushing has **not** been performed and requires explicit
approval.

## Known limitations and pending work

- No durable conversation checkpointer; see the persistence section above.
- Browser sessions are also in-memory and process-local; the chat UI must run as
  a single Uvicorn worker, and a server restart starts a new conversation.
- Consent and idempotency ledgers are in-memory and reset on process restart.
- `support_demo.db` is a demo database with seeded users, not a production
  identity source.
- Gemini model availability/latency varies; `gemini-3.1-flash-lite` is the
  validated default, but accounts may differ.
- The judge is another LLM call and can itself be wrong; the current design
  reduces risk with deterministic policy guards and conservative failure
  handling, but does not eliminate judge error.
- The regression dataset is small (three scenarios) and should grow before
  using it for production prompt approval.
- LangSmith tracing sends conversation data to the configured project when
  enabled; configure retention/redaction appropriately.
- `langchain-community` is being sunset; the FAISS import currently emits a
  `DeprecationWarning`. Migrating to a standalone FAISS integration package is
  pending upstream guidance.
