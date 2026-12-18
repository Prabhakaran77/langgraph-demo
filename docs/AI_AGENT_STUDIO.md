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
- **No prompt/secret leakage.** Traces store node names, span timing, counts, token
  totals, statuses, and sanitized error types. They never store raw prompts, model
  messages, tool arguments, credentials, or raw exception text. Studio never returns
  environment secrets or API keys.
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

## Backend package layout

```
support_agent/studio/
  __init__.py
  traces.py          # bounded scoped trace store + LangChain callback + turn recorder
  rag_lab.py         # uploads, chunk experiments, embeddings, vector inspection, retrieval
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
scripted test LLM emits no model callbacks. The SSE generator and payloads are
unchanged. Recorder failures are swallowed so observability can never break Chat.

## Studio API

All routes live under `/api/studio` and require authentication plus access-context
scoping. Writes and retrieval/inspection calls are rate limited.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/studio/overview` | Compact capability/data-source summary |
| GET | `/api/studio/rag` | Accessible corpus + uploaded documents, backend and embedding availability (including local Ollama status) |
| POST | `/api/studio/rag/documents` | Upload document JSON (`filename`, `content` or `content_base64`) |
| POST | `/api/studio/rag/documents/batch` | Ingest a folder (up to 20 files / 10 MB) with per-file lifecycle and independent failures |
| POST | `/api/studio/rag/chunking/run` | Run real chunking strategy comparison on a document |
| GET | `/api/studio/rag/documents/{document_id}` | Parsed blocks, sections, normalization report, lifecycle, chunks, PDF page diagnostics; `text_limit` controls block text length |
| POST | `/api/studio/rag/embedding/compare` | Measured embedding candidate comparison with actual vector values |
| GET | `/api/studio/rag/vector-store` | Inspect configured FAISS/pgvector/upload state with ACL checks, including authorized FAISS vector values |
| POST | `/api/studio/rag/retrieval/query` | Real retrieval query + advanced technique execution |
| GET | `/api/studio/experiments` | Caller-scoped saved experiments |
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
| GET | `/api/studio/traces` | Caller-scoped trace summaries |
| GET | `/api/studio/traces/{trace_id}` | Caller-scoped trace detail (404 if not owned/unknown) |
| GET | `/api/studio/infrastructure` | Runtime status, topology, and repository artifacts |
| GET | `/api/studio/analytics` | Caller trace metrics + admin-gated platform cost/metrics |

## RAG Studio behavior

- **Corpus documents** come from `corpus/manifest.yaml` and are filtered per document
  using `authorize_document(DocumentAccess(...), access)`.
- **Uploads** accept Markdown, HTML, plain text, or base64 PDF up to 2 MB. They are
  parsed with the existing loader logic, stored process-locally under the caller's
  access fingerprint, and given caller tenant/ACL metadata. Other callers cannot list
  or retrieve them. A folder (or multi-file) upload posts every file to
  `/api/studio/rag/documents/batch`; each file is processed independently, so one
  failure does not abort the folder, and every result carries its own measured
  `received → parsed → chunked → stored` lifecycle (status, timings, detail,
  warnings, and sanitized error). The learner UI lists only files uploaded in the
  current session (scoped to the caller), not the whole corpus inventory, while the
  accessible corpus remains available to the configured retriever through the API.
- **Embedding and indexing are reported honestly.** Uploads are retrieved with BM25
  lexical search over an in-memory chunk index; they are not embedded and not written
  to FAISS or pgvector, so the document payload reports `embedding.status=not_run`
  with a reason and `indexing.backend=uploads-bm25` instead of a fake success. The
  Embedding step can generate real vectors from typed text or uploaded chunks for
  inspection, but that does not index the upload; the Vector storage and Retrieval
  steps explain the distinction.
- **RAG Studio layout** is a guided six-stage stepper: Upload → Chunking → Embeddings
  → Vector storage → Retrieval → Compare. All stage panels stay mounted (inactive
  panels hidden), with a shared active-document context for session uploads and a
  guided previous/next footer. The RAG settings card and corpus inventory are not
  shown in the learner view; technical settings and upload metadata live in closed
  `<details>` disclosures.
- **Document inspection** re-runs the real loader and returns structured blocks with
  page/section/char/token counts, the section inventory, and a normalization report
  (including the original text sample for text uploads next to the normalized
  blocks). For uploads it also returns the stored chunk IDs, page/section provenance,
  chunk text, and the ingestion lifecycle. `text_limit` raises the per-block text cap
  up to 20,000 characters under a 200,000-character total budget. For PDFs it also
  returns per-page diagnostics (raw vs cleaned characters, kept vs removed lines, and
  the removed running headers/footers/page numbers) so nothing is silently dropped.
  The learner view renders lifecycle steps, clickable stored-chunk boxes with actual
  text, source, page/section, size, overlap, and a creation explanation, plus
  extracted blocks; checksums, IDs, tenant/ACL metadata, timestamps, timings, and PDF
  diagnostics stay in closed `<details>` disclosures.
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
  switched or compared. Additive strategies are:
  - `structure`: one chunk per structural section/block, recursive split only when a
    block exceeds the size limit;
  - `sliding_window`: deterministic overlapping character windows with clean-boundary
    preference after 65% of the window;
  - `semantic_embedding`: local deterministic sentence-embedding boundary probe using
    the fake-hash embedding provider (offline similarity evidence, explicitly labeled
    as not a semantic model);
  - `parent_child`: parent context windows with child chunks and parent metadata.
  Existing `semantic` remains fail-closed with its existing `not implemented` error
  and is explained as unavailable rather than executed.
