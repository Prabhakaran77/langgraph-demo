# NEXUS Studio — AI Engineering Playground Platform

NEXUS Studio is a standalone, domain-agnostic AI engineering learning,
experimentation, and benchmarking platform. It is a separate product from the
NEXUS Chat support agent: Studio never imports chat agent code, never reads
the chat corpus or manifests, and never falls back to chat documents.

- **Backend package:** `support_agent/playground/`
- **Core labs:** `support_agent/playground/labs/`
- **Ten studio tools:** `support_agent/playground/tools/`
- **Independent document pipeline:** `support_agent/playground/documents.py`
- **Access-scoped document/dataset persistence:** `support_agent/playground/document_store.py`
- **Frontend:** `frontend/src/components/studio/` and `frontend/src/api/playground.ts`
- **Committed offline baseline:** `reports/playground/playground_local_baseline.json`
- **Tests:** `tests/test_playground.py`, `tests/test_studio_independence.py`,
  `frontend/src/api/playground.test.ts`,
  `frontend/src/components/studio/StudioPlatform.test.ts`

## Product separation

| Product | Responsibility | Code |
| --- | --- | --- |
| NEXUS Chat | Domain-specific VPN support assistant: VPN prompts, knowledge base, retrieval, tools, memory, support workflows | `support_agent/` chat modules, `tech_support_agent.py` |
| NEXUS Studio | Domain-agnostic AI engineering playground: LLM internals, RAG, agents, evaluation, memory, security, tracing, infrastructure, cost | `support_agent/playground/`, `frontend/src/components/studio/` |

NEXUS Studio works with no chat runtime, no platform object, and no provider
credentials. When `PlaygroundService(runtime=None, platform=None)` is created,
all sixteen executable modules run with labelled local behaviour. The optional
platform provider is used only for explicitly requested live model calls.

RAG Studio remains on its original `/api/studio/rag` backend and
`RagStudioView` frontend. Every other NEXUS Studio Playground module is served
by `/api/playground/*`, and the Playground document pipeline never shares
RAG Studio's storage or session. Other legacy `/api/studio/*` inspector
endpoints remain for NEXUS Chat and existing regression tests.

## Architecture

```mermaid
flowchart LR
    UI["React NEXUS Studio: 17 navigation entries"] --> CLIENT["frontend/src/api/playground.ts"]
    CLIENT --> ROUTES["FastAPI router: /api/playground"]
    ROUTES --> SERVICE["PlaygroundService"]
    SERVICE --> DOCS["DocumentService + DocumentStore"]
    DOCS --> PIPE["documents.py pipeline: validate, extract, clean, chunk, metadata, embed, index"]
    SERVICE --> LABS["6 core labs"]
    SERVICE --> TOOLS["10 studio tools"]
    SERVICE --> STORE["PlaygroundStore: experiments, runs, lineage, progress"]
    SERVICE --> JOBS["optional platform.jobs: playground.execute"]
    STORE --> SQLITE["SQLite (caller-scoped by access fingerprint)"]
    DOCS --> SQLITE
```

Every module exports the same contract: `LAB_ID`, `LAB_META`, `LAB_DEFAULTS`,
`normalize_config(config)`, and `run(config, *, access, platform=None,
project_root=None, documents=None)`. Modules share generic helpers and the
independent document platform only; no module reads another module's runtime
state or requires another module to execute first.

## The 17 navigation entries

