# AI Engineering Playground

The AI Engineering Playground is an additive, production-shaped learning and
experimentation environment inside the NEXUS React client. It provides six
interactive labs and a unified dashboard while reusing the existing FastAPI
backend, LangGraph runtime, retrieval corpus, evaluation utilities, job queue,
and authentication boundary.

- **Backend package:** `support_agent/playground/`
- **Frontend components:** `frontend/src/components/studio/` (`DashboardView`,
  `LabWorkbench`, `LabVisualization`, `PlaygroundCompare`, `PlaygroundUi`)
- **Typed API client:** `frontend/src/api/playground.ts`
- **Committed baseline artifact:** `reports/playground/playground_local_baseline.json`
- **Tests:** `tests/test_playground.py`,
  `frontend/src/api/playground.test.ts`,
  `frontend/src/components/studio/Playground.test.ts`

## Design principles

- **Evidence labels are explicit.** Every result carries `actual`, `estimated`,
  or `simulated` labels. The UI never upgrades a label, and the comparison and
  benchmark views keep the labels attached to each metric and evidence item.
- **Local-first with labelled fallbacks.** All six labs run offline without API
  keys. Gemini is optional and only called through the configured platform
  provider registry when credentials and `ALLOW_LIVE_PROVIDER_CALLS=1` are
  present; otherwise the lab returns a visible fallback reason.
- **Caller-scoped persistence.** Experiments, runs, and progress are stored in
  SQLite keyed by `RetrievalAccess.fingerprint()`. Every route resolves the
  authenticated access context before touching the store or validating a body;
  an unauthenticated caller gets `401`, never a validation error. Responses
  never include access fingerprints, secrets, or another caller's data.
- **Reuse before reinvention.** Labs call existing retrievers, chunkers,
  evaluators, `MemoryStore`, `InMemoryResponseCache`, `FakeEmbeddingProvider`,
  `GuardrailPipeline`, and LangGraph. Async execution uses the existing
  `platform.jobs` queue with job kind `playground.execute`.
- **No fabricated measurements.** Infrastructure runs only in-process local CPU
  measurements and explicitly reports GPU/vLLM capacity as not measured.
  Missing benchmark files produce an unavailable report stub instead of errors
  or invented values.

## Architecture

```mermaid
flowchart LR
    UI["React Studio: Dashboard + 6 Lab views"] --> CLIENT["Typed client /api/playground"]
    CLIENT --> ROUTES["FastAPI router: auth, rate limit, validation"]
    ROUTES --> SERVICE["PlaygroundService"]
    SERVICE --> LABS["Six lab modules (playground/labs)"]
    SERVICE --> STORE["PlaygroundStore (SQLite, access-scoped)"]
    SERVICE --> JOBS["platform.jobs: playground.execute"]
    JOBS --> LABS
    LABS --> REUSE["RAG retrievers, chunking, evaluation, MemoryStore, caches, Guardrails"]
    SERVICE --> BENCH["benchmark_reports(): 4 offline artifacts"]
```

### Backend modules

| Module | Responsibility |
| --- | --- |
| `support_agent/playground/errors.py` | Typed playground errors mapped to HTTP 400/404/409/422/503 responses. |
| `support_agent/playground/common.py` | Shared result-envelope builder, evidence helpers, tokenizer wrapper, config-coercion helpers, progress step constants. |
| `support_agent/playground/store.py` | SQLite tables `playground_experiments`, `playground_runs`, and `playground_progress`; every query filters by access fingerprint. |
| `support_agent/playground/service.py` | Dashboard aggregation, experiment CRUD/duplicate/execute, run listing/cancellation, comparison, progress, async job registration, benchmark summaries. |
| `support_agent/playground/routes.py` | Authenticated `APIRouter(prefix="/api/playground")` with Pydantic request models. Router-level auth/rate-limit dependency runs before body validation. |
| `support_agent/playground/labs/*.py` | Six lab modules, each exporting `LAB_ID`, `LAB_META`, `LAB_DEFAULTS`, `normalize_config()`, and `run()`. |

`support_agent/web.py` constructs `PlaygroundService(runtime=runtime,
platform=...)`, stores it on `app.state.playground`, and registers the routes
with the same access resolver and rate limiter used by the rest of the API.

### Unified result envelope

Every lab returns the `playground-result-v1` schema:

