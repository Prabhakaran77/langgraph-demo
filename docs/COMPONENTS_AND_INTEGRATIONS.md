# Components and Integrations

This document describes each external dependency and internal module: why it exists, how it is used, how it integrates, what configuration it needs, and how it fails.

## Component map

```mermaid
flowchart LR
    subgraph Runtime["Runtime process"]
        APP["tech_support_agent.py"]
        G["support_agent/graph.py"]
        S["support_agent/state.py"]
        P["support_agent/prompts.py"]
        T["support_agent/tools.py"]
        DB["support_agent/db.py"]
        IMP["support_agent/improvement.py"]
        REG["support_agent/regression.py"]
        TR["support_agent/tracing.py"]
    end

    subgraph External["External services / libraries"]
        GEM["Gemini chat"]
        EMB["Gemini embeddings"]
        FAISS["FAISS index"]
        SQL["SQLite"]
        LS["LangSmith (optional)"]
        ENV[".env"]
    end

    ENV --> APP
    APP --> G
    G --> S
    G --> P
    G --> T
    G --> TR
    G -. analytics .-> IMP
    T --> DB
    IMP --> DB
    REG --> G
    REG --> IMP
    APP --> GEM
    APP --> EMB
    APP --> FAISS
    DB --> SQL
    IMP --> SQL
    TR -. optional .-> LS
```

## Python

**Purpose:** implementation language.
**Why:** the LangChain/LangGraph ecosystem and the demo's original code are Python.
**How it works here:**

- runtime target `>=3.10` (`pyproject.toml`);
- validated on Python 3.12.16 in this environment;
- uses `from __future__ import annotations` widely;
- uses `TypedDict`, `Annotated`, `contextmanager`, `pathlib`, `sqlite3`, `json`, `re`, `logging`, `datetime`.

**Configuration:** none beyond the interpreter/venv.

**Failure scenarios:** older interpreters may not support the syntax/dependency versions; the project declares `>=3.10`, but dependency wheels may impose their own constraints.

**Files:** all `.py` files.

## LangChain

**Purpose:** message types, tool abstraction, runnable configuration, and provider integrations.
**Why:** it provides `AIMessage`/`HumanMessage`/`ToolMessage`/`SystemMessage`, `@tool`, `BaseTool`, `bind_tools`, `with_structured_output`, embeddings, and the retriever-tool factory used by LangGraph.

**How it works here:**

- Chat model: `langchain_google_genai.ChatGoogleGenerativeAI`.
- Embeddings: `langchain_openai.OpenAIEmbeddings`.
- Tools: `langchain_core.tools.tool`, `create_retriever_tool`.
- Messages: `langchain_core.messages`.
- Structured output is requested through `llm.with_structured_output(PydanticModel)`.
- Tool binding uses `llm.bind_tools(tools)`.

**Configuration:** provider packages and API keys; model names.

**Failure scenarios:**

- provider/network/auth errors surface as exceptions in planner/executor/judge;
- `with_structured_output` may raise during chain construction, in which case the graph falls back to the raw LLM and `_structured_invoke` parses text;
- `bind_tools` may raise, in which case the raw LLM is used (tool calls then depend on the provider);
- message content may be a string or a list of content blocks; `_message_text` handles both.

**Files:** `support_agent/graph.py`, `support_agent/tools.py`, `tech_support_agent.py`, `support_agent/tracing.py`.

## LangGraph

**Purpose:** stateful graph orchestration.
**Why:** it provides the `StateGraph`, reducers, conditional edges, START/END, and a compiled runnable.

**How it works here:**

- `StateGraph(AgentState)` with six nodes.
- Fixed edges for `START -> planner`, `planner -> executor`, `tools -> executor`, `finalize -> END`.
- Conditional edges after executor, evaluator, and correction.
- Reducers on `messages` (`add_messages`), list fields (`operator.add`), and dict fields (`merge_dicts`).
- `builder.compile()` returns the runnable.

**Configuration:** none; graph limits are function arguments and `run_config` recursion limit.

