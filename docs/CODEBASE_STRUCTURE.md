# Codebase Structure

This document maps every meaningful file and directory in the repository to its actual responsibilities. It is based on the current source, not on filename assumptions.

## Repository tree

```text
.
├── .env.example                 # Safe environment template
├── .gitattributes               # LF normalization
├── .gitignore                   # Secrets, virtualenvs, caches, DBs
├── README.md                    # Entry point and documentation index
├── IMPLEMENTATION_STATUS.md     # Implementation/validation status and limitations
├── pyproject.toml               # Project metadata, pinned deps, pytest/ruff config
├── requirements.txt             # Canonical pinned runtime dependencies
├── requirements-dev.txt         # Runtime deps + pytest + ruff
├── eval_dataset.json            # Fixed regression cases (3)
├── vpn_user_guide.pdf           # Source knowledge-base PDF (28 pages)
├── faiss_index/
│   ├── index.faiss              # Serialized FAISS vectors (tracked)
│   └── index.pkl                # FAISS docstore/metadata (tracked)
├── init_db.py                   # SQLite schema creation + demo seed users
├── build_knowledge_base.py      # corpus -> chunks -> embeddings -> FAISS
├── tech_support_agent.py        # Real wiring + CLI + compatibility exports
├── main.py                      # `python main.py` convenience entry point
├── support_agent/
│   ├── __init__.py              # Public package exports
│   ├── graph.py                 # Graph, nodes, guards, routing, judge fallback
│   ├── state.py                 # AgentState, reducers, carry_state()
│   ├── prompts.py               # Versioned prompts and business rules
│   ├── tools.py                 # Retriever tool + four SQLite tools
│   ├── db.py                    # SQLite helpers and base schema
│   ├── improvement.py           # Analytics schema, reports, versioning
│   ├── regression.py            # Fixed-dataset regression harness
│   └── tracing.py               # Optional LangSmith helpers
└── tests/
    ├── __init__.py
    ├── conftest.py              # Temp DB, scripted LLMs, tool-call helpers
    ├── test_planning_and_execution.py
    ├── test_routing.py
    ├── test_self_correction.py
    ├── test_tools_and_consent.py
    ├── test_failures_state_and_edge_cases.py
    ├── test_improvement.py
    ├── test_tracing.py
    └── test_live_integrations.py
```

## Module dependency graph

```mermaid
flowchart TD
    Main["main.py"] --> App["tech_support_agent.py"]
    App --> Graph["support_agent/graph.py"]
    App --> State["support_agent/state.py"]
    App --> Tools["support_agent/tools.py"]
    App --> Prompts["support_agent/prompts.py"]
    App --> Tracing["support_agent/tracing.py"]
    App --> Improvement["support_agent/improvement.py"]
    App --> DB["support_agent/db.py"]
    App --> FAISS["faiss_index/ + build_knowledge_base.py"]

    Graph --> State
    Graph --> Prompts
    Graph --> Tools
    Graph --> Tracing
    Graph -. lazy import .-> Improvement

    Tools --> DB
    Improvement --> DB
    Improvement --> Prompts
    Regression["support_agent/regression.py"] --> Improvement
    Regression --> State
    Regression --> Tracing
    Regression -. lazy import .-> App

    Tests["tests/"] --> Graph
    Tests --> State
    Tests --> Tools
    Tests --> Improvement
    Tests --> Regression
    Tests --> Tracing
    Tests --> DB
    Tests -. opt-in live .-> App
```

## Root files

### `tech_support_agent.py`

**Responsibility:** the production wiring and CLI. It is the only module that constructs real Gemini clients, loads the FAISS index, and instantiates the compiled graph.

**Execution-time behavior (import side effects):**

1. `load_dotenv(override=True)`.
2. `configure_langsmith()`.
3. No model, embedding, FAISS, tool, or graph object is constructed at import.
   Runtime objects are resolved lazily through PEP 562 `__getattr__` (or the
   helpers below) so tests can import the module without API keys.
