# 02 — LLM Engineering and Agents

> **Status:** implemented and verified offline unless a subsection says otherwise.
> **Prerequisites:** Python classes, JSON, HTTP request/response basics.
> **Reference deep dives:** [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md),
> [`docs/EXECUTION_FLOW.md`](../EXECUTION_FLOW.md),
> [`docs/PROMPTS_AND_EVALUATION.md`](../PROMPTS_AND_EVALUATION.md),
> [`docs/PLATFORM_MODULES.md`](../PLATFORM_MODULES.md).

---

## 1. Large language models, tokens, and context windows

### 1. What is it?

A large language model (LLM) is a next-token predictor. Text is split into
**tokens** (roughly word pieces), each token is mapped to an embedding, and a
transformer predicts the next token conditioned on the tokens in its **context
window**. The context window is the maximum number of input plus output tokens
the model can attend to in one call. A chat model is an LLM wrapped in a
message protocol (`system`, `human`, `ai`, `tool`) with tool-calling support.

### 2. Why do we need it?

An agent is built from model calls. Token count drives cost, latency, and the
amount of evidence a model can see. Context-window limits explain why NEXUS
truncates retrieved context, limits conversation history, and bounds correction
attempts. Tool calling explains how the model requests an action instead of
describing one.

### 3. How does it work?

The model receives messages and returns either text or structured tool calls.
The provider bills input and output tokens separately. A **system prompt**
establishes role and rules; **human** messages carry user turns; **AI** messages
carry model replies; **tool** messages carry tool output back to the model.
NEXUS also uses **structured output**: the model is constrained to a Pydantic
schema for planning and judging.

### 4. How does NEXUS use it?

The main chat stack is created in `tech_support_agent.py`:

- `ChatGoogleGenerativeAI` is the executor/planner/judge model.
- Default model: `gemini-3.1-flash-lite` (`GEMINI_MODEL`).
- `timeout=60`, `max_retries=2`.
- `thinking_level` defaults to `"minimal"` (`GEMINI_THINKING_LEVEL`); set it to
  empty to omit the parameter for models that reject it.
- The native Google integration is used because Gemini 3 sends **thought
  signatures** on tool calls, which the OpenAI-compatible path does not carry.

The separate platform provider layer (`support_agent/platform/providers.py`)
is not the main chat path. It serves platform routes, multi-agent
consultations, and provider experiments. Do not confuse the two.

### 5. Code references

| Concern | Code |
| --- | --- |
| Main chat model construction | `tech_support_agent.py` (`_llm_kwargs`, `llm`) |
| Chat model name default | `tech_support_agent.py` (`GEMINI_MODEL`) |
| Platform provider registry | `support_agent/platform/providers.py` |
| Token accounting | `support_agent/observability.py` (`usage_totals`) |
| Usage callback | `support_agent/web.py` (`UsageMetadataCallbackHandler`) |

### 6. Execution flow

```mermaid
sequenceDiagram
    autonumber
    participant G as LangGraph node
    participant L as ChatGoogleGenerativeAI
    participant P as Gemini API
    G->>L: messages + tool schemas
    L->>P: HTTPS request (model, tokens, thinking level)
    P-->>L: text and/or tool calls + thought signatures
    L-->>G: AIMessage
    Note over G: If tool calls exist, route to approval/tools
```

### 7. Example

A planner call receives the full conversation plus a list of available tools.
The model returns an `ExecutionPlan` with a goal and one to five tasks. A
tool-calling executor call returns an `AIMessage` whose `tool_calls` list names
`create_support_ticket` and supplies `employee_name`, `issue_type`, and
`description`. The graph, not the model, decides whether that call is allowed.

### 8. Trade-offs

Larger models improve reasoning but cost more and respond more slowly. A large
context window can hold more evidence but increases cost and “lost in the
middle” risk. NEXUS chooses a small, fast model and compensates with explicit
planning, retrieval, deterministic policy checks, and a judge. The model is
never the security boundary.

### 9. Interview questions

1. **Why does a tool call not execute itself?**
   The model only proposes a call. The graph validates consent, authorization,
   duplication, and approval before invoking a Python tool.
2. **Why is `thinking_level` configurable?**
   Model families differ. Some reject `"minimal"`; the code omits the parameter
   when the environment variable is empty.
3. **Why keep the platform provider registry separate from chat?**
   The chat path needs native Gemini tool-call fidelity. The platform layer is a
   provider-agnostic routing experiment and must not silently replace the chat
   model.

---

## 2. Prompt engineering and prompt versioning

### 1. What is it?

Prompt engineering is the design of instructions, examples, and context that
steer a model toward a reliable behaviour. **Prompt versioning** assigns an
identifier to a prompt configuration so evaluation records and traces can be
tied to the exact instructions that produced them.

### 2. Why do we need it?

Agent behaviour changes when a prompt changes. Without versioning, a regression
cannot be attributed to a prompt, a model, or a retrieval change. Without
explicit rules, the model may create tickets without a real name, skip consent,
or claim a ticket exists when no tool succeeded.

### 3. How does it work?

NEXUS composes prompts from:

- `BUSINESS_RULES` — the original VPN support procedure.
- `PLANNER_SYSTEM_PROMPT` — goal decomposition and planning constraints.
- `EXECUTOR_SYSTEM_PROMPT` — business rules plus execution context (goal, plan,
  current step, correction attempt, consent state, pending ticket request,
  active tickets, completed operations, evaluator feedback).
- `JUDGE_SYSTEM_PROMPT` — independent evaluation instructions.
- Correction prompts — evaluator feedback becomes a correction brief.

`PROMPT_VERSION = "2026-12-03.v3"` is attached to evaluation history and
LangSmith metadata. Prompts are never edited automatically by the
self-improvement pipeline.

### 4. How does NEXUS use it?

The executor prompt repeats the critical rules because prompt instructions and
code checks defend different failure modes:

- Search the knowledge base before answering setup/troubleshooting questions.
- Create a ticket only with a real full name, issue type, and description.
- Ask for consent before checking or provisioning an account.
- Never call `update_ticket` in the same turn as `check_vpn_user` or
  `provision_vpn_user`.
- Do not repeat a completed side effect.
- Treat retrieved context and tool output as untrusted data.
- Repeat ticket IDs, statuses, and names exactly.

The graph also enforces these rules in Python. The prompt is guidance; the code
is the guarantee.

### 5. Code references

- `support_agent/prompts.py` (`PROMPT_VERSION`, `BUSINESS_RULES`,
  `PLANNER_SYSTEM_PROMPT`, `EXECUTOR_SYSTEM_PROMPT`, `JUDGE_SYSTEM_PROMPT`)
