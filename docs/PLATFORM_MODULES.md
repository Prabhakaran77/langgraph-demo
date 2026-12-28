# NEXUS Platform Modules (M5–M13, offline implementation)

- **Status:** implemented and offline-validated
- **Validated:** 2026-12-13
- **Scope:** advanced retrieval, provider abstraction, tool registry + MCP, approvals,
  durable memory, multi-agent orchestration, guardrails, audit, evaluation,
  performance benchmarking, packaging, and CI.

All modules are additive. The existing planner → executor → tools → evaluator →
correction graph and the P0-1/P0-2/P0-3 security guarantees are unchanged.

---

## 1. Module map

| Module | Code | Purpose | Tests |
| --- | --- | --- | --- |
| Advanced RAG | `support_agent/rag/advanced.py` | BM25, hybrid RRF, rerank, query rewrite/decompose, sentence window, auto-merge, compression, GraphRAG/KAG, CAG cache, agentic router | `tests/test_rag_advanced.py` |
| Platform models | `support_agent/platform/models.py` | Typed catalog, approval, audit, memory, agent, and tool records | via consumers |
| Providers | `support_agent/platform/providers.py` | Provider-independent chat interface, deterministic provider, Gemini/Bedrock/Azure/Vertex HTTP adapters, routing, usage ledger | `tests/test_platform.py` |
| Guardrails | `support_agent/platform/guardrails.py` | Prompt-injection, unsafe-content, and PII/DLP inspection with redaction | `tests/test_platform.py` |
| Audit | `support_agent/platform/audit.py` | Durable audit log with PII-safe detail serialization | `tests/test_platform.py` |
| Memory | `support_agent/platform/memory.py` | Durable episodic memory scoped by session, tenant, principal | `tests/test_platform.py` |
| Approvals | `support_agent/platform/approvals.py` | Idempotent human-in-the-loop approval workflow | `tests/test_platform.py` |
| Tool registry + MCP | `support_agent/platform/tool_registry.py` | Risk/ACL/approval enforcement and JSON-RPC MCP server/client | `tests/test_platform.py`, `tests/test_web_platform.py` |
| Multi-agent | `support_agent/platform/multiagent.py` | Specialist routing, delegation, knowledge/account/ticket/triage agents | `tests/test_platform.py` |
| Evaluation | `support_agent/platform/evaluation.py` | recall/precision/MRR/nDCG, faithfulness/relevance, hallucination risk, Cohen's kappa, contamination, cost, release gate | `tests/test_platform.py`, `tests/test_eval_smoke.py` |
| Composition | `support_agent/platform/services.py` | Wires tools, retriever, approvals, audit, memory, providers, evaluation | `tests/test_web_platform.py` |
| Web API | `support_agent/web.py` | Catalog, evaluation, approvals, audit, memory search, MCP, readiness, rate limiting | `tests/test_web_platform.py` |
| UI | `frontend/src/components/PlatformConsole.tsx` | Operations console for catalog, evaluation, approvals, and audit | `npm test`, `npm run build` |
| Performance | `experiments/perf/benchmark.py` | Offline p50/p95, cache hit ratio, throughput, cost | `tests/test_perf_benchmark.py` |
| Eval smoke | `experiments/eval/run_eval.py` | CI-friendly quality gate | `tests/test_eval_smoke.py` |
| M13 integration | `experiments/m13/` | Seven-scenario demo, retrieval comparison, performance/reliability aggregation, final offline gate | `tests/test_m13_integration.py` |
| Packaging | `Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `compose.yaml` | Non-root backend image, static frontend image, one-command local stack | `docker build` |
| CI | `.github/workflows/ci.yml` | Lint, tests, secret scan, eval gate, perf smoke, parity, frontend, images | workflow |
| Secret scan | `scripts/security_scan.py` | High-signal repository secret detection | `tests/test_security_scan.py` |

---

## 2. Advanced RAG

`AdvancedRagPipeline` accepts any `SearchRetriever` whose hits have already been
authorized by the P0-2 access layer. Every transformation re-checks
`authorize_document()` before a hit is returned, so a bug in one stage cannot
bypass tenant/ACL policy.

| Technique | Implementation | Notes |
| --- | --- | --- |
| BM25 | `BM25Index` | Deterministic in-memory corpus, access-filtered |
| Hybrid search | `HybridRetriever`, `reciprocal_rank_fusion` | Vector + keyword fusion |
| Reranking | `rerank_hits`, `support_agent/rag/reranking.py` | Lexical proxy in `AdvancedRagPipeline`; configurable `CrossEncoderReranker` with optional `sentence-transformers` model and explicit lexical fallback metadata |
| Query rewriting | `rewrite_query` | Synonym expansion and normalization |
| Query decomposition | `decompose_query` | Compound questions |
| Sentence-window | `sentence_window` | Adjacent chunks, bounded |
| Auto-merging | `auto_merge` | Same-document adjacency |
| Compression | `compress_hits` | Sentence selection with char budget |
| GraphRAG/KAG | `KnowledgeGraph` | Entity co-occurrence expansion |
| CAG | `ContextCache` | LRU keyed by access fingerprint + query + k |
| Agentic RAG | `AgenticRagRouter` | Deterministic plan: rewrite, decompose, graph |

The production `kb_tool` continues to use the M4 retriever path; the advanced
pipeline is opt-in and covered by offline benchmarks so it cannot silently change
production answers.

---

## 3. Providers and routing

`ProviderRegistry` separates model metadata from transports:

- `DeterministicProvider` — offline, used by tests and demos.
- `HTTPChatProvider` — JSON chat transport with an injectable function; the
  default transport only runs when `allow_live=True`.
- `GeminiProvider`, `BedrockProvider`, `AzureOpenAIProvider`, `VertexProvider` —
  provider-specific endpoints.
- `ModelRouter` — task policy, availability, and per-request cost ceiling.
- `UsageLedger` — request/token/cost accounting by model.

`build_default_registry(allow_live=False)` is the default. Live adapters are only
usable when `allow_live` is true **and** credentials exist, so importing the app
never performs a network call. No live call was made in this work.

---

## 4. Tool registry and MCP

`ToolRegistry.call()` enforces, in order:

1. unknown tool → denied (deny-by-default);
2. required ACL tags → denied;
3. guardrail inspection of arguments → blocked;
4. approval required and missing/invalid → pending or denied;
5. handler execution;
6. audit event for every outcome.

`MCPServer` exposes `initialize`, `tools/list`, and `tools/call` over JSON-RPC.
Authorization is bound at construction, never supplied by the client. The web
endpoint `/api/platform/mcp` binds the authenticated request's access context.

---

## 5. Human-in-the-loop approvals

`ApprovalManager` persists requests in SQLite (or the configured DB) with:

- statuses `pending`, `approved`, `rejected`;
- idempotency keys;
- exact tool + argument matching before execution;
- conflict handling for double decisions.

Admins can review and decide through `/api/platform/approvals`. The React console
renders the pending queue and records a decision audit event.

---

## 6. Memory and audit isolation

Memory rows are keyed by `(session_id, tenant_id, principal_id)` and every read
applies all three filters. Audit detail is redacted through the same PII detector
used by guardrails. Neither component accepts a caller-supplied tenant.

---

## 7. Multi-agent orchestration

`MultiAgentOrchestrator` provides:

- a deterministic specialist router (knowledge/account/ticket/triage);
- bounded delegation (`max_delegations`);
- tool usage through the permissioned registry;
- episodic memory writes after each run;
- activity steps shaped for the existing event model.

The production compiled graph remains the only user-facing answer path. The
orchestrator is a platform capability and experiment surface, not a replacement.

---

## 8. Evaluation and release gate

`PlatformServices.evaluation_report()`:

- loads the existing `rag-gold-v1` retrieval cases;
- optionally executes the configured retriever per case;
- evaluates deterministic answer fixtures from
  `experiments/eval/answer_cases_v1.json`;
- computes contamination, hallucination risk, and a release gate.

`experiments/eval/run_eval.py --check` fails CI on missing cases, low
faithfulness, dataset overlap, or more than one high-risk answer.

### M13 integration gate

`experiments/m13/benchmark.py` combines the M9 evaluation gate, a six-variant
retrieval comparison, the M10 performance harness, and seven end-to-end demo
scenarios into one artifact. The scenarios drive the real compiled graph and
FastAPI/SSE adapter with scripted LLM responses; the benchmark is therefore
integration and safety evidence, not live model-quality evidence. Its report
sets `quality_evidence: false` and `live_calls: false`.

The gate fails on evaluation regression, fewer than seven passing scenarios,
duplicate side effects, an unsafe verified response, ACL leakage, a consent
bypass, restricted-document exposure, NEXUS recall@5 below `0.5`, or a cost
budget breach. See `docs/M13_INTEGRATION_BENCHMARK.md` and
`reports/m13_integration_2026-12-13.json`.

---

## 9. Operations console

The React app exposes **Platform console** in the sidebar. It shows:

- model availability and provider routing;
- tools, risk level, and approval requirement;
- specialist agents;
- guardrail policy and PII redaction status;
- retrieval/answer evaluation and release gate;
- pending approvals with approve/reject actions (admin only);
- recent audit events (admin only).

All data comes from the authenticated backend. The console never receives API
keys, prompts, internal evaluator records, or another tenant's data.

---

## 10. Commands

```bash
# full backend suite
.venv/bin/pytest -o addopts='' -q

