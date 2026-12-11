# NEXUS Interview Question Bank

- **Version:** 0.1
- **Date:** 2026-12-11
- **Purpose:** turn project work into explanations you can defend without notes.
- **How to use:** answer aloud first, then check the key points. Add your own project evidence and numbers.

> Answer keys are prompts, not scripts. Strong answers include a trade-off, a failure mode, and a measurement.

---

## 1. Project and Architecture

1. **What is NEXUS?**
   An evolving enterprise AI support platform built on the existing VPN agent, adding RAG, agentic retrieval, tools/MCP, approvals, evaluation, performance, deployment, and security.

2. **Why not rewrite the existing agent?**
   It works, has deterministic tests, and encodes real business rules. Rewriting would risk regressions and lose a valuable baseline. We evolve behind stable interfaces.

3. **Why a modular monolith?**
   One domain, small team, early scale. Clear modules reduce complexity; services add network, deployment, and consistency costs without evidence.

4. **Walk through a chat request.**
   Auth → session/thread → user message → planner → executor/tools or retrieval → evaluator → correction/finalize → stream events → persist checkpoint/audit.

5. **What is the hardest part of this system?**
   Reliable grounding and safe tool use. The model is not the system; deterministic policy, retrieval quality, state, and evaluation are.

6. **Where does state live?**
   Today: process memory plus `carry_state()`. Target: LangGraph checkpointer + Postgres for conversations/approvals/idempotency; Redis only if measured.

7. **How do you keep the CLI and web UI compatible?**
   Shared compiled graph and `carry_state()`; API adapters translate events; regression tests cover both; legacy UI remains until parity.

8. **What would you change first?**
   Rotate secrets and clean Git tracking, then baseline metrics/eval before changing behavior.

9. **How do you decide to add a technology?**
   A measured problem, a documented alternative, an experiment, and an ADR. If the simpler option passes the gate, keep it.

10. **What does “production-ready” mean here?**
    Durable state, auth/ACL, observability, eval gates, resilience, cost controls, deployment/rollback, and a tested incident path.

---

## 2. LLM and Agent Fundamentals

11. **What is an agent?**
    An LLM-driven loop that observes state, selects actions/tools, and iterates toward a goal under policies and budgets.

12. **Agent vs chatbot?**
    A chatbot generates a response; an agent can plan, act, observe results, and adapt across steps.

13. **Deterministic vs autonomous?**
    Deterministic paths are testable and safe; autonomous paths handle ambiguity. Use autonomy only where it adds value.

14. **What is ReAct?**
    Interleaving reasoning, action, and observation. It improves adaptation but can loop and needs budgets.

15. **Planning vs ReAct?**
    Planning decomposes upfront; ReAct adapts step by step. NEXUS uses both: planner for structure, executor for dynamic tools.

16. **What is reflection?**
    Critiquing and revising output/trajectory. It helps but adds cost and can be sycophantic; deterministic guards remain primary.

17. **What is memory?**
    Short-term conversation/state, durable checkpoints, and optional long-term user/knowledge memory. Each has privacy and staleness trade-offs.

18. **What is HITL?**
    Human approval or input at a decision point. It requires durable interrupts, exact-action binding, expiry, and audit.

19. **What is a stopping condition?**
    A budget or predicate that ends the loop: steps, tokens, time, cost, success, denial, or escalation.

20. **Why can multi-agent be worse?**
    Coordination overhead, duplicated work, lost context, latency, cost, and harder debugging. Use it only with evidence.

21. **What is MCP?**
    An open protocol for exposing tools/resources/prompts to AI apps. It improves interoperability but adds security/ops surface.

22. **How do you prevent tool misuse?**
    Typed schemas, allowlists, least privilege, authorization, approvals, idempotency, timeouts, and audit.

---

## 3. Frameworks

23. **Why LangGraph?**
    Explicit state graph, checkpoints, interrupts, streaming, and LangSmith integration fit auditable support workflows.

24. **LangGraph vs CrewAI?**
    LangGraph is lower-level/explicit; CrewAI is role/task-oriented and faster to prototype collaboration. Choose by control and observability needs.

