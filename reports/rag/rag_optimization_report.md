# RAG optimization report (offline before/after)

Generated from `experiments/rag/optimization_benchmark.py` with:

- Baseline: `reports/rag/rag_optimization_baseline.json` (captured before production edits)
- After: `reports/rag/rag_optimization_after.json`

**Scope and evidence level:** every result below is an offline, deterministic
benchmark using `FakeEmbeddingProvider` (`fake-hash-v1`), scripted LLM doubles,
and synthetic/augmented local corpora. It measures caching, prompt size, API
call counts, metadata propagation, offline retrieval proxies, and scripted
reranker doubles; it is **not** live Gemini, live LLM, live neural
cross-encoder, or pgvector evidence. Live runs remain blocked without provider
credentials/database and were not claimed here.

## 1. Offline before/after measurements

### Embedding cache (`BudgetedEmbeddingProvider`)

Workload: 20 repeated queries and 4 repetitions of a 12-item batch containing
duplicate strings.

| Metric | Baseline | After | Change |
| --- | ---: | ---: | ---: |
| Query provider calls (20 repeats) | 20 | 1 | -95.0% |
| Query tokens spent | 220 | 11 | -95.0% |
| Document provider calls (4 batches) | 4 | 1 | -75.0% |
| Document items sent to provider (48 presented) | 48 | 2 | -95.8% |
| Total approximate tokens spent | 460 | 21 | -95.4% |
| Cache hits / misses | 0 / 0 | 65 / 3 | caching enabled |
| Query latency mean | 0.011 ms | 0.0032 ms | lower |
| Batch latency mean | 0.0741 ms | 0.0149 ms | lower |

### FAISS query embedding (`FaissRetriever`)

Workload: 10 searches over 44 documents (40 denied admin chunks before 4
authorized employee chunks), forcing candidate-window expansion from 16 -> 32
-> 44.

| Metric | Baseline | After | Change |
| --- | ---: | ---: | ---: |
| Query embedding calls (10 searches) | 30 | 10 | -66.7% |
| Embeddings per search | 3.0 | 1.0 | -66.7% |
| Result chunk IDs | same 4 employee chunks | same 4 employee chunks | preserved |
| Candidate count / denied count | 44 / 40 | 44 / 40 | preserved |
| Search latency mean | 0.3799 ms | 0.3492 ms | lower |
| Search latency p95 | 1.4674 ms | 1.2509 ms | lower |

The text-query fallback remains in place for vector stores without an
accessible embedding function or `similarity_search_with_score_by_vector`.

### FAISS refresh embedding cache

Workload: 36-chunk synthetic corpus built twice, then with changed dimensions
and model in tests.

| Metric | Baseline | After | Change |
| --- | ---: | ---: | ---: |
| Cache file created | false | true | enabled |
| First refresh embedded items / calls | 36 / 5 | 36 / 5 | same |
| Second refresh embedded items / calls | 36 / 5 | 0 / 0 | -100% |
| Second refresh cache hits / misses | n/a | 36 / 0 | measured |
| First refresh latency | 4.008 ms | 4.642 ms | small cache-write overhead |
| Second refresh latency | 4.374 ms | 3.501 ms | lower |

### Graph prompts (call counts unchanged)

| Metric | Baseline | After | Change |
| --- | ---: | ---: | ---: |
| Planner / executor / judge calls | 1 / 2 / 1 | 1 / 2 / 1 | unchanged |
| Planner prompt chars | 3007 | 2954 | -1.8% |
| Planner context chars | 739 | 686 | -7.2% |
| Planner estimated tokens | 752 | 739 | -1.7% |
| Judge prompt chars | 18425 | 10915 | -40.8% |
| Judge context chars | 14333 | 6823 | -52.4% |
| Judge estimated tokens | 4607 | 2729 | -40.8% |
| Probe phrase occurrences in judge context | 61 | 24 | KB content included once* |
| Evaluation passed | true | true | preserved |

\*The synthetic KB content itself repeats the probe phrase 24 times. Baseline
included the content roughly 2.5 times (conversation ToolMessage, tool result,
retrieved context); after compaction it appears exactly once in
`retrieved_context`, with a placeholder in the conversation/tool result and
citation `snippet` fields removed from duplicate records.

### Loader structure metadata

| Metric | Baseline | After |
| --- | ---: | ---: |
| PDF detected headings | 0 | 13 |
| PDF pages with detected headings | 0 | 2 of 3 |
| PDF pages with detected tables | 0 | 1 of 3 |
| Chunks carrying heading metadata (recursive example) | 0 of 65 | 64 of 65 |
| Chunks carrying table metadata (recursive example) | 0 of 65 | 1 of 65 |

