# NEXUS — Autonomous VPN Support Agent

NEXUS is a code-grounded demonstration of an autonomous IT support agent for
Acme Corp VPN issues. It combines a LangGraph planner/executor/evaluator graph,
Gemini tool calling, authorized retrieval over a VPN knowledge base, business
rules for tickets and VPN accounts, human approval for sensitive actions, and a
FastAPI/SSE chat adapter with durable sessions and checkpoints.

The project is also a teaching repository: the [learning guide](docs/learning/README.md)
explains every major technology and engineering pattern from first principles,
then traces it into the implementation. The existing [`docs/`](docs/) files remain
the reference layer for contracts, milestone evidence, and operational runbooks.

> **Evidence boundary:** the default chat path is implemented and verified
> offline with scripted models. The prior live Gemini checks predate key rotation.
> Live model quality, a production OIDC round trip, PostgreSQL/pgvector reruns,
> Cloud Run, LangSmith, and GPU/vLLM performance are **not current evidence**.
> The loopback development identity is **not** enterprise authentication.

---

## What NEXUS does

- Plans a support request into an ordered task list.
- Searches an authorized VPN knowledge base and returns document citations.
- Creates tickets, checks and reactivates VPN accounts, provisions missing
  accounts, and updates ticket status under explicit business rules.
- Evaluates each draft with an LLM-as-a-Judge and performs bounded correction or
  replanning.
- Pauses sensitive tools for administrator approval, resumes from a durable
  checkpoint, and prevents duplicate side effects.
- Exposes a browser chat UI, a versioned HTTP/SSE contract, a React preview, and
  a platform operations console.
- Runs offline deterministic tests, retrieval/answer evaluation, performance
  benchmarks, and an integration release gate.

## Documentation map

Detailed reference material lives in [`docs/`](docs/):

- [Project Overview](docs/PROJECT_OVERVIEW.md) — purpose, capabilities, architecture, limitations.
- [Codebase Structure](docs/CODEBASE_STRUCTURE.md) — files, modules, symbols, and dependencies.
- [Architecture](docs/ARCHITECTURE.md) — LLM, orchestration, RAG, tools, persistence, and observability.
- [API and SSE Contract](docs/API_CONTRACT.md) — HTTP/SSE compatibility baseline, version `1.4`.
- [Execution Flow](docs/EXECUTION_FLOW.md) — startup through planning, tools, evaluation, correction, and the next turn.
- [Business Logic](docs/BUSINESS_LOGIC.md) — ticket, VPN, consent, update, and duplicate-prevention rules.
- [State and Data Flow](docs/STATE_AND_DATA_FLOW.md) — `AgentState`, reducers, `carry_state()`, and persistence boundaries.
- [Components and Integrations](docs/COMPONENTS_AND_INTEGRATIONS.md) — external dependencies and internal contracts.
- [Prompts and Evaluation](docs/PROMPTS_AND_EVALUATION.md) — prompts, judge dimensions, thresholds, correction, escalation.
- [Security, Privacy, and Governance](docs/SECURITY_GOVERNANCE.md) — auth, ACLs, guardrails, audit, residual risks.
- [Platform Modules](docs/PLATFORM_MODULES.md) — providers, routing, tools, approvals, jobs, memory, MCP.
- [Evaluation and Performance](docs/EVALUATION_AND_PERFORMANCE.md) — M9–M13 metrics, benchmarks, and limits.
- [Testing and Regression](docs/TESTING_AND_REGRESSION.md) — fixtures, test inventory, live tests, gaps.
- [Setup and Operations](docs/SETUP_AND_OPERATIONS.md) — fresh-clone setup, configuration, troubleshooting.
- [Deployment](docs/DEPLOYMENT.md) — local, container, CI, and the unexecuted Cloud Run runbook.
- [M4 RAG Design](docs/M4_RAG_DESIGN.md) — approved ingestion/pgvector design and evidence.
- [M13 Integration Benchmark](docs/M13_INTEGRATION_BENCHMARK.md) — scenarios, retrieval comparison, gate, and offline limits.

### Learning guide

Start at [`docs/learning/README.md`](docs/learning/README.md) for the reading
roadmap and status vocabulary.

| Chapter | What it teaches |
| --- | --- |
| [01 — Architecture, Backend, and Request Lifecycle](docs/learning/01-architecture-and-backend.md) | System architecture, FastAPI, sessions, concurrency, errors, health/readiness |
| [02 — LLM Engineering and Agents](docs/learning/02-llm-and-agents.md) | LLMs, prompts, structured output, providers, routing, LangGraph, tools, HITL, checkpoints, multi-agent |
| [03 — RAG and Retrieval](docs/learning/03-rag-and-retrieval.md) | Ingestion, parsing, chunking, embeddings, FAISS, pgvector, BM25, reranking, iterative RAG, GraphRAG/CAG, citations, ACLs |
| [04 — Security, Governance, and Persistence](docs/learning/04-security-persistence.md) | OIDC, local fallback, tenant ACLs, guardrails, projection, approvals, idempotency, audit, schemas, checkpoints |
| [05 — Frontend, API, and the SSE Lifecycle](docs/learning/05-frontend-api.md) | Vanilla UI, React preview, SSE, timeline, citations, approvals, history, contract, endpoints |
| [06 — Evaluation, Observability, and DevOps](docs/learning/06-evaluation-observability-devops.md) | Datasets, Recall@K/MRR/nDCG, hallucination checks, benchmarks, metrics, tracing, Docker, CI, Cloud Run runbook, providers |

### Diagram index

| Diagram | Where |
| --- | --- |
| System architecture | This README, below |
| Chat lifecycle | This README, below |
| LangGraph workflow | This README, below |
| RAG pipeline | This README, below; full detail in [Chapter 03](docs/learning/03-rag-and-retrieval.md) |
| Tool and HITL flow | This README, below; full detail in [Chapter 02](docs/learning/02-llm-and-agents.md) |
| OIDC authentication flow | [Chapter 04, §2](docs/learning/04-security-persistence.md) |
| Persistence and checkpoints | [Chapter 04, §12–13](docs/learning/04-security-persistence.md) |
| SSE lifecycle | [Chapter 05, §3](docs/learning/05-frontend-api.md) |

