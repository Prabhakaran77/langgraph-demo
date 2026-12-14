# E-13 — Google OKF v0.3 packaging experiment

Generated: 2026-12-13T12:14:14+00:00 (offline; no provider calls)

## Question

Does packaging the existing corpus as an OKF bundle improve portability and provenance without pretending to replace RAG?

## Variants

* Traditional: 96 recursive chunks, BM25 lexical retrieval.
* OKF: 9 concepts in an OKF v0.3 bundle; heading sections are retrieved lexically.

## Results

| Metric | Traditional | OKF | Delta |
|---|---:|---:|---:|
| Recall@1 | 0.4444 | 0.5185 | 0.0741 |
| Recall@5 | 0.7778 | 0.8519 | 0.0741 |
| MRR | 0.5722 | 0.6617 | 0.0895 |
| nDCG@5 | 0.6039 | 0.7143 | 0.1104 |
| Metadata coverage | 0.6667 | 1.0000 | 0.3333 |
| ACL leakage cases | 0 | 0 | 0 |
| Latency ms/query | 0.4230 | 2.2440 | — |

## Interpretation

* OKF packaging raises provenance/metadata completeness and produces a portable, git-diffable bundle.
* Retrieval quality is comparable for this corpus and lexical setup; the expected result because OKF is packaging, not a retrieval algorithm.
* The bundle still needs an index/search layer (the OKF retriever here, or FAISS/pgvector) for production quality.
* The bundle is conformant with OKF v0.3 and all NEXUS tenant/ACL metadata is carried in `x-nexus-*` extension keys.

## Caveats

* Offline lexical retrieval is used for a reproducible packaging comparison; it is not evidence about Gemini/pgvector quality.
* Gold labels are provisional and have not been human-reviewed.
* OKF is a packaging format, not a retrieval algorithm; this experiment does not claim packaging alone improves grounding.
* Bundle access metadata is NEXUS-specific extension frontmatter; other OKF consumers may ignore it.
