# NEXUS Learning and Implementation Roadmap

- **Version:** 1.0 (approved)
- **Date:** 2026-12-11
- **Status:** in progress; M0 complete except key rotation, M1 lab complete pending G1 review, M2 evidence complete pending G2 review
- **Companion documents:** `REPOSITORY_AUDIT.md`, `REQUIREMENTS_CHECKLIST.md`, `CONCEPTS.md`, `ARCHITECTURE.md`, `HANDS_ON.md`, `EXPERIMENTS.md`, `DEBUGGING.md`, `INTERVIEW_QUESTIONS.md`, `PROGRESS.md`

## 1. Purpose

NEXUS is the single evolving project for learning AI engineering deeply. The goal is not to finish a chatbot. The goal is to be able to:

- design and build agents without copying a tutorial;
- choose among frameworks using evidence;
- build traditional, advanced, and agentic RAG systems;
- implement tools, MCP, approvals, and multi-agent workflows;
- evaluate, trace, debug, and optimize AI systems;
- deploy secure, reliable, cost-aware applications;
- explain every architectural decision.

The existing VPN support agent is the foundation. We preserve what works and evolve it one approved milestone at a time.

---

## 2. Operating Principles

1. **Understand before implementing.** Every topic starts with a concept card and a design discussion.
2. **One milestone at a time.** No next milestone without explicit confirmation.
3. **Evidence over intuition.** Every technique is compared on the same dataset with defined metrics.
4. **Preserve the working system.** The deterministic test suite and CLI remain green.
5. **Introduce technology on demand.** Postgres, Redis, Neo4j, vLLM, Docker, and cloud services appear only when a milestone justifies them.
6. **Security is continuous.** Secrets, permissions, ACLs, and injection checks are not deferred to the end.
7. **The UI is part of the product.** React/TypeScript, citations, approvals, and activity visibility are first-class requirements.
8. **Document the journey.** Each topic ends with explanation, implementation reference, experiment results, and key findings.
9. **No silent skips.** Deferred topics require a recorded reason and approval.
10. **Backward compatibility where practical.** Migrations are phased and reversible.

---

## 3. The Learning Cycle

For every topic:

```text
Understand → Design → Implement → Experiment → Evaluate → Debug → Document → Integrate
```

### The 12 concept questions

1. What is it?
2. Why was it introduced?
3. What problem does it solve?
4. How does it work internally?
5. What are its architectural components and data flow?
6. What are its real-world use cases?
7. What alternative approaches exist?
8. What are its advantages, disadvantages, and trade-offs?
9. How do we implement it in NEXUS?
10. How do we test and evaluate it?
11. What failures or limitations should we expect?
12. What did we learn from the experiment?

Each concept card in `CONCEPTS.md` uses this structure. Each implementation is linked from `HANDS_ON.md`. Each comparison is registered in `EXPERIMENTS.md`. Each failure is captured in `DEBUGGING.md`.

---

## 4. Dependency-Ordered Journey

The user’s 13 milestones are preserved in substance. The order is adjusted only where dependencies require it:

- **M0 is added** as a baseline/hygiene gate. Starting feature work with tracked secrets and an untracked UI would create avoidable risk.
- **Minimal evaluation starts in M0 and grows in M4**, not only in M9. We cannot compare chunking or retrieval techniques without a baseline dataset and metrics. M9 remains the full evaluation/observability milestone.
- **Security is a cross-cutting track** from M0, with full production readiness in M12.
- **The React UI runs in parallel** from M3, reaches feature parity in M7, and is polished in M11/M13. It does not block backend learning.

```text
M0 Baseline + hygiene
 │
 ├── M1 AI/LLM/agentic fundamentals
 │     │
 │     └── M2 Agent architecture + 7-framework comparison
 │           │
 │           └── M3 Harden the existing tool-using agent ──► UI track U1
 │                 │
 │                 ├── M4 RAG fundamentals + ingestion ──► citations ──► U2
 │                 │     │
 │                 │     └── M5 Advanced RAG + retrieval optimization
 │                 │           │
 │                 │           └── M6 Agentic RAG + dynamic retrieval
 │                 │                 │
 │                 │                 └── M7 Tools, MCP, HITL, durable memory ──► U2 approvals
 │                 │                       │
 │                 │                       └── M8 Multi-agent + autonomous workflows
 │                 │                             │
 │                 │                             └── M9 Full evaluation + LangSmith
 │                 │                                   │
 │                 │                                   └── M10 Performance + cost
 │                 │                                         │
 │                 │                                         └── M11 Backend + cloud + providers
 │                 │                                               │
 │                 │                                               └── M12 Security + production readiness
 │                 │                                                     │
 │                 └─────────────────────────────────────────────────────┴── M13 Integration + benchmark + demo
```

