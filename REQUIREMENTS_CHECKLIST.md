# NEXUS Requirements Checklist

- **Version:** 1.2 (M4 implementation + G4 P0-1 remediation evidence)
- **Date:** 2026-12-12
- **Scope:** every requirement in the NEXUS specification, from governance through final benchmarking
- **Implementation status:** **in progress** — M3 approved at G3 on 2026-12-12; M4 implemented and offline-validated, with live E-04/E-05/E-06 blocked on key rotation; G4 P0-1 FAISS metadata remediation complete and awaiting owner review; G4 review pending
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
| [ ] | GOV-12 | Do not start the next milestone without confirmation. | Missing | All | Approval recorded per gate |
| [ ] | GOV-13 | Explain the concept before implementing it. | Partial | All | Concept card + walkthrough linked in `HANDS_ON.md` |
| [ ] | GOV-14 | Explain important code and architecture decisions. | Partial | All | ADR / decision log entries |
| [ ] | GOV-15 | Give the user opportunities to inspect and modify code. | Missing | All | Review checkpoint in each milestone |
| [ ] | GOV-16 | Ask the user to run experiments and examine results. | Missing | M4+ | Experiment handoff in `EXPERIMENTS.md` |
| [ ] | GOV-17 | Explain failures and debugging steps. | Partial | All | Entries in `DEBUGGING.md` |
| [ ] | GOV-18 | Keep implementation modular and reusable. | Partial | All | Module boundaries and import checks |
| [ ] | GOV-19 | Reuse existing code where appropriate; avoid unnecessary rewrites. | Existing | All | Migration notes; preserved tests |
| [ ] | GOV-20 | Preserve working functionality and backward compatibility where practical. | Existing | All | Regression suite stays green |
| [ ] | GOV-21 | Build a migration plan before significant architecture changes. | Missing | M4/M7/M11 | ADR + phased migration checklist |
| [ ] | GOV-22 | Do not silently skip topics or advanced material. | Missing | All | Coverage matrix complete; deferrals approved |
| [ ] | GOV-23 | Do not assume working code means the concept is understood. | Missing | All | Explanation, quiz, and experiment evidence |
| [ ] | GOV-24 | Maintain all eight required documents throughout the project. | Partial | All | `PROGRESS.md` document health table |
| [ ] | GOV-25 | Record completed topics with explanation, implementation reference, results, and findings. | Partial | All | Per-topic completion record |
| [ ] | GOV-26 | Use the VPN/IT support domain as the primary use case. | Existing | All | Features and evals use VPN scenarios |
| [ ] | GOV-27 | Keep backend logic, tools, retrieval, and secrets out of the frontend. | Partial | All | Security review + bundle scan |
| [ ] | GOV-28 | Keep developer logs in backend observability, not the user UI. | Partial | All | UI review + trace links |
| [ ] | GOV-29 | Record all scope changes with rationale and approval. | Missing | All | Change log in `PROGRESS.md` |
| [ ] | GOV-30 | Stop and request approval at every gate. | Missing | All | Gate sign-off records |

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
| [ ] | AUD-16 | Confirm LangSmith tracing with a real key and project. | Missing | M0/M9 | Deferred to M9; no LangSmith key configured |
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
| [ ] | RES-03 | Complete structured notes for the Agentic AI course. | Missing | M1 | `CONCEPTS.md` cards + notes |
| [ ] | RES-04 | Complete the selected LangChain Academy modules. | Missing | M2 | Notes + framework comparison |
| [ ] | RES-05 | Study Stanford CS329Z for advanced RAG/agents. | Missing | M4/M6 | Notes and experiment links |
| [ ] | RES-06 | Study UNRAG for RAG patterns. | Missing | M4/M5 | Technique comparison table |
| [ ] | RES-07 | Study Microsoft Agentic RAG guidance. | Missing | M6 | Agentic RAG design review |
| [ ] | RES-08 | Study all seven framework documentations. | Missing | M2 | Framework matrix |
| [ ] | RES-09 | Use official docs for LangSmith, MCP, FastAPI, pgvector, Docker, React, TypeScript, Vite, Tailwind, Redis, Neo4j, GraphRAG, vLLM, RAGAS, DeepEval, OWASP, NIST, clouds, OpenTelemetry. | Partial | All | Verified-link table |
| [ ] | RES-10 | Read the canonical papers mapped to RAG, agents, evaluation, and inference. | Missing | All | Paper notes in `CONCEPTS.md` |
| [ ] | RES-11 | Re-verify links before publishing any new resource. | Missing | All | Link check log |
| [ ] | RES-12 | Never invent a URL, version claim, benchmark, or citation. | Existing | All | Review rule; evidence links |

---

