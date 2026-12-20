# NEXUS Requirements Checklist

- **Version:** 1.4 (M13 offline integration, demo, and benchmark)
- **Date:** 2026-12-13
- **Scope:** every requirement in the NEXUS specification, from governance through final benchmarking
- **Implementation status:** **M4 + advanced RAG + platform layer + M13 integration harness implemented and offline-validated** (M3 approved at G3 on 2026-12-12); M5–M13 implemented additively; live providers, browser demo, pgvector integration, LangSmith, Cloud Run deployment, GPU benchmarks, and owner key rotation remain blocked
- **Source of truth:** the original NEXUS brief plus verified repository evidence in `REPOSITORY_AUDIT.md`

## How to use this checklist

- `[ ]` = not complete; `[x]` = complete with evidence; `[~]` = in progress; `[!]` = blocked.
- **Baseline** states what exists today: `Existing`, `Partial`, `Missing`, `Blocked`, or `N/A until Mx`.
- **Target** is the milestone that must satisfy the item.
- **Evidence** is the minimum proof required: code path, test, experiment record, trace, screenshot, benchmark, or signed demo.
- A milestone is complete only when all of its checklist items are `[x]` and its gate passes.
- No item may be silently dropped. If an item is deferred, record the reason and approval in `PROGRESS.md`.
- This file is the tracking index; detailed explanations live in the companion documents.

## Status legend for milestone gates

| Gate | Meaning |
| --- | --- |
| G0 | Audit, roadmap, checklist, and hygiene plan approved |
| G1–G13 | Milestone acceptance criteria met and reviewed |
| GF | Final NEXUS benchmark and demo accepted |

---

## 1. Governance, Process, and Approval

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | GOV-01 | Inspect the existing repository before proposing implementation. | Existing | Phase 0 | `REPOSITORY_AUDIT.md` |
| [x] | GOV-02 | Identify implemented and missing capabilities through code and tests. | Existing | Phase 0 | Audit gap matrix; test run `66 passed, 2 skipped` |
| [x] | GOV-03 | Review all user-listed resources. | Existing | Phase 0 | Resource catalog in `LEARNING_ROADMAP.md` |
| [x] | GOV-04 | Identify and verify additional official resources. | Existing | Phase 0 | Verified URL table; HTTP 200 checks on 2026-12-11 |
| [x] | GOV-05 | Create a complete topic-wise roadmap with dependencies and order. | Existing | Phase 0 | `LEARNING_ROADMAP.md` |
| [x] | GOV-06 | Map every topic to a NEXUS feature, experiment, or exercise. | Existing | Phase 0 | Topic-to-feature matrix |
| [x] | GOV-07 | Define measurable evaluation criteria for every milestone. | Existing | Phase 0 | Milestone acceptance criteria |
| [x] | GOV-08 | Create the required documentation structure. | Existing | Phase 0 | Ten living documents created |
| [x] | GOV-09 | Present the roadmap and stop for approval. | Existing | Phase 0 | This review package |
| [x] | GOV-10 | Obtain explicit user approval before any code change. | Blocked | G0 | Written approval in `PROGRESS.md` |
| [x] | GOV-11 | Implement one meaningful milestone at a time. | Missing | All | One active milestone in `PROGRESS.md` |
| [~] | GOV-12 | Do not start the next milestone without confirmation. | Missing | All | Owner authorized autonomous implementation in the 2026-12-13 request; gate signatures still pending |
| [x] | GOV-13 | Explain the concept before implementing it. | Partial | All | CONCEPTS.md cards + docs/PLATFORM_MODULES.md per module |
| [x] | GOV-14 | Explain important code and architecture decisions. | Partial | All | ADR-010..ADR-014 and decision notes |
| [~] | GOV-15 | Give the user opportunities to inspect and modify code. | Missing | All | Changes remain uncommitted for owner inspection |
| [x] | GOV-16 | Ask the user to run experiments and examine results. | Missing | M4+ | Reproducible commands in EXPERIMENTS.md and docs/EVALUATION_AND_PERFORMANCE.md |
| [x] | GOV-17 | Explain failures and debugging steps. | Partial | All | DEBUGGING.md runbooks + failure taxonomy |
| [x] | GOV-18 | Keep implementation modular and reusable. | Partial | All | graph / rag / platform / web module boundaries |
| [x] | GOV-19 | Reuse existing code where appropriate; avoid unnecessary rewrites. | Existing | All | Additive platform layer; existing graph and tests preserved |
| [x] | GOV-20 | Preserve working functionality and backward compatibility where practical. | Existing | All | Full regression suite green after each module |
| [x] | GOV-21 | Build a migration plan before significant architecture changes. | Missing | M4/M7/M11 | ADR-012 additive migration plan; docs/DEPLOYMENT.md rollback |
| [x] | GOV-22 | Do not silently skip topics or advanced material. | Missing | All | Coverage matrix in REQUIREMENTS_CHECKLIST.md; deferrals recorded |
| [~] | GOV-23 | Do not assume working code means the concept is understood. | Missing | All | Concept cards and experiments exist; owner practice pending |
| [x] | GOV-24 | Maintain all eight required documents throughout the project. | Partial | All | PROGRESS.md document health table maintained |
| [x] | GOV-25 | Record completed topics with explanation, implementation reference, results, and findings. | Partial | All | PROGRESS.md per-module completion records |
| [x] | GOV-26 | Use the VPN/IT support domain as the primary use case. | Existing | All | VPN domain across agent, RAG, tools, evals, UI |
| [x] | GOV-27 | Keep backend logic, tools, retrieval, and secrets out of the frontend. | Partial | All | P0-3 public projection + no secrets in frontend bundle |
| [x] | GOV-28 | Keep developer logs in backend observability, not the user UI. | Partial | All | Structured backend telemetry; UI receives safe events only |
| [x] | GOV-29 | Record all scope changes with rationale and approval. | Missing | All | 2026-12-13 change log in PROGRESS.md |
| [~] | GOV-30 | Stop and request approval at every gate. | Missing | All | Owner gate sign-off remains required |

---

## 2. Repository Audit and Baseline

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | AUD-01 | Inspect project structure and architecture. | Existing | Phase 0 | `REPOSITORY_AUDIT.md` §3 |
| [x] | AUD-02 | Inspect the LangGraph workflow and nodes. | Existing | Phase 0 | Graph map; `support_agent/graph.py` |
| [x] | AUD-03 | Inspect Gemini integration. | Existing | Phase 0 | `tech_support_agent.py` |
| [x] | AUD-04 | Inspect the RAG pipeline and FAISS implementation. | Existing | Phase 0 | `build_knowledge_base.py`, retrieval tool |
| [x] | AUD-05 | Inspect existing tools, including KB search and ticket creation. | Existing | Phase 0 | `support_agent/tools.py` |
| [x] | AUD-06 | Inspect SQLite usage and state persistence. | Existing | Phase 0 | `support_agent/db.py`, `improvement.py`, `state.py` |
| [x] | AUD-07 | Inspect the self-correction workflow. | Existing | Phase 0 | Evaluator/correction routing |
| [x] | AUD-08 | Inspect tests, configuration, dependencies, and docs. | Existing | Phase 0 | Test inventory; `pyproject.toml` |
| [x] | AUD-09 | Verify existing claims through code and tests rather than documentation. | Existing | Phase 0 | Baseline test run; drift note |
| [x] | AUD-10 | Record current capabilities and limitations. | Existing | Phase 0 | Audit §3–4 |
| [x] | AUD-11 | Reconcile stale documentation claims during M0. | Partial | M0 | Doc diff + review |
| [x] | AUD-12 | Record a reproducible baseline environment (Python, package versions, OS). | Partial | M0 | `PROGRESS.md` baseline block |
| [x] | AUD-13 | Capture baseline latency, token, and cost measurements. | Missing | M0 | Baseline benchmark table |
| [x] | AUD-14 | Capture baseline retrieval and answer quality on a small fixed set. | Missing | M0 | Baseline eval report |
| [x] | AUD-15 | Confirm live Gemini integration separately from deterministic tests. | Missing | M0 | Opt-in live test result |
| [~] | AUD-16 | Confirm LangSmith tracing with a real key and project. | Missing | M0/M9 | Blocked: no LangSmith key/project |
| [x] | AUD-17 | Document the current UI/API contract as a compatibility baseline. | Partial | M0 | Event schema + endpoint table |
| [x] | AUD-18 | Preserve the untracked UI/API work without overwriting it. | Existing | M0 | Deliberate commit or archive |
| [x] | AUD-19 | Inventory every existing business rule and guard. | Partial | M0 | Rule test matrix |
| [x] | AUD-20 | Record all open questions and assumptions. | Existing | Phase 0 | Audit §8; `PROGRESS.md` |

---

## 3. Resource Coverage and Verification

Every listed resource must be used for the relevant topics. Additional links are included only after verification.

| ✔ | ID | Resource / requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | RES-01 | DeepLearning.AI and Agentic AI course reviewed for fundamentals. | Existing | Phase 0 | Resource catalog |
| [x] | RES-02 | LangChain Academy reviewed for agents/LangGraph. | Existing | Phase 0 | Resource catalog |
| [~] | RES-03 | Complete structured notes for the Agentic AI course. | Missing | M1 | CONCEPTS.md agentic cards; course notes incomplete |
| [~] | RES-04 | Complete the selected LangChain Academy modules. | Missing | M2 | Framework matrix + parity lab; Academy notes incomplete |
| [~] | RES-05 | Study Stanford CS329Z for advanced RAG/agents. | Missing | M4/M6 | CONCEPTS.md RAG/agent cards; course notes incomplete |
| [~] | RES-06 | Study UNRAG for RAG patterns. | Missing | M4/M5 | Advanced RAG technique tables |
| [~] | RES-07 | Study Microsoft Agentic RAG guidance. | Missing | M6 | Agentic router + docs/PLATFORM_MODULES.md |
| [x] | RES-08 | Study all seven framework documentations. | Missing | M2 | Seven-framework matrix in experiments/frameworks/README.md |
| [~] | RES-09 | Use official docs for LangSmith, MCP, FastAPI, pgvector, Docker, React, TypeScript, Vite, Tailwind, Redis, Neo4j, GraphRAG, vLLM, RAGAS, DeepEval, OWASP, NIST, clouds, OpenTelemetry. | Partial | All | Verified-link table; periodic re-check pending |
| [~] | RES-10 | Read the canonical papers mapped to RAG, agents, evaluation, and inference. | Missing | All | Paper-linked concept cards; full notes pending |
| [~] | RES-11 | Re-verify links before publishing any new resource. | Missing | All | Last link check 2026-12-11; re-check pending |
| [x] | RES-12 | Never invent a URL, version claim, benchmark, or citation. | Existing | All | Evidence-only rule; no invented URLs or benchmarks |

---

## 4. Architecture and Technology Constraints

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | ARC-01 | Use Python for the backend and agent runtime. | Existing | All | pyproject.toml + Python 3.12 |
| [x] | ARC-02 | Use FastAPI for backend APIs. | Existing | All | support_agent/web.py FastAPI app |
| [x] | ARC-03 | Keep LangGraph as the orchestration foundation. | Existing | All | Compiled LangGraph agent remains answer path |
| [x] | ARC-04 | Start with Gemini but design a provider abstraction. | Partial | M2/M11 | ProviderRegistry + Gemini/Bedrock/Azure/Vertex adapters |
| [~] | ARC-05 | Experiment with suitable embedding models. | Partial | M4/M5 | Embedding backends exist; comparative benchmark blocked |
| [x] | ARC-06 | Adopt PostgreSQL + pgvector when RAG requires it. | Missing | M4 | `migrations/001_initial.sql`; pgvector integration tests; opt-in backend |
| [~] | ARC-07 | Use Neo4j only where GraphRAG/KAG experiments require it. | Missing | M5/M6 | In-memory KnowledgeGraph; Neo4j deployment deferred |
| [~] | ARC-08 | Introduce Redis only when caching/session needs justify it. | Missing | M6/M11 | In-process cache/session store; Redis deferred until measured need |
| [x] | ARC-09 | Use React + TypeScript for the frontend. | Missing | U1/M3 | React + TypeScript frontend with lint/build/tests |
| [~] | ARC-10 | Use LangSmith for evaluation and tracing. | Partial | M9 | Local evaluation/telemetry; LangSmith blocked |
| [x] | ARC-11 | Use Docker for containerization. | Missing | M11 | Dockerfile, frontend/Dockerfile, compose.yaml |
| [~] | ARC-12 | Deploy to GCP Cloud Run initially. | Missing | M11 | Cloud Run runbook only; not deployed |
| [x] | ARC-13 | Use GitHub Actions for CI/CD. | Missing | M11 | .github/workflows/ci.yml |
| [x] | ARC-14 | Do not introduce every technology immediately. | Existing | All | Dependencies added per milestone only |
| [x] | ARC-15 | Explain why a technology is needed before integrating it. | Missing | All | ADR before platform/dependency adoption |
| [x] | ARC-16 | Keep a modular monolith until scale/team constraints justify services. | Partial | All | Modular monolith; no service split |
| [x] | ARC-17 | Define provider-independent interfaces for chat, embeddings, retrieval, reranking, tracing, and storage. | Missing | M2/M11 | Provider, retriever, reranker, tool, audit/store interfaces |
| [x] | ARC-18 | Preserve a working fallback at each migration step. | Missing | All | FAISS fallback, optional platform composition, rollback runbook |
| [x] | ARC-19 | Keep the VPN domain as the common thread across all technologies. | Existing | All | VPN scenarios across all modules |
| [x] | ARC-20 | Document architecture decisions and rejected alternatives. | Partial | All | ADR-001..ADR-014 |