Evaluation, security, observability, documentation, and UI are **vertical tracks** that run through every milestone.

---

## 5. Milestone Plan

### M0 — Baseline, Governance, and Repository Hygiene

**Goal:** create a clean, measurable, safe starting point.

**Learn/do:**

- repository audit and documentation drift reconciliation;
- secret handling, Git hygiene, and clean-clone setup;
- baseline metrics: latency, tokens, cost, retrieval quality, answer quality;
- API/SSE contract snapshot;
- minimal evaluation harness around the existing three cases;
- request/turn correlation IDs and structured logging;
- approval of the roadmap and checklist.

**NEXUS deliverable:** a reproducible baseline and G0 sign-off.

**Dependencies:** none.

**Acceptance:**

- `.env`, `.venv/`, caches, and demo DB are not tracked;
- keys rotated and documented;
- clean-clone setup passes;
- the deterministic suite passes with no new failures;
- live Gemini smoke test recorded;
- baseline metrics stored in `EXPERIMENTS.md`;
- untracked UI/API work preserved deliberately.

**Primary docs:** `REPOSITORY_AUDIT.md`, `PROGRESS.md`, `EXPERIMENTS.md` E-00.

---

### M1 — AI, LLM, and Agentic AI Fundamentals

**Goal:** build the mental model required to reason about everything later.

**Topics:** LLM basics, tokens, context windows, embeddings, prompting, structured output, hallucination, agents, agentic AI, planning, ReAct, reflection, memory, HITL, deterministic vs autonomous behavior, routing, reliability, stopping conditions.

**NEXUS feature/experiment:**

- explain the existing planner/executor/judge graph in these terms;
- run prompt experiments: zero-shot vs few-shot vs structured output;
- measure token usage and output variance;
- build a small “agent loop” lab independent of the main graph.

**Dependencies:** M0.

**Acceptance:**

- 12-question cards for all M1 concepts;
- can explain why the existing agent is not a chatbot;
- experiment E-01 recorded with outputs and findings;
- oral/written review passed.

**Resources:** DeepLearning.AI Agentic AI, LangChain Academy, official model docs.

---

### M2 — Agent Architecture and Framework Comparison

**Goal:** understand orchestration choices through comparable implementations.

**Frameworks:**

1. LangChain + LangGraph
2. CrewAI
3. Google Agent Development Kit (ADK)
4. OpenAI Agents SDK
5. LlamaIndex
6. Pydantic AI
7. Microsoft Agent Framework

**Common task:** a VPN support turn that retrieves one KB passage, asks for a missing employee name, and returns a structured answer. Add a tool call and an approval point where the framework supports it.

**Compare:** architecture, state, orchestration, tools, memory, HITL, streaming, evaluation/tracing, deployment, documentation, license, maturity, and developer experience.

**NEXUS feature/experiment:** E-02 framework parity matrix. At least three frameworks must be runnable; all seven must be studied and scored from official docs and a minimal smoke test where practical.

**Dependencies:** M1.

**Acceptance:**

- seven-framework matrix complete;
- common task contract and fixtures frozen;
- setup effort, LOC, latency, and failure modes measured;
- ADR recommending the NEXUS orchestration direction;
- no framework rewrite without approval.

---

### M3 — First Working Tool-Using Agent (Consolidation)

**Goal:** harden the existing agent instead of rewriting it.

**Topics:** tool schemas, validation, typed results, retries, timeouts, error taxonomy, tool permissions, idempotency, activity events, CLI/API compatibility.

**NEXUS feature/experiment:**

- typed tool registry around existing VPN tools;
- durable idempotency design (implementation may land in M7 with the checkpointer);
- machine-readable activity events;
- React/TypeScript shell against the existing SSE API;
- fallback route for the vanilla UI.

**Dependencies:** M2.

**Acceptance:**

- existing graph behavior and 66 tests preserved;
- new tool contract tests pass;
- React app builds, typechecks, streams, and renders tool activity;
- CLI still works;
- vanilla UI remains available as fallback.

**UI track:** U1 (React shell, streaming, history, errors, responsive layout).

---