---

## Architecture

```mermaid
flowchart TD
    B["Browser: vanilla UI or React preview"] -->|"HTTP + SSE"| A["FastAPI adapter<br/>auth, sessions, guardrails, rate limit, projection"]
    A --> G["LangGraph agent<br/>planner → executor → tools → evaluator → correction → finalize"]
    A --> P["Platform services<br/>providers, approvals, audit, jobs, memory, MCP"]
    G --> T["Tools<br/>tickets, VPN users, KB search, updates"]
    G --> R["Retrieval<br/>FAISS default, pgvector optional"]
    T --> D[("SQLite demo tables")]
    P --> D
    A --> S[("Durable sessions<br/>web_sessions")]
    G --> C[("Checkpoints<br/>SQLite default / PostgreSQL optional")]
    P --> L[("Operation ledger<br/>SQLite or PostgreSQL")]
    R --> F[("FAISS index or pgvector")]
    A --> O["Prometheus / OpenTelemetry / LangSmith"]
```

The compiled graph is built by `support_agent.graph.build_agent()`. All LLM
dependencies are injectable, so tests use scripted models and never call a
provider. The main chat graph uses native `ChatGoogleGenerativeAI`; the separate
platform `ProviderRegistry`/`ModelRouter` serves platform and multi-agent paths
and is not the main chat path.

### LangGraph workflow

```mermaid
flowchart TD
    S([START]) --> P["Planner"]
    P --> E["Executor"]
    E -->|"tool calls"| A["Approval check"]
    A -->|"decision recorded"| T["Tools"]
    T -->|"tool results"| E
    E -->|"draft answer"| J["Evaluator / judge"]
    J -->|"pass"| F["Finalize"]
    J -->|"fail, attempts remain"| C["Correction"]
    C -->|"replan"| P
    C -->|"retry"| E
    J -->|"judge unavailable"| F
    F --> X([END])
    A -.->|"sensitive: interrupt"| H["Admin decision"]
    H -.->|"resume"| A
```

| Node | Responsibility |
| --- | --- |
| **Planner** | Produces a structured `ExecutionPlan`; falls back to a safe single-task plan if structured output fails. |
| **Executor** | ReAct-style loop that chooses tools, can run multiple rounds, and writes the draft answer. |
| **Approval check** | Interrupts for a sensitive tool call, records an admin decision, and verifies the approval against the exact tool and arguments on resume. |
| **Tools** | Enforces business rules, consent, authorization, approvals, and idempotency before mutation. |
| **Evaluator** | Gemini LLM-as-a-Judge scoring correctness, relevance, RAG grounding, tool selection, instruction compliance, and completeness. |
| **Correction** | Consumes the judge's issues and routes back to the planner or executor. |
| **Finalize** | Returns the verified answer, the best answer with an escalation note, or an explicit unverified response. |

### Chat lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant C as Client
    participant A as FastAPI
    participant G as LangGraph
    participant K as KB / Tools
    participant S as SQLite / PostgreSQL

    U->>C: Send message
    C->>A: POST /api/session
    A->>S: create or restore durable session
    A-->>C: history + pending approval + is_admin
    C->>A: POST /api/chat
    A->>A: resolve access, rate limit, guardrails
    A->>G: stream graph with access context
    A-->>C: assistant_start
    G->>G: planner
    A-->>C: plan
    G->>K: tool call
    K-->>G: result + citations
    A-->>C: tool
    G->>G: evaluator
    A-->>C: evaluation
    alt failed and attempts remain
        G->>G: correction / replan
        A-->>C: correction
    end
    G->>S: checkpoint + session history
    A-->>C: final (or approval_required / error)
    C-->>U: answer, timeline, citations, status
```

### RAG pipeline

```mermaid
flowchart LR
    A["Corpus manifest"] --> B["Load PDF / Markdown / HTML"]
    B --> C["Clean + chunk"]
    C --> D["Embed"]
    D --> E[("FAISS default<br/>or PostgreSQL + pgvector")]
    Q["User query"] --> F["Authorized retrieval"]
    E --> F
    F --> G["Retrieve top-k"]
    G --> H["Tenant + ACL filter"]
    H --> I["Citations + bounded context"]
    I --> J["Executor prompt"]
    J --> K["Answer with evidence"]
```

FAISS is the default runtime backend. The M4 pgvector path is opt-in. Every
retrieval requires a validated `RetrievalAccess` (tenant, principal, ACL tags);
missing or malformed metadata is denied, and unmigrated legacy FAISS records are
denied. Advanced iterative RAG, OKF, BM25/hybrid, reranking, GraphRAG-style
expansion, and CAG-style cache are implemented/tested but **not enabled in the
default chat runtime**.

### Tool and HITL flow

```mermaid
flowchart TD
    A["Executor requests tool"] --> B{"Sensitive HITL tool?"}
    B -->|"no"| C{"Tool validation"}
    B -->|"yes"| D["Create approval + LangGraph interrupt"]
    D --> E{"Admin decision"}
    E -->|"reject"| F["No side effect"]
    E -->|"approve"| G["Verify approval id + exact args"]
    G --> C
    C -->|"unknown / denied"| H["Blocked result"]
    C -->|"allowed"| I["Operation ledger begin"]
    I --> J["Execute tool"]
    J --> K["Record result / failure"]
    K --> L["Replay completed duplicates; block in-progress/failed"]
