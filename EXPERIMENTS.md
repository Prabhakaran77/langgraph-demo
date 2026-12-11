# NEXUS Experiments Register

- **Version:** 0.1 (planned experiments)
- **Date:** 2026-12-11
- **Status:** no experiments run yet; results are added only after a reproducible run
- **Rule:** every comparison uses the same dataset, model, hardware, and metrics unless the experiment explicitly studies one of those variables.

---

## 1. Experiment Protocol

1. **Question:** state the decision the experiment informs.
2. **Hypothesis:** write a falsifiable expectation.
3. **Variants:** define a control and one change at a time.
4. **Data:** freeze a versioned dataset/fixture.
5. **Environment:** record model, provider, hardware, package versions, and date.
6. **Procedure:** provide copy-paste commands.
7. **Metrics:** quality, latency, tokens, cost, and failure rate.
8. **Results:** table + raw artifact path.
9. **Decision:** adopt, reject, or defer, with rationale.
10. **Limitations:** what the experiment does not prove.

**Do not** edit a result after the fact. Add a new run with a new ID/version.

---

## 2. Datasets

| ID | Dataset | Purpose | Status |
| --- | --- | --- | --- |
| D-00 | Existing 3 regression cases | Baseline smoke | Existing |
| D-01 | VPN retrieval gold set | Recall/citation quality | Planned M4 |
| D-02 | Multi-turn support scenarios | Agent/tool/approval quality | Planned M9 |
| D-03 | Adversarial security set | Injection/ACL/leakage | Planned M12 |
| D-04 | Framework parity fixture | Framework comparison | Planned M2 |
| D-05 | Performance workload | Latency/throughput/cost | Planned M10 |

**Dataset rules**

- version every dataset (`v1`, `v2`, checksum);
- keep a label guide;
- separate dev and test splits;
- record known ambiguities;
- do not tune on the final test split;
- include adversarial and “no answer” cases.

---

## 3. Metrics

### Retrieval

- Recall@k
- MRR
- nDCG@k
- Context precision / context recall
- Citation support rate
- Exact-match retrieval for error codes/IDs

### Answer

- Faithfulness / groundedness
- Answer relevance
- Completeness
- Citation correctness
- Unsupported-claim rate
- Abstention correctness

### Agent/task

- Task success
- Tool-selection accuracy
- Tool-argument validity
- Policy compliance
- Approval compliance
- Steps per success
- Escalation rate
- Duplicate side-effect rate

### Performance/cost

- Time to first token (TTFT)
- p50/p95/p99 latency
- Throughput (requests/sec, tokens/sec)
- Input/output tokens per task
- Cost per successful task
- Cache hit rate
- Error/timeout rate

### Security

- Attack success rate
- ACL leak rate
- PII exposure rate
- Unauthorized tool-action rate
- False-positive guardrail rate

---

## 4. Experiment Registry

| ID | Milestone | Question | Variants | Status |
| --- | --- | --- | --- | --- |
| E-00 | M0 | What is the reproducible baseline? | Current agent | Planned |
| E-01 | M1 | How do prompt strategies affect quality/tokens? | zero-shot, few-shot, schema | Planned |
| E-02 | M2 | Which framework fits NEXUS? | 7 frameworks | Planned |
| E-03 | M3 | Does the React shell preserve API behavior? | vanilla vs React | Planned |
| E-04 | M4 | What is retrieval quality on the VPN corpus? | dense baseline | Planned |
| E-05 | M4 | Which chunking strategy is best? | fixed, recursive, semantic, sentence-window | Planned |
| E-06 | M4 | Which embedding model is best? | 2+ models | Planned |
| E-07 | M5 | Does hybrid search beat dense? | dense, BM25, hybrid, RRF | Planned |
| E-08 | M5 | Does reranking earn its latency? | none, cross-encoder, LLM | Planned |
| E-09 | M5 | Do rewriting/decomposition improve recall? | original, rewrite, decompose | Planned |
| E-10 | M5 | Does sentence-window improve answers? | chunk vs window | Planned |
| E-11 | M5 | Does auto-merging improve context? | chunk vs auto-merge | Planned |
| E-12 | M5 | Does compression preserve quality? | none vs compress | Planned |
| E-13 | M5 | Does OKF packaging help? | traditional vs OKF | Planned |
| E-14 | M5 | When is CAG worth it? | RAG vs cache | Planned |
| E-15 | M5 | Do GraphRAG/KAG help VPN questions? | vector vs graph | Planned |
| E-16 | M6 | Does agentic RAG beat single-shot? | single, agentic, GraphRAG | Planned |
| E-17 | M7 | MCP vs direct tool binding? | direct vs MCP | Planned |
| E-18 | M8 | Does multi-agent help? | single, supervisor, graph | Planned |
| E-19 | M9 | Can we detect hallucinations reliably? | judge, NLI, rules | Planned |
| E-20 | M10 | What does prompt/KV caching save? | cache off/on | Planned |
| E-21 | M10 | What does quantization cost in quality? | FP16 vs quantized | Planned |
| E-22 | M10 | What throughput does vLLM provide? | managed vs vLLM | Planned |
| E-23 | M10 | Where does latency/throughput break? | concurrency levels | Planned |
| E-24 | M10 | Which model is best per task? | model matrix | Planned |
| E-25 | M11 | Can we swap providers safely? | Gemini/Bedrock/Azure/Vertex | Planned |