## 4. Architecture and Technology Constraints

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | ARC-01 | Use Python for the backend and agent runtime. | Existing | All | `pyproject.toml` |
| [ ] | ARC-02 | Use FastAPI for backend APIs. | Existing | All | `support_agent/web.py` |
| [ ] | ARC-03 | Keep LangGraph as the orchestration foundation. | Existing | All | Compiled graph |
| [ ] | ARC-04 | Start with Gemini but design a provider abstraction. | Partial | M2/M11 | `ChatModel` provider interface |
| [ ] | ARC-05 | Experiment with suitable embedding models. | Partial | M4/M5 | Embedding benchmark |
| [x] | ARC-06 | Adopt PostgreSQL + pgvector when RAG requires it. | Missing | M4 | `migrations/001_initial.sql`; pgvector integration tests; opt-in backend |
| [ ] | ARC-07 | Use Neo4j only where GraphRAG/KAG experiments require it. | Missing | M5/M6 | Experiment-only deployment |
| [ ] | ARC-08 | Introduce Redis only when caching/session needs justify it. | Missing | M6/M11 | ADR with measured need |
| [ ] | ARC-09 | Use React + TypeScript for the frontend. | Missing | U1/M3 | React app + typecheck |
| [ ] | ARC-10 | Use LangSmith for evaluation and tracing. | Partial | M9 | Real traces + eval runs |
| [ ] | ARC-11 | Use Docker for containerization. | Missing | M11 | Dockerfile + Compose |
| [ ] | ARC-12 | Deploy to GCP Cloud Run initially. | Missing | M11 | Live service URL |
| [ ] | ARC-13 | Use GitHub Actions for CI/CD. | Missing | M11 | Workflow runs |
| [ ] | ARC-14 | Do not introduce every technology immediately. | Existing | All | Milestone-scoped dependency changes |
| [ ] | ARC-15 | Explain why a technology is needed before integrating it. | Missing | All | ADR before dependency |
| [ ] | ARC-16 | Keep a modular monolith until scale/team constraints justify services. | Partial | All | Module map; no premature split |
| [ ] | ARC-17 | Define provider-independent interfaces for chat, embeddings, retrieval, reranking, tracing, and storage. | Missing | M2/M11 | Interfaces + adapters |
| [ ] | ARC-18 | Preserve a working fallback at each migration step. | Missing | All | Feature flag / rollback note |
| [ ] | ARC-19 | Keep the VPN domain as the common thread across all technologies. | Existing | All | Feature links to VPN scenarios |
| [ ] | ARC-20 | Document architecture decisions and rejected alternatives. | Partial | All | ADR log in `ARCHITECTURE.md` |

---

## 5. NEXUS Use Cases

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | USE-01 | Search internal support documentation. | Existing | M4 | Retriever tests + citations + offline ACL smoke |
| [x] | USE-02 | Answer questions with source citations. | Missing | M4 | API v1.2 citation payload + vanilla/React cards; live groundedness audit blocked |
| [x] | USE-03 | Retrieve from multiple knowledge sources. | Missing | M4/M5 | PDF + Markdown + HTML corpus ingestion (9 documents) |
| [ ] | USE-04 | Troubleshoot complex VPN issues. | Partial | M5/M6 | Multi-step scenario suite |
| [ ] | USE-05 | Decompose complex support queries. | Missing | M6 | Decomposition trace |
| [ ] | USE-06 | Select the appropriate retrieval tool dynamically. | Partial | M6 | Router accuracy experiment |
| [ ] | USE-07 | Create support tickets through tools. | Existing | M3/M7 | Tool test + audit record |
| [ ] | USE-08 | Request human approval for sensitive actions. | Partial | M7 | Interrupt/resume demo |
| [ ] | USE-09 | Maintain conversation context. | Partial | M7 | Durable thread test |
| [ ] | USE-10 | Evaluate answer and retrieval quality. | Partial | M9 | Eval report |
| [ ] | USE-11 | Trace and debug agent execution. | Partial | M9 | LangSmith trace |
| [ ] | USE-12 | Demonstrate all use cases end-to-end in the UI. | Missing | M13 | Recorded demo + checklist |

---

## 6. Mandatory Learning Method

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | LRN-01 | Apply **Understand → Design → Implement → Experiment → Evaluate → Debug → Document → Integrate** to every topic. | Missing | All | Topic record has all eight sections |
| [ ] | LRN-02 | Answer the 12 concept questions for every concept. | Partial | All | `CONCEPTS.md` card complete |
| [ ] | LRN-03 | Explain what it is, why introduced, and what problem it solves. | Partial | All | Questions 1–3 |
| [ ] | LRN-04 | Explain internal working, components, and data flow. | Partial | All | Questions 4–5 |
| [ ] | LRN-05 | Explain real-world use cases and alternatives. | Partial | All | Questions 6–7 |
| [ ] | LRN-06 | Explain advantages, disadvantages, and trade-offs. | Partial | All | Question 8 |
| [ ] | LRN-07 | Explain NEXUS implementation. | Partial | All | Question 9 + code link |
| [ ] | LRN-08 | Explain testing and evaluation. | Partial | All | Question 10 + experiment |
| [ ] | LRN-09 | Explain expected failures and limitations. | Partial | All | Question 11 + `DEBUGGING.md` |
| [ ] | LRN-10 | Record experiment learnings. | Missing | All | Question 12 + `EXPERIMENTS.md` |
| [ ] | LRN-11 | Implement multiple approaches separately and compare them. | Missing | M2/M5/M8/M10 | Comparison matrices |
| [ ] | LRN-12 | Use the same dataset and metrics for fair comparisons. | Missing | M2+ | Frozen benchmark version |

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
| [ ] | M0-01 | Rotate exposed Gemini and OpenAI-compatible keys. | Blocked | M0 | Owner action outstanding; no secret values recorded (ADR-008) |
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
| [ ] | M0-13 | Approve G0 before M1 starts. | Missing | G0 | Conditional sign-off in `PROGRESS.md`; blocked on M0-01 key rotation |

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
| [ ] | M1-09 | Answer M1 interview questions. | Missing | M1 | Questions ready in `INTERVIEW_QUESTIONS.md`; owner practice pending |
| [ ] | M1-10 | Pass G1 review. | Missing | G1 | M1 lab + E-01 complete; **owner deferred G1 on 2026-12-12 pending evidence review** |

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
| [ ] | M2-08 | Pass G2 review. | Missing | G2 | E-02 + ADR-010 ready; **owner deferred G2 on 2026-12-12 pending evidence review** |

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
| [x] | M3-08 | Preserve the vanilla UI as fallback. | Existing | M3 | `web/` unchanged; `python web_app.py` remains the default UI |
| [x] | M3-09 | Pass G3 review. | Existing | G3 | **G3 approved by owner 2026-12-12**; E-03 partial scope accepted |

### M4 — RAG Fundamentals and Document Ingestion

