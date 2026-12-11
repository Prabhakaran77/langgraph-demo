# NEXUS Hands-On Guide

- **Version:** 0.1 (roadmap-stage walkthroughs)
- **Date:** 2026-12-11
- **Status:** setup commands reflect the current baseline; milestone labs are planned and must not be started before approval.

> Rule: understand the concept and design first, then run the lab. Every lab ends with an experiment record and a short explanation in your own words.

---

## 1. Safety and Cost

- Use a dedicated Gemini API key and embedding key.
- Never commit `.env`; `.env.example` contains placeholders only.
- Set provider budgets/alerts before load tests.
- Do not run destructive SQL against anything but the demo database.
- Do not paste real employee data, tickets, or secrets into prompts, evals, or traces.
- Live tests can cost money; run them deliberately, not in a loop.

---

## 2. Current Baseline Setup

```bash
cd /Users/pvks/PycharmProjects/langgraph-demo
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

cp .env.example .env
# edit .env with your own keys

python init_db.py
python build_knowledge_base.py   # only if the FAISS index must be rebuilt
```

### Run the deterministic tests

```bash
pytest -o addopts='' -q
```

Expected baseline:

```text
66 passed, 2 skipped
```

### Run the CLI

```bash
python main.py
```

### Run the existing web UI

```bash
python web_app.py
# open http://127.0.0.1:8000
```

The current web adapter is single-worker and keeps sessions in memory. Do not run multiple Uvicorn workers.

### Run live integration tests (opt-in, costs tokens)

```bash
RUN_LIVE_TESTS=1 pytest -o addopts='' -q tests/test_live_integrations.py
```

Record the result in `PROGRESS.md`; never commit the key or raw traces containing sensitive data.

---

## 3. How to Use Each Lab

Every lab follows this template:

1. **Concept:** read the linked `CONCEPTS.md` card.
2. **Design:** write the smallest design that answers the question.
3. **Implement:** make the change on a branch, with tests.
4. **Experiment:** run the defined variants on the same fixture.
5. **Evaluate:** record metrics and failure cases.
6. **Debug:** use `DEBUGGING.md` if something fails.
7. **Document:** update the concept card, experiment, and progress.
8. **Integrate:** only after review and approval.

Do not skip step 1. Do not merge step 3 without step 4.

---

## 4. Milestone Labs

### M0 — Baseline and hygiene

**Goal:** prove the starting point is reproducible.

1. Rotate the exposed keys.
2. Confirm `.env`, `.venv/`, caches, and `support_demo.db` are not tracked.
3. Clone into a fresh directory; follow setup; run tests.
4. Record baseline latency/tokens/cost for three representative turns.
5. Run the three existing regression cases and store scores.
6. Snapshot the current API/SSE events with `curl -N`.

**Deliverable:** baseline section in `EXPERIMENTS.md` (E-00) and G0 approval.

### M1 — Fundamentals lab

1. Tokenize the same prompt with two models and compare counts.
2. Run zero-shot, few-shot, and schema-constrained extraction on five cases.
3. Map the existing graph to planning, ReAct, reflection, memory, and HITL.
4. Write a one-page explanation of why the agent is not a chatbot.

**Experiment:** E-01.

### M2 — Framework parity lab

1. Freeze the common task and fixtures.
2. Implement it in LangGraph first (baseline).
3. Implement minimal versions in at least two other frameworks.
4. Score all seven using the matrix in `LEARNING_ROADMAP.md`.
5. Record setup time, LOC, failure modes, and missing capabilities.

**Experiment:** E-02. **Output:** ADR.

### M3 — Harden the existing agent

1. Add typed tool schemas and result models.
2. Add an activity-event contract.
3. Add retry/timeout classification for read-only tools.
4. Build the React/TS shell against the existing SSE API.
5. Keep the vanilla UI at `/legacy`.
6. Run all tests and a browser smoke test.

**Experiment:** E-03 (UI/stream parity).

### M4 — Ingestion and pgvector

1. Create a document manifest (source, version, owner, ACL, checksum).
2. Ingest the VPN guide plus two other source types.
3. Implement fixed, recursive, semantic, and sentence-window chunkers.
4. Compare two embedding models on the same gold set.
5. Load chunks into pgvector with HNSW.
6. Return citations with document/page/section/chunk IDs.
7. Measure recall@5 and citation accuracy.

**Experiments:** E-04, E-05, E-06.

### M5 — Advanced retrieval

Run each technique as a separate variant against the same gold set:

1. dense vs BM25 vs hybrid (E-07);
2. no rerank vs cross-encoder vs LLM rerank (E-08);
3. original query vs rewrite vs decomposition (E-09);
4. sentence-window (E-10);
5. auto-merging (E-11);
6. context compression (E-12);
7. OKF packaging experiment (E-13);
8. CAG prototype (E-14);
9. GraphRAG/KAG narrow experiment (E-15).

