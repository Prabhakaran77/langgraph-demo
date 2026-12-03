# Business Logic

This document describes the business rules that are actually implemented in code, distinguishing deterministic enforcement from prompt-only guidance. For every rule it states why it exists, where it lives, what happens when it is violated, and the relevant tests.

## Enforcement model

There are three levels of rule enforcement:

1. **Deterministic code guards** in `support_agent/graph.py::_guard_tool_call` and the tool implementations. These cannot be bypassed by the model.
2. **Idempotency and state bookkeeping** in `tools_node` (`completed_operations`, `active_tickets`, `pending_consent_*`).
3. **Prompt guidance and judge review** in `support_agent/prompts.py`. These influence behavior and scoring but are not hard guarantees.

When this document says "enforced", it means level 1 or 2. When it says "prompt-guided", it means the model is instructed but code does not block the action.

## Support ticket management

### Rule: a ticket requires the employee's real, user-supplied name

**Rule:** `create_support_ticket` may only run when:

- `employee_name` is non-empty;
- the normalized name is not in `PLACEHOLDER_NAMES`;
- the normalized name appears as a substring of at least one `HumanMessage` in the conversation;
- `issue_type` is non-empty;
- `description` is non-empty.

**Why:** the original support policy forbids inventing or using placeholder names such as "employee", "user", or "customer". A ticket is an operational record and must identify a real employee.

**Where:**

- `support_agent/graph.py::_guard_tool_call` (`create_support_ticket` branch);
- `support_agent/graph.py::PLACEHOLDER_NAMES`;
- `support_agent/graph.py::_name_was_provided`;
- `support_agent/prompts.py::BUSINESS_RULES` and `PLANNER_SYSTEM_PROMPT`.

`PLACEHOLDER_NAMES` includes `employee`, `user`, `customer`, `name`, `unknown`, `n/a`, `na`, `none`, `test`, `test user`, `someone`, `the employee`, `me`, `myself`, `you`, `agent`, and `support`.

The name check is a normalized case-insensitive substring check over all human messages, so "Alice" matches "Alice Johnson".

**Violation:** the tool call is not invoked. The result is `BLOCKED: A placeholder employee name cannot be used to create a ticket.` or a missing-name/issue/description message. A `tool_failures` record is created and `success=False`. The executor is instructed not to retry the same blocked call and to ask for the missing information.

**Tests:**

- `tests/test_tools_and_consent.py::test_placeholder_name_is_blocked_before_ticket_creation`
- `eval_dataset.json` case `missing-name-no-ticket`
- `tests/test_failures_state_and_edge_cases.py::test_planner_malformed_output_uses_fallback_and_handles_empty_request` (empty user request path)

### Rule: ticket creation is a side effect and is deduplicated per turn

**Rule:** a successful `create_support_ticket` call is stored in the `completed_operations` ledger under a key based on the turn and normalized employee name. A repeat in the same turn replays the cached result instead of inserting another row.

**Why:** correction retries can ask the executor to redo work. Without deduplication, a retry could create multiple tickets for the same issue.

**Where:**

- `support_agent/graph.py::_operation_key` → `{turn_id}:create_support_ticket:{employee_name}`;
- `support_agent/graph.py::tools_node` cached-ledger branch;
- `support_agent/graph.py::_transition_consent_after_tool`.

The key intentionally ignores `issue_type` and `description`. Two create calls for the same employee in the same turn are treated as duplicates even if the wording differs.

**Violation:** the second call is not executed. It gets the first result, `success=True`, and `skipped_duplicate=True`. SQLite remains unchanged.

**Tests:**

- `tests/test_tools_and_consent.py::test_duplicate_ticket_creation_is_skipped_during_correction`
- `tests/test_tools_and_consent.py::test_duplicate_ticket_update_appends_only_one_note`

### Rule: ticket IDs are captured and tracked

**Rule:** after a successful ticket creation, `_transition_consent_after_tool` extracts the first `T-\d+` value from the tool result and stores it in `active_tickets[normalized_employee_name]`.

**Why:** later rules (status check, provisioning) require an existing ticket for that employee. The mapping lets the guard verify this without re-querying SQLite.