> **Implementation status:** design approved and implemented 2026-12-12. Offline pipeline validation and tests pass; live E-04/E-05/E-06 and the gold-label freeze remain blocked on key rotation/owner review. FAISS is still the runtime default. G4 remediation P0-1 (legacy FAISS metadata) is complete on 2026-12-12 and awaiting owner review; P0-2 and later remediation are not started.

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | M4-01 | Explain traditional RAG end to end. | Partial | M4 | `CONCEPTS.md` C1–C5 updated with M4 pipeline findings |
| [x] | M4-02 | Build a multi-source ingestion pipeline. | Partial | M4 | `ingest_corpus.py`; 9-document ingestion report `reports/ingestion/ing_20261212T062209Z_77d2499c.json` |
| [x] | M4-03 | Implement document parsing, cleaning, metadata, and versioning. | Partial | M4 | `corpus/manifest.yaml`; `support_agent/rag/{loaders,manifest,ingest}.py`; ingestion/version tests |
| [x] | M4-04 | Implement multiple chunking strategies. | Missing | M4 | Fixed/recursive/heading/sentence in `support_agent/rag/chunking.py`; semantic deferred and fail-closed; E-05 comparison blocked |
| [~] | M4-05 | Compare embedding models on the same corpus. | Missing | M4/M5 | 1,536-dim candidate configured; E-06 blocked until key rotation |
| [x] | M4-06 | Implement pgvector storage and indexing. | Missing | M4 | `migrations/001_initial.sql`; HNSW index; Compose; `tests/test_rag_pgvector.py` |
| [x] | M4-07 | Implement similarity search and top-k retrieval. | Existing | M4 | `support_agent/rag/retrieval.py`; FAISS/pgvector/in-memory tests; offline smoke |
| [x] | M4-08 | Return source citations with document, section, page, and chunk IDs. | Missing | M4 | API v1.2 citations; vanilla/React source cards; `tests/test_web_citations.py` |
| [~] | M4-09 | Build a retrieval gold set and baseline recall@k. | Missing | M4 | 30-case provisional gold set + metrics code; `labels_reviewed: false`; E-04 blocked |
| [x] | M4-10 | Preserve FAISS as a fallback during migration. | Existing | M4 | `FaissRetriever`/`FallbackRetriever`; `RETRIEVAL_BACKEND` defaults to `faiss`; fallback tests |
| [ ] | M4-11 | Pass G4 review. | Missing | G4 | Evidence package ready; owner review pending |

### G4 remediation — P0-1 FAISS metadata

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | G4-P0-1 | Rebuild the legacy FAISS index with tenant, ACL, document, version, chunk, page, and provenance metadata; preserve and verify the original; prove vector/retrieval parity; and test rollback plus interrupted-cutover recovery. | Missing | G4 | `support_agent/rag/faiss_migration.py`; `migrate_faiss_index.py`; `tests/test_faiss_migration.py`; `reports/rag/faiss_metadata_migration_2026-12-12.json`; 59/59 documents; byte-identical vectors; 236/236 retrieval comparisons; verified backup/journal; rollback and recovery rehearsal |
| [ ] | G4-P0-2+ | Remaining G4 remediation items. | Missing | G4 | Not started; explicit owner approval required |

P0-1 used only `corpus/manifest.yaml` for tenant/ACL/document/version values.
The legacy index does not record its embedding model, so only dimension 3,072
is verified. `section` remains the legacy default `Knowledge base` with
`section_source: legacy_default`; the migration report keeps
`not_quality_evidence: true` and records zero provider/embedding calls.

### M5 — Advanced RAG and Retrieval Optimization

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M5-01 | Implement and compare hybrid search with BM25. | Missing | M5 | E-07 |
| [ ] | M5-02 | Implement and compare reranking. | Missing | M5 | E-08 |
| [ ] | M5-03 | Implement query rewriting. | Missing | M5 | E-09 |
| [ ] | M5-04 | Implement query decomposition. | Missing | M5 | E-09 |
| [ ] | M5-05 | Implement sentence-window retrieval. | Missing | M5 | E-10 |
| [ ] | M5-06 | Implement auto-merging retrieval. | Missing | M5 | E-11 |
| [ ] | M5-07 | Implement context optimization/compression. | Missing | M5 | E-12 |
| [ ] | M5-08 | Explain and experiment with OKF vs traditional RAG. | Missing | M5 | E-13 |
| [ ] | M5-09 | Explain CAG and its trade-offs. | Missing | M5 | E-14 |
| [ ] | M5-10 | Explain KV cache relevance to inference. | Partial | M5/M10 | Concept card |
| [ ] | M5-11 | Implement GraphRAG and KAG experiments where justified. | Missing | M5/M6 | E-15 |
| [ ] | M5-12 | Measure retrieval and answer impact for every technique. | Missing | M5 | Comparison report |
| [ ] | M5-13 | Pass G5 review. | Missing | G5 | Sign-off |

### M6 — Agentic RAG and Dynamic Retrieval

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M6-01 | Explain agentic RAG and dynamic retrieval. | Missing | M6 | Concept card |
| [ ] | M6-02 | Implement retrieval routing by query type. | Missing | M6 | Router accuracy |
| [ ] | M6-03 | Implement iterative retrieve → assess → refine loops. | Missing | M6 | Trace |
| [ ] | M6-04 | Implement sufficiency/coverage checks and stop conditions. | Missing | M6 | Failure tests |
| [ ] | M6-05 | Combine KB, ticket history, and structured data sources. | Partial | M6 | Multi-source scenario |
| [ ] | M6-06 | Add citations and provenance to agentic answers. | Missing | M6 | UI + eval |
| [ ] | M6-07 | Compare single-shot RAG, agentic RAG, and GraphRAG. | Missing | M6 | E-16 |
| [ ] | M6-08 | Control retrieval cost and loop count. | Missing | M6 | Metrics |
| [ ] | M6-09 | Pass G6 review. | Missing | G6 | Sign-off |

