# Implementation Status

> **Current verified baseline (2026-12-12):** branch `latest`, Python 3.12.15,
> `129 passed, 6 skipped` with `.venv/bin/pytest -o addopts='' -q`; `131 passed,
> 4 skipped` when `TEST_DATABASE_URL` points at the local pgvector test database.
> The M0 baseline refresh, API contract, M3 tool/activity contracts, React shell,
> and M4 RAG/pgvector implementation are recorded in `PROGRESS.md`,
> `EXPERIMENTS.md`, and `docs/API_CONTRACT.md`. Live-provider evidence remains
> **unverified** until the exposed keys are rotated. The narrative below retains
> its original audit date and is updated where a claim is still used as evidence.

Audit date: 2026-12-01  
Branch audited/completed: `enhancements` (working tree; no commit or push performed)  
Baseline found: a substantial planner/executor/evaluator/correction graph existed,
but `main.py` was empty, secrets and generated artifacts were tracked, the judge
fallback could falsely PASS, several failure/state tests were missing, and the
README/configuration were not fully aligned with the code.

Status legend:

- **COMPLETE** — implemented and validated by executed tests/checks.
- **PARTIAL** — implemented but with a documented limitation or incomplete
  enforcement.
- **MISSING** — not implemented.
- **UNVERIFIED** — code exists but could not be exercised against the real
  external service in this environment.
- **BROKEN** — known incorrect behaviour (none remain in the core graph).

## 1. Planning and execution

| Requirement | Status | Evidence / files | Remaining work | Validation |
| --- | --- | --- | --- | --- |
| Structured planning with goal, ordered tasks, tool hints, `requires_tools` | COMPLETE | `support_agent/graph.py::build_agent.planner_node`, `ExecutionPlan`, `PlanTask`; `support_agent/prompts.py::PLANNER_SYSTEM_PROMPT` | None | `tests/test_planning_and_execution.py`, `tests/test_failures_state_and_edge_cases.py` |
| Planner structured-output failure fallback | COMPLETE | `planner_node` except path; `plan_status="fallback"`; safe single-task plan | None | `test_planner_malformed_output_uses_fallback_and_handles_empty_request` |
| Dynamic tool selection and execution | COMPLETE | `executor_node` uses `bind_tools`; `tools_node` dispatches from the live `tool_registry` | None | `test_planner_executes_rag_tool_then_passes_evaluation`, `test_multiple_tool_rounds_in_one_turn` |
| Multiple execution rounds | COMPLETE | `executor → tools → executor`; `route_after_executor`; `max_tool_iterations` | None | `test_multiple_tool_rounds_in_one_turn`; live E2E run |
| Tool output/failure handling | COMPLETE | `tools_node` records `tool_results`, `tool_failures`, `ToolMessage(status=...)`; exceptions become `ERROR:` results | None | `test_tool_failure_is_reported_and_correction_can_recover`, `test_existing_tools_still_work_and_are_idempotent` |
| Missing/incomplete tool-result correction | COMPLETE | Evaluator receives `current_turn_tool_results`/failures; correction retries executor | None | `test_missing_tool_result_triggers_executor_correction` |
| Avoid unnecessary/repeated tool calls | PARTIAL | Max-round limit, turn-scoped idempotency ledger, planner prompt forbids repeats | No hard per-step enforcement that every `tool_hint` is followed or that no extra tool is used | `test_duplicate_*`, multiple-round tests |
| Executor follows planner intent | PARTIAL | Plan/tool hints are injected into `EXECUTOR_SYSTEM_PROMPT` context | Adherence is prompt-guided; not machine-enforced | `test_evaluator_receives_execution_evidence`; live E2E |

## 2. Evaluation and correction