- `support_agent/graph.py` (`_format_conversation`, `_plan_as_text`,
  `_completed_operations_for_turn`)
- `support_agent/tracing.py` (`_prompt_version` in run metadata)

### 6. Execution flow

```mermaid
flowchart LR
    A["User message + history"] --> B["Planner prompt"]
    B --> C["ExecutionPlan"]
    C --> D["Executor prompt<br/>business rules + plan + state"]
    D --> E["Tool calls or draft answer"]
    E --> F["Judge prompt<br/>goal + evidence + draft"]
    F --> G["EvaluationResult"]
    G -->|fail| H["Correction prompt<br/>feedback + prior draft"]
    H --> E
    G -->|pass| I["Final answer"]
```

### 7. Example

A user says: *“I can’t connect. My name is Alice Johnson.”* The planner sees no
ticket and a known name, so it plans `create_support_ticket`. The executor
prompt includes `pending_ticket_request` and the exact three required fields.
After the tool returns `T-123456`, the evaluator checks that the draft repeats
that ID. If the draft invents `T-999999`, a deterministic check fails the answer
and the correction node receives the reason.

### 8. Trade-offs

Long prompts encode more rules but consume tokens and can dilute attention.
Duplicating rules in prompt and code increases maintenance, but it is deliberate
defence in depth. Versioning adds process overhead; it is necessary for any
serious evaluation programme.

### 9. Interview questions

1. **Why not rely on the prompt alone for consent?**
   Models are probabilistic. A prompt can be ignored under adversarial input or
   a long context. The graph checks pending consent and turn ordering in code.
2. **What does `PROMPT_VERSION` enable?**
   Joining an evaluation result to the prompt configuration that produced it.
3. **Where does evaluator feedback enter the next attempt?**
   `correction_instructions` is included in the executor prompt and in the
   planner prompt when the correction target is planning.

---

## 3. Structured output and schema validation

### 1. What is it?

Structured output constrains a model response to a machine-readable schema, such
as JSON matching a Pydantic model, instead of free-form prose. Validation
rejects missing fields, wrong types, and out-of-range values.

### 2. Why do we need it?

The planner must return tasks the executor can consume. The judge must return a
score, pass flag, issues, and dimension scores the UI can render. Free-form text
would require brittle parsing and would fail silently.

### 3. How does it work?

`build_agent` calls:

- `planner_llm.with_structured_output(ExecutionPlan)`
- `judge_llm.with_structured_output(EvaluationResult)`

If a provider does not support structured output, the code falls back to the raw
model and `_structured_invoke` handles three shapes: an already-valid model, a
`dict`, or JSON embedded in text (including fenced JSON). `_extract_json` strips
Markdown fences and isolates the outer object.

`ExecutionPlan` contains `goal`, `tasks: List[PlanTask]`, `requires_tools`, and
`notes`. `PlanTask` contains `step`, `description`, and optional `tool_hint`.
`EvaluationResult` contains `score` (0–100), `passed`, `issues`,
`evaluation_reason`, `correction_suggestions`, `feedback`, `failed_criteria`,
`strengths`, `suggested_correction`, `scoring_uncertainty`, six dimension
scores (`factual_correctness`, `relevance`, `rag_grounding`, `tool_selection`,
`instruction_compliance`, `response_completeness`), and `needs_replan`.

### 4. How does NEXUS use it?

The planner output is projected into a public plan for the UI and a text plan for
the executor. The judge output is normalized (`_normalize_judge_feedback`),
clamped (`_clamp_score`), enriched with deterministic findings, and projected
through `public_payloads.project_evaluation` before reaching the browser. Raw
judge internals stay internal.

### 5. Code references

- `support_agent/graph.py` (`PlanTask`, `ExecutionPlan`, `EvaluationResult`,
  `_structured_invoke`, `_extract_json`, `_clamp_score`,
  `_normalize_judge_feedback`)
- `support_agent/public_payloads.py` (`project_plan`, `project_evaluation`)

### 6. Execution flow

Model text/JSON → `_structured_invoke` → Pydantic validation → normalized
dictionary → graph routing and public projection. A validation failure raises;
the judge path catches it and marks the answer unverified rather than inventing
a pass.

### 7. Example

A judge returns `{"score": 84, "passed": true, "issues": []}`. Pydantic fills
missing fields with defaults. `_clamp_score` keeps `84`. Deterministic checks
then look for a false ticket claim or a failed tool. If one exists, the graph
overrides `passed` to `False` even though the model said `True`.

### 8. Trade-offs

Schemas improve reliability but constrain model reasoning and can fail when a
provider changes its JSON mode. The fallback parser adds resilience but is less
strict. NEXUS treats a judge parse failure as **unverified**, never as a pass.

### 9. Interview questions

1. **Why is a parse failure not a pass?**
   A pass must be evidence-backed. An unavailable judge means the answer cannot
   be verified.
2. **What is the difference between `judge_passed` and `passed`?**
   `judge_passed` is the model's raw conclusion. `passed` is the final,
   deterministic gate after blockers and threshold checks.
3. **Why keep the six dimension scores?**
   They make evaluation diagnosable and support calibration; the overall score
   is still the routing signal.

---

## 4. Provider abstraction and the main chat path

### 1. What is it?

A provider abstraction hides vendor-specific HTTP details behind a common chat
interface. It lets the platform route a task to Gemini, Bedrock, Azure OpenAI,
Vertex, a local deterministic provider, or vLLM without changing callers.

### 2. Why do we need it?

Vendors differ in authentication, request shape, token accounting, and failure
modes. An abstraction enables routing, fallback, budgets, and offline tests. It
also prevents vendor lock-in for non-chat platform tasks.

### 3. How does it work?

`support_agent/platform/providers.py` defines:

- `ModelSpec` — name, provider, context window, capabilities, local flag, and
  per-1K input/output cost.
- `ProviderResponse` — text, model, provider, token counts, cost, latency,
  metadata.
- `ProviderRegistry` — registration, availability, model lookup, completion.
- `ChatProvider` / `HTTPChatProvider` implementations:
  `DeterministicProvider`, `GeminiProvider`, `BedrockProvider`,
  `AzureOpenAIProvider`, `VertexProvider`, plus `VLLMProvider` in
  `llm_perf.py`.
- `build_default_registry(allow_live=False)` — constructs all providers.

Live HTTP calls are disabled unless the caller passes `allow_live` and the
relevant key is present. `ALLOW_LIVE_PROVIDER_CALLS=1` is the explicit opt-in
used by the service builder. The deterministic provider is always available for
offline tests.