### M4 — RAG Fundamentals and Document Ingestion

**Goal:** replace the single-PDF demo pipeline with a real, multi-source, cited ingestion pipeline.

**Topics:** traditional RAG, ingestion, parsing, cleaning, metadata, versioning, chunking, embeddings, vector databases, indexing, similarity search, citations, retrieval evaluation.

**NEXUS feature/experiment:**

- ingest VPN guide, support runbooks, FAQ, policy docs, and ticket-resolution notes;
- document manifests with source, version, owner, ACL tags, page/section;
- chunking comparison (fixed, recursive, semantic, sentence-window baseline);
- embedding comparison on the same gold set;
- Postgres + pgvector with HNSW/IVF experiment;
- citation contract: document ID, title, version, page/section, chunk ID, snippet;
- retrieval gold set and recall@k baseline.

**Dependencies:** M3; minimal eval from M0.

**Acceptance:**

- at least three source types ingested;
- every answer can cite source + location;
- retrieval gold set exists;
- recall@5 and citation accuracy measured;
- FAISS fallback still works;
- no answer silently presented without evidence when retrieval is required.

**UI track:** U2 begins citation rendering.

---

### M5 — Advanced RAG and Retrieval Optimization

**Goal:** learn each retrieval technique by measuring it, not by stacking buzzwords.

**Topics:** hybrid search/BM25, reranking, query rewriting, query decomposition, sentence-window retrieval, auto-merging retrieval, context optimization/compression, Google OKF, CAG, KV cache relevance, GraphRAG, KAG, RAG evaluation.

**Method:** one technique at a time, same corpus, same gold set, same answer model, same metrics.

**NEXUS feature/experiment:**

- E-07 hybrid vs dense;
- E-08 reranker comparison;
- E-09 query rewrite/decomposition;
- E-10 sentence-window;
- E-11 auto-merging;
- E-12 context compression;
- E-13 OKF packaging vs traditional RAG;
- E-14 CAG prototype and cost/latency analysis;
- E-15 GraphRAG/KAG experiment on a narrow VPN entity graph.

**Dependencies:** M4.

**Acceptance:**

- every technique has a comparison and a recommendation;
- improvements are reported with retrieval and answer metrics, not anecdotes;
- chosen stack is justified by measured quality, latency, and cost;
- GraphRAG/KAG remains optional unless it clearly wins;
- experiments reproducible from a manifest.

---

### M6 — Agentic RAG and Dynamic Retrieval

**Goal:** make retrieval a decision, not a fixed pipeline.

**Topics:** agentic RAG, query routing, iterative retrieval, sufficiency checks, multi-source retrieval, dynamic tool selection, citations, loop/cost control, RAG evaluation.

**NEXUS feature/experiment:**

- router chooses KB search, ticket history, structured VPN status, or no retrieval;
- retrieve → assess → refine loop with explicit stop conditions;
- coverage/sufficiency check before answering;
- citation-preserving synthesis across sources;
- compare single-shot RAG, agentic RAG, and GraphRAG (E-16);
- measure unnecessary retrievals, loop count, latency, and cost.

**Dependencies:** M5.

**Acceptance:**

- router accuracy target defined and measured;
- loop budget enforced;
- answers remain grounded and cited;
- agentic RAG beats or justifies its cost versus single-shot;
- failure modes documented (over-retrieval, loops, conflicting sources).

**UI track:** U2 shows retrieval activity and source cards.

---

### M7 — Tool Calling, MCP, and Human-in-the-Loop

**Goal:** make tools and approvals production-grade.

**Topics:** function calling, tool schemas, MCP, tool permissions, HITL, interrupts/resume, durable memory, consent, idempotency, audit trails, stopping conditions.

**NEXUS feature/experiment:**

- typed tool registry with permission metadata;
- MCP server exposing a safe subset of support tools;
- MCP client integration and comparison with direct binding (E-17);
- LangGraph checkpointer for durable threads;
- approval interrupt for ticket creation, VPN reactivation, provisioning, and ticket updates;
- resume after approval/denial and after process restart;
- durable consent/idempotency ledger;
- approval audit trail;
- approval cards in the React UI.

**Dependencies:** M3, M4, M6.

**Acceptance:**

- 100% of sensitive actions require approval by policy;
- approval survives restart;
- duplicate side effects are impossible after retry;
- denial path is clear and audited;
- MCP demo works and is documented;
- no raw chain-of-thought or secrets exposed.

