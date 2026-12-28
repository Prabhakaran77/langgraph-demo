# AI Agent Studio

The AI Agent Studio is an additive, separately navigable view in the NEXUS React UI.
It exposes real local runtime evidence for the existing LangGraph VPN support agent
without changing the Chat screen, `/api/chat`, `/api/session`, SSE event payloads, or
`CONTRACT_VERSION` (`1.4`).

## Principles

- **Evidence over mock data.** Every number is computed from the running process,
  local repository data, or an executed experiment. Unavailable capabilities are
  returned with `available: false` and an explicit `reason`.
- **Existing architecture first.** Studio uses FastAPI, the existing runtime graph,
  platform services, FAISS/pgvector adapters, LangChain/LangGraph callbacks, and the
  existing React/Vite app. No new Python or npm dependencies were added.
- **Fail-closed authorization.** Every route resolves the same `RetrievalAccess`
  context as Chat. Unauthenticated calls return `401`; admin-only surfaces return
  `403` for non-admin callers. Uploaded documents, traces, sessions, memory, and
  analytics are scoped to the caller's access fingerprint.
- **Bounded, redacted capture with no secret leakage.** Traces store node names,
  span timing, counts, token totals, statuses, and sanitized error types, plus
  access-scoped, length-bounded captures of the actual provider-visible prompt
  messages, tool arguments/outputs, retrieval context, and final response where the
  runtime exposes them. Sensitive tool arguments and credential-like values are
  redacted before storage; hidden chain-of-thought is never captured; Studio never
  returns environment secrets or API keys.
- **Process-local honesty.** Automatic chat traces, uploaded Studio documents, and
  metrics are process-local unless the existing SQLite session/checkpoint stores back
  them. The UI labels this explicitly.
- **Learning first, progressive disclosure.** The default UI is a spacious learning
  playground. Internal identifiers, model names, timestamps, timings, policy versions,
  backend flags, tenant/ACL metadata, and admin details stay behind closed
  `<details>` disclosures; each stage shows plain-language explanations and the real
  result of the action the learner took. No view fabricates a success state.

## Navigation and UI

`App.tsx` owns a small view state (`chat | studio`). The existing Chat hook stays
mounted so switching views does not lose the active conversation. `Sidebar.tsx` adds
**AI Agent Studio** as a separate navigation item; selecting a conversation or
starting a new conversation returns to Chat.

The Studio shell contains module navigation for:

1. RAG Studio
2. Agent Workflow Explorer
3. Tools Explorer
4. LLM Explorer
5. Memory & State Explorer
6. Security & Guardrails
7. Evaluation Lab
8. Execution Tracing & Debugging
9. Infrastructure & Deployment
10. Cost & Performance Analytics

Each view provides loading, empty, error, refresh, and unavailable states, and keeps
technical details in closed `<details>` disclosures so learners see behavior first and
raw configuration second. The production graph is rendered from backend-supplied
nodes/edges; the UI does not hardcode a fake topology.

The learner shell hides the active model name, environment, admin badges, counts,
permission metadata, timestamps, timings, and internal IDs from the default view. Chat
keeps its existing behavior, and the Chat header exposes a "Trace" toggle for the
execution panel.

### Appearance themes

The shell supports explicit **Light** and **Dark** themes. An accessible two-option
toggle is available in the sidebar footer ("Appearance"), the Chat header, and the
Studio header so the theme can be changed from either view. The active theme is applied
as `data-theme` plus `color-scheme` on the document root, persisted in
`localStorage` (`nexus.theme`), and synchronized across tabs. An early inline script in
`index.html` applies the stored theme before first paint to avoid a flash; dark remains
the default when no preference is stored. Palette and structural surface tokens live
in `src/index.css`, including the light overrides.

### Collapsible navigation

Both left navigation panels collapse independently into compact icon rails on
desktop, freeing workspace width while preserving the active conversation, selected
module, and all navigation actions:

- **Main sidebar** (`Sidebar.tsx`) uses a chevron control in its header. Expanded
  content is unchanged; when collapsed it becomes a `76px` rail that keeps new
  conversation, conversation icons, AI Agent Studio, Platform console, demo toggle,
  and a stacked Light/Dark theme toggle, with labels hidden until expanded.
- **Studio module navigation** (`StudioNav.tsx`) uses a chevron control next to the
  "Modules" heading. Expanded content is unchanged; when collapsed it becomes a `68px`
  rail with icons, active-module highlighting, and tooltips.
- Collapse states are owned by `App.tsx` through `usePersistentFlag` and stored
  independently under `nexus.sidebar.collapsed.v1` and
  `nexus.studio.nav.collapsed.v1`, surviving view switches and reloads.
- Controls expose `aria-label`, `aria-expanded`, `aria-controls`, `title` tooltips,
  and keyboard activation. Panel widths transition with the shared easing token;
  reduced-motion preferences disable motion.
- Collapsing is desktop-only: the main sidebar is an off-canvas drawer at
  `max-width: 1023px`, and the Studio nav switches to a horizontal scrollable strip
  at `max-width: 860px`, where the rail controls and collapsing are disabled while
  stored preferences remain untouched.