4. On first use, reads `GEMINI_API_KEY`, `GEMINI_MODEL` (default
   `gemini-3.1-flash-lite`), `GEMINI_THINKING_LEVEL` (default `minimal`) and
   builds `ChatGoogleGenerativeAI` with `timeout=60`, `max_retries=2`, and
   optional `thinking_level`.
5. On first use, builds runtime embeddings with `build_runtime_embeddings`
   (`OpenAIEmbeddings` against the Gemini OpenAI-compatible endpoint).
6. On first use, checks FAISS index freshness and loads `faiss_index/` with
   `allow_dangerous_deserialization=True`.
7. On first use, creates `retriever` with `search_kwargs={"k": 4}` and
   `kb_tool = build_runtime_kb_tool(vectorstore, rerank_llm=llm)`.
8. On first use, builds `tools = [kb_tool, *DEFAULT_SUPPORT_TOOLS]`.
9. On first use, compiles `agent = build_agent(executor_llm=llm,
   planner_llm=llm, judge_llm=llm, tools=tools)`.
10. Best-effort `register_prompt_version(...)` when an agent is built; failures are swallowed.
11. `_profile_tools(...)` uses a lazy vector-store proxy and avoids LLM creation
    unless an LLM reranker is actually configured, so profile tool selection
    works without credentials.

**Important symbols:**

| Symbol | Purpose |
| --- | --- |
| `llm` | Shared `ChatGoogleGenerativeAI` used by planner, executor, and judge. |
| `embeddings` | Gemini embeddings through the OpenAI-compatible endpoint. |
| `vectorstore` | Loaded FAISS store. |
| `retriever` | FAISS retriever with `k=4`. |
| `kb_tool` | `search_vpn_knowledge_base` retriever tool. |
| `tools` | Retrieval tool + four SQLite tools. |
| `llm_with_tools` | Backwards-compatible `llm.bind_tools(tools)`. |
| `agent` | Compiled LangGraph runnable. |
| `main()` | CLI loop. |
| `_configure_logging()` | Reads `LOG_LEVEL` and configures `logging.basicConfig`. |

**`main()` input/output:**

- Input: stdin lines. `quit`/`exit` terminate; `EOFError`/`KeyboardInterrupt` terminate.
- Builds `state["messages"] = previous + [HumanMessage(content=user_input)]`.
- Invokes `agent.invoke(state, config=run_config(run_name="vpn-support-cli"))`.
- Replaces state with `carry_state(result)`.
- Prints `result["final_response"]` or the last message text.
- Output: terminal text only. No durable session is created.

**Compatibility exports:** `DEFAULT_SUPPORT_TOOLS`, `SYSTEM_PROMPT`, `agent`, `build_kb_tool`, `check_vpn_user`, `create_support_ticket`, `llm`, `llm_with_tools`, `main`, `provision_vpn_user`, `update_ticket`.

**Dependencies:** `python-dotenv`, `langchain-google-genai`, `langchain-openai`, `langchain-community` FAISS, and every `support_agent` module listed above.

### `main.py`

**Responsibility:** conventional entry point.

- Imports `main` from `tech_support_agent`.
- Calls it only under `if __name__ == "__main__"`.
- No LLM/FAISS logic of its own, so `python main.py` and `python tech_support_agent.py` behave identically.

### `init_db.py`

**Responsibility:** create/upgrade the demo SQLite database and seed users.

**Flow:**

1. `load_dotenv(override=True)`.
2. Resolve `DB_PATH = get_db_path()` (`SUPPORT_DB_PATH` or project-root `support_demo.db`).
3. `sqlite3.connect(DB_PATH)`.
4. `ensure_base_schema(conn)` creates `tickets` and `vpn_user_access`.
5. `ensure_improvement_schema(conn)` creates analytics tables.
6. `INSERT OR IGNORE` seeds:
   - `Alice Johnson` → `active`
   - `Bob Smith` → `inactive`
