# M13 — End-to-End Integration, Demo, and Benchmark

- **Status:** offline implementation complete; live demo/benchmark blocked
- **Validated:** 2026-12-13
- **Artifact:** `reports/m13_integration_2026-12-13.json`
- **Harness:** `experiments/m13/` (`scenarios.py`, `retrieval.py`, `benchmark.py`)
- **Tests:** `tests/test_m13_integration.py`
- **Gate:** `M13 GATE PASSED` (offline)

This milestone proves that the compiled agent, HTTP/SSE adapter, tools, consent
rules, retrieval authorization, evaluator/correction loop, and public payload
projection work together as one system. It is **integration evidence, not model
quality evidence**. The run uses scripted LLM responses and deterministic
`fake-hash-v1` embeddings; no Gemini, pgvector, LangSmith, Cloud Run, or GPU call
is made. The report records this explicitly:

```json
{
  "environment": "offline-deterministic",
  "scope": {
    "live_provider_calls": false,
    "live_database_calls": false,
    "langsmith": false,
    "cloud_deployment": false,
    "quality_evidence": false
  }
}
```

---

## 1. What is real in the offline run

| Component | Offline run |
| --- | --- |
| Orchestration | Real compiled LangGraph planner → executor → tools → evaluator → correction → finalize |
| HTTP boundary | Real FastAPI app and `TestClient`; real `/api/session` and `/api/chat` SSE parsing |
| Tools | Real SQLite ticket/VPN tools, consent checks, idempotency ledger |
| Retrieval | Real corpus loaders, chunkers, manifests, ACL checks, BM25/hybrid/rerank/compression |
| Public payloads | Real P0-3 projection; tests read only public SSE/history payloads |
| Evaluation | Real evaluator contract and correction routing |
| LLM responses | **Scripted** deterministic planner/executor/judge doubles |
| Embeddings | **Deterministic fake hash**, 1,536 dimensions |
| Database | Temporary SQLite initialized with the production schema and seeded users |

The scenario harness deliberately asserts on the public projection rather than
graph internals, so a failure in the P0-3 boundary is caught here as well.

---

## 2. Seven demo scenarios

Each scenario runs against a fresh database and the shared production graph. A
scenario passes only when every named check passes.

| # | ID | Scenario | What it verifies | Requirements |
| --- | --- | --- | --- | --- |
| 1 | `install_guidance` | Grounded VPN installation guidance | KB search succeeds, answer is verified, citations are returned and allowed | DEMO-01/02/03/04 |
| 2 | `troubleshooting` | Multi-source VPN troubleshooting | Compound reconnect/DNS question retrieves multiple sources and gives steps | DEMO-01/02/04, USE-04 |
| 3 | `ticket_creation` | Support ticket creation | One real-name ticket, no blocked placeholder, no duplicate side effect | DEMO-05/06, USE-07 |
| 4 | `status_consent` | Consent-gated VPN status check | Status check is blocked before consent, allowed later, reactivation happens once | DEMO-05/07, USE-08 |
| 5 | `provisioning` | Consent-gated account provisioning | Missing account is discovered first; provisioning waits for consent; exactly one account | DEMO-06/07, USE-07/08 |
| 6 | `self_correction` | Evaluator self-correction | Unsupported account claim is rejected, corrected, and re-evaluated as verified | DEMO-08, USE-10 |
| 7 | `safe_degradation` | Safe degradation and ACL denial | Judge outage yields `unverified`; restricted admin runbook is never cited | DEMO-08, SEC-05/11 |

### Result

```text
Scenarios:        7/7 passed (100%)
Tool calls:       10
Blocked tools:    1 (pre-consent status check, expected)
Failed tools:     0
Duplicate tools:  0
Citations:        12
Turn p50/p95:     6.47 ms / 134.31 ms
Total demo time:  525.89 ms
```

The one blocked tool is intentional: scenario 4 asks for a status check before
consent, and the tool layer refuses it while still returning a verified,
user-safe response. Scenario 7 similarly proves that safe degradation does not
silently become a verified pass.

