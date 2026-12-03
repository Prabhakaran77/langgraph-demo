# Project Overview

## What this application does

This repository implements an **autonomous IT support agent for Acme Corp VPN issues**. It is a command-line conversational agent built with LangGraph, LangChain, Google Gemini, a FAISS-backed retrieval-augmented generation (RAG) index, and SQLite.

The agent can:

- answer VPN setup, configuration, and troubleshooting questions from an internal VPN user guide;
- create support tickets for issues that cannot be resolved from the knowledge base;
- check and reactivate an employee's VPN account after consent;
- provision a VPN account for an employee who is not in the VPN system after consent;
- update ticket status and append notes;
- critique its own draft answer with a second LLM call acting as a judge;
- correct or replan a failed answer for a bounded number of attempts;
- escalate rather than silently present an unverified answer when the judge is unavailable;
- record evaluation history and tool events in SQLite for a human-reviewed improvement process;
- optionally emit LangSmith traces.

The application is a demo/reference implementation. The SQLite database is a local demo store, not a production identity or ticketing system.

## Problem it solves

A single-prompt chatbot tends to answer immediately and cannot reliably enforce multi-step support procedures such as "search the guide first", "collect the employee's real name", "ask before checking VPN status", or "do not update a ticket in the same turn as a status check".

This project addresses that by separating the work into explicit roles:

1. **Planner** – decide what must be done for the latest user message.
2. **Executor** – carry out the plan and choose tools dynamically.
3. **Tools** – enforce deterministic business and consent rules, then mutate SQLite only when allowed.
4. **Evaluator (LLM-as-a-Judge)** – independently score the draft against evidence and policy.
5. **Correction** – feed the judge's issues back to the executor or planner.
6. **Finalize** – return the accepted answer, the best attempt with an escalation note, or an explicit unverified escalation.

The deterministic tool guards are the primary safety mechanism. Prompts and the judge reinforce them but do not replace them.

## Main objectives

- Preserve the original VPN demo tools and business rules.
- Add structured planning and dynamic multi-round tool execution.
- Add an LLM-as-a-Judge with structured output and a configurable pass threshold.
- Enforce consent, ticket prerequisites, turn ordering, and side-effect idempotency in code.
- Fail safely: an unavailable or malformed judge decision must never become a pass.
- Keep the deterministic test suite offline by injecting scripted LLMs.
- Persist analytics and regression history without making analytics a runtime dependency.
- Support optional observability (application logs and LangSmith).
- Keep secrets and generated artifacts out of the repository.

## Key capabilities

| Capability | Implementation |
| --- | --- |
| Multi-turn CLI conversation | `tech_support_agent.py::main`, LangGraph state carried by `carry_state()` |
| Structured plan | `support_agent/graph.py::build_agent.planner_node`, `ExecutionPlan`, `PlanTask` |
| Dynamic tool calling | `executor_llm.bind_tools(...)`, `tools_node` |
| Multi-round tool loop | `executor -> tools -> executor`, up to 6 executor iterations |
| RAG over VPN guide | `build_knowledge_base.py`, `faiss_index/`, `search_vpn_knowledge_base` |
| SQLite ticket and VPN user operations | `support_agent/tools.py`, `support_agent/db.py` |
| LLM judge with six dimensions | `EvaluationResult`, `JUDGE_SYSTEM_PROMPT`, `evaluator_node` |
| Bounded correction and replanning | `correction_node`, `route_after_evaluation`, `route_after_correction` |
| Consent enforcement | `_guard_tool_call`, `pending_consent_action`, `pending_consent_turn` |
| Side-effect deduplication | `_operation_key`, `completed_operations` ledger |
| Unverified escalation on judge outage | `_heuristic_evaluation`, `route_after_evaluation`, `finalize_node` |
| Improvement analytics | `support_agent/improvement.py` |
| Regression harness | `support_agent/regression.py`, `eval_dataset.json` |
| Optional LangSmith tracing | `support_agent/tracing.py` |
| Deterministic tests | `tests/conftest.py` scripted LLMs plus SQLite temp fixtures |

## Technology stack