7. Commit/close and print the path.

**Idempotency:** `CREATE TABLE IF NOT EXISTS` and `INSERT OR IGNORE` preserve existing data.

**Inputs:** environment (`SUPPORT_DB_PATH`). **Outputs:** SQLite file and a console message.

### `build_knowledge_base.py`

**Responsibility:** rebuild `faiss_index/` from every document in
`corpus/manifest.yaml`.

**Flow:**

1. `load_dotenv(override=True)`.
2. `load_manifest("corpus/manifest.yaml")` and `load_document(spec)` for each active document.
3. `chunk_document(..., strategy="recursive")`.
4. `OpenAIEmbeddings` with the same Gemini-compatible configuration used at runtime.
5. Batch-embed all chunks, validate finite/consistent vectors, and build
   `FAISS.from_embeddings(...)` with tenant/ACL/chunk metadata.
6. Write the corpus fingerprint, then back up and replace `faiss_index/`.

**Inputs:** `corpus/manifest.yaml` and its source files, `GEMINI_API_KEY`.
**Outputs:** `faiss_index/index.faiss`, `faiss_index/index.pkl`,
`faiss_index/nexus_index.json`, and a timestamped backup when an index existed.
**Failure mode:** missing key/network/provider errors abort before the existing
index is replaced.

### `eval_dataset.json`

Fixed regression dataset with `version`, `description`, and `cases`. Each case supports:

- `id`, `description`, `turns`;
- `expect_tools`, `forbid_tools`;
- `expect_final_contains`, `expect_final_not_contains`;
- `expect_status`, `expect_evaluation_pass`.

Current cases:

1. `kb-install-windows` — must retrieve and must not create tickets.
2. `ticket-then-consented-status-check` — ticket then consented status check, no provisioning.
3. `missing-name-no-ticket` — must ask for a name and create no ticket.

### `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`

- `pyproject.toml` declares Python `>=3.10`, pinned runtime dependencies, optional `dev` extras, pytest config (`testpaths`, `-q`, `integration` marker), and Ruff config (`E`, `F`, `I`; ignores `E402`, `E501`).
- `requirements.txt` is the canonical pinned runtime install list.
- `requirements-dev.txt` includes `-r requirements.txt`, `pytest>=8.0`, `ruff>=0.6`.

There is no packaging build configuration (no `[build-system]`); the project runs from the repository.

### `.env.example`, `.gitignore`, `.gitattributes`

- `.env.example` documents `GEMINI_API_KEY`, optional model/thinking/database/logging/LangSmith variables with placeholders only.
- `.gitignore` excludes `.env`, `.venv`, caches, `.idea`, `*.db`, build artifacts. `.env.example` is explicitly re-included.
- `.gitattributes` normalizes text files to LF.

### `vpn_user_guide.pdf` and `faiss_index/`

- `vpn_user_guide.pdf` is the 28-page Forcepoint VPN Client user guide used as the RAG source.
- `faiss_index/index.faiss` and `index.pkl` are intentionally tracked so the demo runs without embeddings. They were built from the PDF with the script above.

### `IMPLEMENTATION_STATUS.md`

An audit/status document recording requirement status, validation evidence, the security action required for the previously committed `.env`, and known limitations. It is historical context; the source code remains authoritative.

## `support_agent/` package

### `support_agent/__init__.py`

Re-exports the main public API:

- `AgentState`, `EvaluationResult`, `ExecutionPlan`, `PlanTask`, `build_agent`;
- `carry_state`;
- `route_after_correction`, `route_after_evaluation`, `route_after_executor`.

### `support_agent/state.py`

**Responsibility:** define graph state and the multi-turn carry helper.

| Symbol | Description |
| --- | --- |
| `merge_dicts(left, right)` | Shallow dictionary merge used by `completed_operations` and `active_tickets`. |
| `AgentState(TypedDict, total=False)` | All graph fields; optional so the graph can start with only `messages`. |
| `PERSISTENT_TURN_KEYS` | Tuple of fields that survive between CLI turns. |
| `carry_state(state)` | Returns a dict containing only `PERSISTENT_TURN_KEYS` present in `state`. |