### Agent Inspector (inside AI Agent Chat)

The Chat header now exposes an **Inspector** toggle that opens a full-height,
resizable debug console next to the conversation while keeping normal chat simple.
Selecting **Inspect** on any completed assistant message loads that message's real
trace by its `trace_id` (falling back to the request/turn lookup for older messages).
The Inspector has eight tabs:

1. **Chat** — lists assistant messages in the active conversation and loads the
   selected message's actual trace; live SSE events remain visible before a stored
   trace is available.
2. **Knowledge Base** — `Documents`, `Chunks`, `Embeddings`, and `Vector DB`
   subviews. Uploaded documents are caller-scoped and manageable; shared/sample
   corpus documents are clearly separated and read-only. Document metadata, real
   PDF preview/download, ingestion lifecycle, version history, processing history,
   chunk explorer (search, section/strategy/page filters, pagination, char/token
   counts, metadata, neighbors, copy, PDF page jump), embedding explorer (provider,
   model, dimensions, timestamps, real stored vector values, compact preview and
   expandable full JSON), and the vector DB explorer (actual stored records plus
   real similarity search) are all read from backend APIs.
3. **Execution Trace** — runs lifecycle stages actually recorded for the turn
   (validation, message receipt, history load, routing, retrieval, context assembly,
   prompt construction, LLM invocation, tool calls, evaluation, response delivery),
   with status, timing, input/output summaries, metadata, errors, retries, live SSE
   events while running, routing decisions, and callback/span rows.
4. **Prompt** — provider-visible messages captured from the real LLM callback,
   grouped by call with role/label, char and token counts, generation parameters,
   response, tool calls, expandable/copyable sections, and explicit notes for
   anything not captured (for example tool schemas or hidden reasoning).
5. **Retrieval** — original and transformed/rewritten queries, plan, retrieval runs
   with backend/policy/filters/top-K metadata, per-chunk score/rerank/rank movement,
   included vs excluded selection, assembled context runs, and rerank records.
6. **Agent Workflow** — compiled LangGraph topology from `/api/studio/workflow` with
   the selected trace's actually executed nodes and transitions highlighted, plus the
   Tool Calling Inspector (actual calls with timestamps, sanitized args, status,
   output, errors, retries, retrieval metadata/citations; registered tool catalog).
7. **Memory** — caller-scoped sessions, conversation history, checkpoints, and
   application memory records, explicitly distinguished from KB documents and
   conversation history.
8. **Performance & Cost** — conversation-level trace summary/history from
   `/api/studio/inspector/performance` plus the selected trace's real token totals,
   context window/remaining context where configured, truncation/tokenizer
   availability notes, and clearly labeled estimated cost when pricing metadata
   exists.

Knowledge-base management is available for uploaded documents: upload supported
formats (`.md`, `.markdown`, `.html`, `.htm`, `.txt`, `.pdf`), reprocess
(rechunk, re-embed, rechunk+re-embed, re-index), replace content, roll back to a
prior version, and delete. Destructive actions require explicit confirmation.
Reprocessing builds a new immutable version snapshot first; the previous active
version remains working until the new pipeline commits successfully, and failures
record the failed stage/history while preserving the active version. Incompatible
embedding model/dimension combinations fail closed instead of mixing vector spaces.
Version history compares counts/configuration/chunk IDs and supports rollback by
creating a new restored active version.

## Backend package layout

```
support_agent/studio/
  __init__.py
  traces.py          # bounded scoped trace store + LangChain callback + turn recorder
  rag_lab.py         # uploads, chunk experiments, embeddings, vector inspection, retrieval
  inspector_kb.py    # versioned KB management, reprocess/replace/rollback/delete, explorers
  workflow.py        # actual compiled graph extraction + state schema
  tools.py           # tool registry catalog + trace usage
  llm.py             # providers, routing, cache, budgets, vLLM
  memory.py          # caller-scoped sessions, state, checkpoints, memory records
  security.py        # guardrails, inspection, admin approvals/audit
  evaluation.py      # real datasets + evaluation report/run
  infrastructure.py  # runtime health + repo deployment artifacts
  analytics.py       # caller-scoped trace analytics + admin platform metrics
  service.py         # StudioService composition and FastAPI route registration
```

### Trace integration

`_stream_turn()` in `support_agent/web.py` accepts an optional keyword-only `trace`
recorder. Chat routes create a recorder bound to the resolved access fingerprint and
pass a callback handler in `run_config(...).callbacks`. The callback captures graph
node/LLM/tool spans; streamed node updates provide a fallback record even when a
scripted test LLM emits no model callbacks. A `trace_id` is added additively to
assistant public projections and terminal SSE payloads (`final`, `approval_required`,
`error`) so the Inspector can load the exact trace; existing fields and event shapes
are preserved. Recorder failures are swallowed so observability can never break Chat.

## Studio API

