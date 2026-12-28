# NEXUS Progress Dashboard

- **Last updated:** 2026-12-14
- **Current phase:** working-product stabilization; HITL approvals, grounded retrieval, local setup, and vanilla UI verified; enterprise hardening deferred
- **Implementation status:** **M4 + advanced RAG + platform layer + M13 integration harness implemented and offline-validated** (M3 approved at G3; live E-04/E-05/E-06 remain blocked pending key rotation)
- **Current milestone:** M13 offline evidence complete; working-product stabilization in progress; GF/live demo and owner review pending
- **M4 design:** `docs/M4_RAG_DESIGN.md` (approved and implemented 2026-12-12)
- **Platform design:** `docs/PLATFORM_MODULES.md` (implemented 2026-12-13)
- **Branch:** `latest`
- **Current tests:** `366 passed, 4 skipped` with `TEST_DATABASE_URL`; `364 passed, 6 skipped` on the default offline path (370 collected)
- **Frontend checks:** `npm run lint`, `npm run build`, Vitest `npm test`, and vanilla `node --test web/contract.test.js`
- **Repository cleanup commit:** `adfe2478` (pushed to `origin/latest`)
- **M4 implementation commits:** `4402783e` (implementation), `05417945` (pgvector bootstrap fix), `45bdea8b` (G4 evidence package); all pushed to `origin/latest`
- **Approval:** M4 design and experiment plan approved 2026-12-12; M0–M3 scope approved earlier

---

## 1. Status Summary

| Area | Status | Evidence |
| --- | --- | --- |
| Repository audit | Complete | `REPOSITORY_AUDIT.md` |
| Roadmap | Complete (approved) | `LEARNING_ROADMAP.md` |
| Requirements checklist | Complete (approved, in progress) | `REQUIREMENTS_CHECKLIST.md` |
| Concept book | Baseline complete | `CONCEPTS.md` |
| Target architecture | Draft complete | `ARCHITECTURE.md` |
| Hands-on guide | Draft complete | `HANDS_ON.md` |
| Experiment register | Draft complete + E-00–E-03 results; E-04–E-06 blocked | `EXPERIMENTS.md` |
| Debugging runbooks | Draft complete | `DEBUGGING.md` |
| Interview bank | Draft complete | `INTERVIEW_QUESTIONS.md` |
| Git hygiene | Complete | Secrets/venv/caches/db untracked and ignored |
| Secret rotation | **Blocked on user** | Keys were previously tracked; ADR-008 |
| Live Gemini verification | Verified locally 2026-12-14; key-rotation history remains owner-controlled | One grounded VPN query succeeded with 4 citations and a verified judge result; this does not prove quota longevity or resolve the earlier key-exposure history |
| LangSmith verification | Deferred to M9 | No live key/project |
| API/SSE contract | Complete | `docs/API_CONTRACT.md` v1.4 (public projection, KB summaries/evidence, `contract_version`) |
| Structured turn telemetry | Complete | `support_agent/observability.py` |
| Framework comparison | Complete (G2 deferred) | E-02; `experiments/frameworks/`; ADR-010 |
| Typed tool contract | Complete | `support_agent/tool_contract.py`; retry/timeout/error taxonomy tests |
| Activity event contract | Complete | `support_agent/activity.py`; SSE `activity`; contract tests |
| React/TypeScript shell | Complete (G3 approved) | `frontend/`; lint/build/tests clean; citations added in M4 |
| UI stream/history/error parity | Complete (vanilla); React preview partial | Stream, history, retry, responsive, citations, approvals, and public projection verified in `web/`; React approval cards remain |
| Human-in-the-loop approvals | Complete (vanilla + API); live local smoke verified | Graph interrupt/resume, admin-only `/api/chat/resume`, allowlisted public approval projection, durable pending state, approve/reject UI |
| Local setup | Verified on loopback | `.env.example`, `init_db.py`, `python web_app.py`; `/api/health`, `/api/ready`, `/`, session, and a live Gemini query with 4 citations |
| Grounded VPN answers | Verified live (local) | FAISS retrieval, citation projection, score 100 in local smoke; retrieval-quality gold labels still provisional |
| Prompt-injection defense | Implemented | Guardrail input rejection, untrusted retrieved-context wrapper, prompt v3, tool-boundary authorization |
| M4 RAG design | Approved + implemented | `docs/M4_RAG_DESIGN.md` |
| M4 ingestion + pgvector | Complete (offline) | 9 docs / 96 chunks / 0 errors; integration tests; Docker Compose |
| M4 citations + API/UI | Complete | API v1.4; vanilla + React source cards and evidence lists; citation tests |
| M4 gold set + metrics | Provisional | 30 cases; `labels_reviewed: false`; metrics code tested |
| M4 live experiments | **Blocked** | E-04/E-05/E-06 need rotated keys; no live calls made |
| G4-P0-1 FAISS metadata | Complete; owner review pending | 59-doc in-place metadata migration; report, verified backup, journal, rollback/recovery rehearsal, 16 tests |
| G4-P0-2 retrieval access | Complete; owner review pending | Fail-closed access contract, tenant/ACL filters, 401/403, session binding, policy tests |
| G4-P0-3 public/internal payloads | Complete; owner review pending | `public_payloads.py` boundary, contract v1.4, SSE/final/history/error projection, React/vanilla allowlists, security tests |
| M13 integration + demo | Complete (offline); GF pending | 7/7 scenarios, six-variant retrieval comparison, single gate, `reports/m13_integration_2026-12-13.json`; `quality_evidence: false` |

---

## 2. Baseline Evidence

```text
Python: 3.12.15
Command: .venv/bin/pytest -o addopts='' -q
Result: 97 passed, 4 skipped in 1.24s
Live integrations: RUN_LIVE_TESTS=1 ... tests/test_live_integrations.py -> 2 passed
Fresh copy (no .env/.venv/DB/.git): init_db.py OK; pytest -> 72 passed, 2 skipped
Live E-00 regression: 1/3 passed; 415.7 s; 38,542 tokens (provider 503/504 affected)
Frontend: npm run lint -> clean; npm run build -> 35 modules, 267.56 kB JS (82.08 kB gzip)
CLI smoke: printf 'quit\n' | python main.py -> exit 0
```

The four skipped tests are the two opt-in live integration tests and two
optional-framework parity tests. E-00's provider failures are recorded in
`EXPERIMENTS.md` and `reports/baseline_eval_2026-12-11.json`. E-03's partial UI
evidence is in `reports/m3_ui_parity_2026-12-11.json`.

### M4 validation (2026-12-12)

