# Execution Flow

This document traces the application from process startup through one user turn and into the next turn. All references are to actual functions in the current source.

## 1. Application startup

### 1.1 Entry point

Two equivalent commands start the CLI:

```bash
python tech_support_agent.py
python main.py
```

`main.py` simply imports `main` from `tech_support_agent` and calls it under `__main__`.

### 1.2 Environment loading

At import time, `tech_support_agent.py` runs:

```python
load_dotenv(override=True)
```

This loads `.env` from the current working directory (python-dotenv search behavior). Existing process environment values are overridden by `.env` values because `override=True`.

### 1.3 LangSmith configuration

`configure_langsmith()` is called at import. It:

- reads `LANGCHAIN_TRACING_V2`, `LANGCHAIN_API_KEY`, `LANGCHAIN_PROJECT`;
- sets the default project name if tracing is enabled;
- warns if tracing is enabled without a key;
- never enables tracing implicitly.

### 1.4 Lazy runtime initialization

Importing `tech_support_agent.py` does **not** construct the Gemini chat model,
embeddings, FAISS store, tools, or compiled graph. Instead, factories are
resolved on first attribute access through PEP 562 `__getattr__` (or when
`main()` / `build_web_agent()` needs them), so tests and helpers such as
`_profile_tools()` work without provider credentials. The original module
attributes remain available unchanged: `llm`, `embeddings`, `vectorstore`,
`retriever`, `kb_tool`, `tools`, `llm_with_tools`, and `agent`.

### 1.5 Gemini initialization (on first use)

`tech_support_agent.py` reads at call time:

- `GEMINI_API_KEY` (required for actual model calls);
- `GEMINI_MODEL` (default `gemini-3.1-flash-lite`);
- `GEMINI_THINKING_LEVEL` (default `minimal`, empty omits it).

It constructs `llm = ChatGoogleGenerativeAI(...)` with `timeout=60` and `max_retries=2`,
cached for the process.

### 1.6 Embedding initialization (on first use)

It constructs embeddings through `build_runtime_embeddings(api_key=GEMINI_API_KEY)`,
which uses `OpenAIEmbeddings` pointed at the Gemini OpenAI-compatible endpoint:

```python
OpenAIEmbeddings(
    model="gemini-embedding-2",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    api_key=GEMINI_API_KEY,
    check_embedding_ctx_length=False,
    model_kwargs={"encoding_format": "float"},
)
```

### 1.7 FAISS loading (on first use)

```python
vectorstore = FAISS.load_local(
    str(BASE_DIR / "faiss_index"),
    embeddings,
    allow_dangerous_deserialization=True,
)
```

The runtime also checks index freshness and logs a warning (or refreshes when
`NEXUS_AUTO_REFRESH_KB=1`). If `faiss_index/` is missing or incompatible with
the embedding model, this step raises when the vector store is first needed.

### 1.8 Retriever and tool registration (on first use)

```python
retriever = vectorstore.as_retriever(search_kwargs={"k": 4})
kb_tool = build_runtime_kb_tool(vectorstore, rerank_llm=llm)
tools = [kb_tool, *DEFAULT_SUPPORT_TOOLS]
```

This yields:

- `search_vpn_knowledge_base`
- `create_support_ticket`
- `check_vpn_user`
- `update_ticket`
- `provision_vpn_user`

### 1.9 LangGraph construction (on first use)

```python
agent = build_agent(
    executor_llm=llm,
    planner_llm=llm,
    judge_llm=llm,
    tools=tools,
)
```

`build_agent()` creates structured-output chains, binds tools to the executor, defines the six nodes, wires START/END and conditional edges, and returns `builder.compile()`.

`register_prompt_version(PROMPT_VERSION, config, notes)` is called in a `try/except`
when an agent is built; analytics failure does not block startup.

### 1.10 CLI setup

`main()` calls `_configure_logging()` (reads `LOG_LEVEL`, default `INFO`), prints the model and tracing status, and initializes:

```python
state = {"messages": []}
```

## 2. One user turn

### 2.1 User input

The CLI reads a line with `input("You: ")`. `quit`, `exit`, `EOFError`, or `KeyboardInterrupt` ends the loop.

The CLI appends a `HumanMessage`:

```python
state["messages"] = list(state.get("messages") or []) + [
    HumanMessage(content=user_input)
]
```