All routes live under `/api/studio` and require authentication plus access-context
scoping. Writes and retrieval/inspection calls are rate limited.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/studio/overview` | Compact capability/data-source summary |
| GET | `/api/studio/rag` | Accessible corpus + uploaded documents, backend and embedding availability (including local Ollama status) |
| POST | `/api/studio/rag/documents` | Upload document JSON (`filename`, `content` or `content_base64`); parses and extracts text only |
| POST | `/api/studio/rag/documents/batch` | Ingest a folder (up to 20 files / 10 MB) with per-file extraction results and independent failures |
| POST | `/api/studio/rag/chunking/run` | Run real chunking strategy comparison on a caller-owned upload and persist the first successful strategy as its active chunks |
| GET | `/api/studio/rag/documents/{document_id}` | Parsed blocks, sections, normalization report, lifecycle, PDF page diagnostics; `text_limit` controls block text length |
| POST | `/api/studio/rag/embedding/compare` | Measured embedding candidate comparison with actual vector values; with `document_id`, persists workflow embeddings and per-chunk session vectors |
| GET | `/api/studio/rag/embedding/models` | Discover embedding providers/models; availability requires a real probe |
| POST | `/api/studio/rag/embedding/test` | Test one provider/model with a real embedding request |
| POST | `/api/studio/rag/embedding/tokenize` | Inspect real tokenizer output where the provider exposes it |
| POST | `/api/studio/rag/embedding/token-representations` | Inspect token-level hidden states where the model exposes them |
| POST | `/api/studio/rag/embedding/generate` | Embed this document's active chunks, validate vectors, and persist them in the caller's pgvector upload collection |
| POST | `/api/studio/rag/embedding/compare-models` | Compare several models on one chunk without mixing vector spaces |
| POST | `/api/studio/rag/embedding/similarity` | Real pairwise cosine similarity for one model |
| POST | `/api/studio/rag/embedding/influence` | Removal-perturbation word influence for one model |
| POST | `/api/studio/rag/embedding/ollama/pull` | Start an Ollama model pull job (optional local provider) |
| GET | `/api/studio/rag/embedding/ollama/pull/{job_id}` | Poll real Ollama pull progress |
| GET | `/api/studio/rag/vector-store` | Inspect the caller's persisted pgvector upload records plus read-only shared FAISS/pgvector state with ACL checks |
| GET | `/api/studio/rag/vector-db` | Vector Database Playground overview: actual pgvector schema, tables, columns, indexes, configuration, scoped documents and experiments |
| GET | `/api/studio/rag/vector-db/records` | Scoped upload vector records with full values and metadata |
| GET | `/api/studio/rag/vector-db/tables` | Authorized playground tables with schema, type and exact scoped row counts |
| GET | `/api/studio/rag/vector-db/tables/{table_name}` | Columns, primary/foreign keys, indexes and exact/estimated statistics |
| GET | `/api/studio/rag/vector-db/tables/{table_name}/records` | Paginated, sorted, filtered and searched access-scoped records |
| GET | `/api/studio/rag/vector-db/tables/{table_name}/records/{row_id}` | One access-scoped row with all stored field values |
| POST | `/api/studio/rag/vector-db/search` | Embed a query with the stored model and run metric-aware pgvector similarity search |
| POST | `/api/studio/rag/vector-db/sql` | Validate and run one read-only SELECT against scoped temporary vector tables |
| POST | `/api/studio/rag/vector-db/compare` | Compare two scoped records and compute cosine, L2, inner-product and delta metrics |
| GET/POST | `/api/studio/rag/vector-db/experiments` | List or create isolated experiment records |
| PATCH/DELETE | `/api/studio/rag/vector-db/experiments/{experiment_id}` | Update or delete one isolated experiment |
| POST | `/api/studio/rag/vector-db/experiments/reset` | Delete all isolated experiments for the caller |
| POST | `/api/studio/rag/retrieval/query` | Real retrieval query + advanced technique execution; `document_id` restricts results to one upload or shared-corpus document |
| POST | `/api/studio/rag/session/clear` | Clear only this caller's RAG learning session (including persisted upload vectors); `DELETE /api/studio/rag/session` is an alias |
| GET | `/api/studio/experiments` | Caller-scoped saved experiments; optional `kind` and `document_id` filters |
| POST | `/api/studio/experiments` | Save an experiment configuration + measured metrics |
| GET | `/api/studio/experiments/compare` | Compare two caller-owned experiments and flag stale stages |
| GET | `/api/studio/experiments/{experiment_id}` | Caller-owned experiment detail (404 otherwise) |
| DELETE | `/api/studio/experiments/{experiment_id}` | Delete a caller-owned experiment |
| GET | `/api/studio/workflow` | Actual compiled graph nodes/edges/routes and state schema |
| GET | `/api/studio/tools` | Tool registry + trace-derived usage |
| GET | `/api/studio/llm` | Active model, providers, router, cache, budgets, usage |
| GET | `/api/studio/memory/sessions` | Caller-scoped sessions |
| GET | `/api/studio/memory/sessions/{session_id}` | Caller-owned session state/history summary |
| GET | `/api/studio/memory/sessions/{session_id}/checkpoints` | Real checkpoint metadata/history |
| GET | `/api/studio/memory/records` | Caller-scoped memory list/search |
| GET | `/api/studio/security` | Policies, permission matrix, admin-gated approvals/audit |
| POST | `/api/studio/security/inspect` | Run the real guardrail pipeline on supplied text |
| GET | `/api/studio/evaluation/datasets` | Actual dataset inventory and case previews |
| GET | `/api/studio/evaluation/report` | Evaluation report at requested `k` |
| POST | `/api/studio/evaluation/run` | Execute evaluation and return measured report + timing |
| GET | `/api/studio/traces` | Caller-scoped trace summaries; supports `session_id`, `limit`, and `offset` pagination |
| GET | `/api/studio/traces/{trace_id}` | Caller-scoped trace detail including lifecycle `stages`, `routing`, `tools`, `prompt`, `tokens`, `graph_path`, and `cost` (404 if not owned/unknown) |
| GET | `/api/studio/inspector/kb` | Knowledge Base overview: caller-scoped uploads with versions/history plus read-only shared/sample corpus; optional `search` |
| GET | `/api/studio/inspector/kb/embeddings` | Actual embedding/indexing overview per document with provider/model/dimensions/counts and shared-corpus unavailable note |
| GET | `/api/studio/inspector/kb/documents/{document_id}/file` | Authorized real file bytes for preview/download (PDF page anchor in UI; shared corpus and caller uploads only) |
| GET | `/api/studio/inspector/kb/documents/{document_id}/history` | Immutable version snapshots and full staged processing history |
| GET | `/api/studio/inspector/kb/documents/{document_id}/chunks` | Chunk Explorer with `search`, `section`, `page_number`, `strategy`, `page`, `page_size` filters and pagination |
| GET | `/api/studio/inspector/kb/documents/{document_id}/chunks/{chunk_id}` | Single chunk detail with metadata and neighbors |
| GET | `/api/studio/inspector/kb/documents/{document_id}/embeddings` | Real stored vector records for a document; `include_values=false` omits vector arrays |
| GET | `/api/studio/inspector/kb/documents/{document_id}/versions/compare?left=&right=` | Compare counts, config fields, and chunk-ID sets between two versions |
| POST | `/api/studio/inspector/kb/documents/{document_id}/reprocess` | Staged rechunk / re-embed / rechunk+re-embed / re-index with new version, atomic commit, failure preservation |
| POST | `/api/studio/inspector/kb/documents/{document_id}/replace` | Replace uploaded document content/filename in a new version; requires `confirm: true` |
| POST | `/api/studio/inspector/kb/documents/{document_id}/rollback` | Create a new active version restored from a prior snapshot |
| DELETE | `/api/studio/inspector/kb/documents/{document_id}?confirm=true` | Delete caller-owned document, versions, chunks, vectors, pgvector rows, and temp files; shared corpus rejected |
| GET | `/api/studio/inspector/performance` | Conversation/caller-level trace performance summary and history; optional `session_id` and `limit` |
| GET | `/api/studio/infrastructure` | Runtime status, topology, and repository artifacts |
| GET | `/api/studio/analytics` | Caller trace metrics + admin-gated platform cost/metrics |

## RAG Studio behavior

- **Corpus documents** come from `corpus/manifest.yaml` and are filtered per document
  using `authorize_document(DocumentAccess(...), access)`. Only the manifest's
  `active_documents` subset participates in the active knowledge base; inactive
  entries remain inventory for experiments but are not ingested or retrieved.
- **Uploads start extraction-only in RAG Studio.** Uploads accept Markdown, HTML,
  plain text, or base64 PDF up to 2 MB. They are parsed with the existing loader
  logic, stored process-locally under the caller's access fingerprint, and given
  caller tenant/ACL metadata. Other callers cannot list or retrieve them. A new
  upload lifecycle stops at `received → parsed → stored`: `chunk_count=0`,
  `token_estimate=0`, `chunks=[]`, `chunking.status=not_run`,
  `embedding.status=not_run`, and `indexing.backend=none`/`vector_store=none`.
  Extracted character and token estimates are reported instead. A folder (or
  multi-file) upload posts every file to `/api/studio/rag/documents/batch`; each
  file is processed independently, so one failure does not abort the folder.
  Chunk generation in RAG Studio happens only in Stage 2 or through explicit
  chunking. The Agent Inspector adds versioned management on top of the same
  caller-owned uploads: staged reprocess/re-embed/re-index, replace, rollback, and
  delete always create new version snapshots and preserve the previous active
  version until the pipeline commits successfully. Shared corpus documents remain
  read-only and reject mutation.
- **Each stage owns its output.** Stage 2 (`chunking/run`) is the only place
  uploads are chunked: it persists the first successful strategy's chunks and
  config on the caller-owned upload, resets downstream workflow embeddings and
  session vectors, and reports `persisted` (`active_strategy`, `chunk_count`,
  `chunk_config`, `chunks_updated_at`, `downstream_invalidated`). Shared corpus
  documents are read-only reference material and are rejected with 422. Stage 3
  (`embedding/generate` with `document_id`) requires a caller-owned upload with
  active chunks, embeds them with the selected provider and model, validates
  every vector, and persists per-chunk upload vectors in PostgreSQL + pgvector
  (`upload_vectors`) with model identity and dimensions when `DATABASE_URL` is
  configured. The shared corpus FAISS/pgvector index is never modified by this
  workflow. Without a configured database the UI explicitly labels vectors as
  temporary process memory.
- **RAG Studio layout** is a guided six-stage stepper: Upload → Chunking →
  Embeddings → Vector storage → Retrieval → Compare. Only the active stage is
  rendered; every stage shows only its own inputs, controls, and output. Each
  step reports `Current`, `Completed`, `Available`, or `Waiting`, and stages
  whose prerequisites are missing are disabled with the reason. A shared
  active-document context flows through the stages; changing an earlier stage
  invalidates downstream results (a Stage 2 config change blocks
  embeddings/vector storage/retrieval until the next successful run; a Stage 3
  vector-size change blocks vector storage). The header exposes **Start fresh**,
  which asks for confirmation and then clears this caller's RAG session. The RAG
  settings card and corpus inventory are not shown in the learner view.
- **RAG Reranking comparison panel:** when the retrieval response includes
  `result.rerank`, RAG Studio renders the initial retrieval candidates with their
  original rank and score, the final reranked results with their new rank and
  score, per-chunk rank movement, the reranker model name and strategy,
  `fallback_used`, `fallback_reason`, `proxy`, candidate count, and final result
  count. A genuine `cross_encoder` run without fallback is labeled as such;
  lexical proxy/fallback execution is labeled explicitly. Missing backend fields
  are shown as "Not reported" instead of fabricated values. The Agent Inspector
  and Execution Stages reuse the same panel for captured rerank records.
- **Document inspection** re-runs the real loader and returns structured blocks
  with page/section/char/token counts, the section inventory, and a
  normalization report (including the original text sample for text uploads next
  to the normalized blocks). `text_limit` raises the per-block text cap up to
  20,000 characters under a 200,000-character total budget. For PDFs it also
  returns per-page diagnostics (raw vs cleaned characters, kept vs removed lines,
  and the removed running headers/footers/page numbers) so nothing is silently
  dropped. Stage 1 uses this only for a simple extracted-text preview; it does not
  render chunks, lifecycle, embedding, indexing, or technical metadata. Those
  concerns belong to later stages.
- **Chunking strategies** preserve existing `recursive`, `heading`, and
  `sentence` behavior. `fixed` is now document-level: windows of the configured size
  run across page/section boundaries (they no longer restart per block), the
  configured overlap is honored, and every chunk records its character span,
  overlap with the previous chunk, and page/section provenance. The final chunk is
  the remainder and may be shorter than the configured size. `boundary_policy` can
  explicitly select `page_aware` mode instead, which restarts windows at each block
  (short pages intentionally yield short chunks) and records block-relative offsets.
  Every implemented strategy has a dynamic explanation that reflects the current
  size, overlap, and boundary mode: fixed, recursive, sentence, heading, structure,
  sliding window, embedding-similarity probe, and parent–child. Chunks are shown as
  clickable visual boxes with actual text and provenance, and strategy results can be
  switched or compared. Chunking runs only when the learner explicitly executes it:
  the UI validates a positive chunk size and `0 ≤ overlap < size`, always sends the
  resolved values (plus the boundary policy for `fixed`), and shows only the current
  document's run result. Editing the strategy or parameters after a run clears that
  displayed result and marks downstream stages stale until a successful run saves
  new active chunks. Additive strategies are:
  - `structure`: one chunk per structural section/block, recursive split only when a
    block exceeds the size limit;
  - `sliding_window`: deterministic overlapping character windows with clean-boundary
    preference after 65% of the window;
  - `semantic` and `semantic_embedding`: embedding-based sentence boundary splitting
    using the configured embedding provider when explicitly configured; without one,
    the deterministic offline hash probe is used and labeled in chunk metadata
    (`semantic_fallback_used=true`, `semantic_fallback_reason`);
  - `parent_child`: parent context windows with child chunks and parent metadata.
  An injected or explicitly configured semantic provider failure is reported as an
  error for that strategy rather than silently producing fake-hash chunks.
- **Embedding lab** discovers real providers and models. Gemini availability is
  reported only after an actual embedding probe (a known model name is not
  enough), and live calls require `ALLOW_LIVE_PROVIDER_CALLS=1` plus
  credentials. Local Ollama is discovered at `OLLAMA_BASE_URL`
  (default `http://127.0.0.1:11434`); installed models are shown only after
  `/api/show` capability metadata and a real embedding probe succeed, and the
  model's output dimension is verified against the response (and reported
  model metadata when available). When a verified Ollama model is available,
  the selector automatically prefers it; the deterministic hash probe moves
  under **Advanced: Offline Test Embedding (Non-semantic)** and is never used
  as a fallback for a failed real call. Gemini configuration is
  model-specific: `gemini-embedding-2` receives retrieval task instructions in
  the prompt (document title/text for chunks, a search task for queries) and no
  `task_type`, while `gemini-embedding-001` uses
  `RETRIEVAL_DOCUMENT`/`RETRIEVAL_QUERY`. `output_dimensionality` is explicit and
  actual dimensions are read from the response. The offline probe is available
  only when explicitly selected and is never a fallback for a failed real call.
  Malformed or non-finite vectors fail closed. Stage 3 embeds the active chunks
  of the current session document and persists the resulting session vectors;
  upload retrieval embeds the query with that same stored model and dimensions,
  validates model identity and vector dimensions before searching, and fails
  explicitly (never falling back to BM25 or fake-hash) if the stored model call
  fails. Uploads without real stored vectors, including fake-hash session
  vectors, remain explicitly labeled BM25 keyword search.
  The learner view also includes a separate **Offline Hashing – Learn How Text
  Becomes Numbers** option that explains hashing, maps actual non-zero vector
  positions, and lets users hash their own text. Model-processing and pooling
  explanations are labelled as conceptual illustrations, not observed
  internals.
