# NEXUS Evaluation and Performance (M9–M13)

- **Date:** 2026-12-13
- **Status:** offline metrics and gates implemented; live traces and cloud
  benchmarks remain blocked
- **Artifacts:**
  - `reports/m9_eval_2026-12-13.json`
  - `reports/m10_performance_2026-12-13.json`
  - `reports/m13_integration_2026-12-13.json`

All numbers below were produced locally with deterministic providers. They
measure the harness, retrieval pipeline, caching, and evaluation code — not
hosted model latency.

---

## 1. Evaluation datasets

| Dataset | Path | Cases | Status |
| --- | --- | ---: | --- |
| Retrieval gold set | `experiments/rag/gold_set_v1.json` | 30 | Provisional; human labels unreviewed |
| Answer fixtures | `experiments/eval/answer_cases_v1.json` | 5 | Deterministic offline fixture |
| Existing regression cases | `tests/` | — | Full suite |

The retrieval gold set keeps its `labels_reviewed: false` status. No claim of
human-verified retrieval quality is made.

---

## 2. Metrics implemented

| Metric | Function | Meaning |
| --- | --- | --- |
| Recall@k | `recall_at_k` | Share of relevant ids retrieved |
| Precision@k | `precision_at_k` | Share of retrieved ids that are relevant |
| MRR | `reciprocal_rank` | Rank of the first relevant hit |
| nDCG@k | `ndcg_at_k` | Rank-weighted relevance |
| Faithfulness | `answer_faithfulness` | Answer tokens supported by context |
| Relevance | `answer_relevance` | Answer overlap with the question |
| Expected coverage | `AnswerCase.metrics` | Required terms present |
| Hallucination risk | `hallucination_risk` | Low/medium/high from faithfulness |
| Judge agreement | `cohen_kappa` | Inter-rater agreement |
| Contamination | `contamination_report` | Dataset/corpus overlap |
| Failure taxonomy | `summarize_failures` | Category counts |
| Cost | `CostTracker` | Tokens/cost per task and budget state |
| Release gate | `release_gate` | Faithfulness, hallucination, optional recall |

---

## 3. M9 offline result

Command:

```bash
.venv/bin/python experiments/eval/run_eval.py --check \
  --json-out reports/m9_eval_2026-12-13.json
```

Result (`rag-gold-v1`, no retriever configured in this run):

| Dimension | Value |
| --- | ---: |
| Retrieval cases | 30 |
| Retrieval measured | false (no retriever attached) |
| Answer cases | 5 |
| Faithfulness | 0.8734 |
| Relevance | 0.4433 |
| Expected coverage | 0.8333 |
| High hallucination risk | 0 |
| Dataset overlap | 0 |
| Release gate | passed (answer + hygiene checks; recall skipped when unmeasured) |

Interpretation:

- The answer fixtures are deliberately short; relevance is the weakest metric
  because terse answers cover fewer question tokens.
- Retrieval metrics require a configured retriever. When the platform service is
  composed in the web app with the FAISS retriever, `retrieval.measured` becomes
  true and the recall check is enforced.
- The gate is intentionally conservative: CI fails on missing cases, dataset
  overlap, low faithfulness, or more than one high-risk answer.

---

## 4. M10 offline performance result

Command:

```bash
.venv/bin/python experiments/perf/benchmark.py --iterations 100 \
  --json-out reports/m10_performance_2026-12-13.json
```

| Measurement | p50 | p95 | Notes |
| --- | ---: | ---: | --- |
| Deterministic provider | 0.001 ms | 0.002 ms | Harness overhead only |
| Fresh prompt-cache miss | 0.003 ms | — | 1 miss / 100 |
| Cached prompt hit | 0.000 ms | — | 99 hits, hit ratio 0.99 |
| Advanced retrieval | 0.002 ms | 0.003 ms | Hybrid + rerank + CAG, 96/100 cache hits |
| Concurrent requests (8 workers) | — | 0.009 ms | 40 requests, ~52.9k req/s harness throughput |

Cost: deterministic provider costs `$0.00`; `CostTracker` remained within the
`$0.05` budget. Real provider cost is recorded per request by `UsageLedger` and
`ProviderRegistry.complete()` using the model price table.