```text
Command: .venv/bin/pytest -o addopts='' -q
Default result: 129 passed, 6 skipped
With TEST_DATABASE_URL: 131 passed, 4 skipped
Ruff: All checks passed
Frontend: npm run lint clean; npm run build passed
Docker: pgvector/pgvector:pg17 healthy; vector 1.0.0
Offline ingestion: 9 documents, 96 chunks, 14,523 tokens, 0 errors
Ingestion report: reports/ingestion/ing_20261212T062209Z_77d2499c.json
```

The offline ingestion and retrieval smoke used `fake-hash-v1` embeddings. They
prove plumbing and ACL filtering only; they are **not** retrieval-quality
evidence. No live provider call was made. E-04/E-05/E-06 remain blocked until
the owner rotates keys and confirms it.

### G4 remediation P0-1 — legacy FAISS metadata (2026-12-12)

- Migrated the existing 59-vector FAISS index in place. `index.faiss` is
  byte-identical (`587634cf…986573`); only `index.pkl` docstore metadata changed.
- Metadata coverage is 59/59: tenant `demo` and ACL `employee` come from
  `corpus/manifest.yaml` (tenant from `defaults`, ACL from the document);
  document `doc-vpn-user-guide`, version `2020.10`, 59 unique chunk IDs,
  pages 0–27 and page labels 1–28.
- Parity: docstore IDs, page content, vectors, legacy-vs-migrated chunk IDs,
  and 236 retrieval comparisons all match; maximum score delta is 0.
- Backup `faiss_index.backup-20261212T075806Z/` has verified SHA-256 hashes
  (`index.faiss` `587634cf…986573`, `index.pkl` `a67e4425…c7766`); the journal
  state is `complete` and the backup record is adjacent to the directory.
- Rollback and interrupted-cutover recovery were rehearsed on full copies of
  the real index. Rollback restored the exact original hashes; recovery from a
  simulated crash between the source move and journal update restored the
  original. `tests/test_faiss_migration.py` covers both plus validation-failure
  rollback and tampered-backup rejection.
- Report: `reports/rag/faiss_metadata_migration_2026-12-12.json`. It retains
  `not_quality_evidence: true`, `live_provider_calls: false`, and
  `embedding_calls: 0`.
- The legacy index does not record its embedding model. Only dimension 3072 is
  verified; `embedding_model_verified` is `false`. The section remains
  `Knowledge base` with `section_source: legacy_default`; it is not a parsed
  heading.

### G4 remediation P0-2 — fail-closed retrieval access (2026-12-12)

- `support_agent/rag/access.py` defines the shared `RetrievalAccess`,
  `DocumentAccess`, and `optional_access` contract. Missing or malformed access
  is rejected; there is no anonymous fallback.
- FAISS, pgvector, in-memory, graph, and HTTP boundaries apply tenant/ACL
  filtering before retrieved content is used. The graph verifies the
  authorization artifact on KB tool results rather than trusting content alone.
- `/api/session`, `/api/chat`, and session deletion resolve access at the HTTP
  boundary and bind sessions to an access fingerprint. Missing access returns
  HTTP 401; a mismatched fingerprint returns HTTP 403.
- Evidence: `tests/test_web_access.py`, `tests/test_retrieval_graph_boundary.py`,
  `tests/test_retrieval_sql_policy.py`, and `tests/test_faiss_index_policy.py`.

### G4 remediation P0-3 — public/internal payload separation (2026-12-13)

- `support_agent/public_payloads.py` is the single projection boundary for
  browser-facing data. It owns `CONTRACT_VERSION = "1.4"`, the per-tool registry,
  bounded text/redaction rules, and the history re-projection path.
- Unknown tools are denied by default. The public payload reports
  `tool: "unsupported"`, empty arguments, `result_kind: "denied"`, and no
  original name, arguments, or output. Known tools expose only allowlisted
  arguments and backend-authored summaries; non-KB results keep bounded
  `legacy` output for compatibility.
- Knowledge-base results are safe summaries plus approved citation/evidence
  snippets. Full retrieved chunk text, authorization fingerprints, candidate
  counts, and denial counts stay internal.
- Evaluator internals `evaluation_reason`, `suggested_correction`, and raw
  `failed_criteria` are removed from public payloads while remaining in graph
  state. Public issue text that mirrors a failed criterion references the
  criterion label; unknown tool names in issue text are scrubbed.
- Every SSE event and every health/session response includes
  `contract_version: "1.4"`. `assistant_start`, `status`, `plan`, `tool`,
  `evaluation`, `correction`, `final`, and `error` all serialize projected
  objects. `/api/session` re-projects stored history on every read, so legacy or
  injected records cannot bypass the boundary. Exception text is logged
  internally and never sent to the client.
- React (`frontend/src/api/normalize.ts` + types) and vanilla
  (`web/contract.js`) re-apply allowlists and drop evaluator internals as
  defense in depth. Vanilla HTML loads the pure contract module before
  `app.js`.
- Evidence: `tests/test_public_payloads.py`,
  `tests/test_public_boundaries.py`, `frontend/src/api/normalize.test.ts`,
  `web/contract.test.js`, ADR-011, and `docs/API_CONTRACT.md` v1.4.

### Latest validation (2026-12-13)

```text
Command: .venv/bin/pytest -o addopts='' -q
Result: 208 passed, 6 skipped
Optional DB suite: not rerun (no TEST_DATABASE_URL in this environment)
Ruff: All checks passed
Frontend: npm run lint; npm run build; npm test (Vitest)
Vanilla: node --test web/contract.test.js
```

The six skipped tests remain the two opt-in live integration tests, two
optional-framework parity tests, and the two pgvector tests that require
`TEST_DATABASE_URL`. No live Gemini, embedding, or database call was made for
P0-3. The optional PostgreSQL suite must be rerun by the owner when a test
database is available.

### Working-product stabilization (2026-12-14)

```text
Command: .venv/bin/python -m pytest -q
Default: 364 passed, 6 skipped (370 collected)
With TEST_DATABASE_URL: 366 passed, 4 skipped
Remaining skips: 2 live-provider tests gated by RUN_LIVE_TESTS, 2 optional-framework imports
Ruff: All checks passed
Vanilla contract: node --test web/contract.test.js -> 10 passed
JS syntax: node --check web/app.js; node --check web/contract.js
Frontend: npm run lint clean; npm test -> 10 passed; npm run build passed
Compose: docker compose config valid; local pgvector/pg17 container healthy; pgvector tests pass
Local server: /api/health and /api/ready 200; / served 200; /api/session returns is_admin and pending_approval
Live query: Gemini gemini-3.1-flash-lite; FAISS; 4 hits; 4 citations; verification verified, score 100
Live approval: create_support_ticket paused, projected allowlisted args, session restored pending approval, admin reject resumed to final
```

- Added the public HITL approval projection and static UI approval cards. Only
  allowlisted argument fields are exposed; unknown tools are withheld.
