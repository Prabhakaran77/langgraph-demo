# NEXUS — Configurable AI Agent Platform

NEXUS is a developer-friendly demonstration of a **configurable AI support agent** built on
LangGraph. It ships with an Acme Corp **VPN Support Assistant** profile, but the agent's
instructions, behaviour, tools, knowledge sources, and model settings can be changed by an
administrator, so the same platform can run an HR assistant, a general assistant, or a
custom agent.

It combines:

- a **planner → executor → tools → evaluator → correction → finalize** LangGraph workflow,
- **Gemini** tool calling with structured planner/judge output,
- authorized **RAG retrieval** over a VPN knowledge base and an agent-owned document
  knowledge base,
- real **support tools** (tickets, VPN account check/provision/update) with consent and
  business-rule guards,
- **human-in-the-loop** approval for sensitive tools,
- durable **SQLite/PostgreSQL sessions and checkpoints**,
- a **FastAPI + SSE** backend, a vanilla web client, and a **React 19 + TypeScript**
  frontend with an Agent Inspector, a separate RAG Studio learning environment, and an
  **NEXUS Studio / AI Engineering Playground** with 17 navigation entries (dashboard, six core labs, ten studio tools) and a unified experiment platform.

---

## Quick Start

Get the demo running in about five minutes.

```bash
# 1. Clone
git clone https://github.com/Prabhakaran77/langgraph-demo.git
cd langgraph-demo

# 2. Python environment (3.10+)
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate

# 3. Dependencies
pip install -r requirements.txt

# 4. Configuration: add your Gemini API key
cp .env.example .env                # Windows: copy .env.example .env
#    Edit .env and set GEMINI_API_KEY to your Google Gemini key.

# 5. Demo database
python init_db.py

# 6. Start
python web_app.py
```

Open <http://127.0.0.1:8000> and send `Hi`, then ask
`How do I install the VPN on Windows?`.