- **Visual learning** uses one reusable `ConceptPlayer` with three modes:
  **Watch** (step controls, no autoplay), **Explore** (deterministic browser
  simulations with adjustable parameters), and **Experiment** (real backend or
  current workflow data). It is currently **disabled by default** behind
  `VITE_VISUAL_LEARNING`; set `VITE_VISUAL_LEARNING=1` at dev/build time to
  enable it. The offline hash learning panel and offline model option are
  separately disabled by default behind `VITE_OFFLINE_HASHING`. Implemented
  concepts: RAG end to end (Upload stage), Chunking and overlap (Stage 2), Text
  becomes a vector (Stage 3), and Vector storage / nearest-neighbour search
  (Stage 4). Simulations are labelled and never
  presented as backend results; the Experiment tabs use stored document,
  vector-store, or real hash-endpoint output. Animations use CSS transitions,
  honour `prefers-reduced-motion`, and keep advanced values behind disclosures.
  Remaining concepts from the learning catalogue (BM25, hybrid RRF, reranking,
  KV cache, CAG, GraphRAG, agents/tool calling, LangGraph,
  memory/checkpointing, LLM inference) are mapped to the same player for the
  next increments rather than a separate learning application.
- **Vector store inspection** returns a `session` section separate from the shared
  `faiss`/`pgvector` sections: RAG Studio upload vectors are read from the caller's
  `upload_vectors` pgvector records (scoped by access fingerprint, tenant, and
  ACL) with document/chunk text, page, section, model, dimensions, owner,
  session, and timestamps. The chat Inspector is a separate **agent runtime**
  scope: its Knowledge Base, Embeddings and Vector DB views read only the
  configured agent index (FAISS or the pgvector corpus tables) and explicitly
  exclude RAG Studio upload vectors and experiments. When PostgreSQL is
  unavailable each surface labels process-memory records as temporary instead
  of pretending they are persistent. Shared FAISS metadata/docstore records are
  still filtered by document authorization; for up to the first five authorized
  records the stored vector values are reconstructed (12-value previews
  otherwise), and unauthorized records and vectors are never returned. The
  learner view shows summary cards and the current document's persisted records
  first; shared/system FAISS and pgvector corpus records live in a clearly
  labelled, collapsed read-only reference disclosure. Index internals, schema
  names, ACL/tenant metadata, IDs, and policy versions stay in closed
  `<details>` disclosures.