25. **LangGraph vs OpenAI Agents SDK?**
    OpenAI’s SDK is lightweight with handoffs/guardrails/tracing; LangGraph is model-agnostic and graph-centric. Provider flexibility and HITL maturity matter.

26. **When would LlamaIndex win?**
    Ingestion/indexing/query-heavy RAG with less custom orchestration. Evaluate its agent/workflow fit.

27. **Why Pydantic AI?**
    Typed, Pythonic agents and structured validation; strong testability, smaller ecosystem.

28. **What about Google ADK / Microsoft Agent Framework?**
    Evaluate ecosystem fit, deployment, state/HITL, tracing, and lock-in. Do not choose on branding.

29. **How do you compare frameworks fairly?**
    Same task, model, fixture, machine, timeout, and metrics; score architecture, state, tools, HITL, tracing, deployment, and DX.

30. **Would you switch frameworks after M2?**
    Only with an ADR showing a material advantage and a migration/rollback plan.

---

## 4. RAG

31. **What is RAG?**
    Retrieve external evidence and add it to generation to ground answers without retraining.

32. **What are the main failure points?**
    Ingestion, chunking, embeddings, retrieval, reranking, context selection, generation, citations, and freshness.

33. **How do you choose chunk size?**
    By evaluation on the corpus: recall, context precision, faithfulness, tokens, and procedure integrity. There is no universal size.

34. **Dense vs BM25?**
    Dense handles paraphrase; BM25 handles exact terms/IDs. Hybrid often wins for technical support.

35. **What is reranking?**
    A second-stage relevance model over candidates. It improves precision but adds latency/cost.

36. **Why query rewriting?**
    Conversational/ambiguous queries retrieve poorly. Rewriting helps recall but can drift from intent.

37. **What is sentence-window retrieval?**
    Retrieve small units, expand to neighboring context. Balances precision and context.

38. **What is auto-merging?**
    Merge child chunks into a parent when enough siblings match. Restores context without huge chunks.

39. **What is context compression?**
    Filtering/summarizing context to reduce noise and tokens. It can remove critical caveats; evaluate faithfulness.

40. **What is GraphRAG?**
    Graph-based retrieval over entities/relations/communities for multi-hop or global questions. High build/maintenance cost.

41. **What is KAG?**
    Knowledge-augmented generation using structured knowledge/graphs with reasoning and provenance.

42. **What is agentic RAG?**
    The agent decides whether/where/how often to retrieve and checks sufficiency. More adaptive, more expensive, more failure modes.

43. **What is CAG?**
    Cache-augmented generation: reuse precomputed/cached knowledge/context. Good for stable, high-frequency content; stale-cache risk.

44. **What is OKF?**
    An open knowledge packaging format. It standardizes representation/provenance; it does not replace retrieval or guarantee grounding.

45. **How do you evaluate RAG?**
    Separate retrieval (recall@k, MRR, nDCG, context precision/recall) from generation (faithfulness, relevance, completeness, citation support).

46. **How do you prevent stale answers?**
    Versioned documents, checksums, reindex jobs, cache invalidation, freshness metadata, and eval cases for changed policies.

47. **How do you cite sources?**
    Stable document/chunk IDs, page/section, snippet, version; verify claim-evidence support; never fabricate a citation.

---

## 5. Evaluation and Observability

48. **Why is agent evaluation hard?**
    Multi-step trajectories, tool effects, non-determinism, and multiple valid paths. Output-only checks miss policy/tool failures.

49. **What makes a good eval dataset?**
    Representative, versioned, labeled, diverse, adversarial, and large enough to detect meaningful change.

50. **How do you evaluate tool use?**
    Expected/forbidden tools, argument validity, order/prerequisites, policy compliance, and side-effect idempotency.

51. **How do you calibrate an LLM judge?**
    Human-label a sample, measure agreement (e.g., Cohen’s kappa), inspect disagreements, and adjust rubric/examples.

52. **What is hallucination detection?**
    Claim extraction + evidence support/entailment + rules/judges; measure precision/recall, not just accuracy.

