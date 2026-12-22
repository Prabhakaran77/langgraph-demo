# Engineering Review

Date: 2026-12-22
Scope: whole repository (backend `support_agent/`, web runtime, frontend `frontend/src`).

This review followed a baseline-first process: measure, change in small steps,
re-run the complete suites, and keep only changes with zero functional
regressions.

## 1. Baseline (before changes)

| Check | Result |
| --- | --- |
| Backend `pytest` | **586 passed, 12 skipped** |
| Frontend `vitest` | **174 passed (25 files)** |
| `ruff check` | clean |
| `tsc -b` / `oxlint` | clean |
| Application startup | `web_app.py` serves on `127.0.0.1:8000`; PostgreSQL checkpointer and durable sessions enabled |

The 12 skips are environment-gated (live provider/PostgreSQL tests), not
failures.

## 2. Architecture assessment

The application is layered and already well separated:

- **Entry points** - `web_app.py` (FastAPI/SSE runtime), `tech_support_agent.py`
  (agent composition + CLI), `main.py`, `build_knowledge_base.py`,
  `ingest_corpus.py`, `init_db.py`.
- **Agent core** - `support_agent/graph.py` (planner/executor/tools/evaluator/
  correction/finalize), `prompts.py`, `state.py`, `tool_contract.py`,
  `tools.py`.
- **Retrieval** - `support_agent/rag/` (access control, FAISS/pgvector
  retrievers, chunking, loaders, agent KB, embeddings).
- **Platform** - `support_agent/platform/` (approvals, audit, checkpointing,
  idempotency, jobs, memory, metrics, OIDC, sessions, providers).
- **Studio/Inspector** - `support_agent/studio/` (RAG Studio lab, Agent
  Inspector, traces) served by `web.py`.
- **Frontend** - `frontend/src` (React shell, Inspector, RAG Studio views,
  typed API clients).

The dependency direction is sane: web → graph → tools → rag; Studio composes
rag; platform is infrastructure-only. No circular import was found during this
review.

## 3. Identified problems

| # | Problem | Evidence |
| --- | --- | --- |
| 1 | HTTP error parsing duplicated in three API clients | `readError` in `api/client.ts`, `api/studio.ts`, `api/platform.ts` |
| 2 | Error-to-message helper duplicated in four components | `errorText` in `InspectorKb`, `InspectorAgentConfig`, `InspectorTrace`, `TracingView` |
| 3 | Clipboard button duplicated | `CopyButton` in `InspectorShared`, `VectorDatabasePlayground`, `ExecutionStages` |
| 4 | Internal helpers exported without consumers | `AdminLockNotice`, `RAG_STAGES`, `effectiveNumber` |
| 5 | Very large modules concentrate several responsibilities | `studio/rag_lab.py` 4,941 lines, `studio/inspector_kb.py` 3,524, `studio/traces.py` 3,070, `web.py` 2,783 |
| 6 | Checkpoint savers duplicate query logic across dialects | `PostgresCheckpointSaver` overrides most of `SQLiteCheckpointSaver` |
| 7 | Some stores are process-local | RAG Studio uploads, agent KB restore snapshot, sessions depend on configuration |
| 8 | Agent configuration is deployment-global | `agent_config.db`; access controlled by admin ACL |
| 9 | Missing direct unit tests for `studio/chunk_content.py` | Only exercised through API tests |
| 10 | `psycopg[pool]` extra is not imported anywhere | no `psycopg_pool` usage |

No `TODO`/`FIXME` markers remain in the source. The vector tables are already
well indexed (`access_fingerprint + document_id`, tenant, GIN ACL, HNSW
embedding), so no database index change was justified.

## 4. Changes implemented in this pass

Low-risk, evidence-backed only:

1. **Shared API error parser** - new `frontend/src/api/errors.ts`; the three
   clients keep their status-specific messages via a small override map.
2. **Shared `errorText` helper** - moved to `frontend/src/lib/format.ts`; four
   duplicate local copies removed.
3. **Shared `CopyButton`** - new `frontend/src/components/studio/CopyButton.tsx`
   with the clipboard fallback; `InspectorShared` re-exports it and
   `VectorDatabasePlayground` uses it. `ExecutionStages` keeps its specialised
   button (different class and disabled/title semantics).
4. **API-surface tightening** - removed unnecessary `export` from helpers used
   only inside their own module.
5. **Configuration timestamp consistency** - `AgentConfigStore.save()` now
   returns the same `created_at` value it persisted.
6. **Coverage** - new `tests/test_chunk_content.py` (7 tests) for raw-content
   preservation, formatted/Markdown views, diagnostics, cleaning determinism,
   option validation, and opt-in review options; new `CopyButton` render test.