```

---

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.10+ (validated on 3.12); TypeScript for the React preview |
| API | FastAPI, Uvicorn, Pydantic |
| Agent orchestration | LangGraph, LangChain Core |
| Main chat model | Native `ChatGoogleGenerativeAI`, default `gemini-3.1-flash-lite` |
| Platform providers | Deterministic, Gemini, Bedrock, Azure OpenAI, Vertex adapters; task-aware routing and budgets |
| Retrieval | FAISS (default), PostgreSQL + pgvector (optional), BM25/hybrid/reranking experiments |
| Embeddings | Gemini adapter by default; deterministic `fake-hash-v1` for offline tests |
| Persistence | SQLite demo/platform tables; SQLite or PostgreSQL LangGraph checkpoints; optional PostgreSQL operation ledger |
| Frontend | Dependency-free HTML/CSS/JS default; React 19 + TypeScript + Vite preview |
| Streaming | HTTP POST + Server-Sent Events (SSE), `text/event-stream` |
| Security | OIDC authorization code + PKCE, HMAC session cookies, tenant/ACL authorization, guardrails, approvals, audit |
| Observability | Prometheus text metrics, optional OpenTelemetry OTLP/HTTP, optional LangSmith |
| Packaging | Docker, Docker Compose, GitHub Actions |

---

## Feature status

| Area | Status | Notes |
| --- | --- | --- |
| Planner / executor / tools / judge / correction / finalize | **Implemented; live call not verified** | Offline tests and scripted integration pass; live Gemini evidence predates key rotation |
| FAISS retrieval, citations, ACL enforcement | **Implemented and verified offline** | Default chat path; live embedding quality not current evidence |
| M4 pgvector ingestion and retrieval | **Implemented; live call not verified** | PostgreSQL suite not rerun without a test database |
| Durable web sessions | **Implemented and verified offline** | SQLite, 7-day TTL, 200-session cap |
| LangGraph checkpoints | **Implemented and verified offline** | SQLite default; PostgreSQL optional |
| Durable operation ledger | **Implemented and verified offline** | SQLite or PostgreSQL; blocks duplicate side effects |
| HITL approvals | **Implemented and verified offline (vanilla UI)** | Admin-only decisions; React preview lacks in-chat approval parity |
| OIDC login | **Implemented; live IdP not verified** | Optional; when configured it is the sole identity source |
| Loopback local identity | **Implemented and verified offline** | Development-only; never production authentication |
| Guardrails and PII redaction | **Implemented and verified offline** | Deterministic regex checks; not a complete injection defense |
| Public payload projection | **Implemented and verified offline** | Contract `1.4`, policy `p0-3.1`, deny-by-default tools |
| Platform provider routing / multi-agent / MCP / jobs / memory | **Implemented and verified offline** | Live non-Gemini providers not verified |
| Advanced/iterative RAG, OKF, GraphRAG-style, CAG-style | **Implemented/tested, not default runtime** | Opt-in or experiment paths |
| React preview | **Partially implemented** | No in-chat approval cards, full durable-history parity, auto stream resume, token streaming, or accessibility audit |
| Metrics, Docker, CI | **Implemented and verified offline** | CI builds images; no production deployment |
| LangSmith tracing | **Implemented; live call not verified** | Sends prompts/messages when enabled |
| Cloud Run | **Planned / not executed** | Runbook only; no cloud resource, DNS, or IAM change |
| GPU / vLLM serving | **Configuration-only** | No GPU benchmark or weights verification |
| External security audit | **Planned / deferred** | No certification claim |

Status vocabulary: **Implemented and verified (offline)** means deterministic
tests exercise the behavior without live providers; **Implemented, live call not
verified** means source/tests exist but the external path has not been rerun with
current credentials; **Partially implemented** means a named gap remains;
**Configuration-only** means settings/interfaces exist without a provisioned,
benchmarked runtime; **Planned / deferred** means not implemented.

---

## Quick start

### Requirements

- Python **3.10+** (validated on 3.12).
- A Gemini API key for the real chat model.
- The committed `faiss_index/` directory, or the ability to rebuild it from
  `vpn_user_guide.pdf`.
- Optional: Docker/Compose and PostgreSQL with pgvector for the M4 path.
- Optional: Node 22 for the React preview.

### Local setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env          # fill in GEMINI_API_KEY; never commit .env
python init_db.py             # creates/upgrades support_demo.db and seeds demo users
python web_app.py             # http://127.0.0.1:8000
# or run the CLI:
python tech_support_agent.py
```

The CLI and local web app need an explicit retrieval identity:
`RETRIEVAL_TENANT_ID`, `RETRIEVAL_PRINCIPAL_ID`, and `RETRIEVAL_ACL_TAGS`.
`.env.example` provides a local `demo`/`employee,admin` example. The CLI fails
closed if the values are missing. For a loopback-only web server with no OIDC and
no explicit `RETRIEVAL_*` identity, `web_app.py` can synthesize a local
development identity (default tenant `demo`, principal `local-developer`, ACL
`employee,admin`). A non-loopback bind without `NEXUS_LOCAL_DEV=1` still fails
closed with HTTP 401. The local Compose stack opts in explicitly. Never enable
the fallback in production.

`support_demo.db` is generated and intentionally not tracked. It seeds:

- Alice Johnson — active
- Bob Smith — inactive (reactivation path)
- Any other name — not found (provisioning path)

`init_db.py` is additive (`CREATE TABLE IF NOT EXISTS`, `INSERT OR IGNORE`), so
existing tickets and VPN users are preserved.

### FAISS index

`faiss_index/` is intentionally committed so the demo runs without rebuilding
embeddings. It is built from the manifest's **`active_documents`** list with the
same Gemini embedding configuration the runtime uses for query vectors. The
current active knowledge base is only `doc-vpn-user-guide` (`vpn_user_guide.pdf`);
the other manifest entries remain inventory for loaders and experiments but are
not ingested or retrieved. Rebuild whenever the active list, corpus resources,
chunking parameters, or the embedding model change:

```bash
python build_knowledge_base.py
python build_knowledge_base.py --check
```

