# State and Data Flow

This document explains `AgentState`, the reducers that merge node updates, what survives between turns, and what is durable. It deliberately separates graph state, conversation state, in-process memory, and SQLite persistence.

## State layers

```mermaid
flowchart TB
    subgraph Process["One Python process"]
        subgraph Invocation["One graph.invoke()"]
            GS["Graph state (AgentState)<br/>messages, plan, evidence, evaluation, consent, ledger"]
        end
        CARRY["Carried conversation state<br/>carry_state(result) -> next invoke"]
        INVOKE2["Next graph.invoke()"]
        GS --> CARRY --> INVOKE2
        INVOKE2 --> GS
    end

    subgraph Disk["SQLite (durable across restarts)"]
        OPS["tickets<br/>vpn_user_access"]
        ANALYTICS["evaluation_history<br/>tool_events<br/>improvement_suggestions<br/>prompt_versions<br/>regression_runs"]
    end

    GS -->|tool writes| OPS
    GS -->|analytics writes| ANALYTICS
    CARRY -. not persisted .-> GS

    subgraph Lost["Lost on restart"]
        L1["messages / plans / drafts"]
        L2["pending consent"]
        L3["active ticket mapping"]
        L4["completed-operation ledger"]
        L5["evaluation history in graph state"]
    end
    GS -.-> Lost
```

Key distinction:

- **Graph state** exists for one invocation and is produced by reducers.
- **Conversation state** is the subset explicitly carried to the next invocation; still in memory.
- **In-memory state** includes consent and the dedupe ledger; it does not survive a restart.
- **SQLite operational data** (tickets, VPN users) and **analytics** survive a restart.
- **SQLite does not store graph/conversation state.** There is no checkpointer.

## `AgentState` definition

`support_agent/state.py`:

```python
class AgentState(TypedDict, total=False):
    messages: Annotated[List[AnyMessage], add_messages]
    user_goal: str
    execution_plan: List[dict]
    plan_summary: str
    plan_requires_tools: bool
    plan_status: str
    current_step: int
    current_turn: int

    tool_results: Annotated[List[dict], operator.add]
    retrieved_context: Annotated[List[dict], operator.add]
    tool_failures: Annotated[List[dict], operator.add]
    draft_response: str
    final_response: str

    evaluation: dict
    evaluation_score: int
    evaluation_feedback: List[str]
    best_response: str
    best_score: int
    correction_attempts: int
    correction_instructions: str
    correction_target: str
    replan_count: int
    executor_iterations: int
    execution_status: str

    completed_operations: Annotated[Dict[str, dict], merge_dicts]
    pending_consent_action: str
    pending_consent_turn: int
    active_tickets: Annotated[Dict[str, str], merge_dicts]

    error: str
    retrieval_access_fingerprint: str
```

`total=False` means every field is optional. The graph can be invoked with only `{"messages": [...]}`.

## Reducers

### `add_messages`

Used for `messages`. It merges message updates by id:

- new messages are appended;
- messages with an existing id are replaced;
- `RemoveMessage(id=...)` removes a message.

The graph uses `RemoveMessage` in two places:

- `correction_node` removes the rejected draft before re-execution;
- `finalize_node` removes the last AI message when it needs to replace it with the final text.

### `operator.add`

Used for `tool_results`, `retrieved_context`, and `tool_failures`. Each node returns only its new records, and the lists concatenate. Because these lists accumulate across turns (when carried), consumers filter by `turn_id`.

### `merge_dicts`

```python
def merge_dicts(left, right):
    return {**(left or {}), **(right or {})}
```

Used for `completed_operations` and `active_tickets`. It is a **shallow** merge: keys in `right` overwrite keys in `left`.

- `completed_operations` keys include the turn id, so old-turn entries never collide with current-turn entries and remain as audit history.
- `active_tickets` keys are normalized employee names; a newer ticket ID for the same employee overwrites the older one.

## State-field reference