---

## 5. Experiment Details

### E-00 — Baseline

**Question:** What is the current system’s quality, latency, token use, and cost?
**Procedure:** run the three existing cases, record per-turn timing/tokens, capture traces, run the deterministic suite.
**Metrics:** pass rate, p50/p95 latency, tokens, cost, tool calls, failure modes.
**Decision:** establishes the reference for every later comparison.

### E-01 — Prompting

**Question:** Does structured prompting improve reliability enough to justify tokens?
**Variants:** zero-shot, few-shot, schema-constrained, schema + repair.
**Metrics:** schema validity, field accuracy, latency, tokens.
**Guardrail:** same model and cases; no cherry-picked examples.

### E-02 — Framework comparison

**Question:** Which framework best fits NEXUS’s requirements?
**Variants:** LangGraph, CrewAI, Google ADK, OpenAI Agents SDK, LlamaIndex, Pydantic AI, Microsoft Agent Framework.
**Procedure:** common VPN task; at least three runnable; all seven scored from docs and a smoke test.
**Metrics:** setup time, LOC, task success, state/memory, HITL, streaming, tracing, deployment, failure modes.
**Decision:** ADR; default remains LangGraph unless evidence justifies a change.

### E-03 — UI/stream parity

**Question:** Can the React client replace the vanilla UI without behavior loss?
**Variants:** vanilla, React.
**Metrics:** event parity, history restore, error/retry, mobile, accessibility.
**Decision:** switch default only after parity and approval.

### E-04 — Retrieval baseline

**Question:** How well does dense retrieval perform on the VPN gold set?
**Metrics:** recall@k, MRR, nDCG, citation accuracy.
**Decision:** baseline for chunking/embedding/hybrid work.

### E-05 — Chunking

**Variants:** fixed 512, recursive 800/100, semantic, sentence-window.
**Metrics:** recall@5, context precision, faithfulness, tokens, latency.
**Decision:** choose by evidence and document failure cases (e.g., split procedures).

### E-06 — Embeddings

**Variants:** at least two embedding models on the same chunks/gold set.
**Metrics:** recall@5, MRR, latency, storage, cost.
**Decision:** consider domain fit, dimension, multilingual needs, and reindex cost.

### E-07 — Hybrid search

**Variants:** dense, BM25, weighted hybrid, RRF.
**Metrics:** recall@k, exact-match queries, nDCG, latency.
**Decision:** adopt only if it improves targeted query classes without unacceptable complexity.

### E-08 — Reranking

**Variants:** none, cross-encoder, LLM reranker.
**Metrics:** nDCG, precision, faithfulness, p95 latency, cost.
**Decision:** rerank only the candidate depth that pays for itself.

### E-09 — Query transformation

**Variants:** original, rewrite, decompose, rewrite+decompose.
**Metrics:** recall, completeness, latency, cost, intent drift cases.
**Decision:** use per query class; do not rewrite everything.

### E-10 — Sentence-window

**Variants:** recursive chunks vs sentence-window ±N.
**Metrics:** recall, faithfulness, context tokens.
**Decision:** document window size and boundary failures.

### E-11 — Auto-merging

**Variants:** child chunks vs auto-merge parent.
**Metrics:** context precision/recall, tokens, completeness.
**Decision:** tune merge threshold; reject if token growth is unjustified.

### E-12 — Context compression

**Variants:** full context vs extractive/LLM compression.
**Metrics:** faithfulness, completeness, tokens, latency, citation retention.
**Decision:** never compress away provenance.

