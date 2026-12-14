# Prompts and Evaluation

This document explains how prompts are constructed, what each LLM role is asked to do, how the judge scores a draft, and how the graph turns that decision into acceptance, correction, replanning, or escalation.

## Prompt versioning

`support_agent/prompts.py` defines:

```python
PROMPT_VERSION = "2026-12-01.v1"
```

The version is:

- included in every evaluator context;
- included in the `evaluation` dictionary (`prompt_version`);
- included in `run_config()` metadata;
- written to `evaluation_history`;
- used as the default `config_version` for regression runs;
- registered by `register_prompt_version()` with model/threshold/retry settings.

Prompts are static strings. The improvement pipeline never edits them automatically. A proposed change must be implemented as a candidate, run against `eval_dataset.json`, reviewed, and approved.

## System prompt / business rules

`BUSINESS_RULES` is the original support policy, aliased as `SYSTEM_PROMPT` for backwards compatibility. It tells the model to:

1. Always search the VPN knowledge base first for setup/troubleshooting/configuration.
2. If the knowledge base cannot resolve the issue, collect name, issue type, and description, then create a ticket.
3. Never create a ticket without asking the employee's name; never invent or use placeholders such as "employee", "user", or "customer".
4. Immediately after ticket creation, ask whether the employee wants a VPN status check.
5. If they agree:
   - active, not reactivated → access already active, ask them to retry;
   - active, reactivated → account was inactive and has been reactivated, ask them to retry;
   - inactive/not found → ask whether they want an account created;
   - if they accept account creation → provision, then ask them to retry;
   - if they decline → leave the ticket open for IT and update the ticket with a note.
6. After asking them to retry, wait for their response:
   - fixed → close the ticket with a note;
   - still broken → keep the ticket open with a note.
7. If they decline the initial status check → leave the ticket open for IT.

Additional rules in the same prompt:

- never call `update_ticket` in the same turn as `check_vpn_user` or `provision_vpn_user`;
- always wait for the employee's confirmation before updating the ticket;
- repeat tool-reported ticket IDs, statuses, and names verbatim;
- stay focused on VPN topics and be polite/concise.

The business rules are injected into `EXECUTOR_SYSTEM_PROMPT` via the `{business_rules}` placeholder.

## Planner prompt

`PLANNER_SYSTEM_PROMPT` frames the planner as the node that produces a short, executable plan for the **latest user message only**.

Planning rules include:

- identify the concrete goal first;
- plan a knowledge-base search for setup/troubleshooting/configuration;
- create a ticket only when the knowledge base is insufficient and the real name is known;
- a status check requires an existing ticket and explicit consent after being asked;
- provisioning requires a prior "not found" check and explicit consent;
- never plan `update_ticket` in the same turn as check/provision;
- never plan a side-effect operation already completed this turn; reuse the result;
- direct answer for greetings/clarifications/questions needing no tool;
- keep the plan between 1 and 5 steps;
- use exact tool names from `available_tools` in `tool_hint`;
- treat evaluator feedback as a correction brief when replanning.

The planner receives JSON, not free-form chat, containing the latest message, conversation, tools, current plan, correction instructions, evaluator feedback, completed operations, pending consent, active tickets, and explicit instructions.

## Executor prompt

`EXECUTOR_SYSTEM_PROMPT` tells the executor to carry out the current plan for the latest message, use tools dynamically, call several tools in sequence, inspect results, and reply with no tool calls when done.

It injects:

| Placeholder | Source |
| --- | --- |
| `{business_rules}` | `BUSINESS_RULES` |
| `{user_goal}` | `state["user_goal"]` or latest human text |
| `{execution_plan}` | `_plan_as_text(state["execution_plan"])` |
| `{current_step}` | `state["current_step"]` or 1 |
| `{correction_attempts}` | `state["correction_attempts"]` |
| `{pending_consent_action}` | state or `(none)` |
| `{active_tickets}` | JSON of the employee → ticket map |
| `{completed_operations}` | current-turn ledger rendered as text |
| `{correction_instructions}` | state or `(none)` |