### 2.2 State initialization and invocation

```python
result = agent.invoke(state, config=run_config(run_name="vpn-support-cli"))
```

Because there is no checkpointer, the passed dictionary is the entire state. Missing fields are allowed because `AgentState` is `total=False`.

### 2.3 Planner execution

`planner_node(state)`:

1. `turn_id = _human_turn_id(messages)` — the count of `HumanMessage`s.
2. `previous_turn = state.get("current_turn")`.
3. `is_new_turn = previous_turn != turn_id`.

On a **new turn**, it resets:

- `current_turn`
- `evaluation`, `evaluation_score`, `evaluation_feedback`
- `best_response`, `best_score = -1`
- `correction_attempts`, `correction_instructions`, `correction_target`
- `replan_count`, `executor_iterations`
- `current_step`, `draft_response`, `final_response`
- `execution_status = "planning"`, `error = ""`

If there is a pending consent action and the latest human message is a decline, it clears `pending_consent_action` and `pending_consent_turn`.

On a **replan** (same turn), it does not reset these fields; it increments `replan_count` and sets `execution_status = "replanning"`.

It builds the planner context and calls `_structured_invoke(planner_chain, ExecutionPlan, messages)`.

On success, it writes the goal, task list, plan summary, `requires_tools`, `plan_status="planned"`, and `execution_status="executing"`.

On failure, it writes a single-task fallback plan with `plan_status="fallback"`, a redacted error note, and also continues with `execution_status="executing"`.

### 2.4 Plan generation

The plan is a list of dicts like:

```python
[
    {"step": 1, "description": "Search the VPN guide.", "tool_hint": "search_vpn_knowledge_base"},
    {"step": 2, "description": "Summarise the steps.", "tool_hint": None},
]
```

An empty task list is replaced by one generic task. The plan is injected into the executor prompt; it is **not** a deterministic script.

### 2.5 Executor execution

`executor_node(state)`:

1. Reads `turn_id` and increments `executor_iterations`.
2. If `iterations > max_tool_iterations` (default 6), returns an escalation message, sets `error="Maximum tool iterations reached."`, `execution_status="evaluating"`, and stops.
3. Builds `EXECUTOR_SYSTEM_PROMPT` with the business rules and current context.
4. Invokes `executor_chain` with `[SystemMessage(...), *messages]`.
5. Normalizes the response to an `AIMessage`.
6. If the message has `tool_calls`, sets `draft_response=""` and `execution_status="executing"`.
7. If there are no tool calls, sets `draft_response` to the text and `execution_status="evaluating"`.
8. Sets `current_step = min(iterations, plan_length)`.

If the invocation raises, it returns a generic escalation `AIMessage`, `error=<redacted>`, `execution_status="evaluating"`.

Routing then calls `route_after_executor()`:

```python
has_tool_calls = bool(last_ai_message.tool_calls)
if has_tool_calls and executor_iterations <= max_tool_iterations:
    return "tools"
return "evaluator"
```

### 2.6 Tool invocation and result processing

`tools_node(state)` processes the **last** `AIMessage`'s tool calls.

For each call:

1. Resolve `tool = tool_registry.get(tool_name)`.
2. Compute `key = _operation_key(tool_name, args, turn_id)`.
3. If the tool is a side-effect tool and the key is in `completed_operations`, replay the cached result with `skipped_duplicate=True`; do not invoke SQLite.
4. Otherwise, call `_guard_tool_call(...)`.
5. If the guard returns a reason, produce `BLOCKED: <reason>`.
6. Otherwise, call `tool.invoke(args)`.
7. If the tool raises, produce `ERROR: <redacted>`.
8. Build a result record and a `ToolMessage`.
9. On a successful side effect, record it in the ledger and run `_transition_consent_after_tool(...)`.
10. On a successful knowledge-base search, append to `retrieved_context`.
11. On any blocked/failed call, append to `tool_failures` and record a failed tool event.

The node returns deltas; reducers append `tool_results`, `tool_failures`, and `retrieved_context`, and merge `completed_operations`/`active_tickets`.

Control then returns to `executor_node` for the next round.

### 2.7 Evaluator execution

`evaluator_node(state)`:

1. Chooses the draft: `_last_ai_text(messages) or state["draft_response"]`. `_last_ai_text` ignores AI messages that still have tool calls.
2. Filters tool results, retrieved context, failures, and completed operations to the current `turn_id`.
3. Builds the evaluation context (threshold, prompt version, goal, plan, conversation, evidence, executor error, consent, correction attempt, draft).
4. Calls `_structured_invoke(judge_chain, EvaluationResult, messages)`.
5. On success: `verification_status="verified"`.
6. On any exception: `_heuristic_evaluation()` returns score 0, `passed=False`, `verification_status="unavailable"`, and the reason notes the judge was unavailable.
7. Adds `threshold`, `judge_fallback`, and `prompt_version`.
8. Appends issues for an empty draft or `state["error"]`.
9. Updates `best_response`/`best_score` if the draft has a higher score.
10. Recomputes `passed` as:

```python
passed = judge_passed
         and verification_status == "verified"
         and score >= threshold
```

11. Sets `execution_status` to one of `evaluation_unavailable`, `evaluated_pass`, `evaluated_fail`.

> **Source-code discrepancy:** step 8 temporarily sets `passed=False` for an empty draft or executor error, but step 10 recomputes `passed` without re-checking those conditions. The current code therefore relies on the judge returning `passed=False` (or a low score) in those cases. This is documented rather than silently claimed as a hard guarantee.

Analytics recording (`_record_evaluation_safe`) is best-effort and never raises to the graph.

### 2.8 Evaluation decision

`route_after_evaluation()`:

| Condition | Route |
| --- | --- |
| `verification_status == "unavailable"` | `finalize` immediately |
| `evaluation.passed` | `finalize` |
| `correction_attempts >= max_correction_attempts` | `finalize` |
| otherwise | `correction` |

### 2.9 Correction or replanning

`correction_node(state)`:

1. Increments `correction_attempts`.
2. Reads issues and suggestions.
3. Decides target:
   - `"planner"` if `evaluation.needs_replan` is true **or** any issue contains a `PLAN_ISSUE_KEYWORDS` word (`plan`, `planning`, `tool selection`, `wrong tool`, `missing step`, `missing tool`, `replan`);
   - otherwise `"executor"`.
4. Builds correction instructions with attempt number, score, reason, issues, and required fixes.
5. If the last AI message has no tool calls and has an `id`, adds `RemoveMessage(id=...)` so the rejected draft leaves the conversation.
6. Resets `executor_iterations=0`, `draft_response=""`, `error=""`.
7. Sets `execution_status` to `"replanning"` (planner target) or `"correcting"` (executor target).

`route_after_correction()` returns `"planner"` for a planner target, otherwise `"executor"`.

On a replan, `planner_node` sees the same `turn_id`, so `is_new_turn=False`; it increments `replan_count`, preserves audit state, and includes the correction brief in the planner context.

### 2.10 Retry handling

Bounds:

| Bound | Default | Where |
| --- | --- | --- |
| Evaluation pass threshold | 80 | `build_agent(evaluation_threshold=...)` |
| Correction attempts | 2 | `build_agent(max_correction_attempts=...)` |
| Executor iterations | 6 | `build_agent(max_tool_iterations=...)` |
| LangGraph recursion | 60 | `tracing.run_config()` |

Correction attempts count successful passes through `correction_node`. At the limit, `route_after_evaluation` finalizes instead of correcting again. The executor loop is separately bounded by `max_tool_iterations`.

### 2.11 Final response

`finalize_node(state)`:

- Gets `last_text = _last_ai_text(messages)`, `best_response`, and a generic fallback.
- If `evaluation.passed`:
  - final text = last text, else best response, else fallback;
  - status = `"completed"`.
- Else if `verification_status == "unavailable"`:
  - final text = last text or best response or fallback;
  - status = `"unverified"`;
  - appends: "I couldn't verify this answer automatically, so I'm escalating the remaining details to the IT team."
- Else:
  - final text = best response or last text or fallback;
  - status = `"escalated"`;
  - appends: "I wasn't able to fully verify this answer, so I'm escalating the remaining details to the IT team."
- If final text differs from the last AI text, it removes the last AI message (if it has an id and no tool calls) and appends a new `AIMessage` with the final text.

### 2.12 State carry-forward to the next turn

The CLI:

```python
state = carry_state(result)
```

