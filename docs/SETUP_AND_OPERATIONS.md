# Setup and Operations

This guide starts from a fresh clone and uses commands that match the repository. It contains no real credentials.

## 1. Prerequisites

- Git.
- Python **3.10 or newer** (`requires-python = ">=3.10"`). The project was validated on Python **3.12.16**.
- A Google Gemini API key with access to:
  - a chat model (default `gemini-3.1-flash-lite`),
  - the embedding model `gemini-embedding-2`.
- Network access to `generativelanguage.googleapis.com`.
- A shell with `python`/`python3`, `pip`, and `venv`.

No Node.js, database server, or vector database server is required.

## 2. Clone and enter the repository

```bash
git clone https://github.com/Prabhakaran77/langgraph-demo.git
cd langgraph-demo
git checkout enhancements
```

## 3. Create and activate a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate        # macOS/Linux
# .venv\Scripts\activate         # Windows PowerShell
```

Confirm the interpreter:

```bash
python --version
```

`.venv/` is ignored by Git.

## 4. Install dependencies

Runtime only:

```bash
pip install -r requirements.txt
```

Runtime plus test/lint tooling:

```bash
pip install -r requirements-dev.txt
```

`requirements-dev.txt` includes `-r requirements.txt`, `pytest>=8.0`, and `ruff>=0.6`.

Pinned runtime versions:

```text
langgraph==1.2.9
langchain==1.3.14
langchain-openai==1.4.1
langchain-community==0.4.2
langchain-text-splitters==1.1.2
pypdf==5.9.0
faiss-cpu==1.14.3
python-dotenv==1.2.2
langchain-google-genai==4.4.2
langsmith==0.14.11
```

## 5. Configure `.env`

```bash
cp .env.example .env
```

Edit `.env` and set at least:

```dotenv
GEMINI_API_KEY=your-gemini-api-key
```

Do **not** commit `.env`. It is ignored by `.gitignore`.

### Environment variables

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Yes for real use | — | Chat and embedding authentication. |
| `GEMINI_MODEL` | No | `gemini-3.1-flash-lite` | Chat model for planner/executor/judge. |
| `GEMINI_THINKING_LEVEL` | No | `minimal` | Passed as `thinking_level`; set empty to omit. |
| `SUPPORT_DB_PATH` | No | `<repo>/support_demo.db` | SQLite path for operational and analytics tables. |
| `LOG_LEVEL` | No | `INFO` | Python logging level (`DEBUG`, `INFO`, `WARNING`, ...). |
| `LANGCHAIN_TRACING_V2` | No | disabled | Enable LangSmith tracing (`true`/`1`/`yes`/`on`). |
| `LANGCHAIN_API_KEY` | Only for tracing | — | LangSmith API key. |
| `LANGCHAIN_PROJECT` | No | `vpn-support-agent` | LangSmith project name. |
| `RUN_LIVE_TESTS` | Only for live tests | — | Set `1` to run opt-in live tests. |
| `DATABASE_URL` | Only for pgvector | — | PostgreSQL DSN for the opt-in M4 backend. |
| `TEST_DATABASE_URL` | Only for pgvector tests | — | Test DSN; enables `tests/test_rag_pgvector.py`. |
| `RETRIEVAL_BACKEND` | No | `faiss` | `faiss` (default) or `pgvector` (opt-in). |
| `RETRIEVAL_FALLBACK_ENABLED` | No | `false` | When explicitly enabled, use FAISS only for a transient pgvector failure; reported as `faiss-fallback`. Never used for authorization, configuration, schema, validation, or programming failures. |
| `RETRIEVAL_K` | No | `4` | Final authorized result count (clamped to 1–20). |
| `RETRIEVAL_RERANK_ENABLED` | No | `false` | Enable candidate reranking after retrieval (`RERANK_ENABLED` is also accepted). Disabled keeps the existing retriever wiring and call counts unchanged. |
| `RETRIEVAL_TOP_K` | No | `20` | Broader candidate count fetched before reranking (1–20). |
| `RERANK_TOP_N` | No | `4` | Maximum reranked hits returned (1–20 and not more than `RETRIEVAL_TOP_K`). |
| `RERANK_STRATEGY` | No | `lexical` | `lexical`, `cross_encoder`, or `llm`. `cross_encoder` uses an injected scorer or loads the optional `sentence-transformers` CrossEncoder model; `llm` uses an injected LLM. In the NEXUS Studio Reranking Demo, strategy availability is validated before execution and unavailable strategies return clear setup instructions instead of silently substituting Lexical. At runtime, provider/scorer failures still use the deterministic lexical fallback and are labeled in `result.rerank`/tool evidence (`fallback_used`, `fallback_reason`, `fallback_reranker`, `proxy`). |
| `RERANK_CROSS_ENCODER_MODEL` | No | `cross-encoder/ms-marco-MiniLM-L-6-v2` | Model name used by the optional neural cross-encoder backend when `RERANK_STRATEGY=cross_encoder` and no scorer is injected. |
| `RETRIEVAL_TENANT_ID` | CLI; local web fallback optional | — | Explicit authenticated tenant for the local bootstrap. |
| `RETRIEVAL_PRINCIPAL_ID` | CLI; local web fallback optional | — | Explicit authenticated principal for the local bootstrap. |
| `RETRIEVAL_ACL_TAGS` | CLI; local web fallback optional | — | Comma-separated ACL tags for the local bootstrap; at least one is required. |
| `NEXUS_LOCAL_DEV` | No | blank = loopback auto | Allow the trusted local web identity when OIDC and `RETRIEVAL_*` are absent. Automatic use is restricted to loopback clients with a loopback `Host` and no forwarded headers; `1` is an explicit local opt-in for Compose/non-loopback binds. Never enable in production. |
| `NEXUS_LOCAL_TENANT_ID` | No | `demo` | Tenant for the local web fallback identity. |
| `NEXUS_LOCAL_PRINCIPAL_ID` | No | `local-developer` | Principal for the local web fallback identity. |
| `NEXUS_LOCAL_ACL_TAGS` | No | `employee,admin` | ACL tags for the local web fallback identity; the admin tag exists only for local approval demos. |
| `NEXUS_HITL_ENABLED` | No | `1` | Pause configured sensitive tools for admin approval; requires durable execution. |
| `NEXUS_HITL_TOOLS` | No | `provision_vpn_user,update_ticket` | Comma-separated tool names that require approval; add `create_support_ticket` to gate ticket creation. |
| `NEXUS_RAG_CACHE` | No | `0` | Enable the bounded access-scoped retrieval result cache on the non-iterative KB path. |
| `NEXUS_RAG_CACHE_ENTRIES` | No | `128` | Maximum cache entries (bounded 1–4096). |
| `RAG_SCHEMA` | No | `nexus` | PostgreSQL schema for M4 tables. |
| `RAG_CHUNK_STRATEGY` | No | `recursive` | `fixed`, `recursive`, `heading`, `sentence`, `structure`, `sliding_window`, `parent_child`, `semantic`, or `semantic_embedding`. Semantic strategies use the configured embedding provider; without an explicitly configured provider, legacy calls fall back to the labeled offline probe (`semantic_fallback_used=true` in chunk metadata). |
| `RAG_MAX_DOCUMENT_CHARS` | No | `2000000` | Maximum total text characters accepted by `chunk_document` (also configurable per call with `max_document_chars`). Oversized documents raise `ChunkingError` with the measured size. |
| `RAG_MAX_DOCUMENT_PAGES` | No | `2000` | Maximum blocks/pages accepted by `chunk_document` (`max_document_pages`). |
| `RAG_MAX_DOCUMENT_CHUNKS` | No | `10000` | Maximum chunks produced for one document (`max_document_chunks` / `max_chunks`). |
| `EMBEDDING_PROVIDER` | No | `gemini` | `ollama` (local real embeddings), `gemini`, or `fake` for offline pipeline tests. Also supplies the embedding provider for semantic chunking when explicitly set. |
| `EMBEDDING_MODEL` | No | provider default | Model name; for Ollama defaults to `OLLAMA_EMBEDDING_MODEL` or `nomic-embed-text`. |
| `EMBEDDING_DIM` | No | `1536` (`768` for Ollama) | pgvector candidate dimension (HNSW limit is 2,000); must match the model's real output dimension. |
| `OLLAMA_BASE_URL` | No | `http://127.0.0.1:11434` | Local Ollama HTTP endpoint (`OLLAMA_HOST` is also accepted). |
| `OLLAMA_EMBEDDING_MODEL` | No | `nomic-embed-text` | Default Ollama embedding model for RAG Studio discovery and the legacy comparator. |
| `OLLAMA_TIMEOUT` | No | `30` | Ollama request timeout in seconds. |