### M7 — Tool Calling, MCP, and Human-in-the-Loop

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M7-01 | Explain function calling, tool schemas, and validation. | Partial | M7 | Concept card |
| [ ] | M7-02 | Implement a typed tool registry. | Partial | M7 | Registry tests |
| [ ] | M7-03 | Implement an MCP server/client integration. | Missing | M7 | MCP demo |
| [ ] | M7-04 | Compare MCP with direct tool binding. | Missing | M7 | E-17 |
| [ ] | M7-05 | Implement HITL approval interrupts for sensitive actions. | Partial | M7 | Approval demo |
| [ ] | M7-06 | Persist approval state durably and support resume. | Missing | M7 | Restart test |
| [ ] | M7-07 | Add approval audit trail and denial paths. | Missing | M7 | Audit log |
| [ ] | M7-08 | Add durable LangGraph checkpointer. | Missing | M7 | Thread resume test |
| [ ] | M7-09 | Persist consent and idempotency across restarts. | Missing | M7 | Restart test |
| [ ] | M7-10 | Pass G7 review. | Missing | G7 | Sign-off |

### M8 — Multi-Agent Systems and Autonomous Workflows

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M8-01 | Explain multi-agent patterns, collaboration, and delegation. | Missing | M8 | Concept card |
| [ ] | M8-02 | Compare supervisor, handoff, and graph-based orchestration. | Missing | M8 | E-18 |
| [ ] | M8-03 | Implement a supervisor + specialist experiment. | Missing | M8 | Runnable demo |
| [ ] | M8-04 | Add delegation contracts and shared state boundaries. | Missing | M8 | Design + tests |
| [ ] | M8-05 | Add stopping conditions and loop budgets. | Partial | M8 | Failure tests |
| [ ] | M8-06 | Compare single-agent vs multi-agent quality/cost/latency. | Missing | M8 | E-18 results |
| [ ] | M8-07 | Decide whether multi-agent is justified for NEXUS. | Missing | M8 | ADR |
| [ ] | M8-08 | Pass G8 review. | Missing | G8 | Sign-off |

### M9 — Evaluation, Automated Testing, and LangSmith

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M9-01 | Explain agent evaluation vs RAG evaluation. | Partial | M9 | Concept cards |
| [ ] | M9-02 | Build a curated multi-turn evaluation dataset. | Partial | M9 | Dataset manifest |
| [ ] | M9-03 | Add retrieval metrics: recall@k, MRR, nDCG, context precision/recall. | Missing | M9 | Eval report |
| [ ] | M9-04 | Add answer metrics: faithfulness, relevance, completeness, citation support. | Partial | M9 | Eval report |
| [ ] | M9-05 | Add task metrics: tool selection, task success, approval compliance. | Partial | M9 | Eval report |
| [ ] | M9-06 | Add hallucination detection. | Missing | M9 | E-19 |
| [ ] | M9-07 | Calibrate the LLM judge against human labels. | Partial | M9 | Agreement metrics |
| [ ] | M9-08 | Integrate LangSmith tracing and datasets. | Partial | M9 | Live traces |
| [ ] | M9-09 | Add automated regression gates to CI. | Missing | M9/M11 | CI run |
| [ ] | M9-10 | Add failure analysis and regression reports. | Partial | M9 | Report sample |
| [ ] | M9-11 | Benchmark performance and cost. | Missing | M9/M10 | Benchmark table |
| [ ] | M9-12 | Pass G9 review. | Missing | G9 | Sign-off |

### M10 — LLM Inference Optimization and Performance

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M10-01 | Explain KV cache and prompt caching. | Partial | M10 | Concept cards |
| [ ] | M10-02 | Measure prompt-cache impact where supported. | Missing | M10 | E-20 |
| [ ] | M10-03 | Explain quantization and measure a practical variant. | Missing | M10 | E-21 |
| [ ] | M10-04 | Explain vLLM/PagedAttention and run a local experiment if practical. | Missing | M10 | E-22 |
| [ ] | M10-05 | Measure throughput and concurrency. | Missing | M10 | E-23 |
| [ ] | M10-06 | Measure latency (p50/p95) and tokens per request. | Missing | M10 | E-23 |
| [ ] | M10-07 | Measure cost per successful task. | Missing | M10 | E-24 |
| [ ] | M10-08 | Compare model choices and trade-offs. | Missing | M10 | Model matrix |
| [ ] | M10-09 | Apply the best safe optimization to NEXUS. | Missing | M10 | Before/after report |
| [ ] | M10-10 | Pass G10 review. | Missing | G10 | Sign-off |

### M11 — Backend, Infrastructure, and Cloud Deployment

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M11-01 | Refactor into clear backend modules without breaking APIs. | Partial | M11 | Module map |
| [ ] | M11-02 | Add Postgres schema and migrations. | Missing | M11 | Migration test |
| [ ] | M11-03 | Add async processing for long-running work where needed. | Missing | M11 | Job test |
| [ ] | M11-04 | Add retries, timeouts, circuit breakers, and idempotency. | Partial | M11 | Failure tests |
| [ ] | M11-05 | Add structured logging, metrics, and health/readiness checks. | Partial | M11 | Dashboards/logs |
| [ ] | M11-06 | Containerize backend and frontend. | Missing | M11 | Docker build |
| [ ] | M11-07 | Add Docker Compose for local dependencies. | Missing | M11 | One-command startup |
| [ ] | M11-08 | Add GitHub Actions CI for lint, tests, build, and eval smoke. | Missing | M11 | Green workflow |
| [ ] | M11-09 | Deploy to Cloud Run with managed secrets and DB. | Missing | M11 | Live URL |
| [ ] | M11-10 | Add rollback and environment promotion. | Missing | M11 | Runbook |
| [ ] | M11-11 | Add cost management and budgets. | Missing | M11 | Budget/alerts |
| [ ] | M11-12 | Implement AWS Bedrock adapter. | Missing | M11 | Contract test |
| [ ] | M11-13 | Implement Azure OpenAI adapter. | Missing | M11 | Contract test |
| [ ] | M11-14 | Implement GCP Vertex AI adapter. | Missing | M11 | Contract test |
| [ ] | M11-15 | Prove provider swap without rewriting the app. | Missing | M11 | E-25 |
| [ ] | M11-16 | Pass G11 review. | Missing | G11 | Sign-off |

