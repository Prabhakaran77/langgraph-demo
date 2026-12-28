# NEXUS Experiments Register

- **Version:** 0.5
- **Date:** 2026-12-13
- **Status:** E-00–E-03 recorded; E-04–E-06 designed and blocked on key rotation; E-07–E-25 implementations and offline harnesses recorded; M13 integrated offline benchmark recorded (live/GPU/cloud comparisons blocked). Results are added only after a reproducible run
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
| D-01 | VPN retrieval gold set | Recall/citation quality | Designed (`rag-gold-v1`, 30 cases; awaiting M4 approval) |
| D-02 | Multi-turn support scenarios | Agent/tool/approval quality | Planned M9 |
| D-03 | Adversarial security set | Injection/ACL/leakage | Planned M12 |
| D-04 | Framework parity fixture | Framework comparison | Complete (v`m2-v1`, M2) |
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
| E-00 | M0 | What is the reproducible baseline? | Current agent | Complete |
| E-01 | M1 | How do prompt strategies affect quality/tokens? | zero-shot, few-shot, schema | Complete (small sample) |
| E-02 | M2 | Which framework fits NEXUS? | 7 frameworks | Complete (3 task-runnable) |
| E-03 | M3 | Does the React shell preserve API behavior? | vanilla vs React | Partial (event parity, history, errors, mobile) |
| E-04 | M4 | What is retrieval quality on the VPN corpus? | FAISS, pgvector exact, HNSW, IVFFlat | Designed (not run) |
| E-05 | M4 | Which chunking strategy is best? | fixed, recursive, heading-aware, sentence-window, semantic (optional) | Designed (not run) |
| E-06 | M4 | Which embedding dimension is best? | Gemini 768, 1536, optional 3072 halfvec | Designed (not run) |
| E-07 | M5 | Does hybrid search beat dense? | dense, BM25, hybrid, RRF | Complete offline (technique + harness; live quality comparison blocked) |
| E-08 | M5 | Does reranking earn its latency? | none, cross-encoder, LLM | Complete offline (technique + harness; live quality comparison blocked) |
| E-09 | M5 | Do rewriting/decomposition improve recall? | original, rewrite, decompose | Complete offline (rewrite/decompose tests; live comparison blocked) |
| E-10 | M5 | Does sentence-window improve answers? | chunk vs window | Complete offline (window tests; live comparison blocked) |
| E-11 | M5 | Does auto-merging improve context? | chunk vs auto-merge | Complete offline (merge tests; live comparison blocked) |
| E-12 | M5 | Does compression preserve quality? | none vs compress | Complete offline (compression tests; live comparison blocked) |
| E-13 | M5 | Does OKF packaging help? | traditional vs OKF | Designed (not run) |
| E-14 | M5 | When is CAG worth it? | RAG vs cache | Complete offline (0.99 cache hit ratio) |
| E-15 | M5 | Do GraphRAG/KAG help VPN questions? | vector vs graph | Complete offline (impl + tests; live comparison blocked) |
| E-16 | M6 | Does agentic RAG beat single-shot? | single, agentic, GraphRAG | Complete offline (router + tests; live comparison blocked) |
| E-17 | M7 | MCP vs direct tool binding? | direct vs MCP | Complete offline (MCP server/client + tests; latency comparison blocked) |
| E-18 | M8 | Does multi-agent help? | single, supervisor, graph | Complete offline (orchestrator + tests; quality comparison blocked) |
| E-19 | M9 | Can we detect hallucinations reliably? | judge, NLI, rules | Complete offline (heuristic + fixtures; human calibration blocked) |
| E-20 | M10 | What does prompt/KV caching save? | cache off/on | Complete offline (prompt-cache proxy) |
| E-21 | M10 | What does quantization cost in quality? | FP16 vs quantized | Blocked (GPU/model) |
| E-22 | M10 | What throughput does vLLM provide? | managed vs vLLM | Blocked (GPU) |
| E-23 | M10 | Where does latency/throughput break? | concurrency levels | Complete offline harness; production load test blocked |
| E-24 | M10 | Which model is best per task? | model matrix | Model matrix recorded; live quality comparison blocked |
| E-25 | M11 | Can we swap providers safely? | Gemini/Bedrock/Azure/Vertex | Contract-tested offline; live calls blocked |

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
**Procedure:** run the same backend, exercise a live VPN turn, abort/retry, reload history, switch conversations, and check mobile/desktop layouts.
**Metrics:** event parity, history restore, error/retry, mobile, accessibility.
**Decision:** switch default only after parity and approval.
**Status:** partial — the React shell passes event, history, error/retry, and responsive checks; citations, approvals, durable history, and the full accessibility audit remain.

