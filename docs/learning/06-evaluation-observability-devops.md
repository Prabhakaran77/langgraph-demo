# 06 — Evaluation, Observability, and DevOps

> **Status:** the offline evaluation harness, deterministic benchmarks,
> Prometheus metrics, container builds, and CI pipeline are implemented and
> verified offline. Live model quality, LangSmith traces, PostgreSQL/pgvector
> benchmarks, Cloud Run deployment, and GPU/vLLM performance have not been
> verified in this repository.
> **Prerequisites:** precision/recall, percentiles, tokens and cost, Docker
> images, and CI pipelines. Read [Chapter 02](02-llm-and-agents.md) for the
> runtime judge and [Chapter 03](03-rag-and-retrieval.md) for retrieval.
> **Reference deep dives:** [`docs/EVALUATION_AND_PERFORMANCE.md`](../EVALUATION_AND_PERFORMANCE.md),
> [`docs/TESTING_AND_REGRESSION.md`](../TESTING_AND_REGRESSION.md),
> [`docs/DEPLOYMENT.md`](../DEPLOYMENT.md),
> [`docs/M13_INTEGRATION_BENCHMARK.md`](../M13_INTEGRATION_BENCHMARK.md).

---

## Status at a glance

| Capability | Status | Evidence / boundary |
| --- | --- | --- |
| Runtime LLM-as-a-Judge | **Implemented, live call not verified** | Scripted/mocked in tests; native Gemini path |
| Offline answer evaluation | **Implemented and verified offline** | `reports/m9_eval_2026-12-13.json` |
| Retrieval gold set | **Implemented, labels unreviewed** | `labels_reviewed: false` |
| Retrieval metric functions | **Implemented and verified offline** | Recall, precision, MRR, nDCG |
| M13 integration gate | **Implemented and verified offline** | 7/7 scenarios, gate passed |
| Benchmark harness | **Implemented and verified offline** | Deterministic provider; not model latency |
| Prometheus metrics | **Implemented and verified offline** | `/metrics`, low-cardinality labels |
| OpenTelemetry export | **Configuration-only** | Requires optional packages and OTLP endpoint |
| LangSmith tracing | **Implemented, live call not verified** | Sends prompt/message data when enabled |
| Docker backend/frontend images | **Implemented; CI build smoke** | No production deployment |
| CI pipeline | **Implemented and verified in workflow definition** | No cloud credentials required |
| Cloud Run runbook | **Planned / not executed** | Commands documented, no cloud resource created |
| GPU/vLLM serving | **Configuration-only** | No GPU benchmark or model weights verified |
| Live provider quality | **Implemented, live call not verified** | Keys require rotation; results not current evidence |