| Field | Meaning |
| --- | --- |
| `schema_version` | `playground-result-v1`. |
| `lab_id`, `summary` | Lab identifier and one-paragraph plain-language outcome. |
| `metrics` | Flat numeric/boolean metric map for comparison. |
| `primary_metric` | `{key, label, value, unit, evidence}` headline metric. |
| `result` | Lab-specific structured payload rendered by the visualizers. |
| `evaluation` | `{score, passed, checks[], summary}` deterministic checks. |
| `evidence` | List of `{kind, label, detail, source}` provenance entries. |
| `evidence_kinds` | Distinct evidence labels present in the result. |
| `trace` | Ordered steps with status, duration, summary, optional details. |
| `debug` | `{warnings, errors, notes, details}` surfaced in the Debug step. |
| `duration_ms`, `generated_at`, `note` | Execution timing, timestamp, and caveat. |

### Persistence and async execution

- `playground_experiments` stores normalized configs, descriptions, and tags.
  `PATCH` validates updated configs against the lab schema; `DELETE` removes
  only the caller's experiment; `duplicate` copies config and tags with a
  `(copy)` suffix.
- `playground_runs` stores queued/running/succeeded/failed/cancelled runs plus
  their result envelope, primary metric, evaluation score/pass flag, and job id.
- `playground_progress` records per-lab completions for the eight workflow
  steps (`learn`, `configure`, `execute`, `visualize`, `compare`, `evaluate`,
  `debug`, `save`) as additive counters.
- Async execution submits a durable `playground.execute` job through
  `platform.jobs` with idempotency key `playground-run-<run_id>`. The job
  executes the lab, completes or fails the run with sanitized error text, and
  cancels cleanly when the run is cancelled. Without a job queue, the service
  executes synchronously and reports the fallback reason.

## The six labs

| Lab id | UI label | Module | What is actually executed locally | Estimated / simulated boundaries |
| --- | --- | --- | --- | --- |
| `llm-internals` | LLM Internals & Inference | `labs/llm_internals.py` | Tokenization (`tiktoken` `cl100k_base`, labelled whitespace fallback), prompt/output token counts, context utilization, deterministic or optional provider generation. | Probability distributions and sampling come from a toy n-gram simulator (`simulated`). KV-cache size and FLOPs are formula estimates (`estimated`). |
| `rag-engineering` | RAG Engineering | `labs/rag_engineering.py` | Manifest corpus chunking (`recursive`, `fixed`, `heading`), ACL-filtered BM25/dense-hash/hybrid/agentic/graph retrievers, 30-case provisional gold evaluation (Recall@k, MRR, nDCG, leakage). | Dense/hybrid retrieval uses `FakeEmbeddingProvider` hash vectors; labels are provisional and not semantic-quality evidence. Gold-set ACL negative hits count as leakage only when the returned document is not authorized for the caller's ACL tags (admin callers see authorized hits flagged as `authorized_forbidden_cases` with a warning instead). |
| `agent-engineering` | Agent Engineering | `labs/agent_engineering.py` | Real compiled LangGraph `StateGraph` topologies (plan-execute, ReAct, reflection, multi-agent), tool calls, BM25 knowledge search, guardrail inspection, critique/revision. | Planning, drafting, and critique are deterministic local rules unless live Gemini drafting succeeds via the platform provider. |
| `evaluation-optimization` | LLM Evaluation & Optimization | `labs/evaluation_optimization.py` | Deterministic answer-strategy transforms evaluated with the platform evaluator, configurable release gate, per-case failure taxonomy, retrieval gold comparison and suggestions. | Answer fixture is 5 cases; answer strategy transforms are deterministic teaching approximations, not live generations. |
| `memory-knowledge` | Memory & Knowledge Systems | `labs/memory_knowledge.py` | Ephemeral SQLite `MemoryStore`, five recall strategies (buffer, summary, semantic, vector, graph), token-budgeted context assembly, and a live cross-principal/cross-tenant isolation probe. | Vector strategy uses `FakeEmbeddingProvider`; summary/graph extraction are rule-based approximations; no durable user memory is modified. |
| `infrastructure-performance` | AI Infrastructure & Performance | `labs/infrastructure_performance.py` | Sequential vs thread-pool retrieval throughput/latency, chunking throughput over authorized manifest documents, embedding cache cold/warm timing, `InMemoryResponseCache` miss/hit timing, environment probe. | Local CPU only. GPU/vLLM capacity is explicitly not measured. Cache timings use fake embeddings / deterministic provider, not neural models or network LLMs. Little's-law ceiling is an estimate. |