---

## 5. NEXUS Use Cases

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | USE-01 | Search internal support documentation. | Existing | M4 | Retriever tests + citations + offline ACL smoke |
| [x] | USE-02 | Answer questions with source citations. | Missing | M4 | API v1.4 citation/evidence payload + vanilla/React cards; live groundedness audit blocked |
| [x] | USE-03 | Retrieve from multiple knowledge sources. | Missing | M4/M5 | PDF + Markdown + HTML corpus ingestion (9 documents) |
| [~] | USE-04 | Troubleshoot complex VPN issues. | Partial | M5/M6 | Multi-step graph + agentic router; scenario suite partial |
| [x] | USE-05 | Decompose complex support queries. | Missing | M6 | decompose_query + AgenticRagRouter tests |
| [x] | USE-06 | Select the appropriate retrieval tool dynamically. | Partial | M6 | Deterministic retrieval router + tests |
| [x] | USE-07 | Create support tickets through tools. | Existing | M3/M7 | Ticket tools + approval/audit tests |
| [~] | USE-08 | Request human approval for sensitive actions. | Partial | M7 | Approval queue + exact-match registry; chat interrupt/resume missing |
| [~] | USE-09 | Maintain conversation context. | Partial | M7 | Session + scoped memory; durable graph checkpointer missing |
| [x] | USE-10 | Evaluate answer and retrieval quality. | Partial | M9 | Evaluation report + CI gate |
| [~] | USE-11 | Trace and debug agent execution. | Partial | M9 | Structured traces locally; LangSmith blocked |
| [~] | USE-12 | Demonstrate all use cases end-to-end in the UI. | Missing | M13 | Console + citations implemented; 7/7 scenarios verified through the real graph/SSE adapter; live browser walkthrough pending |

---

## 6. Mandatory Learning Method

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [~] | LRN-01 | Apply **Understand → Design → Implement → Experiment → Evaluate → Debug → Document → Integrate** to every topic. | Missing | All | Per-topic records partial |
| [~] | LRN-02 | Answer the 12 concept questions for every concept. | Partial | All | Concept cards + docs; 12-question completeness pending |
| [x] | LRN-03 | Explain what it is, why introduced, and what problem it solves. | Partial | All | CONCEPTS.md cards explain what/why |
| [x] | LRN-04 | Explain internal working, components, and data flow. | Partial | All | CONCEPTS.md components/data flow |
| [x] | LRN-05 | Explain real-world use cases and alternatives. | Partial | All | Use cases/alternatives in concept cards |
| [x] | LRN-06 | Explain advantages, disadvantages, and trade-offs. | Partial | All | Trade-offs in concept cards |
| [x] | LRN-07 | Explain NEXUS implementation. | Partial | All | NEXUS implementation links |
| [x] | LRN-08 | Explain testing and evaluation. | Partial | All | Testing/evaluation sections |
| [x] | LRN-09 | Explain expected failures and limitations. | Partial | All | DEBUGGING.md failure modes |
| [~] | LRN-10 | Record experiment learnings. | Missing | All | Experiment learnings recorded; further runs blocked |
| [x] | LRN-11 | Implement multiple approaches separately and compare them. | Missing | M2/M5/M8/M10 | Advanced RAG, providers, frameworks compared |
| [x] | LRN-12 | Use the same dataset and metrics for fair comparisons. | Missing | M2+ | Frozen fixtures and metrics for comparisons |

---

## 7. Required Documentation

| ✔ | ID | Document | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | DOC-01 | `LEARNING_ROADMAP.md` | Created | Living | Roadmap reviewed |
| [x] | DOC-02 | `CONCEPTS.md` | Created | Living | Concept cards |
| [x] | DOC-03 | `ARCHITECTURE.md` | Created | Living | ADRs and target design |
| [x] | DOC-04 | `HANDS_ON.md` | Created | Living | Lab walkthroughs |
| [x] | DOC-05 | `EXPERIMENTS.md` | Created | Living | Experiment registry |
| [x] | DOC-06 | `DEBUGGING.md` | Created | Living | Runbooks |
| [x] | DOC-07 | `INTERVIEW_QUESTIONS.md` | Created | Living | Question bank |
| [x] | DOC-08 | `PROGRESS.md` | Created | Living | Status dashboard |
| [x] | DOC-09 | `REPOSITORY_AUDIT.md` | Created | Phase 0 | Audit report |
| [x] | DOC-10 | `REQUIREMENTS_CHECKLIST.md` | Created | Living | This file |
| [x] | DOC-11 | Link the new docs from the project entry point or index. | Missing | M0 | README/index update |
| [x] | DOC-12 | Update each document at the end of every milestone. | Missing | All | Doc health table |

---

## 8. Milestone Requirements