### E-04 — Retrieval baseline

**Status:** implemented, **not run with live embeddings** — blocked until key rotation is confirmed. The offline pgvector smoke used fake hash embeddings and is pipeline proof only, not retrieval-quality evidence. Full plan: `docs/M4_RAG_DESIGN.md` §16.2.
**Question:** How well does dense retrieval perform on the VPN gold set, and which backend/index should M5 start from?
**Data:** `m4-corpus-v1`; `rag-gold-v1` (30 provisional cases; labels not yet reviewed).
**Code:** `experiments/rag/gold.py`; offline metric tests in `tests/test_rag_metrics.py`.
**Variants:** FAISS rebuilt at 1536 dimensions; pgvector exact; pgvector HNSW; pgvector IVFFlat.
**Metrics:** recall@1/3/5/10, MRR, nDCG@5, context precision, p50/p95 latency, index size, zero-hit rate, restricted-document leakage (must be 0).
**Procedure:** ingest recursive chunks at 1536 dimensions; build each index; run the same 30 query vectors; record raw hits.
**Decision:** choose the default backend/index for M5. Prefer HNSW if recall is within 1–2 points of exact and latency is acceptable.
**Limitations:** synthetic corpus, 30 cases, one model, one machine; latency is indicative, not a production benchmark.

### E-05 — Chunking

**Status:** implementation complete for fixed, recursive, heading, sentence, structure, sliding-window, parent-child, and embedding-based semantic strategies; **comparison not run with live embeddings** — blocked until key rotation. Semantic strategies use the configured embedding provider and fail closed on provider errors; legacy unconfigured calls use a labeled offline probe. Full plan: `docs/M4_RAG_DESIGN.md` §16.3.
**Question:** Which chunking strategy preserves VPN procedures and citation quality best?
**Variants:** fixed 1,200; recursive 1,600/200; heading-aware; sentence-window; structure; sliding-window; parent-child; semantic (configured embeddings, with labeled offline probe when unconfigured).
**Metrics:** recall@5, MRR, context precision, citation accuracy (10 sampled answers), context tokens, ingestion time, split-procedure failures.
**Procedure:** ingest each strategy into an isolated schema with the same 1536-dimensional model; run the same 30 queries at k=5; no generation except the 10-turn citation audit.
**Decision:** choose the default strategy for M5; prefer heading-aware when recall ties and procedure structure is better.
**Limitations:** character-based sizes, synthetic content, semantic quality still requires live embedding evaluation, small manual citation audit.

### E-06 — Embeddings

**Status:** candidate configured as `gemini-embedding-2` at 1,536 dimensions; **not run** — blocked until key rotation. Full plan: `docs/M4_RAG_DESIGN.md` §16.4.
**Question:** Does 1536-dimensional MRL preserve retrieval quality versus 768, and is 3072 worth the index complexity?
**Variants:** `gemini-embedding-2` at 768, 1536, and optional 3072 with `halfvec`.
**Metrics:** recall@5, MRR, storage bytes per chunk and index, query latency, embedding cost.
**Procedure:** same recursive chunks and gold set; re-embed each dimension; compare; no answer generation.
**Decision:** confirm 1536 unless 768 is within the agreed tolerance and materially cheaper; document if 3072 is not run.
**Limitations:** one model, synthetic corpus, MRL dimensions are not independent models.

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

### E-00 — Baseline (live Gemini, fixed 3-case dataset)

