-- NEXUS M4 initial schema.
-- The migration runner replaces __SCHEMA__ and __VECTOR_TYPE__ before applying
-- this file. Vector columns are intentionally fixed to the configured
-- dimension so a mismatch fails loudly instead of mixing vector spaces.

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

CREATE SCHEMA IF NOT EXISTS __SCHEMA__;
SET search_path TO __SCHEMA__, public;

CREATE TABLE IF NOT EXISTS documents (
  id text PRIMARY KEY,
  tenant_id text NOT NULL DEFAULT 'demo',
  source text NOT NULL,
  title text NOT NULL,
  owner text,
  acl_tags text[] NOT NULL DEFAULT '{}',
  metadata jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_versions (
  id text PRIMARY KEY,
  document_id text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version text NOT NULL,
  checksum text NOT NULL,
  source_type text NOT NULL,
  chunking_strategy text NOT NULL,
  embedding_model text NOT NULL,
  embedding_dim integer NOT NULL,
  status text NOT NULL DEFAULT 'active',
  ingested_at timestamptz NOT NULL DEFAULT now(),
  metadata jsonb NOT NULL DEFAULT '{}',
  UNIQUE (document_id, version, chunking_strategy, embedding_model, embedding_dim)
);

CREATE TABLE IF NOT EXISTS chunks (
  id text PRIMARY KEY,
  document_version_id text NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
  ordinal integer NOT NULL,
  content text NOT NULL,
  token_estimate integer,
  page integer,
  section text,
  metadata jsonb NOT NULL DEFAULT '{}',
  embedding __VECTOR_TYPE__ NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_version_id, ordinal)
);

CREATE TABLE IF NOT EXISTS embedding_cache (
  content_hash text NOT NULL,
  model text NOT NULL,
  dimensions integer NOT NULL,
  task text NOT NULL DEFAULT '',
  embedding __VECTOR_TYPE__ NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (content_hash, model, dimensions, task)
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
  id text PRIMARY KEY,
  started_at timestamptz NOT NULL,
  finished_at timestamptz,
  status text NOT NULL,
  chunking_strategy text NOT NULL,
  embedding_model text NOT NULL,
  embedding_dim integer NOT NULL,
  document_count integer NOT NULL DEFAULT 0,
  chunk_count integer NOT NULL DEFAULT 0,
  embedding_tokens integer NOT NULL DEFAULT 0,
  errors jsonb NOT NULL DEFAULT '[]',
  git_commit text
);

CREATE INDEX IF NOT EXISTS documents_tenant_idx ON documents (tenant_id);
CREATE INDEX IF NOT EXISTS documents_acl_idx ON documents USING gin (acl_tags);
CREATE INDEX IF NOT EXISTS versions_document_idx
  ON document_versions (document_id, status);
CREATE INDEX IF NOT EXISTS chunks_version_idx
  ON chunks (document_version_id, ordinal);
CREATE INDEX IF NOT EXISTS chunks_embedding_idx
  ON chunks USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);
