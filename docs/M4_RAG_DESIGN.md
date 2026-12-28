# NEXUS M4 — RAG Fundamentals and Document Ingestion

- **Status:** **Approved 2026-12-12; implemented and offline-validated.** G4 review pending.
- **Date:** 2026-12-12 (design approved and implemented the same day)
- **Branch:** `latest`
- **Implementation:** M4 code in commit `4402783e`, pgvector bootstrap fix `05417945`, and G4 evidence package `45bdea8b`.
- **Baseline:** M3 commit `bbb87dcd`; `97 passed, 4 skipped`; React client was an opt-in preview; retrieval was one PDF in FAISS with 59 vectors at 3072 dimensions.
- **Current validation:** `192 passed, 6 skipped` without a test database; `194 passed, 4 skipped` with `TEST_DATABASE_URL`; ruff clean; React lint/build clean. P0-2 fail-closed retrieval authorization added before G4.
- **Gate state:** G3 approved 2026-12-12. G1/G2 deferred by the owner pending evidence review. G0 key rotation is still unconfirmed. G4 is pending this evidence review.
- **Decision rule:** implementation began only after the owner approved this design and the experiment plan on 2026-12-12. Live-provider experiments remain blocked until key rotation is confirmed.

---

## 0. Implementation evidence (2026-12-12)

**Approved and implemented.** The M4 runtime is opt-in: FAISS remains the
default and `RETRIEVAL_BACKEND=pgvector` selects PostgreSQL + pgvector, with
FAISS as the documented fallback. No live provider call was made during this
implementation or validation.

### 0.1 What shipped

- `support_agent/rag/`: settings, manifest validation, PDF/Markdown/HTML
  loaders, deterministic cleaning and sectioning, four chunkers, embedding
  providers/cache, pgvector store, migration runner, retrieval adapters,
  citations, the artifact-aware KB tool, and the ingestion pipeline.
- P0-2 fail-closed authorization: `RetrievalAccess`/`DocumentAccess` and the
  shared tenant/ACL decision, strict P0-1 metadata parsing, FAISS over-fetch to
  a final authorized `k`, pgvector SQL predicates plus row post-checks,
  authorization evidence re-checked at the graph boundary, and a
  transient-only fallback that is disabled by default. CLI/local web identity
  is explicit; web access is resolved at the HTTP boundary with 401/403 denial.
- `migrations/001_initial.sql`: `documents`, `document_versions`, `chunks`,
  `embedding_cache`, and `ingestion_runs`, with tenant/ACL indexes and an HNSW
  cosine index over `vector(1536)`.
- `compose.yaml`: pinned `pgvector/pgvector:pg17` on `127.0.0.1:5432` with a
  health check and named volume.
- `corpus/manifest.yaml` and 8 synthetic Markdown/HTML documents alongside the
  existing VPN PDF. The restricted admin runbook exists only to test ACL
  filtering.
- `ingest_corpus.py`: dry-run, fake-embedding ingestion, live (blocked by
  default), stats, and JSON reports.
- `experiments/rag/gold_set_v1.json`: 30 provisional cases; labels are **not
  yet reviewed** and the dataset is not frozen.
- `experiments/rag/gold.py`: deterministic recall@k, MRR, nDCG@5, context
  precision, zero-hit, and leakage metrics.
- Agent/API/UI citation flow: the KB tool returns `content_and_artifact` with
  `citations` and `retrieval`; the final assistant payload and history carry
  deduplicated citations; the vanilla UI renders source cards; the React client
  normalizes citations and shows retrieval metadata in tool cards.

### 0.2 Validation performed

| Check | Result |
| --- | --- |
| Deterministic suite without Postgres | `192 passed, 6 skipped` |
| Full suite with `TEST_DATABASE_URL` | `194 passed, 4 skipped` |
| P0-2 authorization boundary | FAISS, pgvector, in-memory, graph, and web tests pass; fallback disabled unless transient and explicitly enabled |
| pgvector integration tests | `2 passed` (migrations/health and ingestion/search/ACL round trip) |
| Ruff | clean |
| React client | `npm run lint` clean; `npm run build` passed |
| Docker Compose | `pgvector/pgvector:pg17` healthy; extension `vector` `1.0.0` |
| Offline ingestion (fake `fake-hash-v1`, 1536 dims) | 9 documents, 96 chunks, 14,523 estimated tokens, 0 errors |
| Ingestion report | `reports/ingestion/ing_20261212T062209Z_77d2499c.json` |
| Offline pipeline artifact | `reports/rag/m4_offline_pipeline_2026-12-12.json` (`not_quality_evidence: true`) |
| pgvector store health | schema `nexus`, migration `001_initial`, 9 documents, 96 chunks |
| ACL smoke | employee-only search returned no restricted admin document; `employee,admin` search found it |

The four skips in the Postgres-enabled run are the two opt-in live integration
tests and two optional-framework parity tests. The extra two skips in the
default run are the pgvector integration tests.

### 0.3 Evidence boundaries

- The ingestion and retrieval smoke used **fake hash embeddings**, not Gemini.
  Its rankings, scores, and latency are pipeline proof only; they are **not**
  retrieval-quality evidence.
- E-04 (retrieval baseline), E-05 (chunking comparison), and E-06 (embedding
  dimensions) have **not run** with live Gemini embeddings because key rotation
  is unconfirmed.
- The 30 gold cases are provisional and `labels_reviewed` is `false`.
- No claim is made that 1536 dimensions is the final default. It is the
  configured candidate until E-06 and G4.
- The public `/api/health` endpoint and a dedicated structured retrieval log were
  not extended in M4; the pgvector store exposes its own health/stats and
  retrieval metadata travels in the tool artifact. These remain follow-ups, not
  hidden claims.