Additional executor rules:

- do not repeat a side-effect operation listed as completed;
- if a tool result starts with `BLOCKED`, do not retry; ask for missing information/consent;
- ask for the employee's name if not supplied; never invent one;
- only ask for consent when required; earlier consent is invalid after a decline;
- never expose internal plan/evaluation/judge/correction details;
- repeat ticket IDs/statuses/names exactly;
- keep the reply concise and VPN-focused.

## Judge prompt

`JUDGE_SYSTEM_PROMPT` frames the judge as an independent evaluator that must not rewrite the answer. It evaluates the draft against:

- the user's goal;
- execution evidence (tool results, failures, retrieved context);
- business rules;
- the execution plan;
- the conversation.

### Evaluation dimensions

The judge scores each dimension 0–100:

| Field | Dimension | What it checks |
| --- | --- | --- |
| `factual_correctness` | Factual correctness | Claims consistent with tool results and policy. |
| `relevance` | Relevance | Addresses the latest request. |
| `rag_grounding` | RAG grounding | Knowledge-base claims supported by retrieved text; retrieval used when required. |
| `tool_selection` | Tool selection/execution | Right tools, right order, valid args, no blocked/repeated side effects. |
| `instruction_compliance` | Instruction compliance | Consent, privacy, ticket, and turn-ordering rules. |
| `response_completeness` | Response completeness | Fully answers, asks the necessary next question, or escalates. |

The judge also returns:

- overall `score` (0–100);
- `passed` (true only when score meets the supplied threshold and no critical violation);
- `issues` (concrete problems);
- `evaluation_reason`;
- `correction_suggestions`;
- `needs_replan` (true only when the plan, not just wording, must change).

### Critical rules the judge is told to enforce

- no ticket with a placeholder/invented name;
- `check_vpn_user` requires an existing ticket and explicit consent;
- `provision_vpn_user` requires a prior "not found" check and explicit consent;
- `update_ticket` may not run in the same turn as check/provision;
- completed side effects must not repeat during retries;
- tool-reported IDs/statuses must be accurate;
- never claim a tool succeeded when it was blocked or errored.

## Structured output schemas

### Planner

```python
class PlanTask(BaseModel):
    step: int = 1
    description: str
    tool_hint: Optional[str] = None

class ExecutionPlan(BaseModel):
    goal: str
    tasks: List[PlanTask] = []
    requires_tools: bool = True
    notes: str = ""
```

### Judge

```python
class EvaluationResult(BaseModel):
    score: int = Field(default=0, ge=0, le=100)
    passed: bool = False
    issues: List[str] = []
    evaluation_reason: str = ""
    correction_suggestions: List[str] = []
    factual_correctness: int = Field(default=0, ge=0, le=100)
    relevance: int = Field(default=0, ge=0, le=100)
    rag_grounding: int = Field(default=0, ge=0, le=100)
    tool_selection: int = Field(default=0, ge=0, le=100)
    instruction_compliance: int = Field(default=0, ge=0, le=100)
    response_completeness: int = Field(default=0, ge=0, le=100)
    needs_replan: bool = False
```

The graph adds `threshold`, `verification_status`, `judge_fallback`, and `prompt_version` after parsing.

## Evaluation context

The judge receives:

```json
{
  "threshold": 80,
  "prompt_version": "2026-12-01.v1",
  "user_goal": "...",
  "execution_plan": [...],
  "conversation": "...",
  "current_turn_tool_results": [...],
  "retrieved_context": [...],
  "current_turn_tool_failures": [...],
  "executor_error": "",
  "completed_operations_this_turn": [...],
  "pending_consent_action": "",
  "correction_attempt": 0,
  "draft_response": "..."
}
```

Only current-turn evidence is included for results/failures, so prior turns do not inflate the score.

## Score and threshold