### M12 — Security, Governance, and Production Readiness

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M12-01 | Implement authentication. | Missing | M12 | Auth test |
| [ ] | M12-02 | Implement authorization and role boundaries. | Missing | M12 | Role matrix |
| [ ] | M12-03 | Implement document-level ACL filtering in retrieval. | Missing | M12 | Leak test |
| [ ] | M12-04 | Add prompt-injection defenses and tests. | Missing | M12 | Red-team report |
| [ ] | M12-05 | Add data-leakage controls for prompts, logs, and traces. | Partial | M12 | Review |
| [ ] | M12-06 | Secure tool execution with permissions and approval. | Partial | M12 | Tool policy tests |
| [ ] | M12-07 | Add guardrails for unsafe/off-topic behavior. | Partial | M12 | Guardrail tests |
| [ ] | M12-08 | Add PII detection/redaction and sensitive-data handling. | Missing | M12 | DLP test |
| [ ] | M12-09 | Document privacy/compliance and retention. | Missing | M12 | Policy doc |
| [ ] | M12-10 | Document responsible-AI practices. | Missing | M12 | Review |
| [ ] | M12-11 | Add audit logging and admin visibility. | Partial | M12 | Audit sample |
| [ ] | M12-12 | Run OWASP LLM Top 10 assessment. | Missing | M12 | Assessment |
| [ ] | M12-13 | Map controls to NIST AI RMF. | Missing | M12 | Mapping table |
| [ ] | M12-14 | Pass G12 review. | Missing | G12 | Sign-off |

### M13 — End-to-End NEXUS Integration and Benchmarking

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | M13-01 | Integrate all approved capabilities into one coherent platform. | Missing | M13 | Architecture review |
| [ ] | M13-02 | Run the full benchmark suite. | Missing | M13 | Final report |
| [ ] | M13-03 | Compare NEXUS against baseline and alternatives. | Missing | M13 | Benchmark matrix |
| [ ] | M13-04 | Complete the enterprise UI and demo. | Missing | M13 | Live demo |
| [ ] | M13-05 | Verify all seven demo scenarios. | Missing | M13 | Demo checklist |
| [ ] | M13-06 | Produce final architecture, ops, and security documentation. | Partial | M13 | Doc set |
| [ ] | M13-07 | Produce the interview-ready explanation. | Partial | M13 | Q&A + walkthrough |
| [ ] | M13-08 | Pass GF final review. | Missing | GF | Sign-off |

---

## 9. Framework Comparison

| ✔ | ID | Framework | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | FW-01 | LangChain + LangGraph | Existing | M2 | Parity experiment |
| [ ] | FW-02 | CrewAI | Missing | M2 | Parity experiment |
| [ ] | FW-03 | Google Agent Development Kit (ADK) | Missing | M2 | Parity experiment |
| [ ] | FW-04 | OpenAI Agents SDK | Missing | M2 | Parity experiment |
| [ ] | FW-05 | LlamaIndex | Missing | M2 | Parity experiment |
| [ ] | FW-06 | Pydantic AI | Missing | M2 | Parity experiment |
| [ ] | FW-07 | Microsoft Agent Framework | Missing | M2 | Parity experiment |
| [ ] | FW-08 | Compare architecture and execution model. | Missing | M2 | Matrix |
| [ ] | FW-09 | Compare state and memory. | Missing | M2 | Matrix |
| [ ] | FW-10 | Compare orchestration and multi-agent support. | Missing | M2 | Matrix |
| [ ] | FW-11 | Compare tool integration and MCP support. | Missing | M2 | Matrix |
| [ ] | FW-12 | Compare evaluation, tracing, and observability. | Missing | M2 | Matrix |
| [ ] | FW-13 | Compare deployment and operational maturity. | Missing | M2 | Matrix |
| [ ] | FW-14 | Score trade-offs and recommend a direction. | Missing | M2 | ADR |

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
| [ ] | RAG-07 | Hybrid search and BM25 | Missing | M5 | E-07 |
| [ ] | RAG-08 | Reranking | Missing | M5 | E-08 |
| [ ] | RAG-09 | Query rewriting | Missing | M5 | E-09 |
| [ ] | RAG-10 | Query decomposition | Missing | M5/M6 | E-09 |
| [ ] | RAG-11 | Sentence-window retrieval | Missing | M5 | E-10 |
| [ ] | RAG-12 | Auto-merging retrieval | Missing | M5 | E-11 |
| [ ] | RAG-13 | Context optimization and compression | Missing | M5 | E-12 |
| [ ] | RAG-14 | Google OKF vs traditional RAG | Missing | M5 | E-13 |
| [ ] | RAG-15 | Cache-Augmented Generation (CAG) | Missing | M5 | E-14 |
| [ ] | RAG-16 | KV cache relevance to RAG/inference | Partial | M5/M10 | Concept + E-20 |
| [ ] | RAG-17 | GraphRAG | Missing | M5/M6 | E-15 |
| [ ] | RAG-18 | Knowledge-Augmented Generation (KAG) | Missing | M5/M6 | E-15 |
| [ ] | RAG-19 | Agentic RAG and dynamic retrieval | Missing | M6 | E-16 |
| [ ] | RAG-20 | RAG evaluation and optimization | Partial | M9 | RAG eval suite |
| [x] | RAG-21 | Multi-source retrieval | Missing | M4/M6 | PDF/Markdown/HTML corpus retrieved through one index |
| [ ] | RAG-22 | Citations and provenance | Missing | M4 | Citation contract |
| [ ] | RAG-23 | Retrieval security and ACL filtering | Missing | M12 | Leak test |
| [ ] | RAG-24 | Index freshness and versioning | Missing | M4/M11 | Reindex runbook |
| [ ] | RAG-25 | Retrieval cost/latency | Missing | M10 | Benchmark |