Each lab exposes schema metadata (`config_fields` with types, options, min/max,
step, help), default config, presets, learning objectives, concepts, evidence
guide, capabilities, and notes. The frontend form is generated from this
metadata rather than hardcoded per lab.

## Dashboard and workflow

The default Studio module is **AI Engineering Dashboard** (`dashboard`). It
shows:

- totals for experiments, saved configurations, runs, succeeded/failed/active
  runs, and success rate;
- quick experiment creation for any lab using that lab's default config;
- recent and saved experiments with open/edit-JSON, run, duplicate, delete, and
  2–4 item comparison controls;
- execution history with status, primary metric, evaluation, duration, cancel
  for active runs, and 2–4 run comparison;
- performance by lab (latest primary metric, delta from previous, evaluation),
  recent failures/cancellations with sanitized error text, and frequent labs;
- learning progress per lab and overall across the eight steps;
- four benchmark report cards: three existing offline RAG artifacts plus the
  committed Playground local baseline;
- a confirmation dialog before deleting an experiment.

Every lab view (`LabWorkbench`) implements the same eight-step workflow:
**Learn → Configure → Execute → Visualize → Compare → Evaluate → Debug → Save**.
It polls active async runs until completion, supports cancellation, reloads the
latest server state, records step completion as the learner works, renders the
lab-specific visualizer, shows evaluation checks/evidence and debug
warnings/notes, and supports saving a new experiment, updating, duplicating, or
deleting one.

### Frontend files

| File | Purpose |
| --- | --- |
| `frontend/src/api/playground.ts` | Typed client for all Playground endpoints with status-aware error messages. |
| `frontend/src/lib/playground.ts` | Pure helpers: workflow steps, evidence guard, metric/delta formatting, safe record/array accessors. |
| `frontend/src/components/studio/DashboardView.tsx` | Unified dashboard and benchmark cards. |
| `frontend/src/components/studio/LabWorkbench.tsx` | Schema-driven lab workbench plus six wrapper components. |
| `frontend/src/components/studio/LabVisualization.tsx` | Six lab-specific result visualizers. |
| `frontend/src/components/studio/PlaygroundCompare.tsx` | Comparison summary, item table, metric deltas, config diff. |
| `frontend/src/components/studio/PlaygroundUi.tsx` | Evidence/status pills, primary metric card, notices, empty states, JSON block. |
| `frontend/src/lib/studio.ts`, `StudioShell.tsx`, `App.tsx`, `Icon.tsx` | Module registration, routing, navigation, icons, and dashboard default. |

## API reference

All routes live under `/api/playground`, require the same authenticated access
context as the rest of the API, and share the API rate limiter. Errors use the
standard `{"detail": "..."}` shape: `401` unauthenticated, `403` forbidden,
`404` unknown lab/experiment/run, `409` conflicting state (for example
cancelling a finished run), `422` invalid config/body, `503` lab unavailable or
job queue failure. Lab execution failures are sanitized to an exception type,
never leaking internal messages.

| Method and path | Purpose |
| --- | --- |
| `GET /api/playground/dashboard` | Caller-scoped counts, labs, recent experiments/runs/failures, performance, learning progress, benchmark reports, execution status. |
| `GET /api/playground/labs` | Lab catalog metadata, count, async-job availability. |
| `GET /api/playground/labs/{lab_id}` | Lab metadata plus recent runs (without full result), saved experiments, and progress. |
| `POST /api/playground/labs/{lab_id}/execute` | Execute a lab with `{config, experiment_id, name, async}`. Returns run, async flag, job summary, fallback reason. |
| `GET /api/playground/experiments` | List caller's experiments; filters `lab_id`, `tag`, `limit` (1–500). |
| `POST /api/playground/experiments` | Create `{lab_id, name, description, config, tags}`; config is normalized against the lab schema. |
| `GET /api/playground/experiments/{id}` | Read one experiment. |
| `PATCH /api/playground/experiments/{id}` | Update name, description, config, or tags. |
| `DELETE /api/playground/experiments/{id}` | Delete one experiment. |
| `POST /api/playground/experiments/{id}/duplicate` | Duplicate an experiment as a copy. |
| `POST /api/playground/experiments/{id}/execute` | Execute the saved experiment config with `{name?, async?}`. |
| `GET /api/playground/runs` | List runs; filters `lab_id`, `status`, `experiment_id`, `limit` (1–200). |
| `GET /api/playground/runs/{id}` | Read one run; `include_result=false` omits the full envelope. |
| `POST /api/playground/runs/{id}/cancel` | Cancel a queued/running run. |
| `POST /api/playground/compare` | Compare 2–4 runs or 2–4 experiments (not both); returns item summaries, metric rows/deltas, and config differences. |
| `GET /api/playground/progress` | Per-lab and overall learning progress for the caller. |
| `POST /api/playground/progress` | Record `{lab_id, steps[], merge?}` completions for one lab. |