Markdown and HTML loaders also populate heading paths and table counts;
chunk metadata now preserves `heading`, `headings`, `has_table`,
`table_count` across all nine strategies, including fixed continuous spans
and heading-merging.

## 2. Chunking strategy evaluation (offline proxies)

Corpus benchmark (9 manifest documents, fake-hash retrieval; quality values
are small synthetic gold-set proxies, not live semantic quality):

| Strategy | Chunks | Avg chars | Max chars | BM25 Recall@5 | BM25 MRR | BM25 nDCG@5 | Dense Recall@5 | Dense MRR | Heading meta chunks | Table meta chunks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fixed | 24 | 1049.12 | 1200 | 0.2593 | 0.1926 | 0.2037 | 0.1481 | 0.0763 | 24 | 1 |
| recursive | 65 | 389.85 | 1580 | 0.7407 | 0.6068 | 0.6326 | 0.6296 | 0.4315 | 64 | 1 |
| heading | 65 | 385.75 | 1723 | 0.7407 | 0.6072 | 0.6326 | 0.6296 | 0.4364 | 64 | 1 |
| structure | 65 | 385.75 | 1723 | 0.7407 | 0.6072 | 0.6326 | 0.6296 | 0.4364 | 64 | 1 |
| sliding_window | 67 | 385.90 | 1198 | 0.7407 | 0.5944 | 0.6237 | 0.6296 | 0.4315 | 66 | 1 |
| sentence | 181 | 174.17 | 434 | 0.6667 | 0.5082 | 0.6877 | 0.5556 | 0.4599 | 178 | 3 |
| parent_child | 105 | 256.49 | 399 | 0.7037 | 0.5368 | 0.6738 | 0.5185 | 0.4205 | 103 | 2 |
| semantic (now available) | 306 | 81.05 | 452 | 0.6667 | 0.5298 | 0.6629 | 0.5926 | 0.4852 | 301 | 5 |
| semantic_embedding | 306 | 81.05 | 452 | 0.6667 | 0.5298 | 0.6629 | 0.5926 | 0.4852 | 301 | 5 |

Large-document benchmark (26,068 synthetic characters):

| Strategy | Chunks | Avg chars | Max chars | Latency |
| --- | ---: | ---: | ---: | ---: |
| fixed | 22 | 1184.59 | 1200 | 0.088 ms |
| recursive | 30 | 880.20 | 884 | 0.138 ms |
| heading | 15 | 1735.93 | 1742 | 0.087 ms |
| structure | 15 | 1735.93 | 1742 | 0.083 ms |
| sliding_window | 26 | 1188.15 | 1199 | 0.117 ms |
| sentence | 120 | 324.84 | 334 | 0.438 ms |
| parent_child | 149 | 176.23 | 321 | 0.682 ms |
| semantic | 23 | 1129.87 | 1191 | 4.496 ms |
| semantic_embedding | 23 | 1129.87 | 1191 | 4.502 ms |

### Best approach observed

- **Quality/cost default:** `recursive` (current default) and `structure` /
  `heading` tie on BM25 Recall@5 (0.7407), MRR (~0.607), and dense Recall@5
  (0.6296). `structure`/`heading` add explicit heading/table metadata without a
  measured runtime penalty at this scale, so **structure/heading-aware chunking
  is the preferred option for technical documents with headings/tables**;
  `recursive` remains the compatibility default.
- **Large documents:** heading/structure produce the fewest chunks with
  near-target sizes and lowest offline latency; sliding-window/recursive bound
  chunk size more tightly if a hard max is required.
- **Parent-child:** improves nDCG@5 over recursive (0.6738 vs 0.6326 BM25) but
  produces many small child chunks and lower Recall@5; use it with the new
  opt-in `AdvancedRagConfig.parent_context=True` expansion when broad parent
  context is needed for retrieved children.
- **Semantic:** now available under both `semantic` and `semantic_embedding`,
  deterministic and identical on the corpus. On this offline fake-hash probe it
  fragments heavily (306 chunks, ~81 chars) and is slower than recursive, with
  lower Recall@5; keep it selectable in Studio but do not make it the default
  without live semantic-embedding evidence.
- **Fixed:** largest chunks give the poorest recall on this corpus (0.2593 BM25
  / 0.1481 dense Recall@5); use only when fixed windows are explicitly required.

## 3. Retrieval reranking evaluation (offline proxies)

