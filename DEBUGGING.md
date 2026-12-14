# NEXUS Debugging Log and Runbooks

- **Version:** 0.1
- **Date:** 2026-12-11
- **Rule:** every non-trivial failure gets a reproducible case, a root cause, a fix, and a regression test.

---

## 1. Debugging Method

```text
Reproduce → Capture state/trace → Find first divergence → Hypothesize
→ Isolate → Fix → Test → Document → Prevent
```

### Questions to answer

1. What did the user see?
2. What was the expected behavior?
3. Which turn, request, and trace ID?
4. What did the agent plan?
5. Which tools/retrieval ran, with what arguments/results?
6. What did the judge see and score?
7. Was the failure deterministic or intermittent?
8. What is the smallest reproduction?
9. What test prevents recurrence?
10. Did the fix change cost, latency, or safety?

### Evidence to capture

- request/turn IDs;
- redacted prompt/response;
- graph node transitions;
- tool call arguments/results;
- retrieved chunk IDs and scores;
- evaluation scores/issues;
- latency breakdown;
- relevant SQL rows;
- browser console/network for UI issues.

**Never** paste secrets, full `.env` values, or real employee data into an issue.

---

## 2. Current Known Issues and Risks

| ID | Issue | Impact | Status / next action |
| --- | --- | --- | --- |
| DBG-001 | `.env` and keys were tracked in Git history | Credential exposure | Keys must be rotated; history purge decision in M0 |
| DBG-002 | `.venv`, caches, demo DB were tracked | Noisy diffs, slow clones | Untracked and ignored in `adfe2478` |
| DBG-003 | No durable checkpointer | State/approvals lost on restart | M7 |
| DBG-004 | In-memory sessions, single worker | Refresh works only while process lives | M7 |
| DBG-005 | No citations/provenance | Users cannot verify answers | M4 |
| DBG-006 | No true token streaming | Answer appears only at final event | U1 |
| DBG-007 | One PDF KB, three eval cases | Weak coverage | M4/M9 |
| DBG-008 | `langchain-community` FAISS deprecation | Future breakage | Plan migration in M4/M5 |
| DBG-009 | Existing docs claim an empty-draft guard bug that current code appears to fix | Documentation drift | Reconcile in M0 |
| DBG-010 | Live Gemini/LangSmith not verified in this audit | Unknown production behavior | M0 |
| DBG-011 | No auth/ACL | Data leakage risk | M12 |
| DBG-012 | Secret values may persist in old Git objects | Exposure risk | Rotate + assess history |

---

## 3. Baseline Runbooks