**UI track:** U2 approval cards, waiting states, resume.

---

### M8 — Multi-Agent Systems and Autonomous Workflows

**Goal:** learn when multi-agent design helps and when it is expensive theater.

**Topics:** supervisor, handoff, delegation, collaboration, shared state, stopping conditions, reliability, evaluation.

**NEXUS feature/experiment:**

- supervisor + specialists (retrieval, diagnostics, ticketing) experiment;
- compare single-agent vs supervisor/handoff vs graph orchestration (E-18);
- measure task success, latency, tokens, cost, and failure modes;
- decide whether multi-agent is justified for NEXUS.

**Dependencies:** M7.

**Acceptance:**

- all three patterns implemented or credibly prototyped;
- comparison on the same scenario set;
- ADR with a clear recommendation;
- multi-agent remains opt-in if the single agent wins.

---

### M9 — Evaluation, Automated Testing, and LangSmith

**Goal:** make quality measurable and regressions visible.

**Topics:** agent eval, RAG eval, datasets, automated evaluation, retrieval/answer metrics, hallucination detection, LangSmith, tracing, debugging, failure analysis, regression, benchmarking, judge calibration.

**NEXUS feature/experiment:**

- curated multi-turn dataset (target: 50+ cases, including adversarial and approval cases);
- retrieval metrics: recall@k, MRR, nDCG, context precision/recall;
- answer metrics: faithfulness, relevance, completeness, citation support;
- task metrics: tool selection, task success, policy compliance, approval compliance;
- hallucination detection (E-19);
- human-labeled calibration set and judge agreement;
- LangSmith datasets, traces, and experiment comparison;
- automated regression gate in CI;
- failure taxonomy and reports.

**Dependencies:** M4–M8.

**Acceptance:**

- every release candidate runs the eval suite;
- judge calibration documented;
- CI blocks regressions beyond agreed thresholds;
- traces correlate request, turn, tool, retrieval, and evaluation;
- reports are reproducible and versioned.

---

### M10 — LLM Inference Optimization and Performance

**Goal:** understand and measure the cost/latency/quality frontier.

**Topics:** KV cache, prompt caching, quantization, vLLM/PagedAttention, inference optimization, throughput, concurrency, latency, tokens, cost, model selection.

**NEXUS feature/experiment:**

- E-20 prompt/KV cache impact;
- E-21 quantized local model experiment where practical;
- E-22 vLLM serving experiment where hardware permits;
- E-23 concurrency/throughput/latency load test;
- E-24 cost per successful task;
- model comparison matrix;
- apply safe optimizations and measure before/after.

**Dependencies:** M9.

**Acceptance:**

- p50/p95 latency, tokens, throughput, and cost reported;
- cache hit/miss and invalidation behavior understood;
- optimization does not break quality gates;
- hardware/cloud constraints and reproducibility documented;
- no benchmark claim without a runnable setup.

---

### M11 — Backend, Infrastructure, and Cloud Deployment

**Goal:** turn the demo into a deployable service with provider choices.

**Topics:** Python architecture, FastAPI/REST, database design, async processing, Docker, Cloud Run, resilience, retries/timeouts, logging/monitoring, cost management, AWS Bedrock, Azure OpenAI, GCP Vertex AI, provider abstraction.

**NEXUS feature/experiment:**

- backend module boundaries and OpenAPI contract;
- Postgres schema + migrations;
- async jobs for ingestion/evaluation where needed;
- retries, timeouts, circuit breakers, idempotency;
- structured logs, metrics, health/readiness;
- Docker + Compose;
- GitHub Actions CI/CD;
- Cloud Run deployment with managed secrets;
- provider adapters and swap test (E-25).

**Dependencies:** M9, M10.

**Acceptance:**

- one-command local startup;
- CI green on lint, tests, build, eval smoke;
- live Cloud Run deployment;
- provider swap without app rewrite;
- runbooks for deploy, rollback, and incidents;
- cost budget and alerts configured.

---

### M12 — Security, Governance, and Production Readiness

**Goal:** make the platform defensible, not just impressive.

**Topics:** ACLs, authN/authZ, prompt injection, data leakage, secure tools, guardrails, sensitive data, privacy/compliance, responsible AI, permissions, audit, OWASP LLM Top 10, NIST AI RMF.

**NEXUS feature/experiment:**