- **Date:** 2026-12-11
- **Branch:** `latest`
- **Dataset/version:** `eval_dataset.json` v1.0, 3 cases
- **Model/provider:** `gemini-3.1-flash-lite` via `langchain-google-genai`; Gemini embeddings through the OpenAI-compatible endpoint
- **Hardware/environment:** macOS arm64, Python 3.12.16, `langgraph==1.2.9`, `langchain==1.3.14`
- **Command:** `.venv/bin/python -m support_agent.regression --no-persist --json-out reports/baseline_eval_2026-12-11.json`
- **Raw artifact:** `reports/baseline_eval_2026-12-11.json`
- **Deterministic suite at the same commit:** `72 passed, 2 skipped` (`.venv/bin/pytest -o addopts='' -q`)
- **Live integration checks:** `RUN_LIVE_TESTS=1 pytest tests/test_live_integrations.py` → 2 passed

| Case | Checks | Judge score | Latency | Tokens | Failure |
| --- | --- | --- | --- | --- | --- |
| `kb-install-windows` | pass | 100 | 16.8 s | 7,724 | — |
| `ticket-then-consented-status-check` | 4/5 checks | 0 (unverified) | 327.7 s | 29,951 | Judge timed out/unavailable after 503/504 responses |
| `missing-name-no-ticket` | 3/5 checks | 0 (unverified) | 72.2 s | 867 | Model returned no useful draft; judge unavailable |
| **Total** | **1/3 passed** | — | **415.7 s** | **38,542** | pass rate 33.3% |

**Findings**

1. The deterministic suite is green; the live baseline is dominated by transient
   Gemini `503 UNAVAILABLE` and `504 DEADLINE_EXCEEDED` responses, not by a
   deterministic graph defect.
2. The successful case confirms the full path — planner, RAG tool, grounded
   answer, verified judge — works end to end.
3. The two failures are recorded honestly and become regression targets for M9.
   They must not be hidden by raising timeouts or auto-passing the judge.
4. Token and latency capture now works through LangChain usage metadata and the
   M0 observability module.

**Decision:** Accept this as the M0 baseline. Do not tune prompts against these
three cases yet; expand the dataset and rerun after key rotation and stable
provider capacity.

**Limitations:** One live run, three cases, external provider outages, and no
human-labelled ground truth. This is a smoke baseline, not a quality benchmark.

---

### E-01 — Prompting (live Gemini, five synthetic extraction cases)

- **Date:** 2026-12-11
- **Branch:** `latest`
- **Dataset/version:** `labs/m1_fundamentals.py` `CASES`, v1.0, 5 hand-written VPN extraction cases
- **Model/provider:** `gemini-3.5-flash-lite` via `langchain-google-genai`
- **Why this model:** `gemini-3.1-flash-lite` was returning `503 UNAVAILABLE`
  during the baseline window; `gemini-3.5-flash-lite` answered a smoke prompt and
  was used for this experiment. The model is an explicit variable, not a silent
  default change.
- **Command:** `GEMINI_MODEL=gemini-3.5-flash-lite .venv/bin/python labs/m1_fundamentals.py --live --json-out reports/m1_fundamentals_2026-12-11.json`
- **Raw artifact:** `reports/m1_fundamentals_2026-12-11.json`
- **Deterministic lab tests:** `.venv/bin/pytest -o addopts='' -q tests/test_m1_lab.py` → 5 passed

| Variant | Cases passed | Errors | Failure detail |
| --- | --- | --- | --- |
| Zero-shot JSON | 4/5 | 1 | `ios-disconnects`: invalid control character inside the JSON string |
| Few-shot JSON | 5/5 | 0 | — |
| Schema-constrained (Pydantic) | 5/5 | 0 | — |

**Token comparison (input text only, Gemini tokenizer):**

| Case | Gemini tokens | Word+punctuation baseline |
| --- | --- | --- |
| `windows-691` | 22 | 17 |
| `mac-after-update` | 14 | 14 |
| `ticket-request` | 15 | 15 |
| `ios-disconnects` | 18 | 15 |
| `missing-name` | 10 | 10 |

**Embedding sanity check:** query `install VPN client Windows` scored 0.9041
against the Windows install question, 0.8605 against the Windows download
question, and 0.6649 against an unrelated iPhone disconnect question. Ranking is
correct, but absolute cosine values are not comparable across embedding models.

**Findings**

1. Free-form JSON prompting is brittle: zero-shot failed on escaping even with a
   capable model. Few-shot examples fixed the observed failure.
2. Schema-constrained output was the most reliable variant and did not need
   prompt-level JSON formatting instructions.
3. The word+punctuation token estimate is close but not identical to Gemini's
   tokenizer; never use it for billing or context-window decisions.