- Added admin-only approval resume wiring in the vanilla UI, pending-approval
  restoration from `POST /api/session`, composer locking, and safe rejection.
- Added guardrail rejection for chat input, untrusted retrieved-context markers,
  prompt version `2026-12-03.v3`, and optional access-scoped retrieval caching.
- Added the loopback-only local development identity fallback. OIDC and
  `RETRIEVAL_*` take precedence; automatic fallback also requires a loopback
  client, a loopback `Host` header, and no forwarding headers. Non-loopback
  binds without explicit opt-in remain fail-closed. The local Compose stack
  opts in.
- Added offline LLM performance tests for cache scoping/expiry/LRU, SQLite
  persistence, routing fallback, budgets, and the configuration-only vLLM
  interface (no GPU or live vLLM claim).
- No commit, push, deploy, credential rotation, or enterprise SSO integration
  was performed. PostgreSQL integration tests ran only against the existing
  local disposable test database.

### M13 integration, demo, and benchmark (2026-12-13)

```text
Command: .venv/bin/python experiments/m13/benchmark.py --check \
  --json-out reports/m13_integration_2026-12-13.json
Gate: M13 GATE PASSED
Scenarios: 7/7; tool calls 10; blocked 1 (expected); duplicate 0; failed 0
Reliability: ACL leakage 0; consent enforced; restricted document denied;
  unsafe verified responses 0; verification mismatches 0
Retrieval (30-case provisional gold set, 96 chunks / 9 docs):
  nexus_agentic recall@5 0.7407, MRR 0.5639, nDCG@5 0.5981, leakage 0
  dense_baseline recall@5 0.5926; delta +0.1481
  bm25_baseline recall@5 0.7778 (keyword-heavy corpus)
Quality fixtures: faithfulness 0.8734, coverage 0.8333; release gate passed
Performance harness: 0.98 prompt-cache hit ratio; 40 requests / 8 workers;
  cost $0.00 of $0.05 budget
Tests: 282 passed, 6 skipped; Ruff clean
```

The run is explicitly offline (`quality_evidence: false`,
`live_provider_calls: false`). It exercises the real graph, HTTP/SSE adapter,
tools, consent rules, retrieval authorization, evaluator/correction loop,
SQLite schema, and public projection, but uses scripted LLM responses and
`fake-hash-v1` embeddings. The retrieval comparison is internally fair but is
not live-embedding quality evidence. See
`docs/M13_INTEGRATION_BENCHMARK.md`.

### Repository state after cleanup

- tracked files: 64 before the M0 documentation/code additions;
- tracked `.env`, `.venv/`, `__pycache__/`, `*.db`, `.idea/`, or `.DS_Store`: 0;
- `.gitignore` and `.env.example` added and verified;
- existing UI/API/test work committed deliberately;
- no source behavior intentionally changed by the cleanup commit.

### M0 implementation additions (2026-12-11)

- `support_agent/observability.py`: request/turn IDs, usage totals, JSON turn log.
- `support_agent/web.py`: correlation IDs in SSE/headers, token and latency capture.
- `tech_support_agent.py`: CLI turn telemetry.
- `support_agent/regression.py`: latency/token metrics and `--json-out`.
- `docs/API_CONTRACT.md`: frozen HTTP/SSE contract.
- `tests/test_observability.py` and a web correlation-ID test.

---

## 3. Milestone Status

| Milestone | Status | Gate | Notes |
| --- | --- | --- | --- |
| M0 Baseline + hygiene | In progress | G0 | All work done except owner key rotation |
| M1 Fundamentals | Lab complete | G1 | E-01 recorded; owner practice + G1 review deferred |
| M2 Framework comparison | Complete (G2 deferred) | G2 | E-02 + ADR-010; owner deferred evidence review |
| M3 Harden agent + React shell | Complete (G3 approved) | G3 | Typed tool/activity contracts + React shell; E-03 partial |
| M4 RAG fundamentals + pgvector | Implementation complete (offline); G4 pending | G4 | Ingestion, pgvector, citations, UI, tests, gold set, P0-1/P0-2/P0-3 remediation; live E-04–E-06 blocked |
| M5 Advanced RAG | Implemented (offline) | G5 | BM25/hybrid/rerank/rewrite/decompose/window/merge/compress/GraphRAG/CAG/agentic router; `tests/test_rag_advanced.py` |
| M6 Agentic RAG | Implemented (offline) | G6 | Deterministic retrieval router + platform router; live planner evidence blocked |
| M7 MCP + HITL + durable memory | Implemented (offline) | G7 | MCP server/client, approvals, durable scoped memory; graph checkpointer still absent |
| M8 Multi-agent | Implemented (offline) | G8 | Specialist router, delegation, knowledge/account/ticket/triage agents |
| M9 Evaluation + LangSmith | Implemented offline; LangSmith blocked | G9 | Metrics, calibration, contamination, cost, release gate; no live traces |
| M10 Performance | Implemented offline | G10 | Offline p50/p95, cache, throughput, cost report; GPU/vLLM blocked |
| M11 Backend + cloud | Packaging/CI complete; cloud not deployed | G11 | Docker, Compose, CI, provider adapters, health/readiness; Cloud Run not run |
| M12 Security + readiness | Implemented offline | G12 | Guardrails, DLP, approvals, audit, rate limiting, OWASP/NIST mapping; external review blocked |
| M13 Integration + benchmark | Complete (offline); GF pending | GF | 7/7 scenarios, six-variant retrieval comparison, performance/reliability gate; live demo pending credentials |
| UI track U1–U3 | U1 complete (G3 approved) | — | Parallel to M3–M13; U2/U3 remain |

---

## 4. Completed Work

### Phase 0 documentation

- [x] Inspected repository structure, graph, state, tools, DB, web adapter, tests, UI, and config.
- [x] Ran deterministic tests and recorded the baseline.
- [x] Verified all user-listed resources and additional links (2026-12-11).
- [x] Created the audit and gap analysis.
- [x] Created the topic-wise roadmap with dependencies and gates.
- [x] Created the exhaustive requirements checklist.
- [x] Created the concept book baseline.
- [x] Created the target architecture and ADRs.
- [x] Created hands-on labs, experiment register, debugging runbooks, interview bank, and this dashboard.

### Repository hygiene

- [x] Added `.gitignore`.
- [x] Added `.env.example` with placeholders.
- [x] Untracked `.env`, `.venv/`, `.idea/`, caches, bytecode, and `support_demo.db`.
- [x] Preserved local files (untracked, not deleted).
- [x] Committed the existing web API/UI/tests deliberately.
- [x] Pushed cleanup to `origin/latest` (`adfe2478`).

### M0 implementation

