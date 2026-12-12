# RAG reports

This directory holds raw M4/RAG artifacts.

`m4_offline_pipeline_2026-12-12.json` records a fake-embedding pgvector smoke:
migration/health, document/chunk counts, and ACL exclusion of the restricted
admin runbook. It explicitly sets `not_quality_evidence: true` and
`live_provider_calls: false`.

Live E-04/E-05/E-06 artifacts go here only after keys are rotated and the run is
reviewed for secrets/PII. Do not turn this directory into a dumping ground for
unreviewed provider output.