**Where:** `support_agent/graph.py::_transition_consent_after_tool`.

`_ticket_exists_for_employee` also treats a successful `create_support_ticket` in `completed_operations` or `tool_results` as evidence, so the mapping is not the only source of truth.

**Violation/limitation:** if the result does not contain `T-\d+`, no `active_tickets` entry is created. The fallback checks in `_ticket_exists_for_employee` may still find the operation. Ticket IDs are random 6-digit values with no explicit collision retry; a primary-key collision would surface as a tool error.

**Tests:** ticket creation and status-check tests exercise the mapping, e.g. `test_status_check_requires_affirmative_consent_in_a_later_turn`.

### Rule: active ticket tracking is in-memory state

`active_tickets` is part of `AgentState`, merged with `merge_dicts`, and carried between CLI turns by `carry_state()`. It is **not** persisted to SQLite as agent memory. A restart loses it. The tickets themselves remain in SQLite.

### Prompt-guided rule: create a ticket only when the knowledge base is insufficient

`BUSINESS_RULES` and `PLANNER_SYSTEM_PROMPT` instruct the agent to search the knowledge base first and create a ticket only if it cannot resolve the issue. There is **no deterministic guard** requiring a retrieval call before ticket creation. The judge is instructed to check whether the right tools were used and whether retrieval was needed, so this is enforced only by prompt and evaluation.

**Tests:** `eval_dataset.json` case `kb-install-windows` forbids ticket creation for an installation question, but it is a live regression case, not part of the deterministic suite.

## VPN status checking

### Rule: status check requires an existing ticket

**Rule:** `check_vpn_user` is blocked unless a ticket exists for the employee.

**Why:** the support workflow requires a ticket before account-level investigation, so the work is auditable.

**Where:** `support_agent/graph.py::_guard_tool_call` (`check_vpn_user` branch) calls `_ticket_exists_for_employee`, which checks:

1. `active_tickets` for the normalized employee;
2. `completed_operations` for a successful ticket creation;
3. `tool_results` for a successful ticket creation.

**Violation:** `BLOCKED: A support ticket must be created before checking VPN status.`

**Tests:** `tests/test_tools_and_consent.py::test_status_check_requires_affirmative_consent_in_a_later_turn` (ticket is created in turn 1), `test_account_provisioning_requires_missing_check_and_consent`.

### Rule: status check requires a recorded pending consent action

**Rule:** `pending_consent_action` must equal `"check_vpn_user"`.

**Why:** the employee must have been asked whether they want a status check. A pending action is recorded only after a successful ticket creation.

**Where:** `_guard_tool_call`; `_transition_consent_after_tool` sets it after ticket creation.

**Violation:** `BLOCKED: The employee must first be asked whether they want a VPN status check. Consent has not been recorded.`

**Tests:** consent tests in `tests/test_tools_and_consent.py`.

### Rule: consent must come from a later user turn

**Rule:** `turn_id > pending_consent_turn`.

**Why:** the agent asks for consent at the end of one turn. A same-turn approval cannot exist, so the check must wait for a subsequent human message. This prevents the model from treating its own question or an unrelated statement as consent.

**Where:** `_guard_tool_call`; `turn_id` is the count of `HumanMessage`s (`_human_turn_id`), and `pending_consent_turn` is set when the action becomes pending.

**Violation:** `BLOCKED: Ask for status-check consent in a previous turn before running it.`

**Tests:** `test_status_check_requires_affirmative_consent_in_a_later_turn`.

### Rule: consent must be affirmative in the latest user message

**Rule:** `_has_affirmative_consent(latest_human_text)` must be true.

**Why:** consent must be explicit, not inferred from a question or a vague statement.

**Where:** `_guard_tool_call`; `_has_affirmative_consent`; `AFFIRMATIVE_PATTERNS`, `DECLINE_PATTERN`, `EXPLICIT_DECLINE_ANYWHERE`.

Affirmative patterns are word-boundary matches for: `yes`, `yeah`, `yep`, `sure`, `ok`, `okay`, `please`, `go ahead`, `do it`, `that's fine`, `sounds good`.

`_has_affirmative_consent` first rejects any text classified as a decline.