Reducers:

- `messages`: `add_messages`;
- `tool_results`, `retrieved_context`, `tool_failures`: `operator.add`;
- `completed_operations`, `active_tickets`: `merge_dicts`.

Detailed field semantics are in `docs/STATE_AND_DATA_FLOW.md`.

### `support_agent/prompts.py`

**Responsibility:** versioned prompt text and business rules.

| Symbol | Description |
| --- | --- |
| `PROMPT_VERSION` | `"2026-12-01.v1"`, stored with evaluation and regression records. |
| `BUSINESS_RULES` | The original seven-step VPN support policy plus turn-ordering and verbatim-value rules. |
| `SYSTEM_PROMPT` | Backwards-compatible alias of `BUSINESS_RULES`. |
| `PLANNER_SYSTEM_PROMPT` | Planner role, planning rules, tool-name requirement, evaluator-feedback handling. |
| `EXECUTOR_SYSTEM_PROMPT` | Executor role, injected context placeholders, consent/side-effect/verbatim rules. |
| `JUDGE_SYSTEM_PROMPT` | Independent judge role, six scoring dimensions, critical rule list. |

The prompts are static Python strings. Nothing in the improvement pipeline edits them automatically.

### `support_agent/tools.py`

**Responsibility:** tool implementations and the retriever-tool factory.

| Symbol | Type | Description |
| --- | --- | --- |
| `SIDE_EFFECT_TOOL_NAMES` | `set` | `create_support_ticket`, `check_vpn_user`, `update_ticket`, `provision_vpn_user`. The knowledge-base search is not a side effect. |
| `build_kb_tool(retriever)` | factory | Creates `search_vpn_knowledge_base` via `create_retriever_tool`. |
| `create_support_ticket(employee_name, issue_type, description)` | `@tool` | Inserts a ticket with a random `T-` + 6 digits ID, UTC timestamp, status `open`. |
| `check_vpn_user(employee_name)` | `@tool` | Looks up VPN status; reactivates `inactive` users; reports `vpn_access` and `was_reactivated`; returns `vpn_access=False` when not found. |
| `update_ticket(ticket_id, status, description)` | `@tool` | Validates status against `open`/`in_progress`/`resolved`/`closed`/`pending`, appends a timestamped note, updates status and `updated_at`. |
| `provision_vpn_user(employee_name)` | `@tool` | Updates an existing user to `active` or inserts a new active user. |
| `DEFAULT_SUPPORT_TOOLS` | list | The four side-effect tools, without the retriever tool. |

All tools use `db_connection()` from `db.py`, so each invocation commits or rolls back independently. Tool docstrings are the descriptions exposed to the LLM. Business-rule enforcement does **not** live here; it lives in `graph.py` before the tool is invoked.

**Inputs:** Python argument dicts produced by the model's tool calls. **Outputs:** human-readable result strings. **Errors:** database/tool exceptions propagate to `tools_node`, which turns them into `ERROR:` records.

### `support_agent/db.py`

**Responsibility:** SQLite path resolution, connections, transactions, and base schema.

| Symbol | Description |
| --- | --- |
| `PROJECT_ROOT` | Repository root. |
| `DEFAULT_DB_PATH` | `<root>/support_demo.db`. |
| `BASE_SCHEMA` | `tickets` and `vpn_user_access` DDL. |
| `get_db_path()` | Reads `SUPPORT_DB_PATH` at call time; expands `~`, resolves absolute; otherwise default. |
| `connect(db_path=None)` | Creates parent directories, opens SQLite, sets `row_factory=sqlite3.Row`. |
| `db_connection(db_path=None)` | Context manager: yields, commits, rolls back on exception, closes. |
| `ensure_base_schema(conn)` | Executes `BASE_SCHEMA` and commits. |
| `init_database(db_path=None)` | Ensures schema and returns the path. |