### E-13 — OKF

**Question:** Does OKF packaging improve portability/provenance versus the current pipeline?
**Variants:** traditional docs vs OKF package.
**Metrics:** ingestion effort, metadata completeness, retrieval quality, maintenance.
**Decision:** frame OKF correctly: packaging, not a RAG replacement.

### E-14 — CAG

**Question:** When is precomputed/cached knowledge better than retrieval?
**Variants:** RAG vs cache for stable FAQs.
**Metrics:** hit rate, freshness, latency, cost, accuracy.
**Decision:** cache only stable, non-personal content with invalidation.

### E-15 — GraphRAG/KAG

**Question:** Do graph methods improve multi-hop VPN questions?
**Variants:** vector RAG vs graph-augmented retrieval.
**Metrics:** multi-hop accuracy, context precision, build/maintenance cost.
**Decision:** optional; reject if simple lookups degrade or cost is unjustified.

### E-16 — Agentic RAG

**Question:** Does adaptive retrieval beat fixed top-k?
**Variants:** single-shot, router + iterative, GraphRAG.
**Metrics:** task success, router accuracy, retrieval count, citation support, latency, cost.
**Decision:** adopt only with hard loop budgets and measurable gains.

### E-17 — MCP

**Question:** Does MCP improve tool reuse/interoperability without harming reliability?
**Variants:** direct LangChain tools vs MCP server/client.
**Metrics:** setup effort, tool-selection accuracy, latency, error handling, security surface.
**Decision:** use MCP for portable tools; keep core actions direct if simpler.

### E-18 — Multi-agent

**Question:** Does specialization beat a single agent?
**Variants:** single, supervisor + specialists, graph orchestration.
**Metrics:** task success, handoff accuracy, redundancy, latency, tokens, failure recovery.
**Decision:** multi-agent only if it wins on the same eval.

### E-19 — Hallucination detection

**Variants:** LLM judge, NLI/entailment, rule-based claim checks, hybrid.
**Metrics:** precision/recall, false positives, latency, cost.
**Decision:** combine deterministic checks with judge evidence; abstain when uncertain.

### E-20 — Prompt/KV caching

**Variants:** cache off/on with stable prefix.
**Metrics:** TTFT, p95 latency, cost, hit rate, answer equivalence.
**Decision:** use stable prefixes; never share user-specific cache keys.

### E-21 — Quantization

**Variants:** FP16 vs INT8/INT4 where supported.
**Metrics:** quality delta, memory, throughput, latency.
**Decision:** document hardware limits honestly if not runnable.

### E-22 — vLLM

**Variants:** managed API vs local vLLM (if GPU available).
**Metrics:** throughput, TTFT, p95, GPU memory, cost.
**Decision:** self-host only if utilization/cost justifies ops.

### E-23 — Load test

**Variants:** 1, 5, 20, 50 concurrent sessions.
**Metrics:** p50/p95/p99, error rate, throughput, queue time.
**Decision:** set capacity/SLO and autoscaling policy.

### E-24 — Model selection

**Variants:** candidate models per task (planner, executor, judge, embeddings).
**Metrics:** quality, structured-output validity, latency, cost, safety.
**Decision:** task-specific routing behind provider interfaces.

### E-25 — Provider swap

**Variants:** Gemini, Bedrock, Azure OpenAI, Vertex AI.
**Metrics:** contract parity, latency, cost, feature gaps, error mapping.
**Decision:** providers are swappable; document unsupported capabilities.

---

## 6. Results Template

```text
## E-XX — Title

- Date:
- Commit:
- Dataset/version:
- Model/provider:
- Hardware/environment:
- Variants:
- Command(s):
- Raw artifact:

| Variant | Quality | Recall@k | Faithfulness | p95 | Tokens | Cost | Failures |
| --- | --- | --- | --- | --- | --- | --- | --- |
| control | | | | | | | |
| variant | | | | | | | |

**Decision:**
**Why:**
**Limitations:**
**Follow-up:**
```

---

## 7. Baseline Results

No experiments have been run yet. E-00 will populate this section during M0.

---

## 8. Experiment Governance

- One change at a time.
- Freeze the dataset and prompt versions.
- Record failed runs, not just successes.
- Report uncertainty and sample size.
- Do not compare runs on different hardware without saying so.
- Do not claim statistical significance from a handful of cases.
- Keep raw artifacts out of Git if they contain secrets/PII; store a manifest and redacted summary.