- **Vector Database Playground** (Vector Storage stage) is a six-tab experience:
  Overview, Database Explorer, Similarity Search, SQL Playground, Vector
  Comparison, and Experiments. Database Explorer adds a pgAdmin-style table
  browser: the backend introspects only allowlisted, access-scoped vector tables
  (never system catalogs or shared corpus tables), groups them by schema, and
  exposes Records, Columns/Schema, Indexes, and Statistics tabs. Records support
  pagination, page size, sorting, column filters, text search, sticky headers,
  independent scrolling, row detail, and summarized vector columns with full
  values behind a disclosure. The playground also reads real PostgreSQL +
  pgvector records, embeds custom queries with the stored document model,
  supports cosine / L2 / inner-product ranking, compares two records, and runs
  CRUD only on the isolated `vector_experiments` table. The SQL tab accepts one
  validated SELECT against temporary tables containing only the caller's rows,
  inside a read-only transaction with a statement timeout; destructive keywords,
  schema-qualified names, system catalogs and multiple statements are rejected.
  Uploaded-document records are never modified by experiments, and all
  operations are scoped by access fingerprint, tenant, and ACL.
- **Retrieval Playground** searches either the current session document
  (`source=uploads` plus `document_id`) or the shared knowledge base
  (`source=configured`). The response always includes a `scope` object
  (`document_id`, `kind`, `title`, `restricted`) and results are filtered to that
  scope. Upload-scoped retrieval uses the document's stored upload vectors
  when they exist: the query is embedded with the exact provider, model, and
  dimensions recorded with those vectors (`pgvector-upload` for persisted
  records, `uploads-semantic` for in-memory records), and any model or
  dimension mismatch fails closed instead of mixing vector spaces. Without
  stored real vectors it falls back to BM25 lexical search
  (`uploads-bm25`) with an honest note. The offline hash probe stays lexical.
  Techniques use existing modules: basic search, query rewrite, decomposition,
  BM25 hybrid fusion, lexical reranking, and the advanced RAG pipeline.
  Responses include hits/citations, latency, backend, candidate/denied counts,
  fallback flags, stage metadata, notes, and policy version. The learner view
  shows a simple query form with top-k, scope, and technique choices, clears
  stale results whenever the scope/query/technique changes, displays clickable
  result cards with provenance, reports what actually ran (including rewritten
  queries or sub-queries), and explains each backend's score formula.
  Query-embedding previews are only produced when safe (a deterministic fake
  embedder or a recorded session-model preview); otherwise the response explains
  why the embedding is not observable instead of triggering a live provider
  call.