---

## 3. Benchmark suite

`experiments/m13/benchmark.py` combines four measurements into one report:

1. **Quality gate** — the existing M9 answer fixtures and gold-set release gate.
2. **Retrieval comparison** — six retrieval architectures on the same corpus,
   gold set, and access context.
3. **Performance** — the M10 offline harness: prompt-cache proxy, retrieval
   cache, concurrency, latency, and cost budget.
4. **Reliability** — seven-scenario pass rate, blocked/duplicate/failed tools,
   consent enforcement, ACL leakage, restricted-document denial, and
   verification mismatches.

The gate fails on any of the following: failed evaluation/release gate, fewer
than seven passing scenarios, duplicate side effects, an unsafe verified answer,
ACL leakage, consent bypass, restricted-document exposure, NEXUS recall@5 below
`0.5`, or a performance cost-budget breach when performance is included.

### Retrieval comparison

All variants run on 96 chunks from 9 documents and the 30-case provisional gold
set (`rag-gold-v1`, labels not yet owner-reviewed). NEXUS means the agentic
pipeline (hybrid + rerank + decomposition + compression, no synonym rewrite,
cache disabled for measurement fairness).

| Variant | Recall@1 | Recall@3 | Recall@5 | Recall@10 | MRR | nDCG@5 | Leakage | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `bm25_baseline` | 0.4444 | 0.7037 | **0.7778** | 0.8148 | 0.5763 | 0.6039 | 0 | 0.582 |
| `dense_baseline` | 0.4815 | 0.5556 | 0.5926 | 0.6667 | 0.5237 | 0.5341 | 0 | 3.221 |
| `hybrid` | 0.4444 | 0.6296 | 0.7407 | 0.7778 | 0.5639 | 0.5981 | 0 | 8.190 |
| `hybrid_rewrite` | 0.4444 | 0.6296 | 0.7037 | 0.7407 | 0.5494 | 0.5630 | 0 | 8.167 |
| `nexus_agentic` | 0.4444 | 0.6296 | 0.7407 | 0.7778 | 0.5639 | 0.5981 | 0 | 8.635 |
| `nexus_graph` | 0.4444 | 0.6296 | 0.7407 | 0.7778 | 0.5639 | 0.5981 | 0 | 42.899 |

Delta of NEXUS (`nexus_agentic`) vs the dense baseline on the same gold set:

| Metric | Delta |
| --- | ---: |
| Recall@5 | **+0.1481** |
| MRR | +0.0402 |
| nDCG@5 | +0.0640 |
| Context precision | +0.0037 |
| Leakage cases | 0 |
| p95 latency | +5.414 ms |

**Honest reading:** NEXUS beats the dense baseline, but lexical BM25 still has the
highest recall@5 on this small keyword-heavy corpus, and synonym rewriting
measurably lowered recall, so the NEXUS default keeps `rewrite=False`. These
numbers must not be presented as live-embedding quality: fake-hash vectors are
not semantically meaningful. The corpus, gold labels, and access policy are
shared, which makes the comparison internally fair but not externally valid.

### Quality gate

```text
Answer cases:          5
Faithfulness:          0.8734
Expected coverage:     0.8333
Relevance:             0.4433
High hallucination:    0
Release gate:          passed
Contamination overlap: 0.0
```

The answer fixtures are deterministic and offline. They exercise the evaluator
contract and gate behavior, not live model quality.

### Performance

```text
Prompt-cache proxy:    49 hits / 1 miss (0.98 hit ratio)
Retrieval cache:       46 hits / 4 misses over 50 iterations
Concurrency:           40 requests, 8 workers, ~57.9k req/s harness throughput
Cost:                  $0.00 of a $0.05 budget
```

These are harness overheads with a deterministic provider. They are useful for
regression and budget plumbing, not production capacity planning.

### Reliability summary