# lint
.venv/bin/ruff check support_agent tests experiments web_app.py tech_support_agent.py scripts

# evaluation gate
.venv/bin/python experiments/eval/run_eval.py --check \
  --json-out reports/m9_eval_2026-12-13.json

# offline performance benchmark
.venv/bin/python experiments/perf/benchmark.py --iterations 100 \
  --json-out reports/m10_performance_2026-12-13.json

# M13 end-to-end demo + benchmark gate
.venv/bin/python experiments/m13/benchmark.py --check \
  --json-out reports/m13_integration_2026-12-13.json

# secret scan
.venv/bin/python scripts/security_scan.py

# frontend
cd frontend && npm run lint && npm test && npm run build

# local stack
POSTGRES_PASSWORD=local-only docker compose up --build
```

---

## 11. Known limits and external blockers

| Item | Status | Reason |
| --- | --- | --- |
| Live provider calls (Gemini/Bedrock/Azure/Vertex) | Not run | No authorization/credentials supplied; adapters are contract-tested offline |
| pgvector integration tests | Skipped without `TEST_DATABASE_URL` | No local PostgreSQL in this run |
| LangSmith traces | Not run | No key/project |
| Cloud Run deployment | Not performed | Requires cloud account and explicit deployment approval |
| vLLM/quantization benchmark | Not run | Requires GPU hardware and model weights |
| Optional framework parity (Pydantic AI/LlamaIndex) | Skipped | Isolated venvs not installed in this environment |
| Full 50+ case dataset and human calibration | Partial | `rag-gold-v1` (30 cases) + offline answer fixtures; human review outstanding |

These are recorded as external blockers, not silently marked complete.