The status vocabulary is defined in the
[learning-guide index](README.md#status-labels-used-everywhere).

---

## 1. Evaluation architecture: runtime judge vs offline harness

### 1. What is it?

NEXUS has two evaluation layers. The **runtime judge** is an LLM call inside the
agent graph that scores a draft before it is finalized. The **offline harness**
is a deterministic set of datasets, metrics, and gates that runs in CI without a
model provider.

### 2. Why do we need it?

The runtime judge decides whether a single answer is good enough to return. The
offline harness decides whether a code or prompt change is safe to merge. They
answer different questions and have different failure modes. Mixing them would
make a model outage look like a release-gate failure, or a passing benchmark look
like a guaranteed good answer.

### 3. How does it work?

```mermaid
flowchart TD
    A["Code / prompt change"] --> B["Offline evaluation harness"]
    B --> C{"Answer quality + hygiene gate"}
    C -->|pass| D["Merge"]
    C -->|fail| E["Fix or reject"]
    D --> F["Runtime turn"]
    F --> G["Planner / tools / draft"]
    G --> H["LLM-as-a-Judge"]
    H -->|pass| I["Finalize verified answer"]
    H -->|fail| J["Correction / replan"]
    H -->|unavailable| K["Finalize unverified answer"]
```

The offline harness measures deterministic proxies over fixed fixtures. The
runtime judge uses an LLM and can be unavailable, malformed, or wrong. The
runtime path treats judge unavailability as **unverified**, never as a pass.

### 4. How does NEXUS use it?

`support_agent/graph.py` builds the evaluator node with the injected LLM. The
offline path lives in `support_agent/platform/evaluation.py`,
`experiments/eval/run_eval.py`, `experiments/rag/gold.py`,
`experiments/perf/benchmark.py`, and `experiments/m13/benchmark.py`. The M9/M10
and M13 reports are committed as evidence.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Runtime evaluator node | `support_agent/graph.py` (`evaluator`) |
| Judge prompt/schema | `support_agent/prompts.py` |
| Metric functions | `support_agent/platform/evaluation.py` |
| M9 answer/CI gate | `experiments/eval/run_eval.py` |
| Retrieval gold evaluation | `experiments/rag/gold.py` |
| M10 performance harness | `experiments/perf/benchmark.py` |
| M13 integration gate | `experiments/m13/benchmark.py` |
| Reports | `reports/m9_eval_2026-12-13.json`, `reports/m10_performance_2026-12-13.json`, `reports/m13_integration_2026-12-13.json` |

### 6. Execution flow

1. A change is proposed.
2. CI runs the deterministic backend tests.
3. CI runs `experiments/eval/run_eval.py --check`.
4. CI runs the offline performance smoke.
5. CI runs the M13 integration gate.
6. CI runs frontend lint/test/build and container builds.
7. At runtime, the graph's judge evaluates each draft.
8. A failed or unavailable judge follows the correction/unverified path.

### 7. Example

A prompt change improves the M9 faithfulness score but breaks the M13 consent
scenario. The release gate fails, so the change is rejected even though the
answer-quality metric improved. The runtime judge never sees the CI fixtures.

### 8. Trade-offs

Offline metrics are reproducible and cheap but can be gamed or overfit. Runtime
judging is flexible but costs a model call and can be wrong. NEXUS keeps both and
labels the offline evidence as non-live where appropriate. Neither layer proves
production quality.

### 9. Interview questions

1. **Why not use the runtime judge as the CI metric?**
   It is stochastic, costs money, and can be unavailable. CI needs deterministic,
   fast signals.
2. **What does “unverified” mean at runtime?**
   The judge did not produce a valid decision, so the answer is not certified.
3. **What is the biggest offline-evaluation risk?**
   Overfitting to a small fixture set and treating fake-embedding rankings as
   retrieval-quality evidence.

---

## 2. Datasets and gold sets

### 1. What is it?

A dataset is a fixed collection of questions, answers, contexts, expected terms,
and relevance labels used to measure a system. NEXUS has an answer fixture set,
a retrieval gold set, integration scenarios, and a small legacy regression set.

### 2. Why do we need it?

Without a stable dataset, every measurement is a different experiment. A gold
set lets the team compare retrieval variants, detect contamination, and gate a
release on a reproducible threshold.

### 3. How does it work?

| Dataset | Path | Size | Status |
| --- | --- | ---: | --- |
| Retrieval gold set | `experiments/rag/gold_set_v1.json` | 30 queries | Provisional; labels unreviewed |
| Answer fixtures | `experiments/eval/answer_cases_v1.json` | 5 cases | Deterministic offline fixture |
| M13 demo scenarios | `experiments/m13/scenarios.py` | 7 scenarios | Offline, scripted LLM |
| Legacy regression set | `eval_dataset.json` | Small | Not production-scale |

The retrieval gold set contains queries, relevant document/section labels, and
negative cases. The answer fixtures contain a question, a candidate answer, a
context, and expected terms. The M13 scenarios exercise consent, tools,
retrieval authorization, correction, and public projection.

### 4. How does NEXUS use it?

`experiments/eval/run_eval.py` loads the answer fixtures and gold set through
the platform services. `experiments/m13/retrieval.py` builds the retrieval
variants over the same gold set. `experiments/m13/scenarios.py` drives the real
graph and SSE adapter with scripted LLM responses.

### 5. Code references

| Responsibility | Code / data |
| --- | --- |
| Answer cases | `experiments/eval/answer_cases_v1.json` |
| Retrieval gold set | `experiments/rag/gold_set_v1.json` |
| Gold loader/metrics | `experiments/rag/gold.py` |
| Scenario definitions | `experiments/m13/scenarios.py` |
| Legacy regression dataset | `eval_dataset.json` |
| Dataset hygiene | `support_agent/platform/evaluation.py` (`contamination_report`) |

### 6. Execution flow

1. Load the JSON fixtures.
2. Validate required fields.
3. Compare dataset ids with corpus ids for contamination.
4. Run each case.
5. Aggregate metrics and per-case results.
6. Compare against thresholds.
7. Write a JSON report for CI and review.

### 7. Example

The gold set has 30 queries. A query may list two relevant document/section ids
and one negative case. Retrieval returns the top five ids; the metrics compare
the relevant set with the retrieved set. The gold set's
`labels_reviewed: false` means the labels are provisional, so the results are
directional rather than a human-certified quality claim.

### 8. Trade-offs

Small datasets are cheap to run but noisy and easy to overfit. Thirty queries
cannot represent the long tail of VPN issues. Human labeling is expensive and
requires adjudication. The current set is useful for regression detection, not
for a production quality guarantee.

### 9. Interview questions

1. **Why keep `labels_reviewed: false` in the report?**
   It prevents the team from presenting provisional labels as ground truth.
2. **What is contamination in this context?**
   An evaluation item appearing in the retrieval corpus, which can inflate
   scores because the system can retrieve the test item directly.
3. **What dataset would you add next?**
   A larger human-reviewed set with negative cases, multi-turn consent cases, and
   tenant/ACL boundary cases.

---

## 3. Retrieval metrics

### 1. What is it?

Retrieval metrics score the ranked list returned for a query against a set of
relevant ids. NEXUS implements Recall@k, Precision@k, MRR, and nDCG@k.

### 2. Why do we need it?

An answer can only be grounded if the right document was retrieved. Retrieval
metrics isolate that step from generation. They also let the team compare dense,
BM25, hybrid, and agentic retrieval without changing the prompt.

### 3. How does it work?

- **Recall@k:** relevant ids found in the top `k` divided by all relevant ids.
- **Precision@k:** relevant ids in the top `k` divided by `k`.
- **MRR:** reciprocal rank of the first relevant result, averaged over queries.
- **nDCG@k:** discounted gain of the ranked list divided by the ideal ranking.

```text
Recall@5  = |relevant ∩ top5| / |relevant|
MRR       = mean(1 / rank_of_first_relevant)
nDCG@5    = DCG(top5) / DCG(ideal_top5)
```

### 4. How does NEXUS use it?

`support_agent/platform/evaluation.py` implements the functions and
`RetrievalCase`. `experiments/rag/gold.py` evaluates the gold set. The M13
report compares six variants: dense, BM25, hybrid, hybrid with rewrite,
NEXUS agentic, and NEXUS graph. The default chat path remains the dense FAISS
retriever.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Recall/precision | `support_agent/platform/evaluation.py` (`recall_at_k`, `precision_at_k`) |
| MRR | `support_agent/platform/evaluation.py` (`reciprocal_rank`, `mean_reciprocal_rank`) |
| nDCG | `support_agent/platform/evaluation.py` (`dcg`, `ndcg_at_k`) |
| Case aggregation | `support_agent/platform/evaluation.py` (`evaluate_retrieval`) |
| M13 variants | `experiments/m13/retrieval.py` |
| Gold metrics | `experiments/rag/gold.py` |

### 6. Execution flow

1. Build a retriever variant.
2. Run each gold query with the configured `k`.
3. Collect the ranked ids.
4. Compare with the relevant ids.
5. Aggregate per-variant metrics.
6. Compare with the baseline and threshold.
7. Write the comparison into the report.

### 7. Example

The committed M13 offline comparison (30 queries, `fake-hash-v1` embeddings,
unreviewed labels) reports:

| Variant | Recall@5 | MRR | nDCG@5 |
| --- | ---: | ---: | ---: |
| Dense baseline | 0.5926 | 0.5237 | 0.5341 |
| BM25 baseline | **0.7778** | **0.5763** | **0.6039** |
| Hybrid | 0.7407 | 0.5639 | 0.5981 |
| Hybrid + rewrite | 0.7037 | 0.5494 | 0.5630 |
| NEXUS agentic | 0.7407 | 0.5639 | 0.5981 |
| NEXUS graph | 0.7407 | 0.5639 | 0.5981 |

The BM25 baseline beats dense on this small synthetic corpus. That is a useful
finding, not a claim that BM25 is universally better. The NEXUS agentic variant
is above the dense baseline but below BM25, and it is slower.

### 8. Trade-offs

Recall ignores ranking quality; precision ignores missed relevant items; MRR
only looks at the first relevant item; nDCG needs graded relevance to be fully
meaningful. The current labels are binary and provisional. A single aggregate
can hide a catastrophic failure on a high-risk query.

### 9. Interview questions

1. **When is recall more important than precision?**
   When missing a relevant document is worse than showing an extra irrelevant
   one, as in safety or compliance guidance.
2. **Why does MRR not capture the whole ranking?**
   It only cares about the first relevant hit; later relevant hits do not change
   the score.
3. **Why is nDCG useful?**
   It rewards putting relevant items earlier and supports graded relevance.

---

## 4. Answer-quality metrics

### 1. What is it?

Answer metrics score the generated response against the question and retrieved
context. NEXUS computes faithfulness, relevance, expected-term coverage, and a
hallucination-risk bucket.

### 2. Why do we need it?

Retrieval quality does not guarantee a good answer. The model can ignore the
context, answer a different question, omit required steps, or add unsupported
claims. Answer metrics make those failure modes visible.

### 3. How does it work?

- **Faithfulness:** share of answer content tokens also present in the context.
- **Relevance:** share of question content tokens present in the answer.
- **Expected coverage:** share of expected terms present in the answer.
- **Hallucination risk:** low if faithfulness ≥ 0.6, medium if ≥ 0.3, high
  otherwise.

These are deterministic token-overlap proxies. They are not an LLM judge and do
not understand negation, paraphrase, or correctness.

### 4. How does NEXUS use it?

`evaluate_answers()` aggregates the per-case metrics and risk counts. The M9
report uses five answer fixtures. The runtime judge uses a separate structured
LLM rubric with dimensions for correctness, relevance, RAG grounding, tool
selection, instruction compliance, and completeness.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Faithfulness/relevance | `support_agent/platform/evaluation.py` (`answer_faithfulness`, `answer_relevance`) |
| Risk bucket | `support_agent/platform/evaluation.py` (`hallucination_risk`) |
| Answer aggregation | `support_agent/platform/evaluation.py` (`evaluate_answers`) |
| Runtime judge | `support_agent/graph.py` (`evaluator`), `support_agent/prompts.py` |
| M9 report | `reports/m9_eval_2026-12-13.json` |

### 6. Execution flow

1. Load an answer case.
2. Tokenize the answer, question, and context.
3. Compute the three metrics.
4. Assign a risk bucket.
5. Aggregate across cases.
6. Apply the CI thresholds.
7. Publish the report.

### 7. Example

The committed M9 offline report has 5 cases:

| Metric | Value |
| --- | ---: |
| Faithfulness | 0.8734 |
| Relevance | 0.4433 |
| Expected coverage | 0.8333 |
| High-risk answers | 0 |

Faithfulness is high, but relevance is low. That combination suggests the
answers are grounded in the context but do not use enough of the question's
terms; it is a signal to inspect the fixtures and prompts, not a certification.

### 8. Trade-offs

Token overlap is cheap and reproducible but crude. A correct paraphrase can
score low; an answer that copies context can score high while being irrelevant.
The runtime LLM judge is richer but costs a call and can be inconsistent. A
production evaluation should combine both with human review.

### 9. Interview questions

1. **Why is high faithfulness not enough?**
   An answer can faithfully quote the wrong document or fail to answer the
   question.
2. **What does low relevance with high coverage mean?**
   The answer includes expected terms but does not align with the question's
   vocabulary; inspect whether the fixture or the answer is at fault.
3. **How would you measure correctness?**
   With human-labeled answers or a calibrated judge, not token overlap alone.

---

## 5. Hallucination risk and judge calibration

### 1. What is it?

Hallucination risk is a coarse label for how much of an answer is unsupported
by its context. Judge calibration measures whether the LLM judge agrees with
human or reference labels.

### 2. Why do we need it?

A fluent answer can be wrong. The team needs a signal that separates grounded
answers from unsupported ones, and it needs to know whether the judge itself is
reliable before trusting it as a gate.

### 3. How does it work?

The offline risk bucket uses the faithfulness thresholds described above. The
runtime judge returns structured scores and a pass flag; the graph forces
`passed=false` below the threshold. `cohen_kappa()` is available for comparing
two judge label sequences, but the committed evidence does not claim a
human-calibrated judge.

### 4. How does NEXUS use it?

The runtime evaluator sets `verification_status="unavailable"` when the judge
fails, and finalization marks the answer unverified. Offline, the M9 report
counts high/medium/low risk and the release gate caps high-risk cases. The M13
report separately counts unsafe verified responses.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Risk bucket | `support_agent/platform/evaluation.py` (`hallucination_risk`) |
| Judge agreement | `support_agent/platform/evaluation.py` (`cohen_kappa`) |
| Runtime failure handling | `support_agent/graph.py` (evaluator/finalize) |
| M9 gate | `experiments/eval/run_eval.py` (`check`) |
| M13 reliability gate | `experiments/m13/benchmark.py` |

### 6. Execution flow

1. Compute faithfulness for an answer.
2. Assign low/medium/high risk.
3. Aggregate risk counts.
4. Compare high-risk count/ratio with the threshold.
5. At runtime, require a valid judge decision for `verified`.
6. Treat an unavailable judge as unverified and escalate.

### 7. Example

An answer with faithfulness 0.2 is high risk. The offline gate allows at most one
high-risk case in the M9 check (`high > 1` fails), while the generic
`release_gate()` defaults to a 10% high-risk ratio. The two thresholds serve
different harnesses and should not be conflated.

### 8. Trade-offs

A coarse bucket is easy to explain but loses nuance. A judge is richer but can
be overconfident or inconsistent. Calibration requires labeled data and periodic
review. The current evidence is offline and provisional.

### 9. Interview questions

1. **What is the difference between faithfulness and correctness?**
   Faithfulness measures support by the context; correctness measures whether the
   answer is true. A faithful answer can still be wrong if the context is wrong.
2. **How do you calibrate an LLM judge?**
   Compare its labels with human labels on a representative set, measure
   agreement (for example Cohen's kappa), and inspect disagreements.
3. **What should happen when the judge is down?**
   Do not return “verified.” Return an explicit unverified/escalated answer.

---

## 6. Release gates and contamination checks

### 1. What is it?

A release gate is a set of thresholds that must pass before a change is merged
or deployed. Contamination checking ensures evaluation items are not present in
the retrieval corpus.

### 2. Why do we need it?

Metrics can improve for the wrong reason. If a test question and its answer are
already in the corpus, retrieval looks excellent without generalizing. A gate
turns a collection of metrics into a repeatable decision.

### 3. How does it work?

`experiments/eval/run_eval.py` fails when:

- there are no answer or retrieval cases;
- answer faithfulness is below 0.5;
- the dataset overlaps the corpus;
- more than one answer is high risk.

`release_gate()` provides a more general gate with minimum recall, minimum
faithfulness, and a maximum high-risk ratio. `experiments/m13/benchmark.py`
adds scenario pass rate, duplicate side effects, unsafe verified responses, ACL
leakage, consent enforcement, restricted-document denial, recall floor, and cost
budget.

### 4. How does NEXUS use it?

CI runs the evaluation gate, the offline performance smoke, the framework parity
check, and the M13 gate. The M13 gate is the broadest offline integration gate:
it drives the real graph, HTTP/SSE adapter, tools, consent rules, retrieval
authorization, evaluator/correction, and public projection.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| M9 check | `experiments/eval/run_eval.py` (`check`) |
| Generic gate | `support_agent/platform/evaluation.py` (`release_gate`) |
| Contamination | `support_agent/platform/evaluation.py` (`contamination_report`) |
| M13 gate | `experiments/m13/benchmark.py` (`check`/gate assembly) |
| CI invocation | `.github/workflows/ci.yml` |

### 6. Execution flow

1. Load datasets and corpus ids.
2. Detect overlap.
3. Run answer and retrieval evaluation.
4. Run integration scenarios.
5. Aggregate failures by category.
6. Evaluate each threshold.
7. Return non-zero on failure.
8. Publish the report artifact.

### 7. Example

The committed M13 report passes all gate checks: 7/7 scenarios, 0 duplicate
tools, 0 failed tools, 0 ACL leakage, 1 expected pre-consent block, and NEXUS
recall@5 above the 0.5 floor. The report also says `not_live_evidence: true` and
uses scripted LLM responses plus fake embeddings, so it is integration evidence,
not model-quality evidence.

### 8. Trade-offs

Gates can become brittle or too easy to satisfy. A threshold that is never
tightened stops protecting quality. A gate that requires live providers cannot
run in a fork or offline CI. NEXUS separates deterministic gates from credentialed
experiments.

### 9. Interview questions

1. **Why is contamination a release blocker?**
   It can inflate retrieval scores and hide generalization failures.
2. **What does the M13 gate actually prove?**
   That the integrated offline system enforces consent, authorization,
   deduplication, and safe degradation under scripted conditions.
3. **What does it not prove?**
   Live model quality, real embedding quality, cloud behavior, or production
   load.

---

## 7. Performance and cost benchmarks

### 1. What is it?

A performance benchmark measures latency, throughput, and cost under controlled
conditions. NEXUS has a deterministic harness for provider, retrieval, cache,
concurrency, and cost accounting.

### 2. Why do we need it?

Optimizations need a before/after measurement. Support turns are interactive, so
p95 latency matters more than mean. Model calls cost money, so a budget guard is
part of correctness.

### 3. How does it work?

`experiments/perf/benchmark.py` runs:

- a deterministic provider loop for p50/p95 latency;
- a retrieval loop with cache on/off;
- a concurrent worker test for throughput;
- a `CostTracker` budget check;
- a prompt-cache hit-ratio measurement.

It reports milliseconds and USD. It does **not** measure hosted model latency,
GPU throughput, or network time.

### 4. How does NEXUS use it?

CI runs a short smoke (`--iterations 25 --workers 4 --per-worker 2`). The M10
report uses a larger local run. The M13 report includes a performance section
and a cost-budget gate.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Benchmark harness | `experiments/perf/benchmark.py` |
| Cost tracking | `support_agent/platform/evaluation.py` (`CostTracker`) |
| Provider registry | `support_agent/platform/providers.py` |
| Response cache | `support_agent/platform/llm_perf.py` |
| M13 performance aggregation | `experiments/m13/benchmark.py` |
| M10 report | `reports/m10_performance_2026-12-13.json` |

### 6. Execution flow

1. Build deterministic providers and an in-memory retriever.
2. Warm up the cache.
3. Run the provider loop and record percentiles.
4. Run the retrieval loop with and without cache.
5. Run concurrent workers and compute throughput.
6. Record token/cost entries.
7. Compare cost with the budget.
8. Write the JSON report.

### 7. Example

The committed M10 offline run reports:

| Measurement | Value |
| --- | ---: |
| Deterministic provider p95 | 0.002 ms |
| Retrieval p95 | 0.003 ms |
| Concurrency p95 (40 requests, 8 workers) | 0.009 ms |
| Prompt-cache hit ratio | 0.99 (99/100) |
| Cost | $0.00 within a $0.05 budget |

These numbers measure harness overhead, not Gemini latency. A real model call is
orders of magnitude slower and is not represented here.

### 8. Trade-offs

Deterministic benchmarks are reproducible but can create a false sense of speed.
They are useful for detecting regressions in the harness, cache, and routing
logic. A production benchmark needs live providers, realistic prompts, network
conditions, and load.

### 9. Interview questions

1. **Why report p95 instead of mean?**
   Tail latency dominates user experience; a good mean can hide a slow minority.
2. **What does the prompt-cache hit ratio measure?**
   How often an identical prompt/scope was served from cache instead of the
   provider.
3. **Why is the offline cost $0?**
   The deterministic provider has no per-token price; the cost tracker still
   exercises the accounting path.

---

## 8. Observability metrics

### 1. What is it?

Metrics are numeric time series that describe system behavior: request count,
latency, tool outcomes, auth events, provider tokens, cost, cache outcomes, and
errors. NEXUS implements a dependency-free Prometheus registry.

### 2. Why do we need it?

Logs explain one request; metrics show trends and alerts. An operator needs to
see error spikes, slow turns, auth failures, provider cost, and cache behavior
without reading every log line.

### 3. How does it work?

`MetricsRegistry` supports counters, gauges, and histograms. `/metrics` renders
the Prometheus text exposition format. Labels are deliberately low-cardinality:
method, route, status, tool, provider, model, outcome. Tenant, session, and
principal ids are not labels.

### 4. How does NEXUS use it?

The HTTP middleware records request count, duration, and in-flight requests.
Tool, auth, retrieval, provider, cache, job, MCP, and error metrics are updated
at their respective boundaries. If `NEXUS_METRICS_TOKEN` is set, `/metrics`
requires a matching `X-Metrics-Token` header or bearer token.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Registry and metric types | `support_agent/platform/metrics.py` |
| HTTP middleware | `support_agent/web.py` (`observe_http`) |
| `/metrics` route | `support_agent/web.py` |
| Metric definitions | `support_agent/platform/metrics.py` (`HTTP_REQUESTS`, `TOOL_CALLS`, ...) |
| Error recording | `support_agent/platform/metrics.py` (`record_error`) |

### 6. Execution flow

1. A request/tool/provider event occurs.
2. The boundary increments a counter or observes a histogram.
3. `/metrics` renders the registry.
4. Prometheus scrapes the endpoint.
5. Alerts evaluate error rate, latency, and cost.
6. A human investigates with logs and traces.

### 7. Example

```text
nexus_http_requests_total{method="POST",path="/api/chat",status="200"} 42
nexus_http_request_duration_seconds_bucket{method="POST",path="/api/chat",le="1.0"} 40
nexus_tool_calls_total{tool="check_vpn_user",outcome="success"} 7
nexus_auth_events_total{action="auth.login",outcome="success"} 3
```

### 8. Trade-offs

In-process metrics are simple and dependency-free but process-local. A
multi-instance deployment must scrape every instance or add an aggregator.
Low-cardinality labels protect memory but limit per-tenant debugging. Metrics
also need retention and alert ownership to be useful.

### 9. Interview questions

1. **Why not label metrics with session id?**
   It creates unbounded cardinality and can expose identifiers.
2. **What is the difference between a counter and a gauge?**
   A counter only increases (requests, errors); a gauge can go up or down
   (in-flight requests, worker running).
3. **How would you alert on a bad release?**
   Error-rate spike, p95 latency increase, auth-failure spike, provider-cost
   spike, or a drop in successful tool calls.

---

## 9. Tracing: LangSmith and OpenTelemetry

### 1. What is it?

Tracing records the causal path of a request across nodes, tool calls, and model
calls. NEXUS supports optional LangSmith tracing for LangChain/LangGraph and
optional OpenTelemetry spans exported over OTLP/HTTP.

### 2. Why do we need it?

Metrics tell you something is slow or failing; traces tell you where. A support
turn spans planning, retrieval, tools, evaluation, correction, and finalization.
A trace makes the sequence and timing visible.

### 3. How does it work?

LangSmith activates when `LANGCHAIN_TRACING_V2` is enabled and an API key is
configured. `run_config()` adds run name, tags, prompt version, and metadata.
`annotate_run()` attaches safe metadata to the current run. If tracing is
disabled, every helper is a no-op.

OpenTelemetry activates when `NEXUS_OTEL_ENABLED` or an OTLP endpoint is
configured **and** the optional SDK/exporter packages are installed.
`configure_telemetry()` returns status instead of failing startup if packages are
missing. `span()` is a no-op when telemetry is not configured.

### 4. How does NEXUS use it?

`web_app.py` calls `configure_telemetry()` at startup. The HTTP middleware wraps
requests in a span. `support_agent/tracing.py` supplies LangSmith configuration
and run metadata. Health/readiness exposes `telemetry_status()` without claiming
export when it is not configured.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| LangSmith status/config | `support_agent/tracing.py` |
| Run metadata | `support_agent/tracing.py` (`run_config`, `annotate_run`) |
| OpenTelemetry setup | `support_agent/platform/metrics.py` (`configure_telemetry`) |
| Span helper | `support_agent/platform/metrics.py` (`span`) |
| Startup wiring | `web_app.py` (`configure_telemetry`) |

### 6. Execution flow

1. Startup reads tracing/telemetry environment variables.
2. If configured and dependencies exist, initialize the exporter.
3. A request starts a span or LangSmith run.
4. Graph nodes and tools add events/attributes.
5. The trace is exported to LangSmith or the OTLP endpoint.
6. If not configured, the code path is a no-op.

### 7. Example

A slow turn shows a 4-second retrieval span and a 2-second judge span. Without
tracing, the operator only sees a 6-second total. The trace identifies the
bottleneck and the exact tool/node.

### 8. Trade-offs

Traces are powerful but can contain prompts, messages, and tool arguments. NEXUS
logs avoid raw content; Studio debug traces keep only bounded, redacted data visible
to the same caller, while LangSmith records prompts/messages when enabled. A
retention and redaction policy is mandatory for real employee conversations.
OpenTelemetry adds dependency and exporter overhead; it is optional by design.

### 9. Interview questions

1. **Does enabling LangSmith send conversation data off-host?**
   Yes, to the configured LangSmith project. That is why it is opt-in and
   requires a retention review.
2. **What happens if OpenTelemetry packages are missing?**
   The app still starts; `telemetry_status()` reports `enabled: false` with a
   reason. No spans are fabricated.
3. **How do request and turn ids help?**
   They join logs, SSE frames, traces, and evaluation records for one turn.

---

## 10. Structured logs, health, and readiness

### 1. What is it?

Structured logs are JSON records with stable fields. Health and readiness are
HTTP endpoints that tell an orchestrator whether the process is alive and
whether it can serve traffic.

### 2. Why do we need it?

Plain text logs are hard to query and easy to leak. Orchestrators need a cheap
liveness check and a dependency-aware readiness check. A process can be alive
but unable to serve because the agent, session store, or platform is missing.

### 3. How does it work?

`support_agent/observability.py` emits one JSON record per completed turn with
request/turn ids, session id, status, latency, model, tool count, score, token
totals, and optional sanitized error/metadata. It does not log prompts or raw
tool results.

`/api/health` reports liveness plus model, tracing, demo, platform, checkpoint,
session type, auth mode, telemetry, job worker, and MCP count. `/api/ready`
checks agent, session store, and platform, then reports checkpoint, jobs, and
telemetry status.

### 4. How does NEXUS use it?

The web adapter times each turn and calls `log_turn_event()` on success and
failure. Container healthchecks call `/api/health`. A load balancer or Cloud Run
uses `/api/ready` before sending traffic.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Structured log helper | `support_agent/observability.py` (`log_turn_event`) |
| Health route | `support_agent/web.py` (`/api/health`) |
| Readiness route | `support_agent/web.py` (`/api/ready`) |
| Checkpoint status | `support_agent/platform/checkpoint.py` (`checkpoint_status`) |
| Container healthcheck | `Dockerfile`, `compose.yaml` |

### 6. Execution flow

1. A turn starts a timer and generates request/turn ids.
2. On completion or failure, the adapter emits a JSON log record.
3. `/api/health` returns a fast liveness payload.
4. `/api/ready` checks dependencies and returns ready/degraded.
5. The orchestrator restarts or removes an unhealthy instance.
6. Logs and metrics are correlated by request/turn id.

### 7. Example

```json
{
  "event": "turn_completed",
  "request_id": "req_...",
  "turn_id": "turn_...",
  "status": "completed",
  "latency_ms": 1830,
  "model": "gemini-3.1-flash-lite",
  "tool_calls": 2,
  "score": 92,
  "input_tokens": 1200,
  "output_tokens": 300,
  "total_tokens": 1500
}
```

### 8. Trade-offs

Health endpoints can leak capability information if public; NEXUS keeps them
low-detail but still reports auth mode and counts. Readiness that checks too many
dependencies can flap. Structured logs increase volume but are queryable.
Correlation ids are essential but must not become user identifiers.

### 9. Interview questions

1. **What is the difference between liveness and readiness?**
   Liveness asks whether the process is running; readiness asks whether it can
   serve requests.
2. **Why include request and turn ids in logs?**
   To join logs, traces, SSE frames, and evaluation records for one turn.
3. **Why not log the full prompt?**
   It can contain PII, secrets, and hidden instructions; LangSmith is the opt-in
   trace path with its own retention review.

---

## 11. Container packaging

### 1. What is it?

Container packaging builds reproducible images for the backend and frontend.
NEXUS has a Python backend image and a Node-build/nginx frontend image.

### 2. Why do we need it?

Containers make the runtime consistent across local Compose, CI, and a cloud
runner. They also let the project enforce non-root execution, healthchecks, and
a minimal runtime surface.

### 3. How does it work?

The backend image uses `python:3.12-slim`, installs `libgomp1`, installs pinned
Python dependencies, copies the app, creates a non-root `nexus` user (UID 10001),
and runs `uvicorn web_app:app` on port 8000. Its healthcheck calls
`/api/health` every 30 seconds.

The frontend image builds with `node:22-alpine`, runs `npm ci` and
`npm run build`, then copies `dist/` into `nginx:1.27-alpine`. nginx serves the
SPA, proxies `/api/` to `api:8000` with buffering off and a 300-second read
timeout, and exposes `/healthz`.

### 4. How does NEXUS use it?

`compose.yaml` runs PostgreSQL/pgvector, the API, and the web frontend. Ports are
bound to loopback. The local stack opts into `NEXUS_LOCAL_DEV=1` explicitly.
CI builds both images as a smoke test.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Backend image | `Dockerfile` |
| Frontend image | `frontend/Dockerfile` |
| nginx config | `frontend/nginx.conf` |
| Local stack | `compose.yaml` |
| Ignore rules | `.dockerignore`, `frontend/.dockerignore` |

### 6. Execution flow

1. Build the backend image.
2. Build the frontend image.
3. Start PostgreSQL and wait for health.
4. Start the API with environment configuration.
5. Start nginx and proxy API calls.
6. Healthchecks gate startup and traffic.

### 7. Example

```bash
docker build -t nexus-api .
docker build -t nexus-web ./frontend
POSTGRES_PASSWORD=local-only docker compose up --build
```

The API is published at `127.0.0.1:8000`; the frontend at `127.0.0.1:8080`.

### 8. Trade-offs

Containers add build time and image size. SQLite inside a container needs a
volume for durability; otherwise a restart loses state. The frontend nginx proxy
sets forwarded headers, which the automatic local fallback rejects unless the
explicit local opt-in is used. The Compose stack sets that opt-in deliberately.

### 9. Interview questions

1. **Why run the backend as non-root?**
   To limit the impact of a process compromise and satisfy common container
   security policies.
2. **Why disable proxy buffering for `/api/`?**
   SSE frames must reach the browser immediately.
3. **Where should SQLite live in a container?**
   On a mounted volume, not the ephemeral container filesystem.

---

## 12. CI pipeline

### 1. What is it?

Continuous integration runs lint, tests, evaluation gates, and build checks on
every push and pull request. NEXUS has one GitHub Actions workflow with backend,
frontend, and Docker jobs.

### 2. Why do we need it?

A local pass can hide a missing dependency, a stale lockfile, a broken container
build, or a regression in the evaluation gate. CI gives every change the same
reproducible checks.

### 3. How does it work?

```mermaid
flowchart LR
    A["Push / PR"] --> B["Backend job"]
    A --> C["Frontend job"]
    A --> D["Docker job"]
    B --> B1["Ruff"]
    B --> B2["Secret scan"]
    B --> B3["pytest"]
    B --> B4["Eval gate"]
    B --> B5["Perf smoke"]
    B --> B6["Framework parity"]
    B --> B7["M13 gate"]
    C --> C1["npm ci"]
    C --> C2["lint"]
    C --> C3["Vitest"]
    C --> C4["build"]
    D --> D1["backend image"]
    D --> D2["frontend image"]
```

The backend job uses Python 3.12 and pip caching. The frontend job uses Node 22
and the lockfile. The Docker job builds both images. No live provider, cloud
credential, or database secret is required.

### 4. How does NEXUS use it?

The workflow runs on every branch push and pull request, with concurrency
cancellation. The permissions are read-only. The evaluation and M13 jobs write
reports in the workflow workspace; the committed reports are separate evidence
files.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Workflow | `.github/workflows/ci.yml` |
| Secret scan | `scripts/security_scan.py` |
| Eval gate | `experiments/eval/run_eval.py` |
| Perf smoke | `experiments/perf/benchmark.py` |
| M13 gate | `experiments/m13/benchmark.py` |
| Frontend scripts | `frontend/package.json` |

### 6. Execution flow

1. Checkout.
2. Install dependencies.
3. Lint and secret scan.
4. Run tests.
5. Run evaluation/performance/M13 gates.
6. Run frontend lint/test/build.
7. Build containers.
8. Report pass/fail.

### 7. Example

A pull request adds a new tool but forgets to add it to the public allowlist.
The backend tests fail on the projection contract, and the M13 gate fails on an
unexpected tool event. The PR cannot merge until the allowlist and tests are
updated.

### 8. Trade-offs

CI is fast because it is offline, but it cannot detect a live provider outage or
a cloud IAM misconfiguration. Docker build smoke does not run the container or
exercise PostgreSQL. Those require separate credentialed or integration jobs.

### 9. Interview questions

1. **Why does CI run a secret scan if `.env` is gitignored?**
   Accidents happen; a scan catches keys in code, fixtures, or history-adjacent
   files.
2. **What is not covered by CI?**
   Live Gemini calls, OIDC against a real IdP, pgvector integration, Cloud Run,
   GPU performance, and production load.
3. **Why use a read-only token permission?**
   The workflow only needs to read the repository; least privilege limits damage
   from a compromised action.

---

## 13. Deployment topology and the Cloud Run runbook

### 1. What is it?

Deployment topology is how the API, frontend, database, and secrets are placed
in an environment. NEXUS documents local, container, and Cloud Run paths.

### 2. Why do we need it?

A demo that runs on localhost is not a production service. Deployment requires
identity, TLS, secrets, durable storage, health checks, scaling, rollback, and
cost controls. The repository documents the steps without claiming they were
executed.

### 3. How does it work?

Local: `python web_app.py` with SQLite and FAISS. Container: Compose with
PostgreSQL/pgvector, API, and nginx. Cloud Run: build/push an image, deploy with
Secret Manager values, disable unauthenticated access, attach Cloud SQL, and
route traffic by revision.

The documented Cloud Run command uses `--allow-unauthenticated=false`, secret
mounts for `GEMINI_API_KEY` and `DATABASE_URL`, and a max of four instances.
Rollback routes 100% of traffic to the previous revision.

### 4. How does NEXUS use it?

The repository provides the Dockerfiles, Compose stack, healthchecks, and
runbook. No cloud resource, DNS change, or production deployment was created by
this work. The PostgreSQL checkpoint and operation-ledger paths are available
for a multi-instance deployment, but sessions and approvals remain SQLite-backed
and would need a shared store for full horizontal scaling.

### 5. Code references

| Responsibility | Code / document |
| --- | --- |
| Container images | `Dockerfile`, `frontend/Dockerfile` |
| Local stack | `compose.yaml` |
| Runbook | `docs/DEPLOYMENT.md` |
| Readiness | `support_agent/web.py` (`/api/ready`) |
| Checkpoint backend | `support_agent/platform/checkpoint.py` |
| Session backend | `support_agent/platform/sessions.py` |

### 6. Execution flow

1. Build and push an immutable image.
2. Provision PostgreSQL/pgvector and secrets.
3. Deploy a revision with the image digest.
4. Verify `/api/ready`.
5. Run a smoke turn.
6. Promote dev → staging → production.
7. Roll back by routing traffic to the previous revision.

### 7. Example

```bash
gcloud run deploy nexus-api \
  --image REGION-docker.pkg.dev/PROJECT/nexus/api:COMMIT \
  --region REGION \
  --min-instances 0 --max-instances 4 \
  --memory 1Gi --cpu 1 \
  --set-secrets GEMINI_API_KEY=gemini-key:latest,DATABASE_URL=database-url:latest \
  --allow-unauthenticated=false
```

This command is a runbook example, not evidence of a deployment.

### 8. Trade-offs

Cloud Run scales to zero and reduces operational overhead, but cold starts and
instance-local SQLite are problematic. A shared PostgreSQL store, external
session store, and shared rate limiter are needed for a real multi-instance
deployment. Secret Manager and IAM add setup work but remove secrets from the
image.

### 9. Interview questions

1. **Why is `--allow-unauthenticated=false` important?**
   The service must sit behind an authenticated boundary; the app's OIDC or
   trusted resolver still enforces identity.
2. **What breaks first at multiple instances?**
   SQLite sessions/approvals, the in-process rate limiter, and process-local
   locks.
3. **How do you roll back a Cloud Run revision?**
   Route traffic to the previous revision, verify readiness, then investigate.

---

## 14. Provider abstraction and live-call controls

### 1. What is it?

A provider abstraction hides vendor-specific HTTP details behind a common chat
interface. NEXUS has a `ProviderRegistry`, a `ModelRouter`, offline and HTTP
providers, and a separate native Gemini path for the main chat graph.

### 2. Why do we need it?

The platform layer needs to compare models, route by task and budget, and run
offline. The main chat graph needs the native LangChain Gemini integration for
tool calling and structured output. Conflating the two would make the docs and
the runtime misleading.

### 3. How does it work?

The main chat path uses `ChatGoogleGenerativeAI` with `GEMINI_MODEL` (default
`gemini-3.1-flash-lite`). The platform path builds a registry with deterministic,
Gemini, Bedrock, Azure OpenAI, and Vertex adapters. `ModelRouter` chooses a model
by task, availability, and estimated cost. Live HTTP transport requires
`allow_live=True` and credentials.

The RAG embedding path uses `ALLOW_LIVE_PROVIDER_CALLS=1` as an explicit live
opt-in and blocks live calls otherwise. vLLM settings exist but have not been
validated on GPU hardware.

### 4. How does NEXUS use it?

`web_app.py` builds the native chat agent and the platform services. The main
chat does not route through `ModelRouter`; it calls Gemini directly. The platform
console and `/api/platform/llm/complete` use the registry/router. The default
registry is offline (`allow_live=False`) unless a caller explicitly enables live
calls.

### 5. Code references

| Responsibility | Code |
| --- | --- |
| Native chat model | `tech_support_agent.py` (`ChatGoogleGenerativeAI`, `GEMINI_MODEL`) |
| Provider interface | `support_agent/platform/providers.py` (`ChatProvider`) |
| Registry/router | `support_agent/platform/providers.py` (`ProviderRegistry`, `ModelRouter`) |
| Default registry | `support_agent/platform/providers.py` (`build_default_registry`) |
| Platform composition | `support_agent/platform/services.py` (`build_platform_services`) |
| RAG live-call guard | `support_agent/rag/settings.py` (`ALLOW_LIVE_PROVIDER_CALLS`) |
| vLLM settings | `support_agent/platform/llm_perf.py` |

### 6. Execution flow

1. The main chat agent is constructed with native Gemini.
2. The platform registry is constructed with offline providers.
3. A platform request asks the router for a task.
4. The router picks an available model within budget.
5. A live provider is used only if explicitly enabled and configured.
6. The RAG layer blocks live embeddings unless the flag is set.
7. Health/catalog reports availability without exposing keys.

### 7. Example

A developer sets `GEMINI_API_KEY` and runs the main chat. The native path works
with Gemini. A platform `/api/platform/llm/complete` call still routes to the
deterministic provider unless live platform calls are enabled. The two paths can
have different availability, which is why the health payload and docs separate
them.

### 8. Trade-offs

A provider abstraction improves portability and testing but adds a second
configuration surface. The main chat keeps native tool-calling fidelity; the
platform path gains routing and budget control. Live calls add cost, latency,
data-retention, and key-management risk, so they are opt-in.

### 9. Interview questions

1. **Does the main chat use `ModelRouter`?**
   No. It uses native `ChatGoogleGenerativeAI`; the router serves platform and
   multi-agent paths.
2. **How are live provider calls gated?**
   The platform registry defaults to `allow_live=False`; the RAG layer checks
   `ALLOW_LIVE_PROVIDER_CALLS`; the vLLM path is configuration-only.
3. **Why keep a deterministic provider?**
   It makes tests, evaluation, and demos reproducible and free.

---

## 15. Known gaps and production readiness

### 1. What is it?

This section records what the evidence does **not** prove and what an operator
must still do before calling the system production-ready.

### 2. Why do we need it?

It is easy to over-read a green CI run or a passing offline benchmark. A clear
gap list prevents false claims and gives the next engineer a prioritized backlog.

### 3. How does it work?

| Gap | Status | Impact |
| --- | --- | --- |
| Live Gemini/embedding verification after key rotation | **Blocked** | Current live quality is unverified |
| Human review of retrieval gold labels | **Planned** | Metrics are directional |
| Larger answer/regression datasets | **Planned** | Overfitting risk |
| LangSmith production traces | **Not verified** | No live trace evidence |
| OpenTelemetry exporter in production | **Configuration-only** | No collector/backend evidence |
| PostgreSQL/pgvector integration rerun | **Blocked without test DB** | pgvector path not currently exercised |
| Cloud Run deployment | **Not executed** | No cloud, DNS, or IAM evidence |
| Shared session/approval/rate-limit store | **Not implemented** | Multi-instance scaling limited |
| OIDC against a real IdP | **Not verified** | Enterprise login unproven |
| Shared OIDC revocation | **Deferred** | Copied cookies valid until expiry |
| GPU/vLLM benchmark | **Not run** | No throughput/latency evidence |
| Live non-Gemini providers | **Configuration-only / unverified** | Adapters exist, not proven live |
| React approval/history parity | **Partial** | Vanilla client is the complete path |
| External security audit | **Not performed** | No certification claim |

### 4. How does NEXUS use it?

The repository labels reports as offline where appropriate, keeps
`labels_reviewed: false`, and documents the Cloud Run runbook as unexecuted. The
health/readiness payloads report what is actually configured instead of assuming
optional dependencies exist.

### 5. Code references

| Responsibility | Code / document |
| --- | --- |
| M13 limits | `docs/M13_INTEGRATION_BENCHMARK.md` |
| Deployment status | `docs/DEPLOYMENT.md` |
| Security residual risks | `docs/SECURITY_GOVERNANCE.md` |
| Evaluation limits | `docs/EVALUATION_AND_PERFORMANCE.md` |
| Offline report flags | `reports/m13_integration_2026-12-13.json` |

### 6. Execution flow

1. Read the latest report and its scope flags.
2. Identify which claims are offline, live, or unverified.
3. Run the missing credentialed or hardware experiment.
4. Record the evidence and update the status.
5. Only then tighten the public claim.

### 7. Example

The M13 report passes its gate but says `not_live_evidence: true` and uses
`fake-hash-v1` embeddings. A reviewer must not present it as proof that the
production Gemini/FAISS path answers real employee questions better than BM25.

### 8. Trade-offs

A conservative status list can look like the project is incomplete, but it is
more useful than an inflated claim. The team can still ship a demo with explicit
boundaries. Production readiness requires operational work, not just more code.

### 9. Interview questions

1. **What is the difference between “tests pass” and “production-ready”?**
   Tests cover selected behaviors offline; production readiness includes live
   identity, secrets, data retention, scaling, monitoring, and incident response.
2. **Which missing item would you prioritize first?**
   Key rotation and a live, post-rotation evaluation, because it blocks every
   other quality claim.
3. **Why keep offline evidence at all?**
   It catches deterministic regressions cheaply and documents the contract even
   when live credentials are unavailable.

---

## Chapter summary

NEXUS treats evaluation as two layers: a runtime judge for individual answers
and an offline harness for reproducible release decisions. Retrieval and answer
metrics are implemented and tested, but the committed numbers are offline
evidence with provisional labels. Metrics, logs, health checks, containers, and
CI make the system operable; LangSmith, OpenTelemetry, PostgreSQL/pgvector,
Cloud Run, and GPU serving remain credentialed or hardware-dependent follow-ups.
The honest status is more valuable than a green number without a scope.