### 3.1 Tests fail on a fresh checkout

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -o addopts='' -q
```

Check:

- Python version (validated on 3.12);
- `.env` present only locally;
- no stale `__pycache__`;
- SQLite path permissions;
- test isolation (no real API calls).

### 3.2 Import or startup failure

```bash
python -c "import tech_support_agent; print('ok')"
python web_app.py
```

Look for:

- missing `GEMINI_API_KEY`;
- FAISS index missing/corrupt;
- embedding endpoint/key mismatch;
- package version drift;
- port already in use.

### 3.3 Gemini 401/403/429

- 401/403: key invalid, revoked, or wrong project.
- 429: quota/rate limit; back off, reduce concurrency.
- Check model name (`GEMINI_MODEL`) availability in the account/region.
- Do not retry a non-idempotent tool action because the model failed.

### 3.4 FAISS index fails to load

```bash
python build_knowledge_base.py
```

- Confirm `vpn_user_guide.pdf` exists.
- Confirm embedding model/key works.
- Check `faiss_index/index.faiss` and `index.pkl` are present.
- Rebuild is local; do not commit generated DBs.

### 3.5 SQLite schema or data issue

```bash
python init_db.py
sqlite3 support_demo.db '.tables'
sqlite3 support_demo.db 'select * from tickets limit 5;'
```

- The schema is additive (`CREATE TABLE IF NOT EXISTS`); there is no migration framework.
- Do not edit production data manually without a backup.
- For tests, use the temp DB fixture.

### 3.6 Web UI does not stream

- Check `/api/health`.
- Use `curl -N` against `/api/chat` to see raw SSE.
- Check proxy buffering (`X-Accel-Buffering: no`).
- Confirm one Uvicorn worker.
- Check the SSE parser for partial chunks.
- Verify the session ID is sent.

```bash
curl -N -X POST http://127.0.0.1:8000/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"session_id":"debug-1","message":"How do I install the VPN on Windows?"}'
```

### 3.7 Session/history lost

Expected today: sessions are in-memory, 6h TTL, 200-session cap, single process.
If this is unexpected, check:

- server restart;
- multiple workers;
- browser localStorage vs server history;
- session ID mismatch;
- TTL expiry.

Long-term fix: durable checkpointer + DB-backed sessions in M7.

### 3.8 Duplicate ticket or VPN action

- Check `completed_operations` / idempotency key.
- Check whether the process restarted (ledger is in-memory).
- Check retries: side-effect tools must not be retried blindly.
- Inspect `tool_call`/audit records.
- Fix: durable idempotency + unique DB constraint in M7.

### 3.9 Judge unavailable or malformed

Expected: the turn must not silently pass. Check:

- `verification_status`;
- `judge_fallback`;
- `deterministic_failures`;
- final `execution_status`;
- whether an explicit escalation was shown.

If a malformed judge result becomes a pass, treat it as a critical bug and add a regression test.

### 3.10 LangSmith trace missing

- Confirm `LANGCHAIN_TRACING_V2=true` and key/project.
- Check network egress.
- Check that `run_config()` is passed to the graph.
- Confirm sampling/redaction settings.
- Never print the key in logs.

### 3.11 Package/lint issues

```bash
.venv/bin/python -m pip check
.venv/bin/ruff check .
```

`ruff` may not be installed in the active environment; install `requirements-dev.txt` first. Do not “fix” lint by deleting tests.

### 3.12 Gemini 503/504 during baseline or regression

Symptom: planner, executor, or judge logs contain `503 UNAVAILABLE` or
`504 DEADLINE_EXCEEDED`, and the turn ends `unverified` or `escalated`.

1. Find the failed turn by `request_id`/`turn_id` in the JSON `turn_completed`
   log or the `X-Request-ID`/`X-Turn-ID` response headers.
2. Confirm the graph did not auto-pass: `verification_status` must be
   `unavailable`, not `verified`.
3. Do not increase timeouts just to hide the outage; bounded retries already
   apply and M9 owns quality thresholds.
4. Re-run the fixed dataset when the provider is healthy and append a new E-00
   run; never overwrite the failed run.

**Evidence:** E-00 on 2026-12-11 recorded 1/3 passes with 503/504 failures.

### 3.13 Correlation IDs missing from a log or trace

1. Check that the caller used `run_config(..., request_id=..., turn_id=...)`.
2. For HTTP, inspect `X-Request-ID` and `X-Turn-ID`.
3. For CLI, check the single `turn_completed` JSON record in stderr/stdout logs.
4. Scripted tests deliberately produce zero tokens; that is not a failure.

---

## 4. Future Runbooks

### 4.1 Retrieval miss

1. Confirm the document/chunk exists.
2. Check ACL filters (is the document visible to this user?).
3. Compare query embedding and chunk embedding model/version.
4. Inspect top-k scores and ranks.
5. Try rewrite/hybrid/rerank as diagnostic, not as a blind fix.
6. Add the case to the gold set.

### 4.2 Wrong or unsupported citation

1. Extract the claim and citation.
2. Verify the chunk text supports the claim.
3. Check chunk boundaries and page mapping.
4. Check whether the model cited a neighboring chunk.
5. Add a citation-support test; consider compression/rerank changes.

### 4.3 Hallucination

1. Classify: retrieval miss, ignored evidence, overgeneralization, tool-state invention, stale knowledge.
2. Check deterministic guards (ticket/account claims).
3. Check judge rationale and score.
4. Add an eval case and, if possible, a deterministic blocker.
5. Do not “fix” with a stronger prompt alone.

### 4.4 Agent loop / runaway cost

1. Inspect step count, repeated tool calls, and stop conditions.
2. Check planner/executor disagreement.
3. Enforce tool/retrieval/time/token budgets.
4. Add a loop regression case.
5. Consider a deterministic route for the failing scenario.

### 4.5 Approval stuck or lost

1. Check approval status and expiry.
2. Check checkpoint/thread ID.
3. Check whether the process restarted.
4. Check UI resume call and authorization.
5. Add restart/resume test; bind approval to exact action hash.

### 4.6 ACL leak

Treat as a security incident:

1. Stop the affected path.
2. Identify the filter bypass.
3. Check caches, traces, citations, and logs.
4. Add a regression test with an unauthorized user.
5. Review all retrieval entry points.

### 4.7 Prompt injection

1. Preserve the malicious input/document (redacted).
2. Identify whether it came from user, retrieval, or tool output.
3. Check tool calls and data access.
4. Add to the red-team suite.
5. Fix with isolation, allowlists, and approvals—not just a warning prompt.

### 4.8 Latency spike

1. Break down trace spans: queue, retrieval, rerank, LLM, tools, DB.
2. Check provider status/rate limits.
3. Check prompt/token growth.
4. Check cache hit rate.
5. Compare p50 vs p95; do not optimize the average only.

### 4.9 Cost spike

1. Attribute by model, task, user/tenant, and retry.
2. Check loop counts and prompt growth.
3. Check cache misses and duplicate evals.
4. Set budgets/alerts; cap retries.
5. Never reduce quality gates silently to save cost.

### 4.10 Migration failure

1. Stop writes.
2. Restore from snapshot.
3. Check schema version and migration order.
4. Verify rollback path.
5. Add a migration test with representative data.

---

## 5. Failure Taxonomy

| Category | Examples | Primary evidence |
| --- | --- | --- |
| Retrieval | missing doc, bad chunk, stale index | recall, chunk IDs |
| Grounding | unsupported claim, wrong citation | claim-evidence check |
| Planning | wrong plan, missing step, loop | graph trace |
| Tool | wrong tool, bad args, timeout, duplicate | tool call log |
| Policy | consent bypass, unauthorized action | audit/policy test |
| Memory | lost state, stale context, cross-user leak | checkpoint/DB |
| Performance | slow retrieval, provider latency, queue | span timing |
| Security | injection, ACL leak, secret exposure | red-team/audit |
| UX | stuck spinner, unclear error, no retry | browser/network |
| Data | schema drift, corrupt index, migration error | manifests/logs |

---

## 6. Incident Template

```text
Incident ID:
Date/time:
Severity:
User impact:
Detection:
Affected turns/tenants:
Timeline:
Root cause:
Contributing factors:
Fix:
Rollback:
Regression test:
Follow-up owner/date:
```

## 7. Postmortem Template

```text
What happened?
Why did it happen?
Why was it not caught?
What worked?
What will change?
Which checklist/experiment/doc is updated?
```

---

## 8. Debugging Rules

- Reproduce before fixing.
- Fix the cause, not the symptom.
- Add a regression test for every fixed bug.
- Prefer deterministic guards for high-risk behavior.
- Never log secrets or full PII.
- Keep raw traces out of Git.
- Record the fix in this file and in `PROGRESS.md`.