**Failure scenarios:**

- `recursion_limit` (60) can be reached on pathological loops; LangGraph raises;
- no checkpointer means no durable state;
- an unexpected state shape can break routing. Routing functions tolerate missing keys with `state.get(...)` and defaults.

**Files:** `support_agent/graph.py`, `support_agent/state.py`.

## Gemini

**Purpose:** chat completions for planning, execution, and judging.
**Why:** it is the configured LLM provider for the demo.

**How it works here:**

```python
ChatGoogleGenerativeAI(
    model=GEMINI_MODEL,             # default gemini-3.1-flash-lite
    api_key=GEMINI_API_KEY,
    timeout=60,
    max_retries=2,
    thinking_level=GEMINI_THINKING_LEVEL,  # default minimal; omit if empty
)
```

The same instance serves all three roles. Planner and judge use structured output; executor uses tool binding.

**Configuration:**

| Variable | Required | Default | Effect |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Yes | — | Auth for chat and embeddings. |
| `GEMINI_MODEL` | No | `gemini-3.1-flash-lite` | Chat model. |
| `GEMINI_THINKING_LEVEL` | No | `minimal` | Passed as `thinking_level`; empty string omits it. |

**Failure scenarios:**

- missing/invalid key → auth error on first call;
- quota/429, 503/504 or timeout → planner fallback, executor escalation, or judge unverified path depending on which role fails;
- unsupported `thinking_level` → model/provider error; set it empty or change model;
- model deprecation/availability changes → set `GEMINI_MODEL`.

The implementation notes record that `gemini-3.6-flash` returned 504 and `gemini-3.5-flash` returned 503 during validation; `gemini-3.1-flash-lite` completed the live run.

**Files:** `tech_support_agent.py`, `support_agent/graph.py`, `support_agent/prompts.py`.

## FAISS

**Purpose:** local vector similarity search.
**Why:** it lets the demo run RAG without a hosted vector database.

**How it works here:**

- built offline with `FAISS.from_documents(chunks, embeddings)`;
- serialized to `faiss_index/index.faiss` and `index.pkl`;
- loaded at runtime with `FAISS.load_local(..., allow_dangerous_deserialization=True)`;
- exposed as a retriever with `k=4`.

**Configuration:** `faiss_index/` must exist and must have been built with the same embedding model (`gemini-embedding-2`).

**Failure scenarios:**

- missing directory/files → startup failure;
- embedding dimension/model mismatch → load or search failure;
- corrupted/pickle-incompatible index → load failure;
- `allow_dangerous_deserialization=True` means untrusted index files are a code-execution risk; only load trusted artifacts;
- `langchain-community` is sunsetting; importing FAISS may emit a `DeprecationWarning`.

**Files:** `tech_support_agent.py`, `build_knowledge_base.py`, `faiss_index/`.

## Embeddings

**Purpose:** turn PDF chunks and queries into vectors.
**Why:** required by FAISS.

**How it works here:** `OpenAIEmbeddings` against Gemini's OpenAI-compatible endpoint:

```python
OpenAIEmbeddings(
    model="gemini-embedding-2",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    api_key=GEMINI_API_KEY,
    check_embedding_ctx_length=False,
    model_kwargs={"encoding_format": "float"},
)
```

**Configuration:** `GEMINI_API_KEY`; model is hard-coded to `gemini-embedding-2` in both build and runtime scripts.

**Failure scenarios:** auth/quota/network errors; model retirement; dimension changes invalidating the index. There is no embedding fallback.

**Files:** `tech_support_agent.py`, `build_knowledge_base.py`.

## RAG (retrieval-augmented generation)

**Purpose:** ground answers in the internal VPN guide.

**How it works here:**

1. PDF → pages → 1,000-character chunks with 200-character overlap.
2. Chunks → Gemini embeddings → FAISS.
3. Runtime query → FAISS top-4 retrieval.
4. Retrieved text is returned as the `search_vpn_knowledge_base` tool result.
5. The executor may use it in the answer.
6. The evaluator sees the retrieval record and scores `rag_grounding`.