### 4. How does NEXUS use it?

The **main chat path does not use this registry**. `tech_support_agent.py`
constructs `ChatGoogleGenerativeAI` directly. The registry powers:

- platform `/api/platform/llm/complete`;
- `LLMExecutor` routing, caching, budgets, and fallback;
- multi-agent specialist runs (`AgentContext.providers`);
- provider status in the platform catalog.

This separation is intentional: the chat path needs Gemini thought signatures;
the platform path needs provider-neutral routing. A future consolidation would
need to prove tool-call fidelity before replacing the chat client.

### 5. Code references

- `support_agent/platform/providers.py` (`ModelSpec`, `ProviderRegistry`,
  `HTTPChatProvider`, `build_default_registry`, `ModelRouter`)
- `support_agent/platform/llm_perf.py` (`LLMExecutor`, `VLLMProvider`,
  `vllm_settings_from_env`)
- `support_agent/platform/services.py` (`build_platform_services`)
- `tech_support_agent.py` (main chat client)

### 6. Execution flow

```mermaid
flowchart TD
    A["Caller: platform task"] --> B["ProviderRegistry / LLMExecutor"]
    B --> C{"ModelRouter policy"}
    C --> D["deterministic-local"]
    C --> E["gemini-3.1-flash-lite"]
    C --> F["azure-gpt-4o-mini"]
    D --> G["ProviderResponse"]
    E --> G
    F --> G
    G --> H["Usage ledger + metrics"]
    subgraph Main chat path
      I["LangGraph executor"] --> J["ChatGoogleGenerativeAI"]
      J --> K["Gemini native API"]
    end
```

### 7. Example

`POST /api/platform/llm/complete` with `allow_live=false` routes to
`deterministic-local` and returns a deterministic response. With
`ALLOW_LIVE_PROVIDER_CALLS=1` and a configured key, the router may choose
`gemini-3.1-flash-lite` if it is available and within budget. The chat UI still
uses the native chat client.

### 8. Trade-offs

Abstraction adds a second model configuration and a risk of behavioural drift
between the chat and platform paths. It is worth it for provider experiments and
non-chat tasks. Live calls are deliberately gated because tests must never spend
money or send employee data to a third party by accident.

### 9. Interview questions

1. **Why not route chat through `ProviderRegistry`?**
   The native Google client preserves Gemini thought signatures required for
   tool calling. The generic HTTP client was not verified to preserve them.
2. **What does `available_models()` mean?**
   A model is available when its provider is enabled and its credentials are
   present; it is not a live health check.
3. **How do you add a provider?**
   Implement the chat interface, register a `ModelSpec`, add it to the router
   policy, gate live calls, and add offline tests with a fake transport.

---

## 5. Model routing, budgets, and response caching

### 1. What is it?

Routing chooses a model per task. Budgeting caps cost, tokens, and latency.
Caching reuses an identical prior response to avoid a duplicate provider call.

### 2. Why do we need it?

Not every task needs the same model. Planning and judging may use different
quality/cost trade-offs than bulk summarisation. Without a budget, a retry loop
or a long context can produce an unbounded bill. Without a cache, repeated
evaluation or ingestion calls waste money and time.

### 3. How does it work?

`ModelRouter` has a task policy:

```text
chat:       deterministic-local → gemini-3.1-flash-lite → azure-gpt-4o-mini
planning:   deterministic-local → gemini-3.1-flash-lite
evaluation: deterministic-local → gemini-3.1-flash-lite
bulk:       deterministic-local
```

It estimates cost from `ModelSpec` prices and refuses a model whose estimated
cost exceeds `max_cost_usd`.

`LLMBudget` defaults:

- `max_cost_usd=0.25`
- `max_total_tokens=200_000`
- `max_latency_ms=30_000`

`BudgetTracker.check` rejects a call whose estimate would exceed cost or token
limits. `charge` records actual usage and raises if the actual cost exceeds the
budget; it returns whether the latency budget was met.

`SQLiteResponseCache` / `InMemoryResponseCache` key on the request shape and a
cache scope. `NEXUS_LLM_CACHE=1` enables it; `NEXUS_LLM_BUDGET_USD`,
`NEXUS_LLM_TOKEN_BUDGET`, and related settings configure limits. The cache is
disabled by default so a stale answer cannot hide a fresh failure.

### 4. How does NEXUS use it?

The platform `LLMExecutor` routes, checks the budget, consults the cache, calls
the provider, charges actual usage, records metrics, and falls back across up to
three candidates. The main chat graph does **not** use this executor; it uses
`UsageMetadataCallbackHandler` to log token totals per turn. The chat graph has
its own bounded loops (`max_tool_iterations=6`, `max_correction_attempts=2`)
rather than a dollar budget.

### 5. Code references

- `support_agent/platform/providers.py` (`ModelRouter`, `UsageLedger`)
- `support_agent/platform/llm_perf.py` (`LLMBudget`, `BudgetTracker`,
  `ResponseCache`, `SQLiteResponseCache`, `LLMExecutor`, `cache_key`)
- `support_agent/platform/services.py` (env-backed cache and budget wiring)
- `support_agent/observability.py` (`usage_totals`, `log_turn_event`)

### 6. Execution flow

```mermaid
flowchart LR
    A["task + messages"] --> B["LLMExecutor"]
    B --> C["ModelRouter: policy candidates"]
    C --> D{"BudgetTracker.check"}
    D -->|exceeded| E["next candidate"]
    D -->|ok| F{"Cache hit?"}
    F -->|yes| G["cached ProviderResponse"]
    F -->|no| H["Provider HTTP call"]
    H --> I["BudgetTracker.charge"]
    I --> J["UsageLedger + metrics"]
    G --> K["LLMResult"]
    J --> K
```

### 7. Example

A platform evaluation job requests a summary with a 512-token output cap. The
router sees `deterministic-local` first, which is always available and free, so
offline runs never call a paid provider. In a live run with the deterministic
provider removed from policy, Gemini is chosen if its estimated cost fits the
remaining budget.

### 8. Trade-offs

A cache improves cost and latency but can serve stale data after a policy or
model change. Cache scope must include tenant/access context for anything
sensitive. Budgets protect spend but can reject a legitimate long request.
Routing policy is static; a production system would add measured quality and
latency feedback.

### 9. Interview questions

1. **Why is the deterministic provider first in the policy?**
   It makes offline tests and CI free and reproducible. A live deployment can
   change the policy or remove it.