- [x] Recorded explicit user approval and M0 scope approval.
- [x] Verified `.gitignore` and `.env.example` cover secrets, envs, caches, DBs, and OS files.
- [x] Verified `git ls-files` contains no `.env`, `.venv/`, caches, `.idea/`, `.DS_Store`, or DB.
- [x] Ran a current-tree secret scan and recorded the result.
- [x] Recorded ADR-008 (rotate credentials, defer history rewrite).
- [x] Ran the deterministic suite (`72 passed, 2 skipped`).
- [x] Ran opt-in live Gemini/FAISS checks (`2 passed`).
- [x] Captured E-00 live baseline metrics and failures.
- [x] Added request/turn correlation IDs, token totals, and JSON turn logs.
- [x] Added latency/token metrics and `--json-out` to the regression harness.
- [x] Froze the HTTP/SSE contract in `docs/API_CONTRACT.md`.
- [x] Ran a fresh-copy setup test without `.env`, `.venv`, DB, or Git metadata:
  `init_db.py` succeeded and the suite reported `72 passed, 2 skipped`.
- [x] Reconciled stale test-count/branch claims in existing docs.
- [x] Linked the NEXUS programme documents from `README.md`.

### M1 fundamentals lab

- [x] Built `labs/m1_fundamentals.py` with offline and live modes.
- [x] Added `tests/test_m1_lab.py` (5 passing tests).
- [x] Ran E-01 live: zero-shot 4/5, few-shot 5/5, schema-constrained 5/5.
- [x] Recorded token and embedding findings in `CONCEPTS.md`.
- [x] Added the deterministic-vs-autonomous decision table and the
  "not a chatbot" walkthrough.
- [ ] M1-09 owner practice and M1-10 G1 review remain.

### M2 framework comparison

- [x] Froze a shared deterministic VPN task contract (`m2-v1`) with three cases.
- [x] Implemented the contract in LangGraph, Pydantic AI, and LlamaIndex Workflows.
- [x] Validated all three implementations against the shared contract (3/3 cases each).
- [x] Installed and import-tested the other four frameworks in isolated venvs.
- [x] Scored all seven frameworks against weighted criteria with evidence notes.
- [x] Wrote E-02 and the raw artifact `reports/m2_framework_parity_2026-12-11.json`.
- [x] Added `experiments/frameworks/README.md` with reproducible commands.
- [x] Added `tests/test_framework_parity.py` (5 passed, 2 optional-framework skips).
- [x] Recorded ADR-010: keep LangGraph; any switch requires task-level evidence and a new ADR.
- [ ] G2 review remains with the owner.

### M3 agent hardening + React shell

- [x] Preserved the existing planner/executor/tools/evaluator/correction graph.
- [x] Added a typed tool contract (`support_agent/tool_contract.py`):
  read-only vs side-effect policy, bounded timeout, one retry for read-only
  transient failures, and a stable error taxonomy.
- [x] Recorded per-tool attempts, duration, kind, error category, and duplicate
  status in tool results without changing consent or idempotency rules.
- [x] Added a versioned machine-readable activity contract
  (`support_agent/activity.py`) and emitted `activity` alongside `timeline` in
  every SSE event.
- [x] Added deterministic tests: `tests/test_tool_contract.py`,
  `tests/test_activity.py`, and an SSE activity assertion in `tests/test_web_ui.py`.
- [x] Kept the CLI working (`python main.py` exit 0) and the backend suite green
  (`97 passed, 4 skipped`).
- [x] Built the React/TypeScript client in `frontend/` against the frozen SSE API:
  typed models/parser, session bootstrap and history, streaming turn state,
  friendly activity and tool cards, safe Markdown, retry/stop, conversation list,
  demo toggle, responsive layout, and welcome examples.
- [x] Verified `npm run lint` clean and `npm run build` passing.
- [x] Ran browser smoke checks for a live turn, network abort/retry, reload
  history, new conversation, demo toggle, and 390/1440 layouts.
- [x] Kept the vanilla `web/` UI unchanged as the fallback.
- [x] Recorded E-03 partial parity results and limitations.
- [x] Owner approved G3 on 2026-12-12 as recorded.
- [ ] Full accessibility audit, approval cards, durable history, and automatic
  stream resume remain for U2/U3/M7.

### M4 RAG fundamentals + pgvector

- [x] Owner approved the M4 design and E-04/E-05/E-06 plan on 2026-12-12.
- [x] Added `support_agent/rag/` with settings, manifest validation, PDF/Markdown/
  HTML loaders, cleaning/sectioning, chunkers, embedding cache, pgvector store,
  migrations, retrieval adapters, citations, and the artifact-aware KB tool.
- [x] Added Docker Compose `pgvector/pgvector:pg17`, `migrations/001_initial.sql`,
  tenant/ACL indexes, and an HNSW cosine index over `vector(1536)`.
- [x] Added the `m4-corpus-v1` manifest and 8 synthetic Markdown/HTML documents
  plus the existing VPN PDF; one restricted admin runbook for ACL testing.
- [x] Implemented fixed, recursive, heading, and sentence chunkers. Semantic
  chunking is deferred and fails closed.
- [x] Added the ingestion CLI with dry-run, fake-embedding mode, blocked-by-
  default live mode, stats, and JSON reports.
- [x] Added a 30-case provisional gold set and deterministic recall/MRR/nDCG/
  precision/leakage metrics; labels still need owner review.
- [x] Added FAISS adapter/fallback and kept FAISS as the runtime default.
- [x] Rebuilt the legacy FAISS docstore with complete tenant/ACL/document/
  version/chunk/page metadata (G4 remediation P0-1) without changing vectors;
  verified the preserved backup, journal, rollback, and interrupted-cutover
  recovery evidence.
- [x] Returned structured citations in the KB tool artifact, final assistant
  payload, timeline/tool details, and history; added vanilla and React source
  cards.
- [x] Published API contract v1.2 with additive `assistant.citations` and tool
  `citations`/`retrieval` fields.
- [x] Validated offline: 9 documents, 96 chunks, 14,523 estimated tokens,
  0 errors; pgvector migration/health and ACL round-trip tests pass.
- [x] Fixed first-run pgvector bootstrap issues (extension schema, search path,
  cached-vector conversion, ACL assertion).
- [x] Full suite green (`129 passed, 6 skipped`; `131 passed, 4 skipped` with
  `TEST_DATABASE_URL`); ruff and React lint/build clean.
- [ ] Owner reviews the gold-set labels and freezes `rag-gold-v1`.
- [ ] After key rotation: run E-04/E-05/E-06 and record live quality evidence.
- [ ] Owner reviews the P0-1/P0-2/P0-3 evidence. P0-4 was not authorized and
  was not performed; the later full-roadmap request added new modules without
  modifying those guarantees.