| Field | Type | Written by | Read by | Purpose |
| --- | --- | --- | --- | --- |
| `messages` | `List[AnyMessage]` | CLI/caller; `executor_node`; `tools_node`; `correction_node`; `finalize_node` | Planner, executor, evaluator, helpers | Conversation plus tool calls/results and final answer. |
| `user_goal` | `str` | `planner_node` | Executor, evaluator, improvement | Planner's statement of the latest user goal. |
| `execution_plan` | `List[dict]` | `planner_node` | Executor, evaluator, improvement, regression | Ordered tasks with optional `tool_hint`. |
| `plan_summary` | `str` | `planner_node` | Diagnostics only | Rendered plan text; kept for observability. |
| `plan_requires_tools` | `bool` | `planner_node` | `_heuristic_evaluation` | Evidence used by the judge-outage fallback. |
| `plan_status` | `str` | `planner_node` | Tests/diagnostics | `"planned"` or `"fallback"`. |
| `current_step` | `int` | `planner_node` (0); `executor_node` (`min(iterations, plan_length)`) | Executor prompt | Human-readable progress hint; not a hard plan pointer. |
| `current_turn` | `int` | `planner_node` (`_human_turn_id`) | Executor, tools, evaluator, improvement, regression | Count of human messages; turn-scopes records and guards. |
| `tool_results` | `List[dict]` | `tools_node` | Guards, evaluator, improvement, regression, tests | Every tool call record, including blocked/duplicate. |
| `retrieved_context` | `List[dict]` | `tools_node` (successful KB search) | Evaluator, tests | RAG evidence for judging grounding. |
| `tool_failures` | `List[dict]` | `tools_node` | Evaluator, improvement | Blocked/failed calls. |
| `draft_response` | `str` | `executor_node`; reset by `planner_node`/`correction_node` | Evaluator fallback, improvement | Latest user-facing draft. Empty while tool calls are pending. |
| `final_response` | `str` | `finalize_node` | CLI, regression, improvement fallback | The text returned to the user. |
| `evaluation` | `dict` | `evaluator_node`; reset by `planner_node` | Correction, finalize, routing, tests | Full judge result plus threshold/verification metadata. |
| `evaluation_score` | `int` | `evaluator_node`; reset | Tests/diagnostics | Clamped holistic score. |
| `evaluation_feedback` | `List[str]` | `evaluator_node`; `correction_node`; reset | Planner (replan) | Issues + suggestions surfaced as correction feedback. |
| `best_response` | `str` | `evaluator_node`; reset | `finalize_node` | Highest-scoring non-empty draft seen this turn. |
| `best_score` | `int` | `evaluator_node`; reset to -1 | Finalize/diagnostics | Score of `best_response`. |
| `correction_attempts` | `int` | `planner_node` (reset); `correction_node` (increment) | Evaluator prompt, routing, finalize, improvement | Number of correction rounds used. |
| `correction_instructions` | `str` | `correction_node`; reset | Planner (replan), executor | Actionable correction brief. |
| `correction_target` | `str` | `correction_node`; reset | `route_after_correction` | `"planner"` or `"executor"`. |
| `replan_count` | `int` | `planner_node` | Diagnostics/tests | How many replans occurred in the turn. |
| `executor_iterations` | `int` | `executor_node` (increment); `correction_node` (reset); `planner_node` (reset) | `route_after_executor`, tests | Bounds the tool loop. |
| `execution_status` | `str` | Every node | CLI/regression/tests | Current/terminal state label. |
| `completed_operations` | `Dict[str, dict]` | `tools_node` | Planner, executor, evaluator, `tools_node` guards | Side-effect idempotency ledger and replay evidence. |
| `pending_consent_action` | `str` | `tools_node`; `planner_node` (decline) | Planner, executor, `tools_node` | Which operation awaits consent. |
| `pending_consent_turn` | `int` | `tools_node`; `planner_node` (decline) | `tools_node` | Turn in which consent was requested. |
| `active_tickets` | `Dict[str, str]` | `tools_node` | Planner, executor, `tools_node` | Normalized employee name → ticket ID. |
| `error` | `str` | `planner_node` (clear); `executor_node`; `correction_node` (clear) | Evaluator, heuristic fallback | Redacted internal error for the current attempt. |
| `retrieval_access_fingerprint` | `str` | `planner_node` when a valid access context is present | `planner_node`, `tools_node` cross-turn guard | Binds the conversation to the tenant/principal/ACL context; a changed or missing context raises `AccessContextError` before planning. |

## Record schemas

### Tool result record (`tool_results`)

```json
{
  "turn_id": 1,
  "tool": "check_vpn_user",
  "args": {"employee_name": "Bob Smith"},
  "result": "employee_name=Bob Smith, status=active, was_reactivated=True, vpn_access=True",
  "success": true,
  "blocked": false,
  "skipped_duplicate": false,
  "timestamp": "2026-12-02T12:34:56.789+00:00"
}
```

`search_vpn_knowledge_base` records additionally carry `citations`,
`retrieval`, and `authorization`. The authorization evidence is internal; the
web payload exposes only citations and retrieval metadata.

### Retrieved-context record

```json
{
  "turn_id": 1,
  "tool": "search_vpn_knowledge_base",
  "query": "Windows install",
  "content": "...retrieved text...",
  "citations": [{"chunk_id": "chk_...", "document_id": "doc-vpn-windows"}],
  "retrieval": {"backend": "faiss", "hit_count": 1, "zero_hit": false},
  "authorization": {
    "policy_version": "p0-2.1",
    "access_fingerprint": "...",
    "authorized_hit_count": 1,
    "denied_count": 0
  }
}
```

