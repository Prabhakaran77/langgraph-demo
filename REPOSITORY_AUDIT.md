# NEXUS Repository Audit

- **Audit date:** 2026-12-11
- **Repository:** `/Users/pvks/PycharmProjects/langgraph-demo`
- **Branch:** `latest`
- **Mode:** read-only inspection; no source code changed
- **Baseline test command:** `.venv/bin/pytest -o addopts='' -q`
- **Baseline result:** `66 passed, 2 skipped in 1.19s`
- **Python:** 3.12.15
- **Purpose of this audit:** establish the real starting point before the NEXUS roadmap is approved.

> This audit distinguishes **verified code behavior** from **claims in existing documentation**. Where they disagree, code and tests win. The existing `README.md` and `IMPLEMENTATION_STATUS.md` are not treated as authoritative.

> **Post-audit remediation (2026-12-12):** the tracked `.env`, `.venv`, IDE,
> cache, bytecode, and demo-DB findings were remediated in `adfe2478`; `.gitignore`
> and `.env.example` are present. M3 added typed tool/activity contracts and the
> React shell; M4 added multi-source ingestion, optional pgvector, and citations.
> The current suite is `129 passed, 6 skipped` (`131 passed, 4 skipped` with
> `TEST_DATABASE_URL`). Key rotation remains an owner action (ADR-008). See
> `PROGRESS.md` and `REQUIREMENTS_CHECKLIST.md` for current evidence.

---

## 1. Executive Summary

The repository is a working, well-structured **single-agent VPN support demo**, not an empty starter. It already contains:

- a compiled LangGraph workflow with planner, executor, tools, LLM judge, correction/replanning, and finalize nodes;
- Gemini chat + embedding integration, FAISS retrieval, SQLite tools, consent and idempotency guards;
- a FastAPI/SSE adapter and a functioning vanilla HTML/CSS/JS chat UI (untracked work);
- a deterministic test suite with scripted LLMs (`66 passed, 2 skipped`).

It is **not yet NEXUS**. Major gaps are:

- no React + TypeScript frontend, no true token streaming, no source citations/provenance;
- no durable checkpointer, authentication, ACLs, Postgres/pgvector, Redis, Neo4j, Docker, CI/CD, or cloud deployment;
- only one small knowledge-base PDF and three regression cases;
- no MCP, HITL approval interrupts, multi-agent orchestration, systematic evaluation suite, or performance work;
- critical repository hygiene problems: `.env` and the entire `.venv` are tracked in Git.

The existing agent should be preserved and evolved incrementally. The fastest path is **not** a rewrite: stabilize the repository, keep the current agent + API as the compatibility baseline, then build a React/TypeScript client against the existing SSE contract before replacing the default UI.

---

## 2. Audit Method

Evidence was gathered by:

1. Reading the project documentation and source modules.
2. Inspecting the graph, state, tools, prompts, database layer, web adapter, UI, tests, and configuration.
3. Running the deterministic test suite with project addopts disabled.
4. Comparing the repository against every requirement in the NEXUS specification.
5. Checking Git tracking status and generated artifacts.
6. Verifying every additional resource URL with an HTTP request before adding it to the roadmap.

No live Gemini, LangSmith, cloud, or external API calls were made. No code was executed against production data.

---

## 3. Verified Current Architecture

```text
Browser / CLI
    │
    ├── CLI: tech_support_agent.py / main.py
    │       └── carry_state() between turns
    │
    └── FastAPI + SSE: web_app.py / support_agent/web.py
            └── in-memory SessionStore (6h TTL, 200 sessions, single worker)

                    ▼
          Compiled LangGraph StateGraph
          support_agent/graph.py::build_agent()

Planner ──► Executor ──► Tools ──► Executor
                │                      │
                └──── no tool calls ───┘
                           ▼
                       Evaluator (LLM judge)
                         │            │
                       pass         fail + attempts left
                         │            ▼
                         │        Correction ──► Executor / Planner
                         ▼
                      Finalize ──► final_response + execution_status
```

### 3.1 Runtime components

| Layer | Current implementation | Evidence |
| --- | --- | --- |
| Orchestration | LangGraph `StateGraph`, six logical nodes | `support_agent/graph.py` |
| State | `AgentState` TypedDict + reducers + `carry_state()` | `support_agent/state.py` |
| LLM | Gemini via `langchain-google-genai` | `tech_support_agent.py` |
| Embeddings | Gemini embeddings through an OpenAI-compatible endpoint | `tech_support_agent.py` |
| Vector store | FAISS, loaded from committed `faiss_index/` | `tech_support_agent.py`, `build_knowledge_base.py` |
| Retrieval | `search_vpn_knowledge_base`, `k=4` | `support_agent/tools.py`, `tech_support_agent.py` |
| Business tools | ticket create/update, VPN check/provision | `support_agent/tools.py` |
| Persistence | SQLite tickets, VPN users, eval history, tool events | `support_agent/db.py`, `support_agent/improvement.py` |
| API | FastAPI + SSE | `support_agent/web.py` |
| UI | Vanilla HTML/CSS/JS, no build step | `web/` |
| Tests | pytest with scripted LLM fixtures | `tests/` |
| Tracing | Optional LangSmith hooks | `support_agent/tracing.py` |

