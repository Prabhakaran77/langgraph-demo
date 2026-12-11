# NEXUS Progress Dashboard

- **Last updated:** 2026-12-12
- **Current phase:** Phase 0/M4 — RAG design (design review pending)
- **Implementation status:** **in progress** (M3 approved at G3; M4 design drafted; no M4 implementation)
- **Current milestone:** M4 design review; G1/G2 deferred by owner; G0 key rotation unconfirmed
- **M4 design:** `docs/M4_RAG_DESIGN.md` (draft for approval; no runtime changes)
- **Branch:** `latest`
- **Baseline tests:** `97 passed, 4 skipped`
- **Frontend checks:** `npm run lint` clean; `npm run build` passed
- **Repository cleanup commit:** `adfe2478` (pushed to `origin/latest`)
- **Approval:** user requested implementation start on 2026-12-11; M0 scope approved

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
| Experiment register | Draft complete + E-00–E-03 results; M4 plan designed | `EXPERIMENTS.md` |
| Debugging runbooks | Draft complete | `DEBUGGING.md` |
| Interview bank | Draft complete | `INTERVIEW_QUESTIONS.md` |
| Git hygiene | Complete | Secrets/venv/caches/db untracked and ignored |
| Secret rotation | **Blocked on user** | Keys were previously tracked; ADR-008 |
| Live Gemini verification | Complete (current credentials) | `2 passed` live integration run; see E-00 |
| LangSmith verification | Deferred to M9 | No live key/project |
| API/SSE contract | Complete | `docs/API_CONTRACT.md` |
| Structured turn telemetry | Complete | `support_agent/observability.py`; `97 passed, 4 skipped` |
| Framework comparison | Complete (G2 deferred) | E-02; `experiments/frameworks/`; ADR-010 |
| Typed tool contract | Complete | `support_agent/tool_contract.py`; retry/timeout/error taxonomy tests |
| Activity event contract | Complete | `support_agent/activity.py`; SSE `activity`; contract tests |
| React/TypeScript shell | Complete (G3 approved) | `frontend/`; lint/build clean; E-03 partial browser smoke |
| UI stream/history/error parity | Partial | Stream, history, retry, responsive verified; citations/approvals durable history remain |
| M4 RAG design | Draft for approval | `docs/M4_RAG_DESIGN.md`; no implementation |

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
| M4 RAG fundamentals + pgvector | Design review pending | G4 | `docs/M4_RAG_DESIGN.md`; no implementation |
| M5 Advanced RAG | Not started | G5 | — |
| M6 Agentic RAG | Not started | G6 | — |
| M7 MCP + HITL + durable memory | Not started | G7 | — |
| M8 Multi-agent | Not started | G8 | — |
| M9 Evaluation + LangSmith | Not started | G9 | — |
| M10 Performance | Not started | G10 | — |
| M11 Backend + cloud | Not started | G11 | — |
| M12 Security + readiness | Not started | G12 | — |
| M13 Integration + benchmark | Not started | GF | — |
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
- [ ] Full accessibility audit, citations, approval cards, durable history, and
  automatic stream resume remain for U2/U3/M4/M7.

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

### M4 design review

- [x] Explain the M4 RAG concepts and constraints.
- [x] Draft the architecture, data model, citation contract, and failure handling.
- [x] Draft the E-04/E-05/E-06 experiment plan with a token/cost cap.
- [ ] Owner reviews and approves `docs/M4_RAG_DESIGN.md`.
- [ ] Resolve the key-rotation status and corpus/gold-set questions.
- [ ] Only after approval: implement the M4 sequence in the design document.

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
| D-004 | Postgres + pgvector at M4 | Proposed | Relational metadata + vectors + ACLs |
| D-005 | Durable checkpointer at M7 | Proposed | Restart-safe state and approvals |
| D-006 | Redis only when measured | Proposed | Avoid complexity without evidence |
| D-007 | Neo4j only for GraphRAG/KAG experiment | Proposed | Optional capability |
| D-008 | Minimal evaluation in M0/M4, full eval in M9 | Accepted | Cannot compare RAG changes without metrics |
| D-009 | Security as a cross-cutting track | Accepted | Secrets/tools/ACL cannot wait until the end |
| D-010 | No next milestone without confirmation | Active | User requirement |
| D-011 | Rotate keys; do not rewrite Git history in M0 | Accepted | ADR-008; avoids uncoordinated force-push |
| D-012 | Correlation IDs + JSON turn telemetry | Accepted | ADR-009; joins HTTP, trace, eval, and logs |
| D-013 | Keep LangGraph after M2 comparison | Accepted | ADR-010; highest weighted score and existing graph investment |
| D-014 | M4 uses 1,536-dim Gemini embeddings with pgvector, FAISS fallback | Proposed | HNSW `vector` limit is 2,000; E-06 must confirm quality; G4 decides default |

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
| M4 design approval pending | Medium | Open | No implementation until design/experiment plan is approved |
| Citation correctness | High | Open | M4 citation contract + manual audit; never fabricate sources |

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
| `ARCHITECTURE.md` | Draft + ADR-008/009/010; frontend section updated | After M4 design approval/M7/M11 decisions |
| `HANDS_ON.md` | Draft + M3 run/smoke instructions | After each lab |
| `EXPERIMENTS.md` | E-00–E-03 recorded; M4 plan designed | After every experiment |
| `docs/M4_RAG_DESIGN.md` | Draft for owner approval | After design review |
| `DEBUGGING.md` | Baseline | After every fixed bug |
| `INTERVIEW_QUESTIONS.md` | Baseline | After each milestone |
| `PROGRESS.md` | Living | Every session |
| `docs/API_CONTRACT.md` | Frozen v1.1 (activity additive) | Additive changes only |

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
| M4 design approval | **Pending owner review of `docs/M4_RAG_DESIGN.md`** |

**Stop point:** M3 is approved at G3. M4 design and experiment plan are ready for
owner review. No M4 implementation may start until the design is approved. G0
remains conditionally open until the repository owner rotates the exposed keys
and re-runs the live checks; G1 and G2 are explicitly deferred. No secret values
are recorded here.