The record is written only after the KB tool's authorization artifact passes
the graph's evidence check. Unauthorized or tampered results never contribute
content, citations, or `retrieved_context`.

### Tool-failure record

```json
{
  "turn_id": 1,
  "tool": "check_vpn_user",
  "error": "The employee must first be asked whether they want a VPN status check. Consent has not been recorded.",
  "blocked": true,
  "timestamp": "..."
}
```

Thrown tool exceptions have `blocked=false` and an `error` without the `BLOCKED:` prefix.

### Completed-operation record

```json
{
  "turn_id": 1,
  "tool": "create_support_ticket",
  "args": {"employee_name": "Bob Smith", "issue_type": "...", "description": "..."},
  "result": "Support ticket T-123456 has been created for Bob Smith. ...",
  "timestamp": "..."
}
```

Stored under `{turn_id}:{tool}:{identity}`.

### Evaluation dictionary

`EvaluationResult.model_dump()` plus graph-added fields:

```json
{
  "score": 91,
  "passed": true,
  "issues": [],
  "evaluation_reason": "...",
  "correction_suggestions": [],
  "factual_correctness": 90,
  "relevance": 92,
  "rag_grounding": 88,
  "tool_selection": 95,
  "instruction_compliance": 100,
  "response_completeness": 90,
  "needs_replan": false,
  "threshold": 80,
  "verification_status": "verified",
  "judge_fallback": false,
  "prompt_version": "2026-12-01.v1"
}
```

`verification_status` is `"verified"` only for a real judge response; `"unavailable"` marks the heuristic outage path.

## Conversation history

`messages` is the canonical conversation. It contains:

- `HumanMessage` entries from the CLI/tests;
- `AIMessage` entries with or without `tool_calls`;
- `ToolMessage` entries for tool results.

The planner and evaluator format the conversation with `_format_conversation()`, limited to the last 24 messages and truncated to 1,800 characters per message. Tool calls are rendered inline. This is a prompt-size control, not a durable truncation of state.

`_last_ai_text()` ignores an AI message that still has tool calls, so an intermediate tool-calling message is not treated as a draft.

## Current turn identification

`_human_turn_id(messages)` counts `HumanMessage`s. The first user message is turn 1, the second turn 2, and so on.

`current_turn` is stored in state and compared by the planner:

```python
is_new_turn = state.get("current_turn") != turn_id
```

This drives:

- per-turn reset of ephemeral fields;
- consent-decline clearing;
- turn-scoped tool records and guards;
- correction/replan differentiation (a replan keeps the same turn).

If the caller does not carry state, a new invocation with one human message restarts at turn 1 even if a previous invocation occurred. This is tested in `test_turn_context_requires_explicit_carry_between_invocations`.

## Persistent turn keys

```python
PERSISTENT_TURN_KEYS = (
    "messages",
    "tool_results",
    "retrieved_context",
    "completed_operations",
    "pending_consent_action",
    "pending_consent_turn",
    "active_tickets",
    "current_turn",
    "tool_failures",
    "retrieval_access_fingerprint",
)
```

`carry_state(state)` returns `{key: state[key] for key in PERSISTENT_TURN_KEYS if key in state}`.

Fields **not** carried include `user_goal`, `execution_plan`, `plan_summary`, `plan_requires_tools`, `plan_status`, `current_step`, `draft_response`, `final_response`, `evaluation`, `evaluation_score`, `evaluation_feedback`, `best_response`, `best_score`, `correction_attempts`, `correction_instructions`, `correction_target`, `replan_count`, `executor_iterations`, `execution_status`, and `error`.

Some of those are reset by the planner on a new turn anyway. The carry list is the caller-side contract; the planner is the in-graph reset authority.

`retrieval_access_fingerprint` is carried so a later turn cannot switch tenant,
principal, or ACL context. A missing or changed access context raises
`AccessContextError` before planning or tool execution.

## State reset between turns

On a new turn (`current_turn != turn_id`), `planner_node` writes:

```python
{
    "current_turn": turn_id,
    "evaluation": {},
    "evaluation_score": 0,
    "evaluation_feedback": [],
    "best_response": "",
    "best_score": -1,
    "correction_attempts": 0,
    "correction_instructions": "",
    "correction_target": "",
    "replan_count": 0,
    "executor_iterations": 0,
    "current_step": 0,
    "draft_response": "",
    "final_response": "",
    "execution_status": "planning",
    "error": "",
}
```

It then overwrites plan-related fields with the new plan.

On a replan (same turn), it instead increments `replan_count` and sets `execution_status="replanning"`, preserving evaluation and correction context.

## Consent state propagation