## Gemini and live-provider setup

The default configuration for every lab is offline and deterministic. Live
Gemini usage is optional and limited to the paths where it adds real evidence:

1. **LLM Internals** backend `gemini-3.1-flash-lite` calls the configured
   platform provider for generation. Tokenization, the n-gram distribution
   visualization, and KV-cache/FLOP estimates remain actual/simulated/estimated
   as labelled.
2. **Agent Engineering** with `use_gemini` enabled attempts live Gemini drafting
   and revises via the local critique loop. Without a live provider it uses the
   deterministic draft and reports `provider.fallback_reason`.

To enable live calls in the running server:

```dotenv
GEMINI_API_KEY=your-key
ALLOW_LIVE_PROVIDER_CALLS=1
```

`web_app.py` passes `ALLOW_LIVE_PROVIDER_CALLS` to `build_platform_services()`;
`build_default_registry()` only marks Gemini available when both the flag and
the key are present. Without them, selecting Gemini or enabling `use_gemini`
still returns a completed run with an explicit fallback reason and labelled
evidence. No lab requires Gemini, and RAG, evaluation, memory, and
infrastructure labs never call a live LLM.

Embedding models and rerankers are not live: dense/hybrid retrieval and memory
vector ranking use the offline deterministic `FakeEmbeddingProvider` hash
vectors. Replacing that requires the existing embedding/reranker integration
architecture and GPU or neural model dependencies, which are intentionally not
bundled for the offline playground.

## Benchmarks and evidence

The dashboard displays four benchmark cards. The first three are existing
offline RAG artifacts under `reports/rag/`:
`rag_performance_benchmark.json`, `rag_optimization_baseline.json`, and
`rag_optimization_after.json`. They are labelled "Existing offline deterministic
report artifact", `live_evidence: false`, and `not_quality_evidence: true`.

The fourth is `reports/playground/playground_local_baseline.json`, generated by
`scripts/generate_playground_baseline.py` from a real default-config run of all
six labs without a platform runtime:

```bash
.venv/bin/python scripts/generate_playground_baseline.py
```

The artifact records `benchmark_version: "playground-local-baseline-v1"`,
`environment: "offline-local-cpu"`, environment details (Python, platform, CPU
count, tokenizer, `live_provider_calls: false`), limitations, and per-lab
primary metric, metrics, evaluation checks, evidence kinds, warnings, and
duration. It is marked `live_evidence: false` and `not_quality_evidence: true`.
Timings vary by machine and run; deterministic metrics and checks stay stable.

If any report file is missing, the dashboard stays available and renders a
labelled "missing" card with the reason.

## Running and exploring

### Start the app

```bash
# Backend (terminal 1) — from repository root
source .venv/bin/activate
python web_app.py                  # http://127.0.0.1:8000

# React frontend (terminal 2)
cd frontend
npm install                        # first time only
npm run dev                        # http://127.0.0.1:5173
```

Both the loopback dev identity and explicit `RETRIEVAL_TENANT_ID` /
`RETRIEVAL_PRINCIPAL_ID` / `RETRIEVAL_ACL_TAGS` work. The Vite dev server
proxies `/api`, `/health`, and `/static` to port 8000.

### Explore the playground

1. Open <http://127.0.0.1:5173>, switch to **Studio**, and select **AI
   Engineering Dashboard**.
2. Create an experiment with the **Create experiment** form (choose a lab,
   name, optional description/tags); the lab's default config is saved.