The safe template (`.env.example`) contains placeholders only.

### Reranking strategy requirements

The NEXUS Studio Reranking Demo exposes three strategies and validates their
availability before execution (`GET /api/playground/labs/rag-engineering/rerank-strategies`).

1. **Lexical Reranking** (`lexical`)
   - Implementation: `LexicalCrossEncoderReranker` (`lexical-overlap-v1`).
   - Requirements: none — no external model or API key required.
   - It always runs locally and is the lightweight default.

2. **Cross-Encoder Reranking** (`cross_encoder`)
   - Implementation: `CrossEncoderReranker` around
     `sentence_transformers.CrossEncoder`.
   - Required dependency: the optional `rerank` extra:

     ```bash
     pip install '.[rerank]'
     ```

   - Model configuration: `RERANK_CROSS_ENCODER_MODEL` (default
     `cross-encoder/ms-marco-MiniLM-L-6-v2`).
   - The model is created lazily and initializes/downloads on the first scoring
     call; this requires model access or a local model cache.
   - If `sentence-transformers` is missing, the demo reports **Not configured**
     with the install instruction before execution. If scoring subsequently
     fails at runtime (for example a model download error), the existing
     deterministic lexical fallback runs and `result.rerank` reports
     `fallback_used=true`, `proxy=true`, `fallback_reason`, and
     `fallback_reranker=lexical_fallback`.