- [ ] Review the M4 evidence package and sign G4.

### M5–M13 roadmap implementation (2026-12-13)

- [x] Added `support_agent/rag/advanced.py`: BM25, hybrid RRF, lexical rerank,
  query rewrite/decomposition, sentence window, auto-merge, compression,
  GraphRAG/KAG, CAG cache, and deterministic agentic retrieval routing. Every
  stage re-checks tenant/ACL authorization.
- [x] Added `support_agent/platform/` with provider abstraction and routing,
  deterministic/HTTP Gemini/Bedrock/Azure/Vertex adapters, usage ledger, tool
  registry, MCP server/client, approvals, scoped memory, guardrails, audit,
  multi-agent orchestration, evaluation, and a composition root.
- [x] Added platform HTTP endpoints: catalog, evaluation, approvals, audit,
  memory search, MCP, and `/api/ready`; added per-access rate limiting and
  admin-only controls.
- [x] Added the React **Platform console** for model status, tools, agents,
  guardrails, evaluation, approvals, and audit.
- [x] Added offline evaluation metrics and a CI release gate
  (`experiments/eval/run_eval.py`), with retrieval/answer metrics, hallucination
  risk, contamination, calibration, cost, and failure taxonomy.
- [x] Added an offline performance benchmark
  (`experiments/perf/benchmark.py`) with p50/p95, cache hit ratio, concurrency,
  and cost; recorded `reports/m10_performance_2026-12-13.json`.
- [x] Added packaging and CI: non-root backend Dockerfile, frontend nginx image,
  Compose stack with API/web/Postgres, and a workflow covering lint, tests,
  secret scan, eval gate, perf smoke, parity, frontend, and image builds.
- [x] Added repository secret scanning (`scripts/security_scan.py`).
- [x] Added security/governance and deployment runbooks
  (`docs/SECURITY_GOVERNANCE.md`, `docs/DEPLOYMENT.md`) and platform/eval docs.
- [x] Validated `277 passed, 6 skipped`; Ruff clean; React lint/Vitest/build
  clean; secret scan clean (170 tracked files).
- [x] Added `experiments/m13/` with seven end-to-end scenarios through the real
  graph and FastAPI/SSE adapter, a six-variant retrieval comparison on the shared
  gold set, performance/reliability aggregation, and a single gate.
- [x] Verified 7/7 scenarios, 0 duplicate/failed tools, 1 expected pre-consent
  block, 0 ACL leakage, and 12 citations; NEXUS recall@5 0.7407 versus dense
  baseline 0.5926 on the provisional offline gold set.
- [x] Added `tests/test_m13_integration.py` and the CI M13 gate; full suite
  `282 passed, 6 skipped`; Ruff clean.
- [x] Recorded `reports/m13_integration_2026-12-13.json` and
  `docs/M13_INTEGRATION_BENCHMARK.md` with explicit offline limitations.
- [ ] Owner review of the expanded scope and gate sign-offs.
- [ ] Live seven-scenario browser demo and credentialed benchmark remain
  blocked on rotated keys, pgvector, LangSmith, Cloud Run, GPU, and owner
  approval.

---

## 5. Pending Actions

### Blockers

1. **Rotate the Gemini and OpenAI-compatible keys.** They were committed in Git
   history. Untracking the file does not remove history. This is the only
   remaining M0 blocker; it is an owner action and no secret values are recorded.
2. **Decide on history purge.** ADR-008 keeps current history and defers a
   rewrite until explicit approval and coordination.

### Immediate M0 closeout

- [ ] Owner rotates keys and updates local `.env`.
- [ ] Re-run `RUN_LIVE_TESTS=1` live checks after rotation.
- [ ] Sign G0. M1 lab work is already complete, but the milestone gate remains
  conditional until rotation and review.

### M1 closeout

- [x] Build the token/embedding/structured-output lab.
- [x] Run E-01 and record honest results.
- [x] Update concept cards and the graph walkthrough.
- [ ] Owner works through the M1 interview questions.
- [ ] Review lab output and sign G1. **Owner deferred G1 on 2026-12-12 pending evidence review.**

### M2 closeout

- [x] Freeze the common task contract and fixture set.
- [x] Run LangGraph plus two other frameworks against it.
- [x] Score all seven frameworks and record E-02.
- [x] Record ADR-010 (stay on LangGraph unless a blocker is proven).
- [ ] Review the parity evidence and sign G2. **Owner deferred G2 on 2026-12-12 pending evidence review.**

### M3 closeout

- [x] Keep the existing graph and CLI behavior.
- [x] Add typed tool contract, retry/timeout policy, and error taxonomy.
- [x] Emit machine-readable activity events on the SSE stream.
- [x] Build and smoke-test the React/TypeScript shell against the frozen API.
- [x] Preserve the vanilla UI as the fallback.
- [x] Record E-03 partial parity evidence.
- [x] Owner approved G3 on 2026-12-12 as recorded.

### M4 closeout

- [x] Explain the M4 RAG concepts and constraints.
- [x] Draft the architecture, data model, citation contract, and failure handling.
- [x] Draft the E-04/E-05/E-06 experiment plan with a token/cost cap.
- [x] Owner approved `docs/M4_RAG_DESIGN.md` and the experiment plan on 2026-12-12.
- [x] Implement the ingestion, pgvector, retrieval, citation, API, and UI sequence.
- [x] Validate the pipeline offline with fake embeddings and integration tests.
- [ ] Owner reviews the provisional gold-set labels and freezes `rag-gold-v1`.
- [ ] After key rotation is confirmed: run E-04/E-05/E-06 with Gemini embeddings.
- [ ] Review the P0-1/P0-2/P0-3 evidence. **The owner later authorized the
  full roadmap, so M5–M13 offline implementation proceeded without changing
  P0-1/P0-2/P0-3.**
- [ ] Review the evidence package and sign G4. **M5–M13 work is recorded above;
  gate signatures remain an owner action.**

### M13 closeout

- [x] Implement the seven-scenario end-to-end harness against the real graph and
  HTTP/SSE adapter.
- [x] Add regression tests (`tests/test_m13_integration.py`) and a CI gate.
- [x] Compare BM25, dense, hybrid, rewrite, agentic, and graph retrieval on the
  same corpus, gold set, and access context.
- [x] Aggregate quality, retrieval, performance, and reliability checks into one
  gate and committed report.
- [x] Document the offline scope, results, limitations, and interview
  walkthrough in `docs/M13_INTEGRATION_BENCHMARK.md`.
- [ ] Run the seven scenarios in a browser against the deployed stack with live
  Gemini responses after key rotation.
- [ ] Replace the provisional gold set and recall floor with owner-reviewed
  labels and calibrated targets.
- [ ] Review the final evidence package and sign GF.

### Remaining documentation polish

