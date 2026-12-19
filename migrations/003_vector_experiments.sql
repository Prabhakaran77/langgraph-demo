-- Isolated vectors for the RAG Studio Vector Database Playground.
-- These rows are deliberately separate from upload_vectors so experiments can
-- never modify or delete a user's uploaded-document records.

SET search_path TO __SCHEMA__, public;

CREATE TABLE IF NOT EXISTS vector_experiments (
  id text PRIMARY KEY,
  owner_id text NOT NULL,
  tenant_id text NOT NULL,
  acl_tags text[] NOT NULL DEFAULT '{}',
  access_fingerprint text NOT NULL,
  label text NOT NULL,
  content text NOT NULL,
  embedding_model text NOT NULL,
  embedding_provider text NOT NULL DEFAULT '',
  embedding_provider_label text NOT NULL DEFAULT '',
  embedding_dim integer NOT NULL,
  metadata jsonb NOT NULL DEFAULT '{}',
  embedding __VECTOR_TYPE__ NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS vector_experiments_scope_idx
  ON vector_experiments (access_fingerprint);
CREATE INDEX IF NOT EXISTS vector_experiments_tenant_idx
  ON vector_experiments (tenant_id);
CREATE INDEX IF NOT EXISTS vector_experiments_acl_idx
  ON vector_experiments USING gin (acl_tags);
CREATE INDEX IF NOT EXISTS vector_experiments_embedding_idx
  ON vector_experiments USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);