3. Use **Run** to execute it. Active runs show a cancel control and the
   dashboard auto-refreshes while runs are active.
4. Select 2–4 saved experiments or 2–4 completed runs and click **Compare** to
   inspect metric deltas and configuration differences. **Open** exposes an
   inline editor for metadata and config JSON; **Duplicate** copies it;
   **Delete** asks for confirmation.
5. Open a lab from the Studio navigation. Walk through the eight workflow steps:
   Learn (objectives, concepts, evidence guide), Configure (presets and form
   fields), Execute (async or sync), Visualize (lab-specific charts/tables),
   Compare (run history selection), Evaluate (checks/score), Debug
   (warnings/notes/trace), and Save (create/update experiment).
6. Review **Benchmark reports** at the bottom of the dashboard, including the
   Playground local baseline with per-lab primary metrics, evidence labels,
   evaluation results, environment details, and durations.

### Try these lab flows

| Lab | Suggested preset | What to observe |
| --- | --- | --- |
| LLM Internals & Inference | `greedy` or `long-context` | Actual tokenizer output vs simulated sampling, estimated KV cache, context utilization. |
| RAG Engineering | `hybrid-baseline`, then `bm25-only` | Ranked hits, denied ACL chunks, gold Recall@5/MRR deltas, failure list, provisional-label warning. |
| Agent Engineering | `reflection`, then `guardrail-probe` | LangGraph node traversal, tool observations, guardrail decision, critique/revise progression. |
| Evaluation & Optimization | `answer-regression` | Release gate failure, per-case failure reasons, metric deltas, optimization suggestions. |
| Memory & Knowledge | `vector`, then `tight-budget` | Strategy comparison table, token budget/dropped items, fact coverage, isolation probe pass. |
| Infrastructure & Performance | `retrieval-concurrency` or `embedding-cache` | Sequential vs thread-pool timings, cache speedup, explicit GPU/vLLM not-measured boundary. |

### Quick API check

With a loopback dev server running and the default dev identity enabled:

```bash
curl -s http://127.0.0.1:8000/api/playground/labs | python -m json.tool | head -40
curl -s -X POST http://127.0.0.1:8000/api/playground/labs/llm-internals/execute \
  -H 'Content-Type: application/json' \
  -d '{"config": {"temperature": 0}, "async": false}' | python -m json.tool | head -40
```

## Tests

Backend tests in `tests/test_playground.py` cover catalog completeness, all six
labs, envelope/evidence contracts, validation, optional Gemini fallbacks, async
job lifecycle and cancellation, experiment CRUD/duplicate, comparison,
progress, dashboard aggregation, benchmark report availability/missing-file
behavior, committed baseline artifact, baseline generator, auth fail-closed
`401`, rate limiting, caller isolation, and secret hygiene.

Frontend tests in `frontend/src/api/playground.test.ts` and
`frontend/src/components/studio/Playground.test.ts` cover every client call,
query/body construction, error handling, formatting helpers, comparison panel,
all six visualizers, lab workbench states, and dashboard rendering including
benchmark cards.

```bash
# Backend
.venv/bin/pytest tests/test_playground.py -q
.venv/bin/ruff check .

# Frontend
cd frontend
npm test -- --run
npm run build
npm run lint
```

## Honest limitations

- Offline runs are not live model-quality evidence. LLM sampling is a toy
  simulator, dense vectors are deterministic hash vectors, and agent/evaluation
  answer generation uses deterministic local rules unless live Gemini is
  explicitly configured.
- RAG/evaluation gold labels are provisional (`labels_reviewed=false`) and the
  answer fixture has 5 cases; metrics are learning signals, not production
  certification.
- KV-cache/FLOP numbers are reference-profile arithmetic, not measured model
  runtime.
- Infrastructure results are local CPU measurements (often limited by Python's
  GIL for short CPU-bound retrieval); GPU/vLLM serving was not measured.
- Live Gemini requires credentials plus `ALLOW_LIVE_PROVIDER_CALLS=1`; tests use
  deterministic doubles and do not call external providers.
- Playground SQLite storage and the async job worker are single-host; the
  existing platform job durability and auth boundary apply.
- Frontend tests are SSR/pure-logic tests (no browser DOM automation); live
  smoke testing is manual or via HTTP API calls.