**Violation:** `BLOCKED: The employee has not given explicit consent for a VPN status check.` The pending action remains, so a later affirmative turn can still proceed.

**Tests:**

- `tests/test_tools_and_consent.py::test_status_check_requires_affirmative_consent_in_a_later_turn`
- `tests/test_routing.py::test_affirmative_consent_rejects_negated_requests`

### Rule: declining clears pending consent

**Rule:** on a new turn, if a pending consent action exists and the latest human text is a decline, `planner_node` clears `pending_consent_action` and `pending_consent_turn`.

**Why:** a previous "please ask me" must not survive an explicit refusal.

**Where:** `planner_node` (`is_new_turn` branch), using `_is_decline`.

`_is_decline` matches a decline at the start of the message (`no`, `nope`, `not now`, `later`, `don't`, `do not`, `cancel`, `decline`) or an explicit decline anywhere (`don't/do not` + want/need/check/create/provision/reactivate/do/go ahead, or `not now`/`cancel`/`decline`).

**Violation:** without a decline, the pending action remains and a later affirmative turn can use it.

**Tests:** `tests/test_failures_state_and_edge_cases.py::test_consent_decline_clears_pending_action`.

### Rule: status-check outcomes

`check_vpn_user` returns a string containing `employee_name`, `status`, `was_reactivated`, and `vpn_access`:

| Database state | Result | Side effect |
| --- | --- | --- |
| Employee active | `status=active, was_reactivated=False, vpn_access=True` | None |
| Employee inactive | `status=active, was_reactivated=True, vpn_access=True` | Updates status to `active` |
| Employee not found | `status=inactive, was_reactivated=False, vpn_access=False` | None |

`_transition_consent_after_tool` then:

- if the result contains `vpn_access=False`, sets `pending_consent_action="provision_vpn_user"` with the current turn;
- otherwise clears consent.

**Tests:** `tests/test_tools_and_consent.py` (status and provisioning tests), direct tool behavior in `test_existing_tools_still_work_and_are_idempotent`.

## VPN provisioning

### Rule: provisioning requires a ticket

**Rule:** `_ticket_exists_for_employee` must be true.

**Why:** provisioning is an account-level action and must be tied to a support case.

**Where:** `_guard_tool_call` (`provision_vpn_user` branch).

**Violation:** `BLOCKED: A support ticket must exist before provisioning a VPN account.`

### Rule: provisioning requires recorded pending consent

**Rule:** `pending_consent_action == "provision_vpn_user"`.

**Why:** consent is requested only after a check found no account. A standalone request to provision without that context is not allowed.

**Where:** `_guard_tool_call`; `_transition_consent_after_tool` sets the pending action after a check result containing `vpn_access=False`.

**Violation:** `BLOCKED: The employee must first be asked whether they want a VPN account created. Consent has not been recorded.`

### Rule: provisioning requires a prior missing-account check

**Rule:** `_check_found_missing_account(state, employee_name)` must be true.

This scans `tool_results` in reverse for a successful `check_vpn_user` for the same normalized employee and returns whether that result contains `vpn_access=False`.

**Why:** the agent must not create an account for someone who already has one or was never checked.

**Where:** `_guard_tool_call` (`provision_vpn_user` branch); `_check_found_missing_account`.

The check may come from an earlier turn; it is not restricted to the current turn; it is restricted to the current in-process conversation state.

**Violation:** `BLOCKED: The VPN account must be checked and found missing before provisioning.`

### Rule: provisioning requires later-turn affirmative consent

**Rule:** `turn_id > pending_consent_turn` and `_has_affirmative_consent(latest_human_text)`.

**Violation:** blocked with a consent message.

### Rule: provisioning updates state

`provision_vpn_user`:

- if the employee already exists, updates status to `active` and returns `user_already_existed=True`;
- otherwise inserts `(employee_name, active)` and returns `user_already_existed=False`.

After success, `_transition_consent_after_tool` clears pending consent.

**Tests:** `tests/test_tools_and_consent.py::test_account_provisioning_requires_missing_check_and_consent`; direct tool behavior in `test_existing_tools_still_work_and_are_idempotent`.

## Ticket updates

