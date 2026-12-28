# RAG Performance & Large Document Benchmark

- Generated: `2026-12-28T20:35:05Z`
- Benchmark version: `rag-performance-benchmark-v1`
- Environment: `offline-deterministic`
- Embedding evidence: **OFFLINE FAKE PROVIDER (fake:fake-hash-v1) — deterministic hash vectors, not semantic quality**
- Live provider evidence: `False`

> Actual measured local execution values are shown below. No benchmark value is fabricated; unavailable strategies report their error instead of a synthetic score. The default run uses a deterministic offline fake-hash embedding provider and is not a semantic-quality benchmark.

## Configuration

| Setting | Value |
| --- | --- |
| Page sizes | 10, 100, 500 |
| Strategies | fixed, recursive, heading, sentence, structure, sliding_window, semantic_embedding, parent_child, semantic |
| Repeats | 1 |
| max_document_chars | 2000000 |
| max_document_pages | 2000 |
| max_document_chunks | 10000 |

## 1. Chunking strategies on identical documents

### 10-page document (5,752 chars, 10 blocks)

| Strategy | Available | Duration ms | Chunks | Avg chars | Max chars | Overlap max | Peak memory | Metadata | Reason |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fixed | yes | 0.048 | 5 | 1153.800 | 1,200 | 0 | 19.3 KB | 5/5 |  |
| recursive | yes | 0.185 | 10 | 574.700 | 644 | 0 | 14.3 KB | 10/10 |  |
| heading | yes | 0.101 | 10 | 574.700 | 644 | 0 | 13.9 KB | 10/10 |  |
| sentence | yes | 0.198 | 30 | 265.730 | 416 | 141 | 30.4 KB | 30/30 |  |
| structure | yes | 0.032 | 10 | 574.700 | 644 | 0 | 10.6 KB | 10/10 |  |
| sliding_window | yes | 0.030 | 10 | 574.700 | 644 | 0 | 10.6 KB | 10/10 |  |
| semantic_embedding | yes | 1.722 | 30 | 190.730 | 380 | 0 | 54.1 KB | 30/30 |  |
| parent_child | yes | 0.226 | 25 | 229.480 | 379 | 0 | 35.5 KB | 25/25 |  |
| semantic | yes | 1.688 | 30 | 190.730 | 380 | 0 | 54.1 KB | 30/30 |  |

Overlap max uses backend overlap metadata when present, otherwise the measured adjacent-chunk boundary overlap. Peak memory is the tracemalloc peak from an identical second pass.

### 100-page document (57,684 chars, 100 blocks)

| Strategy | Available | Duration ms | Chunks | Avg chars | Max chars | Overlap max | Peak memory | Metadata | Reason |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fixed | yes | 0.350 | 49 | 1181.020 | 1,200 | 0 | 171.0 KB | 49/49 |  |
| recursive | yes | 0.670 | 100 | 576.340 | 646 | 0 | 130.9 KB | 100/100 |  |
| heading | yes | 0.680 | 100 | 576.340 | 646 | 0 | 131.0 KB | 100/100 |  |
| sentence | yes | 1.197 | 300 | 266.280 | 416 | 141 | 298.3 KB | 300/300 |  |
| structure | yes | 0.260 | 100 | 576.340 | 646 | 0 | 103.7 KB | 100/100 |  |
| sliding_window | yes | 0.243 | 100 | 576.340 | 646 | 0 | 103.7 KB | 100/100 |  |
| semantic_embedding | yes | 16.792 | 313 | 183.290 | 382 | 0 | 346.8 KB | 313/313 |  |
| parent_child | yes | 14.937 | 250 | 230.140 | 381 | 0 | 359.8 KB | 250/250 |  |
| semantic | yes | 16.987 | 313 | 183.290 | 382 | 0 | 363.7 KB | 313/313 |  |

Overlap max uses backend overlap metadata when present, otherwise the measured adjacent-chunk boundary overlap. Peak memory is the tracemalloc peak from an identical second pass.

### 500-page document (289,284 chars, 500 blocks)