The builder writes `faiss_index/nexus_index.json` with the manifest, model and
chunking fingerprint, keeps the previous index under a timestamped
`faiss_index.backup-*` directory, and swaps the new index in only after a
successful build. On startup the app compares that fingerprint with the current
corpus and warns loudly if the index is stale; set `NEXUS_AUTO_REFRESH_KB=1` to
rebuild automatically at startup instead (this makes real embedding calls).
Legacy indexes without metadata can still be migrated with
`migrate_faiss_index.py --manifest corpus/manifest.yaml --apply`, which adds
tenant/ACL/document/version/chunk metadata without touching vectors. A corpus
refresh replaces a legacy index with a fully built one, so migration is only
needed when preserving the old PDF-only vectors.

### Optional pgvector path

FAISS remains the default. To exercise PostgreSQL + pgvector locally:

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

RAG Studio upload embeddings are persisted separately from the shared corpus
index in the `upload_vectors` table (migration
`migrations/002_upload_vectors.sql`). With `DATABASE_URL` set, Stage 3 writes
every generated chunk vector with its text, page/section, model, dimensions,
owner/session identifiers, and timestamp; records survive restarts and are read
by RAG Studio → Vector storage and by upload-scoped retrieval.

Required configuration:

```bash
POSTGRES_PASSWORD=<local-password>   # consumed by compose.yaml
DATABASE_URL=postgresql://nexus:<local-password>@127.0.0.1:5432/nexus
```

Start the database and let the app apply pending migrations:

```bash
docker compose up -d postgres
# migrations run automatically on first RAG Studio vector access
```

The stored vector dimension is fixed by `EMBEDDING_DIM` (default 1536) at
migration time. Generate embeddings at that dimension or use a new schema for a
different model/dimension; mismatches fail with an error instead of mixing
vector spaces. If `DATABASE_URL` is configured but PostgreSQL is unreachable,
Stage 3 storage fails clearly. If `DATABASE_URL` is unset, the UI labels
vectors as temporary process memory instead of claiming persistence.

The fake provider is for plumbing tests only. Live Gemini ingestion requires
rotated keys and explicit `--allow-live`; E-04/E-05/E-06 remain blocked until
then. Set `RETRIEVAL_BACKEND=faiss` to return to the default.

### Agent Inspector (inside AI Agent Chat)

The React chat header includes an **Inspector** toggle that opens a runtime debug
console without changing normal chat. It shows each assistant message's real trace
(lifecycle stages, routing decisions, retrieval ranking/inclusion, captured prompt
sections, token/context usage, LangGraph executed path, sanitized tool calls,
memory/session/checkpoint data, and performance/cost estimates with honest
unavailable notes). Its **Knowledge Base** tab adds scoped document metadata/PDF
preview, chunk explorer, real embedding/vector inspection, vector-db search, and
versioned reprocess/re-embed/re-index/replace/rollback/delete workflows that keep the
previous active version until a new version commits. Shared/sample corpus documents
stay read-only; every route uses the existing authentication/access boundary.

### React preview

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

Vite proxies `/api`, `/health`, and `/static` to `http://127.0.0.1:8000`. See
[`frontend/README.md`](frontend/README.md) for lint/test/build commands and known
gaps. The vanilla UI remains the default and has the complete approval and
durable-history path.

---

## Configuration

Copy `.env.example` to `.env`. Never commit `.env`.

```dotenv
GEMINI_API_KEY=your-gemini-api-key

# Optional
# GEMINI_MODEL=gemini-3.1-flash-lite
# GEMINI_THINKING_LEVEL=minimal
# SUPPORT_DB_PATH=./support_demo.db
# LOG_LEVEL=INFO

# Durable execution (default on in the web runtime)
# NEXUS_DURABLE_EXECUTION=1
# NEXUS_SESSION_BACKEND=durable
# NEXUS_CHECKPOINT_BACKEND=sqlite
# NEXUS_CHECKPOINT_DB=./support_checkpoints.db
# PLATFORM_DATABASE_URL=postgresql://...

# Explicit identity for the CLI and local web app
# RETRIEVAL_TENANT_ID=demo
# RETRIEVAL_PRINCIPAL_ID=local-employee
# RETRIEVAL_ACL_TAGS=employee

# Loopback-only local web identity fallback (never production)
# NEXUS_LOCAL_DEV=
# NEXUS_LOCAL_TENANT_ID=demo
# NEXUS_LOCAL_PRINCIPAL_ID=local-developer
# NEXUS_LOCAL_ACL_TAGS=employee,admin

# HITL approvals. Defaults to provision_vpn_user,update_ticket.
# Add create_support_ticket to require admin approval for ticket creation.
# NEXUS_HITL_ENABLED=1
# NEXUS_HITL_TOOLS=

# Optional retrieval / LLM controls
# RETRIEVAL_BACKEND=faiss
# RETRIEVAL_FALLBACK_ENABLED=false
# RETRIEVAL_K=4
# Local real embeddings (recommended): ollama pull nomic-embed-text
# EMBEDDING_PROVIDER=ollama
# EMBEDDING_MODEL=nomic-embed-text
# EMBEDDING_DIM=768
# OLLAMA_BASE_URL=http://127.0.0.1:11434
# Gemini embeddings:
# EMBEDDING_PROVIDER=gemini
# EMBEDDING_MODEL=gemini-embedding-2
# EMBEDDING_DIM=1536
# NEXUS_RAG_CACHE=0
# NEXUS_LLM_CACHE=0
# NEXUS_LLM_BUDGET_USD=0.25
# NEXUS_LLM_TOKEN_BUDGET=200000

# Optional auth / observability
# NEXUS_ENV=development
# NEXUS_OIDC_ISSUER=https://idp.example.com
# NEXUS_OIDC_CLIENT_ID=...
# NEXUS_OIDC_REDIRECT_URI=https://support.example.com/auth/callback
# NEXUS_SESSION_SECRET=<at-least-32-random-characters>
# NEXUS_OIDC_ROLE_ACL_MAP={"admin":["admin","employee"],"employee":["employee"]}
# LANGCHAIN_TRACING_V2=true
# LANGCHAIN_API_KEY=...
# LANGCHAIN_PROJECT=vpn-support-agent
# NEXUS_METRICS_TOKEN=...
```