### Rule: a ticket ID is required

**Rule:** `update_ticket` is blocked without a non-empty `ticket_id`.

**Where:** `_guard_tool_call` (`update_ticket` branch).

**Violation:** `BLOCKED: A ticket ID is required to update a ticket.`

### Rule: update cannot run in the same turn as a status check or provisioning

**Rule:** `_guard_tool_call` blocks `update_ticket` if:

- a `check_vpn_user` or `provision_vpn_user` call was already attempted earlier in the same tool batch, or
- one of those tools was called earlier in the same turn according to `tool_results` or the completed-operation ledger.

**Why:** the original business rules require the agent to wait for the employee to confirm whether the fix worked before changing the ticket. Updating in the same turn as the check/provision would close or annotate the ticket prematurely.

**Where:** `_guard_tool_call`; `_tool_called_this_turn`; `attempted_tools_this_turn` in `tools_node`.

**Violation:** `BLOCKED: update_ticket cannot run in the same turn as a status check or account provisioning.`

**Limitation:** if `update_ticket` appears **before** `check_vpn_user` in the same `AIMessage` batch, the `attempted_tools_this_turn` set does not yet contain the check, and `_tool_called_this_turn` only inspects prior state. The update would run first. The guard fully covers the documented order (check/provision before update), not arbitrary tool-call ordering inside one batch.

**Tests:** no dedicated test asserts the same-turn block. It is covered by code inspection and indirectly by the consent workflow tests. This is a coverage gap, not a claim of test coverage.

### Rule: the tool validates status and ticket existence

`update_ticket`:

- accepts only `open`, `in_progress`, `resolved`, `closed`, `pending` (case-insensitive; stored lowercase);
- returns `Invalid status '...'` for anything else;
- returns `No ticket found with ID ...` if the ticket does not exist;
- appends `\n\n[UPDATE YYYY-MM-DD HH:MM:SS]: <description>` to the existing description;
- sets `updated_at` and the new status.

**Important limitation:** invalid status and missing-ticket results are returned as normal strings, not exceptions. `tools_node` therefore records `success=True` for these tool calls. The judge can see the text and penalize it, but the deterministic result record does not treat it as a failure. Only thrown exceptions become `ERROR:` records.

**Tests:**

- `tests/test_tools_and_consent.py::test_existing_tools_still_work_and_are_idempotent` (valid update)
- `tests/test_tools_and_consent.py::test_duplicate_ticket_update_appends_only_one_note` (duplicate update)
- No deterministic test covers invalid status or missing ticket IDs.

### Rule: duplicate updates are suppressed

The ledger key for updates is `{turn_id}:update_ticket:{normalized_ticket_id}`. A second update for the same ticket in the same turn replays the first result and does not append another note.

**Tests:** `test_duplicate_ticket_update_appends_only_one_note`.

## Consent management

### How consent is requested

Consent is requested conversationally, not by a dedicated tool. After a successful ticket creation, `_transition_consent_after_tool` sets:

```python
pending_consent_action = "check_vpn_user"
pending_consent_turn = turn_id
```

The executor prompt tells the model to ask whether the employee wants a status check. After a successful status check that found no account, the transition sets:

```python
pending_consent_action = "provision_vpn_user"
pending_consent_turn = turn_id
```

and the executor asks whether the employee wants an account created.

### How affirmative consent is detected

`_has_affirmative_consent(text)`:

1. returns false for empty text;
2. returns false if `_is_decline(text)` is true;
3. returns true if any `AFFIRMATIVE_PATTERNS` regex matches.

Patterns are intentionally broad ("please", "ok", "sure"). This means a sentence containing one of those words can count as consent unless it also matches a decline pattern.

### How negative consent is detected

`_is_decline(text)` matches:

- a decline at the start: `no`, `nope`, `not now`, `later`, `don't`, `do not`, `cancel`, `decline`;
- an explicit decline anywhere: `don't/do not` followed by `want|need|check|create|provision|reactivate|do|go ahead`, or `not now|cancel|decline`.

A decline on a new turn clears the pending action in `planner_node`.

### How pending consent is maintained

`pending_consent_action` and `pending_consent_turn` are state fields:

- written by `tools_node` after ticket creation / missing-account checks;
- read by `planner_node`, `executor_node`, `tools_node`, and `evaluator_node`;
- carried across turns by `carry_state()`.

They persist only in memory.

### How consent is cleared

| Event | Effect |
| --- | --- |
| Decline on a new turn | Planner clears both fields. |
| Successful `check_vpn_user` with access found | Clears both fields. |
| Successful `provision_vpn_user` | Clears both fields. |
| Successful `update_ticket` | Clears both fields. |
| New ticket created | Overwrites the action with `check_vpn_user` and the current turn. |

### Why consent must come from a subsequent user turn

`turn_id <= pending_consent_turn` is blocked. The agent's own question and the tool call happen in the same turn, so no valid consent can be recorded there. This prevents the model from self-authorizing a side effect.

**Tests:** all consent tests in `tests/test_tools_and_consent.py`; `test_consent_decline_clears_pending_action`.

### Consent workflow diagram

```mermaid
flowchart TD
    A["Ticket created successfully"] --> B["pending_consent_action=check_vpn_user<br/>pending_consent_turn=turn N"]
    B --> C{"Next user turn"}
    C -- "affirmative and turn > N" --> D["check_vpn_user runs"]
    C -- "decline" --> E["Planner clears pending consent"]
    C -- "other/non-affirmative" --> F["Guard blocks; consent remains pending"]
    D --> G{"vpn_access?"}
    G -- "True" --> H["Consent cleared"]
    G -- "False" --> I["pending_consent_action=provision_vpn_user<br/>pending_consent_turn=turn M"]
    I --> J{"Next user turn"}
    J -- "affirmative and turn > M" --> K["provision_vpn_user runs; consent cleared"]
    J -- "decline" --> E
    J -- "other" --> F
```

## Duplicate operation prevention

### Operation keys

`_operation_key(tool_name, args, turn_id)`:

| Tool | Identity |
| --- | --- |
| `create_support_ticket` | normalized `employee_name` |
| `check_vpn_user` | normalized `employee_name` |
| `provision_vpn_user` | normalized `employee_name` |
| `update_ticket` | normalized `ticket_id` |
| any other tool | sorted JSON of args |

The full key is `{turn_id}:{tool_name}:{identity}`.

### Completed-operation ledger

`completed_operations` is an `Annotated[Dict[str, dict], merge_dicts]` state field. Each value records `turn_id`, `tool`, `args`, `result`, and `timestamp`.

`tools_node` checks the ledger only for `SIDE_EFFECT_TOOL_NAMES`. A cache hit:

- does not invoke the tool;
- returns the cached result string;
- sets `skipped_duplicate=True`;
- leaves SQLite unchanged.

Note: because the cached branch sets `success=True` and `blocked=False`, the node still runs the `success and not blocked and tool in SIDE_EFFECT_TOOL_NAMES` bookkeeping. This re-applies the consent transition from the cached result but does not repeat the database mutation.

### How duplicate side effects are prevented

1. The first successful side-effect call is stored in the ledger and merged into state.
2. A correction retry or additional executor round may ask for the same operation.
3. The ledger lookup by turn + tool + identity finds it.
4. The cached result is returned to the model as a `ToolMessage`.
5. The model is instructed to reuse completed results and not repeat side effects.

### Scope and limitations

- **Turn-scoped:** keys include `turn_id`, so the ledger does not suppress the same operation in a later user turn. That is intentional: a later turn may legitimately check again or update again.
- **Process-scoped:** the ledger is in graph state, not SQLite. A restart loses it.
- **In-process only:** there is no cross-process or cross-session deduplication.
- **Side effects only:** knowledge-base searches are not deduplicated.
- **Create identity is employee-only:** two different issues for the same employee in one turn collapse to one ticket.
- **Update identity is ticket-only:** two different status changes for the same ticket in one turn collapse to the first.
- **Ordering caveat:** `update_ticket` before a check/provision in the same tool batch can bypass the same-turn guard.

**Tests:**

- `test_duplicate_ticket_creation_is_skipped_during_correction`
- `test_duplicate_ticket_update_appends_only_one_note`
- `test_existing_tools_still_work_and_are_idempotent` (tool-level reactivation/provision idempotency, not the graph ledger)