`carry_state()` keeps only:

- `messages`
- `tool_results`
- `retrieved_context`
- `completed_operations`
- `pending_consent_action`
- `pending_consent_turn`
- `active_tickets`
- `current_turn`
- `tool_failures`

It drops plans, evaluation, best response, correction fields, drafts, final response, status, and error. On the next turn, `planner_node` resets those ephemeral fields anyway.

The CLI prints `result["final_response"]` before carrying. It does not store the conversation outside the process.

## Normal successful execution

```mermaid
sequenceDiagram
    actor Employee
    participant CLI as tech_support_agent.main
    participant Planner
    participant Executor
    participant Tools as tools_node
    participant KB as search_vpn_knowledge_base
    participant Judge as evaluator_node
    participant Final as finalize_node

    Employee->>CLI: "How do I install the VPN on Windows?"
    CLI->>Planner: state + HumanMessage
    Planner->>Planner: turn_id=1, reset ephemeral fields
    Planner-->>Executor: ExecutionPlan (RAG search + answer)
    Executor->>Tools: AIMessage(tool_calls=[search_vpn_knowledge_base])
    Tools->>KB: invoke(query)
    KB-->>Tools: retrieved text (k=4)
    Tools-->>Executor: ToolMessage + tool_results + retrieved_context
    Executor->>Executor: draft answer, no tool calls
    Executor-->>Judge: draft + plan + evidence
    Judge-->>Judge: score >= 80, passed=true, verified
    Judge-->>Final: route passed -> finalize
    Final-->>CLI: final_response, execution_status="completed"
    CLI-->>Employee: answer
```

## Tool failure flow

```mermaid
flowchart TD
    A["Executor emits tool call"] --> B{"Tool exists?"}
    B -- no --> C["BLOCKED: Unknown tool"]
    B -- yes --> D{"Cached side effect?"}
    D -- yes --> E["Replay cached result<br/>skipped_duplicate=true"]
    D -- no --> F{"_guard_tool_call"}
    F -- reason --> G["BLOCKED: reason"]
    F -- allowed --> H["tool.invoke(args)"]
    H -- exception --> I["ERROR: redacted message"]
    H -- success --> J["Record success"]
    C --> K["tool_failures + ToolMessage(status=error)"]
    G --> K
    I --> K
    J --> L["ToolMessage(status=success)"]
    E --> L
    K --> M["Executor sees result and may retry differently"]
    L --> M
```

The evaluator receives current-turn `tool_failures`. A failed tool does not automatically fail the evaluation, but the judge is instructed to check whether failures were handled and not reported as success.

## Evaluation failure flow

```mermaid
sequenceDiagram
    participant Executor
    participant Judge as evaluator_node
    participant Route as route_after_evaluation
    participant Correction
    participant Final as finalize_node

    Executor-->>Judge: draft
    Judge-->>Judge: score=55, passed=false, issues
    Judge-->>Route: evaluation
    Route-->>Correction: attempts (0) < max (2)
    Correction->>Correction: attempts=1, remove rejected draft
    Correction-->>Executor: correction_instructions
    Executor-->>Judge: improved draft
    Judge-->>Route: score=91, passed=true
    Route-->>Final: passed
    Final-->>Final: execution_status="completed"
```

## Correction flow

```mermaid
flowchart TD
    A["Evaluator returns failure"] --> B{"verification unavailable?"}
    B -- yes --> C["Finalize as unverified"]
    B -- no --> D{"attempts >= max?"}
    D -- yes --> E["Finalize with best response + escalation"]
    D -- no --> F["correction_node"]
    F --> G{"needs_replan or plan keyword?"}
    G -- yes --> H["correction_target=planner"]
    G -- no --> I["correction_target=executor"]
    H --> J["route_after_correction -> planner"]
    I --> K["route_after_correction -> executor"]
    J --> L["Planner produces revised plan (same turn)"]
    L --> M["Executor re-runs"]
    K --> M
    M --> N["Evaluator re-evaluates"]
```

## Replanning flow

A replan is not a new user turn. The human message count is unchanged, so `planner_node` sees `is_new_turn=False`. It:

- increments `replan_count`;
- sets `execution_status="replanning"`;
- passes the current plan and correction instructions to the planner;
- preserves `correction_attempts` and the audit collections.