Configurable reranking runs after the first-stage retriever: it fetches
`RETRIEVAL_TOP_K` candidates (default 20), reorders them with the configured
reranker, and returns at most `RERANK_TOP_N` hits (default 4). Reranking is
opt-in (`RETRIEVAL_RERANK_ENABLED=false` by default). `RERANK_STRATEGY` selects
`lexical`, `cross_encoder`, or `llm`; injection points accept a batch
cross-encoder scorer or an LLM callable/chat model, and missing/failing neural
backends fall back to the deterministic lexical proxy and are explicitly
labelled via `fallback_used`/`fallback_reason`/`proxy` in `result.rerank`.
Every candidate is authorization-checked before reranking and reranker output
is validated/re-authorized before release; original document, page, section,
chunk, and source metadata are preserved.

Workload: 65 recursive chunks, 30 gold cases, `retrieval_top_k=20`,
`rerank_top_n=10` (Top-N 10 is used only so Recall@10/nDCG can be compared;
the production default is 4), first-stage BM25 or `fake-hash` dense retrieval.
Quality values are offline retrieval proxies. Latencies are in-process
deterministic-double timings, not provider/network latency.

### BM25 first stage

| Variant | R@1 | R@3 | R@5 | MRR | nDCG@5 | Context prec. | Total mean ms | Rerank mean ms | Total p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| No rerank | 0.5185 | 0.6667 | 0.7407 | 0.6068 | 0.6326 | 0.0889 | 0.2751 | — | 0.3293 |
| Lexical proxy | 0.4444 | 0.5926 | 0.7407 | 0.5516 | 0.5907 | 0.0852 | 0.7194 | 0.3569 | 0.7983 |
| Cross-encoder (scripted double) | 0.4074 | 0.5926 | 0.7407 | 0.5275 | 0.5530 | 0.0889 | 0.6720 | 0.3114 | 0.7650 |
| LLM reranker (scripted double) | 0.5185 | 0.6667 | 0.7037 | 0.6188 | 0.6136 | 0.0926 | 0.8190 | 0.4477 | 0.9427 |
| Failing LLM → lexical fallback | 0.4444 | 0.5926 | 0.7407 | 0.5516 | 0.5907 | 0.0852 | 0.7894 | 0.4235 | 0.8571 |

### Dense-hash first stage

| Variant | R@1 | R@3 | R@5 | MRR | nDCG@5 | Context prec. | Total mean ms | Rerank mean ms | Total p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| No rerank | 0.3333 | 0.4444 | 0.6296 | 0.4315 | 0.4748 | 0.0778 | 0.4131 | — | 0.4446 |
| Lexical proxy | 0.4444 | 0.6667 | 0.7037 | 0.5438 | 0.5900 | 0.1000 | 0.8598 | 0.3609 | 0.9289 |
| Cross-encoder (scripted double) | 0.4074 | 0.5556 | 0.7037 | 0.5210 | 0.5569 | 0.0963 | 0.7933 | 0.3043 | 0.8496 |
| LLM reranker (scripted double) | 0.4815 | 0.6296 | 0.7407 | 0.5796 | 0.6095 | 0.1000 | 0.9339 | 0.4366 | 1.0005 |
| Failing LLM → lexical fallback | 0.4444 | 0.6667 | 0.7037 | 0.5438 | 0.5900 | 0.1000 | 0.9201 | 0.4195 | 1.0436 |

### Cross-encoder vs LLM reranking

- **Invocation shape:** cross-encoder scoring is one batched call over all 20
  candidates per query (30 calls / 581 passages on BM25; 30 calls / 600 passages
  on dense-hash in this workload), while the LLM reranker builds a text prompt
  per query (mean 10,935 chars BM25; 11,423 chars dense-hash; totals 328,041 /
  342,677 chars) and must parse JSON rankings.
- **Quality trade-off observed (offline only):** on dense-hash first stage,
  both lexical and LLM proxies improve R@1 over no rerank (0.4444/0.4815 vs
  0.3333) and nDCG@5 (0.5900/0.6095 vs 0.4748); on BM25, no rerank already has
  the best R@1 and nDCG@5, and the stochastic-looking scripted LLM proxy only
  edges MRR while losing R@5. Reranking is therefore **not a guaranteed quality
  win** on already strong lexical retrieval in this synthetic gold set.
- **Latency trade-off (offline only):** local rerank overhead is ~0.30–0.46 ms
  mean inside this harness. That does **not** measure real neural cross-encoder
  inference, LLM network round-trips, token cost, or provider rate limits; live
  quality/latency remains unmeasured without credentials.
- **Reliability:** all variants had `leakage_cases=0` and zero-hit rate 0.
  The failing-LLM variant matched lexical quality exactly on both first stages
  and recorded `fallback_count=30/30` (all 30 queries fell back). The lexical
  proxy produced the same ordering as the existing `rerank_hits` helper.
- **Recommendation:** keep reranking disabled by default; enable for
  deployments where a real cross-encoder or evaluated LLM prompt is available,
  and compare against no-rerank on live traffic before claiming gains.
  Cross-encoder is the lower-prompt-cost design once a suitable model is
  available; LLM reranking reuses an existing chat provider but needs prompt
  budgeting, timeouts, and fallback handling (all implemented and tested).