The default chat model is `gemini-3.1-flash-lite`. Some newer Gemini models reject
`thinking_level="minimal"`; set `GEMINI_THINKING_LEVEL=` (empty) or choose a
compatible model. The platform provider registry is separate: it is constructed
with `allow_live=False` by default, and live adapters require an explicit opt-in
and credentials. The RAG embedding path blocks live provider calls unless
`ALLOW_LIVE_PROVIDER_CALLS=1`.

### Authentication boundary

OIDC is optional in local development. Set `NEXUS_ENV=staging` or
`NEXUS_ENV=production` to make it mandatory: startup rejects the loopback/local
identity, missing OIDC settings, non-HTTPS issuer/redirect URLs, insecure
cookies, and disabled durable execution. When `NEXUS_OIDC_ISSUER` is configured,
OIDC is the **sole** identity source: a missing or invalid cookie returns 401 and
the adapter does not fall back to the local resolver. The flow uses authorization
code + state + nonce + PKCE S256, validates the ID token against JWKS, maps
tenant/role claims to ACL tags, and stores only a signed access context in an
`HttpOnly`, `Secure` cookie. No raw token is stored in the application cookie.

Without OIDC, a deployment should pass a trusted `access_resolver` from its
upstream authentication layer. The loopback `NEXUS_LOCAL_*` fallback exists for
development only; automatic mode rejects forwarded headers, non-loopback clients,
and non-loopback Host headers. It is not enterprise authentication and must never
be enabled in production.

Session and chat endpoints fail closed with HTTP 401 when no valid access context
is available, and HTTP 403 when an existing session is reused with a different
access fingerprint. Admin routes require the `admin` ACL tag.

---

## Persistence and durability

The web runtime enables durable execution by default
(`NEXUS_DURABLE_EXECUTION=1`). That means the old “in-memory only” limitation no
longer applies to the web path:

| Store | Contents | Default | Optional PostgreSQL? |
| --- | --- | --- | --- |
| `web_sessions` | Conversation state, display history, demo mode, access fingerprint | SQLite | No |
| `langgraph_checkpoints` / `langgraph_checkpoint_writes` | Graph state, pending writes, resume points | SQLite | Yes, `NEXUS_CHECKPOINT_DSN` / `DATABASE_URL` |
| `platform_operations` | Side-effect ledger and replayed results | SQLite | Yes, `PLATFORM_DATABASE_URL` |
| `platform_approvals` | Pending/approved/rejected approval records | SQLite | No |
| `platform_audit` | Redacted security and governance events | SQLite | No |
| `tickets`, `vpn_user_access` | Demo business data | SQLite | No |
| `evaluation_history`, `tool_events`, `improvement_suggestions`, `prompt_versions`, `regression_runs` | Improvement analytics | SQLite | No |
| `platform_jobs`, `agent_memory`, `llm_response_cache` | Jobs, scoped memory, optional LLM cache | SQLite | No |
| `faiss_index/` or pgvector schema | Retrieval vectors and metadata | FAISS | Optional pgvector |

Durable web sessions use a 7-day TTL and a 200-session cap. Checkpoints map the
LangGraph `thread_id` to the session id, so an interrupted approval can resume
after a restart. The operation ledger is separate from the checkpoint: the
checkpoint restores graph execution; the ledger records whether a business side
effect already happened. A `completed` operation replays its result; `in_progress`
or `failed` operations block automatic retry and require reconciliation.

The CLI remains stateless across processes and uses `carry_state()` to carry the
needed fields between turns. The web path is durable. Session locks are still
process-local, so two workers or tabs can race on one session; the current
single-instance deployment assumes one Uvicorn worker for concurrent-turn safety.
PostgreSQL is supported for checkpoints and the operation ledger, not for every
platform table.

---

## Tools, consent, and approvals

| Tool | Purpose | Safety rule |
| --- | --- | --- |
| `search_vpn_knowledge_base` | Authorized retrieval over the VPN guide/M4 corpus with citations. | Read-only; tenant/ACL-checked hits and re-checked citations. |
| `create_support_ticket` | Create a ticket. | Requires the employee's real name; placeholders are blocked. |
| `check_vpn_user` | Check status and reactivate inactive users. | Requires an existing ticket and explicit consent in a later turn. |
| `provision_vpn_user` | Create a VPN account for a missing employee. | Requires a prior check that found no account plus explicit consent in a later turn. |
| `update_ticket` | Change ticket status and append a note. | Cannot run in the same turn as check/provision. |

Consent and business rules are enforced in code, not only in prompts:

1. A ticket requires a real employee name supplied by the user; placeholder names
   (`employee`, `user`, `customer`, etc.) are rejected before insert.
2. `check_vpn_user` requires an existing ticket **and** affirmative consent
   recorded after the agent asked, in a later user turn.
3. `provision_vpn_user` requires a prior check that found no account **and**
   explicit affirmative consent in a later turn.
4. `update_ticket` is blocked in the same turn as a status check or provisioning.
5. Side-effect operations use turn-scoped idempotency keys; correction retries
   replay the completed result instead of mutating SQLite again.
6. A decline clears the pending consent action.
7. Tool-reported IDs, statuses, and names are preserved by prompt rules and
   checked by the judge.

HITL approvals are enabled with durable execution. The default sensitive set is
`provision_vpn_user,update_ticket`; ticket creation is protected by the consent
and business rules. To also require administrator approval before ticket
creation:

```bash
NEXUS_HITL_TOOLS=create_support_ticket python web_app.py
```

The graph pauses with `approval_required`, persists the exact tool and arguments,
and resumes through `POST /api/chat/resume` after an admin decision. The resume
path verifies the approval id, tool, and exact arguments before executing. The
vanilla UI has approval cards; the React preview does not yet have in-chat
approval parity.

---

## API and SSE

The frozen public contract is documented in
[`docs/API_CONTRACT.md`](docs/API_CONTRACT.md). `contract_version` is `1.4`; the
projection policy is `p0-3.1`.

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Vanilla chat UI. |
| `GET /api/health` | Liveness, model, tracing, demo, platform, auth, checkpoint, and telemetry summary. |
| `GET /api/ready` | Readiness: agent, session store, platform, checkpoint, jobs, MCP. |
| `GET /metrics` | Prometheus text metrics; optional `NEXUS_METRICS_TOKEN`. |
| `POST /api/session` | Create/restore a session; returns projected history, `is_admin`, and `pending_approval`. |
| `POST /api/chat` | Run one turn and stream SSE. |
| `POST /api/chat/resume` | Admin approval decision and graph resume. |
| `GET /api/auth/config` | Public auth mode metadata. |
| `GET /api/auth/me` | Current authenticated identity. |
| `GET /auth/login` | Start OIDC login. |
| `GET /auth/callback` | OIDC callback. |
| `POST/GET /auth/logout` | Clear the OIDC cookie; no shared server-side revocation. |
| `GET /api/platform/catalog` | Provider, tool, agent, guardrail, MCP metadata (no secrets). |
| `POST /api/platform/orchestrate` | Multi-agent orchestration path. |
| `GET /api/platform/evaluation` | Retrieval/answer metrics and release gate. |
| `POST /api/platform/llm/complete` | Admin-only provider completion. |
| `GET/POST /api/platform/jobs` | Admin-only job list/create. |
| `GET /api/platform/jobs/{id}` | Admin-only job status. |
| `POST /api/platform/jobs/{id}/cancel` | Admin-only cancel. |
| `POST /api/platform/jobs/{id}/retry` | Admin-only retry. |
| `GET /api/platform/approvals` | Admin-only pending approval queue. |
| `POST /api/platform/approvals/{id}` | Admin-only approval decision. |
| `GET /api/platform/audit` | Admin-only redacted audit events. |
| `POST /api/platform/memory/search` | Scoped memory search. |
| `POST /api/platform/mcp` | MCP JSON-RPC. |

SSE events are `assistant_start`, `status`, `plan`, `tool`, `evaluation`,
`correction`, `approval_required`, `final`, and `error`. Every frame carries
`contract_version`, `request_id`, `turn_id`, and, where applicable, `timeline`,
`activity`, and `current_status`. The stream is node/tool granular, not
token-level. The client reads it with `fetch` plus a body reader, not
`EventSource`, because the request needs a JSON POST body.

Errors before the stream: empty message → 422; guardrail block → 400; missing
access → 401; non-admin resume or session fingerprint mismatch → 403. A busy
session, agent exception, or judge outage is represented inside the stream and
never turned into a false “verified” answer.

---

## Evaluation and correction

The runtime judge returns structured output with an overall score, pass flag,
issues, correction suggestions, and dimension scores. `passed` is forced false
below the configured threshold even if the model says true. A failure triggers
correction if attempts remain; planning/tool-selection problems route back to the
planner. After the limit, finalize returns the best response seen and an
escalation note.

A judge outage is **not** a pass. When the judge times out, is unavailable, or
returns malformed structured output:

- `evaluation.verification_status` becomes `unavailable`;
- `evaluation.passed` is false and the score is 0;
- routing goes straight to finalize;
- `execution_status` becomes `unverified`;
- the final answer carries an explicit escalation note.

Only a real judge decision can produce `verification_status: verified` and
`execution_status: completed`.

### Offline evidence

| Artifact | Result | Scope |
| --- | --- | --- |
| `reports/m9_eval_2026-12-13.json` | 5 answer cases; faithfulness 0.8734; relevance 0.4433; coverage 0.8333; 0 high-risk; gate passed | Offline deterministic fixtures; retrieval metrics `measured: false` |
| `reports/m10_performance_2026-12-13.json` | Provider p95 0.002 ms; retrieval p95 0.003 ms; 8-worker p95 0.009 ms; cache hit ratio 0.99; cost $0.00 within $0.05 | Deterministic harness only; not hosted model latency |
| `reports/m13_integration_2026-12-13.json` | 7/7 scenarios; 0 duplicate/failed tools; 0 ACL leakage; 1 expected pre-consent block; gate passed | Real graph/SSE with scripted LLM and `fake-hash-v1` embeddings; `not_live_evidence: true` |

M13 offline retrieval comparison (30 queries, provisional labels):

| Variant | Recall@5 | MRR | nDCG@5 |
| --- | ---: | ---: | ---: |
| Dense baseline | 0.5926 | 0.5237 | 0.5341 |
| BM25 baseline | **0.7778** | **0.5763** | **0.6039** |
| Hybrid | 0.7407 | 0.5639 | 0.5981 |
| Hybrid + rewrite | 0.7037 | 0.5494 | 0.5630 |
| NEXUS agentic | 0.7407 | 0.5639 | 0.5981 |
| NEXUS graph | 0.7407 | 0.5639 | 0.5981 |

The BM25 baseline beats dense on this small synthetic corpus. This is a
directional experiment, not proof that BM25 is universally better, and the
default chat path remains FAISS. The M13 gate is integration evidence, not live
model-quality evidence.

---

## Observability

Tracing is disabled by default; the agent works without it.

```dotenv
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=your-langsmith-api-key
LANGCHAIN_PROJECT=vpn-support-agent
```

When enabled, LangSmith captures graph/node execution, tool calls, judge
decisions, corrections, and final status. LangSmith records prompts/messages, so
review retention before enabling it on real employee conversations.