**Configuration:** FAISS index, embedding key, retriever `k=4`.

**Failure scenarios:** no retrieval is attempted unless the model calls the tool; retrieval can return irrelevant chunks; the judge may penalize grounding but does not re-run retrieval. A failed retrieval becomes an `ERROR:` tool result.

**Files:** `build_knowledge_base.py`, `support_agent/tools.py`, `support_agent/graph.py`.

## SQLite

**Purpose:** local operational data and analytics.
**Why:** zero-infrastructure persistence for a demo.

**How it works here:**

- `support_agent/db.py` handles path resolution, connections, commits/rollbacks, and the base schema.
- `support_agent/improvement.py` owns the analytics schema.
- Every tool call uses a short-lived connection through `db_connection()`.
- `init_db.py` creates the schema and seeds Alice/Bob.

**Configuration:**

| Variable | Default | Effect |
| --- | --- | --- |
| `SUPPORT_DB_PATH` | `<repo>/support_demo.db` | Path for both operational and analytics tables. |

**Failure scenarios:**

- unwritable directory/path → connection error, surfaced as a tool error (for tool calls) or analytics warning (for analytics);
- locked database under concurrent writers → `sqlite3.OperationalError`;
- schema drift/corruption → query errors;
- no migration framework; schema uses `CREATE TABLE IF NOT EXISTS`, so removed/renamed columns are not migrated.

**Files:** `support_agent/db.py`, `support_agent/tools.py`, `support_agent/improvement.py`, `init_db.py`.

## Pydantic

**Purpose:** structured schemas and validation.
**Why:** planner/judge structured output and the regression dataset need typed, validated objects.

**How it works here:**

- `ExecutionPlan` / `PlanTask` for planner output;
- `EvaluationResult` for judge output (score bounds 0–100);
- `RegressionCase` for dataset cases.

`_structured_invoke` constructs or validates these models. Invalid output raises and triggers planner fallback or judge unverified handling.

**Configuration:** none.

**Failure scenarios:** validation errors on malformed model output; caught by the node-level exception handling.

**Files:** `support_agent/graph.py`, `support_agent/regression.py`.

## LangSmith

**Purpose:** optional tracing/observability.
**Why:** inspect graph/node/tool/judge behavior when debugging or evaluating.

**How it works here:**

- `configure_langsmith()` normalizes env config but never enables tracing implicitly.
- `run_config()` supplies run name, recursion limit, tags, and metadata.
- `annotate_run()` adds node metadata to the active run tree.
- LangChain/LangGraph perform the actual trace emission.

**Configuration:**

```dotenv
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=...
LANGCHAIN_PROJECT=vpn-support-agent
```

**Failure scenarios:**

- missing key while enabled → warning; LangChain skips tracing;
- network/service errors in tracing → helpers catch/swallow; tracing must not break support;
- tracing sends prompts/messages to LangSmith when enabled, so review retention/privacy;
- live tracing was not validated in this environment (no key).

**Files:** `support_agent/tracing.py`, calls in `support_agent/graph.py`, `tech_support_agent.py`.

## python-dotenv

**Purpose:** load local environment variables from `.env`.

**How it works here:**

- `tech_support_agent.py`, `build_knowledge_base.py`, `init_db.py` call `load_dotenv(override=True)`;
- `support_agent/improvement.py` loads `<repo>/.env` in its CLI;
- `tests/test_live_integrations.py` loads the repo `.env` without override.

**Configuration:** `.env` copied from `.env.example`.

**Failure scenarios:** missing `.env` is fine if real environment variables are set; `override=True` means `.env` wins over pre-existing environment values, which can surprise CI users. Secrets in `.env` must never be committed.

**Files:** as above, plus `.env.example`, `.gitignore`.

## pytest

**Purpose:** deterministic and opt-in live testing.

**How it works here:**

