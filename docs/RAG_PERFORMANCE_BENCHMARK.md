# RAG Performance & Large Document Benchmark

The benchmark module lives at `experiments/rag/performance_benchmark.py`.
It measures actual local execution and exports the same report as JSON, CSV,
and Markdown tables/charts.

## Commands

```bash
# Full offline benchmark (default: all 9 strategies, 10/100/500 pages)
.venv/bin/python experiments/rag/performance_benchmark.py \
  --json-out reports/rag/rag_performance_benchmark.json \
  --csv-out reports/rag/rag_performance_benchmark.csv \
  --markdown-out reports/rag/rag_performance_benchmark.md \
  --print-format none

# Explicit real-provider run (requires credentials and ALLOW_LIVE_PROVIDER_CALLS=1)
.venv/bin/python experiments/rag/performance_benchmark.py --live-embeddings
```

CLI options: `--page-sizes`, `--strategies`, `--repeats`,
`--live-embeddings`, `--max-document-chars`, `--max-document-pages`,
`--max-document-chunks`, `--json-out`, `--csv-out`, `--markdown-out`, and
`--print-format`.

## What is measured

1. **All implemented chunking strategies** (`fixed`, `recursive`, `heading`,
   `sentence`, `structure`, `sliding_window`, `semantic_embedding`,
   `parent_child`, `semantic`) on identical synthetic 10-page, 100-page, and
   500-page documents with headings, tables, and realistic VPN paragraphs:
   - chunking duration (ms)
   - chunk count
   - average, minimum, and maximum chunk size (characters)
   - overlap (backend overlap metadata when present, plus measured adjacent
     suffix/prefix overlap)
   - memory (tracemalloc peak on an identical second pass; RSS before/after/delta)
   - metadata preservation (source, source_type, strategy, heading, headings,
     has_table, table_count, page, section, page boundary metadata)
2. **Embedding cache cold vs warm** using `BudgetedEmbeddingProvider` wrapped
   around a counting provider:
   - underlying provider document/query API calls
   - cache hits/misses
   - tokens spent
   - execution time (ms)
   - vectors equal between cold and warm
3. **Initial indexing vs repeated ingestion** of an unchanged corpus using
   `refresh_faiss_index`:
   - duration, chunks, vectors
   - provider calls/items
   - embedding cache hits/misses and cache-file presence
   - unchanged chunk/vector counts
4. **Retrieval latency and Recall@5** on the fixed provisional gold set
   (`experiments/rag/gold_set_v1.json`, 30 cases, `labels_reviewed=false`):
   - p50/p95 latency for BM25 and the deterministic dense-hash retriever
   - Recall@5, MRR, nDCG@5, leakage cases
   - per-strategy chunk counts

## Evidence labeling and limitations

- Default runs use `FakeEmbeddingProvider` (`fake-hash-v1`, 64 dimensions) and
  are labeled
  `OFFLINE FAKE PROVIDER (fake:fake-hash-v1) — deterministic hash vectors, not semantic quality`.
  The JSON includes `embedding_evidence.is_fake`, `evidence_level`
  (`offline-fake-provider`), and `live_evidence: false`.
- Real providers are used only with `--live-embeddings` (or by passing a
  provider to the Python functions), and are labeled
  `REAL EMBEDDING PROVIDER (...)` in the report. No live provider call was made
  for the committed offline report.
- Dense-hash retrieval in the retrieval section is always the deterministic
  fake-hash baseline and is labeled separately from any live embedding provider.
- The 30-case retrieval gold set is provisional and `labels_reviewed` is
  `false`; Recall@5 is against those labels, not human-verified production
  quality.
- Neural cross-encoder/LLM reranking quality is not part of this benchmark
  (see `experiments/rag/optimization_benchmark.py` and the reranking UI panel).
- Timings are single-machine, in-process measurements and vary with hardware
  and load. No benchmark value is invented; unavailable strategies include
  their `error_type` and `reason`.