- **Experiments** are stored in the existing SQLite database and scoped by access
  fingerprint; the list supports `kind` and `document_id` filters, and the Compare
  stage requests only the current document's runs. Comparing two runs flags
  changed stages and marks downstream artifacts stale: chunking →
  embedding/index/retrieval; embedding → index/retrieval; vector store →
  index/retrieval; retrieval-only changes → retrieval.
- **Start fresh / clear session** calls `clear_session` for the caller's access
  fingerprint. It removes that caller's uploads, extracted documents, chunks,
  embeddings, persisted upload vectors, owned temp files, retrieval-derived
  artifacts, and saved experiments. Shared/system corpus documents (including
  seeded demo documents) and other callers' uploads, vectors, and experiments are
  preserved.
  The report is fail-closed: `cleared` is true only when every removal succeeded;
  on failure the API returns HTTP 500 with `cleared:false`, sanitized `errors`, and
  `removed`/`preserved` counts, and the UI shows the error instead of a success
  message. After a successful clear the workspace remounts at Stage 1 with empty
  results.

## Execution transparency

The chat workspace exposes a toggleable **Inspector** panel next to the conversation.
Normal chat remains unchanged and simple; the panel is optional and driven by real
`/api/chat` SSE events and stored backend traces, normalized in
`frontend/src/lib/execution.ts`:

- Live events arrive in order (`assistant_start`, `status`, `plan`, `tool`,
  `evaluation`, `correction`, `approval_required`, `final`, `error`) with sequence,
  timestamp, request/turn ids, status, and a bounded structured payload.
- Each chat turn creates a unique trace with a `trace_id`; terminal SSE events and
  the assistant projection include it additively so the client loads the exact trace
  via `/api/studio/traces/{trace_id}`. Selecting a prior assistant message uses the
  same trace ID to reload its execution in the Inspector. Older traces without a
  direct ID still fall back to matching request/turn IDs.
- `TraceRecorder` records actual lifecycle stages as they run: message received,
  validation/normalization, history load, routing decisions, retrieval decision,
  query transform, retrieval, ranking/filtering, context assembly, prompt
  construction, LLM invocation, tool calls, agent graph nodes/loops, evaluation,
  response generation, and delivery. Each stage stores status, start/end/duration,
  bounded input/output summaries, metadata, errors, and retry counts.
- Captured spans record node routing (`route_from`), changed state keys/shapes, LLM
  model/prompt counts/roles/tool counts/token usage, and tool retrieval metadata with
  citation provenance (document/page/section/chunk ids).
- Trace detail carries a bounded, access-scoped debug capture: original and
  retrieval queries; every returned chunk with document/chunk id, version, page,
  section, score, backend, rerank/rank movement, selection (included/excluded), and
  content; assembled context and order; actual captured provider-visible prompt
  sections per LLM call (with generation parameters, response, and tool calls);
  per-call and total token usage; LangGraph executed nodes/transitions; tool calls
  with sanitized args/outputs/errors/retries; every evaluation attempt with scores,
  failed checks, rejection feedback, and correction instructions; and the final
  answer with source citations and `[S#]` marker mapping.
- Routing decisions record whether each came from a deterministic rule, LLM
  classifier, tool policy, or LangGraph conditional edge, what was selected, and
  metadata. When the runtime does not provide a reason, the trace says
  `reason_available: false` and the UI shows it as unavailable instead of inventing
  model reasoning.
- Prompt sections are marked actual-captured vs reconstructed and labelled with
  their source; context-window limit, remaining tokens, tokenizer/token-ID
  availability, and truncation decisions are derived from real configuration or
  reported as unavailable with a reason. Cost is computed only from configured model
  pricing and actual reported token totals and is always labelled estimated; when
  pricing is missing it is `unavailable`.
- Credentials, credential-like values, and sensitive tool arguments are redacted
  before capture, captured text is length-bounded, and hidden chain-of-thought is
  never stored. Fields the backend does not expose are shown as **Not captured**
  rather than fabricated.
- The Inspector shows structured, searchable/filterable, scrollable and expandable
  data for each live event, trace stage, prompt section, chunk, vector JSON, and
  span. Traces are process-local and bounded (`MAX_TRACES=250`) with API-level
  pagination (`limit`/`offset`/`session_id`); completed runs can be revisited after
  a page refresh while the backend process keeps running.

## Honest limitations