- authentication and role model;
- document-level ACL filtering at retrieval time;
- tenant/user isolation;
- prompt-injection test suite and defenses;
- PII detection/redaction in logs and traces;
- tool permission boundaries and approval policy;
- rate limiting and abuse controls;
- dependency/container scanning;
- audit logging and admin visibility;
- privacy/retention policy;
- OWASP/NIST assessment.

**Dependencies:** M7, M11.

**Acceptance:**

- ACL leak tests pass;
- injection red-team suite has no unresolved critical finding;
- no secrets/PII in logs, traces, or frontend bundles;
- sensitive tools require authorization + approval;
- security review signed off;
- incident response runbook exists.

---

### M13 — End-to-End NEXUS Integration and Benchmarking

**Goal:** integrate, benchmark, demonstrate, and explain the platform.

**Work:**

- integrate approved capabilities behind clean interfaces;
- run the full benchmark suite;
- compare baseline, NEXUS, and alternatives;
- complete the React UI and demo;
- verify all seven demo scenarios;
- finalize architecture, operations, security, and interview documentation.

**Dependencies:** M12.

**Acceptance:**

- live end-to-end demo without terminal interaction;
- all demo scenarios pass;
- benchmark report with quality, latency, cost, and reliability;
- architecture and decisions explainable without notes;
- final checklist complete or approved deferrals recorded.

---

## 6. Topic-to-Feature Map

| Topic | Milestone | NEXUS feature or experiment | Primary evidence |
| --- | --- | --- | --- |
| LLM/tokens/context | M1 | Token and context lab | E-01 |
| Prompting/structured output | M1 | Planner/judge prompt comparison | E-01 |
| Agentic AI/planning/ReAct | M1 | Existing graph walkthrough | Concept cards |
| Deterministic vs autonomous | M1 | Routing decision matrix | Design note |
| HITL/stopping conditions | M1/M7 | Approval interrupts | M7 tests |
| LangGraph/LangChain | M2 | Baseline parity | E-02 |
| CrewAI | M2 | Parity task | E-02 |
| Google ADK | M2 | Parity task | E-02 |
| OpenAI Agents SDK | M2 | Parity task | E-02 |
| LlamaIndex | M2 | Parity task | E-02 |
| Pydantic AI | M2 | Parity task | E-02 |
| Microsoft Agent Framework | M2 | Parity task | E-02 |
| Tool calling/function calling | M3/M7 | Typed tool registry | Tool tests |
| MCP | M7 | MCP server/client | E-17 |
| Memory | M7 | Durable checkpointer | Restart test |
| Multi-agent | M8 | Supervisor/specialists | E-18 |
| Reflection/self-correction | M3/M9 | Judge + correction | Regression suite |
| Traditional RAG | M4 | Multi-source ingestion | E-04 |
| Ingestion/preprocessing | M4 | Document pipeline | Manifest |
| Chunking | M4 | Strategy comparison | E-05 |
| Embeddings | M4/M5 | Model comparison | E-06 |
| Vector DB/indexing | M4 | pgvector + index | Migration |
| Similarity search | M4 | Top-k retrieval | Retrieval tests |
| Hybrid/BM25 | M5 | Hybrid retrieval | E-07 |
| Reranking | M5 | Reranker comparison | E-08 |
| Query rewriting/decomposition | M5/M6 | Query planner | E-09 |
| Sentence-window | M5 | Retrieval variant | E-10 |
| Auto-merging | M5 | Retrieval variant | E-11 |
| Context compression | M5 | Compression variant | E-12 |
| Google OKF | M5 | Knowledge package experiment | E-13 |
| CAG | M5 | Cache prototype | E-14 |
| KV cache | M5/M10 | Concept + cache benchmark | E-20 |
| GraphRAG | M5/M6 | Narrow entity graph | E-15 |
| KAG | M5/M6 | Knowledge graph experiment | E-15 |
| Agentic RAG | M6 | Router + iterative retrieval | E-16 |
| RAG evaluation | M4/M9 | Gold set + metrics | E-04/E-19 |
| Agent evaluation | M9 | Multi-turn suite | Eval report |
| Evaluation datasets | M9 | Versioned dataset | Dataset manifest |
| Automated evaluation | M9 | CI gate | CI run |
| Hallucination detection | M9 | Claim/evidence checks | E-19 |
| LangSmith | M9 | Traces/datasets | Trace URLs |
| Tracing/debugging | M9 | Correlated traces | Trace sample |
| Failure analysis | M9 | Taxonomy/reports | Report |
| Regression testing | M9 | Automated suite | CI |
| Benchmarking | M9/M10 | Quality/perf/cost | Benchmark report |
| KV/prompt caching | M10 | Cache benchmark | E-20 |
| Quantization | M10 | Local model variant | E-21 |
| vLLM | M10 | Serving benchmark | E-22 |
| Throughput/concurrency | M10 | Load test | E-23 |
| Latency/tokens/cost | M10 | Per-task metrics | E-23/E-24 |
| Model selection | M10 | Model matrix | E-24 |
| Python architecture | M11 | Modular backend | Review |
| FastAPI/REST | M11 | OpenAPI contract | Contract test |
| Database design | M11 | Postgres schema | Migration |
| Async processing | M11 | Ingestion/eval jobs | Job test |
| Docker | M11 | Images/Compose | Build |
| Cloud deployment | M11 | Cloud Run | Live URL |
| Resilience/retries/timeouts | M11 | Failure tests | Chaos test |
| Logging/monitoring | M11 | Logs/metrics | Dashboard |
| Cost management | M11 | Budget/alerts | Report |
| AWS Bedrock | M11 | Adapter | Contract test |
| Azure OpenAI | M11 | Adapter | Contract test |
| GCP Vertex AI | M11 | Adapter | Contract test |
| Provider independence | M11 | Swap test | E-25 |
| ACL | M12 | Retrieval-time filtering | Leak test |
| AuthN/AuthZ | M12 | Login/roles | Auth test |
| Prompt injection | M12 | Red-team suite | Report |
| Data leakage | M12 | DLP/log review | Report |
| Secure tool execution | M7/M12 | Permission policy | Tool tests |
| Guardrails | M12 | Input/output policy | Tests |
| Sensitive data | M12 | PII redaction | DLP test |
| Privacy/compliance | M12 | Policy/retention | Review |
| Responsible AI | M12 | Assessment | Review |
| Permission boundaries | M7/M12 | Role/tool matrix | Tests |
| React/TypeScript UI | U1–U3 | Enterprise chat | Build/demo |
| Streaming/activity/citations | U1/U2 | Chat UX | UI tests |
| History/approvals/errors | U1/U2 | Session UX | Demo |
| Responsive/a11y | U3 | Mobile/accessibility | Audit |

