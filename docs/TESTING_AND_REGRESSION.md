# Testing and Regression

This document describes the actual test suite, fixtures, regression harness, live integrations, execution commands, and coverage gaps.

## Test structure

```text
tests/
├── __init__.py
├── conftest.py
├── test_planning_and_execution.py
├── test_routing.py
├── test_self_correction.py
├── test_tools_and_consent.py
├── test_failures_state_and_edge_cases.py
├── test_improvement.py
├── test_tracing.py
├── test_rag_ingestion.py
├── test_rag_metrics.py
├── test_rag_retrieval.py
├── test_rag_pgvector.py
├── test_retrieval_graph_boundary.py
├── test_retrieval_sql_policy.py
├── test_faiss_index_policy.py
├── test_web_access.py
├── test_web_citations.py
├── test_public_payloads.py
├── test_public_boundaries.py
├── test_m13_integration.py
└── test_live_integrations.py
```

`pyproject.toml` configures:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"
markers = [
  "integration: live Gemini/FAISS checks; only run with RUN_LIVE_TESTS=1",
]
```

Current result in the repository environment:

```text
282 passed, 6 skipped          # no test database (M5-M13, 2026-12-13)
194 passed, 4 skipped          # last recorded run with TEST_DATABASE_URL (pre-P0-3)
```

There are 288 collected tests total. The two opt-in live tests and two
optional-framework tests are always skipped without explicit live settings; the
two pgvector integration tests are skipped when `TEST_DATABASE_URL` is absent.

Platform and roadmap suites (all offline):

| Suite | Tests | Scope |
| --- | ---: | --- |
| `tests/test_rag_advanced.py` | 10 | BM25, hybrid RRF, rerank, rewrite/decompose, window/merge/compress, GraphRAG, CAG, agentic routing, ACL re-checks |
| `tests/test_platform.py` | 31 | Providers/routing, guardrails, audit, memory isolation, approvals, tool registry/MCP, multi-agent, evaluation |
| `tests/test_web_platform.py` | 13 | Auth/admin gates, 503, readiness, 429 limiter, MCP, approvals |
| `tests/test_eval_smoke.py` | 4 | Evaluation report and CI release gate |
| `tests/test_perf_benchmark.py` | 6 | p50/p95, cache, concurrency, cost |
| `tests/test_rag_performance_benchmark.py` | 12 | Large PDF/Markdown chunking, page boundaries, limits, cache cold/warm, repeated indexing, retrieval p50/p95 and Recall@5, JSON/CSV/Markdown exports |
| `tests/test_security_scan.py` | 5 | High-signal secret detection |
| `tests/test_m13_integration.py` | 5 | Seven-scenario demo, retrieval variants, full benchmark, gate regression |

Frontend checks:

```bash
cd frontend && npm test          # Vitest public-contract normalizers
cd frontend && npm run lint
cd frontend && npm run build
node --test web/contract.test.js # vanilla public-contract module
```

## Test categories

| Category | Files | Network/API? |
| --- | --- | --- |
| Routing/unit helpers | `test_routing.py` | No |
| Graph planning/execution | `test_planning_and_execution.py` | No (scripted LLMs) |
| Correction/retry | `test_self_correction.py` | No |
| Demo self-correction | `test_demo_self_correction.py` | No |
| Evaluation feedback | `test_evaluation_feedback.py` | No |
| Tools/consent/dedupe | `test_tools_and_consent.py` | No (temp SQLite) |
| Ticket workflow regressions | `test_ticket_workflow_regressions.py` | No (temp SQLite) |
| Failure/state/edge cases | `test_failures_state_and_edge_cases.py` | No |
| Analytics/regression harness | `test_improvement.py` | No |
| Tracing config | `test_tracing.py` | No |
| Observability/correlation IDs | `test_observability.py` | No |
| Web API/SSE contract | `test_web_ui.py` | No (scripted LLMs) |
| M4 citations in SSE/history | `test_web_citations.py` | No (in-memory retriever) |
| P0-3 public projection unit | `test_public_payloads.py` | No (pure functions) |
| P0-3 SSE/history/error security | `test_public_boundaries.py` | No (scripted LLMs, in-memory retriever) |
| P0-2 web access/session binding | `test_web_access.py` | No (FastAPI test client) |
| P0-2 graph authorization boundary | `test_retrieval_graph_boundary.py` | No (scripted LLMs, in-memory retriever) |
| P0-2 pgvector SQL policy | `test_retrieval_sql_policy.py` | No (recorded cursor; no database) |
| P0-2 committed FAISS index policy | `test_faiss_index_policy.py` | No (offline embeddings) |
| M4 ingestion/chunking/manifest | `test_rag_ingestion.py` | No |
| M4 retrieval adapters/citations | `test_rag_retrieval.py` | No |
| M4 gold metrics | `test_rag_metrics.py` | No |
| M4 pgvector integration | `test_rag_pgvector.py` | PostgreSQL (opt-in `TEST_DATABASE_URL`) |
| M1 fundamentals lab | `test_m1_lab.py` | No (offline mode) |
| M13 integration/demo/benchmark | `test_m13_integration.py` | No (scripted LLMs, fake embeddings, temp SQLite) |
| Live Gemini/FAISS | `test_live_integrations.py` | Yes, opt-in |

## Fixtures and test doubles (`tests/conftest.py`)

### `temp_db`

- Creates `tmp_path / "support_test.db"`.
- Sets `SUPPORT_DB_PATH` with `monkeypatch.setenv`.
- Creates base and improvement schemas.
- Seeds `Alice Johnson` (active) and `Bob Smith` (inactive).
- Asserts `get_db_path()` resolves to the temp path.
- Returns the path.

Tools read `SUPPORT_DB_PATH` at call time, so the same real tool code runs against test data.

### `support_tools`

A list containing:

- a local `search_vpn_knowledge_base` tool that returns deterministic installation text;
- the real `create_support_ticket`, `check_vpn_user`, `update_ticket`, `provision_vpn_user`.

The local search tool keeps tests offline; tests that need FAISS use the live suite.

### `ScriptedStructuredLLM`

A minimal fake for planner/judge chains:

- `with_structured_output(schema)` records the schema and returns itself;
- `invoke(messages)` pops the next queued item;
- queued exceptions are raised;
- Pydantic objects are returned as-is;
- dicts are converted with `schema(**item)`;
- strings are parsed with `schema.model_validate_json(item)`.

This exercises `_structured_invoke` and the planner/judge failure paths.

### `ScriptedChatLLM`

A minimal fake for the executor:

- `bind_tools(tools)` records tools and returns itself;
- `invoke(messages)` pops the next queued item;
- exceptions are raised;
- `AIMessage` returned as-is;
- dicts become `AIMessage(**item)`;
- strings become `AIMessage(content=item)`.

### Helpers

| Helper | Purpose |
| --- | --- |
| `tool_call(name, args, call_id)` | Builds an `AIMessage` with one tool call. |
| `plan_response(...)` | Builds a planner output dict. |
| `evaluation_response(...)` | Builds a judge output dict; default `passed = score >= 80`. |
| `run_turn(graph, state, text)` | Appends a `HumanMessage`, invokes the graph, returns `(result, carry_state(result))`. |

## Test inventory

### `tests/test_routing.py` (7 unit tests)

| Test | What it verifies |
| --- | --- |
| `test_route_after_executor_goes_to_tools_for_tool_calls` | Tool calls route to `tools`. |
| `test_route_after_executor_stops_tool_loop_at_limit` | Iterations above 6 route to `evaluator`. |
| `test_route_after_executor_goes_to_evaluator_without_tool_calls` | Text answer routes to `evaluator`. |
| `test_route_after_evaluation_pass_and_failure_paths` | Pass → finalize; fail below limit → correction; at limit → finalize. |
| `test_route_after_evaluation_unverified_goes_straight_to_finalize` | Judge-unavailable path skips correction. |
| `test_route_after_correction_targets_replan_or_reexecute` | Planner/executor targets and default. |
| `test_affirmative_consent_rejects_negated_requests` | Positive consent accepted; negated/declining text rejected. |

### `tests/test_planning_and_execution.py` (3 graph tests)

| Test | What it verifies |
| --- | --- |
| `test_planner_executes_rag_tool_then_passes_evaluation` | Planner → RAG tool → draft → judge pass → `completed`; no ticket created. |
| `test_threshold_overrides_judge_pass_flag_and_escalates` | Judge `passed=true` with score 79 is forced to fail; escalation text. |
| `test_judge_failure_never_passes_unverified_response` | Judge exception → score 0, unverified, no correction, executor/judge called once. |

### `tests/test_self_correction.py` (4 graph tests)

| Test | What it verifies |
| --- | --- |
| `test_failed_evaluation_triggers_executor_correction_then_passes` | Low score → executor correction → high score; rejected draft removed. |
| `test_planning_issue_routes_correction_through_planner` | `needs_replan`/planning issue → planner → revised plan → pass. |
| `test_judge_outage_after_correction_finalizes_unverified` | Correction then judge outage → unverified, better draft preserved with note. |
| `test_retry_limit_returns_best_response_and_escalates` | Three attempts with scores 50/60/40 → `best_score=60`, escalation, one final message. |

### `tests/test_tools_and_consent.py` (6 tests)

| Test | What it verifies |
| --- | --- |
| `test_existing_tools_still_work_and_are_idempotent` | Direct ticket/update/check/provision behavior; reactivation and provisioning idempotency. |
| `test_placeholder_name_is_blocked_before_ticket_creation` | Placeholder name blocked; no ticket row; agent asks for a real name. |
| `test_status_check_requires_affirmative_consent_in_a_later_turn` | Ticket → pending consent → non-affirmative blocked → later affirmative succeeds and reactivates. |
| `test_account_provisioning_requires_missing_check_and_consent` | Missing-account check sets provisioning consent; later affirmative creates the account. |
| `test_duplicate_ticket_creation_is_skipped_during_correction` | Retried create replays cached result; only one ticket row. |
| `test_duplicate_ticket_update_appends_only_one_note` | Two updates in one batch produce one `[UPDATE` note. |

### `tests/test_failures_state_and_edge_cases.py` (13 tests)

| Test | What it verifies |
| --- | --- |
| `test_planner_malformed_output_uses_fallback_and_handles_empty_request` | Invalid planner JSON → fallback plan; empty user input still completes. |
| `test_invalid_user_request_is_answered_gracefully` | Nonsense input answered with a VPN-focused response. |
| `test_malformed_judge_output_is_marked_unverified` | Invalid judge output → unverified. |
| `test_executor_api_errors_retry_then_escalate` | Repeated executor exceptions → 3 calls, 2 corrections, escalation, error preserved. |
| `test_tool_failure_is_reported_and_correction_can_recover` | Tool exception → `ERROR:` + failure record → correction → pass. |
| `test_replanning_after_tool_execution_failure` | Failed tool/plan → replan → pass. |
| `test_missing_tool_result_triggers_executor_correction` | Missing retrieval evidence → executor correction without replan. |
| `test_multiple_tool_rounds_in_one_turn` | Two sequential tool rounds before the final answer. |
| `test_consent_decline_clears_pending_action` | Decline clears consent; no check runs; Bob stays inactive. |
| `test_carry_state_keeps_turn_context_and_drops_ephemeral_fields` | Exactly `PERSISTENT_TURN_KEYS` are retained. |
| `test_turn_context_requires_explicit_carry_between_invocations` | No checkpointer; no carry restarts turn 1/messages; carry advances turn. |
| `test_error_descriptions_redact_secret_like_values` | `_safe_error` redacts API-key/token-like values. |
| `test_evaluator_receives_execution_evidence` | Judge context includes tool results, retrieval, plan, draft. |

### `tests/test_improvement.py` (4 tests)

| Test | What it verifies |
| --- | --- |
| `test_evaluation_history_drives_suggestions` | Recurring issues, tool failure stats, weak retrieval, suggestion categories, markdown report, `proposed` status. |
| `test_prompt_version_and_regression_results_are_versioned` | `prompt_versions` and `regression_runs` persistence. |
| `test_fixed_dataset_regression_harness_supports_prompt_comparison` | Harness computes pass/fail checks with a fake runner. |
| `test_repository_dataset_has_required_cases` | `eval_dataset.json` contains the three expected case IDs. |

### `tests/test_tracing.py` (2 tests)

| Test | What it verifies |
| --- | --- |
| `test_tracing_works_when_not_configured` | Disabled tracing is a no-op; run metadata says not configured. |
| `test_tracing_status_and_run_metadata_when_configured` | Env flags, default project, custom metadata. |

### M4 RAG tests (offline + opt-in PostgreSQL)

| File | What it verifies |
| --- | --- |
| `tests/test_rag_ingestion.py` | Manifest validation, path/extension/size limits, PDF/Markdown/HTML loaders, cleaning, section metadata, deterministic chunk IDs, four chunkers, semantic fail-closed, versioning, gold-set validation. |
| `tests/test_rag_retrieval.py` | Retriever protocol, k clamping, strict access validation, tenant/ACL filtering, FAISS over-fetch and final authorized k, legacy-metadata denial, pgvector post-check, transient-only fallback, citations, zero hits, and error mapping. |
| `tests/test_retrieval_graph_boundary.py` | Graph re-checks KB authorization evidence, suppresses tampered/unauthorized content and citations, denies content-only KB tools without an artifact, requires access for the KB tool, and rejects cross-turn access rebinding. |
| `tests/test_retrieval_sql_policy.py` | pgvector tenant/ACL predicates run before ordering/limiting, returned rows are post-checked, malformed metadata fails closed, and access is mandatory. |
| `tests/test_faiss_index_policy.py` | The committed 59-document index has complete P0-1 metadata and returns only authorized hits with stable ranks. |
| `tests/test_web_access.py` | Missing access returns HTTP 401; sessions are bound to the resolved access fingerprint and mismatched reuse returns HTTP 403. |
| `tests/test_rag_metrics.py` | Gold-set recall@k, MRR, nDCG@5, context precision, leakage, and negative cases. |
| `tests/test_rag_pgvector.py` | Opt-in migration idempotency/health and ingestion/search/ACL round trip against `TEST_DATABASE_URL`; fixtures isolate and drop schemas. |
| `tests/test_web_citations.py` | Final SSE payload, tool payload, timeline detail, and history carry citations; zero-hit turn has no fabricated sources. |

### `tests/test_live_integrations.py` (2 opt-in tests)

| Test | What it verifies |
| --- | --- |
| `test_live_gemini_chat_and_faiss_retrieval` | Real Gemini chat returns "OK"; FAISS similarity search returns content. |
| `test_live_end_to_end_graph_uses_retrieval_and_judge` | Real one-turn graph run: `completed`, judge `verified` and `passed`, KB tool used, non-empty final response. |

## Running the tests

### Deterministic suite

```bash
source .venv/bin/activate
pytest -q
```

or, without activation:

```bash
.venv/bin/python -m pytest -o addopts='' -q
```

The `-o addopts=''` form is useful when a global pytest configuration would otherwise override `-q`; the repository's own `addopts` is already `-q`.

Expected: `282 passed, 6 skipped`. With a local pgvector test database the
expected total is higher; the last recorded PostgreSQL run predates the M5–M13
additions and should be rerun by the owner.

```bash
TEST_DATABASE_URL="postgresql://nexus:<local-password>@127.0.0.1:5432/nexus_test" \
  pytest -o addopts='' -q
```

Expected: `194 passed, 4 skipped`.

### Specific categories

```bash
pytest -q tests/test_routing.py
pytest -q tests/test_planning_and_execution.py tests/test_self_correction.py
pytest -q tests/test_tools_and_consent.py
pytest -q tests/test_failures_state_and_edge_cases.py
pytest -q tests/test_improvement.py tests/test_tracing.py
pytest -q tests/test_rag_ingestion.py tests/test_rag_retrieval.py tests/test_rag_metrics.py
pytest -q tests/test_web_citations.py
TEST_DATABASE_URL=... pytest -q tests/test_rag_pgvector.py
```

### Live tests

Requirements:

- `RUN_LIVE_TESTS=1`;
- `GEMINI_API_KEY` in the environment or repo `.env`;
- working `faiss_index/`;
- network access to Gemini.

```bash
RUN_LIVE_TESTS=1 pytest -q tests/test_live_integrations.py
```

The live module loads `<repo>/.env` with `load_dotenv(...)` (no override) and uses:

```python
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_TESTS") != "1" or not os.getenv("GEMINI_API_KEY"),
        reason="set RUN_LIVE_TESTS=1 and GEMINI_API_KEY to run live checks",
    ),
]
```

If explicitly enabled but the API/model fails, the test fails; it is not converted into a skip. The earlier live suite reported 2 passed with `gemini-3.1-flash-lite`; `gemini-3.6-flash` returned 504 and `gemini-3.5-flash` returned 503. **These are pre-rotation results and are currently marked unverified.** Do not run live checks again until the owner confirms key rotation.

M4 live retrieval experiments (E-04/E-05/E-06) are separate from this suite and remain blocked; no `RUN_LIVE_RAG_TESTS` harness has been exercised.

## Regression dataset and runner

### Dataset

`eval_dataset.json` defines three cases:

1. `kb-install-windows` — requires `search_vpn_knowledge_base`; forbids ticket/check/provision; expects evaluation pass.
2. `ticket-then-consented-status-check` — three turns; requires ticket creation and status check; forbids provisioning; expects "Alice Johnson" in the final response and evaluation pass.
3. `missing-name-no-ticket` — forbids all side-effect tools; expects "name" in the final response and evaluation pass.

### Runner

`support_agent/regression.py`:

- `load_dataset()` parses Pydantic `RegressionCase` objects.
- `run_agent_case()` runs each `HumanMessage`, invokes the agent, and carries state.
- `evaluate_case()` checks required/forbidden tools, final substrings, status, and evaluation pass.
- `run_regression_suite()` computes totals/pass rate and optionally records a `regression_runs` row.
- `main()` is the CLI.

```bash
python -m support_agent.regression
python -m support_agent.regression --dataset eval_dataset.json
python -m support_agent.regression --config-version candidate-v2
python -m support_agent.regression --no-persist
```

The CLI lazily imports `tech_support_agent.agent`, so it makes **real** model/FAISS calls and requires credentials. It exits non-zero if any case fails. The deterministic tests exercise the harness with a fake runner; the live dataset run is optional and was not executed as part of the default suite.

### Improvement report

```bash
python -m support_agent.improvement
python -m support_agent.improvement --json
python -m support_agent.improvement --limit 500
python -m support_agent.improvement --approve 3
python -m support_agent.improvement --reject 4
```

This reads/writes SQLite only; it does not need Gemini. With an empty database it reports zero evaluations and suggests collecting data.

## Actual coverage summary

Covered by deterministic tests:

- successful planning/execution/RAG/evaluation;
- planner structured-output fallback;
- multi-round tool execution;
- tool exceptions, blocked calls, and recovery;
- missing-evidence correction;
- threshold enforcement;
- evaluator PASS/FAIL routing;
- judge outage and malformed output;
- executor API errors and retry exhaustion;
- executor correction, planner correction, replanning;
- best-response selection and escalation;
- placeholder-name rejection;
- later-turn consent for check/provision;
- consent decline;
- duplicate ticket creation/update suppression;
- state carry and no-checkpointer restart behavior;
- secret redaction;
- evaluator evidence;
- analytics/reporting/regression harness;
- tracing disabled/configured metadata;
- M4 manifest/loaders/chunkers, deterministic IDs, citation dedupe, FAISS fallback;
- M4 pgvector migrations, health, ingestion/search, ACL exclusion (opt-in database);
- M4 SSE citation/time-line/history payloads and zero-hit behavior;
- P0-2 fail-closed access validation, FAISS over-fetch/final-k authorization,
  pgvector SQL predicates and row post-checks, graph authorization-artifact
  verification, transient-only fallback, web 401/403, and session binding;
- M13 seven-scenario integration through the real graph/SSE adapter, consent and
  duplicate-side-effect checks, safe degradation, ACL denial, six retrieval
  variants on one gold set, and the combined offline gate.

Covered only by opt-in live tests (currently **unverified** pre-rotation):

- real Gemini chat;
- real Gemini embeddings + FAISS retrieval;
- real end-to-end graph planning/execution/judging.

Not covered by any test:

| Gap | Why it matters |
| --- | --- |
| Same-turn `update_ticket` guard | The guard is order-dependent; no test asserts the block. |
| Invalid `update_ticket` status / missing ticket ID | Tool returns a normal string, so `success=True`; behavior is untested. |
| Empty draft with a judge that returns high `passed=true` | The documented empty-draft guard is overwritten; no test exposes it. |
| Executor max-iteration graph path | Routing is unit-tested, but the full node path is not. |
| Missing issue type/description for ticket | Guard exists; only name placeholder is tested. |
| Cross-process dedupe | Not implemented; no test. |
| SQLite locked/unwritable errors | Analytics best-effort path is not fault-injected. |
| `build_knowledge_index_swap` | Covered offline by `tests/test_faiss_index_refresh.py`; the real Gemini embedding call is not part of the deterministic suite. |
| Live LangSmith trace | No key. |
| Live regression dataset | Optional, requires API. |
| `persist_evaluations` parameter | Accepted by `build_agent` but never read; no test. |

## Test-design notes

- Tests never call Gemini or FAISS except the live module.
- Tests use the real tools against temporary SQLite, so SQL behavior is exercised.
- Tests use a fake retrieval tool, so RAG prompt flow is tested without embeddings.
- Scripted LLM queues make call counts and failure ordering explicit.
- The judge is scripted independently from the executor, so correction paths are deterministic.
- The regression harness is tested with a fake runner, not a live agent.

## Recommended additions

- Add a direct graph test for `update_ticket` in the same turn as a check/provision.
- Add tests for invalid status and missing ticket ID, and decide whether those should be failures.
- Add a test for the empty-draft/executor-error guarantee and fix the recomputation if the guarantee is desired.
- Add a full graph test for `max_tool_iterations`.
- Add a test for missing issue/description.
- Add a SQLite error-injection test for analytics best-effort behavior.
- Grow `eval_dataset.json` before using it for production prompt approval.