### 0.4 Explicit deferrals

- Semantic chunking (`semantic`, `semantic_embedding`) is implemented with
  embedding-based sentence boundaries through the configured embedding
  provider. Without an injected or explicitly configured provider, legacy
  calls use a labeled deterministic offline hash probe; injected/configured
  provider failures raise `ChunkingError` with no silent fake fallback.
  Fixed, recursive, heading, sentence, structure, sliding-window,
  parent-child, and semantic strategies are available.
- Durable message/citation persistence remains M7. Citations are derived from
  retrieved chunks at query time and carried in the SSE history payload.
- Hybrid search, reranking, query rewriting/decomposition, auto-merging,
  compression, GraphRAG/KAG, and agentic retrieval remain M5/M6.
- Authentication-provider integration, ACL administration, and document upload
  remain later milestones. P0-2 provides the fail-closed access contract and
  trusted-resolver boundary they will plug into.

---

## 1. Goal

Replace the single-PDF FAISS demo with a multi-source, versioned, cited RAG pipeline backed by PostgreSQL + pgvector, while preserving the existing agent, tools, CLI, API, and FAISS fallback.

The milestone must answer four questions with evidence:

1. Can NEXUS ingest PDF, Markdown, and HTML sources with stable metadata and versioning?
2. Which chunking strategy gives the best retrieval quality for VPN support content?
3. Does pgvector with a 1536-dimensional Gemini embedding provide a viable production path while FAISS remains a fallback?
4. Can every knowledge-base answer carry source, location, and chunk provenance without exposing internals?

## 2. Non-goals for M4

These are deliberately deferred:

- hybrid/BM25 search, reranking, query rewriting, query decomposition, auto-merging, compression, GraphRAG/KAG, and agentic retrieval loops — M5/M6;
- durable conversations, messages, citations, approvals, and checkpointer — M7;
- authentication, user administration, tenant onboarding, and an ACL admin UI — M12;
- document upload UI and admin API — later;
- token-level streaming;
- replacing LangGraph;
- production cloud deployment, backups, and disaster recovery;
- real Acme documents. All new corpus content is clearly labelled synthetic demo content.

## 3. Concept primer

### 3.1 What RAG is

Retrieval-augmented generation separates two jobs:

1. **Retrieval:** find the most relevant evidence for the current question.
2. **Generation:** answer using that evidence, with citations back to it.

This is different from fine-tuning. Fine-tuning changes model behaviour; RAG supplies fresh, private, inspectable knowledge at request time. It is also different from putting every document in the prompt: retrieval selects a small, relevant context window and gives the user provenance.

The pipeline is only as good as its weakest stage:

```text
Sources
  → parse
  → clean
  → section
  → chunk
  → embed
  → index
  → retrieve top-k
  → filter by tenant/ACL
  → build context + citations
  → generate
  → verify grounding
```

### 3.2 Why citations are a contract

A citation is not decoration. It is a pointer to evidence:

```json
{
  "document_id": "doc-vpn-windows",
  "title": "VPN Client Setup — Windows",
  "version": "1.0",
  "page": 3,
  "section": "Installing the client",
  "chunk_id": "chk_...",
  "snippet": "Run the installer as an administrator...",
  "score": 0.82
}
```

Citations must come from retained chunks, not from model invention. If retrieval returns no evidence, the agent must say so instead of inventing a source. The existing evaluator already checks grounding; M4 adds citation coverage to the evidence contract.

### 3.3 Why PostgreSQL + pgvector

The target design needs relational metadata (documents, versions, owners, ACL tags, ingestion runs) and vector search in one place. pgvector provides:

- transactional ingestion and version switching;
- SQL filters for tenant/ACL before ranking;
- HNSW and IVFFlat indexes;
- joins from chunks back to document metadata for citations.

FAISS stays as the proven fallback until pgvector parity is demonstrated.

### 3.4 Why 1536 dimensions

`gemini-embedding-2` outputs 3072 dimensions by default and supports Matryoshka output sizes of 768, 1536, and 3072. pgvector's HNSW index supports `vector` up to 2,000 dimensions; 3072 would require `halfvec`, a different index expression, or dimensionality reduction.

For M4 the production candidate is therefore:

- **model:** `gemini-embedding-2`
- **dimension:** 1536
- **index:** pgvector HNSW with cosine distance
- **fallback:** existing 3072-dimensional FAISS index, unchanged

E-06 tests whether 1536 preserves enough retrieval quality versus 768 (and optionally 3072 with `halfvec`).

## 4. Design principles

1. **Preserve working behaviour.** The default runtime retrieval backend remains FAISS until G4 approves a switch.
2. **Evidence first.** No knowledge-base claim without retrieved evidence when retrieval is required.
3. **Stable provenance.** Document, version, and chunk identifiers are deterministic and survive re-ingestion.
4. **Idempotent ingestion.** Re-running an unchanged manifest is a no-op; changed content creates a new version.
5. **Filter before rank.** Tenant and ACL filters are applied in SQL before top-k selection.
6. **Fail closed.** A retrieval or embedding failure produces a safe tool error, not an unsupported answer or fabricated citation. Missing or malformed tenant/ACL metadata is denied, never treated as public, and fallback is limited to explicitly enabled transient failures.
7. **Measure before tuning.** The gold set and E-04/E-05/E-06 decide chunking, dimension, and index choices.
8. **No secrets or raw internals.** Keys stay in `.env`; prompts, chain-of-thought, and raw document dumps never reach the UI or logs.

## 5. Corpus and manifest

### 5.1 Proposed corpus layout