Base tables:

- `tickets(ticket_id PK, employee_name, issue_type, description, reported_time, status, updated_at)`.
- `vpn_user_access(employee_name PK, status)`.

### `support_agent/graph.py`

**Responsibility:** the core agent: schemas, guards, nodes, routing, fallback evaluation, and compilation. It is the largest module.

**Pydantic schemas:**

| Class | Fields |
| --- | --- |
| `PlanTask` | `step=1`, `description`, `tool_hint: Optional[str]`. |
| `ExecutionPlan` | `goal`, `tasks: List[PlanTask]`, `requires_tools=True`, `notes=""`. |
| `EvaluationResult` | `score` (0–100), `passed`, `issues`, `evaluation_reason`, `correction_suggestions`, six dimension scores, `needs_replan`. |

**Constants:**

- `DEFAULT_EVALUATION_THRESHOLD = 80`
- `DEFAULT_MAX_CORRECTION_ATTEMPTS = 2`
- `DEFAULT_MAX_TOOL_ITERATIONS = 6`
- `VERIFICATION_VERIFIED = "verified"`, `VERIFICATION_UNAVAILABLE = "unavailable"`
- `PLACEHOLDER_NAMES`, `AFFIRMATIVE_PATTERNS`, `DECLINE_PATTERN`, `EXPLICIT_DECLINE_ANYWHERE`, `PLAN_ISSUE_KEYWORDS`
- `_SECRET_PATTERN` for redaction.

**Helper functions:**

| Function | Purpose |
| --- | --- |
| `_safe_error(exc)` | Short exception text with `api_key`/`token`/`secret`/`authorization` values redacted, truncated to 400 chars. |
| `_message_text`, `_human_turn_id`, `_last_human_text`, `_human_texts`, `_last_ai_message`, `_last_ai_text` | Message inspection; `_last_ai_text` ignores messages that still contain tool calls. |
| `_extract_json`, `_structured_invoke` | Parse structured output from objects, dicts, or JSON text (including fenced JSON). |
| `_clamp_score`, `_normalize_identity` | Score bounds; whitespace/case normalization. |
| `_has_affirmative_consent`, `_is_decline` | Regex-based consent classification. |
| `_name_was_provided` | Checks the normalized name appears in any human message. |
| `_format_conversation`, `_plan_as_text` | Serialize conversation/plan for prompts. |
| `_completed_operations_for_turn`, `_records_for_turn` | Turn-scoped filtering. |
| `_operations_as_text` | Render completed operations for the executor prompt. |
| `_record_tool_event_safe`, `_record_evaluation_safe` | Best-effort analytics wrappers that never break support. |
| `_operation_key` | Turn-scoped idempotency key. |
| `_ticket_exists_for_employee` | Checks `active_tickets`, completed operations, and successful tool results. |
| `_check_found_missing_account` | Checks the most recent successful `check_vpn_user` result for `vpn_access=False`. |
| `_tool_called_this_turn` | Checks tool results and ledger for the current turn. |
| `_guard_tool_call` | Deterministic business-rule/consent guard; returns a block reason or `None`. |
| `_transition_consent_after_tool` | Updates pending consent and active ticket map after a successful side effect. |
| `_heuristic_evaluation` | Conservative judge-outage fallback (score 0, no pass, unverified). |

**Factory:** `build_agent(executor_llm, planner_llm=None, judge_llm=None, tools=None, *, evaluation_threshold=80, max_correction_attempts=2, max_tool_iterations=6, persist_evaluations=True)`.

Note: `persist_evaluations` is accepted but currently **not read** inside `build_agent`; the evaluator always calls `_record_evaluation_safe`. This is a dormant parameter, not a working switch.

`build_agent` builds:

- `tool_registry = {tool.name: tool}`;
- planner/judge structured chains (`with_structured_output`), falling back to the raw LLM on exception;
- executor chain (`bind_tools`), falling back to the raw LLM on exception;
- six node closures and the graph wiring.