---

## 7. Framework Comparison Plan

### 7.1 Common task contract

**Input:** “My VPN keeps disconnecting. My name is Alice Johnson.”

**Required behavior:**

1. retrieve one relevant KB passage with a citation;
2. recognize that a ticket may be needed;
3. ask for consent before a sensitive action;
4. return a structured response with `answer`, `citations`, `next_action`;
5. expose a trace or event stream of the steps.

**Constraints:** same model where possible, same fixture, same timeout, same machine.

### 7.2 Evaluation matrix

| Criterion | Weight | Evidence |
| --- | --- | --- |
| Architecture clarity | 15% | Diagram + code structure |
| State/memory model | 15% | Multi-turn test |
| Tool integration | 15% | Working tool call |
| HITL/approvals | 10% | Interrupt/resume or documented gap |
| Streaming/activity | 10% | Event or token stream |
| Evaluation/tracing | 10% | Trace or eval integration |
| Deployment/operations | 10% | Build/run story |
| Documentation/maturity | 10% | Official docs review |
| Developer experience | 5% | Setup time + LOC |

Scores are evidence-based, not popularity-based. The output is an ADR, not a winner-takes-all ranking.

### 7.3 Deliverables

- `experiments/frameworks/` manifests and run instructions (created in M2, after approval);
- a comparison table in `EXPERIMENTS.md`;
- a decision record in `ARCHITECTURE.md`;
- a recommendation on whether NEXUS stays on LangGraph.

---

## 8. Cross-Cutting Tracks

### 8.1 Evaluation track

- M0: baseline harness, three existing cases, latency/tokens.
- M4: retrieval gold set and citation accuracy.
- M5: technique comparisons.
- M9: full multi-turn suite, judge calibration, CI gates.
- M13: final benchmark.

### 8.2 Security track

- M0: secrets, Git hygiene, dependency scan.
- M3/M7: tool permissions, approvals, idempotency.
- M11: secrets management, rate limits, container scanning.
- M12: auth, ACL, injection, PII, OWASP/NIST, incident response.

### 8.3 UI track

