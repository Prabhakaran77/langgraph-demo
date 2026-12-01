# Autonomous VPN Support Agent

An autonomous, self-evaluating IT support agent for Acme Corp VPN issues. It
keeps the original LangGraph/LangChain/Gemini/FAISS/SQLite demo functionality
(knowledge-base retrieval, ticket creation, VPN status checks/reactivation,
account provisioning, ticket updates) and adds planning, dynamic tool
execution, LLM-as-a-Judge evaluation, bounded self-correction, optional
LangSmith tracing, and a human-reviewed continuous-improvement pipeline.

## What changed

The original single `chatbot ⇄ tools` loop is now an autonomous graph:

```text
START
  │
  ▼
Planner ──────────────► Executor ◄──────────────┐
                          │  │                 │
                tool call │  │ no tool calls   │
                          ▼  │                 │
                        Tools│                 │
                          │  │                 │
                          └──┘                 │
                          │                    │
                          ▼                    │
                      Evaluator                │
                       │     │                 │
                 pass  │     │ fail, attempts  │
                       │     │ remaining       │
                       │     ▼                 │
                       │  Correction ──────────┤
                       │     │                 │
                       │     └── replan ───────┘
                       ▼
                    Finalize
                       │
                       ▼
                      END
```

- **Planner** turns the latest user message into a small goal-oriented plan.
- **Executor** is a ReAct-style loop that dynamically chooses tools and can
  continue for several tool rounds.
- **Evaluator** is a Gemini LLM-as-a-Judge with structured output.
- **Correction** consumes the judge's issues/suggestions, decides whether to
  re-execute or replan, and never repeats a completed side effect.
- **Finalize** returns the passing response, the best available response, or an
  escalation message when all attempts fail.

Limits are explicit and configurable in `build_agent()`:

| Limit | Default |
| --- | --- |
| Passing score | `80 / 100` |
| Correction attempts | `2` |
| Executor tool rounds | `6` |
| CLI/run-config recursion limit | `60` |

## Project layout

```text
support_agent/
  graph.py         Planner/executor/tools/evaluator/correction/finalize graph
  state.py         Extended typed LangGraph state + multi-turn carry helper
  prompts.py       Versioned planner/executor/judge prompts and business rules
  tools.py         Original SQLite tools and knowledge-base retriever tool
  db.py            SQLite connection/schema helpers
  improvement.py   Evaluation history, recurring-failure analysis, suggestions
  regression.py    Fixed-dataset regression harness
  tracing.py       Optional LangSmith configuration/metadata
tech_support_agent.py   Real LLM/FAISS wiring, public compatibility exports, CLI
init_db.py              Additive database schema setup (preserves existing data)
eval_dataset.json       Fixed evaluation/regression scenarios
tests/                  Mocked-LLM automated tests
```

## Setup

Requirements: Python 3.9+ (the demo is tested on Python 3.12), a Gemini API
key, and the existing `faiss_index/` directory.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
python init_db.py
python tech_support_agent.py
```

`build_knowledge_base.py` is only needed when rebuilding the FAISS index from
`vpn_user_guide.pdf`:

```bash
python build_knowledge_base.py
```

Create `.env` in the project root:

```dotenv
GEMINI_API_KEY=your-gemini-key
# Optional: override the default Gemini chat model.
# GEMINI_MODEL=gemini-3.6-flash
```

`init_db.py` is additive. It creates missing tables and seeds demo users with
`INSERT OR IGNORE`; it does not delete existing tickets or VPN users. On a fresh
database the demo users are Alice Johnson (active) and Bob Smith (inactive
initially); any other name follows the "not found" provisioning path. If you
need a clean demo, back up and remove `support_demo.db`, then run
`python init_db.py` again.

## Optional LangSmith tracing

Tracing is disabled by default and the application runs normally without it.

```dotenv
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=your-langsmith-key
LANGCHAIN_PROJECT=vpn-support-agent
```

When enabled, LangSmith captures graph/node execution, tool invocations and
failures, judge scores/pass flags, correction attempts, side-effect operations,
and final status. `support_agent/tracing.py` also adds evaluation metadata to
the active run. The CLI prints whether tracing is enabled. If the key is
missing, LangChain skips tracing and the agent continues to work.

## Using the agent

```bash
python tech_support_agent.py
```

Example conversation:

```text
You: My VPN stopped working. My name is Bob Smith.
Agent: ...creates a ticket, gives the ticket ID, and asks whether it may check
       the VPN account status.