NEXUS also exposes:

- **Prometheus metrics** at `/metrics`: HTTP requests/latency/in-flight, tool
  calls, auth events, retrieval queries, provider requests/tokens/cost, cache
  events, routing, errors, jobs, and MCP calls. Labels are low-cardinality and do
  not include tenant/session/principal ids.
- **Structured turn logs** from `support_agent/observability.py` with request and
  turn ids, status, latency, model, tool count, score, and token totals. Logs
  avoid prompts and raw tool outputs.
- **Optional OpenTelemetry** over OTLP/HTTP when the SDK/exporter and endpoint are
  configured. Missing packages are reported as disabled; no spans are fabricated.
- **Health/readiness** at `/api/health` and `/api/ready`; container healthchecks
  call `/api/health`.

Application logs cover planner decisions, executor iterations, tool
success/failure/duplication, evaluator decisions, corrections, and final status.
Set `LOG_LEVEL=DEBUG` for more detail. Logs intentionally avoid user message text,
tool arguments/results, API keys, and tokens.

---

## Testing and CI

```bash
source .venv/bin/activate
pytest -q
```

The deterministic suite uses scripted/mocked LLMs and temporary SQLite databases.
It covers the planner → executor → RAG tool → evaluator flow, multi-round tool
execution, planner fallback, tool failures and blocks, consent, duplicate side
effects, judge unavailability, correction/replanning, FastAPI/SSE events, public
projection, retrieval ACLs, durable sessions/checkpoints, approvals, platform
modules, and the M13 gate.

Recorded validation (2026-12-13/14): **364 passed, 6 skipped** without
`TEST_DATABASE_URL`; **366 passed, 4 skipped** with a PostgreSQL test database;
Ruff clean; vanilla contract tests 10 passed; frontend lint/test/build green.
Re-run rather than treating these counts as permanent.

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

### M4 RAG and pgvector tests

```bash
# default: fake embeddings, no database required
pytest -q

# opt-in PostgreSQL integration tests
TEST_DATABASE_URL="postgresql://nexus:<local-password>@127.0.0.1:5432/nexus_test" \
  pytest -q tests/test_rag_pgvector.py
```

The PostgreSQL suite was not rerun for the documentation work because this
environment has no test database. The M4 offline ingestion produced 9 documents,
96 chunks, 14,523 estimated tokens, and 0 errors with `fake-hash-v1`; the report
is `reports/ingestion/ing_20261212T062209Z_77d2499c.json`. Fake-embedding rankings
are not retrieval-quality evidence. Live E-04/E-05/E-06 remain blocked until keys
are rotated.

### Live Gemini/FAISS checks

These make real API calls and are skipped by default:

```bash
RUN_LIVE_TESTS=1 pytest -q tests/test_live_integrations.py
```

They validate Gemini chat completion, FAISS similarity retrieval through the
configured embeddings, and a full one-turn graph run with real planning,
retrieval, execution, and judge verification. Historical live evidence reported
2 passed before key rotation; it is **not current evidence**. Re-run only after
the exposed keys are rotated.

### CI

`.github/workflows/ci.yml` runs on every push and pull request:

1. Ruff and repository secret scan.
2. Full backend test suite.
3. Offline evaluation gate.
4. Offline performance smoke.
5. LangGraph framework parity baseline.
6. M13 integration/demo gate.
7. Frontend lint, Vitest, and production build.
8. Backend and frontend container build smoke.

No live provider, cloud credential, or database secret is required by CI.

---

## Self-improvement and regression

Every judge result and tool call is written to SQLite on a best-effort basis; an
analytics failure never breaks a support conversation:

- `evaluation_history` — score, pass flag, issues, suggestions, dimensions, tool
  calls/failures, retrieval usage, prompt version, plan, response.
- `tool_events` — per-call success/failure and error.
- `improvement_suggestions` — human-reviewable proposed changes.
- `prompt_versions` — prompt/config metadata.
- `regression_runs` — fixed-dataset results for candidate configurations.

```bash
python -m support_agent.improvement
python -m support_agent.improvement --json
python -m support_agent.improvement --limit 500
python -m support_agent.improvement --approve 3
python -m support_agent.improvement --reject 4
```

Suggestions start in `proposed` status. Nothing automatically edits prompts or
production code. A proposed change must be implemented as a candidate, run against
the fixed dataset, reviewed, and approved.

```bash
python -m support_agent.regression
python -m support_agent.regression --dataset eval_dataset.json
python -m support_agent.regression --config-version candidate-v2
```

Each case can assert required tools, forbidden tools, final response content, final
status, and evaluation pass/fail. Results are stored in `regression_runs`. The live
run requires a Gemini key; unit tests use mocked models.

`PROMPT_VERSION` in `support_agent/prompts.py` identifies the active prompt
configuration. `register_prompt_version()` records model/threshold/retry
configuration. To roll back, revert the prompt/config commit and re-run the
regression suite; historical results remain available.

---

## Deployment

### Local

```bash
python web_app.py                 # http://127.0.0.1:8000
# development reload:
uvicorn web_app:app --reload
```

`WEB_HOST` and `WEB_PORT` override the bind address. Use one Uvicorn worker for
concurrent turns on the current SQLite session store.

### Containers

```bash
docker build -t nexus-api .
docker build -t nexus-web ./frontend
POSTGRES_PASSWORD=local-only docker compose up --build
```

The backend image runs as a non-root user and healthchecks `/api/health`. The
frontend image builds with Node 22 and serves the SPA through nginx, proxying
`/api/` to the API with buffering disabled. Compose publishes the API and web UI
on loopback and runs PostgreSQL/pgvector.

### Cloud Run

The runbook is documented in [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md), but it has
**not been executed**. No production deployment, DNS change, cloud resource, or
IAM change was created by this project. The documented command uses Secret
Manager, disables unauthenticated access, and routes rollback traffic to the
previous revision. Do not present it as a live environment.