- **Embedding comparison** always measures offline `fake-hash-v1` candidates at real
  dimensions (128/384/1536) and reports cosine similarity, top match, latency, norm,
  estimated storage bytes, the first 8 dimensions as a preview, and the actual full
  `vector_values` / `query_vector_values` for inspection. The offline candidate is
  clearly labeled a deterministic hashed bag-of-words probe, not a semantic model.
  The configured live Gemini candidate is marked unavailable with an explicit reason
  unless `ALLOW_LIVE_PROVIDER_CALLS=1` and credentials exist; if enabled it executes a
  bounded real call. An optional local **Ollama** embedding provider is included when
  `OLLAMA_EMBEDDING_MODEL` is set: the base URL comes from `OLLAMA_BASE_URL` or
  `OLLAMA_HOST` (default `http://127.0.0.1:11434`), status is checked with a bounded
  `/api/tags` probe only when configured, and measured calls use `/api/embed` with a
  legacy `/api/embeddings` fallback. Without configuration Ollama is reported as
  unavailable/not configured without probing. Malformed or non-finite vectors fail
  closed. The lab can embed typed text or selected chunks from an uploaded session
  document and compare models side by side.
- **Vector store inspection** reads the real FAISS index metadata/docstore (filtered
  by document authorization), pgvector status when configured, and the caller's
  uploaded chunk state. For up to the first five authorized FAISS records it
  reconstructs and returns the stored vector values (with 12-value previews for
  other authorized records); unauthorized records are never listed and their
  vectors are never returned. Uploads are shown honestly as keyword-searchable
  BM25 text only, not vector-indexed. The learner view walks through the
  document → text → chunk → embedding → metadata → stored-record chain, lets users
  click real authorized records to inspect vectors and provenance, and keeps index
  internals, schema names, ACL/tenant metadata, IDs, and policy versions in closed
  `<details>` disclosures.
- **Retrieval Playground** can query the configured retriever, caller uploads, or both.
  Techniques use existing modules: basic search, query rewrite, decomposition, BM25
  hybrid fusion, lexical reranking, and the advanced RAG pipeline. Responses include
  hits/citations, latency, backend, candidate/denied counts, fallback flags, stage
  metadata, and policy version. The learner view shows a simple query form with
  top-k, source, and technique choices, displays clickable result cards with
  provenance, reports what actually ran (including rewritten queries or
  sub-queries), and explains each backend's score formula. BM25 upload search reports
  that no query embedding was created because lexical scoring does not embed.
  Query-embedding previews are only produced when safe (a deterministic fake
  embedder); otherwise the response explains why the embedding is not observable
  instead of triggering a live provider call.
- **Experiments** are stored in the existing SQLite database and scoped by access
  fingerprint. Comparing two runs flags changed stages and marks downstream
  artifacts stale: chunking → embedding/index/retrieval; embedding → index/retrieval;
  vector store → index/retrieval; retrieval-only changes → retrieval.

## Execution transparency

The chat workspace exposes a toggleable **Execution** panel next to the conversation.
It is driven entirely by the existing `/api/chat` SSE stream, normalized in
`frontend/src/lib/execution.ts`:

- Live events arrive in order (`assistant_start`, `status`, `plan`, `tool`,
  `evaluation`, `correction`, `approval_required`, `final`, `error`) with sequence,
  timestamp, request/turn ids, status, and a bounded structured payload.
- The `approval_required` event is now surfaced by the client, marking the run as
  waiting for a human decision instead of ending as an incomplete response.
- After a terminal event, the panel matches the turn's `request_id`/`turn_id` against
  `/api/studio/traces` and loads the server-side span detail for the same run.
- Captured spans record node routing (`route_from`), changed state **keys and shapes**
  (never values), LLM model/prompt counts/roles/tool counts/token usage, and tool
  retrieval metadata with citation provenance (document/page/section/chunk ids).
  Tool arguments, results, prompts, messages, and document text are never stored.
- The inspector shows structured JSON for each live event and allowlisted span
  attributes, with an expandable wider layout. Traces are process-local and bounded;
  completed runs can be revisited after a page refresh while the backend process
  keeps running.

## Honest limitations

- Live Gemini embeddings, live LLM completion benchmarks, LangSmith export, external
  MCP servers, and GPU/vLLM serving require credentials/infrastructure not present in
  offline runs. Studio shows those as blocked/unavailable with reasons instead of
  simulated numbers.
- Local Ollama embeddings require a running Ollama server and a pulled embedding model
  configured via `OLLAMA_EMBEDDING_MODEL`. In an environment without Ollama the UI
  reports it as not configured/unavailable; unit tests cover the HTTP contract with
  mocked transport. The offline fake-hash provider remains a hashing probe, not a
  semantic embedding model.
- Automatic traces and uploaded documents are process-local and reset on restart.
  Durable sessions, checkpoints, approvals, audit, memory, and jobs remain backed by
  their existing SQLite stores.
- The execution inspector intentionally stores no prompt, message, tool-argument,
  tool-result, or retrieved-chunk text. State changes are reported as key names and
  shapes; full document content stays in the authorized document inspector.
- The fake-hash embedding comparison is deterministic plumbing validation, not a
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
  approval/error paths.
- `frontend/src/api/studio.test.ts` and `frontend/src/lib/studio.test.ts` — API client
  and graph/format helpers.
- Frontend static-render/component suites:
  `RagLearningLabs.test.ts` (strategy explanations, chunks, embedding candidates,
  vector store, retrieval results/scores, document inspector, evaluation report),
  `ModuleViews.test.ts` (progressive-disclosure checks for the nine module views),
  `RagStudioView.overview.test.ts` (session-uploads-only view and staged panels),
  `ChunkingPlayground.test.ts`, and `RagStudioView.test.ts`.