3. **LLM Reranking** (`llm`)
   - Implementation: `LLMReranker`, adapted to the runtime
     `ProviderRegistry` (`ProviderLLM` wraps `ProviderRegistry.complete`).
   - Provider/model: provider `gemini`, default model
     `gemini-3.1-flash-lite` (overridable with `RERANK_LLM_MODEL`). The model
     must exist in the runtime provider registry as an available, non-local
     model.
   - Required environment:
     ```dotenv
     GEMINI_API_KEY=your-google-ai-studio-api-key
     ALLOW_LIVE_PROVIDER_CALLS=1
     ```
   - If the provider registry, credentials, live-call opt-in, or model is
     missing, the demo reports **Not configured** with the exact missing
     requirements and setup instructions before execution. If the provider call
     fails at runtime, `LLMReranker` uses the existing lexical fallback and
     reports `fallback_used=true`, `proxy=true`, and
     `fallback_reason="LLM reranking failed (...)"`.

RAG Studio's Retrieval stage also provides an optional **Enable Reranking**
toggle. When OFF, the existing retrieval request/response and result order are
unchanged. When ON, the retrieval request accepts `enable_reranking`,
`rerank_strategy`, `retrieval_top_k`, and `rerank_top_n`, runs the initial
retrieval, passes the authorized candidates to `RerankingRetriever`, and
returns both initial and final rankings. Availability is available from
`GET /api/studio/rag/rerank-strategies`.

The demo also offers **Simulate Poor Initial Ranking** (off by default), which
deterministically reverses the retrieved candidate order after real retrieval
and before reranking. It never changes the candidate set, scores, metadata, or
authorization, and the original retrieval order is kept in
`rerank.original_retrieval_order`.