| Requirement | Status | Evidence / files | Remaining work | Validation |
| --- | --- | --- | --- | --- |
| LLM-as-a-Judge with structured output | COMPLETE | `evaluator_node`, `EvaluationResult`, `JUDGE_SYSTEM_PROMPT` | None | Live E2E returned `verified`; mocked pass/fail tests |
| Judge considers correctness, completeness, execution results, RAG context | COMPLETE | Evaluation context includes plan, conversation, tool results/failures, retrieved context, completed operations, pending consent, draft | None | `test_evaluator_receives_execution_evidence` |
| Threshold enforcement | COMPLETE | `evaluation_threshold` forces `passed=false` below 80 | None | `test_threshold_overrides_judge_pass_flag_and_escalates` |
| Correction after failure | COMPLETE | `correction_node`, `route_after_evaluation` | None | `test_failed_evaluation_triggers_executor_correction_then_passes` |
| Replanning when strategy is wrong | COMPLETE | `needs_replan` / plan keywords route to planner; `replan_count` | None | `test_planning_issue_routes_correction_through_planner`, `test_replanning_after_tool_execution_failure` |
| Successful correction leads to PASS | COMPLETE | Correction removes rejected draft and re-executes; judge re-evaluates | None | Same correction tests |
| Retry exhaustion and escalation | COMPLETE | `route_after_evaluation` finalizes at the limit; `finalize_node` returns best response + escalation note | None | `test_retry_limit_returns_best_response_and_escalates`, `test_executor_api_errors_retry_then_escalate` |
| Judge/API unavailable must not auto-PASS | COMPLETE (fixed) | `_heuristic_evaluation` now returns score 0, `passed=false`, `verification_status="unavailable"`; `route_after_evaluation` finalizes; `finalize_node` sets `execution_status="unverified"` | None | `test_judge_failure_never_passes_unverified_response`, `test_malformed_judge_output_is_marked_unverified`, `test_route_after_evaluation_unverified_goes_straight_to_finalize` |
| Empty draft or executor error cannot PASS | COMPLETE (fixed) | Evaluator appends issues and forces `passed=false` when draft is empty or `state["error"]` is set | None | `test_executor_api_errors_retry_then_escalate`, empty-request test |
| Final response is best validated answer or escalation | COMPLETE | `finalize_node` uses last verified text, best score, or fallback; appends unverified/escalation note | None | Retry/escalation and unverified tests |

## 3. State management and persistence

| Requirement | Status | Evidence / files | Remaining work | Validation |
| --- | --- | --- | --- | --- |
| Typed state with reducers for messages/audit collections | COMPLETE | `support_agent/state.py::AgentState`, `merge_dicts`, `add_messages`, `operator.add` | None | Exercise by all graph tests |
| State propagation across nodes | COMPLETE | Nodes return deltas; reducers merge `tool_results`, `retrieved_context`, `completed_operations`, etc. | None | Multi-turn and multi-round tests |
| Conversation history/context handling | COMPLETE | `_format_conversation`, `_last_human_text`, `_human_turn_id`; planner resets per turn | None | Consent multi-turn tests, state tests |
| `carry_state` and persistent turn key | COMPLETE | `support_agent/state.py::PERSISTENT_TURN_KEYS`, `carry_state`; CLI uses it | None | `test_carry_state_keeps_turn_context_and_drops_ephemeral_fields`, `test_turn_context_requires_explicit_carry_between_invocations` |
| Durable state across application restarts | MISSING | No LangGraph checkpointer; only SQLite analytics/tickets persist | Add a checkpointer (e.g. SQLite) if durable sessions are required; thread/session ID in CLI | Test above documents that a fresh invocation restarts `current_turn=1` |
| Persistence limitation documented | COMPLETE | README “State management and persistence limitations” | Keep docs current if a checkpointer is added | Documentation review |
| Consent across restarts | MISSING | Consent lives in graph state only | Persist consent with a checkpointer/session store | Documented limitation |

## 4. Consent and safety