### Files modified

- `frontend/src/api/errors.ts` (new)
- `frontend/src/api/client.ts`, `api/studio.ts`, `api/platform.ts`
- `frontend/src/lib/format.ts`
- `frontend/src/components/studio/CopyButton.tsx` (new) + test
- `frontend/src/components/studio/VectorDatabasePlayground.tsx`
- `frontend/src/components/inspector/InspectorShared.tsx`
- `frontend/src/components/inspector/InspectorKb.tsx`,
  `InspectorTrace.tsx`, `InspectorAgentConfig.tsx`
- `frontend/src/components/studio/TracingView.tsx`,
  `StudioUi.tsx`, `ragStages.ts`, `chunkingExplanation.ts`
- `support_agent/agent_config.py`
- `tests/test_chunk_content.py` (new)

## 5. Performance

No performance change is claimed. Profiling evidence was not collected, and the
existing hot paths (FAISS search, pgvector HNSW indexes, bounded upload stores)
show no measured bottleneck. Per the project rules, no speculative caching or
async conversion was introduced.

## 6. Test results (after changes)

| Check | Before | After |
| --- | --- | --- |
| Backend `pytest` | 586 passed, 12 skipped | **593 passed, 12 skipped** |
| Frontend `vitest` | 174 passed (25 files) | **176 passed (26 files)** |
| `ruff check` | clean | **clean** |
| `tsc -b` / `oxlint` | clean | **clean** |

No test was deleted or weakened. The additional passes are new tests only; the
same 12 environment-gated tests are skipped.

## 7. Existing failures and unresolved issues

- None known in the default environment. Live-provider and real-PostgreSQL tests
  remain skipped unless their environment variables are configured.
- The knowledge-base index may log a "stale" warning when the manifest changed;
  this is advisory and does not break chat.

## 8. Remaining technical debt

- Module size: `studio/rag_lab.py`, `studio/inspector_kb.py`, `studio/traces.py`,
  `web.py`, `graph.py` mix several concerns. Splitting them safely requires
  dedicated refactors with focused regression suites.
- `PostgresCheckpointSaver` duplicates most query code from the SQLite saver;
  a dialect-level abstraction would remove ~300 lines but is higher risk.
- RAG Studio uploads and parts of the agent KB are process-local unless their
  snapshots are configured; a deployment-level persistence review is pending.
- Agent configuration is global per deployment, not per tenant/user.
- There is no React DOM testing environment (tests are SSR/pure logic only);
  interaction tests would require `@testing-library/react` + `jsdom`.
- `getStudioExperiment` and the knowledge list/delete client functions are
  currently unused UI surface but are kept as intentional API-client methods.

## 9. Technology-stack assessment (recommendations only - NOT applied)

Per the project rules, nothing below was changed. Each item awaits explicit
approval.

| Technology | Purpose | Assessment | Recommendation |
| --- | --- | --- | --- |
| `psycopg[binary,pool]` | PostgreSQL driver | `psycopg_pool` is never imported | Consider `psycopg[binary]` only; low impact, low risk |
| `langchain-community` | FAISS vectorstore, legacy loaders | Upstream sunset deprecation warning | Keep now; plan migration to a dedicated FAISS integration when released |
| `langchain-openai` | OpenAI-compatible embeddings adapter | Used by `embeddings.py` / `faiss_index.py` | Keep; it is the only adapter for OpenAI-compatible endpoints |
| `langsmith` | Optional tracing | Imported directly by tracing/infrastructure | Keep; tracing is optional and env-gated |
| `langchain-google-genai` | Gemini chat/embeddings | Core provider | Keep |
| `faiss-cpu` | Vector index | Core retrieval | Keep |
| `pgvector` + `psycopg` | Persistent vectors | Core storage | Keep |
| `pypdf`, `beautifulsoup4`, `PyYAML` | Loaders/manifest | All used | Keep |
| Frontend `vitest` + `oxlint` + `tsc` | Testing/lint/typing | No overlap | Keep; optionally add `@testing-library/react` + `jsdom` for interaction tests (addition, not removal) |

No dependency was found that can be removed with a justified functional gain
except the unused `pool` extra, and even that is cosmetic.

## 10. Risks and future opportunities

- Any further refactor of the large Studio modules should be done one module at
  a time with the full suite as a gate.
- A per-tenant agent configuration table would extend the platform without
  changing the current single-profile behaviour.
- Adding a DOM test environment would let the Agent/Chunk Explorer interactions
  be covered directly.