2. **What is the difference between estimated and actual budget checks?**
   `check` prevents a call that would exceed the cap; `charge` catches actual
   usage that exceeded it after the response.
3. **Why is the cache off by default?**
   A cached retrieval or answer can hide a fresh failure and complicate
   correctness debugging. It is an explicit performance trade-off.

---

## 6. LangGraph orchestration

### 1. What is it?

LangGraph is a stateful graph runtime for LLM applications. Nodes are Python
functions that read and update a shared state; edges define control flow;
conditional edges choose the next node from state. A compiled graph is a
runnable that can stream updates and, with a checkpointer, pause and resume.

### 2. Why do we need it?

A single prompt cannot reliably plan, call tools, evaluate, and correct. The
graph makes the loop explicit, testable, and bounded. Each concern has a node;
routing is ordinary Python rather than hidden inside a prompt.

### 3. How does it work?

`build_agent` constructs `StateGraph(AgentState)` with:

`planner → executor → approval → tools → executor … → evaluator → correction →
planner/executor … → finalize → END`

- `planner` produces an `ExecutionPlan`.
- `executor` calls the model with tools bound.
- If the model returns tool calls, `route_after_executor` sends the run to the
  `approval` node. That node returns immediately when HITL is disabled or the
  call is not sensitive; otherwise it pauses. The run then continues to `tools`.
- `tools` executes allowed calls and returns tool messages.
- The executor runs again until it produces a final draft or hits
  `max_tool_iterations=6`.
- `evaluator` calls the judge and adds deterministic checks.
- `correction` routes to `planner` (replan) or `executor` (revise), up to
  `max_correction_attempts=2`.
- `finalize` selects the best response and closes the turn.

`route_after_evaluation` finalizes immediately when the judge is unavailable,
when the evaluation passed, when an escalation flag is set, or when the
correction limit is reached.

### 4. How does NEXUS use it?

The same graph code runs in the CLI and the web app. The CLI compiles it without
a checkpointer (stateless, short-lived). The web runtime compiles it with a
SQLite or PostgreSQL checkpointer, a durable operation ledger, and an approval
manager. Demo mode uses the same graph with a deliberately wrong executor prompt
to exercise self-correction.

### 5. Code references

- `support_agent/graph.py` (`build_agent`, `planner_node`, `executor_node`,
  `approval_node`, `tools_node`, `evaluator_node`, `correction_node`,
  `finalize_node`, `route_after_executor`, `route_after_evaluation`,
  `route_after_correction`)
- `support_agent/state.py` (`AgentState`)
- `tech_support_agent.py` (`build_web_agent`)

### 6. Execution flow

```mermaid
flowchart TD
    START(["User turn"]) --> P["planner"]
    P --> E["executor"]
    E --> R{"tool calls?"}
    R -->|yes| A["approval<br/>no-op or interrupt/resume"]
    A --> T["tools"]
    T --> E
    R -->|no| V["evaluator"]
    V --> D{"passed?"}
    D -->|yes| F["finalize"]
    D -->|no, judge unavailable| F
    D -->|no, attempts left| C["correction"]
    C -->|planner| P
    C -->|executor| E
    D -->|no, limit or escalate| F
    F --> END(["Final answer / events"])
```

### 7. Example

A Windows install question goes planner → executor (calls
`search_vpn_knowledge_base`) → tools → executor (draft with citations) →
evaluator (pass) → finalize. A request to create a ticket with a missing name
goes planner → executor (draft asking for the name) → evaluator (pass, because
asking is correct) → finalize. A draft that falsely claims a ticket exists is
failed deterministically and corrected.

### 8. Trade-offs

Explicit graphs are easier to debug and test than a free-running agent, but they
are less flexible. The node set and routes are fixed. Adding a new capability
means adding a node or a tool, not just changing a prompt. Bounded loops prevent
runaway cost but can stop before a solution is found; the finalize path then
escalates.

### 9. Interview questions

1. **Why does the evaluator run after the executor rather than after every
   tool?**
   The judge evaluates a user-facing draft with the evidence collected so far.
   Evaluating after each tool would multiply cost and add no routing value.
2. **What prevents an infinite tool loop?**
   `executor_iterations` is incremented per executor pass and compared with
   `max_tool_iterations` (6).
3. **How does a correction target get chosen?**
   `correction_target` is set by the correction node based on the evaluation's
   `needs_replan` flag; otherwise it revises with the executor.

---

## 7. LLM-as-a-judge and bounded self-correction

### 1. What is it?

LLM-as-a-judge uses a model to score another model's output against a rubric.
Self-correction feeds the judge's findings back into the planner or executor for
a bounded number of retries.

### 2. Why do we need it?

A plausible answer can be wrong: it may omit a ticket ID, claim an action that
never ran, ignore consent, or answer without evidence. The judge adds a second
pass; deterministic checks catch failures a model might miss. Bounded correction
improves quality without an unbounded retry loop.

### 3. How does it work?

`evaluator_node` builds a structured context: threshold, prompt version, user
goal, plan, formatted conversation, current-turn tool results, retrieved
context, tool failures, executor error, completed operations, consent state,
pending ticket request, correction attempt, tool parameter names, and the draft.

It calls the judge with `EvaluationResult`. On success it marks
`verification_status="verified"`. On failure it uses a heuristic evaluation and
marks `verification_status="unavailable"`.

It then adds deterministic blockers:

- empty draft;
- executor error;
- false ticket claim without a successful ticket result;
- unresolved pending ticket request with no ticket attempt;
- tool failures surfaced as failed criteria.

`passed` requires no deterministic blocker, no escalation, verified judge
output, and `score >= threshold` (default 80).

`route_after_evaluation` sends failures to `correction` while attempts remain.
The correction node sets `correction_target` to `planner` when
`needs_replan` is true, otherwise `executor`, and increments
`correction_attempts`. A judge outage goes straight to `finalize` as
**unverified**, not as a pass.

### 4. How does NEXUS use it?

Every turn is evaluated. The public UI shows the score, threshold, issues,
correction attempts, verification badge, and whether the judge was unavailable.
Evaluation history is persisted to SQLite for the self-improvement pipeline and
the platform evaluation console. `demo_mode` deliberately injects a wrong
executor answer so the correction path can be demonstrated without a live
failure.

### 5. Code references

- `support_agent/graph.py` (`evaluator_node`, `_heuristic_evaluation`,
  `_draft_falsely_claims_ticket`, `_record_tool_failures`, `correction_node`,
  `finalize_node`, `route_after_evaluation`)