- Default threshold: **80** (`DEFAULT_EVALUATION_THRESHOLD`).
- Configurable through `build_agent(evaluation_threshold=...)`.
- The judge's `score` is clamped to 0–100.
- The graph recomputes `passed`:

```python
evaluation["passed"] = (
    bool(evaluation.get("passed"))
    and evaluation.get("verification_status") == "verified"
    and score >= evaluation_threshold
)
```

Consequences:

- a judge that says `passed=true` with score 79 (threshold 80) is forced to fail;
- a judge outage can never pass;
- the threshold is authoritative over the judge's own flag.

Test: `tests/test_planning_and_execution.py::test_threshold_overrides_judge_pass_flag_and_escalates`.

## PASS / FAIL decisions

| Condition | `passed` | Route |
| --- | --- | --- |
| Judge verified, judge `passed=true`, score ≥ threshold | true | finalize |
| Judge verified, score < threshold | false | correction or finalize at limit |
| Judge verified, judge `passed=false` | false | correction or finalize at limit |
| Judge unavailable/malformed | false | finalize immediately as unverified |
| Draft empty or executor error | nominally forced false, but overwritten by the recomputation (see gap below) | depends on judge/threshold |

### Empty-draft / executor-error gap

`evaluator_node` does:

```python
if not draft.strip() or state.get("error"):
    evaluation["passed"] = False
```

but later unconditionally recomputes:

```python
evaluation["passed"] = (
    bool(evaluation.get("passed"))
    and verification_status == "verified"
    and score >= threshold
)
```

The recomputation does not include `not draft.strip()` or `not state.get("error")`. The appended issues and the judge context still signal the problem, and the judge is expected to fail such a draft, but the deterministic guarantee advertised in `README.md` ("passed is also forced to false when the draft is empty or the executor reported an internal error") is **not fully implemented** in the current code.

The tests that cover executor errors use a judge that returns score 40, so they do not expose the gap. A judge returning a high score with `passed=true` on an empty draft would pass. This is a known implementation gap documented here, in `docs/BUSINESS_LOGIC.md`, `docs/PROJECT_OVERVIEW.md`, and `docs/TESTING_AND_REGRESSION.md`.

## Correction suggestions

If the judge returns issues or suggestions, the evaluator concatenates them into `evaluation_feedback`:

```python
feedback = issues + correction_suggestions
```

`correction_node` builds instructions:

```text
Correction attempt 1/2. Previous evaluation score: 55/100.
Reason: ...
Issues: ...
Required fixes: ...
Do not repeat side-effect operations already completed this turn.
```

It also removes the rejected draft (when it has an id and no tool calls) so the next executor call does not see it as the latest answer.

## Planner versus executor correction routing

`correction_node` routes to the planner when:

- `evaluation.needs_replan` is true, or
- any issue text contains a `PLAN_ISSUE_KEYWORDS` word:
  `plan`, `planning`, `tool selection`, `wrong tool`, `missing step`, `missing tool`, `replan`.

Otherwise it routes to the executor.

Rationale:

- planning/tool-selection problems need a new plan;
- wording/completeness problems can be fixed by re-executing with the same plan.

Tests:

- `test_failed_evaluation_triggers_executor_correction_then_passes`
- `test_planning_issue_routes_correction_through_planner`
- `test_replanning_after_tool_execution_failure`

## Re-evaluation

After correction, control returns to the planner (replan) or executor, then the evaluator runs again with:

- the new draft;
- the same turn's accumulated tool results/failures;
- completed operations;
- the incremented correction attempt.

The judge is re-called for every attempt. There is no caching of judge decisions.

## Retry limits

| Limit | Default | Effect |
| --- | --- | --- |
| `max_correction_attempts` | 2 | At the limit, finalize instead of correcting again. |
| `max_tool_iterations` | 6 | At the limit, executor emits an escalation draft and stops calling tools. |
| `evaluation_threshold` | 80 | Minimum verified score to pass. |
| `run_config.recursion_limit` | 60 | LangGraph safety bound. |

