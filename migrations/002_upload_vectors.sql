-- Persistent RAG Studio upload vectors.
-- Kept separate from the shared corpus chunks so session/upload records can
-- never be confused with the FAISS/pgvector knowledge-base index.

SET search_path TO __SCHEMA__, public;

CREATE TABLE IF NOT EXISTS upload_vectors (
  id text PRIMARY KEY,
  upload_id text NOT NULL,
  document_id text NOT NULL,
  document_name text NOT NULL,
  chunk_id text NOT NULL,
  chunk_ordinal integer NOT NULL,
  content text NOT NULL,
  page integer,
  section text,
  embedding_model text NOT NULL,
  embedding_provider text NOT NULL DEFAULT '',
  embedding_provider_label text NOT NULL DEFAULT '',
  embedding_dim integer NOT NULL,
  owner_id text NOT NULL,
  tenant_id text NOT NULL,
  acl_tags text[] NOT NULL DEFAULT '{}',
  access_fingerprint text NOT NULL,
  session_id text NOT NULL DEFAULT '',
  metadata jsonb NOT NULL DEFAULT '{}',
  embedding __VECTOR_TYPE__ NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (upload_id, chunk_id)
);

CREATE INDEX IF NOT EXISTS upload_vectors_scope_idx
  ON upload_vectors (access_fingerprint, document_id);
CREATE INDEX IF NOT EXISTS upload_vectors_tenant_idx
  ON upload_vectors (tenant_id);
CREATE INDEX IF NOT EXISTS upload_vectors_acl_idx
  ON upload_vectors USING gin (acl_tags);
CREATE INDEX IF NOT EXISTS upload_vectors_embedding_idx
  ON upload_vectors USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);