### 3.2 Confirmed capabilities

- Structured `ExecutionPlan` with fallback plan.
- Dynamic tool calling and up to six executor/tool rounds.
- Deterministic consent, ticket prerequisite, turn-ordering, and idempotency guards.
- LLM-as-a-judge scoring across six dimensions with threshold and retry.
- Replanning and executor-level correction.
- Safe escalation when the judge is unavailable.
- SQLite analytics, regression harness, and prompt versioning.
- SSE events for plan, status, tool, evaluation, correction, final, and error.
- Existing UI shows a workflow timeline, tool cards, verification badge, and demo self-correction toggle.
- Session display history survives a page refresh while the server process lives.

### 3.3 Verified tests

```text
66 passed, 2 skipped
```

The two skipped tests are opt-in live integration tests. The deterministic suite uses scripted models and does not call Gemini. The suite covers graph routing, planning, tool policy, consent, self-correction, evaluation feedback, improvement analytics, tracing no-ops, regression handling, and the web adapter.

---

## 4. Gap Analysis Against NEXUS

Legend: **Existing** = works today; **Partial** = a foundation exists but does not meet the target; **Missing** = not implemented.

| Area | Status | Current state | Needed for NEXUS |
| --- | --- | --- | --- |
| Agent fundamentals | Partial | Planner/executor/judge graph | Explicit concept labs, failure taxonomy, reliability limits |
| Framework comparison | Missing | Only LangGraph/LangChain | Comparable experiments across 7 frameworks |
| Tool-using agent | Existing | Five tools, policy guards | MCP, richer tool contracts, permissions, approvals |
| RAG fundamentals | Partial | One PDF, FAISS, fixed `k=4` | Multi-source ingestion, versioning, metadata, citations |
| Advanced RAG | Missing | Dense similarity only | Chunking comparison, hybrid/BM25, rerank, query rewriting, compression |
| Agentic RAG | Missing | Single retriever tool | Query routing, decomposition, iterative retrieval, sufficiency checks |
| Memory | Partial | Process-local `carry_state()` | Durable checkpointer, thread/session store, long-term memory |
| HITL | Partial | Consent text in chat | Real approval interrupts/cards, resume, audit trail |
| Multi-agent | Missing | Single agent graph | Supervisor/specialist experiment, delegation, stopping rules |
| Evaluation | Partial | 3-case regression set, LLM judge | Curated datasets, retrieval + answer metrics, automated gates |
| Observability | Partial | Logs + optional LangSmith hooks | End-to-end traces, token/cost/latency metrics, dashboards |
| Performance | Missing | No measurements | KV/prompt cache, quantization, vLLM, concurrency, cost benchmarks |
| Backend | Partial | FastAPI + SQLite + SSE | Postgres, migrations, async jobs, retries/timeouts, auth |
| Deployment | Missing | Local only | Docker, CI/CD, Cloud Run, environments, health/readiness |
| Security | Partial | Secrets in env, consent guards | AuthN/AuthZ, ACLs, injection defenses, PII controls, audit |
| Frontend | Partial | Vanilla JS prototype | React + TypeScript, true streaming, citations, approvals, polished UX |
| Provider abstraction | Missing | Gemini-specific wiring | Model/embedding/vector/store interfaces + cloud adapters |
| Documentation | Partial | Good code-level docs | Living learning docs, experiments, decisions, progress |

---

## 5. Critical Repository Hygiene and Security Findings

These are **blockers for a clean baseline**, not optional cleanup.

### 5.1 Secrets are tracked

- `.env` exists at the repository root and is tracked by Git.
- It contains variable names `OPENAI_API_KEY` and `GEMINI_API_KEY` (values intentionally not reproduced here).
- `.gitignore` does not exist.
- `.env.example` does not exist.

**Impact:** anyone with repository access can read live credentials; history may retain them even after deletion.

**Required action before implementation:**

1. Treat both keys as compromised and rotate them.
2. Add `.gitignore` covering `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ruff_cache/`, `*.db`, `.DS_Store`, and build artifacts.
3. Add a safe `.env.example` with placeholders only.
4. Remove secrets and generated artifacts from the Git index without deleting the local working copies.
5. Decide whether to purge secrets from history; at minimum, rotate keys and document the decision.
6. Verify with `git ls-files` that no secret or environment artifact remains tracked.

