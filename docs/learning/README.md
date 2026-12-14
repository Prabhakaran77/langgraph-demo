# NEXUS Learning Guide

This directory is the **teaching layer** for the NEXUS repository. It explains
the engineering concepts from first principles, then traces each concept into
the real implementation. The existing [`docs/`](../) files remain the
reference layer: API contracts, milestone evidence, operational runbooks, and
component inventories. This guide links to them instead of copying them.

All material was reviewed against the code on branch `latest` on
2026-12-14. The application was not modified to produce this guide.

## Status labels used everywhere

| Label | Meaning |
| --- | --- |
| **Implemented and verified (offline)** | Source exists and deterministic tests exercise the behaviour without live providers. |
| **Implemented, live call not verified** | Source and tests exist, but the external provider/cloud path has not been re-run with current credentials. |
| **Partially implemented** | A working slice exists; a named gap remains (for example, a UI feature or a deployment step). |
| **Configuration-only** | Settings/interfaces exist but the runtime capability has not been provisioned or benchmarked. |
| **Planned / deferred** | Not implemented. The guide says so explicitly. |

Offline evidence proves contracts, safety rules, and integration wiring. It does
**not** prove live model quality, production latency, or cloud availability.

## Reading order

### Beginner — understand the product and the request path

1. [Architecture, Backend, and Request Lifecycle](01-architecture-and-backend.md)
2. [Frontend, API, and SSE](05-frontend-api.md) — read the chat lifecycle first
3. [RAG and Retrieval](03-rag-and-retrieval.md) — read the pipeline overview

### Intermediate — understand the agent and the knowledge layer

4. [LLM Engineering and Agents](02-llm-and-agents.md)
5. [RAG and Retrieval](03-rag-and-retrieval.md) — full chapter
6. [Frontend, API, and SSE](05-frontend-api.md) — full chapter

### Advanced — understand safety, state, and evidence

7. [Security and Persistence](04-security-persistence.md)
8. [Evaluation, Observability, and DevOps](06-evaluation-observability-devops.md)

### Expert — reason about production trade-offs

Read all six chapters, then the reference deep dives:

- [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md) and
  [`docs/EXECUTION_FLOW.md`](../EXECUTION_FLOW.md)
- [`docs/M4_RAG_DESIGN.md`](../M4_RAG_DESIGN.md) and
  [`docs/API_CONTRACT.md`](../API_CONTRACT.md)
- [`docs/SECURITY_GOVERNANCE.md`](../SECURITY_GOVERNANCE.md) and
  [`docs/DEPLOYMENT.md`](../DEPLOYMENT.md)
- [`docs/TESTING_AND_REGRESSION.md`](../TESTING_AND_REGRESSION.md) and
  [`docs/M13_INTEGRATION_BENCHMARK.md`](../M13_INTEGRATION_BENCHMARK.md)

## Concept dependencies

```mermaid
flowchart TD
    A["HTTP, JSON, Python basics"] --> B["FastAPI request lifecycle"]
    B --> C["SSE and chat UI state"]
    A --> D["Tokens, prompts, structured output"]
    D --> E["Planner / executor / judge graph"]
    E --> F["Tool calling and business rules"]
    F --> G["HITL approval and durable resume"]
    D --> H["Embeddings and vector search"]
    H --> I["RAG, citations, and ACLs"]
    E --> I
    I --> J["Evaluation metrics and release gates"]
    G --> K["SQLite / PostgreSQL persistence"]
    C --> L["Public payload contract"]
    K --> L
    J --> M["Observability and CI/CD"]
    L --> M
```

## Chapter map

| Chapter | Concepts | Primary code |
| --- | --- | --- |
| [01 Architecture and backend](01-architecture-and-backend.md) | System architecture, modular monolith, request lifecycle, FastAPI, dependency injection, concurrency, errors, health/readiness | `web_app.py`, `support_agent/web.py`, `support_agent/graph.py` |
| [02 LLM engineering and agents](02-llm-and-agents.md) | LLM basics, prompts, structured output, providers, routing, budgets, LangGraph, state, tools, HITL, checkpoints, multi-agent | `support_agent/prompts.py`, `support_agent/graph.py`, `support_agent/platform/` |
| [03 RAG and retrieval](03-rag-and-retrieval.md) | Ingestion, parsing, chunking, embeddings, FAISS, pgvector, BM25, reranking, iterative RAG, GraphRAG/CAG, citations, ACLs | `support_agent/rag/` |
| [04 Security and persistence](04-security-persistence.md) | OIDC, local fallback, tenant ACLs, prompt injection, guardrails, payload projection, approval/idempotency, audit, SQLite/PostgreSQL schemas | `support_agent/platform/`, `support_agent/rag/access.py`, `support_agent/public_payloads.py` |
| [05 Frontend, API, and SSE](05-frontend-api.md) | Vanilla UI, React preview, SSE lifecycle, timeline, citations, approvals, history, contract, endpoints | `web/`, `frontend/src/`, `support_agent/web.py`, `support_agent/public_payloads.py` |
| [06 Evaluation, observability, and DevOps](06-evaluation-observability-devops.md) | Datasets, Recall@K/MRR/nDCG, hallucination checks, latency, LangSmith, metrics, Docker, CI, Cloud Run runbook, providers | `support_agent/platform/evaluation.py`, `experiments/`, `.github/workflows/ci.yml`, `Dockerfile`, `compose.yaml` |

## Existing reference documents

- [Project overview](../PROJECT_OVERVIEW.md)
- [Codebase structure](../CODEBASE_STRUCTURE.md)
- [Architecture](../ARCHITECTURE.md)
- [Execution flow](../EXECUTION_FLOW.md)
- [Business logic](../BUSINESS_LOGIC.md)
- [State and data flow](../STATE_AND_DATA_FLOW.md)
- [API and SSE contract](../API_CONTRACT.md)
- [Prompts and evaluation](../PROMPTS_AND_EVALUATION.md)
- [Security, privacy, and governance](../SECURITY_GOVERNANCE.md)
- [Platform modules](../PLATFORM_MODULES.md)
- [Evaluation and performance](../EVALUATION_AND_PERFORMANCE.md)
- [Testing and regression](../TESTING_AND_REGRESSION.md)
- [Setup and operations](../SETUP_AND_OPERATIONS.md)
- [Deployment](../DEPLOYMENT.md)
- [M13 integration benchmark](../M13_INTEGRATION_BENCHMARK.md)

## A note on evidence boundaries

The repository contains two different kinds of evidence:

1. **Offline deterministic tests** use scripted LLMs, fake embeddings, temporary
   SQLite databases, and in-memory retrievers. These verify control flow,
   authorization, contracts, and safety behaviour.
2. **Live-provider evidence** requires real Gemini credentials and network
   calls. Some historical live checks were recorded before the exposed keys were
   rotated. Treat those as **not current evidence** until re-run.

The guide labels every claim accordingly. It never presents offline benchmark
numbers as production quality evidence, and it never presents the loopback
development identity as enterprise authentication.