- [ ] Add real experiment results after each run.
- [ ] Update concept cards with findings after each milestone.
- [ ] Add screenshots/traces after UI and LangSmith work.

---

## 6. Decision Log

| ID | Decision | Status | Rationale |
| --- | --- | --- | --- |
| D-001 | Preserve the existing agent and API | Accepted | Working behavior + tests; avoid rewrite risk |
| D-002 | Build React/TS client against existing SSE API | Accepted | Incremental parity, fallback UI |
| D-003 | Modular monolith first | Accepted | Small team/domain; avoid premature services |
| D-004 | Postgres + pgvector at M4 | Accepted | Relational metadata + vectors + ACLs; implemented, FAISS default until G4 |
| D-005 | Durable checkpointer at M7 | Proposed | Restart-safe state and approvals |
| D-006 | Redis only when measured | Proposed | Avoid complexity without evidence |
| D-007 | Neo4j only for GraphRAG/KAG experiment | Proposed | Optional capability |
| D-008 | Minimal evaluation in M0/M4, full eval in M9 | Accepted | Cannot compare RAG changes without metrics |
| D-009 | Security as a cross-cutting track | Accepted | Secrets/tools/ACL cannot wait until the end |
| D-010 | No next milestone without confirmation | Active | User requirement |
| D-011 | Rotate keys; do not rewrite Git history in M0 | Accepted | ADR-008; avoids uncoordinated force-push |
| D-012 | Correlation IDs + JSON turn telemetry | Accepted | ADR-009; joins HTTP, trace, eval, and logs |
| D-013 | Keep LangGraph after M2 comparison | Accepted | ADR-010; highest weighted score and existing graph investment |
| D-014 | M4 uses 1,536-dim Gemini embeddings with pgvector, FAISS fallback | Accepted (candidate) | HNSW `vector` limit is 2,000; E-06 must confirm quality; G4 decides default |
| D-015 | Citations are derived from retrieved chunks at query time | Accepted | Durable citation/message persistence moves to M7 |
| D-016 | Semantic chunking uses configured embeddings; unconfigured legacy calls use a labeled offline probe | Superseded | Avoid unmeasured complexity while keeping existing offline tests deterministic; E-05 still needs live embeddings |

---

## 7. Risk Register

| Risk | Severity | Status | Mitigation |
| --- | --- | --- | --- |
| Keys exposed in Git history | Critical | Open | Rotate; ADR-008 defers history purge |
| Untracked user work overwritten | High | Mitigated | Committed deliberately |
| Evaluation too small | High | Open | Expand in M4/M9; E-00 baseline recorded |
| Provider 503/504 instability | High | Open | Bounded retries, honest unverified state, re-run |
| State lost on restart | High | Open | M7 checkpointer |
| Hallucinated citations | High | Open | Citation contract + eval |
| Scope explosion | Medium | Open | One milestone + gates |
| Provider lock-in | Medium | Open | Interfaces + adapters |
| Cost/latency surprises | Medium | Open | Baseline + budgets |
| Documentation drift | Medium | Mitigated | M0 reconciliation; doc health table |
| Framework churn | Medium | Mitigated | E-02 evidence + ADR-010 keep LangGraph |
| Review-gate backlog (G0–G2) | Medium | Open | Owner deferred G1/G2 on 2026-12-12; G3 approved; G0 key rotation unconfirmed |
| M4 live evidence blocked | High | Open | Keys unrotated; E-04/E-05/E-06 not run; offline fake-embedding results excluded from quality claims |
| Gold-set labels provisional | Medium | Open | Owner review required before `rag-gold-v1` freeze |
| Citation correctness | High | Open | Citation contract + SSE tests; live citation audit blocked until rotation |
| pgvector fallback hides primary failure | Medium | Mitigated | Fallback is explicit (`faiss-fallback`), never silent |

---

## 8. Open Questions

1. Which auth/SSO provider should the demo use?
2. Is multi-tenancy required, or role-based access only?
3. Which cloud region/data-residency constraints apply?
4. Are Neo4j and Redis expected in the demo environment?
5. What are the target p95 latency and cost per task?
6. Which additional document sources are in scope?
7. Which actions require human approval?
8. What retention period applies to conversations/traces?
9. Should the legacy UI remain at `/legacy` after React parity?
10. Is Git history rewriting approved?

---

## 9. Document Health

| Document | Status | Next update |
| --- | --- | --- |
| `REPOSITORY_AUDIT.md` | Complete | After M0 live baseline |
| `LEARNING_ROADMAP.md` | Approved | After G0 sign-off |
| `REQUIREMENTS_CHECKLIST.md` | Living | Every milestone |
| `CONCEPTS.md` | Baseline | After each experiment |
| `ARCHITECTURE.md` | Updated for M4 implemented path | After G4 default-backend decision |
| `HANDS_ON.md` | Draft + M3/M4 run instructions | After each lab |
| `EXPERIMENTS.md` | E-00–E-03 recorded; E-04–E-06 blocked; M4 offline validation noted | After live experiments |
| `docs/M4_RAG_DESIGN.md` | Approved + implemented; G4 pending | After G4 review |
| `docs/M13_INTEGRATION_BENCHMARK.md` | Complete for offline evidence; live demo pending | After credentialed run |
| `reports/m13_integration_2026-12-13.json` | Offline gate passed; not quality evidence | Regenerate after live run |
| `DEBUGGING.md` | Baseline | After every fixed bug |
| `INTERVIEW_QUESTIONS.md` | Baseline | After each milestone |
| `PROGRESS.md` | Living | Every session |
| `docs/API_CONTRACT.md` | Frozen v1.4 (public projection, KB evidence) | Additive changes only |

---

## 10. Session Log

### 2026-12-11 — Phase 0

- Inspected the repository and verified the baseline (`66 passed, 2 skipped`).
- Found tracked secrets, `.venv`, caches, and demo DB.
- Created the audit, roadmap, checklist, concept book, architecture, labs, experiments, debugging, interview, and progress docs.
- Added `.gitignore` and `.env.example`.
- Untracked generated/secrets files and pushed cleanup (`adfe2478`).
- **Did not start implementation.**

### 2026-12-11 — M0 implementation

- Recorded user approval to begin implementation.
- Verified Git hygiene and ran a current-tree secret scan.
- Recorded ADR-008 (rotate keys, defer history rewrite) and ADR-009 (telemetry).
- Upgraded the local test environment with FastAPI/Uvicorn and confirmed
  `72 passed, 2 skipped`.
- Ran live Gemini/FAISS integration checks: `2 passed`.
- Captured E-00: 1/3 regression cases passed, 415.7 s, 38,542 tokens;
  two provider-outage failures are recorded honestly.