- `pyproject.toml` sets `testpaths=["tests"]` and `addopts="-q"`;
- registers a custom `integration` marker;
- `tests/conftest.py` provides a temporary SQLite DB and scripted LLMs;
- live tests are skipped unless `RUN_LIVE_TESTS=1` and `GEMINI_API_KEY` are set;
- 39 tests pass and 2 live tests skip by default.

**Configuration:** none beyond optional live env vars.

**Failure scenarios:** live tests fail on API/network/model errors rather than being silently skipped when explicitly enabled; deterministic tests require no network but do import the test package.

**Files:** `tests/`, `pyproject.toml`, `requirements-dev.txt`.

## Ruff

**Purpose:** linting/import ordering.

**How it works here:** `pyproject.toml` selects `E`, `F`, `I`, ignores `E402` (demo scripts call `load_dotenv()` before imports) and `E501` (long prompt strings). Line length is 88.

**Configuration:** run `ruff check . --exclude .venv`.

**Failure scenarios:** style/import violations fail the check; no auto-fix is configured.

**Files:** `pyproject.toml`, all Python files.

## Internal modules and how they communicate

| Module | Talks to | Contract |
| --- | --- | --- |
| `tech_support_agent.py` | graph, state, tools, prompts, tracing, improvement, db, FAISS/Gemini | Builds `agent`, invokes with carried state, prints `final_response`. |
| `support_agent/graph.py` | state, prompts, tools, tracing, improvement | Consumes LLMs/tools, returns state deltas; imports analytics lazily. |
| `support_agent/state.py` | graph, CLI, regression | Defines state schema and carry contract. |
| `support_agent/tools.py` | db | Pure tool implementations; no business guard. |
| `support_agent/db.py` | tools, improvement, init_db | Connection/schema helpers; `SUPPORT_DB_PATH` read from environment. |
| `support_agent/improvement.py` | db, prompts, graph (called lazily) | Best-effort analytics; never raises into support. |
| `support_agent/regression.py` | graph (via injected agent), state, tracing, improvement | Runs fixed cases and persists summaries. |
| `support_agent/tracing.py` | LangSmith/LangChain, prompts | Optional metadata; no-op when disabled. |

## Integration sequence

```mermaid
sequenceDiagram
    participant Env as .env
    participant App as tech_support_agent
    participant Gemini
    participant Emb as Gemini embeddings
    participant FAISS
    participant Graph
    participant SQLite
    participant LS as LangSmith

    Env->>App: GEMINI_API_KEY, model, DB path, tracing flags
    App->>Gemini: construct ChatGoogleGenerativeAI
    App->>Emb: construct embeddings client
    App->>FAISS: load_local(faiss_index, embeddings)
    App->>Graph: build_agent(llm, llm, llm, tools)
    Graph->>SQLite: tool calls (tickets/users)
    Graph->>SQLite: analytics (best effort)
    Graph->>Gemini: planner/executor/judge calls
    Graph-->>LS: traces + annotations (optional)
    Graph-->>App: final_response
```

## Failure-scenario summary

| Component | Typical failure | Behavior |
| --- | --- | --- |
| Gemini chat | timeout/quota/503 | Planner fallback, executor escalation, or judge unverified depending on role. |
| Gemini embeddings | auth/network/model error | Startup fails when loading/using FAISS; retrieval tool returns `ERROR:` if invoked later. |
| FAISS | missing/corrupt/mismatched index | Startup fails. |
| SQLite operational | locked/unwritable | Tool raises → `ERROR:` result; conversation may continue. |
| SQLite analytics | locked/unwritable | Warning logged; evaluation/tool call still completes. |
| LangSmith | missing key/service error | Warning or silent no-op. |
| Planner output | invalid structured output | Fallback plan; execution continues. |
| Judge output | invalid/timeout | Unverified escalation, no false pass. |
| Executor | API error | Escalation draft, evaluator runs, correction may retry. |
| Tool | exception | `ERROR:` result, failure record. |
| Tool policy | rule violation | `BLOCKED:` result, failure record. |