| Layer | Technology | Version / source |
| --- | --- | --- |
| Language | Python | `requires-python = ">=3.10"` in `pyproject.toml`; validated on 3.12 |
| Orchestration | LangGraph | `langgraph==1.2.9` |
| LLM/chain framework | LangChain | `langchain==1.3.14` (plus provider packages) |
| Chat model | Google Gemini via `langchain-google-genai` | `langchain-google-genai==4.4.2` |
| Embeddings | Gemini embeddings through the OpenAI-compatible endpoint | `langchain-openai==1.4.1` |
| Vector store | FAISS | `faiss-cpu==1.14.3`, `langchain-community==0.4.2` |
| PDF ingestion | PyPDF | `pypdf==5.9.0` |
| Text splitting | LangChain text splitters | `langchain-text-splitters==1.1.2` |
| Persistence | SQLite (Python standard library) | `support_agent/db.py`, `support_agent/improvement.py` |
| Structured schemas | Pydantic | transitive dependency used directly in `graph.py`, `regression.py` |
| Observability | LangSmith | `langsmith==0.14.11`; optional |
| Environment | python-dotenv | `python-dotenv==1.2.2` |
| Tests | pytest | `pytest>=8.0` |
| Lint | Ruff | `ruff>=0.6` |

## High-level architecture

```mermaid
flowchart TB
    User["Employee (CLI)"] --> CLI["tech_support_agent.py / main.py"]
    CLI -->|HumanMessage + carried state| Compiled["Compiled LangGraph StateGraph"]

    subgraph AgentGraph["support_agent/graph.py : build_agent()"]
        Planner["Planner node"]
        Executor["Executor node"]
        Tools["Tools node"]
        Evaluator["Evaluator node (LLM judge)"]
        Correction["Correction node"]
        Finalize["Finalize node"]
        Planner --> Executor
        Executor -->|tool calls| Tools
        Tools --> Executor
        Executor -->|no tool calls| Evaluator
        Evaluator -->|pass or limit| Finalize
        Evaluator -->|fail and attempts remain| Correction
        Correction -->|executor fix| Executor
        Correction -->|replan| Planner
    end

    Compiled --> Planner
    Executor --> LLM["Gemini chat model"]
    Planner --> LLM
    Evaluator --> LLM
    Tools --> KB["search_vpn_knowledge_base"]
    KB --> FAISS["FAISS index (faiss_index/)"]
    FAISS --> Embed["Gemini embeddings"]
    Tools --> DB["SQLite: tickets, vpn_user_access"]
    Evaluator --> Analytics["SQLite analytics tables"]
    Tools --> Analytics
    Compiled -. optional metadata .-> LangSmith["LangSmith tracing"]
    CLI -->|final_response + carry_state| User
```

## Major components and responsibilities

| Component | Responsibility |
| --- | --- |
| `tech_support_agent.py` | Loads `.env`, configures Gemini and embeddings, loads FAISS, builds tools, compiles the graph, runs the CLI, exposes compatibility exports. |
| `main.py` | Thin entry point that delegates to `tech_support_agent.main`. |
| `support_agent/graph.py` | Defines the state graph, nodes, conditional routing, business-rule guards, consent transitions, idempotency ledger, judge fallback, and finalization. |
| `support_agent/state.py` | Defines `AgentState`, reducers, persistent turn keys, and `carry_state()`. |
| `support_agent/tools.py` | Defines the four side-effect tools plus the knowledge-base retriever tool factory. |
| `support_agent/prompts.py` | Versioned business rules and planner/executor/judge prompts. |
| `support_agent/db.py` | SQLite path resolution, connections, transactions, base schema. |
| `support_agent/improvement.py` | Analytics schema, evaluation/tool-event recording, improvement reports, prompt versioning, regression result storage. |
| `support_agent/regression.py` | Fixed-dataset regression loader/runner/evaluator, plus CLI. |
| `support_agent/tracing.py` | Optional LangSmith configuration, run config, and active-run metadata annotations. |
| `build_knowledge_base.py` | Builds `faiss_index/` from `vpn_user_guide.pdf`. |
| `init_db.py` | Creates/upgrades SQLite schema and seeds demo users. |
| `eval_dataset.json` | Three fixed regression scenarios. |
| `tests/` | Deterministic unit/graph tests plus opt-in live Gemini/FAISS tests. |

## Overall request-to-response lifecycle