## Configurable document-size limits

`chunk_document` validates document limits before chunking:

- `RAG_MAX_DOCUMENT_CHARS` (default `2,000,000`)
- `RAG_MAX_DOCUMENT_PAGES` (default `2,000` blocks/pages)
- `RAG_MAX_DOCUMENT_CHUNKS` (default `10,000` chunks)

Limits may be overridden with explicit `chunk_document(...)` keyword arguments
(`max_document_chars`, `max_document_pages`, `max_document_chunks`, or the
`max_chunks` alias), a `RagSettings` instance, or the environment variables
above. Oversized documents raise `ChunkingError` with the measured size and
limit. The benchmark catches `ChunkingError` per strategy/document and records
`available: false` plus the reason instead of crashing the whole run.

## CSV export shape

- `export_csv(report, "path/file.csv")` writes one long-format CSV matching
  `section,record,metric,value`.
- `export_csv(report, "path/dir")` writes `chunking.csv`,
  `embedding_cache.csv`, `indexing.csv`, and `retrieval.csv`.

## Latest offline run

Generated at `2026-12-28T20:35:05Z` with the default offline fake provider
(64 dimensions). Artifacts:

- `reports/rag/rag_performance_benchmark.json`
- `reports/rag/rag_performance_benchmark.csv`
- `reports/rag/rag_performance_benchmark.md`

### 500-page synthetic document (289,284 chars, 500 blocks)

| Strategy | Duration ms | Chunks | Avg chars | Max chars | Overlap max | Peak memory | Metadata |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fixed | 8.936 | 242 | 1199.19 | 1200 | 0 | 860.1 KB | 242/242 |
| recursive | 3.182 | 500 | 578.07 | 646 | 0 | 657.5 KB | 500/500 |
| heading | 3.089 | 500 | 578.07 | 646 | 0 | 630.4 KB | 500/500 |
| sentence | 5.918 | 1500 | 266.86 | 416 | 141 | 1440.0 KB | 1500/1500 |
| structure | 1.478 | 500 | 578.07 | 646 | 0 | 495.3 KB | 500/500 |
| sliding_window | 1.316 | 500 | 578.07 | 646 | 0 | 495.3 KB | 500/500 |
| semantic_embedding | 83.544 | 1578 | 182.32 | 382 | 0 | 1690.6 KB | 1578/1578 |
| parent_child | 9.081 | 1250 | 230.83 | 381 | 0 | 1757.6 KB | 1250/1250 |
| semantic | 83.980 | 1578 | 182.32 | 382 | 0 | 1690.6 KB | 1578/1578 |

### Embedding cache

| Run | Document items | Provider doc calls | Provider query calls | Cache hits | Cache misses | Tokens | Duration ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cold | 10 | 1 | 1 | 0 | 11 | 1,443 | 0.885 |
| warm | 10 | 0 | 0 | 11 | 0 | 0 | 0.012 |

### Initial vs repeated indexing (unchanged corpus)

| Run | Duration ms | Chunks | Vectors | Provider calls | Provider items | Cache hits | Cache misses | Cache file |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| initial | 106.051 | 5 | 5 | 1 | 5 | 0 | 5 | true |
| repeated | 14.781 | 5 | 5 | 0 | 0 | 5 | 0 | true |

### Retrieval summary

All 9 strategies × 2 retrievers ran 30 gold queries with `leakage_cases=0`.
BM25 Recall@5: recursive/heading/structure/sliding_window `0.7407`, parent_child
`0.7037`, sentence/semantic/semantic_embedding `0.6667`, fixed `0.2593`.
Dense-hash Recall@5: recursive/heading/structure/sliding_window `0.6296`,
semantic/semantic_embedding `0.5926`, sentence `0.5556`, parent_child `0.5185`,
fixed `0.1481`. Full per-retriever p50/p95 latency and metrics are in the JSON,
CSV, and Markdown report.
