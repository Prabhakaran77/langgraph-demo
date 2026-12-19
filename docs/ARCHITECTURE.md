# Architecture

This document describes the technical architecture of the current implementation. It distinguishes deterministic code behavior from behavior that is prompt-guided or dependent on an external service.

## Architectural layers

```mermaid
flowchart TB
    subgraph Presentation["Presentation"]
        CLI["CLI loop<br/>tech_support_agent.py::main"]
        MAIN["main.py"]
        REG["regression CLI<br/>support_agent/regression.py"]
        IMP["improvement CLI<br/>support_agent/improvement.py"]
    end

    subgraph Orchestration["Orchestration"]
        GRAPH["Compiled StateGraph<br/>support_agent/graph.py"]
        STATE["AgentState + reducers<br/>support_agent/state.py"]
        ROUTE["Conditional routing"]
    end

    subgraph Intelligence["LLM layer"]
        PLANNER["Planner"]
        EXECUTOR["Executor"]
        JUDGE["Judge"]
        GEMINI["Gemini chat model<br/>gemini-3.1-flash-lite default"]
    end

    subgraph Knowledge["Knowledge layer"]
        KBTOOL["search_vpn_knowledge_base"]
        RETRIEVER["FAISS retriever k=4"]
        INDEX["faiss_index/"]
        EMB["Gemini embeddings<br/>gemini-embedding-2"]
        PDF["vpn_user_guide.pdf"]
        BUILD["build_knowledge_base.py"]
    end

    subgraph Tooling["Tool layer"]
        GUARD["Policy and consent guards"]
        LEDGER["Completed-operation ledger"]
        TOOLS["SQLite tools"]
    end

    subgraph Persistence["Persistence"]
        DB["SQLite<br/>tickets / vpn_user_access"]
        ANALYTICS["SQLite analytics<br/>evaluation_history / tool_events / ..."]
    end

    subgraph Observability["Observability"]
        LOGS["Application logging"]
        LS["LangSmith (optional)"]
    end

    CLI --> GRAPH
    MAIN --> CLI
    REG --> GRAPH
    GRAPH --> PLANNER
    GRAPH --> EXECUTOR
    GRAPH --> JUDGE
    PLANNER --> GEMINI
    EXECUTOR --> GEMINI
    JUDGE --> GEMINI
    EXECUTOR --> GUARD
    GUARD --> TOOLS
    GUARD --> LEDGER
    TOOLS --> DB
    EXECUTOR --> KBTOOL
    KBTOOL --> RETRIEVER
    RETRIEVER --> INDEX
    INDEX --> EMB
    BUILD --> PDF
    BUILD --> EMB
    BUILD --> INDEX
    JUDGE --> ANALYTICS
    TOOLS --> ANALYTICS
    GRAPH --> LOGS
    GRAPH -. optional .-> LS
    STATE --> GRAPH
    GRAPH --> ROUTE
```

## LLM layer

### Gemini integration

`tech_support_agent.py` creates one shared `ChatGoogleGenerativeAI` instance:

```python
_llm_kwargs = {
    "model": GEMINI_MODEL,          # default "gemini-3.1-flash-lite"
    "api_key": GEMINI_API_KEY,
    "timeout": 60,
    "max_retries": 2,
}
if GEMINI_THINKING_LEVEL:          # default "minimal"; empty omits it
    _llm_kwargs["thinking_level"] = GEMINI_THINKING_LEVEL
llm = ChatGoogleGenerativeAI(**_llm_kwargs)
```

The same instance is passed as `executor_llm`, `planner_llm`, and `judge_llm` to `build_agent()`. Roles are separated by prompt, not by separate model instances.

- `GEMINI_API_KEY` is required for real use. If absent, client construction or invocation fails; there is no offline LLM fallback.
- `GEMINI_MODEL` overrides the model.
- `GEMINI_THINKING_LEVEL` defaults to `minimal`; some models reject it, so it can be set empty.
- `timeout=60` and `max_retries=2` are SDK-level settings. The graph also has its own correction/iteration bounds.