### What this proves

- Caching and routing paths work and are measured before/after.
- The retrieval pipeline has bounded context and stable behavior.
- The harness can sustain concurrent calls without shared-state corruption.

### What this does not prove

- Hosted LLM latency, TTFT, or token throughput.
- GPU serving behavior (vLLM, quantization).
- Production load at realistic model latency.

Those require live credentials or GPU hardware and are recorded as blockers in
`PROGRESS.md`.

### M13 integrated offline result (2026-12-13)

```bash
.venv/bin/python experiments/m13/benchmark.py --check \
  --json-out reports/m13_integration_2026-12-13.json
```

The M13 report aggregates the M9 evaluation gate, a six-variant retrieval
comparison, the M10 performance harness, and seven end-to-end demo scenarios.
The gate passed with 7/7 scenarios, 0 duplicate/failed tools, 0 ACL leakage,
consent enforced, and restricted-document denial verified. Retrieval comparison
on the shared provisional gold set:

| Variant | Recall@5 | MRR | nDCG@5 | p95 ms |
| --- | ---: | ---: | ---: | ---: |
| `bm25_baseline` | 0.7778 | 0.5763 | 0.6039 | 0.582 |
| `dense_baseline` | 0.5926 | 0.5237 | 0.5341 | 3.221 |
| `nexus_agentic` | 0.7407 | 0.5639 | 0.5981 | 8.635 |

NEXUS improves recall@5 by `+0.1481` over the dense baseline. BM25 remains
strongest on this small keyword-heavy corpus. The run uses scripted LLM
responses and `fake-hash-v1` embeddings, so the report sets
`quality_evidence: false`; it is integration and safety evidence only. See
`docs/M13_INTEGRATION_BENCHMARK.md`.

---

## 5. Release gate policy

| Check | Threshold | Enforcement |
| --- | --- | --- |
| Answer cases present | ≥ 1 | CI |
| Retrieval cases present | ≥ 1 | CI |
| Faithfulness | ≥ 0.50 | CI |
| Dataset overlap | none | CI |
| High-risk answers | ≤ 1 | CI |
| Retrieval recall | ≥ 0.60 when measured | Local/web gate |

Thresholds are deliberately modest because labels are provisional. Raise them
after human review of `rag-gold-v1` and a larger answer set.

---

## 6. Reproducing

```bash
# full tests
.venv/bin/pytest -o addopts='' -q

# evaluation gate
.venv/bin/python experiments/eval/run_eval.py --check

# performance
.venv/bin/python experiments/perf/benchmark.py --iterations 100

# M13 integrated demo + benchmark gate
.venv/bin/python experiments/m13/benchmark.py --check

# framework parity (LangGraph baseline)
.venv/bin/python experiments/frameworks/run_parity.py

# RAG performance & large-document benchmark (JSON/CSV/Markdown)
.venv/bin/python experiments/rag/performance_benchmark.py \
  --json-out reports/rag/rag_performance_benchmark.json \
  --csv-out reports/rag/rag_performance_benchmark.csv \
  --markdown-out reports/rag/rag_performance_benchmark.md \
  --print-format none

# platform evaluation endpoint (requires auth)
curl -s http://127.0.0.1:8000/api/platform/evaluation
```

The RAG benchmark measures all implemented chunking strategies on identical
10/100/500-page documents, embedding-cache cold vs warm runs, initial vs
repeated FAISS indexing, and retrieval p50/p95 plus Recall@5 on the fixed gold
set. See [`RAG_PERFORMANCE_BENCHMARK.md`](RAG_PERFORMANCE_BENCHMARK.md)
for the actual offline results and evidence limitations.

---

## 7. Remaining work

| Item | Blocker |
| --- | --- |
| Live E-04/E-05/E-06 retrieval/embedding comparisons | Rotated Gemini key + authorization |
| LangSmith datasets/traces | `LANGSMITH_API_KEY` and project |
| 50+ case multi-turn/approval dataset | Human labeling |
| Human judge calibration | Reviewer time |
| vLLM/quantization benchmarks | GPU host |
| Cloud load testing | Deployed environment + approval |
| Cost per successful live task | Live provider calls |