### RAG performance and large-document benchmark

Run the benchmark module documented in
[`RAG_PERFORMANCE_BENCHMARK.md`](RAG_PERFORMANCE_BENCHMARK.md):

```bash
.venv/bin/python experiments/rag/performance_benchmark.py \
  --json-out reports/rag/rag_performance_benchmark.json \
  --csv-out reports/rag/rag_performance_benchmark.csv \
  --markdown-out reports/rag/rag_performance_benchmark.md \
  --print-format none
```

It benchmarks all implemented chunking strategies on identical 10/100/500-page
documents, embedding-cache cold vs warm runs, initial vs repeated FAISS
indexing, and retrieval latency/Recall@5 on the fixed gold set. Default output
is explicitly labeled as offline fake-provider evidence; use
`--live-embeddings` only with credentials and `ALLOW_LIVE_PROVIDER_CALLS=1`.

## 6. API keys

1. Create a Gemini key in Google AI Studio.
2. Put it in `.env` as `GEMINI_API_KEY`.
3. Never paste the key into source, docs, tickets, or chat.
4. If a key was ever committed, revoke/rotate it in the provider console. Removing `.env` from the current tree does not remove it from Git history.

Embeddings use the same key through the OpenAI-compatible endpoint:

```text
https://generativelanguage.googleapis.com/v1beta/openai/
```

## 7. FAISS index

The repository intentionally tracks:

```text
faiss_index/index.faiss
faiss_index/index.pkl
```

These were built from `vpn_user_guide.pdf` and let the demo run without rebuilding embeddings.

Verify they exist:

```bash
ls -l faiss_index
```

Rebuild when corpus resources, chunking parameters, or the embedding model change:

```bash
python build_knowledge_base.py
python build_knowledge_base.py --check
```

This requires `GEMINI_API_KEY` and network access. The builder indexes every
document in `corpus/manifest.yaml`, records a corpus/model fingerprint in
`faiss_index/nexus_index.json`, and keeps the previous index under a timestamped
`faiss_index.backup-*` directory before replacing it. The index must be built with
the same embedding model used at runtime (`gemini-embedding-2`). Startup warns if
the fingerprint is stale; `NEXUS_AUTO_REFRESH_KB=1` rebuilds automatically.

### Local real embeddings with Ollama (recommended)

RAG Studio discovers a local Ollama server and marks a model available only
after a real embedding probe succeeds. No API key or live-provider gate is
needed for local Ollama calls.

```bash
# Install Ollama from https://ollama.com, then start the server if needed:
ollama serve
ollama pull nomic-embed-text
curl -s http://127.0.0.1:11434/api/tags

# Runtime defaults for M4 ingestion / pgvector:
export EMBEDDING_PROVIDER=ollama
export EMBEDDING_MODEL=nomic-embed-text
export EMBEDDING_DIM=768
export OLLAMA_BASE_URL=http://127.0.0.1:11434
export OLLAMA_EMBEDDING_MODEL=nomic-embed-text
```

In the UI, open **RAG Studio → Embeddings** and refresh model discovery;
`nomic-embed-text` appears under Ollama (local). Install or pull models from the
same panel. Ingestion probes the real model dimension before starting a run and
fails explicitly if it does not match `EMBEDDING_DIM` / the pgvector schema.
The fake provider remains clearly labeled as offline plumbing and is never a
silent fallback when Ollama fails.

### RAG Studio embedding model discovery

The Embeddings stage calls `GET /api/studio/rag/embedding/models`; the
**Refresh models** button calls `GET /api/studio/rag/embedding/models?refresh=true`,
which clears the discovery/probe caches and re-checks every provider. A model is
only marked `Available` after a real embedding probe succeeds.

**Gemini**
- Required variables:
  ```dotenv
  GEMINI_API_KEY=your-google-ai-studio-api-key
  ALLOW_LIVE_PROVIDER_CALLS=1
  ```