4. Normalize platform values before scoring (`Windows 11` → `Windows`,
   `MacBook` → `macOS`, `iPhone` → `iOS`); exact string matching produces false
   negatives.
5. This is five synthetic cases and one run. It is enough to choose structured
   output as the default for extraction, not enough to claim a general quality
   improvement.

**Decision:** Prefer schema-constrained structured output for machine-read
fields; keep few-shot examples when the model must emit free-form JSON. Adopt
structured output as the extraction default for later milestones.

**Limitations:** Tiny dataset, one model, one run, no latency/cost comparison
across variants, and no schema-repair loop yet (planned for M9). Provider
capacity changed between E-00 and E-01, so the two experiments are not directly
comparable.

---

### E-02 — Framework parity (deterministic task, seven-framework matrix)

- **Date:** 2026-12-11
- **Branch:** `latest`
- **Contract:** `experiments/frameworks/task_contract.py`, version `m2-v1`
- **Fixtures:** 3 cases — disconnect with name, disconnect without name, Windows install
- **What is compared:** orchestration, typed state, tools, approval point, activity events, packaging, and LOC
- **What is not compared:** answer quality or model behavior
- **Task-runnable:** LangGraph 1.2.9, Pydantic AI 2.80.0, LlamaIndex Workflows 0.14.26 (3/3 cases each)
- **Install+import smoke:** all seven frameworks
- **Raw artifact:** `reports/m2_framework_parity_2026-12-11.json`
- **Protocol and matrix:** `experiments/frameworks/README.md`
- **Deterministic tests:** `.venv/bin/pytest -o addopts='' -q tests/test_framework_parity.py` → 5 passed, 2 skipped (optional frameworks not installed in the main venv)

| Framework | Weighted score | Task-runnable | Runtime (3 cases) | LOC | Site-packages |
| --- | ---: | --- | ---: | ---: | ---: |
| LangGraph | 4.85 | yes | 3.09 ms | 120 | baseline |
| Pydantic AI | 4.20 | yes | 23.29 ms | 112 | 37 MB |
| LlamaIndex Workflows | 4.25 | yes | 12.27 ms | 164 | 136 MB |
| Google ADK | 4.25 | no (smoke only) | — | — | 68 MB |
| OpenAI Agents SDK | 4.20 | no (smoke only) | — | — | 64 MB |
| Microsoft Agent Framework | 3.95 | no (smoke only) | — | — | 742 MB |
| CrewAI | 3.45 | no (smoke only) | — | — | 568 MB |

**Findings**

1. LangGraph scored highest because the production graph, tool routing, bounded
   correction, and future checkpointer/HITL path already exist. Rewriting would
   add risk without evidence of a blocker.
2. Pydantic AI gave the best typed developer experience in the smallest
   implementation; it is the most credible alternative for a typed single-agent
   workflow.
3. LlamaIndex Workflows mapped cleanly to the event/activity contract and is the
   best fit if retrieval-centric event orchestration becomes the dominant need.
4. CrewAI, Google ADK, OpenAI Agents SDK, and Microsoft Agent Framework all
   installed and imported, but were not implemented for the task. Their scores
   are documentation-based and therefore less certain than the three runnable
   results.
5. Install footprint varies by more than an order of magnitude (37 MB to 742 MB).
   Production dependency surface matters more than warm-cache install seconds.
6. The deterministic contract hides model behavior. A framework that looks equal
   here can still differ in tool-call reliability with a real model; M9 must
   measure that if a switch is ever proposed.

**Decision:** Keep LangGraph as the production orchestration baseline (ADR-010).
No rewrite is approved. Revisit only with a concrete M4–M7 blocker and a new ADR.

**Limitations:** Three runnable implementations, seven scores, one machine, warm
package cache, deterministic fixtures, and author-assigned criterion scores.
The scores are decision support, not a benchmark.

---

### E-03 — UI/stream parity (partial, React shell vs vanilla)