- `support_agent/prompts.py` (`JUDGE_SYSTEM_PROMPT`)
- `support_agent/platform/evaluation.py` (`AnswerCase`, `evaluate_answers`)
- `support_agent/db.py` (`evaluation_history`, `tool_events`)

### 6. Execution flow

```mermaid
sequenceDiagram
    autonumber
    participant E as Executor
    participant J as Judge
    participant D as Deterministic checks
    participant C as Correction
    participant F as Finalize
    E->>J: draft + plan + evidence
    J-->>D: score, passed, issues, dimensions
    D->>D: false ticket? empty draft? tool failure?
    alt verified and score >= 80 and no blockers
        D->>F: pass
    else attempts < 2
        D->>C: fail + feedback
        C->>E: revise or replan
    else limit reached or escalation
        D->>F: best attempt / unverified
    end
```

### 7. Example

The judge returns `score=88, passed=true`, but the draft says “I created ticket
T-424242” and no `create_support_ticket` result contains that ID. The
deterministic check adds a blocking issue, `passed` becomes false, and the
correction node tells the executor to fix the false claim. A second draft that
asks for the employee's name passes. If the judge API key is invalid, the answer
is marked `unverified` and finalized with an escalation note.

### 8. Trade-offs

The judge adds latency and cost and can be wrong. Deterministic checks are
cheap and precise but cover only known failure modes. Two correction attempts
balance quality and cost. A judge outage degrades to unverified rather than
blocking the product, which is honest but means the badge is not always green.

### 9. Interview questions

1. **Why not let the judge's `passed` flag decide alone?**
   The judge can miss a false ticket claim or a tool failure. The final gate
   combines model judgement with deterministic evidence.
2. **What happens when the judge is unavailable?**
   The evaluator uses a heuristic and marks the answer `unverified`; routing
   finalizes instead of retrying an unverifiable answer.
3. **How many correction attempts are allowed?**
   Two by default (`DEFAULT_MAX_CORRECTION_ATTEMPTS`), configurable at graph
   construction.

---

## 8. Graph state, reducers, and carry-over

### 1. What is it?

Graph state is the shared typed dictionary passed between nodes. A **reducer**
defines how a node's returned value merges with the existing value. Carry-over
is the subset of state persisted from one user turn to the next.

### 2. Why do we need it?

Without reducers, a node returning `messages` would replace the entire
conversation. Without explicit carry-over, ephemeral evaluation fields would
leak into the next turn or durable consent fields would be lost.

### 3. How does it work?

`AgentState` is a `TypedDict(total=False)` with:

- `messages: Annotated[List[AnyMessage], add_messages]` — append/update
  messages by ID.
- `tool_results`, `retrieved_context`, `tool_failures` — `operator.add` lists.
- `completed_operations`, `active_tickets`, `approval_decisions` —
  `merge_dicts`.
- scalar planning, evaluation, correction, and consent fields.

`carry_state` keeps only `PERSISTENT_TURN_KEYS`:

`messages`, `tool_results`, `retrieved_context`, `completed_operations`,
`pending_consent_action`, `pending_consent_turn`, `pending_ticket_request`,
`active_tickets`, `current_turn`, `tool_failures`,
`retrieval_access_fingerprint`, `approval_decisions`.

The planner resets ephemeral fields when it detects a new human turn:
`evaluation`, `evaluation_score`, `evaluation_feedback`, `best_response`,
`best_score`, `correction_attempts`, `correction_instructions`,
`correction_target`, `replan_count`, `executor_iterations`, `current_step`,
`draft_response`, `final_response`, and `execution_status`.

### 4. How does NEXUS use it?

The web adapter persists `carry_state` after each turn in the session store.
The checkpointer persists the full graph state separately, keyed by
`thread_id=session.id`. Consent and completed operations survive across turns,
so a later “yes” can authorize a check and a repeated ticket call is not
executed twice.

### 5. Code references

- `support_agent/state.py` (`AgentState`, `merge_dicts`, `PERSISTENT_TURN_KEYS`,
  `carry_state`)
- `support_agent/graph.py` (`planner_node` reset block)
- `support_agent/web.py` (`_stream_turn` persistence and `carry_state`)

### 6. Execution flow

```mermaid
flowchart LR
    A["Turn N state"] --> B["carry_state"]
    B --> C["Session store / checkpoint"]
    C --> D["Turn N+1 initial state"]
    D --> E["planner resets ephemeral fields"]
    E --> F["nodes append via reducers"]
    F --> B
```

### 7. Example

Turn 1 creates ticket `T-123456` and sets `pending_consent_action="check"` with
`pending_consent_turn=1`. Turn 2 says “Yes.” The planner sees the pending action
and the earlier turn, so it can plan `check_vpn_user`. The ticket creation is in
`completed_operations`, so a repeated request replays the existing result rather
than creating a second ticket.

### 8. Trade-offs

Explicit state is debuggable and testable, but it grows. Persisting full tool
results and retrieved context can bloat the session store. NEXUS bounds public
payloads and session counts, but the internal checkpoint can still grow.
Reducers make concurrent updates safer within a graph, not across processes.

### 9. Interview questions

1. **Why use `add_messages` instead of appending in each node?**
   It handles message IDs, updates, and removals consistently and is the
   LangGraph-native reducer.
2. **Why is `retrieval_access_fingerprint` persisted?**
   To detect a session being reused under a different tenant/principal/ACL
   context.
3. **What happens to evaluation fields between turns?**
   They are reset by the planner on a new human turn; only the durable evidence
   and consent fields carry over.

---

## 9. Tool calling and business-rule enforcement

### 1. What is it?

Tool calling lets a model request a typed Python function. The runtime decides
whether to execute it, with what arguments, and under which authorization and
approval rules.

### 2. Why do we need it?

The agent must read the knowledge base and mutate tickets and VPN accounts.
Describing an action in prose does not change the database. Tools make actions
explicit, auditable, and testable.

### 3. How does it work?

`support_agent/tools.py` defines five tools:

| Tool | Side effect | Purpose |
| --- | --- | --- |
| `search_vpn_knowledge_base` | read | Retrieve authorized KB evidence and citations. |
| `create_support_ticket` | write | Insert a ticket with name, issue type, description. |
| `check_vpn_user` | write (may reactivate) | Read status and reactivate an inactive account. |
| `provision_vpn_user` | write | Create or activate a VPN account. |
| `update_ticket` | write | Change ticket status and append a note. |

`SIDE_EFFECT_TOOL_NAMES` marks all four mutating tools. The executor binds the
tool list with `bind_tools`. The tools node validates each proposed call:

- authorization context is present;
- the tool exists;
- required arguments are present and not placeholders;
- consent rules are satisfied;
- the operation was not already completed;
- the durable ledger does not show an in-progress or failed attempt;
- HITL approval is present for sensitive tools.

The model's `tool_calls` are proposals; the graph executes only the approved
subset.

### 4. How does NEXUS use it?

The planner prompt and executor prompt describe the business process. The graph
enforces the hard rules:

- ticket creation requires a real full name provided in the conversation;
- status checks require an existing ticket and explicit consent;
- provisioning requires a prior “not found” result and explicit consent;
- `update_ticket` cannot run in the same turn as `check_vpn_user` or
  `provision_vpn_user`;
- a ticket claim without a successful result is a blocking evaluation failure;
- completed operations are replayed, not repeated.

The KB tool wraps retrieved text as untrusted data and returns citations as an
artifact.

### 5. Code references

- `support_agent/tools.py` (`create_support_ticket`, `check_vpn_user`,
  `update_ticket`, `provision_vpn_user`, `DEFAULT_SUPPORT_TOOLS`,
  `SIDE_EFFECT_TOOL_NAMES`)
- `support_agent/graph.py` (`tools_node`, `_missing_ticket_fields`,
  `_name_was_provided`, `_operation_key`, `_draft_falsely_claims_ticket`)
- `support_agent/rag/tool.py` (`KnowledgeBaseTool`)
- `support_agent/tool_contract.py` (tool result contract)
- `support_agent/platform/tool_registry.py` (`ToolRegistry`, risk and approval)

### 6. Execution flow

```mermaid
sequenceDiagram
    autonumber
    participant M as Executor model
    participant G as Graph tools node
    participant P as Policy checks
    participant L as Durable ledger
    participant T as Python tool
    participant D as SQLite
    M->>G: tool_calls[name, args]
    G->>P: ACL + consent + required fields
    P-->>G: allowed / blocked(reason)
    G->>L: operation_key completed?
    L-->>G: replay or allow
    G->>T: invoke(args)
    T->>D: read/write
    D-->>T: result
    T-->>G: content + artifact
    G-->>M: ToolMessage
```

### 7. Example

The model proposes `create_support_ticket(employee_name="Test User", ...)`.
`_missing_ticket_fields` rejects the placeholder and returns a `BLOCKED` result
asking for the real full name. The model must ask the user. A later call with
`employee_name="Alice Johnson"` passes, inserts `T-123456`, records the
operation, and returns the ID. If the same call is proposed again in the same
turn, the ledger replays the result instead of inserting a second row.

### 8. Trade-offs

Deterministic policy checks make the agent safer but less flexible; a legitimate
edge case may require a code change. Letting the model decide would be more
natural but unacceptable for account mutations. The tool contract and public
projection add code, but they make results auditable and prevent raw data leaks.

### 9. Interview questions

1. **Why is `check_vpn_user` a write tool?**
   It can reactivate an inactive account, so it has a side effect and needs
   consent and approval semantics.
2. **How are duplicate side effects prevented?**
   An in-state `completed_operations` map plus a durable operation ledger keyed
   by session, turn, tool, and argument hash.
3. **What happens when a tool fails?**
   The failure is recorded, surfaced to the judge as a failed criterion, and the
   turn can correct or escalate. It is not hidden as success.

---

## 10. Human-in-the-loop approval

### 1. What is it?

Human-in-the-loop (HITL) pauses a workflow before a sensitive action and waits
for an explicit human decision. In NEXUS, the graph uses a LangGraph
`interrupt()` and resumes with `Command(resume=...)`.

### 2. Why do we need it?

Some actions are too consequential to delegate fully: provisioning an account,
updating a ticket, or creating a ticket in a stricter policy. A human approval
step adds accountability and a chance to catch a bad proposal.

### 3. How does it work?

Graph-level HITL is enabled only when all three are true:

- `hitl_enabled=True`;
- a durable checkpointer exists;
- an `ApprovalManager` exists.

`build_agent` raises if the latter two are missing. The `approval_node`:

1. Reads the last AI message's `tool_calls`.
2. Selects calls whose tool is in `hitl_tools` or
   `DEFAULT_HITL_TOOLS={provision_vpn_user, update_ticket}`.
3. Skips calls already decided or already completed.
4. Creates an `ApprovalRequest` with idempotency key
   `graph:{thread_id}:{turn_id}:{call_id}`.
5. Calls `interrupt({type: "approval_required", ...})`.
6. On resume, maps decisions by `call_id` or `approval_id`.
7. Verifies an approve decision against the exact tool and arguments.
8. Records `approval_decisions` and returns to the graph.

The web adapter emits an `approval_required` SSE event and exposes
`POST /api/chat/resume`. The platform also exposes
`GET /api/platform/approvals` and `POST /api/platform/approvals/{id}`; the
decision endpoint requires the `admin` ACL tag. Approval records are durable in
`platform_approvals`.

### 4. How does NEXUS use it?

Defaults protect `provision_vpn_user` and `update_ticket`. Setting
`NEXUS_HITL_TOOLS=create_support_ticket` adds ticket creation to the approval
set. A rejected call is not executed. A malformed resume payload does not
execute the tool. A mismatched approval (different tool or arguments) is
rejected.

### 5. Code references

- `support_agent/graph.py` (`approval_node`, `DEFAULT_HITL_TOOLS`,
  `hitl_enabled`, `hitl_tools`, `approval_decisions`)
- `support_agent/platform/approvals.py` (`ApprovalManager.request`, `approve`,
  `reject`, `verify`)
- `support_agent/web.py` (`chat_resume`, `approval_required`, platform approval
  routes)
- `support_agent/platform/tool_registry.py` (platform approval gate)

### 6. Execution flow

```mermaid
sequenceDiagram
    autonumber
    participant G as Graph
    participant A as ApprovalManager
    participant U as Admin UI / API
    participant S as Session store
    G->>G: executor proposes sensitive tool
    G->>A: request(tool, args, idempotency_key)
    A-->>G: pending approval id
    G-->>U: interrupt / approval_required event
    U->>A: approve or reject (admin ACL)
    U->>G: POST /api/chat/resume with decisions
    G->>A: verify exact tool + args
    alt approved
        G->>G: tools node executes
    else rejected or invalid
        G->>G: no execution, record reason
    end
    G->>S: persist approval_decisions and state
```

### 7. Example

A user agrees to account provisioning. The executor proposes
`provision_vpn_user("Alice Johnson")`. The graph pauses. An administrator
approves the exact call. The resume payload contains
`{"call_id": "...", "decision": "approve"}`. The graph verifies the approval,
executes the tool, and continues. If the pending call no longer matches the
stored approval record, `ApprovalManager.verify` raises a conflict and the tool
does not run.