```text
corpus/
  manifest.yaml
  runbooks/
    vpn-windows-setup.md
    vpn-macos-setup.md
    vpn-linux-setup.md
  faq/
    vpn-faq.md
    vpn-faq.html
  policies/
    vpn-access-policy.md
  tickets/
    resolution-notes.md
  restricted/
    vpn-admin-runbook.md
vpn_user_guide.pdf          # existing source, referenced by the manifest
```

This gives at least three source types: PDF, Markdown, and HTML. The restricted runbook exists to test ACL filtering; it is not visible to an employee-only access context.

### 5.2 Manifest contract

```yaml
version: m4-corpus-v1
defaults:
  tenant_id: demo
  acl_tags: [employee]
  owner: IT Support
  language: en
documents:
  - id: doc-vpn-windows
    title: VPN Client Setup — Windows
    source: corpus/runbooks/vpn-windows-setup.md
    type: markdown
    version: "1.0"
    owner: IT Support
    acl_tags: [employee]
    tags: [setup, windows]
    synthetic: true
  - id: doc-vpn-user-guide
    title: VPN Client 6.8+ for Windows User Guide
    source: vpn_user_guide.pdf
    type: pdf
    version: "2020.10"
    owner: IT Support
    acl_tags: [employee]
    tags: [setup, troubleshooting, windows]
    synthetic: false
```

Manifest rules:

- IDs are stable, lowercase, and unique.
- Versions are strings; `1.0`, `1.1`, and `2020.10` are valid.
- Paths must resolve inside the repository; symlinks escaping the root are rejected.
- Extensions are limited to `.pdf`, `.md`, `.markdown`, and `.html`.
- Each file is limited to 10 MB; the corpus is limited to 100 documents and 10,000 chunks.
- Checksums are computed at ingestion, not trusted from the manifest.
- Synthetic documents start with a visible `SYNTHETIC DEMO CONTENT` notice and contain no real employee data.

### 5.3 Synthetic content plan

| File | Purpose | Retrieval value |
| --- | --- | --- |
| `vpn-windows-setup.md` | Windows install, MFA, split tunnel | Setup questions, paraphrases |
| `vpn-macos-setup.md` | macOS install, keychain, reconnects | Platform comparison |
| `vpn-linux-setup.md` | CLI install, certificates | Headless/developer cases |
| `vpn-faq.md` | Short answers, common errors | High-precision FAQ hits |
| `vpn-faq.html` | Same domain, HTML structure | HTML parser and boilerplate removal |
| `vpn-access-policy.md` | Eligibility, approval, retention | Policy questions, citations |
| `resolution-notes.md` | Synthetic ticket outcomes | Troubleshooting and escalation |
| `vpn-admin-runbook.md` | Restricted admin actions | ACL leak test only |

Content must be consistent with the existing VPN guide and must not promise actions the tools cannot perform. Where documents conflict, the answer should cite both and explain the conflict rather than silently choosing one.

### 5.4 Gold set

- **File:** `experiments/rag/gold_set_v1.json`
- **Size:** 30 cases.
- **Coverage:** at least four positive cases per document family, plus paraphrased, multi-hop, negative, and restricted cases.
- **Labels:** document ID + section, plus page range for the PDF. Labels stay stable when chunking changes; this avoids re-labelling every chunking strategy.
- **Negative cases:** questions with no relevant internal document. They measure zero-hit behaviour and false-positive retrieval.
- **Restricted case:** a question answerable only by the admin runbook. The default `employee` principal must retrieve zero restricted chunks.
- **Freeze:** `rag-gold-v1`; changes require a new version. The owner reviews labels before the freeze.

Example case:

```json
{
  "id": "q-007",
  "question": "The VPN client keeps disconnecting after my laptop wakes up. What should I check?",
  "expected": [
    {"document_id": "doc-vpn-windows", "section": "Troubleshooting"},
    {"document_id": "doc-vpn-faq", "section": "Reconnects"}
  ],
  "tags": ["troubleshooting", "windows", "paraphrase"]
}
```

## 6. Ingestion pipeline

### 6.1 Stages

1. **Validate manifest:** IDs, paths, extensions, sizes, ACL tags, duplicate versions.
2. **Load:** PDF via `pypdf` with page numbers; Markdown via text + heading parser; HTML via `beautifulsoup4` with boilerplate removal.
3. **Clean:** normalize Unicode/whitespace, remove repeated headers/footers and navigation, preserve lists, code blocks, and tables as text. Do not stem or strip stopwords; embeddings handle semantics.
4. **Sectionize:** build a heading path and page range. Every chunk inherits a human-readable `section` and a `page` where available.
5. **Chunk:** run the selected strategy and produce deterministic chunks with ordinal, content, page, section, and metadata.
6. **Embed:** batch calls, bounded retry/timeout, cache by content hash + model + dimension + task prefix.
7. **Persist:** one transaction per document version. Insert the document if new, insert the version and chunks, mark the previous version `superseded`, and leave it queryable for old citations. On failure, roll back and keep the previous active version.
8. **Verify:** row counts, embedding dimensions, unique IDs, no null vectors, sample retrieval.
9. **Report:** write a JSON ingestion report with counts, token usage, duration, model, dimension, strategy, and errors.

### 6.2 Idempotency and versioning

The ingestion key is:

```text
document_id + version + checksum + chunking_strategy + embedding_model + embedding_dim
```

- Same key → no-op.
- New checksum with the same version → rejected; the manifest must bump the version.
- New version → insert new rows, mark old rows `superseded`, keep old chunks for citation integrity.
- Failed ingestion → no active-version change.

### 6.3 CLI shape

```bash
python ingest_corpus.py --manifest corpus/manifest.yaml --strategy recursive --backend pgvector
python ingest_corpus.py --manifest corpus/manifest.yaml --strategy recursive --dry-run
python ingest_corpus.py --stats
```