- **Date:** 2026-12-11
- **Branch:** `latest`
- **Backend:** `python web_app.py`, single worker, in-memory sessions
- **Frontend:** Vite 8.4.2 dev server with `/api`, `/health`, and `/static` proxied to `http://127.0.0.1:8000`
- **Browser:** Google Chrome 159 headless via Playwright Core
- **Artifact:** `reports/m3_ui_parity_2026-12-11.json`
- **Build:** `npm run lint` clean; `npm run build` passed (35 modules; 267.56 kB JS / 82.08 kB gzip; 34.69 kB CSS / 7.55 kB gzip)
- **Contract tests:** `.venv/bin/pytest -o addopts='' -q` → 97 passed, 4 skipped

| Check | Result | Evidence |
| --- | --- | --- |
| SSE turn parity | Pass | Live turn rendered `Verified 100/100`, 4 activity steps, and 1 tool card |
| API error path | Pass | Aborted `/api/chat` showed a friendly banner and failed assistant card |
| Retry | Pass | Retry after the abort completed and replaced the failed card |
| History restore | Pass | Reload restored 2 messages and 1 conversation from the session |
| New conversation | Pass | Welcome state and title reset; backend session created |
| Responsive layout | Pass | 390×844 and 1440×900; no horizontal overflow; mobile sidebar opens/closes |
| Demo mode | Pass | Toggle switched the badge and created a demo-mode session |
| Secret scan | Pass | No API-key identifiers in `frontend/src` or the production bundle |
| Accessibility | Partial | Labels, focus styles, reduced motion, and keyboard send exist; no full audit yet |
| Citations | Not tested at E-03 | M4 later added citations and citation tests; see the M4 offline validation below |
| Durable history | Not tested | Sessions are in memory until M7 |

**Findings**

1. The React client can consume the frozen SSE contract without backend changes;
   event ordering, terminal states, and correlation IDs match the vanilla UI.
2. Streaming is event-level, not token-level. The UI shows progress during
   planning/tools/evaluation and the final answer when the turn completes.
3. Abort/retry works, but a dropped stream is not resumed automatically; the
   user retries the last turn and the backend state remains authoritative.
4. Browser history is a local convenience. Reload works because the session ID
   is stored and `POST /api/session` returns display history; a backend restart
   still loses the conversation.
5. The citation components and types are ready, but no source data is fabricated
   until M4 returns real citations.

**Decision:** Keep the React shell as an opt-in preview. The vanilla UI remains
the default fallback until G3 review and the remaining parity items are complete.
No big-bang cutover and no backend rewrite.

**Limitations:** One browser engine, two viewport sizes, one live provider turn,
no committed browser-test harness, no accessibility audit, no citation or
approval coverage, and no long-conversation/performance test.

---

### M4 offline pipeline validation (non-evidence, 2026-12-12)

This run proves the M4 pipeline is wired end to end. It is **not** an E-04/E-05/
E-06 result and must not be cited as retrieval-quality evidence.

- **Environment:** Docker Compose `pgvector/pgvector:pg17`; PostgreSQL on
  `127.0.0.1:5432`; pgvector extension `1.0.0`; schema `nexus`.
- **Embeddings:** `fake-hash-v1`, 1,536 dimensions. No live provider call.
- **Corpus:** `m4-corpus-v1`; 9 documents (1 PDF, 7 Markdown, 1 HTML; 8
  synthetic plus 1 restricted).
- **Ingestion:** recursive strategy; 96 chunks; 14,523 estimated tokens;
  0 errors; `reports/ingestion/ing_20261212T062209Z_77d2499c.json`.
- **Store health:** migration `001_initial`; 9 documents; 96 chunks; HNSW index.
- **ACL smoke:** employee-only retrieval returned no restricted admin document;
  `employee,admin` retrieval found it.
- **Artifact:** `reports/rag/m4_offline_pipeline_2026-12-12.json` explicitly sets
  `not_quality_evidence: true` and `live_provider_calls: false`.
- **Tests:** `131 passed, 4 skipped` with `TEST_DATABASE_URL`; `129 passed, 6
  skipped` without it; `tests/test_rag_pgvector.py` 2 passed against Postgres.
- **Citation contract:** `tests/test_web_citations.py` passed for final payload,
  tool payload, timeline detail, and stored history, including the zero-hit
  no-evidence path.

**Decision:** accept the pipeline for G4 review, but keep FAISS as the runtime
default and keep E-04/E-05/E-06 blocked until keys are rotated. The fake-hash
rankings are meaningless for quality and are excluded from any model/default
decision.

---