---

## Repository layout

```text
support_agent/
  graph.py         Planner/executor/tools/evaluator/correction/finalize graph
  state.py         LangGraph state + carry_state()
  prompts.py       Versioned prompts and business rules
  tools.py         SQLite tools and knowledge-base retriever tool
  rag/             Ingestion, chunking, embeddings, FAISS/pgvector, citations, ACLs
  platform/        OIDC, providers, approvals, audit, idempotency, checkpoints, jobs, memory, metrics
  web.py           FastAPI/SSE adapter, sessions, auth boundary, public projection wiring
  public_payloads.py  Public contract allowlists and projection (v1.4 / p0-3.1)
  observability.py Structured turn logs and usage totals
tech_support_agent.py   Real Gemini/FAISS wiring, CLI, build_web_agent()
web_app.py              Browser chat entry point and runtime composition
web/                    Dependency-free HTML/CSS/JS client
frontend/               React + TypeScript + Vite preview and platform console
docs/                   Reference documentation
docs/learning/          Teaching guide (six chapters)
experiments/            Evaluation, retrieval, performance, M13 scenarios, framework parity
reports/                Committed offline evidence
tests/                  Deterministic tests + opt-in live integration tests
```

---

## Known limitations and pending work

- Live Gemini/embedding quality is not current evidence until exposed keys are
  rotated and the live checks are rerun.
- The retrieval gold set is provisional (`labels_reviewed: false`); the answer
  fixture set is small (5 cases). Do not treat offline metrics as production
  quality certification.
- PostgreSQL/pgvector integration was not rerun for the documentation work because
  no test database was available. FAISS remains the default.
- `semantic` chunking is listed in settings but is not implemented; it raises
  `ChunkingError`. Use the supported strategies.
- Advanced/iterative RAG, OKF, BM25/hybrid, reranking, GraphRAG-style expansion,
  and CAG-style cache are implemented/tested but not enabled in the default chat
  runtime.
- Web session locks, the rate limiter, and some platform stores are process-local.
  Multi-worker concurrency on one session is not coordinated. PostgreSQL is
  supported for checkpoints and the operation ledger, not every table.
- React preview lacks in-chat approval cards, full durable-history parity,
  automatic stream resume, token-level streaming, and a full accessibility audit.
- The loopback local identity is development-only and is not enterprise
  authentication. OIDC has not been exercised against a live IdP in this
  repository, and there is no shared revocation store.
- Guardrails are deterministic regex checks; they reduce common prompt-injection
  and PII exposure but cannot detect every variant. PII redaction is applied to
  audit details and reporting, not to the chat message that reaches the model or
  the stored conversation history.
- LangSmith tracing sends conversation data to the configured project when
  enabled; configure retention/redaction appropriately.
- Cloud Run has not been deployed; GPU/vLLM serving is configuration-only and has
  no benchmark evidence.
- External audits, production observability, and enterprise SSO beyond OIDC remain
  owner/deployment actions.
- `langchain-community` is being sunset; the FAISS import currently emits a
  `DeprecationWarning`. Migration to a standalone FAISS integration package is
  pending upstream guidance.

---

## Security hygiene

- `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `.idea/`, and `*.db` are ignored and
  are not tracked. Local copies are preserved.
- `.env.example` is the safe template.
- `faiss_index/` and `vpn_user_guide.pdf` are intentionally tracked assets.
- `support_demo.db` is generated by `init_db.py`.
- Keep `requirements.txt` and `pyproject.toml` in sync.
- CI runs a repository secret scan.

**Security action required by the repository owner:** an `.env` file containing
non-empty API-key assignments was previously committed. Removing it from the
working tree/index does not remove it from Git history. Revoke and rotate the
exposed Gemini/OpenAI (and any other) keys in the provider consoles. History
rewriting/force-pushing has **not** been performed and requires explicit
approval.

---

## Recommended learning sequence

### Beginner — understand the product and the request path

1. Read the overview and architecture sections above.
2. Read [Chapter 01 — Architecture, Backend, and Request Lifecycle](docs/learning/01-architecture-and-backend.md).
3. Skim [Chapter 05 — Frontend, API, and SSE](docs/learning/05-frontend-api.md) for the session/stream/UI flow.
4. Run the local UI and send one knowledge-base question.

### Intermediate — understand the agent and the knowledge layer

5. Read [Chapter 02 — LLM Engineering and Agents](docs/learning/02-llm-and-agents.md).
6. Read [Chapter 03 — RAG and Retrieval](docs/learning/03-rag-and-retrieval.md).
7. Trace a turn from `POST /api/chat` through the planner, KB tool, evaluator,
   correction, and finalize.
8. Read [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md) and
   [`docs/STATE_AND_DATA_FLOW.md`](docs/STATE_AND_DATA_FLOW.md).

### Advanced — understand safety, state, and evidence

9. Read [Chapter 04 — Security, Governance, and Persistence](docs/learning/04-security-persistence.md).
10. Read [Chapter 06 — Evaluation, Observability, and DevOps](docs/learning/06-evaluation-observability-devops.md).
11. Run the offline evaluation, performance smoke, and M13 gate.
12. Inspect the committed reports and their scope flags.

### Expert — reason about production trade-offs

13. Read all six chapters and the reference deep dives:
    [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md),
    [`docs/EXECUTION_FLOW.md`](docs/EXECUTION_FLOW.md),
    [`docs/SECURITY_GOVERNANCE.md`](docs/SECURITY_GOVERNANCE.md),
    [`docs/EVALUATION_AND_PERFORMANCE.md`](docs/EVALUATION_AND_PERFORMANCE.md),
    [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).
14. Re-run a live provider check after key rotation, then compare the evidence
    with the offline claims.
15. Review the multi-instance, revocation, retention, and cloud gaps before
    proposing a production rollout.