| Requirement | Status | Evidence / files | Remaining work | Validation |
| --- | --- | --- | --- | --- |
| Ticket requires a real user-supplied name | COMPLETE | `_guard_tool_call` + `PLACEHOLDER_NAMES` + `_name_was_provided` | None | `test_placeholder_name_is_blocked_before_ticket_creation`, `test_existing_tools_still_work_and_are_idempotent` |
| Status check requires ticket + later-turn affirmative consent | COMPLETE | `_guard_tool_call("check_vpn_user")`, `_has_affirmative_consent`, `pending_consent_turn` | None | `test_status_check_requires_affirmative_consent_in_a_later_turn` |
| Provisioning requires missing-account check + later consent | COMPLETE | `_check_found_missing_account`, `_guard_tool_call("provision_vpn_user")` | None | `test_account_provisioning_requires_missing_check_and_consent` |
| Decline clears pending consent | COMPLETE | `planner_node` clears pending on new-turn decline | None | `test_consent_decline_clears_pending_action` |
| `update_ticket` not in same turn as check/provision | COMPLETE | `_guard_tool_call("update_ticket")`, `_tool_called_this_turn` | None | Consent tests; tool tests |
| Duplicate side-effect prevention | COMPLETE (in-process) | `_operation_key`, `completed_operations` ledger, `skipped_duplicate` | Cross-process dedupe requires durable ledger | `test_duplicate_ticket_creation_is_skipped_during_correction`, `test_duplicate_ticket_update_appends_only_one_note` |
| Failures not reported as success | COMPLETE | Blocked/exception results are `BLOCKED:`/`ERROR:`; evaluator forces failure on executor error; unverified path escalates | None | Tool-failure, API-error, unverified tests |

## 5. Observability

| Requirement | Status | Evidence / files | Remaining work | Validation |
| --- | --- | --- | --- | --- |
| Optional LangSmith configuration/no-op behaviour | COMPLETE | `support_agent/tracing.py` | None | `tests/test_tracing.py` |
| Planner/executor/tool/evaluator/correction/finalize metadata | COMPLETE | `annotate_run(...)` calls in every node; `run_config` metadata | None | Code inspection; tracing tests |
| Useful application logging | COMPLETE | `LOGGER.info/warning` in all nodes; `LOG_LEVEL` in CLI | None | Test logs captured during suite; CLI smoke |
| No secret logging | COMPLETE | `_safe_error` redacts key/token/secret/authorization values; logs omit user text/tool args | None | `test_error_descriptions_redact_secret_like_values` |
| Live LangSmith trace | UNVERIFIED | No `LANGCHAIN_API_KEY` available in this environment | Run with a real LangSmith key and inspect the project | Not executed |

## 6. Repository and configuration

| Requirement | Status | Evidence / files | Remaining work | Validation |
| --- | --- | --- | --- | --- |
| `main.py` empty | COMPLETE (fixed) | `main.py` delegates to `tech_support_agent.main` | None | `printf 'quit\n' \| python main.py` exited 0 |
| `.env` tracked with non-empty keys | COMPLETE (index fixed) | `git rm --cached .env`; `.gitignore`; local file preserved | **Owner must revoke/rotate exposed keys**; history still contains the file | `git ls-files` shows no `.env`; `git check-ignore .env` |
| `.env.example` safe template | COMPLETE | `.env.example` with placeholders only | None | File review |
| Git history cleanup | MISSING — owner approval required | No history rewrite/force-push performed | Rewrite history or use provider-side revocation; requires explicit approval | Not executed intentionally |
| `.venv`/`__pycache__`/`.pyc`/`.idea` untracked | COMPLETE | `git rm -r --cached`, `.gitignore`; local copies preserved | None | `git ls-files` returns no matches |
| Generated SQLite untracked | COMPLETE | `support_demo.db` untracked/ignored; `python init_db.py` recreates it | None | `git check-ignore support_demo.db`; temp-DB init run |
| FAISS index retained intentionally | COMPLETE | `faiss_index/index.faiss`, `index.pkl` tracked; README explains | Rebuild only when the PDF changes | Live FAISS retrieval passed |
| `pyproject.toml` / requirements consistency | COMPLETE (fixed) | `pyproject.toml` mirrors pinned requirements; Python `>=3.10` matches dependency metadata; dev extras include pytest/ruff | Keep versions in sync | `uv pip install -r requirements.txt`; package metadata inspection |
| Clean install from documented setup | COMPLETE | Clean working-tree copy (no `.git`, `.venv`, DB, or tracked artifacts) + fresh Python 3.12 venv + requirements install | Re-run after future dependency/setup changes | Clean copy (pre-M1 lab): `python init_db.py`, `pytest` → 72 passed/2 skipped, `python main.py` → exit 0 |
| Static checks | COMPLETE | `pyproject.toml` ruff config (`E`, `F`, `I`; deliberate ignores) | None | `ruff check . --exclude .venv` → all checks passed |
| Byte-compilation | COMPLETE | — | None | `python -m compileall -q ...` → OK |