`build_knowledge_base.py` remains the FAISS fallback builder. M4 does not rewrite it; the new pipeline adds a second path.

### 6.4 Document and chunk IDs

- Document: `doc-vpn-windows`
- Version: `doc-vpn-windows@1.0`
- Chunk: `chk_` + first 16 hex characters of `sha256(version_id + strategy + ordinal + content)`.

Deterministic IDs make citations stable for a given version/strategy and simplify deduplication in tests.

## 7. Chunking strategies

| ID | Strategy | Parameters | Purpose |
| --- | --- | --- | --- |
| C-FIX | Fixed size | 1,200 characters, no overlap | Control |
| C-REC | Recursive | 1,600 characters, 200 overlap; paragraph → line → sentence separators | Default candidate |
| C-HEAD | Heading-aware | Split at headings, merge small sections, max 1,800 characters | Preserve procedure structure |
| C-SENT | Sentence-window | Index 3-sentence groups; retrieve a ±1 sentence window | Precision plus context |
| C-SEM | Semantic (optional) | Sentence embeddings, break at low similarity, max 1,800 characters | Stretch experiment |

Notes:

- Character lengths keep the experiment deterministic. Reports include estimated tokens (`characters / 4`) and actual provider usage.
- The existing FAISS splitter remains at 1,000/200 until parity is proven.
- Sentence-window retrieval expansion is implemented only if it does not destabilize the tool contract; otherwise the index unit is compared and expansion moves to M5.
- Heading-aware is not labelled semantic. If true semantic chunking is not run because of budget or complexity, the report says so explicitly.

## 8. Embeddings

### 8.1 Model and configuration

- Model: `gemini-embedding-2`.
- Dimensions: 1,536 for the production candidate.
- Normalization: `gemini-embedding-2` auto-normalizes non-3072 outputs; cosine distance is appropriate.
- Adapter: first test the existing OpenAI-compatible `OpenAIEmbeddings` with `dimensions=1536` in a single preflight call. If it does not honour the parameter, switch to the native `langchain-google-genai` embedding adapter with `output_dimensionality=1536`. This is an adapter change, not a provider change.
- Store `embedding_model`, `embedding_dim`, and optional task prefix on every document version and chunk.

### 8.2 Reliability and cost

- Batch size 32–64; timeout 30 seconds; two retries with jitter; fail closed.
- Cache embeddings by `sha256(content + model + dimensions + task)`.
- Hard cap for M4 experiments: **300,000 embedding tokens** and **10 answer-generation turns** for citation audit.
- Abort an experiment if provider errors exceed 10% or the cap is reached. Record partial results as failed, not as evidence.
- Never log document content or API keys. Log hashes, counts, and latency.

### 8.3 E-06 dimensions

E-06 compares:

- 768 dimensions;
- 1,536 dimensions;
- optional 3,072 with `halfvec` only if the first two are inconclusive and budget remains.

The expected default is 1,536. A smaller dimension is only adopted if recall and citation quality stay within the agreed tolerance and storage/latency improve materially.

## 9. PostgreSQL + pgvector

### 9.1 Docker Compose

Proposed service:

```yaml
services:
  postgres:
    image: pgvector/pgvector:pg17
    ports:
      - "127.0.0.1:5432:5432"
    environment:
      POSTGRES_DB: ${POSTGRES_DB}
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
      interval: 5s
      timeout: 5s
      retries: 10
volumes:
  pgdata:
```

The image tag is pinned. Credentials come from `.env`; `.env.example` gets placeholders only. The database is bound to localhost.

### 9.2 Schema

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
  id text PRIMARY KEY,
  tenant_id text NOT NULL DEFAULT 'demo',
  source text NOT NULL,
  title text NOT NULL,
  owner text,
  acl_tags text[] NOT NULL DEFAULT '{}',
  metadata jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE document_versions (
  id text PRIMARY KEY,
  document_id text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version text NOT NULL,
  checksum text NOT NULL,
  source_type text NOT NULL,
  chunking_strategy text NOT NULL,
  embedding_model text NOT NULL,
  embedding_dim integer NOT NULL,
  status text NOT NULL DEFAULT 'active',
  ingested_at timestamptz NOT NULL DEFAULT now(),
  metadata jsonb NOT NULL DEFAULT '{}',
  UNIQUE (document_id, version, chunking_strategy, embedding_model, embedding_dim)
);

CREATE TABLE chunks (
  id text PRIMARY KEY,
  document_version_id text NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
  ordinal integer NOT NULL,
  content text NOT NULL,
  token_estimate integer,
  page integer,
  section text,
  metadata jsonb NOT NULL DEFAULT '{}',
  embedding vector(1536) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE embedding_cache (
  content_hash text NOT NULL,
  model text NOT NULL,
  dimensions integer NOT NULL,
  task text NOT NULL DEFAULT '',
  embedding vector(1536) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (content_hash, model, dimensions, task)
);

CREATE TABLE ingestion_runs (
  id text PRIMARY KEY,
  started_at timestamptz NOT NULL,
  finished_at timestamptz,
  status text NOT NULL,
  chunking_strategy text NOT NULL,
  embedding_model text NOT NULL,
  embedding_dim integer NOT NULL,
  document_count integer NOT NULL DEFAULT 0,
  chunk_count integer NOT NULL DEFAULT 0,
  embedding_tokens integer NOT NULL DEFAULT 0,
  errors jsonb NOT NULL DEFAULT '[]',
  git_commit text
);
```

Indexes:

```sql
CREATE INDEX documents_tenant_idx ON documents (tenant_id);
CREATE INDEX documents_acl_idx ON documents USING gin (acl_tags);
CREATE INDEX versions_document_idx ON document_versions (document_id, status);
CREATE INDEX chunks_version_idx ON chunks (document_version_id, ordinal);
CREATE INDEX chunks_embedding_idx ON chunks
  USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);