## Failure and escalation rules

### Rule: blocked or failed tools are never reported as success

`tools_node` prefixes blocked results with `BLOCKED:` and exceptions with `ERROR:`, sets `success=False`, and appends a `tool_failures` record. The executor prompt tells the model not to retry a blocked call and to ask for missing information.

**Tests:** `test_placeholder_name_is_blocked_before_ticket_creation`, `test_tool_failure_is_reported_and_correction_can_recover`.

### Rule: judge failure is not a pass

If the judge call or structured parsing fails:

- `score=0`;
- `passed=False`;
- `verification_status="unavailable"`;
- routing goes directly to finalize;
- `execution_status="unverified"`;
- the final answer carries an explicit escalation note.

**Tests:** `test_judge_failure_never_passes_unverified_response`, `test_malformed_judge_output_is_marked_unverified`, `test_judge_outage_after_correction_finalizes_unverified`, `test_route_after_evaluation_unverified_goes_straight_to_finalize`.

### Rule: retry exhaustion escalates with the best attempt

After `max_correction_attempts` (default 2), finalize returns the highest-scoring non-empty draft and appends an escalation note.

**Tests:** `test_retry_limit_returns_best_response_and_escalates`, `test_executor_api_errors_retry_then_escalate`.

### Rule: empty draft and executor error cannot pass (partial enforcement)

The evaluator appends issues for an empty draft or `state["error"]` and temporarily sets `passed=False`. However, the later pass recomputation only checks the judge's `passed` flag, `verification_status`, and threshold. It does **not** re-check empty-draft/error. Therefore, the guarantee is only as strong as the judge's response and the score.

This discrepancy is documented here and in `docs/PROMPTS_AND_EVALUATION.md`. Tests cover the common cases (judge returns a low score or fails) but do not prove the guard for a judge that returns `passed=true` with a high score on an empty draft.

## Business-rule summary table

| Rule | Enforcement | Where | Main tests |
| --- | --- | --- | --- |
| Real, user-supplied employee name | Hard guard | `_guard_tool_call`, `_name_was_provided` | placeholder test, eval case |
| Issue type and description required | Hard guard | `_guard_tool_call` | placeholder test / code inspection |
| Ticket creation dedupe | Ledger | `_operation_key`, `tools_node` | duplicate ticket test |
| Ticket ID capture | Bookkeeping | `_transition_consent_after_tool` | consent tests |
| Status check needs ticket | Hard guard | `_ticket_exists_for_employee` | consent tests |
| Status check needs pending action | Hard guard | `_guard_tool_call` | consent tests |
| Status check needs later turn | Hard guard | `turn_id > pending_consent_turn` | consent tests |
| Status check needs affirmative text | Hard guard | `_has_affirmative_consent` | routing/consent tests |
| Decline clears consent | State update | `planner_node` | decline test |
| Provisioning needs ticket | Hard guard | `_ticket_exists_for_employee` | provisioning test |
| Provisioning needs missing check | Hard guard | `_check_found_missing_account` | provisioning test |
| Provisioning needs later consent | Hard guard | `pending_consent_*` | provisioning test |
| Update needs ticket ID | Hard guard | `_guard_tool_call` | code inspection |
| Update not same turn as check/provision | Partial hard guard | `_guard_tool_call` order-dependent | code inspection |
| Valid update statuses | Tool validation only | `update_ticket` | direct tool test |
| Duplicate updates suppressed | Ledger | `_operation_key`, `tools_node` | duplicate update test |
| Search KB before answering | Prompt/judge only | prompts | live regression only |
| No false pass on judge outage | Hard routing | `_heuristic_evaluation`, `route_after_evaluation` | judge outage tests |
| Best response on exhaustion | Finalize logic | `finalize_node` | retry-limit test |
## State and consent storage warning

All consent, ticket mapping, and dedupe state described here is **in-memory graph state**. SQLite stores the resulting tickets/users but not the agent's consent or operation ledger. Restarting the process loses consent and dedupe memory. See `docs/STATE_AND_DATA_FLOW.md`.