1. The process starts, loads `.env`, and configures optional LangSmith tracing.
2. `tech_support_agent.py` constructs the Gemini chat model, Gemini-backed embeddings, loads the committed FAISS index, creates a retriever with `k=4`, and wraps it as `search_vpn_knowledge_base`.
3. The four SQLite tools and the retrieval tool are passed to `build_agent()`, which compiles a LangGraph `StateGraph`.
4. The CLI appends a `HumanMessage` to the carried conversation state and invokes the graph with `run_config()`.
5. **Planner** computes the human turn number, resets ephemeral per-turn fields, and asks Gemini for an `ExecutionPlan`.
6. **Executor** receives the plan, conversation, consent state, active tickets, and completed operations. It either emits tool calls or a final draft.
7. **Tools** enforces deterministic policy, invokes the requested tools, records results/failures, updates consent and active tickets, and deduplicates side effects.
8. The executor repeats until it produces a text answer or exhausts the tool-iteration limit.
9. **Evaluator** sends the draft plus evidence to Gemini with `EvaluationResult` structured output.
10. **Correction** runs when evaluation fails and attempts remain. It removes the rejected draft and routes to the planner (planning/tool-selection problem) or executor (content/wording problem).
11. **Finalize** returns the verified answer (`completed`), the best attempt plus escalation note (`escalated`), or an explicit unverified escalation (`unverified`).
12. The CLI prints `final_response` and carries only persistent turn keys to the next input.

## Current capabilities

Implemented and exercised by tests:

- structured planning with safe fallback;
- dynamic tool selection and multi-round execution;
- RAG retrieval through FAISS;
- all four SQLite side-effect tools;
- deterministic business-rule and consent guards;
- duplicate side-effect suppression within a process/turn;
- judge-based evaluation with threshold enforcement;
- executor and planner correction;
- retry exhaustion with best-response selection;
- explicit unverified handling when the judge fails;
- optional tracing;
- SQLite analytics and a regression harness;
- 39 deterministic tests passing with 2 opt-in live tests skipped by default.

## Current limitations

- **No durable conversation state.** There is no LangGraph checkpointer. Conversation history, consent, and the completed-operation ledger survive only inside one process when the caller explicitly carries state (the CLI and regression harness do).
- **No cross-process side-effect deduplication.** The in-memory ledger is the dedupe authority; SQLite stores effects but cannot prevent a repeat after a restart.
- **Consent and active tickets reset on restart.**
- **Executor plan adherence is prompt-guided, not machine-enforced.** Missing or extra tool calls are caught by the judge and deterministic guards rather than a per-step validator.
- **The judge is itself an LLM and can be wrong.** Deterministic guards and conservative failure handling reduce but do not eliminate this.
- **The regression dataset is small** (three cases).
- **The demo database is not a production system.** `support_demo.db` contains seeded demo users.
- **Gemini model availability and latency vary.** The default is `gemini-3.1-flash-lite`; another account may need `GEMINI_MODEL`.
- **Live LangSmith tracing was not validated** because no LangSmith key was available during implementation. The no-op/local behavior is tested.
- **Known source-code gap in the empty-draft/executor-error guard.** The evaluator appends issues and temporarily sets `passed=False` for an empty draft or executor error, but the later pass recomputation only checks the judge's `passed` flag, `verification_status`, and threshold. A judge that returns `passed=true` with a high score could therefore override the guard. See `docs/PROMPTS_AND_EVALUATION.md` and `docs/BUSINESS_LOGIC.md`.
- **`langchain-community` is sunsetting**, so the FAISS import emits a `DeprecationWarning`.

## Where to go next

- Repository and module map: `docs/CODEBASE_STRUCTURE.md`
- Technical architecture: `docs/ARCHITECTURE.md`
- Step-by-step lifecycle: `docs/EXECUTION_FLOW.md`
- Rules and consent: `docs/BUSINESS_LOGIC.md`
- State and persistence: `docs/STATE_AND_DATA_FLOW.md`
- Components: `docs/COMPONENTS_AND_INTEGRATIONS.md`
- Prompts and judge: `docs/PROMPTS_AND_EVALUATION.md`
- Tests: `docs/TESTING_AND_REGRESSION.md`
- Setup and operations: `docs/SETUP_AND_OPERATIONS.md`