- Live Gemini provider calls require `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) and
  explicit `ALLOW_LIVE_PROVIDER_CALLS=1`; without them Studio shows the actual
  blocked/unavailable reason instead of simulated numbers. Other live LLM
  completion benchmarks, LangSmith export, external MCP servers, and GPU/vLLM
  serving also require credentials/infrastructure not present in offline runs.
- Local Ollama embeddings require a running Ollama server and a pulled embedding
  model (`ollama pull nomic-embed-text`). In an environment without Ollama the
  UI reports it as unreachable with setup guidance and allows refreshing
  discovery after installation; unit tests cover the HTTP contract with mocked
  transport. M4 ingestion probes the real model dimension and fails explicitly
  if it conflicts with `EMBEDDING_DIM` / the pgvector schema. The offline
  fake-hash provider remains a hashing probe, not a semantic embedding model.
- Automatic traces and uploaded documents are process-local and reset on restart.
  Durable sessions, checkpoints, approvals, audit, memory, and jobs remain backed by
  their existing SQLite stores.
- Trace prompt, assistant/user message, tool argument/output, and retrieved-chunk
  captures are bounded and redacted, stored only in the process-local access-scoped
  trace store, and only returned to the same caller scope. Hidden reasoning is never
  captured; exact token IDs/tokenizer internals are unavailable unless a provider
  exposes them; pricing metadata may be absent (cost then unavailable). Retention is
  bounded by the trace-store cap and restart resets; configurable long-term trace
  retention is not implemented.
- Knowledge-base uploads, version snapshots, and processing history are process-local
  unless their vectors are persisted to PostgreSQL/pgvector (`DATABASE_URL` set).
  Version rollback creates a new active restored version instead of mutating history,
  and shared/sample corpus documents are read-only. Upload replacement accepts
  Markdown/HTML/plain text content through the JSON API (binary PDF replacement uses
  the shared loader path only where supported).
- The offline test embedding is deterministic plumbing validation, not a
  semantic-quality benchmark.
- The Studio does not add authentication bypasses, cross-user dashboards, or a new
  data store.

## Verification

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check support_agent tests
cd frontend && npm test && npm run lint && npm run build
```

Dedicated tests:

- `tests/test_chunking_fixed.py` — fixed-size windows, final partial chunk, zero and
  non-zero overlap, overlap boundaries, short/empty documents, Unicode, page metadata,
  and the real VPN PDF.
- `tests/test_studio_rag.py` — chunk extensions, upload parsing, embedding
  comparison (including Ollama provider/status and full vector values), FAISS
  authorization-filtered vector reconstruction, retrieval scoping, and the full
  upload → chunk → embedding → vector → retrieval flow.
- `tests/test_studio_experiments.py` — experiment persistence, caller isolation,
  validation, and downstream-staleness comparison.
- `tests/test_studio.py` — Studio API, auth/admin boundaries, workflow/tools/LLM,
  memory/checkpoint scoping, security, evaluation, infrastructure, analytics.
- `tests/test_studio_traces.py` — real chat turn trace capture, privacy, scoping,
  approval/error paths, lifecycle stages, routing/prompt/token/graph/cost derivation.
- `tests/test_studio_inspector.py` — Inspector KB auth/scoping/cross-user isolation,
  upload vs shared corpus separation, file preview/download, chunk explorer and
  neighbors, real embedding/vector records, reprocess versions/rechunk/reembed/
  reindex/rollback, failed reprocess preservation, replace/delete confirmation,
  version compare, trace prompt/token/graph/cost derivation, and unavailable pricing.
- `frontend/src/api/studio.test.ts` and `frontend/src/lib/studio.test.ts` — API client
  and graph/format helpers.
- Frontend static-render/component suites:
  `RagLearningLabs.test.ts` (strategy explanations, chunks, embedding candidates,
  vector store session records, retrieval results/scores and scopes,
  extraction-only document inspector, evaluation report),
  `ModuleViews.test.ts` (progressive-disclosure checks for the nine module views),
  `RagStudioView.overview.test.ts` (six-stage gating/invalidation via
  `resolveRagStages`, Stage 1 extraction-only view, strict single-stage rendering),
  `StudioConfirmDialog.test.ts` (accessible Start fresh confirmation, busy and
  failure states), `ChunkingPlayground.test.ts`, `RagStudioView.test.ts`, and
  `Inspector.test.ts` (Inspector tabs/static rendering, lifecycle stages, routing,
  actual prompt sections/copy controls, retrieval ranking/inclusion/context,
  workflow/tool calls, message trace picker, token/cost/unavailable notices, and
  `trace_id` normalization).
- `frontend/src/lib/theme.test.ts` and `frontend/src/components/ThemeToggle.test.ts` —
  theme normalization, bootstrap/storage behavior, document application, and
  light/dark option rendering.
- `frontend/src/lib/layout.test.ts`, `frontend/src/components/Sidebar.test.ts`, and
  `frontend/src/components/studio/StudioNav.test.ts` — independent sidebar/Studio nav
  persistence keys and storage fallbacks, collapsed rail controls and labels, active
  module preservation, tooltips, and collapse/expand accessibility attributes.