- Added `support_agent/observability.py`, correlation IDs, token/latency logs,
  regression metrics, and `--json-out`.
- Created `docs/API_CONTRACT.md` and linked all NEXUS docs from `README.md`.
- Reconciled stale test-count/branch claims in existing docs.
- Remaining blocker: owner key rotation (M0-01/HYG-02) before G0 sign-off.

### 2026-12-11 — M1 fundamentals

- Added `labs/m1_fundamentals.py` (offline and live modes) and
  `tests/test_m1_lab.py`.
- Ran E-01 on five synthetic VPN extraction cases with
  `gemini-3.5-flash-lite`: zero-shot 4/5, few-shot 5/5, schema-constrained 5/5.
- Recorded token counts (10–22 Gemini tokens), an embedding ranking sanity
  check, and the limitations in `EXPERIMENTS.md` and `CONCEPTS.md`.
- Added the deterministic-vs-autonomous decision table and the
  “not a chatbot” walkthrough.
- Deterministic suite: `77 passed, 2 skipped`; `ruff check .` clean.
- Remaining: owner M1 practice, G1 review, and the M0 key rotation.

### 2026-12-11 — M2 framework comparison

- Added `experiments/frameworks/task_contract.py` (`m2-v1`) with three frozen
  VPN cases, deterministic retrieval/routing, typed results, and validation.
- Implemented the contract in LangGraph (`langgraph_parity.py`), Pydantic AI
  (`pydantic_ai_parity.py`, deterministic `FunctionModel`), and LlamaIndex
  Workflows (`llama_index_parity.py`, events + `FunctionTool`).
- All three passed 3/3 cases; runtime overhead was 3.09 ms, 23.29 ms, and
  12.27 ms respectively, with 112–164 implementation LOC.
- Installed and import-tested OpenAI Agents, Google ADK, CrewAI, and Microsoft
  Agent Framework in isolated Python 3.12 venvs; footprints ranged from 64 MB
  to 742 MB.
- Wrote the seven-framework weighted matrix and evidence notes in
  `experiments/frameworks/README.md`; recorded E-02.
- Recorded ADR-010: keep LangGraph; no rewrite without a demonstrated blocker.
- Deterministic suite: `82 passed, 4 skipped`; `ruff check .` clean.
- Remaining: G2 review, plus the still-open G0 key rotation and G1 review.

### 2026-12-11 — M3 agent hardening + React shell

- Added `support_agent/tool_contract.py`: typed tool results, read-only vs
  side-effect policy, bounded timeouts, one retry for transient read-only
  failures, and a stable error taxonomy.
- Kept the existing consent, duplicate-prevention, and graph behavior unchanged.
- Added `support_agent/activity.py` and emitted versioned `activity` arrays on
  every SSE event alongside the existing `timeline`.
- Added `tests/test_tool_contract.py`, `tests/test_activity.py`, and an SSE
  activity contract test. Full suite: `97 passed, 4 skipped`; ruff clean.
- Built the React 19 + TypeScript + Vite client in `frontend/`:
  - typed API models, SSE parser, and defensive normalization;
  - `useChat` session bootstrap, history restore, streaming state, abort/retry,
    conversation list, demo mode, and error handling;
  - safe Markdown, friendly activity timeline, tool cards, plan view, citation
    placeholders, verification badges, responsive sidebar/composer, and welcome
    examples;
  - custom design tokens and responsive CSS; no Tailwind dependency.
- `npm run lint` clean; `npm run build` passed (35 modules; 82.08 kB gzip JS).
- Browser smoke: 390/1440 layouts, live turn verified 100/100, 4 activity steps,
  1 tool card, network abort + retry, reload history, new conversation, and demo
  toggle; no browser errors.
- Kept the vanilla `web/` UI unchanged as the fallback and recorded E-03 partial
  parity in `EXPERIMENTS.md` plus `reports/m3_ui_parity_2026-12-11.json`.
- Remaining: G3 review; citations/approvals/durable history/accessibility audit
  are later milestones. G0 key rotation, G1, and G2 reviews are still pending.

### 2026-12-12 — G3 approval + M4 design

- Owner approved G3 as recorded (M3 tool/activity contracts, React opt-in
  preview, E-03 partial scope).
- Owner deferred G1 and G2 until the existing evidence is reviewed and validated.
- Key-rotation status remains unresolved: the owner reply used the placeholder
  `[Rotated / Not yet]`. Live-provider evidence stays marked unverified until
  confirmed.
- Owner approved the M4 constraints: Docker Compose PostgreSQL + pgvector,
  existing PDF + synthetic Markdown/HTML corpus, existing Gemini embedding
  configuration with a capped live experiment, dependencies allowed, FAISS
  fallback retained, secrets only in `.env`.
- Wrote `docs/M4_RAG_DESIGN.md` (draft) covering ingestion, chunking, embeddings,
  pgvector schema, retrieval, citations, API/UI changes, security, failure
  handling, E-04/E-05/E-06, tests, and acceptance.
- Updated E-04/E-05/E-06 in `EXPERIMENTS.md` as designed-but-not-run.
- **No M4 implementation started.** No schema, compose service, dependency, or
  corpus file was added. Work stops for design approval.

### 2026-12-12 — M4 implementation (offline)

- Recorded owner approval of the M4 design, corpus, provisional 30-case gold
  set, 1,536-dimensional candidate embeddings, citation cards, and FAISS default.
- Implemented `support_agent/rag/`, the `m4-corpus-v1` manifest and 8 synthetic
  Markdown/HTML documents, migrations, Docker Compose pgvector, ingestion CLI,
  retrieval adapters with FAISS fallback, citations, and the artifact-aware KB
  tool.
- Added structured citations to the SSE tool/final payloads and stored history;
  updated the vanilla and React clients to render source cards.
- Extended the API contract additively to v1.2.
- Started Docker Compose PostgreSQL + pgvector; created `nexus_test`; fixed
  first-run extension-schema/search-path, cached-vector, and ACL test issues.
- Ingested the corpus offline with fake embeddings: 9 documents, 96 chunks,
  14,523 estimated tokens, 0 errors; report committed under `reports/ingestion/`.
- Verified pgvector migration/health and ACL round trip; employee-only search
  excluded the restricted admin runbook.
- Full suite: `131 passed, 4 skipped` with `TEST_DATABASE_URL`;
  `129 passed, 6 skipped` without it; ruff and React lint/build clean.
- **No live provider calls.** E-04/E-05/E-06 remain blocked until key rotation;
  gold labels remain provisional. Work stops for G4 evidence review; M5 not
  started.

### 2026-12-13 — Full roadmap implementation (M5–M13, offline)

- The owner authorized the full roadmap. Work proceeded autonomously and
  additively; P0-1/P0-2/P0-3 and the compiled agent remain unchanged.