```

Notes:

- Production schema uses `vector(1536)`.
- E-05 variants that use 1536 dimensions can share the table with a different `chunking_strategy`, but experiment runs use an isolated schema to avoid contaminating production retrieval.
- E-06 variants with 768 or 3072 dimensions use isolated schemas/tables with matching vector dimensions. The migration runner takes a schema name and dimension.
- IVFFlat is created only after data exists, with `lists = max(1, round(sqrt(rows)))`; E-04 measures it and then drops it.
- No citation table in M4. Citations are derived from chunks at query time and returned in the API. Durable citation rows arrive with durable messages in M7.

### 9.3 Migrations

M4 uses plain SQL migrations plus a small runner and a `schema_migrations` table. Alembic is deferred until schema churn justifies it. The app refuses to start if the expected schema version is missing or unsupported.

### 9.4 Connection and test strategy

- Python driver: `psycopg[binary,pool]` plus the `pgvector` adapter.
- `DATABASE_URL` in `.env`.
- Integration tests use a dedicated test database/schema and skip when `TEST_DATABASE_URL` is absent.
- Unit tests use fake retrievers and deterministic vectors; no network or Postgres required.
- The existing SQLite domain database remains for tickets and VPN users in M4. A future milestone may consolidate, but M4 does not migrate business tables.

## 10. Retrieval and citations

### 10.1 Retriever contract

```python
class Retriever(Protocol):
    def search(
        self,
        query: str,
        *,
        access: RetrievalAccess,
        k: int = 4,
    ) -> RetrievalResult: ...
```

`RetrievalAccess(tenant_id, principal_id, acl_tags)` is constructed by a trusted
boundary and passed through `RunnableConfig.configurable["access_context"]`.
There is no anonymous/default instance and identity is never read from model
tool arguments. `RetrievalResult` carries the authorized hits plus the policy
version, access fingerprint, candidate/denied counts, and fallback metadata.

`RetrievalHit` requires an explicit `DocumentAccess(tenant_id, acl_tags)` in
addition to the citation fields:

```json
{
  "chunk_id": "chk_...",
  "document_id": "doc-vpn-windows",
  "title": "VPN Client Setup — Windows",
  "version": "1.0",
  "page": 3,
  "section": "Installing the client",
  "content": "...",
  "score": 0.82,
  "rank": 1,
  "document_access": {"tenant_id": "demo", "acl_tags": ["employee"]},
  "metadata": {}
}
```

`document_access` is internal. It is not exposed by the API; only citation
fields and retrieval summaries reach the UI.

### 10.2 Backends

- **FAISS:** wraps the existing index. P0-1 metadata (`metadata_schema_version >= 1`, `tenant_id`, `acl_tags`, `document_id`, `chunk_id`) is mandatory; records without it are denied rather than assigned defaults. The adapter over-fetches with a 200-candidate cap, filters before applying the final `k`, and preserves the original ranking.
- **pgvector:** embeds the query with the configured model/dimension and runs a parameterized SQL query with exact-tenant and ACL-overlap predicates before `ORDER BY`/`LIMIT`. It selects the document tenant/ACL and post-checks every returned row; any mismatch aborts with a sanitized authorization error.
- **In-memory:** obeys the same tenant/ACL contract as production. There is no test-only bypass or implicit metadata fallback.
- **Factory:** `RETRIEVAL_BACKEND=faiss|pgvector`. Default remains `faiss` until G4. `RETRIEVAL_K` remains 4 until E-04 decides; the experiment evaluates 1, 3, 5, and 10.
- **Fallback:** `RETRIEVAL_FALLBACK_ENABLED` defaults to `false`. When explicitly enabled, FAISS is used only for a transient primary failure (`RetrievalTransientError`/timeout) and the result is marked `backend=faiss-fallback`. Authorization, configuration, schema, validation, and programming failures never fall back. Fallback hits are re-authorized with the same access context before use, and the tool result/telemetry records the fallback.

### 10.3 Query

```sql
SELECT
  c.id,
  c.content,
  c.page,
  c.section,
  c.metadata,
  d.id AS document_id,
  d.title,
  dv.version,
  d.tenant_id,
  d.acl_tags,
  GREATEST(0.0, LEAST(1.0, 1 - (c.embedding <=> %(query_vector)s))) AS score
FROM chunks c
JOIN document_versions dv ON dv.id = c.document_version_id
JOIN documents d ON d.id = dv.document_id
WHERE dv.status = 'active'
  AND dv.chunking_strategy = %(strategy)s
  AND dv.embedding_model = %(model)s
  AND dv.embedding_dim = %(dim)s
  AND d.tenant_id = %(tenant_id)s
  AND d.acl_tags && %(principal_tags)s