---

## 11. Agent Architecture and Orchestration

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | AGT-01 | Deterministic vs autonomous agents | Partial | M1 | Decision matrix |
| [x] | AGT-02 | Tool calling / function calling | Existing | M3 | `support_agent/tool_contract.py`; graph integration + tests |
| [ ] | AGT-03 | MCP and tool integration protocols | Missing | M7 | MCP demo |
| [x] | AGT-04 | ReAct loops | Existing | M1/M3 | Existing executor/tool loop preserved |
| [x] | AGT-05 | Planning and execution | Existing | M3 | Planner/executor tests preserved |
| [ ] | AGT-06 | Memory management | Partial | M7 | Durable memory |
| [ ] | AGT-07 | Human-in-the-loop | Partial | M7 | Approval interrupts |
| [~] | AGT-08 | Decision-making and routing | Partial | M3/M6 | Existing routing tests; advanced routing M6 |
| [ ] | AGT-09 | Multi-agent architectures | Missing | M8 | E-18 |
| [ ] | AGT-10 | Collaboration and delegation | Missing | M8 | Delegation demo |
| [x] | AGT-11 | Reflection and self-correction | Existing | M3 | Judge + bounded correction preserved |
| [ ] | AGT-12 | Autonomous improvement | Partial | M9 | Feedback loop |
| [x] | AGT-13 | Workflow orchestration | Existing | M3 | Compiled graph + SSE event mapping |
| [ ] | AGT-14 | Reliability and stopping conditions | Partial | M7/M8 | Failure tests |
| [ ] | AGT-15 | Agent permissions and boundaries | Missing | M7/M12 | Policy tests |
| [~] | AGT-16 | Error recovery and retries | Partial | M3/M11 | Tool-level retry/timeout now; chaos tests M11 |
| [ ] | AGT-17 | Agent state and checkpoints | Partial | M7 | Resume test |
| [ ] | AGT-18 | Agent evaluation | Partial | M9 | Eval suite |

---

## 12. Evaluation, Observability, and Debugging

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | EVA-01 | Agent evaluation | Partial | M9 | Eval report |
| [ ] | EVA-02 | RAG evaluation | Partial | M9 | Eval report |
| [ ] | EVA-03 | Evaluation datasets | Partial | M9 | Versioned dataset |
| [ ] | EVA-04 | Automated evaluation | Partial | M9 | CI gate |
| [ ] | EVA-05 | Retrieval quality metrics | Missing | M9 | recall/MRR/nDCG |
| [ ] | EVA-06 | Answer quality metrics | Partial | M9 | Faithfulness/relevance |
| [ ] | EVA-07 | Hallucination detection | Missing | M9 | E-19 |
| [ ] | EVA-08 | LangSmith integration | Partial | M9 | Live traces |
| [ ] | EVA-09 | Tracing and execution monitoring | Partial | M9 | Trace schema |
| [ ] | EVA-10 | Debugging agent workflows | Partial | M9 | Runbooks |
| [ ] | EVA-11 | Failure analysis | Partial | M9 | Taxonomy + reports |
| [ ] | EVA-12 | Regression testing | Existing | M9 | Expanded suite |
| [ ] | EVA-13 | Performance benchmarking | Missing | M10 | Benchmark report |
| [ ] | EVA-14 | Judge calibration | Partial | M9 | Agreement metrics |
| [ ] | EVA-15 | Cost and token tracking | Missing | M9 | Dashboard |
| [ ] | EVA-16 | Dataset leakage and contamination checks | Missing | M9 | Audit |
| [ ] | EVA-17 | Human review workflow | Partial | M9 | Review log |
| [ ] | EVA-18 | Release gates | Missing | M11 | CI policy |

---

## 13. LLM Performance and Optimization

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | PERF-01 | KV cache | Partial | M10 | Concept + E-20 |
| [ ] | PERF-02 | Prompt caching | Missing | M10 | E-20 |
| [ ] | PERF-03 | Quantization | Missing | M10 | E-21 |
| [ ] | PERF-04 | vLLM | Missing | M10 | E-22 |
| [ ] | PERF-05 | Inference optimization | Missing | M10 | E-22 |
| [ ] | PERF-06 | Throughput and concurrency | Missing | M10 | E-23 |
| [ ] | PERF-07 | Latency optimization | Missing | M10 | p50/p95 report |
| [ ] | PERF-08 | Token consumption | Missing | M10 | Token report |
| [ ] | PERF-09 | Cost optimization | Missing | M10 | Cost per task |
| [ ] | PERF-10 | Model selection and trade-offs | Missing | M10 | Model matrix |
| [ ] | PERF-11 | Caching strategy and invalidation | Missing | M10/M11 | ADR + tests |
| [ ] | PERF-12 | Load testing | Missing | M10/M11 | Load report |
| [ ] | PERF-13 | Capacity planning | Missing | M11 | Sizing note |
| [ ] | PERF-14 | Performance regression gates | Missing | M11 | CI check |

---