| # | Navigation label | Module id | Backend | Status |
| --- | --- | --- | --- | --- |
| 1 | AI Engineering Dashboard | `dashboard` | `playground/service.py`, `DashboardView.tsx` | Implemented (aggregates caller's metadata from every module) |
| 2 | LLM Internals & Inference | `llm-internals` | `labs/llm_internals.py` | Implemented |
| 3 | Reranking — Reranking Demo | `rag-engineering` | `labs/rag_engineering.py` + `RagEngineeringRerankDemo.tsx` | Focused two-step reranking demo active; full eight-step workspace retained as `RagEngineeringFullLabView` |
| 4 | Agent Engineering | `agent-engineering` | `labs/agent_engineering.py` | Implemented |
| 5 | LLM Evaluation & Optimization | `evaluation-optimization` | `labs/evaluation_optimization.py` | Implemented |
| 6 | Memory & Knowledge Systems | `memory-knowledge` | `labs/memory_knowledge.py` | Implemented |
| 7 | AI Infrastructure & Performance | `infrastructure-performance` | `labs/infrastructure_performance.py` | Implemented |
| 8 | RAG Studio | `rag` | Original `RagStudioView` + `support_agent/studio/rag_lab.py` (`/api/studio/rag`) | Restored / independent |
| 9 | Agent Workflow | `workflow` | `tools/workflow.py` | Implemented |
| 10 | Tools Explorer | `tools` | `tools/tool_explorer.py` | Implemented |
| 11 | LLM Explorer | `llm` | `tools/llm.py` | Implemented |
| 12 | Memory & State | `memory` | `tools/memory.py` | Implemented |
| 13 | Security & Guardrails | `security` | `tools/security.py` | Implemented |
| 14 | Evaluation Lab | `evaluation` | `tools/evaluation.py` | Implemented |
| 15 | Execution Tracing | `tracing` | `tools/tracing.py` | Implemented |
| 16 | Infrastructure | `infrastructure` | `tools/infrastructure.py` | Implemented |
| 17 | Cost & Performance | `analytics` | `tools/analytics.py` | Implemented |

Every executable module has its own input schema, execution lifecycle, result
payload, evidence labels, error handling, and per-caller experiment/run history.
The dashboard aggregates metadata but is not a runtime dependency of any module.

## Independent document pipeline

`documents.py` implements the full generic pipeline:

1. **Upload** — JSON `{filename, content}` or `{filename, content_base64}`.
2. **File validation** — supported extensions, non-empty content, 4 MB limit,
   sanitized filename, valid base64.
3. **Text extraction** — PDF (`pypdf`), DOCX (`zipfile` + WordprocessingML XML,
   including tables), TXT, MD, HTML (`beautifulsoup4`).
4. **Text cleaning** — Unicode NFKC normalization, control-character removal,
   line-ending normalization, whitespace compaction.
5. **Chunking** — `recursive` (paragraph/sentence packing), `fixed` (sliding
   windows), `heading` (section blocks), with configurable size/overlap and
   per-chunk metadata.
6. **Metadata extraction** — title, sections/headings, page count, character/
   word counts, checksum, size, source type, chunk config.
7. **Embedding** — deterministic offline `FakeEmbeddingProvider` hash vectors
   (`fake-hash-v1`, 256 dimensions). Labelled as offline deterministic hash
   embeddings, not neural semantic embeddings.
8. **Indexing** — chunks are stored per document and available to BM25, dense,
   hybrid, and reranked local retrieval.
9. **Status and errors** — each document stores `status` (`indexed`,
   `chunked`, `failed`) and sanitized `error`; `pipeline` records each stage,
   status, duration, and detail. Failed processing is visible in document
   listings without exposing secrets.

Supported extensions: `.pdf`, `.docx`, `.txt`, `.md`, `.markdown`, `.html`,
`.htm`.

Document upload is optional. Modules that do not need documents run immediately.
Modules that can use documents use the clearly labelled built-in synthetic
sample (`Nimbus Notes Product Handbook` and `Remote Work Policy`) only when the
user selects nothing. Explicitly selected document/dataset ids are validated
against the caller's access fingerprint and never fall back.

### Datasets

A dataset stores user-defined cases:
`{input, expected, context?, expected_terms?, document_id?}`. Items can be sent
as JSON, as `question | expected answer` lines, or attached to uploaded
documents. Datasets are useful for RAG evaluation, Evaluation Lab, and LLM
Evaluation & Optimization.

## Persistence and reproducibility

All Studio data is stored in SQLite and keyed by the authenticated
`RetrievalAccess.fingerprint()`:

- `playground_documents` — document metadata, extracted text, pipeline stages,
  chunk/embedding settings, status/error, version.
- `playground_document_chunks` — chunk content, section, page, token estimate,
  deterministic embedding vector, indexed flag.
- `playground_datasets`, `playground_dataset_items`,
  `playground_dataset_documents` — dataset cases and document attachments.
- `playground_experiments` — normalized configs, descriptions, tags.
- `playground_runs` — config, result envelope, primary metric, evaluation score
  and pass flag, status/error, optional job id, and `lineage` JSON capturing the
  document ids, filenames, checksums, versions, chunk counts, embedding model,
  and dataset version/item count used at execution time.
- `playground_progress` — per-module eight-step learning progress.

Every query filters by the caller's fingerprint. A caller cannot read, list,
query, reprocess, delete, or execute against another caller's documents,
datasets, experiments, or runs. The dashboard and run APIs never expose access
fingerprints or secrets.

Re-run experiments by experiment id; the saved config includes the selected
document/dataset ids, and each run snapshots lineage. Deleting an experiment
preserves run history.

## Evidence labelling

Every result uses the `playground-result-v1` envelope with evidence kinds
`actual`, `estimated`, and `simulated`:

- `actual` — executed locally / measured in-process.
- `estimated` — arithmetic or formula estimates (KV cache, FLOPs, cost,
  Little's-law ceiling).
- `simulated` — deterministic teaching models (toy n-gram sampling, deterministic
  answer transforms, synthetic samples).

Synthetic input is always labelled in the result (`input_source`, `synthetic`,
warnings, and evidence items). The UI never upgrades a label.

## Module responsibilities

### Core labs

- **LLM Internals & Inference** — tokenization/counting, prompt and context
  window experiments, toy n-gram sampling simulation, KV-cache/FLOP estimates,
  optional deterministic/live provider.
- **Reranking (active demo, formerly RAG Engineering)** — focused two-action reranking demo:
  Step 1 **Search** runs only the initial retrieval pipeline and shows
  **Initial Retrieval Results**; Step 2 **Run Reranking** sends the exact
  stored candidate set from Search to the existing reranker and shows
  **After Reranking** with rank-movement indicators. Includes optional document
  upload, sample-document fallback, Lexical/Cross-Encoder/LLM strategies, and
  the optional deterministic **Simulate Poor Initial Ranking** toggle. The
  backend still supports the full chunking/retrieval/evaluation feature set
  and the full eight-step workspace remains available as
  `RagEngineeringFullLabView`.
- **Agent Engineering** — real LangGraph `StateGraph` topologies (plan-execute,
  ReAct, reflection, multi-agent), configurable task/instructions, optional
  document knowledge, guardrails, critique/revise.
- **LLM Evaluation & Optimization** — user test cases or saved datasets,
  baseline/candidate answer strategies, release gate, per-case failures and
  suggestions, optional retrieval comparison.
- **Memory & Knowledge Systems** — ephemeral access-scoped conversation memory,
  buffer/summary/lexical/vector/graph recall, token-budgeted context assembly,
  optional separate user-document knowledge sources, live isolation probe.
- **AI Infrastructure & Performance** — local CPU retrieval concurrency,
  chunking throughput, embedding cache, response cache, environment probe. GPU/
  vLLM capacity is explicitly not measured.

### Studio tools

- **RAG Studio** (`rag`) — upload/chunk/embed/retrieve with chunk previews.
- **Agent Workflow** (`workflow`) — transparent router/sequential/review-loop
  workflow with per-node decisions, optional knowledge documents.
- **Tools Explorer** (`tools`) — catalog and execution of six deterministic local
  tools (text stats, word frequency, keyword search, JSON inspect, hash digest,
  token count).
- **LLM Explorer** (`llm`) — prompt/system instructions/context documents,
  backend selection, token and cost summary, model catalog.
- **Memory & State** (`memory`) — persistent access-scoped conversation session
  with replace/append/read-only actions and recall strategies.
- **Security & Guardrails** (`security`) — prompt-injection, unsafe-content, PII
  detection and redaction with explicit allow/block decision.
- **Evaluation Lab** (`evaluation`) — answer and retrieval quality over inline
  cases, saved datasets, or uploaded documents.
- **Execution Tracing** (`tracing`) — replay stored run traces with durations,
  statuses, evidence labels, lineage, and a labelled synthetic fallback when no
  runs exist.
- **Infrastructure** (`infrastructure`) — runtime/storage probe and measured
  local workload probe; external/GPU capacity explicitly not measured.
- **Cost & Performance** (`analytics`) — per-model latency percentiles, token
  usage, cost estimates, pricing sources, and budget failures from user rows.

## API reference

All routes are under `/api/playground`, require the authenticated access context
and rate limiter, and are caller-scoped. Errors use FastAPI's `{"detail": ...}`
shape: `401` unauthenticated, `404` unknown/foreign resource, `422` validation
error, `409` conflicting state, `503` unavailable/execution failure.

### Modules, experiments, runs

| Method and path | Purpose |
| --- | --- |
| `GET /api/playground/modules` | All 17 navigation entries (dashboard + 16 executable modules) |
| `GET /api/playground/dashboard` | Caller-scoped totals, modules, activity, performance, progress, benchmarks |
| `GET /api/playground/labs` | Executable module catalog and config schemas |
| `GET /api/playground/labs/{lab_id}` | Module metadata, recent runs, saved experiments, progress |
| `POST /api/playground/labs/{lab_id}/execute` | Execute a module with `{config, experiment_id?, name?, async?}` |
| `GET/POST /api/playground/experiments` | List/create experiments |
| `GET/PATCH/DELETE /api/playground/experiments/{id}` | Read/update/delete a saved experiment |
| `POST /api/playground/experiments/{id}/duplicate` | Duplicate experiment |
| `POST /api/playground/experiments/{id}/execute` | Execute saved experiment |
| `GET /api/playground/runs` | List runs (filters: `lab_id`, `status`, `experiment_id`, `limit`) |
| `GET /api/playground/runs/{id}` | Read run with result and lineage |
| `POST /api/playground/runs/{id}/cancel` | Cancel queued/running run |
| `POST /api/playground/compare` | Compare 2–4 runs or experiments |
| `GET/POST /api/playground/progress` | Read/record learning progress |

### Documents and datasets

| Method and path | Purpose |
| --- | --- |
| `GET /api/playground/documents` | List caller's documents with status/pipeline metadata |
| `POST /api/playground/documents` | Upload one document (`filename`, `content` or `content_base64`, optional chunk settings) |
| `POST /api/playground/documents/batch` | Upload up to 20 documents; each succeeds/fails independently |
| `GET /api/playground/documents/{id}` | Document detail; `include_chunks=true` by default |
| `DELETE /api/playground/documents/{id}` | Delete document and its chunks |
| `POST /api/playground/documents/{id}/reprocess` | Re-chunk/re-embed stored text (increments version) |
| `POST /api/playground/documents/{id}/query` | Retrieve from one document (`query`, `strategy`, `top_k`) |
| `GET /api/playground/datasets` | List caller's datasets |
| `POST /api/playground/datasets` | Create dataset with `items` and optional `document_ids` |
| `GET /api/playground/datasets/{id}` | Dataset detail with items and document ids |
| `POST /api/playground/datasets/{id}/documents` | Attach owned documents to a dataset |
| `DELETE /api/playground/datasets/{id}` | Delete dataset |

### Async execution

When `platform.jobs` is available, `async: true` creates a durable
`playground.execute` job and the UI polls `/runs/{id}`. Without a job queue the
service executes synchronously and returns an explicit `fallback_reason`.
Payloads contain only `run_id`, `lab_id`, and normalized `config`; no access
fingerprints or secrets are placed in job payloads.

## Frontend

- `StudioNav` renders all 17 entries from `STUDIO_MODULES` in
  `frontend/src/lib/studio.ts`.
- `StudioShell` maps all 17 entries to Studio pages:
  - `dashboard` → `DashboardView`
  - six core labs → `LabWorkbench` wrappers
  - ten tools → `LabWorkbench` tool wrappers (`RagStudioModuleView` through
    `CostPerformanceModuleView`)
- `LabWorkbench` provides the shared eight-step workflow for every module:
  Learn → Configure → Execute → Visualize → Compare → Evaluate → Debug → Save,
  including execution history, errors, empty states, saved experiments, and a
  document/dataset manager on any module whose schema declares document or
  dataset inputs.
- `DocumentManager` (used by Playground modules) uploads files (PDF, DOCX,
  TXT, MD, HTML), shows processing status/pipeline/chunks, deletes documents,
  and creates/deletes datasets. It calls `/api/playground/documents` and never
  uses RAG Studio's upload store or session APIs.
- `LabVisualization` keeps the six lab-specific visualizers and adds a generic
  evidence-driven visualization for the ten tools (hits/scores, workflow
  decisions, LLM responses, guardrail findings, saved memory state, evaluation
  tables, trace replay, environment probes, cost breakdowns).
- Configuration fields support `documents` multi-selection and `dataset`
  selection rendered from the caller's uploaded data.

## Running tests

```bash
# Backend (all tests, including independence and regression suites)
.venv/bin/python -m pytest -q

# Focused Studio tests
.venv/bin/python -m pytest tests/test_playground.py \
  tests/test_studio_independence.py tests/test_studio.py \
  tests/test_studio_rag.py tests/test_studio_experiments.py -q

# Frontend tests and typecheck
cd frontend && npx tsc --noEmit -p tsconfig.app.json && npm test -- --run
```

`tests/test_studio_independence.py` verifies:

- no VPN references/imports/fixtures in `support_agent/playground`;
- all 16 executable modules run with no runtime/platform and produce no VPN data;
- all 17 navigation entries exist in frontend module definitions and every
  module is independently mounted;
- one module failure does not stop another;
- all five document formats upload, extract, clean, chunk, embed, index, query,
  reprocess, and delete;
- document/dataset ownership isolation across principals and tenants;
- HR policy and product documentation datasets produce domain-independent
  results with no data leakage;
- persistence and lineage survive a service restart.

## Baseline artifact

`reports/playground/playground_local_baseline.json` is generated by
`scripts/generate_playground_baseline.py`:

```bash
.venv/bin/python scripts/generate_playground_baseline.py
```

It runs all 16 executable modules offline against an ephemeral Studio database
with default configurations, using the independent document pipeline and
labelled synthetic sample inputs. It is marked `offline-local-cpu`,
`live_evidence: false`, and `not_quality_evidence: true`. See
[`reports/playground/README.md`](../reports/playground/README.md).

## Limits and honest caveats

- Embeddings in the offline document pipeline are deterministic hash vectors
  (`FakeEmbeddingProvider`), not neural semantic embeddings.
- LLM sampling visualization is a toy n-gram simulator; KV-cache/FLOP and cost
  figures are estimates labelled as such.
- DOCX extraction reads WordprocessingML paragraphs/tables from the zip
  container; scanned/image-only PDFs require OCR, which is not bundled and
  therefore yields an explicit "no readable text" validation error.
- Deterministic rules (agent planning/drafting, summary memory, answer strategy
  transforms, routing) are labelled simulated; live provider calls are optional
  and only used when configured.
- RAG Studio keeps its original `RagStudioView` and `/api/studio/rag` backend.
  Playground modules use `/api/playground/*` only. Both storages and session
  lifecycles are independent, and regression tests verify clearing one does not
  clear the other. Other legacy `/api/studio/*` inspector endpoints remain for
  NEXUS Chat and existing regression tests.