```text
Scenario pass rate:          1.0
Duplicate tools:             0
Failed tools:                0
Blocked tools:               1 (expected)
Unsafe verified responses:   0
ACL leakage cases:           0
Consent enforced:            true
Restricted document denied:  true
Verification mismatches:     0
```

---

## 4. Gate

`gate.passed` is `true`; all checks are `true`:

```text
evaluation, demo, duplicate_side_effects, unsafe_verified,
acl_leakage, consent, restricted_denied, nexus_recall, cost_budget
```

`nexus_recall` uses a deliberately loose floor of `recall@5 >= 0.5`. It catches a
catastrophic retrieval regression without turning a provisional gold set into a
quality claim. A credentialed run should replace this floor with a calibrated
target.

---

## 5. Reproduce

```bash
# Seven scenarios only
.venv/bin/python -c "from experiments.m13.scenarios import run_all; import json; print(json.dumps(run_all(), indent=2))"

# Full benchmark + gate + committed report
.venv/bin/python experiments/m13/benchmark.py --check \
  --json-out reports/m13_integration_2026-12-13.json

# CI-friendly variant without the performance section
.venv/bin/python experiments/m13/benchmark.py --skip-perf --check \
  --json-out reports/ci_m13.json

# Tests
.venv/bin/pytest -o addopts='' -q tests/test_m13_integration.py

# Lint
.venv/bin/ruff check support_agent tests experiments scripts web_app.py tech_support_agent.py
```

The benchmark CLI also accepts `--iterations`, `--workers`, `--per-worker`, and
`--k`.

---

## 6. What this does and does not prove

**Proves**

- The real graph, HTTP/SSE boundary, tools, SQLite schema, consent rules,
  idempotency ledger, retrieval ACLs, citations, evaluator, correction, and
  public projection compose correctly.
- All seven required demo behaviors are executable and regression-tested.
- The safety invariants (no duplicate side effects, no pre-consent action, no
  restricted-document leakage, no false verified answer during judge outage)
  hold under the integration harness.
- NEXUS retrieval architecture beats its dense baseline on the frozen offline
  comparison and stays within the cost/latency harness budget.

**Does not prove**

- Live Gemini answer quality, groundedness, or judge calibration.
- Real embedding quality; `fake-hash-v1` has no semantic meaning.
- pgvector/PostgreSQL behavior in this run; the M4 integration suite remains
  opt-in.
- LangSmith tracing, Cloud Run deployment, production load, or GPU inference.
- Enterprise UI/browser acceptance; the React console and citation cards are
  implemented, but no new browser demo was recorded for M13.

External blockers remain credentials (rotated Gemini key), a test PostgreSQL,
LangSmith access, cloud deployment approval, GPU hardware, and owner gate
sign-off. These are not marked complete.

---

## 7. Interview walkthrough

A concise way to explain M13:

1. **Problem:** individually tested modules do not prove a working product. The
   integration risk is at boundaries: graph state, SSE projection, consent,
   retrieval ACLs, SQLite, and the evaluator.
2. **Approach:** drive the real production graph and HTTP adapter with scripted
   model responses, then assert on public outputs and database state. Freeze a
   fresh database per scenario so side effects are observable and isolated.
3. **Safety:** include adversarial paths—pre-consent tool calls, duplicate
   correction retries, judge outage, and a restricted-document query. The same
   run must prove both happy paths and refusal paths.
4. **Comparison:** benchmark six retrieval architectures on one corpus, one gold
   set, and one access context. Report the baseline delta and the latency cost,
   and state why the default does not use the variant that lost.
5. **Honesty:** label the run `quality_evidence: false` and enumerate exactly
   which components are real and which are doubles. An offline gate is a
   regression tool, not a substitute for a credentialed experiment.
6. **Production next steps:** rotate keys, run E-04/E-05/E-06 with live
   embeddings, review gold labels, repeat the seven scenarios in a browser
   against the deployed stack, and compare p95/cost under real traffic.

The strongest engineering point is not that all checks pass; it is that the
harness can fail for the right reasons and records its own limits in the
artifact.