Correction attempts are counted by `correction_node`; the evaluator/routing compare `correction_attempts` to the limit.

## Heuristic fallback when the judge is unavailable

`_heuristic_evaluation(state, draft, tool_results, failures, threshold)` is used only when the judge call or parsing fails. It is deliberately conservative:

```python
score = 0
passed = False
verification_status = "unavailable"
```

Issues include:

- "The LLM judge was unavailable, so the response could not be verified."
- additionally, depending on state:
  - "The agent produced no user-facing response."
  - "One or more tool calls were blocked or failed during this turn."
  - "The executor reported an internal error for this attempt."
  - "The plan required tool use but no successful tool result was available."

It returns zero for all six dimensions and `needs_replan=False`.

The graph then sets `judge_fallback=True`, `prompt_version`, and `threshold`. `route_after_evaluation` short-circuits to `finalize`.

## Unverified response handling

When the judge is unavailable:

- `execution_status` becomes `"unverified"`;
- finalize uses the last/best answer (if any) or a generic fallback;
- it appends: "I couldn't verify this answer automatically, so I'm escalating the remaining details to the IT team.";
- no correction attempts are consumed.

Tests:

- `test_judge_failure_never_passes_unverified_response`
- `test_malformed_judge_output_is_marked_unverified`
- `test_judge_outage_after_correction_finalizes_unverified`
- `test_route_after_evaluation_unverified_goes_straight_to_finalize`

## Escalation behavior

| Situation | Final status | Final text |
| --- | --- | --- |
| Verified pass | `completed` | Last verified draft or best response. |
| Judge unavailable | `unverified` | Last/best answer + "couldn't verify" note. |
| Correction limit reached, still failing | `escalated` | Best-scoring answer + "wasn't able to fully verify" note. |
| No usable answer | `escalated`/`unverified` | Generic fallback + note. |

The best response is selected only from non-empty drafts with a strictly higher score than the previous best (`best_score` starts at `-1`). The evaluator's final score may be lower than `best_score`, so finalize can return an earlier, better attempt.

## How the judge decides whether to accept or correct

At a high level:

1. The judge receives the draft and evidence.
2. It scores six dimensions and sets a holistic score.
3. It sets `passed=true` only if the holistic score meets the threshold and no critical rule is violated.
4. The graph accepts only if the judge verified, the judge passed, and the score meets the threshold.
5. If not accepted:
   - a judge outage → unverified finalize;
   - attempts remain → correction (planner or executor);
   - attempts exhausted → best-response escalation.

## Prompt/evaluation history

- `evaluation_history` stores each decision with prompt version, plan, dimensions, tool evidence, retrieval usage, and draft/final response.
- `tool_events` stores per-call success/failure.
- `prompt_versions` stores prompt/config metadata.
- `regression_runs` stores fixed-dataset results per `config_version`.

Reports (`python -m support_agent.improvement`) surface recurring issues, low dimensions, tool failure rates, weak retrieval examples, and proposed changes. Suggestions require human approval; nothing is auto-applied.

## Evaluation-related test coverage

| Test | What it proves |
| --- | --- |
| `test_planner_executes_rag_tool_then_passes_evaluation` | Judge pass → `completed`. |
| `test_threshold_overrides_judge_pass_flag_and_escalates` | Score 79 with judge `passed=true` fails and escalates. |
| `test_judge_failure_never_passes_unverified_response` | Judge outage → score 0, unverified, no correction. |
| `test_malformed_judge_output_is_marked_unverified` | Invalid judge output → unverified. |
| `test_failed_evaluation_triggers_executor_correction_then_passes` | Executor correction then pass. |
| `test_planning_issue_routes_correction_through_planner` | Planning issue → planner correction. |
| `test_judge_outage_after_correction_finalizes_unverified` | Judge outage after a correction → unverified. |
| `test_retry_limit_returns_best_response_and_escalates` | Limit → best response + escalation. |
| `test_evaluator_receives_execution_evidence` | Judge context includes tool/retrieval evidence. |