- `GEMINI_API_KEY` must be a Google AI Studio API key. A Google OAuth access
  token or another unsupported credential type fails with HTTP 401 and the
  provider reports `error_code="authentication_failed"` /
  `auth_failed=true`. The raw credential is never returned.
- The models list comes from the Generative Language `v1beta/models` endpoint;
  embedding-capable entries are probed with a real embedding request before
  being marked available.
- The current `.env` contains a credential that Google rejects with
  `ACCESS_TOKEN_TYPE_UNSUPPORTED`; replace it with a valid AI Studio key
  before expecting Gemini models. Do not commit real keys.
- `EMBEDDING_PROVIDER` selects the default workflow embedding provider but does
  not gate model discovery. Set `EMBEDDING_PROVIDER=gemini` when you want the
  default ingestion/chunking workflow to use Gemini; `fake` remains the
  explicitly labelled offline plumbing option only.

**Ollama**
- Local Ollama needs no API key or live-call flag:
  ```bash
  ollama serve
  ollama pull nomic-embed-text
  ```
- Optional variables: `OLLAMA_BASE_URL` (default
  `http://127.0.0.1:11434`), `OLLAMA_HOST`, `OLLAMA_EMBEDDING_MODEL`, and
  `OLLAMA_TIMEOUT`. Models appear after `/api/tags` and a real embedding probe
  succeed.

**Provider status fields**
- `error_code`: `credentials_missing`, `authentication_failed`,
  `live_calls_disabled`, `dependency_missing`, `model_unavailable`,
  `provider_unavailable`, `rate_limited`, or empty when ready.
- `reason` describes the observed failure; `setup` contains provider-specific
  setup instructions. The UI shows these instead of claiming a model is usable.

**Out-of-process missing credentials**
The offline hash probe (`fake:fake-hash-v1`) remains clearly labelled
non-semantic and is hidden unless `VITE_OFFLINE_HASHING_ENABLED=1`; it is never
substituted for a real semantic model.

### Optional M4 pgvector path

FAISS remains the default. For the opt-in PostgreSQL + pgvector path:

```bash
# Set POSTGRES_DB/POSTGRES_USER/POSTGRES_PASSWORD in .env first.
docker compose up -d
docker compose exec postgres createdb -U nexus nexus_test   # once

export DATABASE_URL="postgresql://nexus:<local-password>@127.0.0.1:5432/nexus"
export TEST_DATABASE_URL="postgresql://nexus:<local-password>@127.0.0.1:5432/nexus_test"
export EMBEDDING_PROVIDER=fake EMBEDDING_DIM=1536 RETRIEVAL_BACKEND=pgvector
export RETRIEVAL_TENANT_ID=demo RETRIEVAL_PRINCIPAL_ID=local-employee RETRIEVAL_ACL_TAGS=employee

python ingest_corpus.py --dry-run
python ingest_corpus.py --embedding-provider fake
# Or ingest with local real embeddings (set EMBEDDING_DIM=768 for nomic-embed-text):
python ingest_corpus.py --embedding-provider ollama
python ingest_corpus.py --stats
pytest -o addopts='' -q tests/test_rag_pgvector.py
```

RAG Studio persists upload embeddings in the same PostgreSQL instance under
`upload_vectors` (migration `002_upload_vectors.sql`). Configure:

```bash
POSTGRES_PASSWORD=<local-password>
DATABASE_URL=postgresql://nexus:<local-password>@127.0.0.1:5432/nexus
```

`docker compose up -d postgres` starts the database; pending migrations are
applied automatically on first RAG Studio vector access. Stored upload vectors
survive restarts and back upload-scoped similarity search. The vector dimension
is fixed by `EMBEDDING_DIM` (default 1536); incompatible dimensions are rejected
rather than mixed. If PostgreSQL is configured but unreachable, storage fails
with an error; if `DATABASE_URL` is unset, the UI labels vectors as temporary
process memory.

The fake provider is for plumbing/ACL tests only. Live Gemini ingestion and
E-04/E-05/E-06 remain blocked until keys are rotated; use `--allow-live`
deliberately only then.