53. **What is LangSmith?**
    Tracing/eval/monitoring for LLM apps. Useful for traces, datasets, and experiment comparison; watch cost and data residency.

54. **What do you trace?**
    Request/turn, graph nodes, prompts (redacted), retrieval, tool calls, judge, latency, tokens, cost, and terminal status.

55. **How do you debug an agent?**
    Reproduce, capture trace/state, find the first divergence, isolate, fix, add a regression test.

56. **How do you prevent regressions?**
    Deterministic unit tests + versioned eval suite + CI gates + canary/rollback.

57. **What is a good release gate?**
    Tests green, eval thresholds met, no critical security findings, latency/cost within budget, and rollback ready.

58. **Why not rely on one aggregate score?**
    It hides failure types. Use retrieval/answer/task/safety metrics and inspect cases.

58a. **How do you join a user report, an SSE event, an evaluation record, and a LangSmith trace?**
    Generate a `request_id` and `turn_id` at the API/CLI boundary, put them in `run_config` metadata, attach them to every SSE payload and response header, and emit one JSON `turn_completed` log with latency, token totals, tool counts, score, and terminal status. The same IDs make LangSmith traces and local logs joinable without exposing prompts or secrets.

58b. **Why report zero tokens in scripted tests?**
    Scripted LLMs do not return provider usage metadata. The telemetry schema stays stable, but only live/provider-backed runs produce meaningful token totals. Treating zero as “free” would be a metric bug.

---

## 6. Performance and Cost

59. **What is KV cache?**
    Cached attention keys/values for prior tokens, avoiding recomputation during generation.

60. **What is prompt caching?**
    Reusing processed prompt prefixes across requests. Savings depend on stable prefixes and provider support.

61. **What is quantization?**
    Lower-precision weights/activations to reduce memory and increase throughput, with possible quality loss.

62. **What is vLLM/PagedAttention?**
    A high-throughput serving system using paged KV cache and continuous batching.

63. **How do you optimize latency?**
    Profile spans, reduce prompt/context, cache, stream, parallelize, choose models, cap loops, and fix the true bottleneck.

64. **How do you measure cost?**
    Cost per successful task, attributed by model/task/tenant, including retries and evals.

65. **Throughput vs latency?**
    Batching improves throughput but can worsen per-request latency. Measure both and set SLOs.

66. **How do you choose a model?**
    Task-specific quality, structured output, latency, cost, context, safety, availability, and vendor risk.

---

## 7. Backend and Deployment

67. **Why FastAPI?**
    Typed validation, async support, OpenAPI, and clean streaming integration.

68. **How do you design the database?**
    Postgres for relational + pgvector; explicit schema/migrations; tenant/ACL columns; indexes; transactions; backups.

69. **When do you add async jobs?**
    When work exceeds request timeouts or needs retries/isolation: ingestion, reindex, batch eval.

70. **How do you handle retries?**
    Only safe/idempotent operations; exponential backoff with jitter; timeouts; circuit breakers; no blind retry of side effects.

71. **How do you deploy?**
    Docker → CI → Cloud Run → managed Postgres/secrets; health checks, rollback, budgets.

72. **How do you avoid provider lock-in?**
    Chat/embedding/rerank/vector/tracer interfaces + adapters + contract tests.

73. **How do you handle SSE in production?**
    Disable proxy buffering, handle reconnect/ordering, keep streams bounded, and test cold starts/timeouts.

74. **What is your rollback plan?**
    Previous image/revision + DB snapshot + feature flag; documented and rehearsed.

---

## 8. Security and Governance

75. **What is document-level ACL?**
    Restricting retrieval/answers to documents the user may access; enforce on every retrieval path and test leaks.

76. **What is prompt injection?**
    Malicious instructions in input or retrieved content that try to override policy. Treat content as untrusted; use least privilege and approvals.

77. **How do you prevent data leakage?**
    ACLs, minimization, redaction, tenant isolation, safe logs/traces, output filters, and canary tests.