That is all you need. The React frontend, PostgreSQL, Docker, and test tooling are
optional: see [Optional setup](#optional-setup).

---

## Table of contents

1. [What NEXUS does](#what-nexus-does)
2. [Architecture](#architecture)
3. [Technology stack](#technology-stack)
4. [Prerequisites](#prerequisites)
5. [Installation and setup](#installation-and-setup)
6. [Using the application](#using-the-application)
7. [AI Engineering Playground (NEXUS Studio)](#ai-engineering-playground-nexus-studio)
8. [Agent configuration and knowledge base](#agent-configuration-and-knowledge-base)
9. [Configuration reference](#configuration-reference)
10. [Authentication boundary](#authentication-boundary)
11. [Persistence and durability](#persistence-and-durability)
12. [Tools, consent, and approvals](#tools-consent-and-approvals)
13. [API and SSE](#api-and-sse)
14. [Project structure](#project-structure)
15. [Running tests](#running-tests)
16. [Troubleshooting](#troubleshooting)
17. [Developer extension guide](#developer-extension-guide)
18. [Observability](#observability)
19. [Deployment](#deployment)
20. [Known limitations](#known-limitations)
21. [Documentation map](#documentation-map)

---

## What NEXUS does

- Plans a request into an ordered task list, then executes it with a tool-capable LLM.
- Searches authorized knowledge sources and returns document citations.
- Creates tickets, checks/reactivates VPN accounts, provisions missing accounts, and
  updates tickets under explicit business rules.
- Evaluates each draft with an LLM-as-a-judge and performs bounded correction or
  replanning.
- Pauses sensitive tools for administrator approval, resumes from a durable checkpoint,
  and prevents duplicate side effects.
- Lets administrators **configure the agent** (instructions, personality, tools,
  knowledge sources, model) with version history and rollback.
- Separates the **agent knowledge base** (documents uploaded through the chat) from
  **RAG Studio**, an isolated learning and experimentation environment.
- Exposes a browser chat UI, a versioned HTTP/SSE contract, a React client, an Agent
  Inspector, and a platform operations console.

---

## Architecture

```mermaid
flowchart TD
    B["Browser: vanilla UI or React client"] -->|"HTTP/SSE"| A["FastAPI adapter: auth, sessions, guardrails, rate limit, projection"]
    A --> C["Agent configuration: profiles and versions"]
    A --> G["LangGraph agent: planner, executor, tools, evaluator, correction, finalize"]
    A --> P["Platform services: providers, approvals, audit, jobs, memory, MCP"]
    G --> T["Tools: tickets, VPN users, KB search, updates"]
    G --> R["Retrieval: FAISS default, pgvector optional"]
    R --> AK["Agent knowledge base"]
    R --> F["Shared corpus FAISS index or pgvector"]
    T --> D["SQLite demo tables: tickets, vpn_user_access"]
    P --> D
    A --> S["Durable sessions: web_sessions"]
    G --> CP["Checkpoints: SQLite default, PostgreSQL optional"]
    P --> L["Operation ledger: SQLite or PostgreSQL"]
    A --> ST["Agent Inspector: traces, prompts, KB, performance"]
    ST --> RS["RAG Studio: separate learning environment"]
    A --> PG["NEXUS Studio: dashboard, six labs, ten tools, documents, experiments, runs"]
    A --> O["Prometheus, OpenTelemetry, LangSmith"]
```

The compiled graph is built by `support_agent.graph.build_agent()`. All LLM dependencies
are injectable, so tests use scripted models and never call a provider.

### LangGraph workflow

```mermaid
flowchart TD
    S["START"] --> P["Planner"]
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
    F --> X["END"]
    A -.->|"sensitive action"| H["Admin decision"]
    H -.->|"resume"| A
```

| Node | Responsibility |
| --- | --- |
| **Planner** | Produces a structured `ExecutionPlan`; falls back to a safe single-task plan if structured output fails. |
| **Executor** | ReAct-style loop that chooses tools, runs multiple rounds, and writes the draft answer. |
| **Approval** | Interrupts before sensitive tools, records an admin decision, and re-verifies the approval against the exact tool and arguments on resume. |
| **Tools** | Enforces business rules, consent, authorization, approvals, and idempotency before any mutation. |
| **Evaluator** | LLM-as-a-judge scoring correctness, relevance, RAG grounding, tool selection, instruction compliance, and completeness. |
| **Correction** | Consumes the judge's issues and routes back to the planner or executor. |
| **Finalize** | Returns the verified answer, the best unverified answer with an escalation note, or an explicit failure. |

Conditional routing lives in public functions at the bottom of `support_agent/graph.py`:
`route_after_executor`, `route_after_evaluation`, and `route_after_correction`.

### State management

`support_agent/state.py` defines `AgentState` (LangGraph channels with reducers for
messages, tool results, plans, evaluation, corrections, consent, tickets, completed
operations, and approval decisions). `carry_state()` selects the fields that survive
between CLI turns; the web runtime also persists complete graph state through a
checkpointer.

### LLM integration

- Main chat path: native `ChatGoogleGenerativeAI` (`GEMINI_MODEL`, default
  `gemini-3.1-flash-lite`).
- Structured output for planner and judge, tool binding for the executor.
- A separate platform `ProviderRegistry` / `ModelRouter` (deterministic, Gemini,
  Bedrock, Azure OpenAI, Vertex adapters) serves platform and multi-agent endpoints; it
  is not the main chat path.
- Agent profiles can override the model name, temperature, and maximum output tokens.

### RAG pipeline

```mermaid
flowchart LR
    A["Corpus manifest"] --> B["Load PDF, Markdown, HTML"]
    B --> C["Clean and chunk"]
    C --> D["Embed"]
    D --> E["FAISS default or PostgreSQL with pgvector"]
    Q["User query"] --> F["Authorized retrieval"]
    E --> F
    F --> G["Retrieve top-k"]
    G --> H["Tenant and ACL filter"]
    H --> I["Citations and bounded context"]
    I --> J["Executor prompt"]
    J --> K["Answer with evidence"]
```

- FAISS is the default runtime backend; the pgvector path is opt-in
  (`RETRIEVAL_BACKEND=pgvector`).
- Every retrieval requires a validated `RetrievalAccess` (tenant, principal, ACL tags).
  Missing or malformed metadata is denied, and unmigrated legacy FAISS records are denied.
- The knowledge-base tool is only added to the agent when the active profile enables
  knowledge retrieval and at least one knowledge source.
- Advanced iterative RAG, OKF, BM25/hybrid, reranking, GraphRAG-style expansion, and
  CAG-style cache are implemented and tested but **not enabled in the default runtime**.

### Agent tools and execution

Tools are LangChain `BaseTool` objects executed inside the graph's `tools` node through
`support_agent.tool_contract.execute_tool`, which applies validation, authorization,
approval, idempotency, and result normalization. A profile can enable or disable tools,
but it can never bypass those controls.

### Human-in-the-loop

With durable execution (the web default), the graph interrupts before sensitive tools
(`NEXUS_HITL_TOOLS`, default `provision_vpn_user,update_ticket`). The exact tool and
arguments are stored as an approval record. An administrator approves or rejects it in
the UI or through `POST /api/chat/resume`; the resume path re-verifies the approval
before executing.

### Checkpointing and conversation persistence

- **Web sessions:** `web_sessions` in SQLite (`NEXUS_SESSION_DB`), 7-day TTL, 200-session cap.
- **Graph checkpoints:** `langgraph_checkpoints` / `langgraph_checkpoint_writes` in SQLite
  by default, or PostgreSQL when `NEXUS_CHECKPOINT_DSN` / `DATABASE_URL` is set.
- **Operation ledger:** `platform_operations` prevents repeated side effects across retries
  and restarts.
- **Agent configuration:** versioned profiles in `agent_config.db` (separate database).
- **Agent knowledge base:** documents and chunks in `agent_kb/` (separate directory and
  snapshot).

---

## Technology stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| Language | Python 3.10+ (validated on 3.12) | Backend, agent, RAG, tooling |
| Language | TypeScript | React frontend and typed API clients |
| Agent orchestration | LangGraph 1.2, LangChain 1.3 | Graph workflow, state, checkpointing |
| Chat model | `langchain-google-genai` (`ChatGoogleGenerativeAI`) | Planner, executor, judge |
| Embeddings | Gemini embeddings by default (`gemini-embedding-2`, 1536 dims); Ollama, OpenAI-compatible, and deterministic fake adapters supported | Query/document vectors |
| Vector storage | FAISS (`faiss-cpu`) default; PostgreSQL + `pgvector` optional | Similarity search |
| Database | SQLite (demo, sessions, platform) and PostgreSQL (checkpoints, operation ledger, vector tables) | Persistence |
| Backend framework | FastAPI, Uvicorn, Pydantic | HTTP API and SSE streaming |
| Document parsing | `pypdf`, `beautifulsoup4`, `PyYAML` | PDF/HTML/Markdown ingestion and manifest |
| Frontend | React 19, Vite 8, TypeScript | Chat UI, Agent Inspector, NEXUS Studio (17 playground modules) |
| Frontend tooling | Vitest, oxlint | Unit tests and lint |
| Observability | Prometheus text metrics, optional OpenTelemetry, optional LangSmith | Metrics, traces, logs |
| Packaging | Docker, Docker Compose, GitHub Actions | Deployment and CI |

---

## Prerequisites

**Required**

- Python **3.10+** (3.12 is used by the Docker image)
- Git
- A Google **Gemini API key** for live chat and the default embeddings

**Optional**

- Node.js 22 + npm - React frontend
- Docker + Docker Compose - PostgreSQL/pgvector or container runs
- PostgreSQL 17 + pgvector - pgvector storage and retrieval
- Ollama - local embeddings

The project is developed on macOS and Linux. On Windows, activate the virtual
environment with `.venv\Scripts\activate`.

---

## Installation and setup

The [Quick Start](#quick-start) is the complete required setup. This is what each
command does:

| Step | What it does |
| --- | --- |
| Clone the repository | Downloads the project. |
| Create and activate a virtual environment | Creates an isolated Python environment. |
| Install the backend dependencies | Installs everything needed to run the app. |
| Create `.env` and set `GEMINI_API_KEY` | Configures your local API key. |
| Initialize the demo database | Creates the SQLite database and sample VPN users. |
| Start the server | Serves the API and the built-in web UI on port 8000. |

The committed `faiss_index/` is ready to use, so you do not need to generate embeddings
to start. The demo database is additive, so existing tickets and VPN users are preserved
when you run `init_db.py` again.

### Optional setup

Everything in this section is optional. The application runs without it.

#### OPTIONAL: React frontend

The built-in UI is served at <http://127.0.0.1:8000>. The React client adds Agent
Configuration, the Agent Inspector, RAG Studio, and the AI Engineering Playground.

```bash
cd frontend
npm install
npm run dev                        # http://127.0.0.1:5173
```

The Vite dev server proxies `/api`, `/health`, and `/static` to port 8000, so keep the
backend running.

#### OPTIONAL: PostgreSQL + pgvector

Only needed for the pgvector retrieval path or persistent RAG Studio vectors.

```bash
docker compose up -d postgres
# Set POSTGRES_PASSWORD and DATABASE_URL in .env (see .env.example).
```

The vector-table migrations run automatically the first time a vector feature uses the
database.

#### OPTIONAL: Docker

To run the whole stack in containers, see [Deployment](#deployment).

#### OPTIONAL: Tests and development tools

```bash
pip install -r requirements-dev.txt   # pytest, ruff, httpx
```

See [Running tests](#running-tests) for the test commands.

#### OPTIONAL: Advanced configuration

Every environment variable, with comments, is documented in `.env.example`. The most
common settings are summarized in [Configuration reference](#configuration-reference).

---

## Using the application

### Interacting with the agent

Open <http://127.0.0.1:8000> (vanilla UI) or <http://127.0.0.1:5173> (React client).
Messages stream over SSE, showing planning, tool calls, evaluation, correction, and the
final answer with citations.

Example prompts and expected behaviour:

| Prompt | Expected |
| --- | --- |
| `Hi` | Direct greeting; no knowledge retrieval is forced. |
| `How do I install the VPN on Windows?` | Knowledge-base search, cited steps. |
| `My VPN disconnects often. My name is Bob Smith.` | Troubleshooting; asks for missing ticket details when a ticket is needed. |
| `What is the capital of France?` with the General Assistant profile | Direct answer without VPN routing. |

### RAG retrieval

The agent retrieves only when the request needs knowledge and the profile enables it.
The KB tool returns authorized chunks with citations; tenant/ACL filtering happens before
content reaches the model.

### Tools

Available tools: knowledge retrieval, ticket creation, VPN account check, VPN account
provisioning, and ticket updates. Consent and prerequisites are enforced in code (see
[Tools, consent, and approvals](#tools-consent-and-approvals)).

### Conversation history

The web runtime stores sessions durably, so history survives refreshes and restarts.
The sidebar lists your conversations. The CLI carries state between turns in one
process and does not persist after exit.

### Human approval

When the graph pauses on a sensitive tool, the UI shows an approval card (vanilla UI) or
an `approval_required` event. An administrator can approve or reject it; the graph then
resumes from the checkpoint.

### Self-correction demo

```bash
SUPPORT_DEMO_SELF_CORRECTION=true python web_app.py
# or
python tech_support_agent.py --demo-self-correction
```

The first executor attempt deliberately uses the unsupported-claim prompt, the judge
rejects it, and the retry uses the production prompt.

### Agent Inspector and RAG Studio

- **Inspector** (chat header): traces, prompts, retrieval, workflow, memory, cost, the
  knowledge base, and the new **Agent** configuration tab.
- **Agent** (chat header): opens the configuration tab directly.
- **RAG Studio** (sidebar): a separate learning environment for general RAG
  experimentation. Its documents and vectors never appear in the Agent Inspector.
- **AI Engineering Playground** (Studio sidebar): the default Studio module is an
  **AI Engineering Dashboard** followed by six core labs and ten studio tools,
  completely independent from the chat agent. See
  [AI Engineering Playground (NEXUS Studio)](#ai-engineering-playground-nexus-studio).

---

## AI Engineering Playground (NEXUS Studio)

NEXUS Studio is a standalone, domain-agnostic AI engineering learning,
experimentation, and benchmarking platform. It is separate from NEXUS Chat and
works without the chat runtime, VPN agent, corpus, or provider credentials:
every module runs offline with labelled deterministic behaviour and an optional
clearly labelled synthetic sample when you select no documents.

### What it provides

- **17 navigation entries**: AI Engineering Dashboard plus six core labs
  (**LLM Internals & Inference**, **RAG Engineering**, **Agent Engineering**,
  **LLM Evaluation & Optimization**, **Memory & Knowledge Systems**,
  **AI Infrastructure & Performance**) and ten studio tools (**RAG Studio**,
  **Agent Workflow**, **Tools Explorer**, **LLM Explorer**, **Memory & State**,
  **Security & Guardrails**, **Evaluation Lab**, **Execution Tracing**,
  **Infrastructure**, **Cost & Performance**). The original **RAG Studio**
  remains on `/api/studio/rag`; Playground RAG Engineering and the Playground
  document pipeline use `/api/playground/*` independently.
- **Shared eight-step workflow** for every module:
  **Learn → Configure → Execute → Visualize → Compare → Evaluate → Debug → Save**.
- **User-controlled inputs and documents:** upload PDF, DOCX, TXT, MD, or HTML
  documents through the independent Studio document pipeline (upload →
  validate → extract → clean → chunk → metadata → embed → index → status),
  create datasets from questions/expected answers, reprocess/query/delete
  documents, and select documents/datasets per experiment.
- **Unified dashboard** with caller-scoped totals, experiments, runs, activity,
  performance, learning progress, and benchmark cards. It aggregates metadata
  only and is not a runtime dependency for any module.
- **Caller-scoped persistence:** documents, chunks, datasets, experiments, run
  lineage, and progress are stored in SQLite keyed by the authenticated access
  fingerprint. Study runs snapshot document checksums/versions and dataset
  versions for reproducibility.
- **Explicit evidence labels** on every result: `actual`, `estimated`, or
  `simulated`. Synthetic inputs and offline hash embeddings are always labelled.

| Area | Runs locally | What is not claimed |
| --- | --- | --- |
| LLM Internals & Inference | Real `tiktoken` tokenization, token/context counts, deterministic or optional provider generation | Sampling is a toy n-gram simulator (`simulated`); KV-cache and FLOP figures are formula estimates (`estimated`) |
| RAG Engineering | User-document chunking comparison (`recursive`/`fixed`/`heading`), BM25/dense-hash/hybrid/reranked retrieval, dataset evaluation, chunk scores | Dense/hybrid vectors are `FakeEmbeddingProvider` offline hash embeddings, not neural semantic quality |
| Agent Engineering | Compiled LangGraph topologies (plan-execute, ReAct, reflection, multi-agent), tools, optional user-document knowledge, guardrails, critique/revise | Planning/drafting are deterministic local rules unless a configured live provider is enabled |
| LLM Evaluation & Optimization | Your test cases/saved dataset, deterministic answer strategies, release gate, failure analysis, retrieval comparison | Answer strategies are deterministic teaching transforms, not live generations |
| Memory & Knowledge Systems | Access-scoped `MemoryStore`, buffer/summary/lexical/vector/graph recall, token-budgeted context, optional separate user-document knowledge, isolation probe | Vector ranking uses offline hash embeddings; summary/graph extraction are rule-based approximations |
| AI Infrastructure & Performance | Local CPU retrieval concurrency, chunking throughput over your documents/sample, embedding/response cache timings, environment probe | No GPU/vLLM serving measurement or capacity claim |
| Ten studio tools | RAG upload/chunk/retrieve, workflow routing, tool catalog execution, LLM prompt explorer, persistent memory state, guardrail inspection, dataset evaluation, trace replay, runtime/storage probe, cost/latency analytics | All deterministic local execution; estimates and synthetic examples are labelled |

### Explore it

1. Start the backend (`python web_app.py`) and React frontend (`cd frontend && npm run dev`).
2. Open <http://127.0.0.1:5173>, switch to **Studio**, and open the default
   **AI Engineering Dashboard**.
3. Upload your own documents in RAG Studio or any document-capable module (or
   immediately run with the clearly labelled synthetic sample).
4. Create datasets from your own questions and expected answers, then run
   experiments and compare results across runs or saved configurations.

### Playground API

All routes are under `/api/playground`, require the authenticated access context
and rate limit, and are caller-scoped:

```text
GET    /api/playground/modules                      All 17 navigation entries
GET    /api/playground/dashboard                    Dashboard, progress, benchmarks
GET    /api/playground/labs                         Executable module catalog and config schemas
GET    /api/playground/labs/{lab_id}                Module metadata, recent runs, saved experiments
POST   /api/playground/labs/{lab_id}/execute        Execute a module ({config, experiment_id, name, async})
GET    /api/playground/documents                    List your uploaded documents
POST   /api/playground/documents                    Upload one document (filename, content|content_base64)
POST   /api/playground/documents/batch              Upload up to 20 documents
GET    /api/playground/documents/{id}               Document detail with pipeline and chunks
DELETE /api/playground/documents/{id}               Delete a document
POST   /api/playground/documents/{id}/reprocess     Re-chunk/re-embed stored text
POST   /api/playground/documents/{id}/query         Retrieve from one document
GET    /api/playground/datasets                     List your datasets
POST   /api/playground/datasets                     Create a dataset (items + optional document_ids)
GET    /api/playground/datasets/{id}                Dataset detail
POST   /api/playground/datasets/{id}/documents      Attach owned documents to a dataset
DELETE /api/playground/datasets/{id}                Delete a dataset
GET    /api/playground/experiments                  List experiments (lab_id, tag, limit)
POST   /api/playground/experiments                  Create experiment
GET    /api/playground/experiments/{id}             Read experiment
PATCH  /api/playground/experiments/{id}             Update experiment
DELETE /api/playground/experiments/{id}             Delete experiment
POST   /api/playground/experiments/{id}/duplicate   Duplicate experiment
POST   /api/playground/experiments/{id}/execute     Execute saved experiment
GET    /api/playground/runs                         List runs (lab_id, status, experiment_id, limit)
GET    /api/playground/runs/{id}                    Read run (includes result and lineage)
POST   /api/playground/runs/{id}/cancel             Cancel active run
POST   /api/playground/compare                      Compare 2-4 runs or experiments
GET    /api/playground/progress                     Per-lab and overall learning progress
POST   /api/playground/progress                     Record step completions
```

### Local baseline benchmark

`reports/playground/playground_local_baseline.json` is produced from a real
default-config run of all 16 executable modules through the independent
document pipeline with no chat runtime, VPN agent, or live provider:

```bash
.venv/bin/python scripts/generate_playground_baseline.py
```

It is labelled `offline-local-cpu`, `live_evidence: false`, and
`not_quality_evidence: true`, and appears as the fourth dashboard benchmark card
with per-module primary metric, evidence label, evaluation, duration, and
environment details.

Full architecture, module table, document pipeline, API details, and limitation
notes: [`docs/AI_ENGINEERING_PLAYGROUND.md`](docs/AI_ENGINEERING_PLAYGROUND.md).
Artifact regeneration notes: [`reports/playground/README.md`](reports/playground/README.md).

---

## Agent configuration and knowledge base

### Configuring the agent

Open **Agent** in the chat header or **Agent** in the Inspector. Administrators (the
`admin` ACL tag) can:

- pick a template (VPN Support, HR Assistant, Technical Support, General Assistant,
  Custom) and customize it,
- edit the system instructions with a character/token counter, copy, reset, save, and
  cancel,
- set tone, response length/format, domain restrictions, and knowledge fallback,
- toggle knowledge retrieval, tools, clarifying questions, and citations,
- select knowledge sources and enabled tools,
- set the provider/model, temperature, and maximum output tokens,
- view the assembled prompt templates and restore any previous version.

Platform security instructions (authorization, tool guards, prompt-injection defences)
are enforced by the backend and cannot be overridden by a profile.

### Agent knowledge base

Upload documents through the AI Agent Chat (the book icon in the composer) or the
Inspector's Knowledge Base tab. Accepted types: Markdown, HTML, plain text, and PDF
(2 MB limit). Documents are parsed, chunked, and made searchable by the agent on the next
turn. They are caller-scoped and stored in a durable snapshot under `agent_kb/`
(configurable with `NEXUS_AGENT_KB_DIR`).

RAG Studio uploads are deliberately **not** visible here, and agent documents are not
visible in RAG Studio.

### Configuration versions

Every save creates an immutable version in `agent_config.db`
(`NEXUS_AGENT_CONFIG_DB`). The active version applies to subsequent requests; an
in-flight request keeps the graph it started with. Execution traces record
`agent_config_version`, `agent_profile_id`, `agent_name`, and `agent_model`.

API:

```text
GET  /api/agent/config            active profile, catalog, presets, can_edit
GET  /api/agent/config/history    version history
GET  /api/agent/config/preview    assembled prompt templates
GET  /api/agent/config/{version}  one version
POST /api/agent/config           save a new version (admin)
POST /api/agent/config/rollback  restore a version as a new active version (admin)
```

---

## Configuration reference

Configuration lives in `.env` (copy `.env.example`). Never commit `.env`.

For the basic demo, only one value is required:

```dotenv
GEMINI_API_KEY=your-gemini-api-key
```

Common optional settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Chat model |
| `GEMINI_THINKING_LEVEL` | `minimal` | Set empty if the model rejects it |
| `SUPPORT_DB_PATH` | `support_demo.db` | Demo SQLite database |
| `WEB_HOST` / `WEB_PORT` | `127.0.0.1` / `8000` | Web server bind address and port |
| `RETRIEVAL_TENANT_ID` / `RETRIEVAL_PRINCIPAL_ID` / `RETRIEVAL_ACL_TAGS` | unset | Explicit identity for the CLI and local web app |
| `NEXUS_LOCAL_DEV` | automatic on loopback | Local development identity fallback (never production) |
| `NEXUS_HITL_ENABLED` | `1` | Human approval for sensitive tools |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` / `EMBEDDING_DIM` | Gemini / `gemini-embedding-2` / `1536` | Embedding configuration |
| `DATABASE_URL` | unset | Enables PostgreSQL + pgvector storage |
| `LANGCHAIN_TRACING_V2` / `LANGCHAIN_API_KEY` | off | Optional LangSmith tracing |

Every variable, including OIDC, retrieval, budget, and observability settings, is
documented with comments in [`.env.example`](.env.example).

---

## Authentication boundary

OIDC is optional in local development. Setting `NEXUS_ENV=staging` or `production`
makes it mandatory: startup rejects the loopback identity, missing OIDC settings,
non-HTTPS issuer/redirect URLs, insecure cookies, and disabled durable execution. When
`NEXUS_OIDC_ISSUER` is configured, OIDC is the **sole** identity source; the adapter
never falls back to the local resolver.

Without OIDC, a deployment should pass a trusted `access_resolver` from its upstream
authentication layer. The loopback `NEXUS_LOCAL_*` fallback is development-only:
automatic mode rejects forwarded headers, non-loopback clients, and non-loopback Host
headers. It is not enterprise authentication.

Session and chat endpoints fail closed with HTTP 401 without a valid access context and
HTTP 403 when a session is reused with a different access fingerprint. Admin routes
require the `admin` ACL tag.

---

## Persistence and durability

The web runtime enables durable execution by default (`NEXUS_DURABLE_EXECUTION=1`).

| Store | Contents | Default | Optional PostgreSQL? |
| --- | --- | --- | --- |
| `web_sessions` | Conversation state, display history, demo mode, access fingerprint | SQLite | No |
| `langgraph_checkpoints` / `langgraph_checkpoint_writes` | Graph state, pending writes, resume points | SQLite | Yes (`NEXUS_CHECKPOINT_DSN` / `DATABASE_URL`) |
| `platform_operations` | Side-effect ledger and replayed results | SQLite | Yes (`PLATFORM_DATABASE_URL`) |
| `platform_approvals` | Pending/approved/rejected approvals | SQLite | No |
| `platform_audit` | Redacted security events | SQLite | No |
| `tickets`, `vpn_user_access` | Demo business data | SQLite | No |
| `agent_config_versions` / `agent_config_active` | Agent profiles and active version | SQLite (`agent_config.db`) | No |
| `agent_kb/documents.pkl` + `agent_kb/sources/` | Agent-owned uploaded knowledge | Local snapshot | No |
| `upload_vectors` / `vector_experiments` | RAG Studio vectors | pgvector when configured | Yes |
| `faiss_index/` | Shared corpus vectors | FAISS | Optional pgvector |

Sessions use a 7-day TTL and a 200-session cap. The checkpoint maps the LangGraph
`thread_id` to the session id, so an interrupted approval can resume after a restart.
The operation ledger is separate: a `completed` operation replays its result, while
`in_progress`/`failed` operations block automatic retry and require reconciliation.

The CLI is stateless across processes and uses `carry_state()`. Session locks are
process-local, so the current single-instance deployment assumes one Uvicorn worker for
concurrent-turn safety.

---

## Tools, consent, and approvals

| Tool | Purpose | Safety rule |
| --- | --- | --- |
| `search_vpn_knowledge_base` | Authorized retrieval with citations. | Read-only; tenant/ACL-checked hits, re-checked citations. |
| `create_support_ticket` | Create a ticket. | Requires the employee's real name; placeholders are blocked. |
| `check_vpn_user` | Check status, reactivate inactive users. | Requires an existing ticket and explicit consent in a later turn. |
| `provision_vpn_user` | Create a VPN account for a missing employee. | Requires a prior "not found" check and explicit consent in a later turn. |
| `update_ticket` | Change status and append a note. | Blocked in the same turn as check/provision. |

Rules enforced in code, not only in prompts:

1. A ticket requires a real employee name supplied by the user.
2. `check_vpn_user` needs an existing ticket and affirmative consent recorded after the agent asked, in a later turn.
3. `provision_vpn_user` needs a prior missing-account check and explicit consent.
4. `update_ticket` cannot run in the same turn as a status check or provisioning.
5. Side-effect operations use turn-scoped idempotency keys; correction retries replay the completed result.
6. A decline clears the pending consent action.
7. Tool-reported IDs, statuses, and names must be repeated accurately.

HITL approvals are enabled with durable execution. The default sensitive set is
`provision_vpn_user,update_ticket`; add `create_support_ticket` with
`NEXUS_HITL_TOOLS=create_support_ticket`.

---

## API and SSE

The frozen public contract is in [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md)
(`contract_version` `1.4`, projection policy `p0-3.1`).

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Vanilla chat UI. |
| `GET /api/health` | Liveness and runtime summary. |
| `GET /api/ready` | Readiness: agent, sessions, platform, checkpoint, jobs, MCP. |
| `GET /metrics` | Prometheus metrics (optional `NEXUS_METRICS_TOKEN`). |
| `POST /api/session` | Create/restore a session; returns history, `is_admin`, pending approval. |
| `POST /api/chat` | Run one turn and stream SSE. |
| `POST /api/chat/resume` | Admin approval decision and graph resume. |
| `GET/POST/DELETE /api/knowledge/documents[...]` | Agent-owned knowledge base (separate from RAG Studio). |
| `GET/POST /api/agent/config[...]` | Agent profile, versions, preview, rollback. |
| `GET /api/auth/config`, `/api/auth/me`, `/auth/login`, `/auth/callback`, `/auth/logout` | Authentication. |
| `/api/platform/*` | Providers, jobs, approvals, audit, memory, MCP (see the contract). |
| `/api/studio/*` | RAG Studio, Agent Inspector traces, and performance endpoints. |
| `/api/playground/*` | NEXUS Studio dashboard, 16 executable modules, documents, datasets, experiments, runs, comparison, lineage, progress, and benchmarks (see [AI Engineering Playground (NEXUS Studio)](#ai-engineering-playground-nexus-studio)). |

SSE events: `assistant_start`, `status`, `plan`, `tool`, `evaluation`, `correction`,
`approval_required`, `final`, `error`. Frames carry `contract_version`, `request_id`,
`turn_id`, and where applicable `timeline`, `activity`, and `current_status`. The stream
is node/tool granular, not token-level.

Errors before the stream: empty message → 422; guardrail block → 400; missing access →
401; non-admin resume or session mismatch → 403. Busy sessions and agent exceptions are
represented inside the stream.

---

## Project structure

```text
langgraph-demo/
├── support_agent/
│   ├── graph.py              Planner/executor/tools/evaluator/correction/finalize graph
│   ├── state.py              LangGraph state + carry_state()
│   ├── prompts.py            Versioned prompts, profile prompt assembly
│   ├── tools.py              SQLite tools and KB tool helpers
│   ├── tool_contract.py      Tool policy, validation, execution records
│   ├── agent_config.py       Agent profiles, validation, versioned SQLite store
│   ├── agent_kb.py           Agent-owned document scope (separate from RAG Studio)
│   ├── public_payloads.py    Contract allowlists and projection
│   ├── observability.py      Turn logs and usage totals
│   ├── tracing.py            LangSmith/run configuration helpers
│   ├── web.py                FastAPI/SSE adapter, sessions, auth, routes
│   ├── rag/                  Ingestion, chunking, embeddings, FAISS/pgvector, ACLs,
│   │                         retrievers, agent KB retriever, citations
│   ├── platform/             Approvals, audit, checkpoints, jobs, memory, metrics,
│   │                         OIDC, providers, sessions, idempotency
│   ├── studio/               RAG Studio lab, Agent Inspector, traces, chunk views
│   └── playground/           NEXUS Studio: docs pipeline, 6 labs, 10 tools, service, store, routes
├── web/                      Dependency-free HTML/CSS/JS client
├── frontend/                 React 19 + TypeScript + Vite client
│   └── src/
│       ├── components/       Chat, inspector, studio, shared UI
│       ├── api/              Typed API clients
│       ├── hooks/            Chat and app hooks
│       └── lib/              Pure helpers (formatting, stage state, views)
├── corpus/                   Manifest and source documents
├── faiss_index/              Committed shared-corpus FAISS index
├── migrations/               PostgreSQL/pgvector SQL migrations
├── experiments/              Evaluation, retrieval, performance, M13 experiments
├── reports/                  Committed offline evidence (rag/, playground/)
├── scripts/                  Security scan, checklist helpers, Playground baseline generator
├── deploy/                   Observability deployment assets
├── tests/                    Deterministic tests + opt-in live integration tests
├── docs/                     Reference documentation and learning guide
├── web_app.py                Browser chat entry point and runtime composition
├── tech_support_agent.py     Agent composition, CLI, build_web_agent()
├── main.py                   Convenience CLI entry point
├── build_knowledge_base.py   FAISS index builder
├── ingest_corpus.py          Corpus ingestion into PostgreSQL/pgvector
├── init_db.py                Demo SQLite database initialization
├── migrate_faiss_index.py    Legacy FAISS metadata migration
├── compose.yaml              Local PostgreSQL + API + web stack
├── Dockerfile / frontend/Dockerfile
├── requirements.txt / requirements-dev.txt / pyproject.toml
└── README.md
```

---

## Running tests

### Backend (unit + integration, offline)

```bash
source .venv/bin/activate
pytest -q
# or explicitly:
.venv/bin/python -m pytest -o addopts="" -q
```

Current baseline in this repository (`-o addopts=""` avoids double-quiet mode):

```text
697 passed, 12 skipped
```

The 12 skips are environment-gated (live providers, real PostgreSQL). They are not
failures.

### PostgreSQL / pgvector tests

```bash
# once, with the compose database running:
docker compose exec postgres createdb -U nexus nexus_test

TEST_DATABASE_URL="postgresql://nexus:<password>@127.0.0.1:5432/nexus_test" \
  pytest -o addopts='' -q tests/test_rag_pgvector.py tests/test_durable_execution.py
```

### Live Gemini / FAISS checks (make real calls)

```bash
RUN_LIVE_TESTS=1 pytest -q tests/test_live_integrations.py
```

### Frontend

```bash
cd frontend
npm test          # vitest run
npm run lint      # oxlint
npm run build     # tsc -b && vite build
```

CI (`.github/workflows/ci.yml`) runs ruff, a secret scan, the backend suite, the
evaluation gate, the performance smoke test, framework parity, the M13 gate, and the
frontend lint/test/build plus container build smoke.

---

## Troubleshooting

Common setup and startup problems:

| Symptom | Fix |
| --- | --- |
| `GEMINI_API_KEY` missing or provider auth error | Set a valid `GEMINI_API_KEY` in `.env` and restart the server. |
| Model rejects `thinking_level` | Set `GEMINI_THINKING_LEVEL=` (empty) or use a compatible model. |
| `401 Authentication required` | Set `RETRIEVAL_TENANT_ID`, `RETRIEVAL_PRINCIPAL_ID`, and `RETRIEVAL_ACL_TAGS`, or use loopback with the local development identity. Never use the fallback in production. |
| `403` on a Studio or admin action | The identity needs the `admin` ACL tag. |
| `Address already in use` on port 8000 | Stop the other server or run `WEB_PORT=8001 python web_app.py` (then update the Vite proxy if you use the React UI). |
| Frontend gets 404 on `/api` | Start the backend on port 8000; Vite proxies to it. |
| FAISS `libomp.dylib` error on macOS | Install the OpenMP runtime: `brew install libomp`. |
| `Knowledge base index is stale` warning | Run `python build_knowledge_base.py`, or set `NEXUS_AUTO_REFRESH_KB=1` (makes real embedding calls). |

For database, deployment, and other operational issues, see
[`docs/SETUP_AND_OPERATIONS.md`](docs/SETUP_AND_OPERATIONS.md).

---

## Developer extension guide

### Add a new agent tool

1. Implement a `BaseTool` (see `support_agent/tools.py`).
2. Append it to `DEFAULT_SUPPORT_TOOLS` so the default runtime registers it.
3. Add guards in `_guard_tool_call` (`support_agent/graph.py`) if the tool has side effects.
4. Add it to `TOOL_CATALOG` in `support_agent/agent_config.py` so profiles can toggle it.
5. Write tests with a scripted LLM (see `tests/conftest.py`).

### Add or modify a graph node

1. Add fields to `AgentState` (`support_agent/state.py`) with reducers if needed.
2. Define the node inside `build_agent()` in `support_agent/graph.py`.
3. Register it with `builder.add_node(...)` and wire edges.
4. Add routing tests for the new paths.

### Change conditional routing

Edit the wiring near the bottom of `build_agent()` and the public routing functions
(`route_after_executor`, `route_after_evaluation`, `route_after_correction`). They are
covered by tests in `tests/test_routing.py`.

### Update the RAG knowledge base

1. Add the document under `corpus/` and register it in `corpus/manifest.yaml`.
2. Rebuild: `python build_knowledge_base.py`.
3. Verify: `python build_knowledge_base.py --check`.
4. For pgvector: `python ingest_corpus.py --dry-run` then `python ingest_corpus.py`.

### Modify embedding configuration

Change `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DIM`, or `EMBEDDING_ADAPTER`
in `.env`. Rebuild the FAISS index (and use a matching pgvector dimension). Tests use the
deterministic `fake-hash-v1` provider.

### Add workflow capabilities

- Agent behaviour: extend `AgentProfile` + `coerce_profile` in `agent_config.py`, then
  update the prompt assembly in `prompts.py`.
- Platform capabilities: add modules under `support_agent/platform/` and expose them
  through `web.py` with access checks.

### Add tests

- Backend: `tests/test_*.py`, using `temp_db` and scripted LLMs from
  `tests/conftest.py`.
- Frontend: `frontend/src/**/*.test.ts` (Vitest; SSR and pure-logic tests).

---

## Observability

Tracing is disabled by default.

```dotenv
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=your-langsmith-api-key
LANGCHAIN_PROJECT=nexus-vpn-support
```

NEXUS also exposes Prometheus metrics at `/metrics`, structured turn logs
(`support_agent/observability.py`), optional OpenTelemetry over OTLP/HTTP, and
health/readiness endpoints. Logs avoid prompts, raw tool output, and secrets.

---

## Deployment

### Local

```bash
# Development reload (the normal start command is in Quick Start)
uvicorn web_app:app --reload
```

### Containers

```bash
docker build -t nexus-api .
docker build -t nexus-web ./frontend
POSTGRES_PASSWORD=local-only docker compose up --build
```

Compose publishes the API on `127.0.0.1:8000`, the web UI on `127.0.0.1:8080`, and
PostgreSQL on `127.0.0.1:5432`.

### Cloud Run

The runbook in [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) has **not been executed**. No
production deployment, DNS change, cloud resource, or IAM change was created by this
project.

---

## Known limitations

- Live model quality depends on your credentials; the offline suite is the reproducible
  evidence baseline.
- The retrieval gold set is provisional and the answer fixture set is small; offline
  metrics are not production quality certification.
- `semantic`/`semantic_embedding` chunking uses the configured embedding provider;
  calls with no configured provider use a labeled deterministic offline probe
  (`semantic_fallback_used=true` in chunk metadata) rather than a quality model.
- The neural cross-encoder reranker requires the optional `sentence-transformers`
  dependency (`pip install '.[rerank]'`); without it (or if scoring fails), the
  explicit lexical fallback is used and reported in rerank metadata.
- Advanced/iterative RAG, OKF, BM25/hybrid, reranking, GraphRAG-style expansion, and
  CAG-style cache are implemented/tested but not enabled by default.
- Web session locks, the rate limiter, and some platform stores are process-local;
  multi-worker concurrency on one session is not coordinated.
- Agent configuration is deployment-global and admin-controlled (not per-user or
  per-tenant profiles).
- Only the Google Gemini chat provider is implemented for the main chat path; the
  platform registry has additional adapters.
- The prompt editor is a plain textarea (no syntax highlighting); the frontend test
  environment is SSR/pure-logic (no DOM interaction tests).
- The loopback local identity is development-only and not enterprise authentication;
  OIDC has not been exercised against a live IdP here.
- The React client does not yet have full in-chat approval parity with the vanilla UI,
  token-level streaming, or automatic stream resume.
- Guardrails are deterministic regex checks, not a complete prompt-injection defence.
- LangSmith tracing sends conversation data when enabled; configure retention.
- Cloud Run is not deployed; GPU/vLLM serving is configuration-only.
- The AI Engineering Playground runs offline deterministic fallbacks by default:
  dense retrieval/memory uses fake-hash embeddings, LLM sampling is a toy simulator,
  KV-cache/FLOP figures are formula estimates, GPU/vLLM capacity is not measured, and
  optional Gemini drafting requires credentials plus `ALLOW_LIVE_PROVIDER_CALLS=1`.
- `langchain-community` is being sunset; the FAISS import emits a deprecation warning.

---

## Documentation map

Reference material in [`docs/`](docs/):

- [Project Overview](docs/PROJECT_OVERVIEW.md) · [Architecture](docs/ARCHITECTURE.md) ·
  [Codebase Structure](docs/CODEBASE_STRUCTURE.md)
- [API and SSE Contract](docs/API_CONTRACT.md) · [Execution Flow](docs/EXECUTION_FLOW.md) ·
  [State and Data Flow](docs/STATE_AND_DATA_FLOW.md)
- [Business Logic](docs/BUSINESS_LOGIC.md) · [Prompts and Evaluation](docs/PROMPTS_AND_EVALUATION.md)
- [Security, Privacy, and Governance](docs/SECURITY_GOVERNANCE.md) ·
  [Platform Modules](docs/PLATFORM_MODULES.md)
- [AI Agent Studio and Inspector](docs/AI_AGENT_STUDIO.md) ·
  [AI Engineering Playground](docs/AI_ENGINEERING_PLAYGROUND.md) ·
  [Playground baseline reports](reports/playground/README.md) ·
  [Components and Integrations](docs/COMPONENTS_AND_INTEGRATIONS.md)
- [Evaluation and Performance](docs/EVALUATION_AND_PERFORMANCE.md) ·
  [Testing and Regression](docs/TESTING_AND_REGRESSION.md)
- [Setup and Operations](docs/SETUP_AND_OPERATIONS.md) · [Deployment](docs/DEPLOYMENT.md)
- [M4 RAG Design](docs/M4_RAG_DESIGN.md) · [M13 Integration Benchmark](docs/M13_INTEGRATION_BENCHMARK.md) ·
  [RAG Performance Benchmark](docs/RAG_PERFORMANCE_BENCHMARK.md)
- [Engineering Review](docs/ENGINEERING_REVIEW.md) · [Learning Guide](docs/learning/README.md)

### Learning guide

Six chapters in [`docs/learning/`](docs/learning/README.md): architecture and backend,
LLM engineering and agents, RAG and retrieval, security and persistence, frontend/API/SSE,
and evaluation/observability/DevOps.

---

## Security hygiene

- `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `.idea/`, and `*.db` are ignored.
- `agent_kb/` and `agent_config.db` are generated local state and ignored.
- `.env.example` is the safe template.
- `faiss_index/` and `vpn_user_guide.pdf` are intentionally tracked assets.
- `support_demo.db` is generated by `init_db.py`.
- CI runs a repository secret scan.

**Security action required by the repository owner:** an `.env` file containing
non-empty API-key assignments was previously committed. Removing it from the working
tree does not remove it from Git history. Revoke and rotate the exposed Gemini/OpenAI
(and any other) keys in the provider consoles. History rewriting has **not** been
performed and requires explicit approval.
