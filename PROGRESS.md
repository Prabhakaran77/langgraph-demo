# NEXUS Progress Dashboard

- **Last updated:** 2026-12-11
- **Current phase:** Phase 0 — audit, roadmap, checklist, repository hygiene
- **Implementation status:** **not started**
- **Current milestone:** none; awaiting G0 approval
- **Branch:** `latest`
- **Baseline tests:** `66 passed, 2 skipped`
- **Repository cleanup commit:** `adfe2478` (pushed to `origin/latest`)

---

## 1. Status Summary

| Area | Status | Evidence |
| --- | --- | --- |
| Repository audit | Complete | `REPOSITORY_AUDIT.md` |
| Roadmap | Complete (review draft) | `LEARNING_ROADMAP.md` |
| Requirements checklist | Complete (review draft) | `REQUIREMENTS_CHECKLIST.md` |
| Concept book | Baseline complete | `CONCEPTS.md` |
| Target architecture | Draft complete | `ARCHITECTURE.md` |
| Hands-on guide | Draft complete | `HANDS_ON.md` |
| Experiment register | Draft complete | `EXPERIMENTS.md` |
| Debugging runbooks | Draft complete | `DEBUGGING.md` |
| Interview bank | Draft complete | `INTERVIEW_QUESTIONS.md` |
| Git hygiene | Partially complete | Secrets/venv/caches/db untracked and ignored |
| Secret rotation | **Blocked on user** | Keys were previously tracked |
| Live Gemini verification | Not run | No live API call in this audit |
| LangSmith verification | Not run | No live key/project |
| Implementation | **Not started** | Awaiting approval |

---

## 2. Baseline Evidence

```text
Python: 3.12.15
Command: .venv/bin/pytest -o addopts='' -q
Result: 66 passed, 2 skipped in 1.26s
```

The two skipped tests are opt-in live integration tests. No live model calls were made during the audit.

### Repository state after cleanup

- tracked files: 58 (plus the remaining docs in the next commit);
- tracked `.env`, `.venv/`, `__pycache__/`, or `*.db`: 0;
- `.gitignore` and `.env.example` added;
- existing UI/API/test work committed deliberately;
- no source behavior intentionally changed in the cleanup commit.

---

## 3. Milestone Status

| Milestone | Status | Gate | Notes |
| --- | --- | --- | --- |
| M0 Baseline + hygiene | In progress | G0 | Secret rotation and live baseline remain |
| M1 Fundamentals | Not started | G1 | — |
| M2 Framework comparison | Not started | G2 | — |
| M3 Harden agent + React shell | Not started | G3 | — |
| M4 RAG fundamentals + pgvector | Not started | G4 | — |
| M5 Advanced RAG | Not started | G5 | — |
| M6 Agentic RAG | Not started | G6 | — |
| M7 MCP + HITL + durable memory | Not started | G7 | — |
| M8 Multi-agent | Not started | G8 | — |
| M9 Evaluation + LangSmith | Not started | G9 | — |
| M10 Performance | Not started | G10 | — |
| M11 Backend + cloud | Not started | G11 | — |
| M12 Security + readiness | Not started | G12 | — |
| M13 Integration + benchmark | Not started | GF | — |
| UI track U1–U3 | Not started | — | Parallel to M3–M13 |

---

## 4. Completed Work

### Phase 0 documentation

- [x] Inspected repository structure, graph, state, tools, DB, web adapter, tests, UI, and config.
- [x] Ran deterministic tests and recorded the baseline.
- [x] Verified all user-listed resources and additional links (2026-12-11).
- [x] Created the audit and gap analysis.
- [x] Created the topic-wise roadmap with dependencies and gates.
- [x] Created the exhaustive requirements checklist.
- [x] Created the concept book baseline.
- [x] Created the target architecture and ADRs.
- [x] Created hands-on labs, experiment register, debugging runbooks, interview bank, and this dashboard.

### Repository hygiene

- [x] Added `.gitignore`.
- [x] Added `.env.example` with placeholders.
- [x] Untracked `.env`, `.venv/`, `.idea/`, caches, bytecode, and `support_demo.db`.
- [x] Preserved local files (untracked, not deleted).
- [x] Committed the existing web API/UI/tests deliberately.
- [x] Pushed cleanup to `origin/latest` (`adfe2478`).

---

## 5. Pending Actions

### Blockers

1. **Rotate the Gemini and OpenAI-compatible keys.** They were committed in Git history. Untracking the file does not remove history.
2. **Decide on history purge.** At minimum, rotate keys; optionally rewrite history with a tool such as `git filter-repo` after coordination.
3. **Approve the roadmap/checklist** before any feature work.

### Immediate M0 work after approval