| Strategy | Available | Duration ms | Chunks | Avg chars | Max chars | Overlap max | Peak memory | Metadata | Reason |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fixed | yes | 8.936 | 242 | 1199.190 | 1,200 | 0 | 860.1 KB | 242/242 |  |
| recursive | yes | 3.182 | 500 | 578.070 | 646 | 0 | 657.5 KB | 500/500 |  |
| heading | yes | 3.089 | 500 | 578.070 | 646 | 0 | 630.4 KB | 500/500 |  |
| sentence | yes | 5.918 | 1,500 | 266.860 | 416 | 141 | 1440.0 KB | 1500/1500 |  |
| structure | yes | 1.478 | 500 | 578.070 | 646 | 0 | 495.3 KB | 500/500 |  |
| sliding_window | yes | 1.316 | 500 | 578.070 | 646 | 0 | 495.3 KB | 500/500 |  |
| semantic_embedding | yes | 83.544 | 1,578 | 182.320 | 382 | 0 | 1690.6 KB | 1578/1578 |  |
| parent_child | yes | 9.081 | 1,250 | 230.830 | 381 | 0 | 1757.6 KB | 1250/1250 |  |
| semantic | yes | 83.980 | 1,578 | 182.320 | 382 | 0 | 1690.6 KB | 1578/1578 |  |

Overlap max uses backend overlap metadata when present, otherwise the measured adjacent-chunk boundary overlap. Peak memory is the tracemalloc peak from an identical second pass.

### Charts (largest document: 500 pages)

**Chunk count by strategy**

`fixed             ` ██████ 242
`recursive         ` ███████████ 500
`heading           ` ███████████ 500
`sentence          ` ██████████████████████████████████ 1500
`structure         ` ███████████ 500
`sliding_window    ` ███████████ 500
`semantic_embedding` ████████████████████████████████████ 1578
`parent_child      ` █████████████████████████████ 1250
`semantic          ` ████████████████████████████████████ 1578

**Chunking duration by strategy (ms)**

`fixed             ` ████ 8.936 ms
`recursive         ` █ 3.182 ms
`heading           ` █ 3.089 ms
`sentence          ` ███ 5.918 ms
`structure         ` █ 1.478 ms
`sliding_window    ` █ 1.316 ms
`semantic_embedding` ████████████████████████████████████ 83.544 ms
`parent_child      ` ████ 9.081 ms
`semantic          ` ████████████████████████████████████ 83.980 ms

**Average chunk size by strategy (chars)**

`fixed             ` ████████████████████████████████████ 1199.2 chars
`recursive         ` █████████████████ 578.1 chars
`heading           ` █████████████████ 578.1 chars
`sentence          ` ████████ 266.9 chars
`structure         ` █████████████████ 578.1 chars
`sliding_window    ` █████████████████ 578.1 chars
`semantic_embedding` █████ 182.3 chars
`parent_child      ` ███████ 230.8 chars
`semantic          ` █████ 182.3 chars

## 2. Embedding cache cold vs warm

| Run | Document items | Provider doc calls | Provider query calls | Cache hits | Cache misses | Tokens used | Duration ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| cold | 10 | 1 | 1 | 0 | 11 | 1,443 | 0.885 |
| warm | 10 | 0 | 0 | 11 | 0 | 0 | 0.012 |

- Embedding evidence: **OFFLINE FAKE PROVIDER (fake:fake-hash-v1) — deterministic hash vectors, not semantic quality**
- Vectors equal between cold and warm: `True`

## 3. Initial indexing vs repeated ingestion (unchanged corpus)

| Run | Duration ms | Chunks | Vectors | Provider calls | Provider items | Cache hits | Cache misses | Cache file |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| initial | 106.051 | 5 | 5 | 1 | 5 | 0 | 5 | true |
| repeated | 14.781 | 5 | 5 | 0 | 0 | 5 | 0 | true |

- Active corpus: `/Users/pvks/PycharmProjects/langgraph-demo/corpus/manifest.yaml` (1 active document(s))
- Embedding evidence: **OFFLINE FAKE PROVIDER (fake:fake-hash-v1) — deterministic hash vectors, not semantic quality**

## 4. Retrieval latency and Recall@5 (fixed query/gold dataset)

- Dataset: `/Users/pvks/PycharmProjects/langgraph-demo/experiments/rag/gold_set_v1.json` (rag-gold-v1, 30 cases, labels_reviewed=False)
- Retrieval embedding evidence for dense-hash: **OFFLINE FAKE PROVIDER (fake:fake-hash-v1) — deterministic hash vectors, not semantic quality**