| Phase | Milestone | Scope |
| --- | --- | --- |
| U1 | M3 | React/TS shell, SSE streaming, history, errors, responsive layout |
| U2 | M4–M7 | citations, source panel, friendly activity, approval cards, resume |
| U3 | M11–M13 | polish, accessibility, mobile, demo mode, stakeholder readiness |

The vanilla UI remains available as a fallback until the React client reaches parity.

### 8.4 Observability track

- M0: request/turn IDs and structured logs.
- M9: LangSmith traces, datasets, eval correlation.
- M11: metrics, dashboards, alerts, OpenTelemetry.
- M13: benchmark and operational review.

### 8.5 Documentation track

Every milestone updates:

- `PROGRESS.md` (status, decisions, blockers);
- `CONCEPTS.md` (new cards);
- `HANDS_ON.md` (walkthrough);
- `EXPERIMENTS.md` (results);
- `DEBUGGING.md` (failures and fixes);
- `INTERVIEW_QUESTIONS.md` (new questions);
- `ARCHITECTURE.md` (decisions);
- `REQUIREMENTS_CHECKLIST.md` (evidence).

---

## 9. Measurable Evaluation Criteria

Targets marked “baseline” are set after M0; they must not be invented before measurement.

| Area | Metric | Initial target |
| --- | --- | --- |
| Retrieval | recall@5 on gold set | Baseline in M4, then improve |
| Retrieval | MRR / nDCG@10 | Baseline, then compare techniques |
| Grounding | citation support rate | ≥ 95% of factual claims supported |
| Grounding | unsupported-claim rate | < 5% on eval set |
| Answer quality | faithfulness / relevance / completeness | Judge + human calibration |
| Task success | correct tool sequence + resolution | ≥ 85% on curated scenarios |
| Tool policy | sensitive-action approval compliance | 100% |
| Reliability | duplicate side effects | 0 |
| Reliability | unhandled tool/LLM errors | 0 silent failures |
| Agentic RAG | router accuracy | ≥ 85% |
| Agentic RAG | unnecessary retrieval rate | Measured and reduced |
| Latency | p95 turn latency | Baseline, then agreed SLO |
| Cost | cost per successful task | Baseline, then budget |
| Evaluation | judge–human agreement | ≥ 80% or κ ≥ 0.6, calibrated |
| Security | critical ACL/injection findings | 0 open |
| UI | demo scenario completion | 7/7 |
| Accessibility | keyboard + screen-reader audit | No critical blockers |

These are starting gates, not permanent constants. Changes require an ADR and a recorded reason.

---

## 10. Resource Catalog

All links below were checked on 2026-12-11. User-provided links returned HTTP 200; additional official links were verified before inclusion. Do not add unverified links.

### 10.1 Courses and learning

- DeepLearning.AI — https://www.deeplearning.ai/
- Agentic AI course — https://www.deeplearning.ai/courses/agentic-ai
- LangChain Academy — https://academy.langchain.com/
- Stanford CS329Z — https://cs329z.stanford.edu/
- UNRAG — https://unrag.dev/docs/rag

### 10.2 Agent frameworks

- LangGraph docs — https://docs.langchain.com/oss/python/langgraph/overview
- CrewAI — https://docs.crewai.com/
- Google ADK — https://google.github.io/adk-docs/
- OpenAI Agents SDK — https://openai.github.io/openai-agents-python/
- LlamaIndex — https://docs.llamaindex.ai/
- Pydantic AI — https://ai.pydantic.dev/
- Microsoft Agent Framework — https://learn.microsoft.com/en-us/agent-framework/

### 10.3 RAG, retrieval, and knowledge

- Microsoft Agentic RAG — https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-agentic
- pgvector — https://github.com/pgvector/pgvector
- Neo4j GraphRAG — https://neo4j.com/labs/genai-ecosystem/graphrag/
- Neo4j GenAI docs — https://neo4j.com/docs/genai/
- Microsoft GraphRAG — https://microsoft.github.io/graphrag/
- Google OKF announcement — https://cloud.google.com/blog/products/ai-machine-learning/open-knowledge-format
- Google OKF repository — https://github.com/open-knowledge-format/open-knowledge-format

### 10.4 Tools, protocols, and backend

- Model Context Protocol — https://modelcontextprotocol.io/
- FastAPI — https://fastapi.tiangolo.com/
- Redis — https://redis.io/docs/latest/
- Docker — https://docs.docker.com/
- GCP Cloud Run — https://cloud.google.com/run/docs
- GitHub Actions — https://docs.github.com/en/actions
- OpenTelemetry — https://opentelemetry.io/docs/