### Executor LLM

`build_agent()` tries:

```python
executor_chain = executor_llm.bind_tools(tool_list) if tool_list else executor_llm
```

If `bind_tools` raises, it falls back to the raw LLM. The executor is invoked with:

- a `SystemMessage` built from `EXECUTOR_SYSTEM_PROMPT` with business rules, goal, plan, consent, tickets, completed operations, and correction feedback;
- the full `messages` list.

The model can return tool calls or text. Text becomes `draft_response`; tool calls are routed to `tools_node`.

### Planner LLM

`planner_chain = planner_llm.with_structured_output(ExecutionPlan)`. On exception the raw planner LLM is used, and `_structured_invoke()` still accepts a Pydantic object, a dict, or JSON text.

The planner receives a JSON context containing:

- latest user message and formatted conversation;
- available tool names;
- current plan (empty on a new turn);
- correction instructions/evaluator feedback (empty on a new turn);
- completed operations for this turn;
- pending consent action;
- active tickets;
- instructions to plan only for the latest message, reuse completed operations, and respect consent.

Planner failure is non-fatal: the node emits a one-task fallback plan with `plan_status="fallback"` and a redacted error note.

### Judge LLM

`judge_chain = judge_llm.with_structured_output(EvaluationResult)`. The judge receives a JSON context with threshold, prompt version, goal, plan, conversation, current-turn tool results/failures, retrieved context, executor error, completed operations, pending consent, correction attempt, and draft response.

The judge is instructed to return six 0–100 dimension scores, a holistic score, `passed`, `issues`, `evaluation_reason`, `correction_suggestions`, and `needs_replan`. The graph recomputes `passed` (see below).

### Structured output

`_structured_invoke(chain, schema, messages)`:

1. calls `chain.invoke(list(messages))`;
2. returns the result directly if it is already the schema type;
3. constructs `schema(**result)` if it is a dict;
4. otherwise extracts JSON (removing ```` ```json ```` fences and surrounding text) and calls `schema.model_validate_json()`.

Any exception in the planner/judge path is caught by the calling node.

### Model configuration and error handling

| Failure | Handling |
| --- | --- |
| Planner structured output fails | Safe one-task fallback; `plan_status="fallback"`; execution continues. |
| Executor invocation raises | Escalation `AIMessage`, `execution_status="evaluating"`, `error` set to redacted exception. |
| Executor exceeds tool iterations | Escalation message, `error="Maximum tool iterations reached."`, routes to evaluator. |
| Judge invocation/parsing fails | `_heuristic_evaluation()` with score 0, `passed=False`, `verification_status="unavailable"`; routes directly to finalize. |
| Judge returns malformed JSON | Same as judge failure. |
| Tool raises | `ERROR: ...` tool result, failure record, `success=False`. |
| Tool blocked by policy | `BLOCKED: ...` tool result, failure record, `success=False`. |

Errors are redacted by `_safe_error()` for `api_key`, `token`, `secret`, and `authorization` assignments, truncated to 400 characters. Logs do not print user message text or tool arguments/results.

## Orchestration layer

### LangGraph and StateGraph

`build_agent()` creates:

```python
builder = StateGraph(AgentState)
builder.add_node("planner", planner_node)
builder.add_node("executor", executor_node)
builder.add_node("tools", tools_node)
builder.add_node("evaluator", evaluator_node)
builder.add_node("correction", correction_node)
builder.add_node("finalize", finalize_node)
```

`AgentState` is a `TypedDict` with reducers, so each node returns only its delta.

### Edges

| From | To | Type |
| --- | --- | --- |
| `START` | `planner` | fixed |
| `planner` | `executor` | fixed |
| `executor` | `tools` / `evaluator` | conditional (`route_after_executor`) |
| `tools` | `executor` | fixed |
| `evaluator` | `correction` / `finalize` | conditional (`route_after_evaluation`) |
| `correction` | `planner` / `executor` | conditional (`route_after_correction`) |
| `finalize` | `END` | fixed |

### Graph diagram

```mermaid
stateDiagram-v2
    [*] --> Planner
    Planner --> Executor
    Executor --> Tools: last AI message has tool calls\nand iterations <= max
    Executor --> Evaluator: no tool calls,\nor iteration limit reached
    Tools --> Executor
    Evaluator --> Finalize: passed
    Evaluator --> Finalize: verification unavailable
    Evaluator --> Finalize: correction limit reached
    Evaluator --> Correction: failed, attempts remain
    Correction --> Planner: correction_target = planner
    Correction --> Executor: correction_target = executor
    Finalize --> [*]
```

### Conditional routing semantics

`route_after_executor`:

```python
if has_tool_calls and iterations <= max_tool_iterations:
    return "tools"
return "evaluator"
```

`route_after_evaluation`:

1. `verification_status == "unavailable"` → `finalize` (never retries an unverifiable answer);
2. `evaluation.passed` → `finalize`;
3. `correction_attempts >= max_correction_attempts` → `finalize`;
4. otherwise → `correction`.

`route_after_correction`: `"planner"` only when `correction_target == "planner"`, otherwise `"executor"` (including an empty state).

### Compilation and invocation

`build_agent()` returns `builder.compile()`, a standard LangGraph runnable. It is invoked as:

```python
agent.invoke(state, config=run_config(...))
```

The default `run_config()` sets `recursion_limit=60`, tags `["vpn-support", "autonomous-agent"]`, and metadata including the prompt version. There is **no checkpointer** passed to `compile()`.

### Dependency injection for testability

Every LLM is a constructor argument:

```python
build_agent(executor_llm, planner_llm=None, judge_llm=None, tools=None, ...)
```

`planner_llm` and `judge_llm` default to the executor LLM. Tests supply `ScriptedStructuredLLM` and `ScriptedChatLLM` and never call an external API. Tools are injectable, so tests can add a deliberately failing `flaky_lookup` or use temporary SQLite databases.

## Knowledge layer

### RAG architecture

```mermaid
flowchart LR
    PDF["vpn_user_guide.pdf<br/>28 pages"] --> LOAD["PyPDFLoader"]
    LOAD --> SPLIT["RecursiveCharacterTextSplitter<br/>chunk_size=1000, overlap=200"]
    SPLIT --> EMB1["Gemini embeddings<br/>gemini-embedding-2"]
    EMB1 --> FAISS["FAISS.from_documents"]
    FAISS --> SAVE["save_local('faiss_index')"]
    SAVE --> DISK["faiss_index/index.faiss + index.pkl"]

    DISK --> LOADLOCAL["FAISS.load_local(...)"]
    LOADLOCAL --> RET["as_retriever(k=4)"]
    RET --> TOOL["create_retriever_tool<br/>search_vpn_knowledge_base"]
    TOOL --> EXEC["Executor tool call"]
    EXEC --> RESULT["Tool result text"]
    RESULT --> STATE["tool_results + retrieved_context"]
    STATE --> JUDGE["Evaluator context"]
```

### Corpus ingestion and splitting

`build_knowledge_base.py` refreshes the runtime FAISS index from the full corpus
manifest through `support_agent/rag/faiss_index.py`:

- `load_manifest("corpus/manifest.yaml")` and `load_document(spec)` for every active document
- `chunk_document(..., strategy="recursive")` (1,600/200 defaults)
- embeddings through the Gemini OpenAI-compatible endpoint
- `FAISS.from_embeddings(...)` with document metadata for authorization
- `save_local("faiss_index")` after writing a corpus fingerprint

The builder keeps a timestamped backup of the previous index and swaps the new
one in only after a successful build. It is not incremental; rebuilding replaces
the local index. `--check` reports whether the saved fingerprint still matches
the corpus and model.

### Embeddings

`OpenAIEmbeddings` is used with:

```python
model="gemini-embedding-2"
base_url="https://generativelanguage.googleapis.com/v1beta/openai/"
api_key=GEMINI_API_KEY
check_embedding_ctx_length=False
model_kwargs={"encoding_format": "float"}
```

The configuration lives in `support_agent/rag/faiss_index.py` and is shared by
`build_knowledge_base.py` and `tech_support_agent.py`. A mismatch between the
embedding model used to build the index and the one used at runtime would make
retrieval meaningless; the saved fingerprint and startup check make that
mismatch visible.

### FAISS vector store and retriever

At runtime:

```python
vectorstore = FAISS.load_local(
    str(BASE_DIR / "faiss_index"),
    embeddings,
    allow_dangerous_deserialization=True,
)
retriever = vectorstore.as_retriever(search_kwargs={"k": 4})
```

`allow_dangerous_deserialization=True` is required by the FAISS loader because the index contains pickle data. Only load trusted index files.

### Knowledge-base search tool

`build_kb_tool(retriever)` calls `create_retriever_tool` with:

- name `search_vpn_knowledge_base`;
- description mentioning installation, troubleshooting, and configuration.

The tool is read-only and is **not** in `SIDE_EFFECT_TOOL_NAMES`, so it is never deduplicated by the side-effect ledger.

### How retrieved information reaches executor and evaluator

1. The executor calls `search_vpn_knowledge_base(query=...)`.
2. `tools_node` invokes the retriever tool and stores a record in `tool_results` with the full result text.
3. For that tool name and success, it also appends a `retrieved_context` record containing `turn_id`, tool, query, and content.
4. The executor receives the tool result as a `ToolMessage` and can use it in the next iteration.
5. The evaluator receives both `current_turn_tool_results` and `retrieved_context`, so it can judge RAG grounding.
6. `improvement.record_evaluation()` records whether retrieval was used.

There is no automatic retrieval on every question. Retrieval happens only when the planner/executor chooses the tool. The planner is instructed to search for setup/troubleshooting/configuration questions, and the judge penalizes missing retrieval when it was required, but no deterministic guard forces retrieval.

## Tool layer

### Registration

`tech_support_agent.py` builds:

```python
tools = [kb_tool, *DEFAULT_SUPPORT_TOOLS]
```

`build_agent()` converts this into `tool_registry = {tool.name: tool}` and passes the list to `executor_llm.bind_tools(tool_list)`.

### Selection

Tool selection is model-driven. The planner may include `tool_hint` values, and `EXECUTOR_SYSTEM_PROMPT` includes the plan, but the executor's actual `AIMessage.tool_calls` decide what runs.

### Invocation

`tools_node`:

1. finds the last `AIMessage`;
2. iterates its `tool_calls`;
3. normalizes non-dict args to `{"input": args}`;
4. resolves the tool from the registry;
5. checks the idempotency ledger for side-effect tools;
6. runs `_guard_tool_call()`;
7. invokes `tool.invoke(args)` only if allowed;
8. records results/failures, emits `ToolMessage`s, and updates consent/tickets.

### Tool results

Each result record includes:

```python
{
    "turn_id": int,
    "tool": str,
    "args": dict,
    "result": str,
    "success": bool,
    "blocked": bool,
    "skipped_duplicate": bool,
    "timestamp": ISO-8601,
}
```

`ToolMessage.status` is `"success"` or `"error"`. Blocked or failed results are prefixed `BLOCKED:` or `ERROR:`.

### Tool failures

- Unknown tool → blocked.
- Policy violation → blocked.
- Exception → `ERROR: <redacted message>`.
- All failures go to `tool_failures` and `tool_events`.

The executor can inspect the `ToolMessage` and try a different approach. The evaluator sees failures. Correction can recover.

### Side-effect handling

`SIDE_EFFECT_TOOL_NAMES` treats ticket creation, VPN checks (which may reactivate), ticket updates, and provisioning as side effects.

The ledger key is:

```text
{turn_id}:{tool_name}:{identity}
```

where identity is the normalized employee name for ticket/check/provision, the normalized ticket ID for updates, and sorted JSON for any other tool.

A cached successful side-effect result is replayed with `skipped_duplicate=True`; the tool is not invoked and SQLite is not mutated again in that process/turn. The ledger lives in graph state only.

## Persistence layer

### SQLite

SQLite is used for two independent purposes:

1. **Operational demo data** — tickets and VPN user access, written by tools.
2. **Analytics/history** — evaluations, tool events, suggestions, prompt versions, regression runs.

`SUPPORT_DB_PATH` controls both. `get_db_path()` reads it at call time, which lets tests point tools at a temporary database without changing production data.

### Database tables

| Table | Created by | Purpose |
| --- | --- | --- |
| `tickets` | `support_agent/db.py` | Ticket ID, employee, issue, description, reported/updated time, status. |
| `vpn_user_access` | `support_agent/db.py` | Employee → VPN status. |
| `evaluation_history` | `support_agent/improvement.py` | Judge decisions and evidence. |
| `tool_events` | `support_agent/improvement.py` | Tool success/failure telemetry. |
| `improvement_suggestions` | `support_agent/improvement.py` | Proposed changes with review status. |
| `prompt_versions` | `support_agent/improvement.py` | Prompt/config version registry. |
| `regression_runs` | `support_agent/improvement.py` | Fixed-dataset results. |

### What persists between turns

Only when the caller explicitly carries state: conversation messages, tool results, retrieved context, completed operations, pending consent, active tickets, current turn, and tool failures. This is **in-memory** graph state, not a durable store.

### What persists across restarts

SQLite persists tickets, VPN users, evaluations, tool events, suggestions, prompt versions, and regression runs.

SQLite does **not** persist conversation messages, plans, consent, active-ticket mapping in graph state, or the completed-operation ledger. On restart:

- the CLI starts with `state = {"messages": []}`;
- the turn counter restarts at 1;
- previous consent is gone;
- duplicate side effects from a previous process cannot be detected by the in-memory ledger.

A write to `tickets` or `vpn_user_access` from one process is visible to later processes, but the agent has no memory of why it was written.

### Restart behavior and limitations

There is no LangGraph checkpointer, no session ID, and no durable conversation store. `carry_state()` is a caller-side convenience, not persistence. See `docs/STATE_AND_DATA_FLOW.md`.

## Observability

### Logging

`LOGGER = logging.getLogger(__name__)` is used in `graph.py`, `improvement.py`, and `tracing.py`. `tech_support_agent._configure_logging()` sets the level from `LOG_LEVEL` (default `INFO`) and a timestamp/level/logger format.

Logged events include:

- planner task count, requires-tools flag, fallback, and replan;
- executor iteration and tool-call count;
- tool call count, failures, and duplicates;
- evaluator score, pass, verification status, fallback;
- correction attempt and target;
- final status, score, and correction count;
- analytics/tracing failures.

Logs intentionally omit user text, tool arguments/results, and credential values. Exceptions pass through `_safe_error()` before logging.

### LangSmith

LangSmith is optional. `configure_langsmith()` never enables tracing implicitly. When `LANGCHAIN_TRACING_V2` is truthy:

- `run_config()` includes `run_name`, `recursion_limit=60`, tags, and metadata;
- `annotate_run()` adds node-specific metadata to the active run tree;
- LangChain/LangGraph sends traces to the configured project.

If `LANGCHAIN_API_KEY` is missing, a warning is logged and LangChain skips tracing. All tracing helpers are no-ops or defensive when disabled.

### Run configuration and trace annotations

| Node | Annotations |
| --- | --- |
| Planner | prompt version, goal, task count, plan status, tool hints, requires-tools, replan flag |
| Executor | iteration, tool names, correction attempt |
| Tools | tools used, blocked calls, failed calls, duplicate operations, side-effect operations |
| Evaluator | score, passed, verification status, issues, correction attempt, judge fallback |
| Correction | attempt, target, issues |
| Finalize | final status, score, correction attempts |

### Error reporting

- User-facing errors are generic escalations; internal details are not exposed.
- `state["error"]` holds a redacted error string for the evaluator.
- Analytics failures are logged as warnings and never interrupt the conversation.
- Tracing failures are debug-logged and ignored.