## 7. Test coverage matrix

| Requested validation | Status | Test |
| --- | --- | --- |
| Successful end-to-end graph execution | COMPLETE | `test_planner_executes_rag_tool_then_passes_evaluation` |
| Planner structured-output failures | COMPLETE | `test_planner_malformed_output_uses_fallback_and_handles_empty_request` |
| Tool execution success and failure | COMPLETE | `test_existing_tools_still_work_and_are_idempotent`, `test_tool_failure_is_reported_and_correction_can_recover` |
| Evaluator PASS and FAIL | COMPLETE | `test_failed_evaluation_triggers_executor_correction_then_passes`, `test_threshold_overrides_judge_pass_flag_and_escalates` |
| Judge/API unavailability | COMPLETE | `test_judge_failure_never_passes_unverified_response`, `test_malformed_judge_output_is_marked_unverified`, `test_judge_outage_after_correction_finalizes_unverified` |
| Correction followed by successful re-evaluation | COMPLETE | `test_failed_evaluation_triggers_executor_correction_then_passes` |
| Retry exhaustion and escalation | COMPLETE | `test_retry_limit_returns_best_response_and_escalates`, `test_executor_api_errors_retry_then_escalate` |
| Replanning after execution failure | COMPLETE | `test_replanning_after_tool_execution_failure`, `test_planning_issue_routes_correction_through_planner` |
| Missing/incomplete tool results | COMPLETE | `test_missing_tool_result_triggers_executor_correction` |
| Consent-required operations | COMPLETE | `test_status_check_requires_affirmative_consent_in_a_later_turn`, `test_account_provisioning_requires_missing_check_and_consent`, `test_consent_decline_clears_pending_action` |
| Duplicate side-effect prevention | COMPLETE | `test_duplicate_ticket_creation_is_skipped_during_correction`, `test_duplicate_ticket_update_appends_only_one_note` |
| Conversation state propagation | COMPLETE | Consent multi-turn tests, `test_carry_state_*` |
| State persistence limitations | COMPLETE | `test_turn_context_requires_explicit_carry_between_invocations` |
| Empty and invalid user requests | COMPLETE | Empty-request test, `test_invalid_user_request_is_answered_gracefully` |
| Graceful API errors/timeouts | COMPLETE | `test_executor_api_errors_retry_then_escalate` |
| Secret redaction | COMPLETE | `test_error_descriptions_redact_secret_like_values` |
| Live Gemini chat + FAISS retrieval | UNVERIFIED (pre-rotation) | `RUN_LIVE_TESTS=1 pytest ... tests/test_live_integrations.py` previously reported 2 passed; re-run required after key rotation |
| Live full agent run | UNVERIFIED (pre-rotation) | Earlier run completed with `gemini-3.1-flash-lite`, verified, score 100; not valid current evidence |
| M4 multi-source ingestion (offline) | COMPLETE | Fake embeddings: 9 documents, 96 chunks, 0 errors; report `reports/ingestion/ing_20261212T062209Z_77d2499c.json` |
| M4 pgvector storage/migrations/ACL | COMPLETE | `tests/test_rag_pgvector.py` 2 passed with `TEST_DATABASE_URL` |
| M4 citations in SSE/history/UI | COMPLETE | `tests/test_web_citations.py`; API contract v1.2 |
| M4 live retrieval quality (E-04/E-05/E-06) | BLOCKED | Keys not rotated; no live calls made |
| Live LangSmith trace | UNVERIFIED | No LangSmith key |
| Live regression dataset | NOT RUN (optional) | `python -m support_agent.regression` requires live API calls; deterministic harness tested |