ORDER BY c.embedding <=> %(query_vector)s
LIMIT %(k)s;
```

Filters are parameterized and run before ranking/limiting. `k` is clamped to
1–20, and every returned row is post-checked against the request access before
it becomes a `RetrievalHit`.

### 10.4 KB tool and artifact flow

The tool name remains `search_vpn_knowledge_base`; planner and executor prompts keep their current contract. The implementation changes the tool's return shape:

- **content:** readable context with source markers (`[S1]`, `[S2]`) and labels, for the LLM.
- **artifact:** structured citations, query, backend, k, latency, hit count, retrieval summary, and an authorization record (policy version, access fingerprint, authorized/denied counts, backend, fallback flag).

The KB tool re-authorizes every hit at its own boundary and requires a valid
access context from config. The tools node then verifies the artifact's policy
version, access fingerprint, hit counts, retrieval summary, and citation count
before it emits a `ToolMessage`, adds to `retrieved_context`, or accepts
citations. A missing, stale, or mismatched evidence record is converted to a
permission failure; the original content is never forwarded to the model or UI.
The graph also binds the conversation to the access fingerprint and refuses a
later turn with a changed or missing context.

The evaluator receives the retrieved content plus citation metadata so it can check grounding. Only citation IDs and snippets reach the API; full document content, tenant IDs, and ACL tags do not.

### 10.5 No-evidence behaviour

If retrieval returns zero hits:

- the tool result says `No relevant internal documentation was found.`;
- the artifact has an empty `citations` array;
- the agent must not assert knowledge-base facts;
- the evaluator's grounding check applies;
- the UI shows a zero-hit tool state, not a fabricated source panel.

### 10.6 Answer markers

M4 treats inline source markers as a soft requirement. The prompt asks for `[S1]`-style markers on knowledge-base claims. The API always returns the retrieved source list, so the user can inspect provenance even if the model omits a marker. Marker-to-card accuracy is sampled in the citation audit; strict inline enforcement is M5/M6 work.

## 11. API changes (implemented, additive)

Contract version 1.2 added:

- `final.assistant.citations: Citation[]`;
- `tool.citations: Citation[]` on retrieval tool events;
- `tool.retrieval: {backend, k, latency_ms, hit_count, zero_hit, top_score, policy_version, authorized_hit_count, candidate_count, denied_count, fallback_used, primary_error_category}`;
- empty arrays rather than missing fields for non-retrieval turns.

P0-2 also makes session/chat access explicit. Missing or invalid access returns
HTTP 401; a session reused with a different access fingerprint returns HTTP
403. Authorization evidence itself remains internal and is not serialized to
the UI.

Citation schema matches the existing React type:

```json
{
  "document_id": "doc-vpn-windows",
  "title": "VPN Client Setup — Windows",
  "version": "1.0",
  "page": 3,
  "section": "Installing the client",
  "chunk_id": "chk_...",
  "snippet": "...",
  "score": 0.82
}
```

The change is additive. The vanilla UI and older clients ignore unknown fields. No prompts, raw chunks, tenant IDs, ACL tags, or internal scores beyond the citation score are exposed.

## 12. UI changes (implemented)

### 12.1 React client

- `useChat` captures citations from the retrieval `tool` event and the final assistant payload.
- `ChatMessage` renders the existing `CitationList` when citations exist.
- Citation cards show title, section, page, version, snippet, and score. They are keyboard-focusable and use text nodes, not raw HTML.
- The retrieval tool card shows backend, hit count, and zero-hit state in friendly language; no raw SQL or logs.
- Mobile: cards stack; snippets wrap; no horizontal overflow.
- Loading: the existing “Searching Knowledge Base” activity remains.

### 12.2 Vanilla fallback

The vanilla UI gets a minimal sources block when `assistant.citations` is present. It is intentionally simpler than React but preserves citation visibility while React remains opt-in.

### 12.3 Citation UX scope

M4 uses snippet cards. A document viewer, page anchors, and download links are deferred. The citation already carries enough metadata to add a viewer later without a contract change.

## 13. Security and privacy

- **Secrets:** database and Gemini credentials live in `.env`; `.env.example` has placeholders; compose reads environment variables; nothing is committed.
- **SQL injection:** all filters, k, and identifiers that can vary are parameterized; no string interpolation.
- **Path traversal:** manifest paths resolve under the repository root; extension allowlist; size and count limits.
- **ACL:** every retrieval call requires an explicit authenticated `RetrievalAccess` (tenant, principal, ACL tags) from a trusted boundary. Exact-tenant and ACL-intersection filters run before ranking in pgvector and in the FAISS/in-memory adapters. Missing, empty, or malformed document metadata is denied, never public. A restricted admin document tests that an employee-only context cannot retrieve it. CLI/local web use an explicit env identity; deployments plug in a trusted `access_resolver`. Authentication-provider integration remains M12 work.
- **Prompt injection:** retrieved text is untrusted. The system prompt delimits context and instructs the model to ignore instructions inside documents. Tools remain explicit; retrieved text cannot invoke them. The evaluator checks grounding.
- **PII:** synthetic corpus only; no real employee data. Existing demo employee names remain in the SQLite domain database.
- **HTML:** parsed to text; retrieved HTML is never rendered raw.
- **Citation spoofing:** citations are built from database rows, not model output. A model-invented chunk ID cannot create a UI source card.
- **DoS:** query length limit, k clamp, embedding timeout, and a per-turn retrieval-call cap.
- **Retention:** document versions are retained; old versions are `superseded`, not deleted. Conversation data remains in memory until M7.

## 14. Failure handling

| Failure | Behaviour |
| --- | --- |
| Postgres unavailable | Sanitized retrieval error; FAISS fallback only if explicitly enabled and the failure is transient; otherwise no citations and an unverified answer |
| Embedding timeout/rate limit | Bounded retry; then tool error; no partial vectors or partial index |
| Dimension/model mismatch | Startup/health check fails with an actionable message; no mixed-vector query |
| Missing/invalid access context | Web returns HTTP 401; KB tool returns a permission error; no retrieval occurs |
| Unauthorized/incomplete document metadata | Document is denied by every adapter; never treated as public |
| Fallback attempted for a non-transient failure | Never attempted; the classified authorization/configuration/schema/validation/programming error is returned |
| Empty retrieval | Tool success with zero hits and explicit no-evidence text; no fabricated claim |
| Duplicate ingestion | Idempotent no-op; report it |
| Corrupt/missing source | That document fails; other documents continue; ingestion exits nonzero and reports details |
| Migration failure | Transaction rollback; app refuses to start on an unsupported schema |
| HNSW index missing | Exact search still works; health warns; E-04 records the difference |
| KB answer without citations | Evaluator flags grounding; citation coverage metric catches it; UI shows no source panel |
| Restricted document leak | Retrieval test fails; release blocked |

## 15. Observability

- **Ingestion report (implemented):** `reports/ingestion/<run_id>.json` with
  manifest version, document/version/chunk counts, embedding tokens, duration,
  model/dimension/strategy, and errors. The offline report is committed.
- **Retrieval metadata (implemented):** the KB tool artifact carries backend, k,
  latency, hit count, top score, and zero-hit state; SSE tool events and the React
  tool card expose the friendly subset.
- **Dedicated retrieval log (not implemented):** a separate structured log with
  request/turn IDs and a filter hash remains a follow-up.
- **Health (partially implemented):** `PgVectorStore.health()` reports schema,
  migration, extension version, document/chunk counts, and up-to-date status.
  The public `/api/health` endpoint is not extended yet.
- **Experiments:** raw JSON under `reports/rag/`; results only enter
  `EXPERIMENTS.md` after a completed run.
- **LangSmith:** optional; annotate retrieval IDs/scores, not content.

## 16. Experiment plan

### 16.1 Common controls

- Corpus: `m4-corpus-v1`.
- Gold set: `rag-gold-v1` (30 cases).
- Same machine, model, filters, and k unless the variant changes them.
- Cache embeddings by content hash.
- Hard cap: 300,000 embedding tokens and 10 answer-generation turns.
- Abort on >10% provider errors or cap exhaustion; record a failed run, not a result.
- Report token usage and estimated cost.
- Small-corpus caveat: with roughly 100–300 chunks, index latency differences are indicative, not production benchmarks. Correctness and recall are the primary metrics.

### 16.2 E-04 — Retrieval baseline

**Question:** How well does dense retrieval perform on the VPN gold set, and which backend/index should M5 start from?

**Variants:**

1. FAISS rebuilt from the same 1536-dimensional chunks (fair reference).
2. pgvector exact search (no approximate index).
3. pgvector HNSW.
4. pgvector IVFFlat.

**Metrics:** recall@1/3/5/10, MRR, nDCG@5, context precision, p50/p95 latency, index size, zero-hit rate, restricted-document leakage (must be 0).

**Procedure:** ingest recursive chunks at 1536 dimensions; build indexes; run the 30 gold queries against each variant with the same query vectors; record raw hits.

**Decision:** choose the default backend/index for M5. Prefer HNSW if recall is within 1–2 points of exact and latency is acceptable; otherwise keep exact/FAISS and document why.

**Limitations:** synthetic corpus, 30 cases, one model, one machine; latency is not production-representative.

### 16.3 E-05 — Chunking

**Question:** Which chunking strategy preserves VPN procedures and citation quality best?

**Variants:** fixed 1,200; recursive 1,600/200; heading-aware; sentence-window; semantic optional.

**Metrics:** recall@5, MRR, context precision, citation accuracy (10 sampled answers), context tokens, ingestion time, failure cases (split procedures, page boundaries).

**Procedure:** ingest each strategy into an isolated schema with the same 1536-dimensional model; run the same 30 queries at k=5; no generation except the 10-turn citation audit.

**Decision:** choose the default strategy for M5. If recursive and heading-aware tie on recall, prefer heading-aware for procedure structure and explain the trade-off.

**Limitations:** character-based chunk sizes, synthetic content, optional semantic variant, small manual citation audit.

### 16.4 E-06 — Embeddings

**Question:** Does 1536-dimensional MRL preserve retrieval quality versus 768, and is 3072 worth the index complexity?

**Variants:** `gemini-embedding-2` at 768, 1536, and optional 3072 with `halfvec`.

**Metrics:** recall@5, MRR, storage bytes per chunk and index, query latency, embedding cost.

**Procedure:** same recursive chunks and gold set; re-embed each dimension; compare; no answer generation.

**Decision:** confirm 1536 as the default unless 768 is within tolerance and materially cheaper. If 3072 is not run, state the reason.

**Limitations:** one model, synthetic corpus, MRL dimensions are not independent models.

## 17. Test plan

### Unit (no network, no Postgres)

- manifest validation, duplicate IDs, path traversal, checksum;
- PDF page mapping, Markdown headings, HTML boilerplate removal;
- cleaning: repeated headers/footers, whitespace, empty documents;
- chunkers: size, overlap, section/page metadata, deterministic IDs;
- citation builder: dedupe, snippet truncation, score/rank;
- retriever protocol and fake backend: k clamping, strict access validation, tenant/ACL filters, zero hits;
- FAISS over-fetch, final authorized k, legacy-metadata denial, committed-index policy;
- pgvector SQL predicates before ordering/limiting and returned-row post-checks;
- transient-only fallback and re-authorization; non-transient failures never fall back;
- graph KB artifact verification, unauthorized-content suppression, and cross-turn access binding;
- error mapping for DB/embedding failures.

### Integration (Docker/Postgres, fake embeddings)

- migrations and schema version;
- insert/upsert idempotency, version supersede, old chunks retained;
- exact search, HNSW index existence, IVFFlat build;
- ACL filter and restricted-document exclusion;
- SQL tenant/ACL predicates before ranking and returned-row post-checks;
- dimension mismatch rejection;
- FAISS adapter citations from P0-1 metadata;
- health check.

### Contract

- SSE `final` includes citations;
- retrieval `tool` event includes citations and retrieval metadata;
- missing web access returns 401 and mismatched session access returns 403;
- error path has no fabricated citations or unauthorized content;
- vanilla UI ignores unknown fields; React renders citations;
- no secrets or raw prompts in payloads.

### Live (opt-in, capped)

- E-04/E-05/E-06 with real Gemini embeddings;
- 30 queries per variant; 10 citation-audit turns;
- skipped unless `RUN_LIVE_RAG_TESTS=1` and a key are present;
- no live tests in the default suite.

### Regression

- full suite remains green above the M3 baseline;
- CLI smoke;
- existing FAISS path works;
- React lint/build;
- secret scan clean.

## 18. Acceptance mapping

| Requirement | Status | Evidence |
| --- | --- | --- |
| M4-01 traditional RAG end to end | Done | `CONCEPTS.md` C1–C5 findings + this design |
| M4-02 multi-source ingestion | Done | PDF + Markdown + HTML ingestion report |
| M4-03 parsing/cleaning/metadata/versioning | Done | manifest, checksums, version tests, ingestion report |
| M4-04 multiple chunking strategies | Done (comparison blocked) | fixed/recursive/heading/sentence tests; E-05 blocked |
| M4-05 embedding comparison | Blocked | 1,536 candidate configured; E-06 blocked |
| M4-06 pgvector storage/indexing | Done | compose + migrations + integration tests |
| M4-07 similarity/top-k | Done (quality blocked) | retriever tests + offline smoke; E-04 blocked |
| M4-08 citations | Done | API contract v1.4 + UI tests + citation/evidence contract tests; live citation audit blocked |
| M4-09 gold set/recall | Provisional | 30-case `rag-gold-v1`; metrics tested; labels unreviewed; E-04 blocked |
| M4-10 FAISS fallback | Done | adapter tests + runtime flag; disabled by default, transient-only, re-authorized |
| P0-2 fail-closed retrieval authorization | Done | shared access contract; FAISS/pgvector/memory filters; graph/web boundary tests; HTTP 401/403 |
| M4-11 G4 review | Pending | evidence package |

## 19. Implementation sequence (approved and executed)

The owner approved the design on 2026-12-12. Steps 1–6 are implemented; step 7
(E-04/E-05/E-06) remains blocked on key rotation and step 8 (G4) awaits owner
review. Each phase landed with tests; the implementation commit is `4402783e`
plus the pgvector bootstrap fixes.

1. **Documentation and corpus:** design, manifest, synthetic documents, gold set.
2. **Database:** compose, migrations, schema checks, pgvector adapter, integration harness.
3. **Ingestion:** loaders, cleaning, sectioning, chunkers, embedding cache, ingestion CLI.
4. **Retrieval:** FAISS adapter, pgvector retriever, factory, citations, store health.
5. **Agent/API:** artifact-aware KB tool, tool-result citations, SSE contract v1.2.
6. **UI:** React citation rendering, vanilla source cards, browser smoke.
7. **Experiments:** E-04, E-05, E-06 — blocked until key rotation is confirmed.
8. **G4:** full regression, docs, evidence package; stop for review.

Each phase gets tests and a small local commit. Pushes happen at approved review gates; no M5 work starts before G4.

## 20. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Key rotation still unconfirmed | Keep live E-04/E-06 marked unverified/not run; use fake embeddings for pipeline tests |
| Gemini adapter does not honour 1536 dimensions | Preflight; fall back to native `langchain-google-genai` adapter; document the choice |
| pgvector HNSW 2,000-dimension limit | Use 1,536; use `halfvec` only for a 3,072 experiment |
| Tool artifact handling disrupts the graph | Keep the tool name/description; typed wrapper; regression tests |
| Small corpus makes index comparisons weak | Report correctness/recall first; label latency as indicative |
| Citation accuracy is hard to automate | Retrieval metrics + 10-turn manual audit; never claim more than measured |
| Scope creep into M5 techniques | Explicit non-goals; defer hybrid/rerank/agentic retrieval |
| Synthetic corpus is not representative | Label it; freeze the gold set; document the limitation |
| Docker/Postgres operational burden | Health checks, pinned image, migrations, setup docs |
| Restricted-document leakage | Exact-tenant/ACL filters before ranking, row post-checks, graph artifact verification, explicit tests; release blocker |

## 21. Owner decisions (resolved 2026-12-12)

1. **Key rotation:** not yet rotated. Live E-04/E-05/E-06 stay blocked and are
   marked unverified/not run. No live API call is permitted until the owner
   confirms rotation.
2. **Corpus topics:** approved as proposed (Windows/macOS/Linux setup, FAQ,
   access policy, ticket resolution notes, restricted admin runbook, and the
   existing PDF).
3. **Gold set:** 30 cases approved; labels remain provisional until owner review
   freezes `rag-gold-v1`.
4. **Default backend at G4:** FAISS remains the runtime default until G4;
   pgvector is opt-in and must pass E-04 before becoming the default.
5. **Dimension:** 1,536 is the candidate pgvector default, subject to E-06.
6. **Citation UX:** snippet cards only for M4; a document viewer is deferred.
7. **G1/G2:** deferred by the owner pending evidence review; they do not block
   the M4 implementation, but the gate record stays open.

## 22. What is explicitly deferred

- hybrid/BM25, reranking, query rewriting/decomposition, auto-merging, compression, GraphRAG/KAG, agentic RAG;
- durable messages, citations, checkpointer, approvals;
- authentication-provider integration, ACL administration, document upload UI;
- production deployment, backups, and disaster recovery;
- token-level streaming;
- a document viewer and page anchors;
- semantic chunking if budget or complexity makes it unsafe (documented in E-05).