## 7A. E-07–E-25 offline implementation results (2026-12-13)

The techniques below are implemented and tested offline. Unless stated, no live
model-quality comparison was run, so these entries are **implementation
evidence**, not claims that one variant beats another.

| Experiment | Artifact | Offline evidence |
| --- | --- | --- |
| E-07 hybrid search | `support_agent/rag/advanced.py` (`BM25Index`, `HybridRetriever`) | `tests/test_rag_advanced.py`; M10 retrieval p50 0.002 ms / p95 0.003 ms |
| E-08 reranking | `rerank_hits` | rerank tests; deterministic lexical proxy |
| E-09 query transformation | `rewrite_query`, `decompose_query` | rewrite/decompose tests |
| E-10 sentence-window | `sentence_window` | window boundary tests |
| E-11 auto-merge | `auto_merge` | adjacency/merge tests |
| E-12 compression | `compress_hits` | budget/retention tests |
| E-14 CAG | `ContextCache` | 96/100 retrieval cache hits; prompt-cache proxy 0.99 hit ratio |
| E-15 GraphRAG/KAG | `KnowledgeGraph` | entity-expansion tests |
| E-16 agentic RAG | `AgenticRagRouter` | plan-selection tests |
| E-17 MCP | `MCPServer`, `MCPClient` | initialize/list/call, unknown-tool `-32601`, web binding tests |
| E-18 multi-agent | `MultiAgentOrchestrator` | routing, bounded delegation, memory writeback tests |
| E-19 hallucination detection | `answer_faithfulness`, `hallucination_risk` | 5 offline answer fixtures, 0 high risk |
| E-20 prompt/KV caching | `experiments/perf/benchmark.py` | 1 miss + 99 hits over 100 iterations |
| E-23 load harness | threaded provider benchmark | 40 requests, 8 workers, ~52.9k req/s harness throughput |
| E-24 model selection | `ProviderRegistry.public()` | model/cost matrix; no live quality run |
| E-25 provider swap | Gemini/Bedrock/Azure/Vertex adapters | contract tests with injected transports; no live call |

Artifacts: `reports/m9_eval_2026-12-13.json`,
`reports/m10_performance_2026-12-13.json`.

### M13 integrated offline benchmark (2026-12-13)

- **Command:** `.venv/bin/python experiments/m13/benchmark.py --check
  --json-out reports/m13_integration_2026-12-13.json`
- **Environment:** deterministic scripted LLMs, `fake-hash-v1` embeddings,
  temporary SQLite, real FastAPI/SSE adapter and compiled graph.
- **Demo:** 7/7 scenarios; 10 tool calls; 1 expected pre-consent block; 0
  duplicate/failed tools; 12 citations; 0 ACL leakage; consent and
  restricted-document denial verified.
- **Retrieval:** `nexus_agentic` recall@5 0.7407, MRR 0.5639, nDCG@5 0.5981,
  leakage 0; `dense_baseline` recall@5 0.5926 (delta +0.1481);
  `bm25_baseline` 0.7778 on the keyword-heavy provisional corpus.
- **Quality fixtures:** faithfulness 0.8734, coverage 0.8333, 0 high
  hallucination risk; release gate passed.
- **Performance:** 0.98 prompt-cache hit ratio; 40 concurrent requests; $0.00 of
  a $0.05 budget.
- **Gate:** passed all nine checks.
- **Limitations:** `quality_evidence: false`, no live provider, pgvector,
  LangSmith, cloud, or GPU call. The gold labels remain provisional. See
  `docs/M13_INTEGRATION_BENCHMARK.md`.

### What remains blocked

- E-04/E-05/E-06: Gemini key rotation and authorization.
- E-13: OKF packaging experiment not implemented.
- E-21/E-22: GPU/model weights for quantization and vLLM.
- Live quality comparison for E-07–E-12, E-15–E-19, E-24, E-25.
- Human labeling for the 30-case gold set and judge calibration.

---

## 8. Experiment Governance

- One change at a time.
- Freeze the dataset and prompt versions.
- Record failed runs, not just successes.
- Report uncertainty and sample size.
- Do not compare runs on different hardware without saying so.
- Do not claim statistical significance from a handful of cases.
- Keep raw artifacts out of Git if they contain secrets/PII; store a manifest and redacted summary.