**Nodes:**

| Node | Writes |
| --- | --- |
| `planner_node` | `current_turn`, reset ephemeral fields, `pending_consent_action/turn` on decline, `user_goal`, `execution_plan`, `plan_summary`, `plan_requires_tools`, `plan_status`, `current_step`, `error`, `execution_status`; increments `replan_count` on replan. |
| `executor_node` | `messages` (AIMessage/tool calls or escalation), `executor_iterations`, `current_step`, `draft_response`, `error`, `execution_status`. |
| `tools_node` | `messages` (ToolMessages), `tool_results`, `tool_failures`, `retrieved_context`, `completed_operations`, `pending_consent_action`, `pending_consent_turn`, `active_tickets`, `execution_status`. |
| `evaluator_node` | `evaluation`, `evaluation_score`, `evaluation_feedback`, `best_response`, `best_score`, `execution_status`. |
| `correction_node` | optional `RemoveMessage`, `correction_attempts`, `correction_instructions`, `correction_target`, `evaluation_feedback`, reset `executor_iterations`/`draft_response`/`error`, `execution_status`. |
| `finalize_node` | `final_response`, `execution_status`, optionally replaces the last AI message. |

**Public routing functions:**

- `route_after_executor(state, max_tool_iterations=6)` → `"tools"` or `"evaluator"`.
- `route_after_evaluation(state, max_correction_attempts=2)` → `"correction"` or `"finalize"`; unverified always finalizes.
- `route_after_correction(state)` → `"planner"` or `"executor"`.

**Dependencies:** `langchain_core`, `langgraph`, `pydantic`, `prompts`, `state`, `tools`, `tracing`, and lazily `improvement`.

### `support_agent/improvement.py`

**Responsibility:** analytics persistence, improvement reporting, prompt version registration, and regression result storage. It never edits prompts or production code.

**Schema (`IMPROVEMENT_SCHEMA`):**

| Table | Purpose |
| --- | --- |
| `evaluation_history` | One row per judge decision: score, pass, issues, suggestions, dimensions, correction attempts, tool calls/failures, retrieval flag, prompt version, plan, draft/final response. |
| `tool_events` | Per-tool-call success/failure and error. |
| `improvement_suggestions` | Human-reviewable suggestions with `proposed`/`approved`/`rejected`/`regressed` status and a uniqueness constraint on `(category, suggestion)`. |
| `prompt_versions` | Version, creation time, config JSON, status, notes. |
| `regression_runs` | Dataset, config version, totals, pass rate, JSON details. |

**Functions:**

| Function | Purpose |
| --- | --- |
| `ensure_improvement_schema(conn=None)` | Creates all analytics tables; opens/closes a connection if none supplied. |
| `record_evaluation(state, evaluation)` | Persists one judge result with current-turn evidence. |
| `record_tool_event(tool_name, *, success, error="", turn_id=0)` | Persists one tool outcome. |
| `register_prompt_version(version=PROMPT_VERSION, config=None, notes="")` | `INSERT OR IGNORE` a prompt/config version. |
| `record_regression_run(dataset, config_version, total, passed, details)` | Persists a regression summary and pass rate. |
| `set_suggestion_status(id, status)` | Validates and updates suggestion status. |
| `generate_improvement_report(limit=200)` | Aggregates recent history, recurring issues, dimension averages, tool stats, weak retrieval examples, and suggestions. |
| `report_to_markdown(report)` | Renders the report. |
| `main(argv=None)` | CLI: `--limit`, `--json`, `--approve ID`, `--reject ID`. |

**Dependencies:** `db`, `prompts`. The report logic uses `Counter` and JSON decoding with defensive fallbacks.

### `support_agent/regression.py`

**Responsibility:** run fixed multi-turn cases against a compiled agent and compare outcomes to expectations.