## 8. Initialize the database

```bash
python init_db.py
```

This:

- resolves the database path (`SUPPORT_DB_PATH` or `support_demo.db`);
- creates `tickets` and `vpn_user_access`;
- creates analytics tables;
- seeds:
  - `Alice Johnson` → active
  - `Bob Smith` → inactive
- preserves existing rows (`CREATE TABLE IF NOT EXISTS`, `INSERT OR IGNORE`).

Use a custom database:

```bash
SUPPORT_DB_PATH=./tmp/demo.db python init_db.py
SUPPORT_DB_PATH=./tmp/demo.db python tech_support_agent.py
```

`*.db` is ignored by Git.

## 9. Run the application

```bash
python tech_support_agent.py
```

or:

```bash
python main.py
```

Both run the same CLI. Type `quit` or `exit` to stop.

Startup requires:

- `GEMINI_API_KEY`;
- the `faiss_index/` files;
- successful construction of the Gemini chat/embedding clients.

Example session:

```text
You: My VPN stopped working. My name is Bob Smith.
Agent: ...creates a ticket, repeats the ticket ID, asks to check status...

You: Yes, please check it.
Agent: ...checks, reactivates Bob if inactive, asks you to retry...

You: It works now.
Agent: ...updates the ticket to resolved...
```

### Retrieval authorization and fallback

Every knowledge-base query requires an explicit `RetrievalAccess` containing
`tenant_id`, `principal_id`, and at least one `acl_tags` entry. A trusted
boundary constructs it; the graph receives it through
`RunnableConfig.configurable["access_context"]`, never from model tool
arguments or the HTTP request body.

- Tenant IDs must match exactly. ACLs use set intersection (OR). Missing, empty,
  or malformed document metadata is denied, never treated as public.
- The CLI reads `RETRIEVAL_TENANT_ID`, `RETRIEVAL_PRINCIPAL_ID`, and
  `RETRIEVAL_ACL_TAGS` at startup. If any is missing, retrieval fails closed
  with a configuration error.
- The local web app uses those values when present. If OIDC and all
  `RETRIEVAL_*` values are absent, a loopback bind may use the explicit
  `NEXUS_LOCAL_*` development identity. Automatic use additionally requires a
  loopback request client, a loopback `Host` header, and no forwarded headers.
  A non-loopback bind requires `NEXUS_LOCAL_DEV=1` and should only be used for
  local Compose. There is no anonymous fallback: a misconfigured production
  bind still returns HTTP 401.
- A deployed web app should pass a trusted `access_resolver` to `create_app()`.
  Missing/invalid access returns HTTP 401. Sessions are bound to the access
  fingerprint and return HTTP 403 if reused with a different identity.
- The graph verifies the KB tool's authorization artifact before accepting
  content or citations, and refuses to continue a conversation with a changed
  or missing access context.

`RETRIEVAL_FALLBACK_ENABLED` defaults to `false`. When enabled, fallback is
allowed only for `RetrievalTransientError`/timeout failures. Authorization,
configuration, schema, validation, and programming failures are never
downgraded to a fallback, and fallback hits are re-authorized before use.

## 10. Run the tests

Deterministic suite:

```bash
pytest -q
```

or:

```bash
python -m pytest -o addopts='' -q
```

Expected:

```text
364 passed, 6 skipped
```

With `TEST_DATABASE_URL` pointing at the local `nexus_test` database:

```text
366 passed, 4 skipped
```

The two opt-in live tests and two optional-framework tests are skipped; the two
pgvector integration tests are skipped when no test database is configured.

Specific files:

```bash
pytest -q tests/test_routing.py
pytest -q tests/test_planning_and_execution.py tests/test_self_correction.py
pytest -q tests/test_tools_and_consent.py
pytest -q tests/test_failures_state_and_edge_cases.py
pytest -q tests/test_improvement.py tests/test_tracing.py
```

Live Gemini/FAISS tests:

```bash
RUN_LIVE_TESTS=1 pytest -q tests/test_live_integrations.py
```

They require `GEMINI_API_KEY` (from `.env` or the environment), network access, and a working FAISS index. They make real API calls.

Lint:

```bash
ruff check . --exclude .venv
```

Expected: `All checks passed!`

## 11. Enable LangSmith

Optional. The agent works without it.

```dotenv
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=your-langsmith-api-key
LANGCHAIN_PROJECT=vpn-support-agent
```

Then run normally. Traces include graph/node execution, tool calls, judge decisions, correction attempts, side effects, and final status. `run_config()` adds the prompt version and custom metadata; `annotate_run()` adds node metadata.

If tracing is enabled without a key, a warning is logged and LangSmith/LangChain skips tracing.

Tracing sends conversation content to LangSmith. Review retention/privacy before using it on real employee data.

## 12. Common errors and troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `GEMINI_API_KEY` missing/auth error | No key or invalid key | Set a valid key in `.env` or the environment. |
| `Configuration error: Authenticated retrieval access is required` | Missing `RETRIEVAL_TENANT_ID`, `RETRIEVAL_PRINCIPAL_ID`, or `RETRIEVAL_ACL_TAGS` | Set all three explicitly for the CLI, or run the web app on a loopback bind with the local-development identity enabled. There is no anonymous fallback. |
| Web returns `401 Authentication required` | No trusted resolver and no explicit local access context | Configure `access_resolver`, OIDC, the `RETRIEVAL_*` identity, or the loopback-only `NEXUS_LOCAL_*` fallback. |
| Web returns `403` for an existing session | The session belongs to a different access fingerprint | Start a new session under the current identity. |
| Approval resume returns `403` | Caller lacks the `admin` ACL tag | Resolve the approval with an administrator identity; local loopback identity includes `admin` only for development. |
| KB tool returns only a permission error | Access context is missing, malformed, or unauthorized | Check the identity variables/resolver and the document tenant/ACL metadata. |
| Model 404/not found | `GEMINI_MODEL` unavailable to the account | Set a model your account can use, or remove the override to use `gemini-3.1-flash-lite`. |
| 400 about `thinking_level` | Model rejects `minimal` | Set `GEMINI_THINKING_LEVEL=` (empty) or change model. |
| 429/503/504 or timeout | Quota/overload/network | Retry later; increase quota; try another model. Planner falls back, executor escalates, judge marks unverified. |
| `FileNotFoundError: faiss_index` | Index missing | Restore `faiss_index/` or run `python build_knowledge_base.py`. |
| FAISS load/embedding mismatch | Index built with a different embedding model | Rebuild with `gemini-embedding-2`. |
| `DeprecationWarning` from `langchain_community.vectorstores.FAISS` | `langchain-community` is sunsetting | Warning only; migration pending upstream. |
| `sqlite3.OperationalError: database is locked` | Concurrent writer | Retry or use a separate `SUPPORT_DB_PATH` per process. |
| No tickets/USERS in a fresh checkout | Database not initialized | Run `python init_db.py`. |
| Tests cannot import `tests.conftest` | Running from the wrong directory or a non-package install | Run pytest from the repository root with the venv active. |
| `.env` values unexpectedly win in CI | `load_dotenv(override=True)` | Unset/avoid conflicting `.env` values or provide only process env in CI. |
| CLI shows `LangSmith tracing disabled` | Tracing flag not set | Set `LANGCHAIN_TRACING_V2=true` and a key. |
| Agent says it could not verify | Judge unavailable/outage | Check Gemini quota/model; this is the intended safe path, not a silent pass. |
| Side effect repeats after restart | Durable execution was explicitly disabled or storage is misconfigured | Keep `NEXUS_DURABLE_EXECUTION=1` and use a persistent `SUPPORT_DB_PATH`. |
| Operation status is `uncertain` | A side-effecting tool timed out or the process stopped after its durable claim | Verify the external system, then reconcile the ledger record. Do not replay it blindly. |
| Startup fails with `OIDC authentication is required` | `NEXUS_ENV` is staging/production but OIDC is not configured | Set `NEXUS_OIDC_*` and `NEXUS_SESSION_SECRET`, or use `NEXUS_ENV=development` locally. |