You: Yes, please check it.
Agent: ...checks the account, reactivates it if inactive, and asks you to retry.
You: It works now.
Agent: ...updates the ticket to resolved.
```

Consent and business rules are enforced in code, not only in prompts:

1. A ticket requires a real employee name supplied by the user. Placeholder
   names (`employee`, `user`, `customer`, etc.) are blocked before SQL insert.
2. `check_vpn_user` requires an existing ticket **and** explicit affirmative
   consent recorded after the agent asked, in a later user turn.
3. `provision_vpn_user` requires a prior check that found no account, plus
   explicit consent recorded in a later turn.
4. `update_ticket` is blocked in the same turn as a status check or
   provisioning.
5. Side-effect operations are tracked with turn-scoped idempotency keys. If a
   correction retry repeats a ticket creation, reactivation, provisioning, or
   ticket update, the cached result is returned and SQLite is not mutated
   again.
6. Tool-reported IDs, statuses, and names are preserved by the prompt rules and
   checked by the judge.

### State

`AgentState` carries conversation messages, user goal, plan/tasks, current step,
tool results, retrieved context, draft/final response, evaluation JSON and
feedback, correction attempts, best response, execution status, consent state,
active tickets, completed operations, and tool failures. `carry_state()` keeps
only conversation/audit/consent fields between CLI turns; the planner resets
ephemeral evaluation fields for each new user turn.

### Evaluation contract

The judge returns structured JSON like:

```json
{
  "score": 92,
  "passed": true,
  "issues": [],
  "evaluation_reason": "Grounded in retrieved installation steps and complete.",
  "correction_suggestions": [],
  "factual_correctness": 95,
  "relevance": 95,
  "rag_grounding": 90,
  "tool_selection": 95,
  "instruction_compliance": 100,
  "response_completeness": 88,
  "needs_replan": false
}
```

`passed` is still forced to `false` in code when `score < 80`, even if the model
sets it to `true`. If the judge is unreachable, a conservative heuristic
fallback keeps the application usable.

### Retry and termination behaviour

- Fail at score `< 80` → correction if fewer than 2 corrections have run.
- Each correction increments the counter, removes the failed draft, and routes
  to executor or planner.
- After 2 corrections, the graph finalizes with the highest-scoring response
  seen and appends an escalation note.
- Executor tool loops stop after 6 rounds.
- If the judge or planner structured call fails, a safe fallback is used rather
  than crashing the conversation.

## Self-improvement pipeline

Every judge result and every tool call is written to SQLite (best effort; an
analytics failure never breaks a support conversation):

- `evaluation_history` — score, pass flag, issues, suggestions, dimensions,
  tool calls/failures, retrieval usage, prompt version, plan, response.
- `tool_events` — per-call success/failure and error.
- `improvement_suggestions` — human-reviewable proposed changes.
- `prompt_versions` — version/config metadata for prompt/config changes.
- `regression_runs` — fixed-dataset results for candidate configurations.

Generate a report:

```bash
python -m support_agent.improvement
python -m support_agent.improvement --json
python -m support_agent.improvement --limit 500
```

The report identifies recurring issues, weak retrieval examples, tool failure
rates, score averages, and proposed improvements. Suggestions start in
`proposed` status:

```bash
python -m support_agent.improvement --approve 3
python -m support_agent.improvement --reject 4
```

Nothing automatically edits prompts or production code. A proposed change must
be implemented as a candidate, run against the fixed dataset, reviewed, and
approved.

### Regression testing a candidate prompt/configuration

The harness supports a fixed dataset of scripted turns and expectations:

```bash
python -m support_agent.regression
python -m support_agent.regression --dataset eval_dataset.json
python -m support_agent.regression --config-version candidate-v2
```

Each case can assert required tools, forbidden tools, final response content,
final status, and evaluation pass/fail. Results are stored in
`regression_runs`. The live run requires a Gemini key and makes real model
calls; unit tests use mocked models.

### Versioning and rollback

- `PROMPT_VERSION` in `support_agent/prompts.py` identifies the active prompt
  configuration and is stored with every evaluation/regression result.
- `register_prompt_version()` records the model/threshold/retry configuration.
- Keep candidate prompts behind review; compare their `regression_runs` pass
  rate against the current version before approval.
- To roll back, revert the prompt/config commit (Git) and re-run
  `python -m support_agent.regression`; historical `evaluation_history`,
  `prompt_versions`, and `regression_runs` remain available for comparison.

## Tests

```bash
source .venv/bin/activate
pytest -q
```

The suite uses scripted/mocked LLMs and temporary SQLite databases. It covers:

- Planner → executor → RAG tool → evaluator flow
- Evaluation pass/fail and threshold enforcement
- Judge fallback when the LLM judge is unavailable
- Executor correction and planner replan routing
- Retry limit, best-response selection, and escalation
- Conditional routing helpers
- Existing tool behaviour (ticket, reactivation, provisioning, update)
- Placeholder-name rejection and consent enforcement across turns
- Duplicate ticket creation/update prevention during correction retries
- Evaluation history, improvement suggestions, and regression harness
- Optional LangSmith configuration/no-op behaviour

## Demo scenarios

1. **Knowledge-base question**
   - "How do I install the VPN client on Windows?"
   - Expected: RAG search, grounded installation answer, no ticket.
2. **Inactive user reactivation**
   - "My VPN stopped working. My name is Bob Smith."
   - Then: "Yes, please check my status."
   - Expected: ticket created, status check only after consent, account
     reactivated, user asked to retry.
3. **New account provisioning**
   - Use a name not in `vpn_user_access` (e.g. Charlie Brown).
   - Give the name, consent to the status check, then consent to account
     creation.
   - Expected: ticket, missing-account check, consent-gated provisioning.
4. **Consent refusal**
   - Decline the status check or account creation.
   - Expected: no check/provision mutation; ticket remains open for IT.
5. **Self-correction**
   - Ask a broad VPN question; the judge may flag missing grounding or
     completeness. The correction node retries and returns the best response or
     escalates after two corrections.

If Gemini returns a transient `503` for the default model, set a currently
available Gemini model in `.env`:

```dotenv
GEMINI_MODEL=gemini-3-flash-preview
```

## Exact commands

```bash
# Install
pip install -r requirements.txt
pip install -r requirements-dev.txt

# Database / index
python init_db.py
python build_knowledge_base.py   # only when rebuilding FAISS

# Run the agent
python tech_support_agent.py

# Evaluation/improvement and regression
python -m support_agent.improvement
python -m support_agent.improvement --json
python -m support_agent.regression

# Tests
pytest -q
```