### 5.2 The virtual environment is tracked

- `16,441` files under `.venv/` are tracked.
- `7,612` `__pycache__` files are tracked.
- `support_demo.db` is tracked.
- Working tree has `2,617` modified tracked files, mostly `.venv` bytecode.
- `309` untracked entries exist, including caches and the current UI work.

**Impact:** enormous diffs, noisy reviews, platform-specific binaries, accidental data commits, and slow clones.

**Required action:** untrack the environment, caches, and demo database; keep them locally; update onboarding to recreate them.

### 5.3 Existing UI/API work is untracked

The following are current, untracked user/prior work:

- `web/`
- `web_app.py`
- `support_agent/web.py`
- `tests/test_web_ui.py`

**Do not overwrite or delete these.** They are the compatibility baseline for the React migration. They should be reviewed, committed deliberately after hygiene fixes, and preserved behind a feature flag or fallback route.

### 5.4 Documentation drift

`docs/PROJECT_OVERVIEW.md` states there is a known empty-draft/executor-error guard gap. The current `evaluator_node` now computes `deterministic_failures` and includes `not deterministic_failures` in the pass condition. The claim appears stale.

**Action:** reconcile existing docs during Milestone 0. Do not repeat unverified limitations in new material.

---

## 6. What Must Be Preserved

1. Existing graph behavior and public exports.
2. Deterministic test suite (all 66 tests) at every migration step.
3. CLI entry points (`python main.py`, `python tech_support_agent.py`).
4. Current FastAPI endpoints and SSE event semantics until the React client reaches parity.
5. Existing tools, consent rules, idempotency ledger, and judge fallback behavior.
6. The untracked vanilla UI as a fallback during the React transition.
7. SQLite demo data compatibility until the Postgres migration is proven.

---

## 7. Baseline Risks

| Risk | Severity | Evidence | Mitigation |
| --- | --- | --- | --- |
| Secret exposure | Critical | tracked `.env` | Rotate keys, untrack, purge/assess history |
| Accidental data loss | High | untracked UI/API work | Review and commit deliberately; never overwrite |
| Hidden regressions | High | only 3 regression cases | Expand eval set before refactoring |
| Single-process state loss | High | no checkpointer, in-memory sessions | Add durable checkpointer in M7 |
| Hallucinated citations | High | no citation/provenance model | Citation contract + groundedness evaluation in M4/M9 |
| Tool misuse | High | prompt + guards, no auth | Permission boundaries, approvals, audit in M7/M12 |
| Cost/latency surprises | Medium | no metrics | Instrument tokens/latency/cost from M0 onward |
| Provider lock-in | Medium | Gemini-specific wiring | Provider interfaces before cloud adapters |
| Dependency drift | Medium | FAISS via sunsetting `langchain-community` | Plan migration in M4/M5 |
| Scope explosion | Medium | 13 milestones + UI | One approved milestone at a time; gates |

---

## 8. Decisions Proposed for Approval

These are recommendations, not yet implemented:

1. **Preserve the current agent and API.** Build the React/TS client against the existing SSE contract; switch `/` only after parity.
2. **Evolve as a modular monolith.** Do not split services until load, team, or deployment constraints justify it.
3. **Add Postgres + pgvector at M4.** Keep SQLite for tests and local fallback until the migration is verified.
4. **Add a durable LangGraph checkpointer at M7.** Use it for conversation and approval state; keep consent/idempotency durable too.
5. **Add Redis only when caching/session/queue needs are measured.** Do not introduce it for architecture aesthetics.
6. **Add Neo4j only for the GraphRAG/KAG experiment.** Do not make it a runtime dependency of the core support path.
7. **Move a minimal evaluation harness into M0/M4.** Full evaluation is M9, but refactoring without a baseline is unsafe. This is the one deliberate reordering of the user’s milestone list.
8. **Treat security as a cross-cutting track.** Full production readiness is M12, but auth/ACL/secrets/injection checks start in M0 and grow each milestone.
9. **Use one shared benchmark task for framework comparison.** Compare architecture and operability, not just syntax.

---

## 9. Audit Conclusion

The repository is a credible foundation with unusually good deterministic tests for a demo. The correct next step is disciplined evolution:

- fix repository hygiene and secret exposure first;
- preserve the working agent and current UI as a fallback;
- establish evaluation and observability baselines before changing retrieval or orchestration;
- introduce each new technology only when a milestone requires it.

**No implementation should begin until the roadmap and requirements checklist are reviewed and approved.**