For each: record quality, latency, tokens, cost, and failure cases. Keep only techniques that earn their complexity.

### M6 — Agentic RAG

1. Add a query router (KB, tickets, structured VPN, no retrieval).
2. Add retrieve → assess → refine with a hard loop budget.
3. Add a sufficiency check and abstention path.
4. Preserve citations across synthesis.
5. Compare single-shot vs agentic vs GraphRAG (E-16).

**Success:** router accuracy and cost are measured; loops terminate; citations remain correct.

### M7 — MCP, approvals, durable memory

1. Expose a safe tool subset through an MCP server.
2. Compare direct binding vs MCP (E-17).
3. Add a LangGraph checkpointer and thread IDs.
4. Add approval records, interrupts, resume, expiry, and audit.
5. Persist consent/idempotency across restart.
6. Add approval cards and waiting states to React.

**Success:** restart does not lose an approval; duplicate side effects are impossible; denial is audited.

### M8 — Multi-agent experiment

1. Implement supervisor + retrieval/diagnostics/ticketing specialists.
2. Compare single agent, supervisor, and graph orchestration (E-18).
3. Measure task success, tokens, latency, and coordination failures.
4. Write an ADR: adopt only if the evidence supports it.

### M9 — Evaluation and LangSmith

1. Build a 50+ case multi-turn dataset with tool/approval/citation expectations.
2. Add retrieval, answer, task, and safety metrics.
3. Calibrate the judge against human labels.
4. Add hallucination detection (E-19).
5. Run LangSmith experiments and store trace links.
6. Add an eval gate to CI.

**Success:** a release candidate cannot pass without an eval report.

### M10 — Performance

1. Measure TTFT, p50/p95 latency, tokens, throughput, and cost/task.
2. Test prompt-prefix caching (E-20).
3. Test quantization where hardware permits (E-21).
4. Test vLLM where hardware permits (E-22).
5. Load-test concurrency (E-23).
6. Compare models (E-24).
7. Apply only optimizations that preserve quality gates.

### M11 — Backend and cloud

1. Add Postgres migrations and repositories.
2. Add async ingestion/eval jobs.
3. Add retries/timeouts/circuit breakers.
4. Add logs, metrics, health/readiness.
5. Build Docker images and Compose.
6. Add GitHub Actions CI/CD.
7. Deploy to Cloud Run.
8. Implement Bedrock/Azure/Vertex adapters and swap test (E-25).

### M12 — Security

1. Add auth and roles.
2. Enforce ACL filters in every retrieval path.
3. Run prompt-injection red-team cases.
4. Add PII redaction and retention/deletion.
5. Add rate limits and tool permission boundaries.
6. Scan dependencies and images.
7. Map controls to OWASP LLM Top 10 and NIST AI RMF.
8. Write incident response and run a drill.

### M13 — Integration and demo

1. Integrate approved capabilities behind stable interfaces.
2. Run the full benchmark.
3. Verify all seven demo scenarios.
4. Complete the React UI and accessibility pass.
5. Record the stakeholder demo.
6. Write the final architecture and interview walkthrough.

---

## 5. UI Labs

### U1 — React shell

- Vite + React + TypeScript.
- Typed SSE client.
- Message bubbles, timestamps, loading/typing states.
- History sidebar and new conversation.
- Error card with safe retry.
- Responsive layout.

**Done when:** the shell streams a real turn from the existing API and preserves the vanilla UI as fallback.

### U2 — Trust and control

- Citation cards with document/page/section and snippet.
- Friendly activity timeline.
- Tool success/failure cards.
- Approval cards with approve/deny and waiting state.
- Resume after approval.

**Done when:** a user can verify an answer and approve a ticket action without seeing raw logs.

### U3 — Enterprise polish

- Welcome screen with real VPN examples.
- Mobile layouts.
- Keyboard navigation, focus states, ARIA labels, contrast, reduced motion.
- Demo mode clearly labeled.
- No raw prompts, chain-of-thought, secrets, or stack traces.

**Done when:** the demo passes a stakeholder review and an accessibility checklist.

---

## 6. Experiment Handoff Template

When you ask the user to run an experiment, provide:

```text
Experiment ID:
Question:
Hypothesis:
Variants:
Dataset/version:
Command(s):
What to observe:
How to record results:
Expected duration/cost:
Safety notes:
```

Store results in `EXPERIMENTS.md`, not in chat only.

---

## 7. Definition of Done for a Lab

- [ ] Concept card is complete.
- [ ] Design is written before code.
- [ ] Implementation is tested.
- [ ] Experiment is reproducible.
- [ ] Metrics and failure cases are recorded.
- [ ] Debugging notes are captured.
- [ ] Documentation is updated.
- [ ] Integration is reviewed and approved.
- [ ] User can explain the result without reading the code.