## 8. Executed validation commands and results

| Command | Result |
| --- | --- |
| `pytest -o addopts='' -q` (M4 current) | **129 passed, 6 skipped** (skips include live/optional-framework and pgvector integration tests) |
| `TEST_DATABASE_URL=... pytest -o addopts='' -q` (M4 current) | **131 passed, 4 skipped** |
| `pytest -o addopts='' -q` (M3 baseline) | **97 passed, 4 skipped** |
| `ruff check . --exclude .venv` | **All checks passed** |
| `python -m compileall -q support_agent tests tech_support_agent.py main.py init_db.py build_knowledge_base.py` | **OK** |
| `printf 'quit\n' \| python main.py` | CLI started, model reported, exited **0** |
| `python init_db.py` against a temporary `SUPPORT_DB_PATH` | Created schema and seed users in a temp DB |
| `python -m support_agent.improvement --json` against a temp DB | Report generated successfully |
| Clean-copy install (no `.git`/`.venv`/DB) with fresh Python 3.12 venv | `init_db.py` OK; `pytest` → **72 passed, 2 skipped** (pre-M1 lab); `python main.py` → exit 0 |
| Live Gemini chat/embeddings/FAISS retrieval | Chat timed out on `gemini-3.6-flash` (504) and `gemini-3.5-flash` was overloaded (503); retrieval/embeddings **passed**; `gemini-3.1-flash-lite` chat **passed** |
| `RUN_LIVE_TESTS=1 pytest -o addopts='' -q tests/test_live_integrations.py` | **2 passed** (real Gemini chat, FAISS retrieval, full graph run) |
| Live one-turn agent run (`gemini-3.1-flash-lite`) | `execution_status=completed`, `evaluation_score=100`, `verification_status=verified`, tool `search_vpn_knowledge_base` |

The default chat model was changed from `gemini-3.6-flash` to
`gemini-3.1-flash-lite` because it was the model that completed the live
end-to-end run. `GEMINI_MODEL` and `GEMINI_THINKING_LEVEL` remain configurable.

## 9. Security issues requiring repository-owner action

1. **Revoke and rotate every credential that was present in the previously
   committed `.env`** (at minimum the Gemini key and any OpenAI key). The values
   were not printed during this work, but they existed in Git history.
2. Decide whether to rewrite Git history. This was **not** done and no force-push
   occurred. Removing `.env` from the current index does not remove historical
   commits.
3. Review any forks, CI logs, or build artifacts that may have copied the keys.
4. Do not commit the local `.env`; `.gitignore` now prevents it.

## 10. Remaining limitations / blockers

- **No durable conversation checkpointer.** State, consent, and the completed
  operation ledger reset on process restart. This is documented in the README.
- **No cross-process side-effect dedupe.** SQLite stores side effects, but the
  in-memory ledger is the dedupe authority.
- **Prompt-guided plan adherence.** The executor is instructed to follow the
  plan, but extra/missing tool calls are caught by the judge rather than a hard
  per-step guard.
- **Small regression dataset.** Three scenarios; expand before production prompt
  approval.
- **Judge fallibility.** The judge is an LLM; deterministic guards and the
  conservative unverified path mitigate but do not eliminate judge error.
- **Live LangSmith tracing unverified** due to missing credentials.
- **Live RAG experiments blocked.** E-04/E-05/E-06 require rotated Gemini keys;
  the fake-embedding ingestion/smoke is plumbing evidence only.
- **Gold-set labels provisional.** The 30 cases are not frozen until owner
  review; `labels_reviewed` is `false`.
- **pgvector is opt-in.** FAISS remains the runtime default until E-04 and G4.
- **Model availability varies.** Newer Gemini models may reject
  `thinking_level="minimal"` or be overloaded.
- **`langchain-community` is sunsetting.** The FAISS import emits a
  `DeprecationWarning`; migrating to a standalone FAISS integration package is
  pending upstream guidance.