- Added advanced RAG (`support_agent/rag/advanced.py`) with BM25, hybrid RRF,
  rerank, rewrite/decomposition, sentence window, auto-merge, compression,
  GraphRAG/KAG, CAG, and deterministic agentic routing. Every stage re-checks
  tenant/ACL access.
- Added `support_agent/platform/`: provider abstraction/routing with
  Gemini/Bedrock/Azure/Vertex adapters (offline-gated), tool registry + MCP,
  exact-match approvals, scoped durable memory, guardrails/DLP, audit,
  multi-agent orchestration, evaluation, and composition.
- Added platform endpoints (catalog, evaluation, approvals, audit, memory, MCP,
  readiness) with rate limiting and admin authorization.
- Added the React **Platform console**, API client/types, and responsive styles.
- Added offline evaluation metrics + CI gate, performance benchmark, secret
  scanner, Dockerfiles, nginx config, Compose API/web services, and CI workflow.
- Added `docs/PLATFORM_MODULES.md`, `docs/DEPLOYMENT.md`,
  `docs/SECURITY_GOVERNANCE.md`, and `docs/EVALUATION_AND_PERFORMANCE.md`.
- Results: `277 passed, 6 skipped`; Ruff clean; React lint/Vitest/build clean;
  secret scan clean (170 files); evaluation gate passed; M10 report recorded.
- **No live provider, pgvector, LangSmith, Cloud Run, or GPU call was made.**
  Remaining blockers are credentials, infrastructure, and owner approvals.

### 2026-12-13 — M13 integration, demo, and benchmark (offline)

- Added `experiments/m13/retrieval.py`: corpus loading, deterministic dense-hash
  and BM25 baselines, hybrid/rewrite/agentic/graph variants, and the cached
  scenario retriever. Every variant applies the real tenant/ACL contract.
- Added `experiments/m13/scenarios.py`: seven scenarios that drive the real
  compiled graph and FastAPI/SSE adapter, with scripted LLM responses, a fresh
  SQLite database per scenario, and assertions on public payloads plus database
  state.
- Added `experiments/m13/benchmark.py`: M9 quality gate, retrieval comparison,
  M10 performance aggregation, demo/reliability summary, final gate, CLI, and
  JSON report.
- Results: 7/7 scenarios; 10 tool calls, 1 expected pre-consent block, 0
  duplicate/failed tools, 12 citations; no ACL leakage, consent bypass, or false
  verified response. NEXUS recall@5 0.7407 vs dense 0.5926 (delta +0.1481);
  BM25 0.7778 on the keyword-heavy provisional corpus. Gate passed.
- Added `tests/test_m13_integration.py`; full suite `282 passed, 6 skipped`;
  Ruff clean. Added the CI M13 gate (`--skip-perf --check`).
- Recorded `reports/m13_integration_2026-12-13.json` and
  `docs/M13_INTEGRATION_BENCHMARK.md`, explicitly marked
  `quality_evidence: false`.
- **No live Gemini, embedding, pgvector, LangSmith, Cloud Run, or GPU call was
  made.** Live seven-scenario demo and credentialed quality runs remain blocked.
  Owner gate sign-offs (G0–G2, G4–G12, GF) remain outstanding.

### 2026-12-14 — working-product stabilization

- Added graph HITL approval projection to the public boundary and the vanilla
  UI: approval cards, admin approve/reject with reason, pending approval
  restoration, composer locking, and safe error handling.
- Added `NEXUS_HITL_TOOLS` so ticket creation can require admin approval; the
  default remains consent-guarded ticket creation without extra approval.
- Added guardrail rejection at `/api/chat`, untrusted retrieved-context markers,
  prompt version `2026-12-03.v3`, and optional access-scoped retrieval caching
  (`NEXUS_RAG_CACHE`, disabled by default).
- Added a loopback-only local development identity fallback; OIDC and
  `RETRIEVAL_*` take precedence, and non-loopback binds remain fail-closed.
- Verified locally: health/ready/UI/session, one live Gemini VPN query with
  FAISS and 4 citations (verified, score 100), and a live
  `create_support_ticket` approval pause plus admin rejection resume.
- Validation: `366 passed, 4 skipped` with `TEST_DATABASE_URL` (`364 passed,
  6 skipped` offline); Ruff clean; vanilla contract 10 passed; JS syntax checks
  clean; frontend lint/test/build clean; Compose config valid and local pgvector
  tests pass.
- No commit, push, deploy, credential rotation, or enterprise SSO integration
  was performed.

---

## 11. Approval

| Item | Status |
| --- | --- |
| Roadmap approved | Approved 2026-12-11 |
| Checklist approved | Approved 2026-12-11 |
| Milestone order approved | Approved 2026-12-11 |
| M0 scope approved | Approved 2026-12-11 |
| Permission to implement | **Granted 2026-12-11** |
| G0 sign-off | Conditional: all M0 work complete except owner key rotation |
| M1 lab continuation | Authorized 2026-12-11 (practice remains optional) |
| M2 start | Authorized 2026-12-11 (“proceed”) |
| M3 implementation | React shell + agent hardening implemented 2026-12-11 |
| G1 sign-off | **Deferred by owner 2026-12-12 pending evidence review** |
| G2 sign-off | **Deferred by owner 2026-12-12 pending evidence review** |
| G3 sign-off | **Approved 2026-12-12 as recorded** |
| M4 constraints | Approved 2026-12-12 (Compose/pgvector, corpus, embeddings, dependencies, secrets, design-first) |
| M4 design and experiment plan | **Approved 2026-12-12** |
| M4 implementation | Completed offline 2026-12-12; live experiments blocked |
| G4 remediation P0-1 | **Complete 2026-12-12; owner review pending** |
| G4 remediation P0-2 | **Complete 2026-12-12; owner review pending** |
| G4 remediation P0-3 | **Complete 2026-12-13; owner review pending** |
| G4 sign-off | **Pending evidence review** |
| Full roadmap authorization | **Granted 2026-12-13 by the owner request** |
| M5–M13 offline implementation | **Implemented 2026-12-13; gate signatures pending** |
| M13 offline integration + benchmark | **Complete 2026-12-13; GF/live demo pending** |

**Stop point:** M3 is approved at G3. M4 is implemented and offline-validated,
and G4 remediation P0-1/P0-2/P0-3 are complete. On 2026-12-13 the owner
authorized the full roadmap; M5–M13 capabilities were implemented additively and
recorded above. M13 now has a passing offline integration/demo gate, but this is
not live quality or deployment evidence. G4 and later gate sign-offs, live
E-04/E-05/E-06, a browser seven-scenario demo, LangSmith, Cloud Run deployment,
GPU benchmarks, and owner key rotation remain outstanding.
No secret values are recorded here.