## 4. Implementation summary

- `support_agent/rag/embeddings.py`: bounded LRU document/query caches, batch
  deduplication, hit/miss stats, no token spend on cache hits, provider vector
  count validation.
- `support_agent/rag/faiss_index.py`: `CachedRuntimeEmbeddings` wrapper for
  runtime queries, file-backed content-addressed embedding cache for refresh,
  atomic cache writes, corrupt-cache recovery, cache stats exposed; backup and
  failure semantics preserved.
- `support_agent/rag/retrieval.py`: FAISS retriever embeds the query once and
  uses by-vector search when available while retaining text-query fallback,
  ACL re-checking, and candidate expansion.
- `support_agent/graph.py`: compact JSON for planner/judge contexts, judge
  KB-result deduplication, citation snippet stripping, compact tool-call args;
  graph call counts unchanged.
- `support_agent/rag/models.py`, `loaders.py`, `chunking.py`: optional
  heading/table metadata on `TextBlock`, PDF/Markdown/HTML structure detection,
  propagation into all chunk strategies, `semantic` available via the shared
  offline semantic splitter.
- `support_agent/rag/advanced.py`: `expand_parent_context` helper and opt-in
  `AdvancedRagConfig.parent_context` pipeline stage with authorization
  re-check, parent deduplication, and truncation.
- `support_agent/rag/reranking.py`: `Reranker` protocol,
  `LexicalCrossEncoderReranker` (same scoring formula as `rerank_hits`),
  `CrossEncoderReranker` batch scorer boundary, `LLMReranker` JSON parser with
  lexical fallback, `RerankingRetriever` decorator, `build_reranker` and
  `build_reranking_retriever`. Authorization is re-checked before and after
  reranking; unknown/duplicate/unauthorized output is rejected and counted.
- `support_agent/rag/settings.py`: `rerank_enabled` (default false),
  `retrieval_top_k` (default 20), `rerank_top_n` (default 4),
  `rerank_strategy` (default lexical), env aliases/validation, and public
  summary fields.
- `support_agent/rag/retrieval.py`, `support_agent/rag/tool.py`: opt-in
  wrapping in `build_retriever`/`build_runtime_kb_tool` (after composite
  fusion), injected `rerank_llm`/`rerank_cross_encoder` support, Top-N output
  k, and rerank metadata propagation into tool artifacts.
- `support_agent/rag/models.py`: optional `RetrievalResult.rerank` metadata
  (`enabled`, strategy, counts, before/after ordering, fallback, latency).
- `support_agent/studio/rag_lab.py`, `support_agent/studio/service.py`,
  `support_agent/studio/traces.py`, `support_agent/public_payloads.py`: Studio
  retrieval rerank technique with configurable `retrieval_top_k`/
  `rerank_top_n`, trace reranking records, and allowlisted public rerank
  summary.
- `experiments/rag/optimization_benchmark.py`: offline deterministic reranking
  comparison across BM25 and dense-hash first stages, including scripted
  cross-encoder, scripted LLM, and failing-LLM fallback variants.
- `support_agent/studio/rag_lab.py`, `inspector_kb.py`: semantic strategy
  available in overview/inspector; document detail and chunk previews expose
  heading/table/parent metadata.
- `experiments/m13/retrieval.py`: corpus cache keyed by manifest path and
  strategy so fixed vs recursive results cannot collide.
- `tech_support_agent.py`: passes the runtime chat model as the optional LLM
  reranker so `RERANK_STRATEGY=llm` can use it when enabled; default disabled
  behavior is unchanged.

## 5. Tests

Added/updated tests cover embedding caches and LRU bounds, FAISS query-once
behavior and fallback, refresh cache reuse/invalidation/failure/corruption,
loader structure metadata for Markdown/HTML/PDF, chunk metadata propagation
across all strategies, parent-context expansion and pipeline opt-in, Studio
overview/detail/semantic reprocessing, m13 strategy-aware cache, and graph
prompt compaction/deduplication with unchanged call counts. Reranking tests in
`tests/test_rag_reranking.py` cover settings/env/validation, Top-K/Top-N and
metadata preservation, pre/post authorization re-checks and rejection of
invented/unauthorized output, lexical compatibility with `rerank_hits`,
cross-encoder batch scoring/fallback, LLM JSON variants/chat-model invocation/
fallback, runtime FAISS/tool/LangGraph integration, Studio API rerank
technique, and deterministic offline benchmark labels.

Validation run:

- Full `pytest` suite passed.
- `ruff check` passed on all modified/added files.
- `git diff --check` passed.