```mermaid
sequenceDiagram
    participant T1 as Turn 1 tools_node
    participant S as Carried state
    participant T2 as Turn 2 planner/tools
    participant DB as SQLite

    T1->>T1: create_support_ticket succeeds
    T1->>S: active_tickets[Bob]=T-123456
    T1->>S: pending_consent_action=check_vpn_user
    T1->>S: pending_consent_turn=1
    S->>T2: carry_state keeps consent fields
    T2->>T2: planner sees turn 2, no decline
    T2->>T2: executor calls check_vpn_user
    T2->>T2: guard: 2 > 1 and affirmative
    T2->>DB: SELECT/UPDATE vpn_user_access
    T2->>S: clear consent or set provisioning consent
```

Consent is **in-memory**. A restart loses it even though the ticket remains in SQLite.

## Completed-operation tracking

`completed_operations` is merged across the conversation. Because keys contain `turn_id`, the ledger doubles as audit history:

```text
1:create_support_ticket:bob smith
1:check_vpn_user:bob smith
2:update_ticket:t-123456
```

Only keys whose `turn_id` matches `current_turn` are considered "completed this turn" by `_completed_operations_for_turn()`. Older entries are still visible to the executor prompt as history only when filtered; the prompt uses the current-turn filter.

## Tool-result history

`tool_results` accumulates across turns. `_records_for_turn(records, turn_id)` filters for:

- evaluator evidence;
- `_tool_called_this_turn`;
- `_ticket_exists_for_employee` (not turn-filtered; it scans all results);
- `_check_found_missing_account` (not turn-filtered; scans reversed all results).

This means a prior-turn successful ticket creation or missing-account check can satisfy prerequisites in a later turn, as intended for multi-turn support.

## Evaluation state

Evaluation state has three lifetimes:

1. **Per attempt:** `evaluation`, `evaluation_score`, `evaluation_feedback`, `error`, `draft_response`.
2. **Per turn:** `best_response`, `best_score`, `correction_attempts`, `correction_instructions`, `correction_target`, `replan_count`, `executor_iterations`.
3. **Persisted outside graph state:** `evaluation_history` and `tool_events` rows written best-effort to SQLite.

`evaluation` is not carried to the next turn. The judge is re-run for each new answer.

## State lifecycle across conversation turns

```mermaid
stateDiagram-v2
    [*] --> Empty: CLI starts {"messages": []}
    Empty --> Turn1: append HumanMessage
    Turn1 --> PlannerReset1: planner sees current_turn != 1
    PlannerReset1 --> Execute1: plan + tools + draft
    Execute1 --> Evaluate1: judge
    Evaluate1 --> Finalize1: pass/limit/unverified
    Finalize1 --> Carried: carry_state(result)
    Carried --> Turn2: append HumanMessage
    Turn2 --> PlannerNew2: planner sees current_turn changed
    PlannerNew2 --> Execute2: new plan; consent/ledger/tickets carried
    Execute2 --> Evaluate2: judge
    Evaluate2 --> Finalize2
    Finalize2 --> Carried
    Carried --> Restart: process exit
    Restart --> Empty: no checkpointer; memory lost
```

## What survives an application restart

| Data | Survives restart? | Where |
| --- | --- | --- |
| Conversation messages | No | Graph state / carried dict |
| Plans, drafts, evaluation, best response | No | Graph state |
| Pending consent | No | Graph state |
| Active ticket mapping | No | Graph state |
| Completed-operation ledger | No | Graph state |
| Current turn counter | No | Re-derived from messages; a fresh CLI starts at 1 |
| Tickets | Yes | `tickets` table |
| VPN user access | Yes | `vpn_user_access` table |
| Evaluation history | Yes | `evaluation_history` |
| Tool events | Yes | `tool_events` |
| Improvement suggestions | Yes | `improvement_suggestions` |
| Prompt versions | Yes | `prompt_versions` |
| Regression runs | Yes | `regression_runs` |

## Restart behavior and limitations

- The CLI does not accept a session ID and does not restore a prior conversation.
- A restart cannot prevent a repeated side effect because the dedupe ledger is gone.
- A restart cannot honor or clear prior consent because consent is gone.
- A ticket created before restart remains in SQLite, but the agent will not remember its ID unless the employee supplies it or a new ticket is created.
- Adding a LangGraph checkpointer (for example the SQLite checkpointer) would be required for durable sessions. It is not implemented.

## Test coverage for state

| Test | What it proves |
| --- | --- |
| `test_carry_state_keeps_turn_context_and_drops_ephemeral_fields` | `carry_state` keeps exactly `PERSISTENT_TURN_KEYS`. |
| `test_turn_context_requires_explicit_carry_between_invocations` | Without carry, `current_turn` restarts and messages are not retained. |
| Consent tests | Consent/ticket state propagates across explicit carried turns. |
| `test_evaluator_receives_execution_evidence` | Tool results and retrieved context are visible in judge context. |
| `test_duplicate_*` | The ledger suppresses repeated side effects in-process. |