## 14. Backend, Infrastructure, and Deployment

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | BE-01 | Python application architecture | Partial | M11 | Module map |
| [ ] | BE-02 | FastAPI and REST APIs | Existing | M11 | OpenAPI contract |
| [ ] | BE-03 | Database design | Partial | M11 | Schema + migrations |
| [ ] | BE-04 | Backend integration | Partial | M11 | Integration tests |
| [ ] | BE-05 | Asynchronous processing | Partial | M11 | Job/queue design |
| [ ] | BE-06 | Docker and containerization | Missing | M11 | Image build |
| [ ] | BE-07 | Cloud deployment | Missing | M11 | Cloud Run URL |
| [ ] | BE-08 | Resilience and error handling | Partial | M11 | Chaos tests |
| [ ] | BE-09 | Retry strategies and timeouts | Partial | M11 | Policy tests |
| [ ] | BE-10 | Logging and monitoring | Partial | M11 | Logs/metrics |
| [ ] | BE-11 | Cost management | Missing | M11 | Budget alerts |
| [ ] | BE-12 | AWS Bedrock | Missing | M11 | Adapter test |
| [ ] | BE-13 | Azure OpenAI | Missing | M11 | Adapter test |
| [ ] | BE-14 | GCP Vertex AI | Missing | M11 | Adapter test |
| [ ] | BE-15 | Provider-independent interfaces | Missing | M11 | Contract suite |
| [ ] | BE-16 | Secrets management | Missing | M11/M12 | Secret manager |
| [ ] | BE-17 | Migrations and rollback | Missing | M11 | Runbook |
| [ ] | BE-18 | Environment configuration | Partial | M11 | Config matrix |
| [ ] | BE-19 | API versioning and compatibility | Missing | M11 | Version policy |
| [ ] | BE-20 | Operational runbooks | Missing | M11 | Runbook set |

---

## 15. Security, Privacy, and Governance

| ✔ | ID | Topic | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | SEC-01 | Document-level access control (ACL) | Missing | M12 | Leak test |
| [ ] | SEC-02 | Authentication | Missing | M12 | Auth test |
| [ ] | SEC-03 | Authorization | Missing | M12 | Role matrix |
| [ ] | SEC-04 | Prompt injection defense | Missing | M12 | Red-team report |
| [ ] | SEC-05 | Data leakage prevention | Partial | M12 | Review + tests |
| [ ] | SEC-06 | Secure tool execution | Partial | M7/M12 | Permission tests |
| [ ] | SEC-07 | Guardrails | Partial | M12 | Policy tests |
| [ ] | SEC-08 | Sensitive data handling | Missing | M12 | DLP test |
| [ ] | SEC-09 | Privacy and compliance | Missing | M12 | Policy document |
| [ ] | SEC-10 | Responsible AI practices | Missing | M12 | Review |
| [ ] | SEC-11 | Agent permission boundaries | Partial | M7/M12 | Boundary tests |
| [ ] | SEC-12 | Secrets rotation and hygiene | Blocked | M0 | Rotation + Git scan |
| [ ] | SEC-13 | Audit logging | Partial | M12 | Audit sample |
| [ ] | SEC-14 | Tenant isolation (if multi-tenant) | Missing | M12 | Isolation test |
| [ ] | SEC-15 | Rate limiting and abuse prevention | Missing | M11/M12 | Load/abuse test |
| [ ] | SEC-16 | Dependency and container scanning | Missing | M11/M12 | Scan report |
| [ ] | SEC-17 | OWASP LLM Top 10 assessment | Missing | M12 | Assessment |
| [ ] | SEC-18 | NIST AI RMF mapping | Missing | M12 | Mapping |
| [ ] | SEC-19 | Incident response | Missing | M12 | Runbook + drill |
| [ ] | SEC-20 | Data retention and deletion | Missing | M12 | Policy + test |

---

## 16. User Interface and Demo Experience

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | UI-01 | Responsive web application using React and TypeScript. | Existing | U1/M3 | `frontend/`; `npm run lint` + `npm run build`; 390/1440 smoke |
| [~] | UI-02 | Modern, clean, professional enterprise design. | Partial | U3/M13 | M3 visual shell implemented; stakeholder review at M13 |
| [x] | UI-03 | Visually distinct user and assistant chat bubbles. | Existing | U1 | User bubble vs assistant card in `ChatMessage`; screenshots |
| [~] | UI-04 | Streaming AI responses where supported. | Partial | U1 | Event-level SSE streaming verified; API has no token-level stream |
| [x] | UI-05 | Typing/thinking indicators during processing. | Existing | U1 | Pending activity timeline, spinner, and skeleton |
| [x] | UI-06 | Friendly tool/retrieval activity without raw logs. | Existing | U2 | `ActivityTimeline` + `ToolActivity`; E-03 live turn |
| [ ] | UI-07 | Source citations and referenced documents with answers. | Missing | U2/M4 | Citation components ready; API emits none until M4 |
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
| [ ] | UI-18 | Citations link to the correct document/page/chunk. | Missing | U2/M4 | Depends on M4 citation model |
| [ ] | UI-19 | Approval cards for sensitive actions. | Missing | U2/M7 | Depends on M7 interrupts |
| [~] | UI-20 | Streaming reconnect / graceful interruption. | Partial | U1 | Abort/retry works; automatic SSE resume not implemented |
| [ ] | UI-21 | Session expiry handling. | Missing | U1/M7 | Stale ID falls back to a new backend session; no explicit notice/test |
| [ ] | UI-22 | Multi-tab/session isolation. | Missing | M7 | Not tested |
| [~] | UI-23 | Mobile-friendly tool activity and citations. | Partial | U3 | Tool cards responsive; citations pending M4 |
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
| [ ] | UI-34 | Internationalization-ready copy (if in scope). | Missing | U3 | No i18n layer yet |
| [x] | UI-35 | Safe rendering of markdown and citations (XSS-safe). | Existing | U1 | No raw HTML; safe URL allowlist; React text escaping |
| [ ] | UI-36 | File/attachment UX only if approved. | N/A | Deferred | Decision record |
| [ ] | UI-37 | Feedback mechanism (helpful/not helpful) with audit. | Missing | U3/M9 | UI + log |
| [ ] | UI-38 | Conversation export or transcript (if approved). | N/A | Deferred | Decision record |
| [ ] | UI-39 | Branding and product naming consistency. | Partial | U3 | Design review |
| [ ] | UI-40 | Demo runs without terminal interaction. | Partial | M13 | Live demo |

---