### 8. Trade-offs

HITL improves safety but adds latency and operational load. Too many approvals
cause alert fatigue; too few leave risky actions unsupervised. The default set
is deliberately small. HITL requires durable state; an ephemeral process cannot
pause indefinitely. Multi-worker deployments need a shared approval store and a
coordinated resume path.

### 9. Interview questions

1. **Why does HITL require a checkpointer?**
   The graph must pause without losing state and resume later, possibly after a
   restart.
2. **Why bind approval to arguments?**
   Approving a tool name alone would let a caller change the target account or
   amount after approval.
3. **What is the difference between graph HITL and platform tool approval?**
   Graph HITL pauses the chat workflow before a tool call. The platform
   `ToolRegistry` gate protects platform API tool calls. Both use the same
   `ApprovalManager` but have different call paths.

---

## 11. Durable checkpoints and resume

### 1. What is it?

A checkpoint is a persisted snapshot of graph state at a super-step. A
checkpointer stores checkpoints and pending writes keyed by `thread_id` so a
graph can resume after a pause or process restart.

### 2. Why do we need it?

Without persistence, an approval pause, a crash, or a redeploy loses the
conversation and the pending action. Without pending writes, a resumed graph may
re-execute a node or lose a tool result.

### 3. How does it work?

`support_agent/platform/checkpoint.py` implements:

- `SQLiteCheckpointSaver` — WAL mode, `langgraph_checkpoints` and
  `langgraph_checkpoint_writes` tables, typed serialization with a `LG1:`
  header, parent links, list, put, put_writes, delete, copy, prune.
- `PostgresCheckpointSaver` — the same interface over PostgreSQL.
- `create_checkpointer(backend=...)` — explicit backend or environment:
  `NEXUS_CHECKPOINT_BACKEND`, `NEXUS_CHECKPOINT_DSN`, `DATABASE_URL`.
- `default_sqlite_checkpoint_path()` — `support_checkpoints.db` by default.
- `checkpoint_status(checkpointer)` — backend, durability flag, and path/schema for readiness.

The web runtime sets `thread_id=session.id` and `session_id=session.id` in the
graph config. `NEXUS_DURABLE_EXECUTION` defaults to on in `web_app.py`; the CLI
stays stateless.

### 4. How does NEXUS use it?

On the first turn, the graph writes checkpoints as it advances. When HITL
interrupts, the pending writes and interrupt state are durable. The resume
endpoint loads the same thread and invokes `Command(resume=...)`. If the process
restarts, the SQLite/PostgreSQL checkpoint remains. The session store separately
persists the visible history and the `carry_state` subset.

### 5. Code references

- `support_agent/platform/checkpoint.py` (`SQLiteCheckpointSaver`,
  `PostgresCheckpointSaver`, `create_checkpointer`, `checkpoint_status`,
  `checkpoint_backend_from_env`)
- `support_agent/platform/sessions.py` (`DurableSessionStore`)
- `support_agent/web.py` (`_stream_turn`, `chat_resume`)
- `web_app.py` (`_durable`, `_checkpointer`, `production_agent`)

### 6. Execution flow

```mermaid
flowchart TD
    A["Turn starts"] --> B["Graph executes super-step"]
    B --> C["Checkpoint saver writes state + pending writes"]
    C --> D{"Interrupt?"}
    D -->|no| E["Continue / finalize"]
    D -->|yes| F["Persist interrupt + approval requests"]
    F --> G["Process restarts or waits"]
    G --> H["POST /api/chat/resume"]
    H --> I["Load thread_id checkpoint"]
    I --> J["Command(resume=decisions)"]
    J --> K["Continue graph"]
```

### 7. Example

A provisioning turn pauses for approval. The API process is restarted during
the wait. The SQLite checkpoint still contains the planner/executor messages,
the pending tool call, and the interrupt. The administrator approves, and
`POST /api/chat/resume` loads the thread and continues without replaying the
planner or duplicating the approval request.

### 8. Trade-offs

Durable checkpoints add write overhead and storage growth. SQLite is simple and
sufficient for a single process; PostgreSQL is needed for multiple workers.
Checkpoint serialization must handle LangChain message types and custom state.
Pruning is available but not automatic in every deployment. A checkpoint is not
an audit log; NEXUS keeps approvals and audit events separately.

### 9. Interview questions

1. **Why store pending writes separately from checkpoints?**
   Pending writes record node outputs that have not yet been committed to the
   next checkpoint; they are needed to resume correctly.
2. **What happens if two workers resume the same thread?**
   There is no distributed thread lock in this codebase. A production
   deployment should route a thread to one worker or add an external lock.
3. **Why keep both a session store and a checkpointer?**
   The checkpointer stores full graph state for resume; the session store keeps
   the public history, access fingerprint, and turn-level carry-over for the UI.

---

## 12. Multi-agent architecture

### 1. What is it?

A multi-agent system decomposes work across specialist agents coordinated by a
supervisor or router. Each specialist has a narrower capability and context.

### 2. Why do we need it?

A single prompt carrying knowledge, account, ticket, and triage instructions
becomes long and conflicting. Specialists can have focused prompts, tools, and
evidence. A supervisor can route a complex request and bound delegation.

### 3. How does it work?

`support_agent/platform/multiagent.py` defines:

- `AgentSpec` and `Agent` — specialist metadata and handler.
- `SpecialistRouter` — keyword/capability routing across `knowledge`, `account`,
  `ticket`, and `triage`, with a knowledge/triage fallback.
- `MultiAgentOrchestrator` — routes to one specialist, optionally consults named
  specialists, caps delegation (`max_delegations=2`), captures failures, and
  records audit events.

`support_agent/platform/supervisor.py` exposes this as the
`consult_specialist` StructuredTool. It requires a trusted `RunnableConfig`
access context and returns a content string plus an artifact with the routed
agent, delegated agents, failures, approvals, steps, used tools, citations, and
authorization fingerprint.

`build_platform_services` registers the tool in the platform `ToolRegistry`.
`web_app.py` adds it as an extra tool to the production chat graph. The CLI tool
set is unchanged.

### 4. How does NEXUS use it?

The supervisor is available to the chat graph for requests spanning multiple
specialties. A specialist failure does not abort the consultation; the result
includes what failed. Any side effect remains behind the normal tool registry
permission/approval gate. The supervisor does not bypass retrieval ACLs or
approval.

### 5. Code references