The planner is instructed to fix planning/tool-selection issues and produce a revised plan. The executor then runs the new plan.

## Retry exhaustion flow

With the defaults (`max_correction_attempts=2`):

1. Initial draft is evaluated and fails (`correction_attempts=0`).
2. Correction 1 runs, executor/planner retries (`correction_attempts=1`).
3. Evaluation fails again; correction 2 runs (`correction_attempts=2`).
4. Evaluation fails again; `route_after_evaluation` sees `2 >= 2` and finalizes.
5. `finalize_node` returns `best_response` (highest-scoring non-empty draft) and appends the escalation note; `execution_status="escalated"`.

If no non-empty draft ever existed, it returns the generic fallback.

## Judge API unavailable flow

```mermaid
sequenceDiagram
    participant Executor
    participant Judge as evaluator_node
    participant Heuristic as _heuristic_evaluation
    participant Route as route_after_evaluation
    participant Final as finalize_node

    Executor-->>Judge: draft
    Judge->>Judge: judge_chain.invoke raises / malformed output
    Judge->>Heuristic: fallback
    Heuristic-->>Judge: score=0, passed=false, verification_status="unavailable"
    Judge->>Judge: execution_status="evaluation_unavailable"
    Judge-->>Route: evaluation
    Route-->>Final: verification unavailable -> finalize
    Final->>Final: execution_status="unverified"
    Final-->>Final: last/best answer + "couldn't verify" escalation note
```

Key properties:

- no false pass;
- no wasted correction attempts;
- the unverified answer is still shown, but explicitly labeled as unverified and escalated;
- `evaluation.judge_fallback=True`.

## Consent-required operation flow

The consent workflow spans at least two user turns:

```mermaid
sequenceDiagram
    actor Employee
    participant Planner
    participant Executor
    participant Tools
    participant DB as SQLite

    Note over Employee,Tools: Turn 1
    Employee->>Planner: "My name is Bob Smith. VPN is down."
    Planner->>Executor: plan: create ticket
    Executor->>Tools: create_support_ticket(Bob Smith, ...)
    Tools->>DB: INSERT ticket
    Tools->>Tools: active_tickets[Bob]=T-xxxxxx<br/>pending_consent_action="check_vpn_user"<br/>pending_consent_turn=1
    Executor-->>Employee: "Ticket T-xxxxxx created. May I check your VPN status?"

    Note over Employee,Tools: Turn 2
    Employee->>Planner: "Yes, please check."
    Planner->>Executor: new turn, consent pending
    Executor->>Tools: check_vpn_user(Bob Smith)
    Tools->>Tools: guard: ticket exists, pending action matches,<br/>turn 2 > consent turn 1, affirmative text
    Tools->>DB: SELECT status, reactivate if inactive
    Tools->>Tools: clear consent (active) or set provision consent (not found)
    Executor-->>Employee: result and next step
```

If turn 2 is not affirmative, the guard blocks the call with a consent message. If turn 2 is a decline, the planner clears the pending action before the executor runs.

## Status value reference

| `execution_status` | Set when |
| --- | --- |
| `planning` | Planner starts a new turn. |
| `replanning` | Planner is re-entered for a correction, or correction targets the planner. |
| `executing` | Executor produced tool calls; tools ran and control returns to executor. |
| `correcting` | Correction targets the executor. |
| `evaluating` | Executor produced a draft, hit an error, or hit the iteration limit; evaluator will run. |
| `evaluated_pass` | Evaluator passed. |
| `evaluated_fail` | Evaluator failed but did not finalize yet. |
| `evaluation_unavailable` | Judge failed; unverified. |
| `completed` | Finalize accepted a verified passing answer. |
| `escalated` | Finalize returned the best attempt with a failure/escalation note. |
| `unverified` | Finalize received a judge-outage result. |

`evaluated_pass`/`evaluated_fail` are transient; `finalize_node` overwrites them with `completed`/`escalated`/`unverified`.

## CLI example (actual behavior)

```text
You: My VPN stopped working. My name is Bob Smith.
Agent: ... ticket created, ticket ID repeated, asks to check status ...

You: Yes, please check it.
Agent: ... check_vpn_user runs, Bob is reactivated, asks to retry ...

You: It works now.
Agent: ... update_ticket to resolved ...
```