## 13. Safe handling of API keys

- Keep secrets in `.env` or the process environment, never in tracked files.
- `.env` is ignored; `.env.example` has placeholders.
- Do not print keys in logs, tickets, screenshots, or documentation.
- `_safe_error()` redacts values following `api_key`, `token`, `secret`, and `authorization`, but it is a logging safeguard, not a guarantee for arbitrary secret formats.
- LangSmith traces and prompts may contain conversation data; configure retention appropriately.
- **Repository-owner action:** if a previous commit contained `.env`, revoke/rotate those credentials. History rewriting has not been performed and would require explicit approval.

## 14. Known operational limitations

- **Durable execution is local by default.** The web app enables a SQLite
  checkpointer and operation ledger unless `NEXUS_DURABLE_EXECUTION=0` is set
  for an explicitly ephemeral run. Multi-instance production deployments still
  need shared durable storage; the local SQLite files are not a clustered store.
- **Human approval is only as strong as identity.** HITL approvals are
  admin-gated, but production roles must come from a real identity provider;
  the local `admin` tag is a development convenience.
- **SQLite demo data is not a production identity/ticketing system.** It is seeded with Alice and Bob.
- **One shared model for all roles.** Planner, executor, and judge use the same Gemini model instance.
- **Judge fallibility.** The judge is an LLM; deterministic guards reduce but do not eliminate errors.
- **Prompt-guided plan adherence.** The executor can deviate from the plan; the judge catches it after the fact.
- **Small regression dataset.** Three cases.
- **Live LangSmith tracing was not validated** in this environment.
- **Model availability changes.** A default model can be deprecated or overloaded; override with `GEMINI_MODEL`.
- **FAISS index deserialization is trusted-input only.** `allow_dangerous_deserialization=True` should only be used with repository-controlled index files.
- **No migration framework.** SQLite schema changes rely on `CREATE TABLE IF NOT EXISTS`; M4 uses a small plain-SQL migration runner for pgvector.
- **M4 pgvector is opt-in.** FAISS remains the default until E-04 and G4. Live E-04/E-05/E-06 are blocked on key rotation.
- **Retrieval identity is a trusted boundary, not a full auth provider.** The
  CLI and explicit `RETRIEVAL_*` bootstrap use environment values; the web app
  can use OIDC or the loopback-only development fallback. Deployments must
  supply a trusted `access_resolver`/identity provider and manage ACLs outside
  this demo.
- **M4 gold labels are provisional.** `rag-gold-v1` is not frozen.
- **Empty-draft/executor-error pass guard is incomplete.** See `docs/PROMPTS_AND_EVALUATION.md`.

## 15. Operational checklist

For a new environment:

1. `python3 -m venv .venv`
2. `source .venv/bin/activate`
3. `pip install -r requirements-dev.txt`
4. `cp .env.example .env` and set `GEMINI_API_KEY`; set `RETRIEVAL_TENANT_ID`, `RETRIEVAL_PRINCIPAL_ID`, and `RETRIEVAL_ACL_TAGS` explicitly for the CLI (the loopback web app has a local fallback)
5. confirm `faiss_index/` exists
6. `python init_db.py`
7. optional: `docker compose up -d`, set `TEST_DATABASE_URL`, and run the pgvector tests
8. `pytest -q` → 364 passed, 6 skipped (366/4 with `TEST_DATABASE_URL`)
9. `ruff check . --exclude .venv`
10. `python main.py` → ask a VPN question
11. `python web_app.py` → open `http://127.0.0.1:8000`; for approval demos set `NEXUS_HITL_TOOLS=create_support_ticket`
12. optionally `RUN_LIVE_TESTS=1 pytest -q tests/test_live_integrations.py` **only after key rotation**
13. optionally enable LangSmith