### 10.5 Evaluation and observability

- LangSmith — https://docs.langchain.com/langsmith/home
- RAGAS — https://docs.ragas.io/
- DeepEval — https://docs.confident-ai.com/

### 10.6 Performance and inference

- vLLM — https://docs.vllm.ai/

### 10.7 Cloud AI platforms

- AWS Bedrock — https://aws.amazon.com/bedrock/
- Azure OpenAI — https://learn.microsoft.com/en-us/azure/ai-services/openai/
- GCP Vertex AI — https://cloud.google.com/vertex-ai/docs

### 10.8 Security, privacy, and responsible AI

- OWASP LLM Top 10 — https://genai.owasp.org/llm-top-10/
- NIST AI Risk Management Framework — https://www.nist.gov/itl/ai-risk-management-framework

### 10.9 Frontend

- React — https://react.dev/
- TypeScript — https://www.typescriptlang.org/
- Vite — https://vite.dev/
- Tailwind CSS — https://tailwindcss.com/

### 10.10 Canonical papers

| Topic | Paper |
| --- | --- |
| RAG | https://arxiv.org/abs/2005.11401 |
| ReAct | https://arxiv.org/abs/2210.03629 |
| Reflexion | https://arxiv.org/abs/2303.11366 |
| Self-RAG | https://arxiv.org/abs/2310.11511 |
| Corrective RAG | https://arxiv.org/abs/2401.15884 |
| Adaptive-RAG | https://arxiv.org/abs/2403.14403 |
| GraphRAG | https://arxiv.org/abs/2404.16130 |
| RAGAS | https://arxiv.org/abs/2309.15217 |
| Lost in the Middle | https://arxiv.org/abs/2307.03172 |
| Cache-Augmented Generation | https://arxiv.org/abs/2412.15605 |
| PagedAttention / vLLM | https://arxiv.org/abs/2309.06180 |
| MemGPT | https://arxiv.org/abs/2310.08560 |
| Toolformer | https://arxiv.org/abs/2302.04761 |
| Tree of Thoughts | https://arxiv.org/abs/2305.10601 |
| ReWOO | https://arxiv.org/abs/2305.18323 |
| LLM-as-a-Judge | https://arxiv.org/abs/2306.05685 |
| τ-bench | https://arxiv.org/abs/2406.12045 |
| RAGChecker | https://arxiv.org/abs/2408.08067 |

---

## 11. Effort and Cadence

This is a learning program, not a delivery sprint. A reasonable cadence is:

- **1–3 focused sessions per topic**, depending on depth;
- **one milestone at a time**, with a written gate review;
- **one experiment record per comparison**, not per thought;
- **a short retrospective** at each gate: what worked, what failed, what changes.

Do not optimize for calendar speed. Optimize for the ability to explain and reproduce.

---

## 12. What We Will Not Do

- We will not rewrite the agent from scratch to look modern.
- We will not add Redis, Neo4j, Kubernetes, or microservices without a measured need.
- We will not claim a technique “works” without a comparison.
- We will not hide failures or skip advanced topics.
- We will not put secrets or business logic in the frontend.
- We will not expose raw chain-of-thought, prompts, or terminal logs to users.
- We will not start M1 before G0 approval.

---

## 13. Approval Gates

| Gate | Required evidence | Status |
| --- | --- | --- |
| G0 | Audit + roadmap + checklist reviewed; hygiene plan approved; no code started | Pending |
| G1 | M1 concept cards + E-01 + review | Evidence complete; review pending |
| G2 | Seven-framework matrix + parity experiments + ADR | Evidence complete; review pending |
| G3 | Hardened agent + React shell + green tests | Not started |
| G4 | Multi-source RAG + pgvector + citations + gold set | Not started |
| G5 | Advanced RAG comparisons + recommendations | Not started |
| G6 | Agentic RAG router/loop + evaluation | Not started |
| G7 | MCP + durable HITL + checkpointer | Not started |
| G8 | Multi-agent comparison + decision | Not started |
| G9 | Full eval suite + LangSmith + CI gate | Not started |
| G10 | Performance/cost benchmark + optimization | Not started |
| G11 | Docker + CI/CD + cloud + provider swap | Not started |
| G12 | Security assessment + production readiness | Not started |
| G13/GF | Integrated benchmark + demo + final review | Not started |

**The immediate next step is G0 review. No implementation begins until the user explicitly approves this roadmap and checklist.**