- [ ] Rotate keys and update local `.env`.
- [ ] Run live Gemini/FAISS smoke test.
- [ ] Run a fresh-clone setup test.
- [ ] Capture baseline latency/tokens/cost.
- [ ] Run the three existing regression cases and store scores.
- [ ] Snapshot the current API/SSE event contract.
- [ ] Reconcile documentation drift.
- [ ] Sign G0.

### Remaining documentation polish

- [ ] Add real experiment results after runs.
- [ ] Link new docs from the project entry point or a docs index.
- [ ] Update concept cards with findings after each milestone.
- [ ] Add screenshots/traces after UI and LangSmith work.

---

## 6. Decision Log

| ID | Decision | Status | Rationale |
| --- | --- | --- | --- |
| D-001 | Preserve the existing agent and API | Proposed | Working behavior + tests; avoid rewrite risk |
| D-002 | Build React/TS client against existing SSE API | Proposed | Incremental parity, fallback UI |
| D-003 | Modular monolith first | Proposed | Small team/domain; avoid premature services |
| D-004 | Postgres + pgvector at M4 | Proposed | Relational metadata + vectors + ACLs |
| D-005 | Durable checkpointer at M7 | Proposed | Restart-safe state and approvals |
| D-006 | Redis only when measured | Proposed | Avoid complexity without evidence |
| D-007 | Neo4j only for GraphRAG/KAG experiment | Proposed | Optional capability |
| D-008 | Minimal evaluation in M0/M4, full eval in M9 | Proposed | Cannot compare RAG changes without metrics |
| D-009 | Security as a cross-cutting track | Proposed | Secrets/tools/ACL cannot wait until the end |
| D-010 | No next milestone without confirmation | Active | User requirement |

---

## 7. Risk Register

| Risk | Severity | Status | Mitigation |
| --- | --- | --- | --- |
| Keys exposed in Git history | Critical | Open | Rotate; assess history purge |
| Untracked user work overwritten | High | Mitigated | Committed deliberately |
| Evaluation too small | High | Open | Expand in M4/M9 |
| State lost on restart | High | Open | M7 checkpointer |
| Hallucinated citations | High | Open | Citation contract + eval |
| Scope explosion | Medium | Open | One milestone + gates |
| Provider lock-in | Medium | Open | Interfaces + adapters |
| Cost/latency surprises | Medium | Open | Baseline + budgets |
| Documentation drift | Medium | Open | M0 reconciliation |
| Framework churn | Medium | Open | M2 evidence + ADR |

---

## 8. Open Questions

1. Which auth/SSO provider should the demo use?
2. Is multi-tenancy required, or role-based access only?
3. Which cloud region/data-residency constraints apply?
4. Are Neo4j and Redis expected in the demo environment?
5. What are the target p95 latency and cost per task?
6. Which additional document sources are in scope?
7. Which actions require human approval?
8. What retention period applies to conversations/traces?
9. Should the legacy UI remain at `/legacy` after React parity?
10. Is Git history rewriting approved?

---

## 9. Document Health

| Document | Status | Next update |
| --- | --- | --- |
| `REPOSITORY_AUDIT.md` | Complete | After M0 live baseline |
| `LEARNING_ROADMAP.md` | Review draft | After G0 approval |
| `REQUIREMENTS_CHECKLIST.md` | Review draft | Every milestone |
| `CONCEPTS.md` | Baseline | After each experiment |
| `ARCHITECTURE.md` | Draft | After M2/M4/M7/M11 decisions |
| `HANDS_ON.md` | Draft | After each lab |
| `EXPERIMENTS.md` | Planned | E-00 in M0 |
| `DEBUGGING.md` | Baseline | After every fixed bug |
| `INTERVIEW_QUESTIONS.md` | Baseline | After each milestone |
| `PROGRESS.md` | Living | Every session |

---

## 10. Session Log

### 2026-12-11 — Phase 0

- Inspected the repository and verified the baseline (`66 passed, 2 skipped`).
- Found tracked secrets, `.venv`, caches, and demo DB.
- Created the audit, roadmap, checklist, concept book, architecture, labs, experiments, debugging, interview, and progress docs.
- Added `.gitignore` and `.env.example`.
- Untracked generated/secrets files and pushed cleanup (`adfe2478`).
- **Did not start implementation.**

### Next session

- Review G0.
- Rotate keys.
- Run live baseline and E-00.
- Approve or adjust M1.

---

## 11. Approval

| Item | Status |
| --- | --- |
| Roadmap approved | Pending |
| Checklist approved | Pending |
| Milestone order approved | Pending |
| M0 scope approved | Pending |
| Permission to implement | **Not granted** |

**Stop point:** this dashboard remains at G0 until the user explicitly approves the roadmap and next milestone.