## 17. Agent Activity Visibility

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [~] | ACT-01 | Show "understanding the issue" activity. | Partial | U2 | Timeline starts with Planning; explicit issue-understanding copy remains |
| [x] | ACT-02 | Show "searching internal VPN documentation". | Existing | U2 | Tool/activity events verified in E-03 |
| [~] | ACT-03 | Show "analyzing troubleshooting steps". | Partial | U2 | Evaluation step exists; dedicated analysis label remains |
| [~] | ACT-04 | Show "preparing a response". | Partial | U2 | Pending indicators and final status exist; dedicated copy remains |
| [x] | ACT-05 | Show "creating a support ticket". | Existing | U2 | Tool card labels ticket calls |
| [~] | ACT-06 | Show retrieval source names without technical noise. | Partial | U2 | Query is shown; document titles arrive with M4 citations |
| [x] | ACT-07 | Show tool success/failure in friendly language. | Existing | U2 | Tool cards show Completed/Failed/Needs consent |
| [ ] | ACT-08 | Show approval waiting state. | Missing | U2/M7 | Depends on M7 interrupts |
| [x] | ACT-09 | Never expose chain-of-thought or raw prompts. | Existing | All | Client renders events, answer, and tool results only |
| [x] | ACT-10 | Activity events are derived from real backend execution. | Existing | All | `activity` built from recorder timeline; SSE test |

---

## 18. Demo Scenarios

| ✔ | ID | Scenario | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | DEMO-01 | User reports a VPN connectivity issue. | Existing | M13 | Demo script |
| [ ] | DEMO-02 | Agent understands and analyzes the problem. | Partial | M13 | Activity trace |
| [ ] | DEMO-03 | Retrieval returns relevant internal knowledge with citations. | Missing | M13 | Citations visible |
| [x] | DEMO-04 | Step-by-step troubleshooting recommendations. | Existing | M13 | Transcript |
| [x] | DEMO-05 | Follow-up conversation uses contextual memory. | Existing | M13 | Multi-turn consent/state tests |
| [x] | DEMO-06 | Ticket creation when required. | Existing | M13 | Ticket ID |
| [ ] | DEMO-07 | Human approval for sensitive actions. | Partial | M13 | Approval card + resume |
| [x] | DEMO-08 | Error path and retry shown gracefully. | Existing | M13 | E-03 abort/retry smoke |
| [x] | DEMO-09 | Demo works on desktop and mobile. | Existing | M13 | 390/1440 browser smoke |
| [~] | DEMO-10 | Demo can run end-to-end without terminal commands. | Partial | M13 | Live run |

---

## 19. Non-Functional Requirements

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [ ] | NFR-01 | Reliability: graceful degradation when LLM/judge/tool fails. | Partial | M7/M12 | Failure tests |
| [ ] | NFR-02 | Availability: health/readiness and restart recovery. | Missing | M11 | Cloud checks |
| [ ] | NFR-03 | Performance: define and meet p95 latency targets. | Missing | M10 | Benchmark |
| [ ] | NFR-04 | Scalability: support concurrent sessions without state corruption. | Missing | M7/M11 | Load test |
| [ ] | NFR-05 | Security: no secret exposure; least privilege. | Blocked | M0/M12 | Scans |
| [ ] | NFR-06 | Privacy: minimize/redact PII in logs and traces. | Missing | M12 | DLP test |
| [ ] | NFR-07 | Accessibility: WCAG-oriented keyboard/screen-reader support. | Missing | U3 | Audit |
| [ ] | NFR-08 | Observability: traces, metrics, logs correlated by request/turn. | Partial | M9/M11 | Trace sample |
| [ ] | NFR-09 | Cost: measure cost per successful task and set budgets. | Missing | M10/M11 | Report |
| [ ] | NFR-10 | Maintainability: modular code, typed contracts, docs. | Partial | All | Review |
| [ ] | NFR-11 | Testability: deterministic tests for core logic. | Existing | All | Coverage report |
| [ ] | NFR-12 | Portability: provider and deployment abstraction. | Missing | M11 | Adapter tests |
| [ ] | NFR-13 | Data integrity: transactions, idempotency, migrations. | Partial | M11/M12 | Tests |
| [ ] | NFR-14 | Backward compatibility during migration. | Partial | All | Regression suite |
| [ ] | NFR-15 | Operability: runbooks, alerts, rollback. | Missing | M11/M12 | Runbook review |

---

## 20. Repository Hygiene and Security Remediation

| ✔ | ID | Requirement | Baseline | Target | Acceptance evidence |
| --- | --- | --- | --- | --- | --- |
| [x] | HYG-01 | Remove `.env` from Git tracking. | Blocked | M0 | `git ls-files` |
| [ ] | HYG-02 | Rotate all exposed keys. | Blocked | M0 | Owner action outstanding (ADR-008) |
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
| [ ] | FIN-01 | Design and build AI agents independently. | M13 | Design review + demo |
| [ ] | FIN-02 | Select and work with different agent frameworks. | M2/M13 | Comparison + working samples |
| [ ] | FIN-03 | Build traditional, advanced, and agentic RAG systems. | M4–M6 | Implementations + evals |
| [ ] | FIN-04 | Implement tool calling, MCP, and multi-agent orchestration. | M7/M8 | Working demos |
| [ ] | FIN-05 | Evaluate, trace, debug, and optimize AI applications. | M9/M10 | Reports + traces |
| [ ] | FIN-06 | Understand inference performance and cost optimization. | M10 | Benchmarks |
| [ ] | FIN-07 | Deploy secure, reliable AI applications. | M11/M12 | Live deployment |
| [ ] | FIN-08 | Explain the architecture and engineering decisions. | M13 | Interview-ready walkthrough |
| [ ] | FIN-09 | Demonstrate NEXUS end-to-end as an enterprise product. | M13 | Stakeholder demo |
| [ ] | FIN-10 | Complete every checklist item or record an approved deferral. | GF | Final audit |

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
