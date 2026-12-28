# RAG reports

This directory holds raw M4/RAG artifacts.

`m4_offline_pipeline_2026-12-12.json` records a fake-embedding pgvector smoke:
migration/health, document/chunk counts, and ACL exclusion of the restricted
admin runbook. It explicitly sets `not_quality_evidence: true` and
`live_provider_calls: false`.

`faiss_metadata_migration_2026-12-12.json` records G4 remediation P0-1: the
in-place legacy FAISS docstore migration. It covers 59 documents, tenant/ACL
provenance from `corpus/manifest.yaml`, vector/content/chunk-ID/retrieval
parity, verified backup and journal hashes, and rollback instructions. The
vector file is byte-identical to the original and the report sets
`not_quality_evidence: true`, `live_provider_calls: false`, and
`embedding_calls: 0`.

`faiss_migration_rehearsal_2026-12-12.json` records the full-copy rollback and
interrupted-cutover recovery rehearsal. Backup directories, journals, and
candidate folders are local gitignored artifacts next to `faiss_index/`; they
must not be committed.

`rag_performance_benchmark.json`, `rag_performance_benchmark.csv`, and
`rag_performance_benchmark.md` are produced by
`experiments/rag/performance_benchmark.py`. They contain actual measured local
chunking, cache, indexing, and retrieval values. The default run uses the
offline fake provider and is explicitly labeled as such in every artifact; it
is not live embedding-quality evidence.

Live E-04/E-05/E-06 artifacts go here only after keys are rotated and the run is
reviewed for secrets/PII. Do not turn this directory into a dumping ground for
unreviewed provider output.