| Strategy | Retriever | Available | Recall@5 | MRR | nDCG@5 | p50 ms | p95 ms | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fixed | bm25 | yes | 0.259 | 0.193 | 0.204 | 0.155 | 0.233 | leakage=0 |
| fixed | dense_hash_256 | yes | 0.148 | 0.066 | 0.086 | 0.171 | 0.179 | leakage=0 |
| recursive | bm25 | yes | 0.741 | 0.597 | 0.633 | 0.277 | 0.334 | leakage=0 |
| recursive | dense_hash_256 | yes | 0.630 | 0.425 | 0.475 | 0.403 | 0.426 | leakage=0 |
| heading | bm25 | yes | 0.741 | 0.597 | 0.633 | 0.275 | 0.360 | leakage=0 |
| heading | dense_hash_256 | yes | 0.630 | 0.430 | 0.479 | 0.399 | 0.416 | leakage=0 |
| sentence | bm25 | yes | 0.667 | 0.500 | 0.688 | 0.616 | 0.779 | leakage=0 |
| sentence | dense_hash_256 | yes | 0.556 | 0.448 | 0.630 | 1.103 | 1.210 | leakage=0 |
| structure | bm25 | yes | 0.741 | 0.597 | 0.633 | 0.279 | 0.359 | leakage=0 |
| structure | dense_hash_256 | yes | 0.630 | 0.430 | 0.479 | 0.401 | 0.416 | leakage=0 |
| sliding_window | bm25 | yes | 0.741 | 0.585 | 0.624 | 0.273 | 0.333 | leakage=0 |
| sliding_window | dense_hash_256 | yes | 0.630 | 0.425 | 0.475 | 0.420 | 0.469 | leakage=0 |
| semantic_embedding | bm25 | yes | 0.667 | 0.522 | 0.663 | 0.949 | 1.152 | leakage=0 |
| semantic_embedding | dense_hash_256 | yes | 0.593 | 0.472 | 0.584 | 1.842 | 1.971 | leakage=0 |
| parent_child | bm25 | yes | 0.704 | 0.522 | 0.674 | 0.386 | 0.483 | leakage=0 |
| parent_child | dense_hash_256 | yes | 0.518 | 0.399 | 0.443 | 0.647 | 0.726 | leakage=0 |
| semantic | bm25 | yes | 0.667 | 0.522 | 0.663 | 0.944 | 1.182 | leakage=0 |
| semantic | dense_hash_256 | yes | 0.593 | 0.472 | 0.584 | 1.845 | 2.024 | leakage=0 |

**Recall@5 by strategy (bm25)**

`fixed             ` █████████████ 0.2593
`recursive         ` ████████████████████████████████████ 0.7407
`heading           ` ████████████████████████████████████ 0.7407
`sentence          ` ████████████████████████████████ 0.6667
`structure         ` ████████████████████████████████████ 0.7407
`sliding_window    ` ████████████████████████████████████ 0.7407
`semantic_embedding` ████████████████████████████████ 0.6667
`parent_child      ` ██████████████████████████████████ 0.7037
`semantic          ` ████████████████████████████████ 0.6667

**Recall@5 by strategy (dense_hash_256)**

`fixed             ` ████████ 0.1481
`recursive         ` ████████████████████████████████████ 0.6296
`heading           ` ████████████████████████████████████ 0.6296
`sentence          ` ████████████████████████████████ 0.5556
`structure         ` ████████████████████████████████████ 0.6296
`sliding_window    ` ████████████████████████████████████ 0.6296
`semantic_embedding` ██████████████████████████████████ 0.5926
`parent_child      ` ██████████████████████████████ 0.5185
`semantic          ` ██████████████████████████████████ 0.5926

## 5. Evidence labels and limitations

- **Embedding evidence:** OFFLINE FAKE PROVIDER (fake:fake-hash-v1) — deterministic hash vectors, not semantic quality
- **Offline fake provider:** `True`
- **Live provider evidence:** `False`
- Default embedding runs use FakeEmbeddingProvider (fake-hash-v1, 64 dimensions): deterministic hashing, not semantic quality.
- Neural cross-encoder/LLM reranking quality is not part of this benchmark; reranking benchmarks remain in experiments/rag/optimization_benchmark.py.
- The 30-case retrieval gold set is provisional and labels_reviewed is false.
- Chunking durations and p50/p95 latencies are single-machine in-process measurements and vary by hardware/load.
- Semantic chunking in the synthetic benchmark uses the same offline fake provider unless --live-embeddings is enabled.