78. **How do you secure tools?**
    Typed validation, authorization, least privilege, approvals, idempotency, sandboxing, timeouts, audit.

79. **How do you handle PII?**
    Classify, minimize, redact logs/traces, define retention/deletion, and test.

80. **What is responsible AI here?**
    Human authority over sensitive actions, transparency, audit, fairness/safety evaluation, and clear limitations.

81. **How do you map to OWASP/NIST?**
    Use OWASP LLM Top 10 as a threat checklist and NIST AI RMF as a governance framework; map controls, evidence, and owners.

---

## 9. UI and Product

82. **Why React + TypeScript?**
    Component maintainability, type safety, ecosystem, accessibility tooling, and enterprise polish. In NEXUS the typed client consumes the frozen SSE contract and the vanilla UI stays as fallback until parity.

83. **How do you stream safely?**
    SSE with ordered events, abort/retry, no secrets/prompts, sanitized markdown, and a terminal event exactly once. NEXUS also normalizes unknown payloads defensively and keeps the last user turn for retry.

84. **How do you show agent activity without chain-of-thought?**
    Emit semantic activity events (searching docs, creating ticket), not raw reasoning or logs. NEXUS versions the activity array and keeps timeline/activity derived from backend execution.

85. **How do you design citations?**
    Source cards with document/page/section/snippet, linked to the claim, and a clear “unverified” state.

86. **How do you handle errors?**
    User-safe messages, retry with idempotency, no stack traces, and a support path.

87. **How do you make it accessible?**
    Keyboard navigation, focus management, ARIA, contrast, reduced motion, and screen-reader testing.

88. **What makes a good demo?**
    Real backend, real retrieval, citations, follow-up memory, ticket creation, approval, graceful failure, and no terminal.

---

## 10. System Design Scenarios

89. **Design a multi-tenant support agent.**
    Auth/tenant isolation, ACL-filtered retrieval, per-tenant quotas, encrypted data, audit, eval per tenant, and deletion.

90. **A policy document changed. How do you update answers?**
    Version/checksum, reindex, invalidate caches, run freshness evals, and communicate the change.

91. **The judge passes a wrong answer. What do you do?**
    Add deterministic checks, inspect judge calibration, improve evidence/citations, add a regression case, and consider human review.

92. **Tool calls are duplicated after a retry. What is missing?**
    Durable idempotency keys + unique constraints + no blind retry of side effects.

93. **Latency doubled after adding reranking. How do you decide?**
    Measure quality gain vs p95/cost; rerank fewer candidates, use a faster model, or reject the change.

94. **A retrieved document contains an injection. How do you respond?**
    Treat as untrusted, block tool escalation, isolate content, add a red-team case, and review the retrieval/ACL path.

95. **How would you scale to 10k concurrent users?**
    Stateless API, durable shared state, queueing, autoscaling, provider quotas, caching, DB pooling, and load tests. Revisit services only if needed.

96. **How do you prove the system is better than the baseline?**
    Same dataset, same metrics, multiple runs, quality + latency + cost + safety, and a documented decision.

---

## 11. Behavioral and Learning Questions

97. **Tell me about a failure you debugged.**
    Use a real NEXUS case: symptom, trace, root cause, fix, regression test, lesson.

98. **How do you learn a new framework?**
    Read official docs, build the same task, compare trade-offs, measure, and document.

99. **How do you avoid tutorial hell?**
    One evolving project, experiments with metrics, and explaining decisions without notes.

100. **What would you do differently?**
    Clean repository hygiene and baseline evaluation earlier; avoid adding technology before measuring the problem.

---

## 12. Mock Interview Format

**60 minutes**

- 10 min: project walkthrough
- 15 min: RAG deep dive
- 15 min: agent/tool/HITL design
- 10 min: evaluation/performance
- 10 min: security/system design

**Rubric**

| Dimension | Weight |
| --- | --- |
| Correctness and depth | 30% |
| Trade-off reasoning | 25% |
| Evidence and measurement | 20% |
| Failure/security awareness | 15% |
| Communication | 10% |

A strong answer names the decision, the alternative, the metric, and the failure mode.