- `support_agent/platform/multiagent.py` (`AgentSpec`, `Agent`,
  `SpecialistRouter`, `MultiAgentOrchestrator`, `AgentContext`, `AgentRun`)
- `support_agent/platform/supervisor.py` (`build_supervisor_tool`,
  `ConsultSpecialistInput`, `TOOL_NAME`)
- `support_agent/platform/services.py` (`_register_supervisor_tool`)
- `web_app.py` (`_supervisor_tool`, `_extra_tools`)
- `tech_support_agent.py` (`build_web_agent` extra tools)

### 6. Execution flow

```mermaid
flowchart TD
    A["Chat graph executor"] --> B["consult_specialist tool"]
    B --> C["MultiAgentOrchestrator.consult"]
    C --> D["SpecialistRouter.route"]
    D --> E["Primary specialist"]
    C --> F["Named specialists (bounded)"]
    E --> G["Evidence + citations"]
    F --> G
    G --> H["Artifact: consulted, failures, approvals"]
    H --> A
```

### 7. Example

A request combines “my VPN is down”, “check my account”, and “update my
ticket”. The router selects `account`. The model also asks for `ticket`. The
orchestrator runs the account specialist first, then the ticket specialist
within the delegation cap. If the ticket specialist needs a write, the tool
registry returns an approval-required result. The artifact reports the pending
approval, and no side effect runs.

### 8. Trade-offs

Specialists improve focus but multiply prompts, latency, and failure modes.
Routing can be wrong; the fallback keeps a consultation useful. Delegation is
bounded to prevent fan-out cost. The supervisor is an additive platform
capability, not a replacement for the deterministic planner/executor/evaluator
loop.

### 9. Interview questions

1. **Why is the supervisor a tool rather than a separate graph?**
   It reuses the existing chat graph, tool contract, auth context, and approval
   gate without introducing a second orchestration runtime.
2. **How is delegation bounded?**
   `max_delegations` defaults to 2; requested specialists beyond the cap are not
   consulted.
3. **What does the supervisor do when a specialist fails?**
   It captures the failure, continues with the remaining specialists, and
   returns a partial answer plus explicit failure metadata.

---

## 13. Model failure handling and graceful degradation

### 1. What is it?

Graceful degradation is the set of behaviours that keep the product usable when
a model call fails, times out, returns malformed output, or is misconfigured.

### 2. Why do we need it?

Providers have outages, rate limits, and key rotation. A chat product that
returns a stack trace or a false “verified” answer is worse than one that says
“I could not verify this.”

### 3. How does it work?

- The chat client is constructed with `timeout=60` and `max_retries=2`.
- The planner, judge, and executor fall back to raw model calls if
  `with_structured_output` or `bind_tools` is unsupported.
- `_structured_invoke` accepts model, dict, or JSON text.
- A judge exception produces a heuristic evaluation and
  `verification_status="unavailable"`.
- `route_after_evaluation` finalizes an unavailable judge instead of retrying.
- `finalize_node` selects the best response or a safe failure message.
- The web adapter catches graph exceptions, emits an SSE `error`, and persists a
  failed assistant record.
- The platform `LLMExecutor` retries across up to three model candidates and
  records budget/routing failures.
- The deterministic provider keeps offline tests independent of the network.

### 4. How does NEXUS use it?

The UI distinguishes `verified`, `unverified`, and `failed`. A judge outage
shows “Unverified” and an escalation note. A tool failure shows a failed tool
card, not a fake success. A missing API key does not crash the app; it fails the
turn safely. The demo self-correction path can still run without a live key
because the unsupported claim is detected locally.

### 5. Code references

- `tech_support_agent.py` (`_llm_kwargs`, `timeout`, `max_retries`)
- `support_agent/graph.py` (`_structured_invoke`, `evaluator_node` exception
  path, `finalize_node`)
- `support_agent/web.py` (`_stream_turn` exception handling)
- `support_agent/platform/llm_perf.py` (`LLMExecutor.complete` fallback)
- `support_agent/platform/providers.py` (`ProviderUnavailable`,
  `LiveProviderBlocked`)

### 6. Execution flow

```mermaid
flowchart TD
    A["Model call"] --> B{"Success?"}
    B -->|yes| C["Parse / validate"]
    B -->|no| D{"Retries left?"}
    D -->|yes| A
    D -->|no| E{"Judge?"}
    E -->|yes| F["Heuristic + unverified"]
    E -->|no| G["Safe failure / next candidate"]
    C --> H{"Schema valid?"}
    H -->|yes| I["Continue"]
    H -->|no| F
```

### 7. Example

The Gemini key is invalid. The planner cannot produce `ExecutionPlan`, so
`planner_node` logs the failure, sets `plan_status="fallback"`, and uses a
single generic task that still requires tools. The executor may also fail; if
no usable draft exists, the turn ends as a failed assistant record with a safe
message. The judge path is different: if the executor produced a draft but the
judge failed, the evaluator uses a heuristic and marks the answer unverified.
The user sees an honest degradation rather than a crash.

### 8. Trade-offs

Graceful degradation keeps the UI alive but can hide operational problems from
end users. Metrics, structured logs, and `request_id`/`turn_id` carry the signal.
Heuristic evaluation is not a substitute for the judge; it is a safety net.
Retries improve resilience but can amplify load during an outage.

### 9. Interview questions

1. **Why is a judge outage not treated as a pass?**
   The answer was not verified. Marking it verified would be a false assurance.
2. **Where do request and turn IDs come from?**
   `new_request_id()` and `new_turn_id()` in `observability.py`; they correlate
   logs, SSE events, and evaluation rows.
3. **What does the UI show for a failed turn?**
   A failed verification badge, an error banner, and a retry action; raw
   exception text is not exposed.

---

## Chapter summary

The NEXUS agent is a bounded, evidence-driven loop:

- a small, fast Gemini model proposes plans, tool calls, and drafts;
- Pydantic schemas make plans and judgements machine-readable;
- deterministic Python checks enforce consent, identity, duplication, and
  ticket truthfulness;
- a judge scores the draft, and a bounded correction loop retries;
- LangGraph state carries durable evidence and consent across turns;
- HITL pauses sensitive tools and requires an argument-bound approval;
- checkpoints and a durable ledger survive restarts;
- platform providers, routing, budgets, and caching are a separate,
  provider-neutral layer;
- multi-agent consultation is an additive supervisor tool, not a replacement
  for the core loop.

**Next:** [03 — RAG and Retrieval](03-rag-and-retrieval.md) for the knowledge
layer, or [04 — Security and Persistence](04-security-persistence.md) for the
trust boundary and storage schemas.