| Symbol | Description |
| --- | --- |
| `DEFAULT_DATASET` | `<root>/eval_dataset.json`. |
| `RegressionCase` | Pydantic model for one case. |
| `load_dataset(path=None)` | Reads JSON; accepts a list or `{"cases": [...]}` payload. |
| `run_agent_case(agent, case, *, config=None)` | Runs each turn, carries state, returns final response, tool names, evaluation, status, corrections, and full state. |
| `evaluate_case(case, outcome)` | Builds pass/fail checks for tools, forbidden tools, final substrings, status, and evaluation pass. |
| `run_regression_suite(cases, runner, *, dataset_name, config_version, persist=True)` | Executes cases, computes totals/pass rate, optionally persists. |
| `main(argv=None)` | CLI with `--dataset`, `--config-version`, `--no-persist`; lazily imports `tech_support_agent.agent`. |

**Dependencies:** `langchain_core.messages`, `pydantic`, `improvement`, `prompts`, `state`, `tracing`. The live agent is imported lazily so offline tests and report commands do not require credentials.

### `support_agent/tracing.py`

**Responsibility:** optional LangSmith configuration without making tracing a runtime requirement.

| Symbol | Description |
| --- | --- |
| `DEFAULT_PROJECT` | `"vpn-support-agent"`. |
| `_env_flag(name)` | True for `1`, `true`, `yes`, `on` (case-insensitive). |
| `langsmith_status()` | Returns `enabled`, `api_key_configured`, `project`. |
| `configure_langsmith()` | Sets default project if enabled, warns if the key is missing; never enables tracing implicitly. |
| `run_config(run_name, *, recursion_limit=60, **metadata)` | Returns a `RunnableConfig` with run name, recursion limit, tags, and metadata (including prompt version). |
| `annotate_run(**metadata)` | If tracing is enabled, attaches metadata to the current LangSmith run tree; all failures are swallowed. |

## `tests/` package

| File | Scope |
| --- | --- |
| `tests/__init__.py` | Makes `tests` a package so helpers can be imported by name. |
| `tests/conftest.py` | `temp_db` fixture, `support_tools` fixture, `ScriptedStructuredLLM`, `ScriptedChatLLM`, `tool_call`, `plan_response`, `evaluation_response`, `run_turn`. |
| `test_planning_and_execution.py` | Happy-path RAG flow, threshold override, judge outage. |
| `test_routing.py` | Conditional routing and consent regex unit tests. |
| `test_self_correction.py` | Executor correction, replanning, judge outage after correction, retry exhaustion/best response. |
| `test_tools_and_consent.py` | Tool behavior/idempotency, placeholder rejection, later-turn consent, provisioning prerequisites, duplicate side effects. |
| `test_failures_state_and_edge_cases.py` | Planner fallback, invalid input, malformed judge, executor API errors, tool failure, multi-round tools, consent decline, state carry, redaction, evaluator evidence. |
| `test_improvement.py` | History-driven suggestions, prompt/regression versioning, regression harness, dataset contents. |
| `test_tracing.py` | Tracing disabled/configured behavior and metadata. |
| `test_live_integrations.py` | Opt-in live Gemini chat, FAISS retrieval, and full graph run. |

Detailed test coverage is in `docs/TESTING_AND_REGRESSION.md`.

## Where each component is used

| Consumer | Components used |
| --- | --- |
| CLI (`tech_support_agent.main`) | `agent`, `carry_state`, `run_config`, model/DB constants |
| `support_agent.regression` CLI | `agent`, `carry_state`, `run_config`, `record_regression_run` |
| `support_agent.improvement` CLI | SQLite analytics only; no Gemini/FAISS import |
| Deterministic tests | `build_agent`, scripted LLMs, `temp_db`, tool list |
| Live tests | `tech_support_agent.llm`, `vectorstore`, `agent` |
| `init_db.py` | `db` + `improvement` schemas |
| `build_knowledge_base.py` | PDF loader, splitter, embeddings, FAISS only |