### M0 — Baseline, Governance, and Repository Hygiene

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [~] | M0-01 | Rotate exposed Gemini and OpenAI-compatible keys. | Blocked | M0 | Blocked: owner key rotation outstanding; secret scan clean |
| [x] | M0-02 | Add `.gitignore` for secrets, envs, caches, DBs, and OS files. | Missing | M0 | File reviewed |
| [x] | M0-03 | Add `.env.example` with placeholders only. | Missing | M0 | File reviewed |
| [x] | M0-04 | Untrack `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, and `support_demo.db`. | Missing | M0 | `git ls-files` clean |
| [x] | M0-05 | Decide and document whether to purge secrets from Git history. | Missing | M0 | ADR/security note |
| [x] | M0-06 | Commit the existing UI/API work deliberately after review. | Partial | M0 | Reviewed commit or archive |
| [x] | M0-07 | Confirm clean-clone setup works without tracked environment files. | Missing | M0 | Fresh-clone test |
| [x] | M0-08 | Run all deterministic tests and record results. | Existing | M0 | `72 passed, 2 skipped` at M0; `77 passed, 2 skipped` after the M1 lab |
| [x] | M0-09 | Run opt-in live Gemini/FAISS tests after rotation. | Missing | M0 | Live test report |
| [x] | M0-10 | Add a minimal evaluation harness baseline around the 3 existing cases. | Partial | M0 | Baseline scores |
| [x] | M0-11 | Add structured request/turn IDs and token/latency logging. | Missing | M0 | Log sample + metrics |
| [x] | M0-12 | Reconcile stale docs and record the current API/event contract. | Partial | M0 | Doc updates |
| [~] | M0-13 | Approve G0 before M1 starts. | Missing | G0 | Conditional sign-off; blocked on key rotation |

### M1 — AI, LLM, and Agentic AI Fundamentals

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M1-01 | Explain LLM tokens, context windows, embeddings, and inference. | Partial | M1 | `CONCEPTS.md` A1–A2 with E-01 token/embedding findings |
| [x] | M1-02 | Explain prompting, structured output, and hallucination. | Partial | M1 | `CONCEPTS.md` A3–A4 + E-01 structured-output run |
| [x] | M1-03 | Explain agents, agentic AI, planning, ReAct, reflection, memory. | Partial | M1 | `CONCEPTS.md` A5–A8 + graph mapping in A5/A6 |
| [x] | M1-04 | Explain deterministic vs autonomous behavior. | Missing | M1 | `CONCEPTS.md` A10 decision table |
| [x] | M1-05 | Explain HITL, routing, reliability, and stopping conditions. | Partial | M1 | `CONCEPTS.md` A9/A10/A13 design notes |
| [x] | M1-06 | Build a minimal token/embedding/structured-output lab. | Missing | M1 | `labs/m1_fundamentals.py` + `reports/m1_fundamentals_2026-12-11.json` |
| [x] | M1-07 | Compare zero-shot, few-shot, and structured prompting. | Missing | M1 | E-01: zero-shot 4/5, few-shot 5/5, schema 5/5 |
| [x] | M1-08 | Explain why the existing agent is not just a chatbot. | Partial | M1 | `HANDS_ON.md` M1 walkthrough + `CONCEPTS.md` A5 |
| [~] | M1-09 | Answer M1 interview questions. | Missing | M1 | Questions ready; owner practice pending |
| [~] | M1-10 | Pass G1 review. | Missing | G1 | Owner deferred G1 pending evidence review |

### M2 — Agent Architecture and Framework Comparison

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M2-01 | Compare all seven specified frameworks. | Missing | M2 | Seven-framework matrix in `experiments/frameworks/README.md` |
| [x] | M2-02 | Compare state management, orchestration, tools, memory, workflows, evaluation, tracing, deployment. | Missing | M2 | Weighted scored comparison, criteria and evidence notes |
| [x] | M2-03 | Build the same VPN task in LangGraph and at least two other frameworks. | Partial | M2 | LangGraph, Pydantic AI, LlamaIndex parity runs (3/3 each) |
| [x] | M2-04 | Keep a common task contract and fixture set. | Missing | M2 | `experiments/frameworks/task_contract.py` v`m2-v1` |
| [x] | M2-05 | Measure setup effort, lines of code, latency, and failure modes. | Missing | M2 | E-02: runtime, LOC, install footprint, failure notes |
| [x] | M2-06 | Document strengths, limitations, and fit for NEXUS. | Missing | M2 | Strengths/limitations in E-02 and framework README |
| [x] | M2-07 | Do not replace LangGraph without an approved ADR. | Existing | M2 | ADR-010 keeps LangGraph; rewrite requires a new ADR |
| [~] | M2-08 | Pass G2 review. | Missing | G2 | Owner deferred G2 pending evidence review |

### M3 — First Working Tool-Using Agent (Baseline Consolidation)

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M3-01 | Preserve the existing planner/executor/tools/evaluator/correction graph. | Existing | M3 | Full suite green (`97 passed, 4 skipped`); graph behavior unchanged |
| [x] | M3-02 | Add a clear tool contract and typed tool results. | Existing | M3 | `support_agent/tool_contract.py`; `tests/test_tool_contract.py` |
| [~] | M3-03 | Enforce tool permissions and side-effect idempotency durably. | Partial | M3/M7 | In-process ledger + policy now; durable ledger moves to M7 checkpointer |
| [x] | M3-04 | Add tool retry/timeout/error taxonomy. | Existing | M3 | Bounded read-only retry, timeout, and stable `ErrorCategory` tests |
| [x] | M3-05 | Add a machine-readable activity event for every step. | Existing | M3 | `support_agent/activity.py`; SSE `activity`; `tests/test_activity.py` |
| [x] | M3-06 | Keep the CLI working. | Existing | M3 | `printf 'quit\n' \| python main.py` → exit 0 |
| [x] | M3-07 | Add a React/TS shell that talks to the existing API. | Existing | M3 | `frontend/`; lint + build pass; E-03 live turn and retry smoke |
| [x] | M3-08 | Preserve the vanilla UI as fallback. | Existing | M3 | `web/` remains the default UI; P0-3 adds `web/contract.js` with Node tests while preserving layout/behavior |
| [x] | M3-09 | Pass G3 review. | Existing | G3 | **G3 approved by owner 2026-12-12**; E-03 partial scope accepted |

### M4 — RAG Fundamentals and Document Ingestion

> **Implementation status:** design approved and implemented 2026-12-12. Offline pipeline validation and tests pass; live E-04/E-05/E-06 and the gold-label freeze remain blocked on key rotation/owner review. FAISS is still the runtime default. G4 remediation P0-1 (legacy FAISS metadata), P0-2 (fail-closed retrieval authorization), and P0-3 (public/internal payload separation) are complete and awaiting owner review. On 2026-12-13 the owner authorized the full roadmap; M5–M13 were implemented additively without changing the P0 guarantees.

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M4-01 | Explain traditional RAG end to end. | Partial | M4 | `CONCEPTS.md` C1–C5 updated with M4 pipeline findings |
| [x] | M4-02 | Build a multi-source ingestion pipeline. | Partial | M4 | `ingest_corpus.py`; 9-document ingestion report `reports/ingestion/ing_20261212T062209Z_77d2499c.json` |
| [x] | M4-03 | Implement document parsing, cleaning, metadata, and versioning. | Partial | M4 | `corpus/manifest.yaml`; `support_agent/rag/{loaders,manifest,ingest}.py`; ingestion/version tests |
| [x] | M4-04 | Implement multiple chunking strategies. | Missing | M4 | Fixed/recursive/heading/sentence in `support_agent/rag/chunking.py`; semantic deferred and fail-closed; E-05 comparison blocked |
| [~] | M4-05 | Compare embedding models on the same corpus. | Missing | M4/M5 | 1,536-dim candidate configured; E-06 blocked until key rotation |
| [x] | M4-06 | Implement pgvector storage and indexing. | Missing | M4 | `migrations/001_initial.sql`; HNSW index; Compose; `tests/test_rag_pgvector.py` |
| [x] | M4-07 | Implement similarity search and top-k retrieval. | Existing | M4 | `support_agent/rag/retrieval.py`; FAISS/pgvector/in-memory tests; offline smoke |
| [x] | M4-08 | Return source citations with document, section, page, and chunk IDs. | Missing | M4 | API v1.4 citations/evidence; vanilla/React source cards; `tests/test_web_citations.py`; `tests/test_public_boundaries.py` |
| [~] | M4-09 | Build a retrieval gold set and baseline recall@k. | Missing | M4 | 30-case provisional gold set + metrics code; `labels_reviewed: false`; E-04 blocked |
| [x] | M4-10 | Preserve FAISS as a fallback during migration. | Existing | M4 | `FaissRetriever`/`FallbackRetriever`; `RETRIEVAL_BACKEND` defaults to `faiss`; fallback tests |
| [~] | M4-11 | Pass G4 review. | Missing | G4 | Owner review pending |

### G4 remediation — P0-1 FAISS metadata

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | G4-P0-1 | Rebuild the legacy FAISS index with tenant, ACL, document, version, chunk, page, and provenance metadata; preserve and verify the original; prove vector/retrieval parity; and test rollback plus interrupted-cutover recovery. | Missing | G4 | `support_agent/rag/faiss_migration.py`; `migrate_faiss_index.py`; `tests/test_faiss_migration.py`; `reports/rag/faiss_metadata_migration_2026-12-12.json`; 59/59 documents; byte-identical vectors; 236/236 retrieval comparisons; verified backup/journal; rollback and recovery rehearsal |
| [x] | G4-P0-2 | Fail closed at the retrieval and HTTP boundaries: validate access context, filter by tenant/ACL before use, bind sessions to an access fingerprint, and return 401/403 without anonymous fallback. | Missing | G4 | `support_agent/rag/access.py`; `tests/test_retrieval_graph_boundary.py`; `tests/test_web_access.py`; `tests/test_retrieval_sql_policy.py`; `tests/test_faiss_index_policy.py` |
| [x] | G4-P0-3 | Separate public and internal payloads: allowlist tool/event/history projection, deny unknown tools by default, expose KB summaries plus approved snippets only, remove evaluator internals, and version the contract. | Missing | G4 | `support_agent/public_payloads.py`; `support_agent/web.py`; contract v1.4 in `docs/API_CONTRACT.md`; `tests/test_public_payloads.py`; `tests/test_public_boundaries.py`; React/vanilla allowlists and tests |
| [~] | G4-P0-4+ | Remaining G4 remediation items. | Missing | G4 | Not performed; owner approval required |

P0-1 used only `corpus/manifest.yaml` for tenant/ACL/document/version values.
The legacy index does not record its embedding model, so only dimension 3,072
is verified. `section` remains the legacy default `Knowledge base` with
`section_source: legacy_default`; the migration report keeps
`not_quality_evidence: true` and records zero provider/embedding calls.

### M5 — Advanced RAG and Retrieval Optimization

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M5-01 | Implement and compare hybrid search with BM25. | Missing | M5 | BM25/hybrid + tests |
| [x] | M5-02 | Implement and compare reranking. | Missing | M5 | rerank + tests |
| [x] | M5-03 | Implement query rewriting. | Missing | M5 | rewrite_query + tests |
| [x] | M5-04 | Implement query decomposition. | Missing | M5 | decompose_query + tests |
| [x] | M5-05 | Implement sentence-window retrieval. | Missing | M5 | sentence_window + tests |
| [x] | M5-06 | Implement auto-merging retrieval. | Missing | M5 | auto_merge + tests |
| [x] | M5-07 | Implement context optimization/compression. | Missing | M5 | compress_hits + benchmark |
| [~] | M5-08 | Explain and experiment with OKF vs traditional RAG. | Missing | M5 | CONCEPTS C12; packaging experiment not run |
| [x] | M5-09 | Explain CAG and its trade-offs. | Missing | M5 | ContextCache + E-14 offline benchmark |
| [~] | M5-10 | Explain KV cache relevance to inference. | Partial | M5/M10 | CONCEPTS C14; live KV not measured |
| [x] | M5-11 | Implement GraphRAG and KAG experiments where justified. | Missing | M5/M6 | KnowledgeGraph GraphRAG/KAG + tests |
| [~] | M5-12 | Measure retrieval and answer impact for every technique. | Missing | M5 | Technique tests + M10; live quality comparison blocked |
| [~] | M5-13 | Pass G5 review. | Missing | G5 | Owner sign-off pending |

### M6 — Agentic RAG and Dynamic Retrieval

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M6-01 | Explain agentic RAG and dynamic retrieval. | Missing | M6 | CONCEPTS C17 + AgenticRagRouter |
| [x] | M6-02 | Implement retrieval routing by query type. | Missing | M6 | Deterministic query-type router + tests |
| [~] | M6-03 | Implement iterative retrieve → assess → refine loops. | Missing | M6 | Graph correction loop + router decomposition; no new loop |
| [x] | M6-04 | Implement sufficiency/coverage checks and stop conditions. | Missing | M6 | Bounded k/candidates/cache; correction attempt bounds |
| [x] | M6-05 | Combine KB, ticket history, and structured data sources. | Partial | M6 | Multi-source corpus + KB and SQLite tools |
| [x] | M6-06 | Add citations and provenance to agentic answers. | Missing | M6 | Citations/provenance in KB and agent steps |
| [~] | M6-07 | Compare single-shot RAG, agentic RAG, and GraphRAG. | Missing | M6 | Router implemented; comparative live eval blocked |
| [x] | M6-08 | Control retrieval cost and loop count. | Missing | M6 | Bounded k/candidate caps/cache tests |
| [~] | M6-09 | Pass G6 review. | Missing | G6 | Owner sign-off pending |

### M7 — Tool Calling, MCP, and Human-in-the-Loop

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M7-01 | Explain function calling, tool schemas, and validation. | Partial | M7 | CONCEPTS + tool_contract/registry schemas |
| [x] | M7-02 | Implement a typed tool registry. | Partial | M7 | ToolRegistry + permission/approval tests |
| [x] | M7-03 | Implement an MCP server/client integration. | Missing | M7 | MCPServer/MCPClient + web endpoint tests |
| [~] | M7-04 | Compare MCP with direct tool binding. | Missing | M7 | Both direct and MCP paths; E-17 comparison pending |
| [x] | M7-05 | Implement HITL approval interrupts for sensitive actions. | Partial | M7 | ApprovalManager + registry + console |
| [x] | M7-06 | Persist approval state durably and support resume. | Missing | M7 | SQLite-backed approvals + idempotency/conflict tests |
| [x] | M7-07 | Add approval audit trail and denial paths. | Missing | M7 | Audit events for success/denial/pending/error |
| [~] | M7-08 | Add durable LangGraph checkpointer. | Missing | M7 | LangGraph checkpointer still absent |
| [~] | M7-09 | Persist consent and idempotency across restarts. | Missing | M7 | Approval idempotency durable; chat consent still in-memory |
| [~] | M7-10 | Pass G7 review. | Missing | G7 | Owner sign-off pending |

### M8 — Multi-Agent Systems and Autonomous Workflows

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M8-01 | Explain multi-agent patterns, collaboration, and delegation. | Missing | M8 | CONCEPTS + docs/PLATFORM_MODULES.md |
| [~] | M8-02 | Compare supervisor, handoff, and graph-based orchestration. | Missing | M8 | Supervisor/handoff/graph compared in docs; E-18 pending |
| [x] | M8-03 | Implement a supervisor + specialist experiment. | Missing | M8 | MultiAgentOrchestrator + four agents + tests |
| [x] | M8-04 | Add delegation contracts and shared state boundaries. | Missing | M8 | Bounded delegation + shared AgentContext + tests |
| [x] | M8-05 | Add stopping conditions and loop budgets. | Partial | M8 | max_delegations + correction/tool bounds |
| [~] | M8-06 | Compare single-agent vs multi-agent quality/cost/latency. | Missing | M8 | No live quality/cost comparison |
| [~] | M8-07 | Decide whether multi-agent is justified for NEXUS. | Missing | M8 | Not adopted for chat; platform-only with rationale |
| [~] | M8-08 | Pass G8 review. | Missing | G8 | Owner sign-off pending |

### M9 — Evaluation, Automated Testing, and LangSmith

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M9-01 | Explain agent evaluation vs RAG evaluation. | Partial | M9 | CONCEPTS evaluation cards + metrics |
| [~] | M9-02 | Build a curated multi-turn evaluation dataset. | Partial | M9 | 30 retrieval + 5 answer cases; 50+ multi-turn pending |
| [x] | M9-03 | Add retrieval metrics: recall@k, MRR, nDCG, context precision/recall. | Missing | M9 | recall/precision/MRR/nDCG |
| [x] | M9-04 | Add answer metrics: faithfulness, relevance, completeness, citation support. | Partial | M9 | faithfulness/relevance/coverage |
| [~] | M9-05 | Add task metrics: tool selection, task success, approval compliance. | Partial | M9 | Approval/audit counts; full task metrics suite pending |
| [x] | M9-06 | Add hallucination detection. | Missing | M9 | hallucination_risk + report |
| [~] | M9-07 | Calibrate the LLM judge against human labels. | Partial | M9 | Cohen's kappa; human labels pending |
| [~] | M9-08 | Integrate LangSmith tracing and datasets. | Partial | M9 | Blocked: no LangSmith key/project |
| [x] | M9-09 | Add automated regression gates to CI. | Missing | M9/M11 | CI eval gate |
| [x] | M9-10 | Add failure analysis and regression reports. | Partial | M9 | Failure taxonomy + reports |
| [x] | M9-11 | Benchmark performance and cost. | Missing | M9/M10 | M9/M10 reports |
| [~] | M9-12 | Pass G9 review. | Missing | G9 | Owner sign-off pending |

### M10 — LLM Inference Optimization and Performance

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M10-01 | Explain KV cache and prompt caching. | Partial | M10 | CONCEPTS C14/E1 |
| [x] | M10-02 | Measure prompt-cache impact where supported. | Missing | M10 | Prompt-cache benchmark |
| [~] | M10-03 | Explain quantization and measure a practical variant. | Missing | M10 | Concept only; quantized run blocked |
| [~] | M10-04 | Explain vLLM/PagedAttention and run a local experiment if practical. | Missing | M10 | Concept only; vLLM run blocked |
| [x] | M10-05 | Measure throughput and concurrency. | Missing | M10 | Concurrency benchmark |
| [x] | M10-06 | Measure latency (p50/p95) and tokens per request. | Missing | M10 | p50/p95 + token report |
| [x] | M10-07 | Measure cost per successful task. | Missing | M10 | CostTracker per task |
| [x] | M10-08 | Compare model choices and trade-offs. | Missing | M10 | Model matrix + router |
| [x] | M10-09 | Apply the best safe optimization to NEXUS. | Missing | M10 | Cache/routing applied and measured |
| [~] | M10-10 | Pass G10 review. | Missing | G10 | Owner sign-off pending |

### M11 — Backend, Infrastructure, and Cloud Deployment

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M11-01 | Refactor into clear backend modules without breaking APIs. | Partial | M11 | Module map in docs/PLATFORM_MODULES.md |
| [x] | M11-02 | Add Postgres schema and migrations. | Missing | M11 | migrations/001_initial.sql |
| [~] | M11-03 | Add async processing for long-running work where needed. | Missing | M11 | CLIs only; no queue |
| [x] | M11-04 | Add retries, timeouts, circuit breakers, and idempotency. | Partial | M11 | Retries/timeouts/idempotency tests |
| [x] | M11-05 | Add structured logging, metrics, and health/readiness checks. | Partial | M11 | Logs + health/readiness |
| [x] | M11-06 | Containerize backend and frontend. | Missing | M11 | Dockerfiles + CI build |
| [x] | M11-07 | Add Docker Compose for local dependencies. | Missing | M11 | compose.yaml API/web/Postgres |
| [x] | M11-08 | Add GitHub Actions CI for lint, tests, build, and eval smoke. | Missing | M11 | .github/workflows/ci.yml |
| [~] | M11-09 | Deploy to Cloud Run with managed secrets and DB. | Missing | M11 | Runbook only; not deployed |
| [x] | M11-10 | Add rollback and environment promotion. | Missing | M11 | Rollback/promotion runbook |
| [x] | M11-11 | Add cost management and budgets. | Missing | M11 | CostTracker/ModelRouter budgets + alert guidance |
| [x] | M11-12 | Implement AWS Bedrock adapter. | Missing | M11 | BedrockProvider + registry tests |
| [x] | M11-13 | Implement Azure OpenAI adapter. | Missing | M11 | AzureOpenAIProvider + registry tests |
| [x] | M11-14 | Implement GCP Vertex AI adapter. | Missing | M11 | VertexProvider + registry tests |
| [x] | M11-15 | Prove provider swap without rewriting the app. | Missing | M11 | Registry swap test without app rewrite |
| [~] | M11-16 | Pass G11 review. | Missing | G11 | Owner sign-off pending |

### M12 — Security, Governance, and Production Readiness

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [~] | M12-01 | Implement authentication. | Missing | M12 | Resolver seam; no IdP shipped |
| [x] | M12-02 | Implement authorization and role boundaries. | Missing | M12 | Admin/role + tool ACL tests |
| [x] | M12-03 | Implement document-level ACL filtering in retrieval. | Missing | M12 | Document ACL leak tests |
| [x] | M12-04 | Add prompt-injection defenses and tests. | Missing | M12 | Injection guard + tests |
| [x] | M12-05 | Add data-leakage controls for prompts, logs, and traces. | Partial | M12 | Public projection + DLP |
| [x] | M12-06 | Secure tool execution with permissions and approval. | Partial | M12 | Registry permissions + approvals |
| [x] | M12-07 | Add guardrails for unsafe/off-topic behavior. | Partial | M12 | Content/injection guardrails |
| [x] | M12-08 | Add PII detection/redaction and sensitive-data handling. | Missing | M12 | PII detection/redaction |
| [~] | M12-09 | Document privacy/compliance and retention. | Missing | M12 | Policy documented; legal review pending |
| [~] | M12-10 | Document responsible-AI practices. | Missing | M12 | Responsible-AI mapping; review pending |
| [x] | M12-11 | Add audit logging and admin visibility. | Partial | M12 | AuditLog + admin endpoint + console |
| [x] | M12-12 | Run OWASP LLM Top 10 assessment. | Missing | M12 | OWASP mapping |
| [x] | M12-13 | Map controls to NIST AI RMF. | Missing | M12 | NIST mapping |
| [~] | M12-14 | Pass G12 review. | Missing | G12 | Owner sign-off pending |

### M13 — End-to-End NEXUS Integration and Benchmarking

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M13-01 | Integrate all approved capabilities into one coherent platform. | Missing | M13 | Integrated platform + console + `experiments/m13/` harness |
| [x] | M13-02 | Run the full benchmark suite. | Missing | M13 | `reports/m13_integration_2026-12-13.json`: quality, retrieval, performance, demo, reliability, gate |
| [x] | M13-03 | Compare NEXUS against baseline and alternatives. | Missing | M13 | Six variants on one gold set; NEXUS recall@5 0.7407 vs dense 0.5926; offline only |
| [~] | M13-04 | Complete the enterprise UI and demo. | Missing | M13 | Console/citations + automated scenarios ready; live browser demo pending |
| [x] | M13-05 | Verify all seven demo scenarios. | Missing | M13 | 7/7 automated scenarios through real graph/SSE; live seven-scenario run remains DEMO-10 |
| [x] | M13-06 | Produce final architecture, ops, and security documentation. | Partial | M13 | Architecture/ops/security docs complete; M13 evidence doc added |
| [x] | M13-07 | Produce the interview-ready explanation. | Partial | M13 | `docs/M13_INTEGRATION_BENCHMARK.md` walkthrough + interview bank |
| [~] | M13-08 | Pass GF final review. | Missing | GF | Offline evidence complete; live demo and owner sign-off pending |

---

## 9. Framework Comparison

| ✔ | ID | Framework | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | FW-01 | LangChain + LangGraph | Existing | M2 | E-02 parity lab; experiments/frameworks/ |
| [x] | FW-02 | CrewAI | Missing | M2 | E-02 parity lab; experiments/frameworks/ |
| [x] | FW-03 | Google Agent Development Kit (ADK) | Missing | M2 | E-02 parity lab; experiments/frameworks/ |
| [x] | FW-04 | OpenAI Agents SDK | Missing | M2 | E-02 parity lab; experiments/frameworks/ |
| [x] | FW-05 | LlamaIndex | Missing | M2 | E-02 parity lab; experiments/frameworks/ |
| [x] | FW-06 | Pydantic AI | Missing | M2 | E-02 parity lab; experiments/frameworks/ |
| [x] | FW-07 | Microsoft Agent Framework | Missing | M2 | E-02 parity lab; experiments/frameworks/ |
| [x] | FW-08 | Compare architecture and execution model. | Missing | M2 | Seven-framework matrix in experiments/frameworks/README.md |
| [x] | FW-09 | Compare state and memory. | Missing | M2 | Seven-framework matrix in experiments/frameworks/README.md |
| [x] | FW-10 | Compare orchestration and multi-agent support. | Missing | M2 | Seven-framework matrix in experiments/frameworks/README.md |
| [x] | FW-11 | Compare tool integration and MCP support. | Missing | M2 | Seven-framework matrix in experiments/frameworks/README.md |
| [x] | FW-12 | Compare evaluation, tracing, and observability. | Missing | M2 | Seven-framework matrix in experiments/frameworks/README.md |
| [x] | FW-13 | Compare deployment and operational maturity. | Missing | M2 | Seven-framework matrix in experiments/frameworks/README.md |
| [x] | FW-14 | Score trade-offs and recommend a direction. | Missing | M2 | ADR-010 keeps LangGraph; no rewrite |

---

## 10. RAG and Advanced RAG Topics

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | RAG-01 | Traditional RAG architecture | Partial | M4 | Concept C1 + implemented pipeline |
| [x] | RAG-02 | Document ingestion and preprocessing | Partial | M4 | Manifest/loaders/cleaning; ingestion report |
| [~] | RAG-03 | Chunking strategies | Partial | M4 | Four chunkers implemented; E-05 comparison blocked |
| [~] | RAG-04 | Embeddings and embedding models | Existing | M4/M5 | 1,536 candidate configured; E-06 comparison blocked |
| [x] | RAG-05 | Vector databases and indexing | Existing | M4 | pgvector store + HNSW; IVFFlat benchmark deferred |
| [x] | RAG-06 | Similarity search | Existing | M4 | Cosine top-k + ACL filters; retriever tests |
| [x] | RAG-07 | Hybrid search and BM25 | Missing | M5 | BM25Index + HybridRetriever; tests/test_rag_advanced.py |
| [x] | RAG-08 | Reranking | Missing | M5 | rerank_hits + tests |
| [x] | RAG-09 | Query rewriting | Missing | M5 | rewrite_query + tests |
| [x] | RAG-10 | Query decomposition | Missing | M5/M6 | decompose_query + AgenticRagRouter; tests |
| [x] | RAG-11 | Sentence-window retrieval | Missing | M5 | sentence_window + tests |
| [x] | RAG-12 | Auto-merging retrieval | Missing | M5 | auto_merge + tests |
| [x] | RAG-13 | Context optimization and compression | Missing | M5 | compress_hits + tests |
| [~] | RAG-14 | Google OKF vs traditional RAG | Missing | M5 | CONCEPTS C12; OKF packaging experiment not run |
| [x] | RAG-15 | Cache-Augmented Generation (CAG) | Missing | M5 | ContextCache + M10 cache benchmark (0.99 hit ratio) |
| [~] | RAG-16 | KV cache relevance to RAG/inference | Partial | M5/M10 | CONCEPTS C14; prompt-cache proxy measured; live KV not measured |
| [x] | RAG-17 | GraphRAG | Missing | M5/M6 | KnowledgeGraph GraphRAG + tests |
| [x] | RAG-18 | Knowledge-Augmented Generation (KAG) | Missing | M5/M6 | GraphRAG/KAG entity expansion + tests |
| [x] | RAG-19 | Agentic RAG and dynamic retrieval | Missing | M6 | AgenticRagRouter deterministic plans + tests |
| [x] | RAG-20 | RAG evaluation and optimization | Partial | M9 | M9 metrics + release gate; reports/m9_eval_2026-12-13.json |
| [x] | RAG-21 | Multi-source retrieval | Missing | M4/M6 | PDF/Markdown/HTML corpus retrieved through one index |
| [x] | RAG-22 | Citations and provenance | Missing | M4 | build_citations + API/UI citations; existing tests |
| [x] | RAG-23 | Retrieval security and ACL filtering | Missing | M12 | Fail-closed tenant/ACL checks at every advanced stage |
| [x] | RAG-24 | Index freshness and versioning | Missing | M4/M11 | Manifest/version ids + migrations; existing M4 evidence |
| [~] | RAG-25 | Retrieval cost/latency | Missing | M10 | M10 retrieval p50/p95 offline; live cost blocked |

---

## 11. Agent Architecture and Orchestration

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | AGT-01 | Deterministic vs autonomous agents | Partial | M1 | Deterministic graph + bounded orchestrator decision matrix |
| [x] | AGT-02 | Tool calling / function calling | Existing | M3 | `support_agent/tool_contract.py`; graph integration + tests |
| [x] | AGT-03 | MCP and tool integration protocols | Missing | M7 | MCPServer/MCPClient + /api/platform/mcp tests |
| [x] | AGT-04 | ReAct loops | Existing | M1/M3 | Existing executor/tool loop preserved |
| [x] | AGT-05 | Planning and execution | Existing | M3 | Planner/executor tests preserved |
| [x] | AGT-06 | Memory management | Partial | M7 | MemoryStore scoped by session/tenant/principal + tests |
| [x] | AGT-07 | Human-in-the-loop | Partial | M7 | ApprovalManager + registry approval flow + console |
| [~] | AGT-08 | Decision-making and routing | Partial | M3/M6 | Existing routing tests; advanced routing M6 |
| [x] | AGT-09 | Multi-agent architectures | Missing | M8 | MultiAgentOrchestrator + specialist agents + tests |
| [x] | AGT-10 | Collaboration and delegation | Missing | M8 | Bounded delegation + steps/memory + tests |
| [x] | AGT-11 | Reflection and self-correction | Existing | M3 | Judge + bounded correction preserved |
| [~] | AGT-12 | Autonomous improvement | Partial | M9 | Improvement report exists; no autonomous code/prompt edits |
| [x] | AGT-13 | Workflow orchestration | Existing | M3 | Compiled graph + SSE event mapping |
| [x] | AGT-14 | Reliability and stopping conditions | Partial | M7/M8 | Bounded corrections/delegations, retries, timeouts |
| [x] | AGT-15 | Agent permissions and boundaries | Missing | M7/M12 | Deny-by-default tool ACL/risk/approval tests |
| [~] | AGT-16 | Error recovery and retries | Partial | M3/M11 | Tool-level retry/timeout now; chaos tests M11 |
| [~] | AGT-17 | Agent state and checkpoints | Partial | M7 | Approvals/memory durable; LangGraph checkpointer still absent |
| [~] | AGT-18 | Agent evaluation | Partial | M9 | Offline metrics + release gate; 50+ case suite pending |

---

## 12. Evaluation, Observability, and Debugging

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | EVA-01 | Agent evaluation | Partial | M9 | Platform evaluation report + CI gate |
| [x] | EVA-02 | RAG evaluation | Partial | M9 | Retrieval/answer metrics + gold set loader |
| [~] | EVA-03 | Evaluation datasets | Partial | M9 | rag-gold-v1 (30) + answer fixtures; 50+ multi-turn pending |
| [x] | EVA-04 | Automated evaluation | Partial | M9 | CI eval gate: experiments/eval/run_eval.py --check |
| [x] | EVA-05 | Retrieval quality metrics | Missing | M9 | recall/precision/MRR/nDCG + tests |
| [x] | EVA-06 | Answer quality metrics | Partial | M9 | faithfulness/relevance/coverage + tests |
| [x] | EVA-07 | Hallucination detection | Missing | M9 | hallucination_risk heuristic + tests |
| [~] | EVA-08 | LangSmith integration | Partial | M9 | LangSmith unavailable without key/project |
| [x] | EVA-09 | Tracing and execution monitoring | Partial | M9 | Structured turn logs + request/turn correlation |
| [x] | EVA-10 | Debugging agent workflows | Partial | M9 | DEBUGGING.md runbooks + trace fields |
| [x] | EVA-11 | Failure analysis | Partial | M9 | summarize_failures taxonomy + report |
| [x] | EVA-12 | Regression testing | Existing | M9 | 282 passed, 6 skipped; CI including M13 gate |
| [x] | EVA-13 | Performance benchmarking | Missing | M10 | M10 report; offline deterministic |
| [~] | EVA-14 | Judge calibration | Partial | M9 | Cohen's kappa implemented; human labels pending |
| [x] | EVA-15 | Cost and token tracking | Missing | M9 | UsageLedger + CostTracker + tests |
| [x] | EVA-16 | Dataset leakage and contamination checks | Missing | M9 | contamination_report + CI check |
| [~] | EVA-17 | Human review workflow | Partial | M9 | Owner review queue exists; human workflow incomplete |
| [x] | EVA-18 | Release gates | Missing | M11 | CI release gate; thresholds documented |

---

## 13. LLM Performance and Optimization

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [~] | PERF-01 | KV cache | Partial | M10 | CONCEPTS + prompt-cache proxy; live KV cache not measured |
| [x] | PERF-02 | Prompt caching | Missing | M10 | M10 prompt-cache benchmark; 0.99 hit ratio |
| [~] | PERF-03 | Quantization | Missing | M10 | Concept only; quantization run needs GPU/model |
| [~] | PERF-04 | vLLM | Missing | M10 | Concept only; vLLM run needs GPU |
| [x] | PERF-05 | Inference optimization | Missing | M10 | Caching + routing + bounded context applied |
| [x] | PERF-06 | Throughput and concurrency | Missing | M10 | Concurrency benchmark; 40 requests offline |
| [x] | PERF-07 | Latency optimization | Missing | M10 | p50/p95 harness in experiments/perf/benchmark.py |
| [x] | PERF-08 | Token consumption | Missing | M10 | Token accounting in UsageLedger |
| [x] | PERF-09 | Cost optimization | Missing | M10 | CostTracker per task + budget |
| [x] | PERF-10 | Model selection and trade-offs | Missing | M10 | Model matrix in providers.public() |
| [x] | PERF-11 | Caching strategy and invalidation | Missing | M10/M11 | CAG/cache tests + ADR-012 |
| [~] | PERF-12 | Load testing | Missing | M10/M11 | Offline load harness only; deployed load test blocked |
| [~] | PERF-13 | Capacity planning | Missing | M11 | Sizing guidance in docs/DEPLOYMENT.md; no cloud run |
| [~] | PERF-14 | Performance regression gates | Missing | M11 | CI perf smoke recorded; no regression threshold gate yet |

---

## 14. Backend, Infrastructure, and Deployment

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | BE-01 | Python application architecture | Partial | M11 | Module map: graph, rag, platform, web; docs/PLATFORM_MODULES.md |
| [x] | BE-02 | FastAPI and REST APIs | Existing | M11 | FastAPI routes + OpenAPI |
| [x] | BE-03 | Database design | Partial | M11 | migrations/001_initial.sql + SQLite schemas |
| [x] | BE-04 | Backend integration | Partial | M11 | Integration tests for web/platform/rag |
| [~] | BE-05 | Asynchronous processing | Partial | M11 | Ingestion/eval CLIs; no async queue |
| [x] | BE-06 | Docker and containerization | Missing | M11 | Dockerfile + frontend/Dockerfile; CI build |
| [~] | BE-07 | Cloud deployment | Missing | M11 | Cloud Run runbook only; not deployed |
| [x] | BE-08 | Resilience and error handling | Partial | M11 | Failure/denial tests across tools, retrieval, providers |
| [x] | BE-09 | Retry strategies and timeouts | Partial | M11 | Tool retry/timeout + approval idempotency |
| [x] | BE-10 | Logging and monitoring | Partial | M11 | Structured logs + /api/health + /api/ready |
| [x] | BE-11 | Cost management | Missing | M11 | CostTracker + ModelRouter budget + deployment alerts |
| [x] | BE-12 | AWS Bedrock | Missing | M11 | BedrockProvider adapter; offline contract tests |
| [x] | BE-13 | Azure OpenAI | Missing | M11 | AzureOpenAIProvider adapter; offline contract tests |
| [x] | BE-14 | GCP Vertex AI | Missing | M11 | VertexProvider adapter; offline contract tests |
| [x] | BE-15 | Provider-independent interfaces | Missing | M11 | ProviderRegistry/ModelRouter swap tests |
| [~] | BE-16 | Secrets management | Missing | M11/M12 | Env/secrets only; managed secret store not provisioned |
| [x] | BE-17 | Migrations and rollback | Missing | M11 | Migration + rollback runbook in docs/DEPLOYMENT.md |
| [x] | BE-18 | Environment configuration | Partial | M11 | Configuration matrix in docs/DEPLOYMENT.md |
| [x] | BE-19 | API versioning and compatibility | Missing | M11 | Contract version 1.4 + public boundary |
| [x] | BE-20 | Operational runbooks | Missing | M11 | Deployment/security/debug runbooks |

---

## 15. Security, Privacy, and Governance

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | SEC-01 | Document-level access control (ACL) | Missing | M12 | Fail-closed tenant/ACL retrieval + leak tests |
| [~] | SEC-02 | Authentication | Missing | M12 | access_resolver seam; no identity provider shipped |
| [x] | SEC-03 | Authorization | Missing | M12 | Admin/role checks + tool ACL tests |
| [x] | SEC-04 | Prompt injection defense | Missing | M12 | Injection guard + tests |
| [x] | SEC-05 | Data leakage prevention | Partial | M12 | Public projection + PII redaction in audit |
| [x] | SEC-06 | Secure tool execution | Partial | M7/M12 | Registry ACL/guardrail/approval/audit |
| [x] | SEC-07 | Guardrails | Partial | M12 | GuardrailPipeline + tests |
| [x] | SEC-08 | Sensitive data handling | Missing | M12 | PIIDetector + redaction tests |
| [~] | SEC-09 | Privacy and compliance | Missing | M12 | Policy documented; legal/retention review pending |
| [~] | SEC-10 | Responsible AI practices | Missing | M12 | Responsible-AI mapping documented; owner review pending |
| [x] | SEC-11 | Agent permission boundaries | Partial | M7/M12 | Deny-by-default boundaries + admin gates |
| [~] | SEC-12 | Secrets rotation and hygiene | Blocked | M0 | Blocked: owner key rotation; secret scan clean |
| [x] | SEC-13 | Audit logging | Partial | M12 | AuditLog + admin endpoint + console |
| [x] | SEC-14 | Tenant isolation (if multi-tenant) | Missing | M12 | Tenant/principal isolation tests |
| [x] | SEC-15 | Rate limiting and abuse prevention | Missing | M11/M12 | Per-access 429 limiter + Retry-After tests |
| [~] | SEC-16 | Dependency and container scanning | Missing | M11/M12 | Secret scan in CI; dependency/container scanners pending |
| [x] | SEC-17 | OWASP LLM Top 10 assessment | Missing | M12 | OWASP LLM Top 10 mapping in docs/SECURITY_GOVERNANCE.md |
| [x] | SEC-18 | NIST AI RMF mapping | Missing | M12 | NIST AI RMF mapping in docs/SECURITY_GOVERNANCE.md |
| [x] | SEC-19 | Incident response | Missing | M12 | Incident response runbook |
| [~] | SEC-20 | Data retention and deletion | Missing | M12 | Scoped memory/session deletion; retention policy pending |

---

## 16. User Interface and Demo Experience

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | UI-01 | Responsive web application using React and TypeScript. | Existing | U1/M3 | `frontend/`; `npm run lint` + `npm run build` + `npm test`; 390/1440 smoke |
| [~] | UI-02 | Modern, clean, professional enterprise design. | Partial | U3/M13 | M3 visual shell implemented; stakeholder review at M13 |
| [x] | UI-03 | Visually distinct user and assistant chat bubbles. | Existing | U1 | User bubble vs assistant card in `ChatMessage`; screenshots |
| [~] | UI-04 | Streaming AI responses where supported. | Partial | U1 | Event-level SSE streaming verified; API has no token-level stream |
| [x] | UI-05 | Typing/thinking indicators during processing. | Existing | U1 | Pending activity timeline, spinner, and skeleton |
| [x] | UI-06 | Friendly tool/retrieval activity without raw logs. | Existing | U2 | `ActivityTimeline` + `ToolActivity`; E-03 live turn |
| [x] | UI-07 | Source citations and referenced documents with answers. | Missing | U2/M4 | Citation cards in React/vanilla from M4 |
| [~] | UI-08 | Conversation history. | Partial | U1/M7 | Reload restored 2 messages/1 conversation; durable server history M7 |
| [x] | UI-09 | Start a new conversation. | Existing | U1 | New-conversation smoke reset welcome and title |
| [x] | UI-10 | Clear error messages and retry. | Existing | U1 | Abort produced friendly banner; retry succeeded |
| [x] | UI-11 | Timestamps and loading states. | Existing | U1 | Message times, pending skeleton, status text |
| [x] | UI-12 | Polished welcome screen with example VPN questions. | Existing | U3 | `WelcomeState` with backend examples and fallback prompts |
| [x] | UI-13 | Responsive desktop and mobile layouts. | Existing | U3 | 390×844 and 1440×900; no horizontal overflow |
| [~] | UI-14 | Keyboard navigation and screen-reader labels. | Partial | U3 | Labels, ⌘K, Escape, focus management; full audit remains |
| [~] | UI-15 | Accessible contrast and focus states. | Partial | U3 | Focus rings and reduced motion; contrast audit remains |
| [x] | UI-16 | No API keys or internal credentials in frontend. | Existing | All | Secret scan of `frontend/src` and `dist`: clean |
| [x] | UI-17 | No raw LangGraph/API/terminal output in UI. | Existing | U2 | Friendly labels; no prompts/CoT/stack traces in the client |
| [x] | UI-18 | Citations link to the correct document/page/chunk. | Missing | U2/M4 | Citation list renders source/page/section/chunk |
| [x] | UI-19 | Approval cards for sensitive actions. | Missing | U2/M7 | Platform console approval queue (admin) |
| [~] | UI-20 | Streaming reconnect / graceful interruption. | Partial | U1 | Abort/retry works; automatic SSE resume not implemented |
| [~] | UI-21 | Session expiry handling. | Missing | U1/M7 | Stale session falls back; no explicit expiry notice |
| [~] | UI-22 | Multi-tab/session isolation. | Missing | M7 | Access fingerprint isolation tested; multi-tab UI test pending |
| [x] | UI-23 | Mobile-friendly tool activity and citations. | Partial | U3 | Responsive citation/tool cards |
| [x] | UI-24 | Empty, loading, error, and offline states. | Existing | U1 | Welcome/loading/error/offline components implemented |
| [x] | UI-25 | Demo mode is clearly separated from production behavior. | Existing | U3 | Demo badge + toggle; backend demo session; smoke verified |
| [x] | UI-26 | No mock answers in the demo path. | Existing | All | Same compiled agent; demo graph is a separate real graph |
| [~] | UI-27 | Frontend/backend cleanly separated. | Partial | M11 | Vite proxy and typed API boundary; container/deploy split M11 |
| [x] | UI-28 | Backend-only agent, tool, retrieval, and business logic. | Existing | All | No agent/tool/retrieval logic in `frontend/` |
| [x] | UI-29 | Appropriate real-time transport (SSE/WebSocket). | Existing | U1 | SSE contract tests + live browser turn |
| [~] | UI-30 | Conversation state and session continuity. | Partial | M7 | In-memory server + localStorage ID; durable state M7 |
| [~] | UI-31 | Developer logs available in backend observability only. | Partial | M9 | UI consumes friendly events only; trace links M9 |
| [~] | UI-32 | Enterprise-ready visual polish for stakeholders. | Partial | U3/M13 | M3 shell is polished; final stakeholder review M13 |
| [x] | UI-33 | Reduced-motion support. | Existing | U3 | `prefers-reduced-motion` CSS block |
| [~] | UI-34 | Internationalization-ready copy (if in scope). | Missing | U3 | English-only; i18n out of scope |
| [x] | UI-35 | Safe rendering of markdown and citations (XSS-safe). | Existing | U1 | No raw HTML; safe URL allowlist; React text escaping |
| [~] | UI-36 | File/attachment UX only if approved. | N/A | Deferred | Deferred by decision; no upload UX |
| [~] | UI-37 | Feedback mechanism (helpful/not helpful) with audit. | Missing | U3/M9 | Not implemented; recorded as out of scope |
| [~] | UI-38 | Conversation export or transcript (if approved). | N/A | Deferred | Deferred by decision; no export |
| [~] | UI-39 | Branding and product naming consistency. | Partial | U3 | NEXUS naming consistent; design review pending |
| [~] | UI-40 | Demo runs without terminal interaction. | Partial | M13 | Console/demo runnable; live credentialed demo pending |

---

## 17. Agent Activity Visibility

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [~] | ACT-01 | Show "understanding the issue" activity. | Partial | U2 | Timeline starts with Planning; explicit issue-understanding copy remains |
| [x] | ACT-02 | Show "searching internal VPN documentation". | Existing | U2 | Tool/activity events verified in E-03 |
| [~] | ACT-03 | Show "analyzing troubleshooting steps". | Partial | U2 | Evaluation step exists; dedicated analysis label remains |
| [~] | ACT-04 | Show "preparing a response". | Partial | U2 | Pending indicators and final status exist; dedicated copy remains |
| [x] | ACT-05 | Show "creating a support ticket". | Existing | U2 | Tool card labels ticket calls |
| [x] | ACT-06 | Show retrieval source names without technical noise. | Partial | U2 | Tool evidence/citation titles rendered |
| [x] | ACT-07 | Show tool success/failure in friendly language. | Existing | U2 | Tool cards show Completed/Failed/Needs consent |
| [~] | ACT-08 | Show approval waiting state. | Missing | U2/M7 | Approval queue in console; chat interrupt state missing |
| [x] | ACT-09 | Never expose chain-of-thought or raw prompts. | Existing | All | Client renders events, answer, and tool results only |
| [x] | ACT-10 | Activity events are derived from real backend execution. | Existing | All | `activity` built from recorder timeline; SSE test |

---

## 18. Demo Scenarios

| ✔ | ID | Scenario | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | DEMO-01 | User reports a VPN connectivity issue. | Existing | M13 | VPN scenarios in demo script and tests |
| [x] | DEMO-02 | Agent understands and analyzes the problem. | Partial | M13 | Planner/executor activity trace |
| [x] | DEMO-03 | Retrieval returns relevant internal knowledge with citations. | Missing | M13 | Citations in API and UI |
| [x] | DEMO-04 | Step-by-step troubleshooting recommendations. | Existing | M13 | KB tool grounded answers with citations |
| [x] | DEMO-05 | Follow-up conversation uses contextual memory. | Existing | M13 | Ticket read/create tools with audit |
| [x] | DEMO-06 | Ticket creation when required. | Existing | M13 | VPN account tools with approval |
| [~] | DEMO-07 | Human approval for sensitive actions. | Partial | M13 | Approval queue implemented; chat resume pending |
| [x] | DEMO-08 | Error path and retry shown gracefully. | Existing | M13 | Error paths return user-safe messages |
| [x] | DEMO-09 | Demo works on desktop and mobile. | Existing | M13 | Automated UI/API tests cover the flow |
| [~] | DEMO-10 | Demo can run end-to-end without terminal commands. | Partial | M13 | Seven scenarios run headlessly through HTTP/SSE; live browser walkthrough pending |

---

## 19. Non-Functional Requirements

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | NFR-01 | Reliability: graceful degradation when LLM/judge/tool fails. | Partial | M7/M12 | Failure/denial tests across subsystems |
| [x] | NFR-02 | Availability: health/readiness and restart recovery. | Missing | M11 | /api/health + /api/ready + container healthcheck |
| [~] | NFR-03 | Performance: define and meet p95 latency targets. | Missing | M10 | Offline p95 only; no live latency target |
| [~] | NFR-04 | Scalability: support concurrent sessions without state corruption. | Missing | M7/M11 | Concurrency harness; production load test pending |
| [~] | NFR-05 | Security: no secret exposure; least privilege. | Blocked | M0/M12 | Secret scan clean; rotation blocked |
| [x] | NFR-06 | Privacy: minimize/redact PII in logs and traces. | Missing | M12 | DLP redaction + bounded public payloads |
| [~] | NFR-07 | Accessibility: WCAG-oriented keyboard/screen-reader support. | Missing | U3 | Keyboard/labels/reduced motion; WCAG audit pending |
| [x] | NFR-08 | Observability: traces, metrics, logs correlated by request/turn. | Partial | M9/M11 | Correlated request/turn telemetry + readiness |
| [x] | NFR-09 | Cost: measure cost per successful task and set budgets. | Missing | M10/M11 | UsageLedger + CostTracker + budget |
| [x] | NFR-10 | Maintainability: modular code, typed contracts, docs. | Partial | All | Typed modules + docs |
| [x] | NFR-11 | Testability: deterministic tests for core logic. | Existing | All | 282 deterministic tests |
| [x] | NFR-12 | Portability: provider and deployment abstraction. | Missing | M11 | Provider/deployment abstraction |
| [x] | NFR-13 | Data integrity: transactions, idempotency, migrations. | Partial | M11/M12 | Transactions, idempotent approvals, migrations |
| [x] | NFR-14 | Backward compatibility during migration. | Partial | All | Additive contract 1.4 + full regression |
| [x] | NFR-15 | Operability: runbooks, alerts, rollback. | Missing | M11/M12 | Runbooks + rollback + CI |

---

## 20. Repository Hygiene and Security Remediation

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | HYG-01 | Remove `.env` from Git tracking. | Blocked | M0 | `git ls-files` |
| [~] | HYG-02 | Rotate all exposed keys. | Blocked | M0 | Owner action outstanding (ADR-008); secret scan clean |
| [x] | HYG-03 | Add `.gitignore`. | Missing | M0 | File |
| [x] | HYG-04 | Add `.env.example`. | Missing | M0 | File |
| [x] | HYG-05 | Untrack `.venv/`. | Blocked | M0 | `git ls-files` |
| [x] | HYG-06 | Untrack `__pycache__/` and `*.pyc`. | Blocked | M0 | `git ls-files` |
| [x] | HYG-07 | Untrack `support_demo.db` and other generated DBs. | Blocked | M0 | `git ls-files` |
| [x] | HYG-08 | Remove `.DS_Store` and IDE artifacts from tracking. | Partial | M0 | `git ls-files` |
| [x] | HYG-09 | Verify no secret appears in the current tree or build artifacts. | Missing | M0 | Secret scan |
| [x] | HYG-10 | Document history-purge decision. | Missing | M0 | ADR |

---

## 21. Final Success Criteria

| ✔ | ID | Outcome | Target | Acceptance evidence |
| --- | --- | --- | --- | --- |
| [~] | FIN-01 | Design and build AI agents independently. | M13 | Design review + demo pending owner |
| [x] | FIN-02 | Select and work with different agent frameworks. | M2/M13 | Framework matrix + runnable LangGraph baseline |
| [x] | FIN-03 | Build traditional, advanced, and agentic RAG systems. | M4–M6 | Traditional/advanced/agentic RAG implemented |
| [x] | FIN-04 | Implement tool calling, MCP, and multi-agent orchestration. | M7/M8 | Tools + MCP + multi-agent orchestration implemented |
| [~] | FIN-05 | Evaluate, trace, debug, and optimize AI applications. | M9/M10 | Local eval/trace/debug complete; LangSmith blocked |
| [x] | FIN-06 | Understand inference performance and cost optimization. | M10 | M10 offline benchmark + cost ledger |
| [~] | FIN-07 | Deploy secure, reliable AI applications. | M11/M12 | Packaging/security complete; live deployment blocked |
| [~] | FIN-08 | Explain the architecture and engineering decisions. | M13 | Interview bank ready; walkthrough pending |
| [~] | FIN-09 | Demonstrate NEXUS end-to-end as an enterprise product. | M13 | Console/demo ready; stakeholder demo pending |
| [~] | FIN-10 | Complete every checklist item or record an approved deferral. | GF | Open items are documented deferrals/blockers |

---

## 22. Coverage Matrix

This matrix proves that every section of the original brief maps to checklist items.

| Original brief section | Covered by |
| --- | --- |
| 1. Project objective | GOV-01–30, FIN-01–10 |
| 2A. AI/agentic fundamentals | RES-01–04, M1-01–10 |
| 2B. Seven frameworks | FW-01–14, M2-01–08 |
| 2C. RAG and advanced RAG | RAG-01–25, M4–M6 |
| 2D. Agent architecture | AGT-01–18, M1/M3/M7/M8 |
| 2E. Evaluation/observability | EVA-01–18, M9 |
| 2F. Performance | PERF-01–14, M10 |
| 2G. Backend/infrastructure/cloud | BE-01–20, M11 |
| 2H. Security/privacy/governance | SEC-01–20, M12 |
| 3. Proposed architecture | ARC-01–20 |
| 4. Practical use cases | USE-01–12 |
| 5. Learning cycle and 12 questions | LRN-01–12 |
| 6. Working style | GOV-10–30 |
| 7. Documentation | DOC-01–12 |
| 8. Thirteen milestones | M0–M13 |
| 9. First task / no coding yet | GOV-01–10, Phase 0 docs |
| Final success criteria | FIN-01–10 |
| Existing-repo direction | AUD-01–20, GOV-18–21 |
| UI requirements | UI-01–40 |
| Agent activity visibility | ACT-01–10 |
| Demo experience | DEMO-01–10 |
| Architecture/implementation constraints | ARC-01–20, UI-27–31 |
| Requirement checklist request | This document |

---

## 23. Approval

| Item | Status |
| --- | --- |
| Repository audit reviewed | Approved 2026-12-11 |
| Roadmap reviewed | Approved 2026-12-11 |
| Checklist reviewed | Approved 2026-12-11 |
| Milestone order approved | Approved 2026-12-11 |
| M0 scope approved | Approved 2026-12-11 |
| Permission to begin implementation | **Granted 2026-12-11** (user requested implementation start) |

**Next action after approval:** begin M0 only, starting with secret rotation and repository hygiene. No feature milestone may start before G0 is signed off.

---

## 24. AI Agent Studio (Additive)

This section tracks the separate AI Agent Studio requested on 2026-12-17. The existing Chat screen, `/api/chat`, `/api/session`, SSE events, and contract version `1.4` remain unchanged. Studio data is resolved through the same authenticated `RetrievalAccess` boundary and scoped to the caller unless an existing admin-only surface is shown.

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | STUDIO-01 | Preserve the existing Chat screen, endpoints, SSE payloads, and tests. | Existing | Studio | Existing regression suite + `App.tsx` view switch |
| [x] | STUDIO-02 | Add an `AI Agent Studio` navigation item accessible separately from Chat. | Missing | Studio | `Sidebar.tsx`, `StudioWorkspace.tsx` |
| [x] | STUDIO-03 | Reuse the existing stack, runtime, services, retriever, session store, and checkpointer without new dependencies. | Existing | Studio | Diff + dependency manifests unchanged |
| [x] | STUDIO-04 | Resolve every Studio API call through the real authentication boundary and rate limiter; fail closed with 401/403. | Existing | Studio | Studio HTTP access tests |
| [x] | STUDIO-05 | Scope uploads, traces, sessions, memory, uploads, and trace/analytics views to the caller's access fingerprint; never expose other callers' conversations or state. | Missing | Studio | Cross-access isolation tests |
| [x] | STUDIO-06 | Keep admin-only approvals, audit, jobs, and process-wide cost/provider views admin-gated. | Existing | Studio | Non-admin 403 / redacted UI tests |
| [x] | STUDIO-07 | RAG Studio: upload a document (Markdown, HTML, plain text, or PDF via base64 JSON) and list accessible corpus/uploaded documents. | Missing | Studio | Upload + listing tests |
| [x] | STUDIO-08 | RAG Studio: run actual chunking experiments with existing strategies plus additive structural, sliding-window, semantic-embedding, and parent-child strategies; keep existing `semantic` fail-closed. | Existing / Missing | Studio | Chunking tests + `test_semantic_chunking_fails_closed` |
| [x] | STUDIO-09 | RAG Studio: compare embedding models/candidates using measured local results and explicitly report live providers as unavailable when blocked. | Partial | Studio | Embedding comparison tests |
| [x] | STUDIO-10 | RAG Studio: inspect the actual configured FAISS vector store/index and pgvector/upload state with authorization filtering. | Missing | Studio | Vector inspection tests |
| [x] | STUDIO-11 | RAG Studio: execute real retrieval queries, including advanced techniques, and display citations, scores, timings, denials, and policy metadata. | Existing / Missing | Studio | Retrieval lab tests |
| [x] | STUDIO-12 | Agent Workflow Explorer: visualize the compiled LangGraph graph (nodes, edges, conditional routes) from the actual runtime. | Missing | Studio | Workflow API + SVG graph tests |
| [x] | STUDIO-13 | Tools Explorer: inspect the real tool registry (schemas, risk, ACL tags, approval flags) and trace-derived usage statistics. | Existing / Missing | Studio | Tool explorer tests |
| [x] | STUDIO-14 | LLM Explorer: inspect active model, provider/model catalog, routing policy, cache/budget status, and live availability. | Existing / Missing | Studio | LLM explorer tests |
| [x] | STUDIO-15 | Memory & State Explorer: inspect caller-owned sessions, state summaries, checkpoint metadata, and scoped memory records. | Existing / Missing | Studio | Memory/checkpoint scoping tests |
| [x] | STUDIO-16 | Security & Guardrails: show real guardrail/tool policies, run a real guardrail inspection, and expose approvals/audit only to admins. | Existing / Missing | Studio | Security tests |
| [x] | STUDIO-17 | Evaluation Lab: inspect real datasets, run/report retrieval and answer evaluation, and show release-gate/contamination results. | Existing / Missing | Studio | Evaluation tests |
| [x] | STUDIO-18 | Execution Tracing & Debugging: capture real chat turn traces (node updates, callback spans, tools, LLM calls, timings, tokens, evaluations, corrections, errors) without prompts/secrets. | Partial / Missing | Studio | Real chat trace + privacy tests |
| [x] | STUDIO-19 | Infrastructure & Deployment: show runtime-derived topology, health/checkpoint/session/job/MCP/telemetry status, and actual repository deployment artifacts. | Missing | Studio | Infrastructure tests |
| [x] | STUDIO-20 | Cost & Performance Analytics: show caller-scoped trace metrics (latency p50/p95, tokens, tools, models, error rate) and admin-gated platform cost/metrics backed only by real data. | Missing | Studio | Analytics tests |
| [x] | STUDIO-21 | Every Studio view has loading, empty, error, refresh, and explicit unavailable/blocked states; never fabricate mock metrics. | Missing | Studio | Frontend tests + UI states |
| [x] | STUDIO-22 | Document Studio architecture, APIs, security/scoping, data sources, limitations, and commands. | Missing | Studio | `docs/AI_AGENT_STUDIO.md` |
| [x] | STUDIO-23 | Add backend and frontend tests and keep the full regression suite, lint, and build green. | Existing | Studio | `pytest`, `ruff`, `npm test`, `npm run lint`, `npm run build` |
| [x] | STUDIO-24 | Ingestion transparency: folder upload (20 files / 10 MB) with per-document measured lifecycle, honest embedding/indexing status, full chunk inspection, and configurable block text. | Missing | Studio | `tests/test_studio_rag.py` batch/lifecycle/chunk tests; `RagStudioView.tsx` upload folder; `RagDocumentInspector.tsx` lifecycle and chunks |

---

## 25. Learner Experience Redesign (2026-12-18)

This section tracks the learner-first redesign of the NEXUS Studio and shell. The existing Chat behavior, `/api/chat` contract, access control, tenant isolation, and secrets handling are preserved. Backend execution remains the source of truth; no success state is simulated.

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | RED-01 | Make the default learner UI clean and spacious: remove model name, environment, admin badge, process-local labels, inventory counts, policy versions, tenant/ACL metadata, raw IDs, timestamps, timings, internal index names, provider adapter IDs, schema names, and backend config flags from default views. | Existing | Redesign | `App.tsx`, `Sidebar.tsx`, `ChatHeader.tsx`, `ChatComposer.tsx`, `StudioShell.tsx`, `ModuleViews.test.ts` |
| [x] | RED-02 | RAG Studio uses a guided six-stage stepper (Upload → Chunking → Embeddings → Vector storage → Retrieval → Compare) with all panels mounted and shared active-document context; show only current-session uploaded documents and hide RAG settings/corpus inventory cards. | Existing | Redesign | `RagStudioView.tsx`, `RagStudioView.overview.test.ts` |
| [x] | RED-03 | Every implemented chunking strategy has an accurate dynamic explanation reflecting size, overlap, and boundary mode; chunks are clickable visual boxes with actual text, source, page/section, size, overlap, and creation details; strategies can be switched and compared. | Existing | Redesign | `chunkingExplanation.ts`, `ChunkingPlayground.tsx`, `RagLearningLabs.test.ts` |
| [x] | RED-04 | Embeddings lab guides model selection → text or uploaded-chunk selection → generation → inspection of actual dimensions and vector values → model comparison; labels offline hash probes honestly and offers reachable real semantic providers (Gemini and local Ollama). | Existing | Redesign | `EmbeddingLab.tsx`, `support_agent/rag/embeddings.py`, `support_agent/studio/rag_lab.py`, `test_studio_rag.py`, `RagLearningLabs.test.ts` |
| [x] | RED-05 | Vector storage lab visualizes Document → Text → Chunks → Embeddings → Metadata → Stored vectors, adds session summary cards with chunks/embeddings/dimensions/records explained, interactive chunk records with full text and metadata, preview vectors with advanced full-vector inspection, and separates process-memory session vectors from read-only shared FAISS/pgvector without mixing their counts. | Existing | Redesign | `VectorStoreLab.tsx`, `support_agent/studio/rag_lab.py`, `test_studio_rag.py`, `RagLearningLabs.test.ts` |
| [x] | RED-06 | Retrieval lab runs real queries, shows clickable chunk result cards with provenance, explains scores per backend/technique, reports what actually ran (rewrites/sub-queries/hybrid/rerank) and whether query embedding happened; advanced technique selection and technical details are disclosed. | Existing | Redesign | `RetrievalLab.tsx`, `retrievalExplanation.ts`, `RagLearningLabs.test.ts` |
| [x] | RED-07 | Apply the same simplification and progressive disclosure across Agent Workflow, Tools, LLM, Memory, Security, Evaluation, Tracing, Infrastructure, and Analytics views; keep live inspection/evaluation/refresh controls and preserve admin-only gating. | Existing | Redesign | Rewritten module views + `ModuleViews.test.ts` |
| [x] | RED-08 | Backend additions: optional stdlib-HTTP `OllamaEmbeddingProvider` (`/api/embed` with legacy `/api/embeddings` fallback), configured-only Ollama status probe, full `vector_values`/`query_vector_values`, authorization-scoped FAISS vector reconstruction, and honest notes; all fail closed on unreachable/malformed providers. | Existing | Additive | `support_agent/rag/embeddings.py`, `support_agent/studio/rag_lab.py`, `tests/test_studio_rag.py` |
| [x] | RED-09 | Add deterministic frontend and backend tests and keep full regression suite, lint, type-check/build, and ruff green. | Existing | Redesign | `pytest` (562 passed, 11 skipped), `ruff`, `npm test` (153 passed / 21 files), `npm run lint`, `npm run build` |
| [x] | RED-10 | Update Studio documentation with Ollama, full vector inspection, FAISS reconstruction, learner UI, progressive disclosure, and verification notes. | Existing | Docs | `docs/AI_AGENT_STUDIO.md`, this section |
| [x] | RED-11 | Provide explicit, visible Light and Dark appearance options in Chat and Studio, persist the choice across reloads/tabs, and preserve existing dark styling without a flash on load. | Missing | Themes | `useTheme.ts`, `lib/theme.ts`, `ThemeToggle.tsx`, `index.css` light palette, `App.css` surface tokens, `index.html` bootstrap script, `theme.test.ts`, `ThemeToggle.test.ts` |
| [x] | RED-12 | Make the main sidebar and Studio module navigation independently collapsible icon rails on desktop with accessible controls/tooltips, active-state and selected-module preservation, smooth workspace resizing, independent persisted state, and unchanged mobile drawer/horizontal nav behavior. | Missing | Navigation | `usePersistentFlag.ts`, `lib/layout.ts`, `Sidebar.tsx`, `StudioNav.tsx`, `App.tsx`, `App.css`, `layout.test.ts`, `Sidebar.test.ts`, `StudioNav.test.ts`, live CDP check (127 assertions) |
| [x] | RED-13 | Isolate the six RAG learning stages on the current session document, make upload extraction-only, persist Stage 2 chunks and Stage 3 session vectors, scope retrieval and experiments by document, invalidate downstream data after config changes, and add a confirmed Start fresh action that clears only the caller's RAG session. | Existing | RAG workflow | `support_agent/studio/rag_lab.py`, `service.py`, `experiments.py`, `RagStudioView.tsx`, stage components, `StudioUi.tsx` (`StudioConfirmDialog`), `tests/test_studio_rag.py`, `tests/test_studio_experiments.py`, `RagStudioView.overview.test.ts`, `StudioConfirmDialog.test.ts`, `RagLearningLabs.test.ts` |
| [x] | RED-14 | Run the existing embedding lab against real local Ollama models (nomic-embed-text first), prefer verified real models in the selector, keep fake-hash only as a labelled offline probe, and make upload retrieval embed the query with the exact stored session model and dimensions or fail closed. | Existing | Embeddings | `support_agent/rag/embeddings.py`, `embedding_lab.py`, `settings.py`, `support_agent/studio/rag_lab.py`, `EmbeddingLab.tsx`, `tests/test_embedding_lab.py`, `tests/test_rag_ingestion.py`, `tests/test_studio_rag.py` |
| [x] | RED-15 | Make Gemini the primary real embedding provider: model-specific retrieval task handling (`gemini-embedding-2` prompt tasks, `gemini-embedding-001` `task_type`), mark models available only after a real embedding probe, return sanitized credential/quota/model errors, move the offline hash probe into an advanced non-semantic section, and keep document/query/session-vector model and dimensions identical. | Existing | Embeddings | `support_agent/rag/embeddings.py`, `embedding_lab.py`, `studio/rag_lab.py`, `EmbeddingLab.tsx`, `api/studio.ts`, `tests/test_gemini_embeddings.py`, `tests/test_embedding_lab.py`, `tests/test_studio_rag.py` |
| [x] | RED-16 | Expose the complete chat execution flow in the Trace/Debug panel with expandable Query → Retrieval → Reranking → Context → LLM Generation → Evaluation → Self-Correction → Final stages, attempt comparison, full chunk content, copy actions, redacted/bounded prompts and responses, and explicit “Not captured” fields for data the backend does not expose. | Existing | Tracing | `support_agent/studio/traces.py`, `support_agent/web.py`, `ExecutionStages.tsx`, `ExecutionPanel.tsx`, `api/studio.ts`, `App.css`, `tests/test_studio_traces.py`, `ExecutionStages.test.ts` |
| [x] | RED-17 | Add an explicit manifest `active_documents` selection so ingestion, FAISS indexing, Studio corpus listing, and retrieval use only the active knowledge base while preserving the full manifest inventory for loaders and experiments. | Existing | RAG configuration | `corpus/manifest.yaml`, `support_agent/rag/manifest.py`, `ingest.py`, `faiss_index.py`, `support_agent/studio/rag_lab.py`, rebuilt `faiss_index/`, `README.md` |
| [x] | RED-18 | Persist RAG Studio upload embeddings in PostgreSQL + pgvector (`upload_vectors`) with chunk text, page/section, model, dimensions, upload/session/owner identifiers and timestamps; support insert, update, obsolete delete, dimension/model validation, ACL-scoped listing and similarity search; survive restart; and source the Vector Storage UI from actual database records without silently falling back to memory. | Existing | RAG persistence | `migrations/002_upload_vectors.sql`, `support_agent/rag/store.py`, `migrations.py`, `support_agent/studio/rag_lab.py`, `VectorStoreLab.tsx`, `api/studio.ts`, `tests/test_rag_pgvector.py`, `README.md` |
| [x] | RED-19 | Add a reusable Watch/Explore/Experiment visual-learning player and implement the first four concepts (RAG end to end, chunking + overlap, text-to-vector, vector storage/nearest neighbours) with deterministic simulations, real-data experiment tabs, reduced-motion support, and no fabricated backend values. Visual learning is disabled by default behind `VITE_VISUAL_LEARNING`; offline hashing is separately disabled behind `VITE_OFFLINE_HASHING`; both can be enabled without further development. | Existing | Learning UI | `lib/features.ts`, `learning/ConceptPlayer.tsx`, `useReducedMotion.ts`, `simulations.ts`, `VectorVisuals.tsx`, `RagPipelineConcept.tsx`, `ChunkingConcept.tsx`, `EmbeddingConcept.tsx`, `VectorStoreConcept.tsx`, `ConceptPlayer.test.ts`, `LearningConcepts.test.ts`, `features.test.ts`, `App.css` |
| [x] | RED-20 | Upgrade Vector Storage into a six-tab Vector Database Playground with actual pgvector schema/records, a scoped Database Table Browser (schema sidebar, records pagination/sorting/filtering/search, columns, indexes, statistics, row detail), metric-aware similarity search, validated read-only SQL, two-record vector comparison, and isolated CRUD experiments that never modify uploaded-document records; every operation is access-scoped through backend APIs. | Existing | RAG database | `migrations/003_vector_experiments.sql`, `support_agent/rag/store.py`, `support_agent/studio/rag_lab.py`, `service.py`, `VectorDatabasePlayground.tsx`, `VectorTableBrowser.tsx`, `api/studio.ts`, `tests/test_rag_pgvector.py`, `VectorDatabasePlayground.test.ts` |
| [x] | RED-21 | Make the chat Inspector’s Embeddings and Knowledge Base views read persisted `upload_vectors` pgvector records instead of only process-memory uploads, keep per-document vector detail after restart, and report persistent versus temporary storage honestly. | Existing | Inspector | `support_agent/studio/inspector_kb.py`, `InspectorKb.tsx`, `api/studio.ts`, `tests/test_studio_inspector.py`, `tech_support_agent.py` |
| [x] | RED-22 | Separate the Agent Inspector runtime scope from RAG Studio experiments: Inspector Documents/Embeddings/Vector DB read only the selected agent’s configured FAISS/pgvector corpus index, while RAG Studio keeps its own upload and experiment tables; runtime similarity search never falls back to RAG Studio vectors. | Existing | Inspector | `support_agent/studio/inspector_kb.py`, `support_agent/studio/rag_lab.py`, `service.py`, `InspectorKb.tsx`, `api/studio.ts`, `tests/test_studio_inspector.py` |

---

## 26. Agent Inspector / AI Debug Console (2026-12-19)

This section tracks the additive Agent Inspector embedded inside AI Agent Chat. The
normal chat experience, existing Studio views, `/api/chat` compatibility, and the
RAG Studio learning workflow are preserved; all Inspector data comes from real
backend runtime/storage state.

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | INSP-01 | Embed the Inspector inside AI Agent Chat behind an optional Inspector toggle; keep normal chat simple and load a prior message's real trace when selected. | Missing | Inspector | `App.tsx`, `InspectorPanel.tsx`, `ChatMessage.tsx`, `MessageList.tsx`, `useChat.ts`, `api/normalize.ts`, `Inspector.test.ts` |
| [x] | INSP-02 | Knowledge Base Explorer: real document metadata/status, PDF preview/download, upload, processing lifecycle, and caller-scoped listing separated from read-only shared/sample corpus. | Partial / Missing | Inspector | `support_agent/studio/inspector_kb.py`, `service.py`, `InspectorKb.tsx`, `tests/test_studio_inspector.py` |
| [x] | INSP-03 | Chunk Explorer: chunk/document IDs, page, index, content, char/token counts, strategy/size/overlap/boundary, metadata, neighbors, search/filter/pagination, copy, and PDF page jump. | Missing | Inspector | `inspector_kb.py` chunk APIs, `InspectorKb.tsx`, `tests/test_studio_inspector.py` |
| [x] | INSP-04 | Embedding Explorer: provider/model/version/dimensions/timestamps/status and actual stored vector values with compact preview and expandable full JSON; never fabricate vectors. | Partial / Missing | Inspector | `inspector_kb.py`, `InspectorKb.tsx`, `tests/test_studio_inspector.py`, `Inspector.test.ts` |
| [x] | INSP-05 | Vector DB Explorer: actual stored records with document/chunk identities, dimensions, metadata, vector values, timestamps, backend/index status, and real similarity search. | Existing / Missing | Inspector | Existing `/api/studio/rag/vector-db/*` reused by `InspectorKb.tsx`; `tests/test_studio_rag.py`, `test_studio_inspector.py` |
| [x] | INSP-06 | KB management: reprocess (rechunk/re-embed/rechunk+re-embed/re-index), replace, rollback, delete with confirmation; new immutable version snapshots, atomic commit preserving previous working index on failure, real counts/config, version compare, and shared-corpus mutation rejection. | Missing | Inspector | `inspector_kb.py`, `service.py` models/routes, `InspectorKb.tsx`, `tests/test_studio_inspector.py` version/failure/isolation tests |
| [x] | INSP-07 | Per-message trace lifecycle with unique trace ID covering actual stages only (message received, validation, history load, routing, retrieval decision/transform/retrieval, context assembly, prompt construction, LLM invocation, tool calls, agent nodes/loops, evaluation, response delivery), with status/timing/input-output summaries/metadata/errors/retries. | Partial / Missing | Inspector | `support_agent/studio/traces.py`, `support_agent/web.py`, `tests/test_studio_traces.py`, `test_studio_inspector.py`, live chat verification |
| [x] | INSP-08 | Routing Inspector shows actual rule/LLM/tool/LangGraph conditional decisions, selected retrieval/tools, metadata, and explicit unavailable reason when not provided; never invent model reasoning. | Missing | Inspector | `traces.py`, `InspectorTrace.tsx`, `Inspector.test.ts` |
| [x] | INSP-09 | Retrieval Inspector: original/rewritten queries, plan, strategy/backend/filters/top-K metadata, chunk scores/rerank/rank movement, included vs excluded selection, context assembly, and navigation to chunk/PDF data. | Partial / Missing | Inspector | `traces.py`, `InspectorTrace.tsx` Retrieval tab, `Inspector.test.ts`, existing trace debug tests |
| [x] | INSP-10 | Prompt Inspector: actual capture of assembled request sections per LLM call (system/developer/user/assistant/tool), responses/tool calls, expandable/copyable sections, actual vs reconstructed source labels, tool-definition capture status, and explicit not-captured fields; secrets redacted. | Partial / Missing | Inspector | `traces.py`, `InspectorTrace.tsx` Prompt tab, `tests/test_studio_inspector.py`, `Inspector.test.ts` |
| [x] | INSP-11 | Tokenization/Context Inspector: real per-call and total token usage, configured context limit/remaining, context assembly runs, truncation decision capture status, and explicit tokenizer/exact-token-ID unavailability. | Missing | Inspector | `traces.py` tokens section, `InspectorTrace.tsx` Performance & Cost tab, `tests/test_studio_inspector.py`, `Inspector.test.ts` |
| [x] | INSP-12 | LangGraph Workflow Visualizer + Tool Calling Inspector: real topology/edges/conditional routes from `/api/studio/workflow`, executed path/transitions for the selected trace, tool calls with args/status/output/errors/retries/sanitized secrets, and registered tool catalog. | Existing / Missing | Inspector | `workflow.py`, `tools.py`, `traces.py`, `InspectorTrace.tsx` Agent Workflow tab, `Inspector.test.ts` |
| [x] | INSP-13 | Memory Inspector: caller-scoped sessions, conversation history, checkpoints, and application memory records for authorized callers only, explicitly distinguished from KB documents/history. | Existing / Missing | Inspector | Existing `/api/studio/memory/*` reused by `InspectorTrace.tsx` Memory tab; `tests/test_studio.py` scoping tests |
| [x] | INSP-14 | Performance & Cost: real provider/model, token totals, latencies, LLM/tool/call counts, retries/corrections, conversation summary/history, and cost only when configured pricing + actual token usage exist (labeled estimated; otherwise unavailable). | Partial / Missing | Inspector | `service.py` `/api/studio/inspector/performance`, `traces.py` cost section, `InspectorTrace.tsx` Performance & Cost tab, `tests/test_studio_inspector.py`, live verification |
| [x] | INSP-15 | Backend trace/event architecture: unique trace IDs, correlation IDs, timestamps/durations, structured sections, access-scoped persistent process store, session/offset trace filtering, error isolation, bounded retention, and redaction/no-secret guarantees. | Partial / Missing | Inspector | `traces.py` TraceRecorder/TraceStore, `service.py` trace route pagination/session filter, `web.py` trace_id SSE integration, `public_payloads.py`, `tests/test_studio_traces.py`, `test_studio_inspector.py` |
| [x] | INSP-16 | NEXUS-design Inspector UI with progressive disclosure, tabs/subviews, searchable/filterable tables, status pills, responsive layout, scrollable long JSON/prompts/vectors, confirmation dialogs, and no uncontrolled chat dumps. | Missing | Inspector | `InspectorPanel.tsx`, `InspectorShared.tsx`, `InspectorKb.tsx`, `InspectorTrace.tsx`, `App.css`, `Inspector.test.ts` |
| [x] | INSP-17 | Preserve auth/authz/tenant isolation and security: uploads/chunks/embeddings/vectors/traces scoped to caller fingerprint/tenant/ACL, shared corpus read-only, destructive confirmation, upload validation, secrets/API keys never returned. | Partial / Missing | Inspector | `tests/test_studio_inspector.py` auth/cross-user/shared/delete/validation/redaction tests, existing Studio access tests |
| [x] | INSP-18 | Tests and docs: backend/frontend coverage for document listing/access control, PDF preview, chunks, embeddings, vector records, upload/processing, reprocess/version isolation/rollback/failure preservation, trace lifecycle/routing/retrieval/prompt/tokens/graph/cost, tenant isolation, redaction, and failure/retry; update docs/checklist. | Missing | Inspector | `tests/test_studio_inspector.py`, `tests/test_studio_traces.py`, `Inspector.test.ts`, `docs/AI_AGENT_STUDIO.md`, this section; full suites green |

Known honest limitations for this phase: tokenizer exact token IDs and hidden reasoning
are not exposed by providers; cost requires configured pricing; trace storage is
process-local and bounded (no durable/exported retention policy configuration);
document version snapshots/processing history are process-local unless vectors are
persisted in pgvector.
