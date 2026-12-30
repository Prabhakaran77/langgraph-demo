/**
 * Typed client for the additive `/api/studio` endpoints.
 *
 * Every function calls the same-origin FastAPI app and relies on its existing
 * authentication boundary. The client never reads or stores credentials; it
 * only renders the response payloads returned by the backend.
 */

import { studioSessionHeaders } from '../lib/studioSession'
import { readError as readSharedError } from './errors'

const JSON_HEADERS = { 'Content-Type': 'application/json' }

const STUDIO_ERROR_OVERRIDES: Record<number, string> = {
  401: 'Sign in to use AI Agent Studio.',
  403: 'You do not have access to this Studio resource.',
  404: 'Studio resource not found.',
}

function readError(response: Response): Promise<string> {
  return readSharedError(response, STUDIO_ERROR_OVERRIDES)
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as T
}

async function studioFetch(
  input: string,
  init: RequestInit = {},
): Promise<Response> {
  return fetch(input, {
    ...init,
    headers: {
      ...((init.headers as Record<string, string> | undefined) ?? {}),
      ...studioSessionHeaders(),
    },
  })
}

// ---------------------------------------------------------------------------
// Shared response shapes
// ---------------------------------------------------------------------------

export interface StudioAdminBox {
  available: boolean
  admin_only?: boolean
  reason?: string
  [key: string]: unknown
}

export interface StudioOverviewCapability {
  available: boolean
  reason?: string
  [key: string]: unknown
}

export interface StudioOverview {
  available: boolean
  model: string
  environment: string
  is_admin: boolean
  capabilities: Record<string, StudioOverviewCapability>
  process_local: boolean
  note: string
}

export interface StudioCorpusDocument {
  id: string
  document_id: string
  title: string
  source: string
  source_type: string
  version: string
  owner: string
  tenant_id: string
  acl_tags: string[]
  tags: string[]
  synthetic: boolean
  language: string
  checksum: string
  size_bytes: number | null
}

export interface StudioIngestionStage {
  stage: string
  status: string
  started_at: string | null
  ended_at: string | null
  duration_ms: number | null
  detail: string
  warnings: string[]
  error: string | null
  reason?: string
}

export interface StudioEmbeddingStatus {
  status: string
  provider: string | null
  provider_label?: string
  model: string | null
  model_id?: string
  dimensions: number | null
  reason: string
}

export interface StudioIndexingStatus {
  status: string
  backend: string
  vector_store: string
  indexed_at: string
  reason: string
}

export interface StudioUploadDocument {
  id: string
  document_id: string
  filename: string
  title: string
  source_type: string
  version: string
  tenant_id: string
  acl_tags: string[]
  tags: string[]
  synthetic: boolean
  language: string
  checksum: string
  size_bytes: number | null
  uploaded_at: string
  block_count: number
  extracted_chars?: number
  extracted_token_estimate?: number
  chunk_count: number
  token_estimate: number
  chunking?: {
    status?: string
    active_strategy?: string | null
    chunk_count?: number
    chunk_size?: number | null
    chunk_overlap?: number | null
    boundary_policy?: string | null
    updated_at?: string | null
    [key: string]: unknown
  }
  vector_count?: number
  page_count?: number
  section_count?: number
  sections?: string[]
  lifecycle?: StudioIngestionStage[]
  embedding?: StudioEmbeddingStatus
  indexing?: StudioIndexingStatus
  durations?: {
    parse_ms?: number | null
    chunk_ms?: number | null
    total_ms?: number
  }
  process_local?: boolean
}

export interface StudioChunkingStrategy {
  strategy: string
  available: boolean
  reason: string
  default_chunk_size: number | null
  default_chunk_overlap: number | null
  unit?: string
  supports_overlap?: boolean
}

export interface StudioFaissStatus {
  available: boolean
  backend: string
  reason?: string
  read_only?: boolean
  index?: { total_vectors: number; dimension: number }
  documents?: Array<{
    document_id: string
    title: string
    version: string
    tenant_id: string
    acl_tags: string[]
    chunk_count: number
  }>
  accessible_document_count?: number
  accessible_chunk_count?: number
  denied_chunk_count?: number
  scanned_chunks?: number
  embedding?: { dimension: number; model: string; available: boolean }
  chunks?: Array<{
    chunk_id: string
    document_id: string
    title: string
    version: string
    page: number | null
    section: string
    tenant_id: string
    acl_tags: string[]
    strategy: string
    content_preview: string
    content_truncated: boolean
    vector_preview?: number[]
    vector_values?: number[]
    vector_dimension?: number
  }>
  chunk_count?: number
  chunks_truncated?: boolean
  vectors?: { available: boolean; reason: string }
  note?: string
}

export interface StudioSessionVector {
  chunk_id: string
  document_id?: string
  filename?: string
  ordinal?: number
  page?: number | null
  section?: string
  content?: string
  content_preview?: string
  content_truncated?: boolean
  char_count?: number
  dimensions: number
  vector_preview?: number[]
  vector_values?: number[]
  vector_norm?: number
  normalized?: boolean
  provider?: string
  provider_label?: string
  model?: string
  model_id?: string
  created_at?: string
  metadata?: Record<string, unknown>
  provenance?: Record<string, unknown>
}

export interface StudioSessionVectorDocument {
  document_id: string
  upload_id?: string
  filename: string
  title: string
  chunk_count: number
  vector_count: number
  embedding: Record<string, unknown>
  workflow_embedding: Record<string, unknown>
  vectors: StudioSessionVector[]
  storage_backend?: string
  persistent?: boolean
}

export interface StudioVectorStore {
  available: boolean
  read_only: boolean
  faiss: StudioFaissStatus
  pgvector: {
    available: boolean
    backend: string
    configured?: boolean
    schema: string
    reason: string
    status?: unknown
  }
  uploads: {
    available: boolean
    count: number
    chunk_count: number
    token_estimate: number
    documents: Array<{
      document_id: string
      filename: string
      source_type: string
      chunk_count: number
      vector_count?: number
      uploaded_at: string
    }>
    process_local?: boolean
  }
  session?: {
    available: boolean
    backend?: string
    persistent?: boolean
    storage_status?: string
    storage_error?: string
    scope: string
    documents: StudioSessionVectorDocument[]
    document_count: number
    vector_count: number
    process_local: boolean
    note: string
  }
  policy_version: string
}

export interface StudioVectorDbColumn {
  column: string
  data_type: string
  udt_name: string
  nullable: boolean
  default: unknown
}

export interface StudioVectorDbTable {
  name: string
  columns: StudioVectorDbColumn[]
}

export interface StudioVectorDbSchema {
  available: boolean
  backend: string
  schema: string
  database: string
  server_version: string
  pgvector_version: string | null
  configured_vector_dimension: number
  tables: StudioVectorDbTable[]
  indexes: Array<{ name: string; definition: string }>
  configuration: Record<string, unknown>
  scope: string
}

export interface StudioVectorExperiment extends StudioSessionVector {
  id: string
  label: string
  document_id: string
  filename: string
  updated_at?: string
  source: 'experiment'
}

export interface StudioVectorDbOverview {
  available: boolean
  backend: string
  persistent: boolean
  process_local: boolean
  schema: StudioVectorDbSchema
  documents: StudioSessionVectorDocument[]
  document_count: number
  chunk_count: number
  vector_count: number
  experiments: StudioVectorExperiment[]
  experiment_count: number
  note: string
}

export interface StudioVectorDbRecordsResponse {
  available: boolean
  backend: string
  records: StudioSessionVector[]
  count: number
  documents: StudioSessionVectorDocument[]
  experiments: StudioVectorExperiment[]
  note: string
}

export interface StudioVectorSearchResult {
  rank: number
  chunk_id: string
  document_id: string
  document_name: string
  version: string
  page: number | null
  section: string
  content: string
  score: number | null
  distance: number | null
  backend: string
  source: 'upload' | 'experiment'
  metadata: Record<string, unknown>
}

export interface StudioVectorSearchResponse {
  available: boolean
  query: string
  metric: string
  top_k: number
  model: string
  model_id: string
  dimensions: number
  embedding: Record<string, unknown>
  results: StudioVectorSearchResult[]
  result_count: number
  explanation: string
  note: string
}

export interface StudioVectorSqlResponse {
  available: boolean
  sql: string
  columns: string[]
  rows: Array<Record<string, unknown>>
  row_count: number
  truncated: boolean
  max_rows: number
  duration_ms: number
  read_only: boolean
  tables: string[]
  note: string
}

export interface StudioVectorCompareResponse {
  available: boolean
  metric: string
  dimensions: number
  same_dimensions: boolean
  left: StudioSessionVector & { source?: string }
  right: StudioSessionVector & { source?: string }
  metrics: Record<string, number | null>
  top_differences: Array<{
    index: number
    left: number
    right: number
    delta: number
    abs_delta: number
  }>
  explanation: string
  note: string
}

export interface StudioVectorExperimentList {
  available: boolean
  backend: string
  table: string
  experiments: StudioVectorExperiment[]
  count: number
  note: string
}

export interface StudioVectorExperimentMutation {
  available: boolean
  record: StudioVectorExperiment
  model?: string
  dimensions?: number
  latency_ms?: number | null
  note?: string
}

export interface StudioVectorTableSummary {
  schema: string
  name: string
  type: string
  row_count: number
  row_count_exact: boolean
  columns: number
  vector_column: string | null
}

export interface StudioVectorTableList {
  available: boolean
  schema: string
  tables: StudioVectorTableSummary[]
  count: number
  note: string
}

export interface StudioVectorTableColumn {
  column: string
  data_type: string
  udt_name: string
  nullable: boolean
  default: unknown
  primary_key: boolean
  foreign_key: {
    schema: string
    table: string
    column: string
  } | null
}

export interface StudioVectorTableIndex {
  name: string
  type: string
  definition: string
  columns: string[]
}

export interface StudioVectorTableStatistics {
  row_count_exact: number
  scoped_row_bytes_exact: number
  table_row_estimate: number | null
  vector_dimensions: Array<{ dimensions: number; records: number }>
  note: string
}

export interface StudioVectorTableMetadata {
  available: boolean
  schema: string
  table: string
  type: string
  columns: StudioVectorTableColumn[]
  indexes: StudioVectorTableIndex[]
  statistics: StudioVectorTableStatistics
  configured_vector_dimension: number
  note: string
}

export interface StudioVectorTableRecords {
  available: boolean
  schema: string
  table: string
  type: string
  columns: StudioVectorTableColumn[]
  rows: Array<Record<string, unknown>>
  page: number
  page_size: number
  total_rows: number
  total_pages: number
  has_next: boolean
  has_previous: boolean
  sort_column: string | null
  sort_direction: string
  search: string
  filter_column: string | null
  filter_value: string
  duration_ms: number
  note: string
}

export interface StudioVectorTableRecord {
  available: boolean
  schema: string
  table: string
  row_id: string
  fields: Record<string, unknown>
  vector_values: number[]
  vector_dimensions: number
  note: string
}

export interface StudioRagOverview {
  available: boolean
  corpus: {
    available: boolean
    reason: string
    manifest_version: string
    document_count: number
    documents: StudioCorpusDocument[]
    policy_version: string
    note?: string
  }
  uploads: {
    available: boolean
    count: number
    documents: StudioUploadDocument[]
    process_local: boolean
    note?: string
  }
  settings: Record<string, unknown>
  retrieval: {
    configured: boolean
    backend: string
    reason: string
  }
  embeddings: {
    offline: {
      available: boolean
      model: string
      dimensions: number[]
      note?: string
    }
    live: {
      available: boolean
      provider: string
      model: string
      reason: string
    }
    ollama: {
      available: boolean
      configured: boolean
      model: string
      reason: string
    }
  }
  chunking: {
    available: boolean
    strategies: StudioChunkingStrategy[]
    fail_closed: string[]
  }
  vector_store: StudioVectorStore
}

export interface StudioUploadResponse extends StudioUploadDocument {
  available: boolean
  uploaded: boolean
  note?: string
}

export interface StudioUploadRequestItem {
  filename: string
  content?: string
  content_base64?: string
}

export interface StudioUploadBatchItem {
  available: boolean
  uploaded: boolean
  filename: string
  title?: string
  document_id?: string
  error?: { message: string; stage: string }
  lifecycle?: StudioIngestionStage[]
  extracted_chars?: number
  extracted_token_estimate?: number
  page_count?: number
  chunk_count?: number
  size_bytes?: number | null
  durations?: StudioUploadDocument['durations']
  embedding?: StudioEmbeddingStatus
  indexing?: StudioIndexingStatus
}

export interface StudioRagClearSessionRemoved {
  uploaded_documents: number
  extracted_documents: number
  chunks: number
  embeddings: number
  vectors: number
  temp_files: number
  experiments?: number
}

export interface StudioRagClearSessionResponse {
  cleared: boolean
  scope: string
  removed: StudioRagClearSessionRemoved
  preserved: {
    shared_corpus_documents: number
    other_callers: boolean
    note: string
  }
  errors: string[]
  note: string
  detail?: string
}

export interface StudioUploadBatchResponse {
  available: boolean
  process_local: boolean
  folder: {
    received: number
    succeeded: number
    failed: number
    total_bytes: number
    duration_ms: number
    note: string
  }
  documents: StudioUploadBatchItem[]
}

export interface StudioDocumentBlock {
  index: number
  page: number | null
  section: string
  char_count: number
  token_estimate: number
  text: string
  text_truncated: boolean
}

export interface StudioPdfPageDiagnostic {
  page: number
  section: string
  raw_line_count: number
  kept_line_count: number
  removed_line_count: number
  removed_lines: string[]
  raw_chars: number
  cleaned_chars: number
  text: string
  text_truncated: boolean
}

export interface StudioDocumentDetail {
  available: boolean
  document: Record<string, unknown>
  original: {
    filename: string
    source_type: string
    size_bytes: number | null
    version: string
    checksum: string
    tenant_id: string
    acl_tags: string[]
    path_available: boolean
  }
  extracted: {
    source_type: string
    block_count: number
    total_chars: number
    token_estimate: number
  }
  normalization: {
    applied: boolean
    original_bytes: number | null
    structured_chars: number
    removed_pdf_lines: number | null
    page_diagnostics: boolean
    original_sample?: string
    note: string
  }
  structure: {
    section_count: number
    sections: string[]
    page_count: number
    pages: number[]
  }
  blocks: StudioDocumentBlock[]
  block_count: number
  blocks_truncated: boolean
  text_limit?: number
  chunks?: Array<{
    chunk_id: string
    ordinal: number
    page: number | null
    section: string
    char_count: number
    token_estimate: number
    content: string
    content_full?: string | null
    content_truncated: boolean
    metadata: Record<string, unknown>
  }>
  chunk_count?: number
  chunks_truncated?: boolean
  lifecycle?: StudioIngestionStage[]
  embedding?: StudioEmbeddingStatus | null
  indexing?: StudioIndexingStatus | null
  durations?: StudioUploadDocument['durations'] | null
  pdf_pages: StudioPdfPageDiagnostic[]
  pdf_pages_truncated: boolean
  pdf_error: string
  process_local: boolean
  note: string
}

export interface StudioExperiment {
  id: string
  name: string
  kind: string
  document_id: string
  document_title: string
  config: Record<string, unknown>
  metrics: Record<string, unknown>
  status: string
  error: string
  created_at: string
  durable: boolean
}

export interface StudioExperimentList {
  available: boolean
  experiments: StudioExperiment[]
  count: number
  scope: string
  durable: boolean
  backend: string
  note: string
}

export interface StudioExperimentRequest {
  name: string
  kind: string
  document_id?: string
  document_title?: string
  config?: Record<string, unknown>
  metrics?: Record<string, unknown>
  status?: string
  error?: string
}

export interface StudioExperimentCompare {
  available: boolean
  left: StudioExperiment
  right: StudioExperiment
  same_document: boolean
  changed: Record<string, boolean>
  stale_downstream: string[]
  requires_reprocessing: boolean
  summary: string
}

export interface StudioChunkPreview {
  chunk_id: string
  ordinal: number
  section: string
  page: number | null
  char_count: number
  token_estimate: number
  preview: string
  preview_truncated: boolean
  content?: string
  content_truncated?: boolean
  parent_context_available: boolean
  metadata: Record<string, unknown>
}

export interface StudioChunkOverlap {
  measured: boolean
  total?: number
  avg?: number
  min?: number
  max?: number
  chunks_with_overlap?: number
  reason?: string
}

export interface StudioChunkingStrategyResult {
  strategy: string
  available: boolean
  reason: string
  chunk_count: number
  total_chars: number
  total_tokens: number
  avg_chars?: number
  min_chars?: number
  max_chars?: number
  latency_ms: number
  preview_count?: number
  chunks_truncated?: boolean
  overlap?: StudioChunkOverlap
  chunks: StudioChunkPreview[]
}

export interface StudioChunkingPersisted {
  document_id: string
  active_strategy: string | null
  chunk_count: number
  chunk_config: Record<string, unknown>
  chunks_updated_at: string | null
  downstream_invalidated: boolean
  note?: string
}

export interface StudioChunkingRun {
  available: boolean
  document: Record<string, unknown>
  requested: {
    strategies: string[]
    chunk_size: number | null
    chunk_overlap: number | null
    boundary_policy?: string
  }
  strategies: StudioChunkingStrategyResult[]
  persisted?: StudioChunkingPersisted
  latency_ms: number
  measurement: { source: string; process_local: boolean }
}

export interface StudioEmbeddingCandidate {
  provider: string
  model: string
  dimensions: number
  available: boolean
  reason: string
  live: boolean
  adapter?: string
  sample_count?: number
  query_latency_ms?: number
  document_latency_ms?: number
  latency_ms?: number
  similarities?: number[]
  avg_similarity?: number
  top_match?: { index: number; similarity: number } | null
  vector_norm?: number
  vector_bytes_estimate?: number
  storage_bytes_estimate?: number
  vector_preview?: number[]
  query_vector_preview?: number[]
  vector_values?: number[]
  query_vector_values?: number[]
  offline_probe?: boolean
  note?: string
}

export interface StudioEmbeddingPersisted {
  document_id: string
  workflow_embedding: Record<string, unknown>
  vector_count: number
  downstream_invalidated: boolean
  storage?: {
    persistent?: boolean
    backend?: string
    table?: string
    stored_total?: number
    deleted_obsolete?: number
    replaced_incompatible?: boolean
    reason?: string
  }
}

export interface StudioEmbeddingCompare {
  available: boolean
  source: string
  document: Record<string, unknown> | null
  persisted?: StudioEmbeddingPersisted
  vector_count?: number
  sample_count: number
  query: string
  candidates: StudioEmbeddingCandidate[]
  settings: Record<string, unknown>
  process_local: boolean
  tokenization: { available: boolean; reason: string }
  vector_preview_note: string
  note: string
}

export interface StudioModelExplanation {
  architecture?: string
  processing?: string
  pooling?: string
  normalization?: string
  token_level_vectors?: boolean
}

export interface StudioEmbeddingModel {
  id: string
  provider: string
  provider_label: string
  display_name?: string
  model: string
  local: boolean
  installed?: boolean
  available: boolean
  reason: string
  dimensions: number | null
  native_dimensions?: number | null
  reference_dimensions?: number | null
  dimensions_verified?: boolean
  max_dimensions?: number | null
  supported_dimensions?: number[] | null
  suitable_for?: string
  architecture?: string
  family?: string
  size_bytes?: number | null
  token_level_vectors?: boolean
  offline_probe?: boolean
  test_required?: boolean
  input_token_limit?: number | null
  explanation?: StudioModelExplanation
}

export interface StudioOllamaSuggestion {
  model: string
  dimensions: number
  suitable_for: string
}

export interface StudioEmbeddingProvider {
  provider: string
  provider_label: string
  local: boolean
  configured?: boolean
  installed?: boolean
  live_allowed?: boolean
  reachable: boolean
  available: boolean
  auth_failed?: boolean
  error_code?: string
  reason: string
  setup: string
  models: StudioEmbeddingModel[]
  suggested?: StudioOllamaSuggestion[]
}

export interface StudioEmbeddingModelsResponse {
  available: boolean
  providers: StudioEmbeddingProvider[]
  models: StudioEmbeddingModel[]
  note: string
}

export interface StudioEmbeddingToken {
  index: number
  text: string
  start: number | null
  end: number | null
  id: number | null
  special?: boolean
}

export interface StudioTokenization {
  available: boolean
  provider: string
  model: string
  text: string
  tokens: StudioEmbeddingToken[]
  token_count: number | null
  tokenizer: string
  vocab_size?: number | null
  reason: string
  note: string
}

export interface StudioTokenRepresentation {
  available: boolean
  reason?: string
  provider?: string
  model?: string
  tokens: Array<{
    index: number
    text: string
    id: number
    dimensions: number
    vector_preview: number[]
    norm: number
  }>
  note?: string
}

export interface StudioEmbeddingModelTest {
  available: boolean
  provider: string
  provider_label?: string
  model: string
  model_id?: string
  reason?: string
  dimensions?: number
  latency_ms?: number
  vector_preview?: number[]
  vector_norm?: number
  observed_unit_length?: boolean
  explanation?: StudioModelExplanation
  offline_probe?: boolean
}

export interface StudioEmbeddingChunkResult {
  chunk_id: string
  ordinal: number
  page?: number | null
  section?: string | null
  status: string
  char_count: number
  content_preview: string
  content_truncated: boolean
  dimensions: number
  vector_preview: number[]
  vector_values: number[]
  vector_norm: number
  normalized: boolean
  provider: string
  provider_label: string
  model: string
  model_id: string
  offline_probe?: boolean
}

export interface StudioEmbeddingGenerateResponse {
  available: boolean
  document: Record<string, unknown>
  provider: string
  provider_label: string
  model: string
  model_id: string
  dimensions: number
  latency_ms: number
  observed_unit_length: boolean
  explanation?: StudioModelExplanation
  offline_probe?: boolean
  results: StudioEmbeddingChunkResult[]
  persisted?: StudioEmbeddingPersisted & {
    replaced_incompatible?: boolean
    previous_model_id?: string | null
    previous_dimensions?: number | null
    invalidation_note?: string
  }
  chunk_count: number
  embedded_count: number
  note: string
}

export interface StudioEmbeddingModelCompareResult {
  available: boolean
  provider: string
  provider_label?: string
  model: string
  model_id?: string
  reason?: string
  dimensions?: number
  latency_ms?: number
  vector_preview?: number[]
  vector_values?: number[]
  vector_norm?: number
  observed_unit_length?: boolean
  explanation?: StudioModelExplanation
  offline_probe?: boolean
}

export interface StudioEmbeddingModelComparison {
  available: boolean
  text: string
  chunk_id: string | null
  results: StudioEmbeddingModelCompareResult[]
  note: string
}

export interface StudioEmbeddingSimilarity {
  available: boolean
  provider: string
  provider_label: string
  model: string
  model_id: string
  dimensions: number
  latency_ms: number
  sentences: Array<{
    index: number
    text: string
    vector_preview: number[]
    vector_values: number[]
    norm: number
  }>
  matrix: Array<Array<number | null>>
  pairs: Array<{ a: number; b: number; similarity: number }>
  observed_unit_length: boolean
  explanation?: StudioModelExplanation
  offline_probe?: boolean
  note: string
}

export interface StudioEmbeddingInfluence {
  available: boolean
  method: string
  source: string
  provider: string
  provider_label: string
  model: string
  model_id: string
  dimensions: number
  latency_ms: number
  token: { index: number; text: string; start: number; end: number; id: number | null }
  original_text: string
  masked_text: string
  original_vector_preview: number[]
  masked_vector_preview: number[]
  original_vector_values: number[]
  masked_vector_values: number[]
  cosine_similarity: number | null
  distance: number | null
  l2_distance: number
  max_abs_delta: number
  changed_dimensions: Array<{
    index: number
    original: number
    masked: number
    delta: number
  }>
  explanation?: StudioModelExplanation
  note: string
}

export interface StudioOllamaPullJob {
  job_id: string
  model: string
  status: 'queued' | 'pulling' | 'success' | 'failed'
  completed: number
  total: number
  percent: number
  detail: string
  error: string
}

export interface StudioRetrievalHit {
  document_id: string
  title: string
  version: string
  chunk_id: string
  snippet: string
  page?: number
  section?: string
  score?: number
  rank?: number
  backend?: string
}

export interface StudioRetrievalScope {
  document_id: string | null
  kind: string
  title: string
  restricted: boolean
}

export interface StudioRerankRecord {
  chunk_id?: string
  document_id?: string
  title?: string
  filename?: string
  page?: number | null
  section?: string
  source?: string
  snippet?: string
  rank?: number | null
  score?: number | null
  backend?: string
}

export interface StudioRerankSummary {
  enabled: boolean
  strategy: string
  reranker: string
  model?: string
  model_name?: string
  retrieval_top_k: number
  rerank_top_n: number
  candidate_k: number
  candidate_count: number
  backend_candidate_count?: number
  output_count: number
  source_backend: string
  fallback_used: boolean
  fallback_reason: string
  fallback_reranker?: string
  proxy: boolean
  reordered: boolean
  dropped_unauthorized: number
  rejected_outputs: number
  latency_ms: number
  prompt_chars?: number
  initial_order_simulated?: boolean
  demo_permutation?: string
  original_retrieval_order?: StudioRerankRecord[]
  before?: StudioRerankRecord[]
  after?: StudioRerankRecord[]
}

export interface StudioRetrievalResponse {
  available: boolean
  source: string
  scope?: StudioRetrievalScope
  sources_used?: string[]
  technique: string
  query: string
  reason?: string
  rewritten_query?: string | null
  subqueries?: string[] | null
  k?: number
  latency_ms?: number
  backend?: string
  hits: StudioRetrievalHit[]
  hit_count?: number
  zero_hit?: boolean
  top_score?: number | null
  candidate_count?: number
  denied_count?: number
  fallback_used?: boolean
  primary_error_category?: string
  rerank?: StudioRerankSummary | null
  optional_reranking?: {
    enabled: boolean
    strategy: string
    retrieval_top_k: number
    rerank_top_n: number
    fallback_used: boolean
    fallback_reason: string
    proxy: boolean
    initial_count: number
    final_count: number
  }
  policy_version: string
  corpus?: { size: number; configured_backend: string }
  notes?: string[]
  process_local?: boolean
  query_processing?: {
    original: string
    rewritten: string | null
    subqueries: string[] | null
    technique: string
    backend: string
  }
  embedding?: {
    available: boolean
    backend?: string
    model?: string
    model_id?: string
    dimensions?: number | null
    vector_preview?: number[]
    latency_ms?: number
    reason?: string
    note?: string
  }
  authorization?: {
    policy_version: string
    authorized_hits: number
    candidate_count: number
    denied_count: number
  }
  score_summary?: {
    top: number | null
    min: number | null
    max: number | null
    interpretation: string
  }
}

export interface StudioWorkflowNode {
  id: string
  name: string
  type: string
  is_entry: boolean
  is_exit: boolean
}

export interface StudioWorkflowEdge {
  source: string
  target: string
  conditional: boolean
  label?: string
}

export interface StudioStateField {
  name: string
  title?: string
  type?: string
}

export interface StudioWorkflowResponse {
  available: boolean
  reason: string
  runtime: {
    model: string
    demo_available: boolean
    checkpointed: boolean
    checkpoint: Record<string, unknown>
  }
  nodes: StudioWorkflowNode[]
  edges: StudioWorkflowEdge[]
  node_count?: number
  edge_count?: number
  conditional_routes: Array<{
    source: string
    routes: Array<{ target: string; label: string }>
  }>
  state: {
    available: boolean
    fields: StudioStateField[]
    field_count?: number
    channels: string[]
    channel_count?: number
    internal_channel_count?: number
    note?: string
  }
  process_local?: boolean
  note?: string
}

export interface StudioToolUsageEntry {
  calls: number
  success: number
  failed: number
  blocked: number
  total_duration_ms: number
  avg_duration_ms: number
  success_rate: number
  last_seen: string
}

export interface StudioToolItem {
  name: string
  description: string
  risk: string
  required_tags: string[]
  requires_approval: boolean
  input_schema?: Record<string, unknown>
  caller_allowed: boolean
  usage: StudioToolUsageEntry
}

export interface StudioToolsResponse {
  available: boolean
  reason: string
  tools: StudioToolItem[]
  tool_count: number
  approval_required_count?: number
  caller: {
    principal_id: string
    tenant_id: string
    allowed_count: number
  }
  usage: {
    available: boolean
    by_tool: Record<string, StudioToolUsageEntry>
    total_calls: number
    trace_count: number
    process_local?: boolean
    note?: string
  }
  note?: string
}

export interface StudioProviderModel {
  name: string
  provider: string
  context_window: number
  capabilities: string[]
  local: boolean
  available: boolean
  input_cost_per_1k: number
  output_cost_per_1k: number
}

export interface StudioRoutingDecision {
  task: string
  candidates: string[]
  available: boolean
  model: string
  reason: string
  estimated_max_cost: number | null
}

export interface StudioLlmResponse {
  available: boolean
  reason: string
  active_model: string
  is_admin: boolean
  providers: StudioProviderModel[]
  router: {
    policy: Record<string, string[]>
    max_cost_usd: number | null
    decisions: StudioRoutingDecision[]
    note?: string
  }
  vllm: Record<string, unknown> & {
    configured?: boolean
    model?: string
    api_key_configured?: boolean
    allow_live?: boolean
    live?: boolean
    note?: string
  }
  live_execution: { available: boolean; reason: string; note?: string }
  usage: StudioAdminBox
  costs: StudioAdminBox
  llm: StudioAdminBox
  jobs: StudioAdminBox
  process_local?: boolean
  note?: string
}

export interface StudioSessionSummary {
  session_id: string
  demo_mode: boolean
  updated_at: string
  created_at: string
  turn_count: number
  has_history: boolean
  has_pending_approval: boolean
}

export interface StudioSessionsResponse {
  available: boolean
  reason: string
  sessions: StudioSessionSummary[]
  count: number
  durable?: boolean
  store_backend?: string
  note?: string
}

export interface StudioSessionDetailResponse {
  available: boolean
  reason: string
  session: StudioSessionSummary & { history: Array<Record<string, unknown>> }
  state_summary: {
    available: boolean
    keys: string[]
    field_count: number
    message_count: number
    has_pending_approval: boolean
    pending_approval_tools?: string[]
    note?: string
  }
  projection?: string
  note?: string
}

export interface StudioCheckpointItem {
  checkpoint_id: string
  parent_checkpoint_id: string
  checkpoint_ns: string
  source: string
  step: number | null
  created_at: string
  channel_count: number
  channels: string[]
  channel_version_count: number
  pending_write_count: number
  pending_write_channels: Record<string, number>
}

export interface StudioCheckpointsResponse {
  available: boolean
  reason: string
  session_id: string
  checkpoints: StudioCheckpointItem[]
  count: number
  note?: string
}

export interface StudioMemoryRecord {
  id: string
  session_id: string
  tenant_id: string
  principal_id: string
  role: string
  content: string
  created_at: string
  metadata?: Record<string, unknown>
  [key: string]: unknown
}

export interface StudioMemoryRecordsResponse {
  available: boolean
  reason: string
  records: StudioMemoryRecord[]
  count: number
  query: string
  mode: string
  session_id?: string | null
  tenant_scoped?: boolean
  note?: string
}

export interface StudioSecurityResponse {
  available: boolean
  reason: string
  is_admin: boolean
  guardrails: {
    prompt_injection_patterns: string[]
    unsafe_patterns: string[]
    pii_types: string[]
    pii_redaction: boolean
  }
  permission_matrix: Array<{
    name: string
    risk: string
    required_tags: string[]
    requires_approval: boolean
    caller_allowed: boolean
  }>
  approvals: StudioAdminBox & {
    items: Array<Record<string, unknown>>
    summary: Record<string, unknown> | null
    count: number
  }
  audit: StudioAdminBox & {
    items: Array<Record<string, unknown>>
    summary: Record<string, unknown> | null
    count: number
  }
  jobs: StudioAdminBox & {
    items: Array<Record<string, unknown>>
    summary: Record<string, unknown> | null
    count: number
    kinds?: string[]
  }
  note?: string
}

export interface StudioSecurityInspectResponse {
  available: boolean
  allowed: boolean
  risk: string
  reasons: string[]
  redacted: boolean
  length: number
  process_local: boolean
  note: string
}

export interface StudioDatasetCase {
  id?: string
  question: string
  answer_preview?: string
  context_preview?: string
  expected?: Array<{ document_id: string; section: string; page?: number }>
  expected_terms?: string[]
  tags?: string[]
  forbidden_document_ids?: string[]
}

export interface StudioDatasetSummary {
  available: boolean
  reason: string
  path: string
  version?: string
  dataset_id?: string
  status?: string
  labels_reviewed?: boolean
  created?: string
  manifest?: string
  notes?: string
  coverage?: Record<string, unknown>
  case_count: number
  cases: StudioDatasetCase[]
}

export interface StudioDatasetsResponse {
  available: boolean
  reason: string
  gold_set: StudioDatasetSummary
  answer_cases: StudioDatasetSummary
  note: string
}

export interface StudioEvaluationReport {
  available: boolean
  reason?: string
  gold_version?: string
  retrieval?: {
    cases: number
    k: number
    metrics: Record<string, number>
    measured?: boolean
    per_case?: Array<Record<string, unknown>>
  }
  answers?: {
    cases: number
    metrics: Record<string, number>
    hallucination_risk?: { low: number; medium: number; high: number }
    per_case?: Array<Record<string, unknown>>
  }
  release_gate?: { passed: boolean; checks: Record<string, boolean> }
  contamination?: {
    dataset_items?: number
    corpus_items?: number
    overlap: string[]
    contaminated: boolean
    overlap_ratio: number
  }
  k?: number
  evidence?: string
  live?: boolean
  measured?: { duration_ms: number; timestamp: string; source: string; k: number }
  note?: string
}

export interface StudioTraceSummary {
  trace_id: string
  session_id: string
  request_id: string
  turn_id: string
  surface: string
  model: string
  status: string
  started_at: string
  finished_at: string | null
  duration_ms: number | null
  node_count: number
  llm_calls: number
  tool_calls: number
  span_count: number
  token_totals: {
    input_tokens: number
    output_tokens: number
    total_tokens: number
  }
  verification: string | null
  score: number | null
  best_score: number | null
  threshold: number | null
  execution_status: string | null
  correction_attempts: number
  citations: number
  approval_required: boolean
  error_type: string | null
  process_local?: boolean
}

export interface StudioTraceSpan {
  id: string
  kind: string
  name: string
  source: string
  status: string
  started_at: string
  ended_at: string | null
  duration_ms: number
  error_type: string | null
  attributes: Record<string, unknown>
}

export interface StudioTraceDebugChunk {
  marker: string
  rank: number
  document_id: string
  title: string
  version: string
  page?: number | null
  section: string
  chunk_id: string
  score: number | null
  backend: string
  rerank_score: number | null
  rank_before: number | null
  rank_after: number | null
  content: string
  content_truncated: boolean
  selection: string
}

export interface StudioTraceDebugRetrievalRun {
  id: string
  attempt: number
  query: string
  backend: string
  latency_ms?: number | null
  hit_count?: number | null
  candidate_count?: number | null
  denied_count?: number | null
  top_score?: number | null
  policy_version?: string | null
  fallback_used?: boolean | null
  chunks: StudioTraceDebugChunk[]
  chunks_truncated?: boolean
  citations?: Array<Record<string, unknown>>
  filtered?: Record<string, unknown>
}

export interface StudioTraceDebugContextRun {
  id: string
  attempt: number
  retrieval_run_ids: string[]
  combined: string
  chars: number
  input_tokens: number | null
  llm_call_id: string | null
  context_window: string
  truncation: string
  deduplication: string
}

export interface StudioTraceDebugLlmMessage {
  role: string
  content: string
  tool_calls?: Array<{ name: string; id: string; args: string }>
}

export interface StudioTraceDebugLlmCall {
  id: string
  node: string
  attempt: number
  model: string
  provider: string
  messages: StudioTraceDebugLlmMessage[]
  parameters: Record<string, unknown>
  response: string
  tool_calls: Array<{ name: string; id: string; args: string }>
  generation_count: number
  usage: {
    input_tokens: number
    output_tokens: number
    total_tokens: number
  }
  latency_ms: number | null
  status: string
  error_type: string | null
}

export interface StudioTraceDebugEvaluation {
  score: number
  passed: boolean
  threshold?: number | null
  verification_status: string
  judge_passed?: boolean | null
  judge_fallback?: boolean
  needs_replan?: boolean
  issues: string[]
  feedback: string
  evaluation_reason: string
  suggested_correction: string
  dimensions: Record<string, number>
  failed_criteria: Array<{ criterion: string; reason: string }>
  strengths: string[]
  scoring_uncertainty: string
}

export interface StudioTraceDebugAttempt {
  index: number
  label: string
  status: string
  response_evaluated: string
  model: string
  model_id: string
  dimensions?: number | null
  executor_error: string
  evaluation: StudioTraceDebugEvaluation
  best_response: string
  best_score?: number | null
  retrieval_run_ids: string[]
  new_chunk_ids: string[]
  retrieval_repeated: boolean
  retry_triggered: boolean
  correction_summary?: { attempt: number; target: string } | null
  next_response: string
}

export interface StudioTraceDebugCorrection {
  attempt: number
  after_attempt_index: number | null
  target: string
  feedback: string
  instructions: string
  previous_response: string
  previous_score: number | null
  previous_issues: string[]
  next_response: string
  retrieval_repeated: boolean
  new_chunk_ids: string[]
  execution_status: string
  next_evaluation_index?: number
}

export interface StudioTraceDebugFinal {
  response: string
  citations: Array<Record<string, unknown>>
  claim_map: Array<Record<string, unknown>>
  score: number | null
  best_score: number | null
  threshold: number | null
  verification: string | null
  execution_status: string | null
  duration_ms: number | null
}

export interface StudioTraceDebug {
  query: {
    original: string
    retrieval_queries: string[]
    transformations: Array<Record<string, unknown>>
    plan: Record<string, unknown> | null
    not_captured: string[]
  }
  retrieval: {
    runs: StudioTraceDebugRetrievalRun[]
    not_captured: string[]
  }
  reranking: {
    records: Array<Record<string, unknown>>
    not_captured: string[]
  }
  context: { runs: StudioTraceDebugContextRun[] }
  llm: { calls: StudioTraceDebugLlmCall[] }
  attempts: StudioTraceDebugAttempt[]
  corrections: StudioTraceDebugCorrection[]
  final: StudioTraceDebugFinal
  not_captured: string[]
}

export interface StudioTraceStage {
  id: string
  stage: string
  label: string
  status: string
  started_at: string
  ended_at: string | null
  duration_ms: number
  input_summary: string
  output_summary: string
  metadata: Record<string, unknown>
  errors: string[]
  retries: number
}

export interface StudioTraceRoutingDecision {
  id?: string
  source: string
  decision: string
  selected: string[]
  reason: string
  reason_available: boolean
  metadata?: Record<string, unknown>
  recorded_at?: string
}

export interface StudioTraceToolCall {
  id: string
  name: string
  description: string
  status: string
  success: boolean
  blocked: boolean
  started_at: string | null
  ended_at: string | null
  duration_ms: number | null
  args: Record<string, unknown>
  args_redacted: boolean
  output: string
  output_chars: number
  output_truncated: boolean
  errors: string[]
  error_category: string | null
  attempts: number
  retries: number
  retrieval: Record<string, unknown>
  citations: Array<Record<string, unknown>>
  source: string
}

export interface StudioTracePromptSection {
  index: number
  role: string
  label: string
  content: string
  chars: number
  tokens: number | null
  token_note?: string
  source: string
  reconstructed: boolean
  tool_calls?: Array<{ name: string; id: string; args: string }>
}

export interface StudioTracePromptCall {
  id: string
  node: string
  attempt: number
  model: string
  provider: string
  status: string
  latency_ms: number | null
  parameters: Record<string, unknown>
  sections: StudioTracePromptSection[]
  message_count: number
  total_chars: number
  response: string
  tool_calls: Array<{ name: string; id: string; args: string }>
  usage: Record<string, unknown>
  error_type: string | null
  source: string
  reconstructed: boolean
}

export interface StudioTracePromptInsight {
  available: boolean
  reason: string
  calls: StudioTracePromptCall[]
  context_sections: Array<Record<string, unknown>>
  tool_definitions_captured: boolean
  tool_definitions_note: string
  not_captured: string[]
}

export interface StudioTraceTokenInsight {
  usage_available: boolean
  totals: {
    input_tokens: number
    output_tokens: number
    total_tokens: number
  }
  calls: Array<Record<string, unknown>>
  context_runs: Array<Record<string, unknown>>
  context_limit: number | null
  context_window_source: string
  remaining_context_tokens: number | null
  tokenizer: { exact_token_ids: boolean; reason: string }
  truncation: {
    decisions: unknown[]
    captured: boolean
    reason: string
  }
  not_captured: string[]
}

export interface StudioTraceGraphPath {
  available: boolean
  executed_nodes: Array<{
    node: string
    status: string
    route_from: string | null
    started_at: string | null
    ended_at: string | null
    duration_ms: number | null
    source: string
    conditional: boolean
    state_changes: Record<string, unknown>
  }>
  transitions: Array<{
    source: string
    target: string
    conditional: boolean
    status: string
    occurred_at: string | null
  }>
  executed_node_names: string[]
  failed_nodes: string[]
  note: string
}

export interface StudioTraceCostInsight {
  available: boolean
  estimated: boolean
  amount_usd: number | null
  input_cost_per_1k?: number
  output_cost_per_1k?: number
  pricing_source?: string
  reason: string
}

export interface StudioTraceDetail extends StudioTraceSummary {
  spans: StudioTraceSpan[]
  debug?: StudioTraceDebug
  stages?: StudioTraceStage[]
  stage_count?: number
  routing?: {
    decisions: StudioTraceRoutingDecision[]
    not_captured: string[]
  }
  tools?: StudioTraceToolCall[]
  prompt?: StudioTracePromptInsight
  tokens?: StudioTraceTokenInsight
  graph_path?: StudioTraceGraphPath
  cost?: StudioTraceCostInsight
}

export interface StudioTraceListResponse {
  available: boolean
  traces: StudioTraceSummary[]
  count: number
  total?: number
  offset?: number
  session_id?: string
  limit: number
  store: Record<string, unknown>
  process_local: boolean
  scope: string
  note: string
}

export interface StudioTraceDetailResponse {
  available: boolean
  trace: StudioTraceDetail
  process_local: boolean
  scope: string
}

export interface StudioInfrastructureResponse {
  available: boolean
  reason: string
  runtime: {
    model: string
    environment: string
    tracing_enabled: boolean
    platform_available: boolean
    demo_available: boolean
    max_correction_attempts: number
  }
  topology: Record<string, unknown>
  checkpoint: Record<string, unknown>
  telemetry: Record<string, unknown>
  langsmith: Record<string, unknown>
  jobs: StudioAdminBox & {
    kinds?: string[]
    worker?: Record<string, unknown>
    summary?: Record<string, unknown>
  }
  mcp: StudioAdminBox & { status?: Record<string, unknown> }
  traces: Record<string, unknown>
  artifacts: {
    available: boolean
    items: Array<{
      path: string
      exists: boolean
      kind: string | null
      size_bytes: number | null
      modified_at: string | null
    }>
    existing_count: number
    total_count: number
    note?: string
  }
  is_admin: boolean
  note?: string
}

export interface StudioAnalyticsResponse {
  available: boolean
  reason: string
  scope: string
  is_admin: boolean
  caller: {
    trace_count: number
    statuses: Record<string, number>
    error_count: number
    error_rate: number
    duration: {
      samples: number
      avg_ms: number | null
      p50_ms: number | null
      p95_ms: number | null
      min_ms: number | null
      max_ms: number | null
    }
    latency_by_node: Record<string, Record<string, unknown>>
    latency_by_model: Record<string, Record<string, unknown>>
    token_totals: {
      input_tokens: number
      output_tokens: number
      total_tokens: number
    }
    node_count: number
    llm_calls: number
    tool_calls: number
    tool_usage: Record<
      string,
      { calls: number; success: number; failed: number; blocked: number; avg_duration_ms: number }
    >
    errors_by_type: Record<string, number>
    evaluations: { verified: number; failed: number; awaiting_approval: number }
    corrections: number
  }
  trace_store: Record<string, unknown>
  platform_usage: StudioAdminBox
  platform_costs: StudioAdminBox
  platform_llm: StudioAdminBox
  platform_metrics: StudioAdminBox
  telemetry: Record<string, unknown>
  process_local: boolean
  note: string
}

// ---------------------------------------------------------------------------
// Requests
// ---------------------------------------------------------------------------

export interface StudioUploadRequest {
  filename: string
  content?: string
  content_base64?: string
}

export interface StudioChunkingRequest {
  document_id: string
  strategies: string[]
  chunk_size?: number
  chunk_overlap?: number
  boundary_policy?: 'continuous' | 'page_aware'
}

export interface StudioEmbeddingRequest {
  texts?: string[]
  query?: string
  document_id?: string
  dimensions?: number[]
}

export interface StudioEmbeddingModelSpec {
  provider: string
  model: string
  dimensions?: number
}

export interface StudioEmbeddingGenerateRequest extends StudioEmbeddingModelSpec {
  document_id: string
  chunk_ids?: string[]
}

export interface StudioEmbeddingCompareModelsRequest {
  models: StudioEmbeddingModelSpec[]
  text?: string
  document_id?: string
  chunk_id?: string
  dimensions?: number
}

export interface StudioEmbeddingSimilarityRequest extends StudioEmbeddingModelSpec {
  sentences: string[]
}

export interface StudioEmbeddingInfluenceRequest extends StudioEmbeddingModelSpec {
  text: string
  token_index?: number
  word?: string
}

export interface StudioRetrievalRequest {
  query: string
  k?: number
  source?: 'configured' | 'uploads' | 'both'
  technique?: string
  document_id?: string
  retrieval_top_k?: number
  rerank_top_n?: number
  rerank_strategy?: string
  enable_reranking?: boolean
}

export interface StudioRerankStrategyInfo {
  id: string
  label: string
  description: string
  how_it_works: string
  requirement: string
  best_for: string
  available: boolean
  status: string
  model: string
  missing: string[]
  setup_instructions: string[]
}

export interface StudioRerankStrategiesResponse {
  strategies: StudioRerankStrategyInfo[]
  llm_provider: string
  llm_model: string
  cross_encoder_model: string
}

function withQuery(
  path: string,
  params: Record<string, string | number | undefined | null>,
): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    query.set(key, String(value))
  }
  const encoded = query.toString()
  return encoded ? `${path}?${encoded}` : path
}

// ---------------------------------------------------------------------------
// Endpoints
// ---------------------------------------------------------------------------

export async function getStudioOverview(): Promise<StudioOverview> {
  return readJson<StudioOverview>(await studioFetch('/api/studio/overview'))
}

export async function getStudioRag(): Promise<StudioRagOverview> {
  return readJson<StudioRagOverview>(await studioFetch('/api/studio/rag'))
}

export async function getStudioRerankStrategies(): Promise<StudioRerankStrategiesResponse> {
  return readJson<StudioRerankStrategiesResponse>(
    await studioFetch('/api/studio/rag/rerank-strategies'),
  )
}

export async function getStudioDocument(
  documentId: string,
  textLimit?: number,
): Promise<StudioDocumentDetail> {
  const suffix = textLimit
    ? `?text_limit=${encodeURIComponent(String(textLimit))}`
    : ''
  return readJson<StudioDocumentDetail>(
    await studioFetch(
      `/api/studio/rag/documents/${encodeURIComponent(documentId)}${suffix}`,
    ),
  )
}

export async function uploadStudioDocument(
  payload: StudioUploadRequest,
): Promise<StudioUploadResponse> {
  return readJson<StudioUploadResponse>(
    await studioFetch('/api/studio/rag/documents', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function uploadStudioDocuments(
  documents: StudioUploadRequestItem[],
): Promise<StudioUploadBatchResponse> {
  return readJson<StudioUploadBatchResponse>(
    await studioFetch('/api/studio/rag/documents/batch', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ documents }),
    }),
  )
}

export async function runStudioChunking(
  payload: StudioChunkingRequest,
): Promise<StudioChunkingRun> {
  return readJson<StudioChunkingRun>(
    await studioFetch('/api/studio/rag/chunking/run', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function compareStudioEmbeddings(
  payload: StudioEmbeddingRequest,
): Promise<StudioEmbeddingCompare> {
  return readJson<StudioEmbeddingCompare>(
    await studioFetch('/api/studio/rag/embedding/compare', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function getStudioEmbeddingModels(
  refresh = false,
): Promise<StudioEmbeddingModelsResponse> {
  return readJson<StudioEmbeddingModelsResponse>(
    await studioFetch(
      `/api/studio/rag/embedding/models${refresh ? '?refresh=true' : ''}`,
    ),
  )
}

export async function testStudioEmbeddingModel(
  payload: StudioEmbeddingModelSpec,
): Promise<StudioEmbeddingModelTest> {
  return readJson<StudioEmbeddingModelTest>(
    await studioFetch('/api/studio/rag/embedding/test', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function tokenizeStudioEmbeddingText(
  payload: StudioEmbeddingModelSpec & { text: string },
): Promise<StudioTokenization> {
  return readJson<StudioTokenization>(
    await studioFetch('/api/studio/rag/embedding/tokenize', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function getStudioTokenRepresentations(
  payload: StudioEmbeddingModelSpec & { text: string },
): Promise<StudioTokenRepresentation> {
  return readJson<StudioTokenRepresentation>(
    await studioFetch('/api/studio/rag/embedding/token-representations', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function generateStudioEmbeddings(
  payload: StudioEmbeddingGenerateRequest,
): Promise<StudioEmbeddingGenerateResponse> {
  return readJson<StudioEmbeddingGenerateResponse>(
    await studioFetch('/api/studio/rag/embedding/generate', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function compareStudioEmbeddingModels(
  payload: StudioEmbeddingCompareModelsRequest,
): Promise<StudioEmbeddingModelComparison> {
  return readJson<StudioEmbeddingModelComparison>(
    await studioFetch('/api/studio/rag/embedding/compare-models', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function runStudioEmbeddingSimilarity(
  payload: StudioEmbeddingSimilarityRequest,
): Promise<StudioEmbeddingSimilarity> {
  return readJson<StudioEmbeddingSimilarity>(
    await studioFetch('/api/studio/rag/embedding/similarity', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function runStudioEmbeddingInfluence(
  payload: StudioEmbeddingInfluenceRequest,
): Promise<StudioEmbeddingInfluence> {
  return readJson<StudioEmbeddingInfluence>(
    await studioFetch('/api/studio/rag/embedding/influence', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function startStudioOllamaPull(
  model: string,
): Promise<StudioOllamaPullJob> {
  return readJson<StudioOllamaPullJob>(
    await studioFetch('/api/studio/rag/embedding/ollama/pull', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ model }),
    }),
  )
}

export async function getStudioOllamaPull(
  jobId: string,
): Promise<StudioOllamaPullJob> {
  return readJson<StudioOllamaPullJob>(
    await studioFetch(
      `/api/studio/rag/embedding/ollama/pull/${encodeURIComponent(jobId)}`,
    ),
  )
}

export async function getStudioVectorStore(): Promise<StudioVectorStore> {
  return readJson<StudioVectorStore>(await studioFetch('/api/studio/rag/vector-store'))
}

export async function getStudioVectorDatabase(): Promise<StudioVectorDbOverview> {
  return readJson<StudioVectorDbOverview>(
    await studioFetch('/api/studio/rag/vector-db'),
  )
}

export async function getStudioVectorRecords(
  documentId?: string,
  limit = 200,
): Promise<StudioVectorDbRecordsResponse> {
  return readJson<StudioVectorDbRecordsResponse>(
    await studioFetch(
      withQuery('/api/studio/rag/vector-db/records', {
        document_id: documentId,
        limit,
      }),
    ),
  )
}

export async function searchStudioVectors(payload: {
  query: string
  top_k?: number
  metric?: string
  document_id?: string
  include_experiments?: boolean
}): Promise<StudioVectorSearchResponse> {
  return readJson<StudioVectorSearchResponse>(
    await studioFetch('/api/studio/rag/vector-db/search', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function runStudioVectorSql(
  sqlText: string,
): Promise<StudioVectorSqlResponse> {
  return readJson<StudioVectorSqlResponse>(
    await studioFetch('/api/studio/rag/vector-db/sql', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ sql: sqlText }),
    }),
  )
}

export async function compareStudioVectors(payload: {
  left_id: string
  right_id: string
  metric?: string
}): Promise<StudioVectorCompareResponse> {
  return readJson<StudioVectorCompareResponse>(
    await studioFetch('/api/studio/rag/vector-db/compare', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function listStudioVectorExperiments(): Promise<StudioVectorExperimentList> {
  return readJson<StudioVectorExperimentList>(
    await studioFetch('/api/studio/rag/vector-db/experiments'),
  )
}

export async function createStudioVectorExperiment(payload: {
  label?: string
  content: string
}): Promise<StudioVectorExperimentMutation> {
  return readJson<StudioVectorExperimentMutation>(
    await studioFetch('/api/studio/rag/vector-db/experiments', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function updateStudioVectorExperiment(
  experimentId: string,
  payload: { label?: string; content?: string },
): Promise<StudioVectorExperimentMutation> {
  return readJson<StudioVectorExperimentMutation>(
    await studioFetch(
      `/api/studio/rag/vector-db/experiments/${encodeURIComponent(experimentId)}`,
      {
        method: 'PATCH',
        headers: JSON_HEADERS,
        body: JSON.stringify(payload),
      },
    ),
  )
}

export async function deleteStudioVectorExperiment(
  experimentId: string,
): Promise<{ available: boolean; deleted: boolean; id: string }> {
  return readJson(
    await studioFetch(
      `/api/studio/rag/vector-db/experiments/${encodeURIComponent(experimentId)}`,
      { method: 'DELETE' },
    ),
  )
}

export async function resetStudioVectorExperiments(): Promise<{
  available: boolean
  deleted: number
}> {
  return readJson(
    await studioFetch('/api/studio/rag/vector-db/experiments/reset', {
      method: 'POST',
      headers: JSON_HEADERS,
    }),
  )
}

export async function listStudioVectorTables(): Promise<StudioVectorTableList> {
  return readJson<StudioVectorTableList>(
    await studioFetch('/api/studio/rag/vector-db/tables'),
  )
}

export async function getStudioVectorTable(
  tableName: string,
): Promise<StudioVectorTableMetadata> {
  return readJson<StudioVectorTableMetadata>(
    await studioFetch(
      `/api/studio/rag/vector-db/tables/${encodeURIComponent(tableName)}`,
    ),
  )
}

export async function getStudioVectorTableRecords(
  tableName: string,
  params: {
    page?: number
    page_size?: number
    sort_column?: string
    sort_direction?: string
    search?: string
    filter_column?: string
    filter_value?: string
  } = {},
): Promise<StudioVectorTableRecords> {
  return readJson<StudioVectorTableRecords>(
    await studioFetch(
      withQuery(
        `/api/studio/rag/vector-db/tables/${encodeURIComponent(tableName)}/records`,
        params,
      ),
    ),
  )
}

export async function getStudioVectorTableRecord(
  tableName: string,
  rowId: string,
): Promise<StudioVectorTableRecord> {
  return readJson<StudioVectorTableRecord>(
    await studioFetch(
      `/api/studio/rag/vector-db/tables/${encodeURIComponent(tableName)}/records/${encodeURIComponent(rowId)}`,
    ),
  )
}

export async function clearStudioRagSession(): Promise<StudioRagClearSessionResponse> {
  const response = await studioFetch('/api/studio/rag/session/clear', {
    method: 'POST',
    headers: JSON_HEADERS,
  })
  if (!response.ok) {
    let message = ''
    try {
      const payload = (await response.json()) as {
        detail?: unknown
        errors?: unknown
      }
      if (typeof payload.detail === 'string' && payload.detail.trim()) {
        message = payload.detail
      } else if (
        Array.isArray(payload.errors) &&
        payload.errors.length > 0
      ) {
        message = payload.errors.map((item) => String(item)).join(' ')
      }
    } catch {
      // Fall through to the status-based message.
    }
    if (!message) {
      if (response.status === 401) {
        message = 'Sign in to use AI Agent Studio.'
      } else if (response.status === 403) {
        message = 'You do not have access to this Studio session.'
      } else if (response.status >= 500) {
        message =
          'The learning session could not be fully cleared. Refresh and try again.'
      } else {
        message = 'The learning session could not be cleared.'
      }
    }
    throw new Error(message)
  }
  const payload = await readJson<StudioRagClearSessionResponse>(response)
  if (!payload.cleared) {
    const errors = Array.isArray(payload.errors) ? payload.errors : []
    throw new Error(
      payload.detail ||
        errors.join(' ') ||
        'The learning session could not be fully cleared.',
    )
  }
  return payload
}

export async function queryStudioRetrieval(
  payload: StudioRetrievalRequest,
): Promise<StudioRetrievalResponse> {
  return readJson<StudioRetrievalResponse>(
    await studioFetch('/api/studio/rag/retrieval/query', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function getStudioWorkflow(): Promise<StudioWorkflowResponse> {
  return readJson<StudioWorkflowResponse>(await studioFetch('/api/studio/workflow'))
}

export async function getStudioTools(): Promise<StudioToolsResponse> {
  return readJson<StudioToolsResponse>(await studioFetch('/api/studio/tools'))
}

export async function getStudioLlm(): Promise<StudioLlmResponse> {
  return readJson<StudioLlmResponse>(await studioFetch('/api/studio/llm'))
}

export async function listStudioSessions(
  limit = 50,
): Promise<StudioSessionsResponse> {
  return readJson<StudioSessionsResponse>(
    await studioFetch(withQuery('/api/studio/memory/sessions', { limit })),
  )
}

export async function getStudioSession(
  sessionId: string,
): Promise<StudioSessionDetailResponse> {
  return readJson<StudioSessionDetailResponse>(
    await studioFetch(
      `/api/studio/memory/sessions/${encodeURIComponent(sessionId)}`,
    ),
  )
}

export async function getStudioSessionCheckpoints(
  sessionId: string,
  limit = 20,
): Promise<StudioCheckpointsResponse> {
  return readJson<StudioCheckpointsResponse>(
    await studioFetch(
      withQuery(
        `/api/studio/memory/sessions/${encodeURIComponent(sessionId)}/checkpoints`,
        { limit },
      ),
    ),
  )
}

export async function getStudioMemoryRecords(params: {
  query?: string
  sessionId?: string
  limit?: number
  k?: number
} = {}): Promise<StudioMemoryRecordsResponse> {
  return readJson<StudioMemoryRecordsResponse>(
    await studioFetch(
      withQuery('/api/studio/memory/records', {
        query: params.query,
        session_id: params.sessionId,
        limit: params.limit ?? 50,
        k: params.k ?? 5,
      }),
    ),
  )
}

export async function getStudioSecurity(): Promise<StudioSecurityResponse> {
  return readJson<StudioSecurityResponse>(await studioFetch('/api/studio/security'))
}

export async function inspectStudioText(
  text: string,
): Promise<StudioSecurityInspectResponse> {
  return readJson<StudioSecurityInspectResponse>(
    await studioFetch('/api/studio/security/inspect', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ text }),
    }),
  )
}

export async function getStudioDatasets(): Promise<StudioDatasetsResponse> {
  return readJson<StudioDatasetsResponse>(
    await studioFetch('/api/studio/evaluation/datasets'),
  )
}

export async function getStudioEvaluationReport(
  k = 4,
): Promise<StudioEvaluationReport> {
  return readJson<StudioEvaluationReport>(
    await studioFetch(withQuery('/api/studio/evaluation/report', { k })),
  )
}

export async function runStudioEvaluation(
  k = 4,
): Promise<StudioEvaluationReport> {
  return readJson<StudioEvaluationReport>(
    await studioFetch('/api/studio/evaluation/run', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ k }),
    }),
  )
}

export async function listStudioTraces(
  limit = 50,
  options: { sessionId?: string; offset?: number } = {},
): Promise<StudioTraceListResponse> {
  return readJson<StudioTraceListResponse>(
    await studioFetch(
      withQuery('/api/studio/traces', {
        limit,
        session_id: options.sessionId,
        offset: options.offset,
      }),
    ),
  )
}

export async function getStudioTrace(
  traceId: string,
): Promise<StudioTraceDetailResponse> {
  return readJson<StudioTraceDetailResponse>(
    await studioFetch(`/api/studio/traces/${encodeURIComponent(traceId)}`),
  )
}

export async function getStudioInfrastructure(): Promise<StudioInfrastructureResponse> {
  return readJson<StudioInfrastructureResponse>(
    await studioFetch('/api/studio/infrastructure'),
  )
}

export async function getStudioAnalytics(): Promise<StudioAnalyticsResponse> {
  return readJson<StudioAnalyticsResponse>(
    await studioFetch('/api/studio/analytics'),
  )
}

// ---------------------------------------------------------------------------
// Experiments
// ---------------------------------------------------------------------------

export async function listStudioExperiments(
  kind?: string,
  documentId?: string,
): Promise<StudioExperimentList> {
  return readJson<StudioExperimentList>(
    await studioFetch(
      withQuery('/api/studio/experiments', {
        limit: 50,
        kind,
        document_id: documentId,
      }),
    ),
  )
}

export async function saveStudioExperiment(
  payload: StudioExperimentRequest,
): Promise<StudioExperiment> {
  return readJson<StudioExperiment>(
    await studioFetch('/api/studio/experiments', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function getStudioExperiment(
  experimentId: string,
): Promise<{ available: boolean; experiment: StudioExperiment }> {
  return readJson<{ available: boolean; experiment: StudioExperiment }>(
    await studioFetch(`/api/studio/experiments/${encodeURIComponent(experimentId)}`),
  )
}

export async function deleteStudioExperiment(
  experimentId: string,
): Promise<{ deleted: boolean }> {
  return readJson<{ deleted: boolean }>(
    await studioFetch(`/api/studio/experiments/${encodeURIComponent(experimentId)}`, {
      method: 'DELETE',
    }),
  )
}

export async function compareStudioExperiments(
  left: string,
  right: string,
): Promise<StudioExperimentCompare> {
  return readJson<StudioExperimentCompare>(
    await studioFetch(
      withQuery('/api/studio/experiments/compare', { left, right }),
    ),
  )
}


// ---------------------------------------------------------------------------
// Agent Inspector APIs (knowledge base management, explorers, performance)
// ---------------------------------------------------------------------------

export interface StudioInspectorVersion {
  version_id: string
  revision: number
  operation: string
  status: string
  active: boolean
  created_at: string
  parent_version_id: string | null
  restored_from: string | null
  note: string
  filename?: string
  title?: string
  source_type?: string
  size_bytes?: number
  page_count?: number
  checksum?: string
  document_version?: string
  config: {
    chunking?: Record<string, unknown>
    strategy?: string | null
    chunk_size?: number | null
    chunk_overlap?: number | null
    boundary_policy?: string | null
    embedding?: {
      status?: string
      provider?: string | null
      model?: string | null
      model_id?: string | null
      dimensions?: number | null
      created_at?: string | null
    }
    indexing?: Record<string, unknown>
  }
  counts: {
    blocks?: number
    pages?: number
    chunk_count?: number
    total_chars?: number
    total_tokens?: number
    avg_chars?: number
    min_chars?: number
    max_chars?: number
    vector_count?: number
  }
}

export interface StudioInspectorPipelineStep {
  stage: string
  status: string
  started_at: string
  ended_at: string | null
  duration_ms: number | null
  detail: string
  error: string | null
}

export interface StudioInspectorProcessingRun {
  id?: string
  run_id: string
  operation: string
  status: string
  started_at: string
  ended_at: string | null
  duration_ms: number
  steps: StudioInspectorPipelineStep[]
  before_version_id?: string
  after_version_id?: string | null
  requested?: Record<string, unknown>
  error?: string | null
}

export interface StudioInspectorDocument {
  id?: string
  document_id: string
  filename: string
  title: string
  source_type: string
  version?: string
  tenant_id?: string
  acl_tags?: string[]
  tags?: string[]
  synthetic?: boolean
  checksum?: string
  size_bytes?: number | null
  uploaded_at?: string
  block_count?: number
  extracted_chars?: number
  extracted_token_estimate?: number
  chunk_count: number
  token_estimate?: number
  page_count?: number
  vector_count?: number
  source_collection: 'upload' | 'shared_corpus' | string
  origin?: string
  read_only: boolean
  manageable: boolean
  pdf_available?: boolean
  status?: string
  lifecycle?: StudioIngestionStage[]
  embedding?: Record<string, unknown>
  indexing?: Record<string, unknown>
  chunking?: Record<string, unknown>
  revision?: number
  active_version_id?: string
  version_count?: number
  versions?: StudioInspectorVersion[]
  processing_history?: StudioInspectorProcessingRun[]
  history_count?: number
  note?: string
}

export interface StudioInspectorKbResponse {
  available: boolean
  shared_corpus: {
    available: boolean
    reason: string
    manifest_version?: string
    documents: StudioInspectorDocument[]
    count: number
    read_only: boolean
    note: string
  }
  uploads: {
    available: boolean
    documents: StudioInspectorDocument[]
    count: number
    process_local?: boolean
    note: string
  }
  totals: { shared_corpus: number; uploads: number; documents: number }
  supported_file_types: string[]
  max_upload_bytes: number
  search: string
  process_local: boolean
}

export interface StudioInspectorChunk {
  chunk_id: string
  document_id: string
  document_version: string
  title: string
  ordinal: number
  page: number | null
  section: string
  content: string
  content_preview?: string
  content_truncated: boolean
  char_count: number
  token_estimate: number
  strategy: string
  chunk_size: number | null
  chunk_overlap: number | null
  boundary_policy: string | null
  metadata: Record<string, unknown>
  prev_chunk_id: string | null
  next_chunk_id: string | null
  source_collection: string
  quality?: StudioChunkQualityWarning[]
  quality_count?: number
}

export interface StudioChunkQualityWarning {
  code: string
  severity: 'warning' | 'info' | string
  message: string
  evidence?: string
}

export interface StudioChunkDerivedView {
  available: boolean
  text: string
  inferred: string[]
  source_structure?: Record<string, number>
  note: string
}

export interface StudioChunkViews {
  raw: string
  formatted: StudioChunkDerivedView
  markdown: StudioChunkDerivedView
  json: Record<string, unknown>
  note: string
}

export interface StudioChunkPdfSource {
  available: boolean
  page_mapping_available: boolean
  page: number | null
  highlighting_available: boolean
  coordinate_fields: string[]
  file_path: string
  reason: string
}

export interface StudioCleaningOption {
  id: string
  label: string
  description: string
  default: boolean
  risk: 'safe' | 'review' | string
}

export interface StudioCleaningChange {
  code: string
  label: string
  risk: string
  count: number
  detail: string
}

export interface StudioCleaningPreview {
  available: boolean
  original: string
  proposed: string
  options: string[]
  option_catalog: StudioCleaningOption[]
  changes: StudioCleaningChange[]
  stats: {
    chars_before: number
    chars_after: number
    lines_before: number
    lines_after: number
    removed_chars: number
    changed: boolean
  }
  note: string
  chunk_id?: string
  document_id?: string
  source_collection?: string
}

export interface StudioChunkDetailResponse {
  available: boolean
  document: StudioInspectorDocument
  chunk: StudioInspectorChunk
  source_collection: string
  chunk_config: Record<string, unknown>
  views: StudioChunkViews
  quality: {
    warnings: StudioChunkQualityWarning[]
    count: number
    note: string
  }
  pdf: StudioChunkPdfSource
  cleaning_options: StudioCleaningOption[]
}

export interface StudioChunkCleaningApplyResponse {
  available: boolean
  status: string
  before_version_id: string
  after_version_id: string | null
  active_version_id: string
  counts?: Record<string, number>
  pipeline?: {
    operation: string
    status: string
    steps: Array<Record<string, unknown>>
  }
  error?: string | null
  applied?: {
    chunk_id: string
    document_id: string
    options: string[]
    changes: StudioCleaningChange[]
    chars_before: number
    chars_after: number
    source_version_id: string
    after_version_id: string
    rechunked: boolean
    embeddings_regenerated: boolean
    vectors_reindexed: boolean
    original_preserved: boolean
  }
  original_content?: string
  cleaned_content?: string
}

export interface StudioInspectorChunksResponse {
  available: boolean
  document: StudioInspectorDocument
  source_collection: string
  chunk_config: Record<string, unknown>
  active_strategy: string
  total_chunks: number
  all_chunks: number
  page: number
  page_size: number
  total_pages: number
  chunks: StudioInspectorChunk[]
  filters: {
    search: string
    section: string
    page: number | null
    strategy: string
  }
  facets: {
    sections: string[]
    pages: number[]
    strategies: string[]
  }
  truncated: boolean
  note: string
}

export interface StudioInspectorEmbeddingRecord extends StudioSessionVector {
  chunk_id: string
  document_id: string
  filename?: string
  ordinal?: number
  dimensions: number
  content?: string
  status?: string
  model_version?: string
  storage_backend?: string
  persistent?: boolean
}

export interface StudioInspectorDocumentEmbeddings {
  available: boolean
  reason: string
  document: StudioInspectorDocument
  embedding?: Record<string, unknown>
  workflow_embedding?: Record<string, unknown>
  indexing?: Record<string, unknown>
  records: StudioInspectorEmbeddingRecord[]
  vector_count: number
  truncated?: boolean
  note?: string
}

export interface StudioInspectorEmbeddingsOverview {
  available: boolean
  documents: Array<{
    document_id: string
    filename: string
    title: string
    source_collection: string
    active_version_id?: string
    status: string
    provider: string | null
    model: string | null
    model_id: string | null
    dimensions: number | null
    created_at: string | null
    vector_count: number
    chunk_count: number
    storage_backend: string
    persistent: boolean
    reason?: string
  }>
  document_count: number
  vector_count: number
  shared_corpus: { available: boolean; reason: string }
  process_local: boolean
  storage?: {
    backend: string
    persistent: boolean
    reason?: string
  }
}

export interface StudioInspectorRuntimeRecord {
  chunk_id: string
  document_id: string
  title: string
  page: number | null
  section: string
  content: string
  content_preview: string
  content_truncated: boolean
  dimensions: number
  vector_preview: number[]
  vector_values: number[]
  vector_norm: number
  provider: string
  model: string
  model_id: string
  storage_backend: string
  persistent: boolean
  status: string
}

export interface StudioInspectorRuntimeVectors {
  available: boolean
  backend: string
  persistent: boolean
  process_local: boolean
  scope: string
  documents: Array<Record<string, unknown>>
  records: StudioInspectorRuntimeRecord[]
  document_count: number
  vector_count: number
  index: {
    backend: string
    available: boolean
    reason: string
    total_vectors?: number | null
    dimension?: number | null
    model?: string | null
    embedding_available?: boolean
  }
  pgvector: Record<string, unknown>
  note: string
}

export interface StudioInspectorHistoryResponse {
  available: boolean
  document_id: string
  active_version_id: string
  revision: number
  versions: StudioInspectorVersion[]
  processing_history: StudioInspectorProcessingRun[]
  process_local: boolean
}

export interface StudioInspectorOperationResponse {
  available: boolean
  status: string
  document: StudioInspectorDocument
  before_version_id: string
  after_version_id: string | null
  active_version_id: string
  pipeline: StudioInspectorProcessingRun
  processing_history: StudioInspectorProcessingRun[]
  error: string | null
  version?: StudioInspectorVersion | null
  previous_counts?: Record<string, number>
  counts?: Record<string, number>
  preserved?: boolean
  restored_from?: string
}

export interface StudioInspectorCompareResponse {
  available: boolean
  document_id: string
  left: StudioInspectorVersion
  right: StudioInspectorVersion
  delta: Record<string, number>
  changed_fields: string[]
  identical_config: boolean
  chunk_ids: {
    left_count: number
    right_count: number
    added: string[]
    removed: string[]
    common_count: number
  }
  note: string
}

export interface StudioInspectorPerformanceTrace {
  trace_id: string
  request_id?: string
  turn_id?: string
  session_id?: string
  status: string
  started_at: string
  finished_at: string | null
  duration_ms: number
  model: string
  token_totals: {
    input_tokens: number
    output_tokens: number
    total_tokens: number
  }
  llm_calls: number
  tool_calls: number
  correction_attempts: number
  verification?: Record<string, unknown> | null
  cost: StudioTraceCostInsight
  providers_models: Array<Record<string, unknown>>
}

export interface StudioInspectorPerformance {
  available: boolean
  session_id: string
  count: number
  summary: {
    traces: number
    total_duration_ms: number
    avg_duration_ms: number
    token_totals: {
      input_tokens: number
      output_tokens: number
      total_tokens: number
    }
    llm_calls: number
    tool_calls: number
    node_count: number
    retry_count: number
    status_counts: Record<string, number>
    providers_models: Record<string, number>
    estimated_cost_usd: number | null
    cost_available_traces: number
    cost_note: string
  }
  history: StudioInspectorPerformanceTrace[]
  process_local: boolean
  scope: string
  note: string
}

export async function getInspectorKb(search = ''): Promise<StudioInspectorKbResponse> {
  return readJson<StudioInspectorKbResponse>(
    await studioFetch(withQuery('/api/studio/inspector/kb', { search })),
  )
}

export async function getInspectorEmbeddings(): Promise<StudioInspectorEmbeddingsOverview> {
  return readJson<StudioInspectorEmbeddingsOverview>(
    await studioFetch('/api/studio/inspector/kb/embeddings'),
  )
}

export async function getInspectorRuntimeVectors(): Promise<StudioInspectorRuntimeVectors> {
  return readJson<StudioInspectorRuntimeVectors>(
    await studioFetch('/api/studio/inspector/kb/runtime-vectors'),
  )
}

export async function searchInspectorRuntime(payload: {
  query: string
  k?: number
}): Promise<StudioRetrievalResponse> {
  return readJson<StudioRetrievalResponse>(
    await studioFetch('/api/studio/inspector/kb/runtime-search', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
  )
}

export async function getInspectorDocumentHistory(
  documentId: string,
): Promise<StudioInspectorHistoryResponse> {
  return readJson<StudioInspectorHistoryResponse>(
    await studioFetch(
      `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/history`,
    ),
  )
}

export async function compareInspectorVersions(
  documentId: string,
  left: string,
  right: string,
): Promise<StudioInspectorCompareResponse> {
  return readJson<StudioInspectorCompareResponse>(
    await studioFetch(
      withQuery(
        `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/versions/compare`,
        { left, right },
      ),
    ),
  )
}

export async function reprocessInspectorDocument(
  documentId: string,
  payload: {
    operation?: string
    strategy?: string
    chunk_size?: number
    chunk_overlap?: number
    boundary_policy?: string
    provider?: string
    model?: string
    dimensions?: number
    note?: string
  },
): Promise<StudioInspectorOperationResponse> {
  return readJson<StudioInspectorOperationResponse>(
    await studioFetch(
      `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/reprocess`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(payload),
      },
    ),
  )
}

export async function replaceInspectorDocument(
  documentId: string,
  payload: {
    filename: string
    content?: string
    content_base64?: string
    confirm: boolean
    note?: string
  },
): Promise<StudioInspectorOperationResponse> {
  return readJson<StudioInspectorOperationResponse>(
    await studioFetch(
      `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/replace`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(payload),
      },
    ),
  )
}

export async function rollbackInspectorDocument(
  documentId: string,
  versionId: string,
  note = '',
): Promise<StudioInspectorOperationResponse> {
  return readJson<StudioInspectorOperationResponse>(
    await studioFetch(
      `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/rollback`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify({ version_id: versionId, note }),
      },
    ),
  )
}

export async function deleteInspectorDocument(
  documentId: string,
): Promise<Record<string, unknown>> {
  return readJson<Record<string, unknown>>(
    await studioFetch(
      withQuery(
        `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}`,
        { confirm: 'true' },
      ),
      { method: 'DELETE' },
    ),
  )
}

export async function getInspectorChunks(
  documentId: string,
  params: {
    search?: string
    section?: string
    page_number?: number
    strategy?: string
    page?: number
    page_size?: number
  } = {},
): Promise<StudioInspectorChunksResponse> {
  return readJson<StudioInspectorChunksResponse>(
    await studioFetch(
      withQuery(
        `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/chunks`,
        {
          search: params.search,
          section: params.section,
          page_number: params.page_number,
          strategy: params.strategy,
          page: params.page ?? 1,
          page_size: params.page_size ?? 25,
        },
      ),
    ),
  )
}

export async function getInspectorChunkDetail(
  documentId: string,
  chunkId: string,
): Promise<StudioChunkDetailResponse> {
  return readJson<StudioChunkDetailResponse>(
    await studioFetch(
      `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/chunks/${encodeURIComponent(chunkId)}`,
    ),
  )
}

export async function previewInspectorChunkCleaning(
  documentId: string,
  chunkId: string,
  options?: string[],
): Promise<StudioCleaningPreview> {
  return readJson<StudioCleaningPreview>(
    await studioFetch(
      `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/chunks/${encodeURIComponent(chunkId)}/clean-preview`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(options ? { options } : {}),
      },
    ),
  )
}

export async function applyInspectorChunkCleaning(
  documentId: string,
  chunkId: string,
  payload: {
    cleaned_content: string
    options: string[]
    confirm: boolean
    note?: string
    provider?: string
    model?: string
    dimensions?: number
  },
): Promise<StudioChunkCleaningApplyResponse> {
  return readJson<StudioChunkCleaningApplyResponse>(
    await studioFetch(
      `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/chunks/${encodeURIComponent(chunkId)}/apply-cleaning`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(payload),
      },
    ),
  )
}

export async function getInspectorDocumentEmbeddings(
  documentId: string,
  includeValues = true,
): Promise<StudioInspectorDocumentEmbeddings> {
  return readJson<StudioInspectorDocumentEmbeddings>(
    await studioFetch(
      withQuery(
        `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/embeddings`,
        { include_values: includeValues ? 'true' : 'false' },
      ),
    ),
  )
}

export async function getInspectorPerformance(
  sessionId = '',
  limit = 50,
): Promise<StudioInspectorPerformance> {
  return readJson<StudioInspectorPerformance>(
    await studioFetch(
      withQuery('/api/studio/inspector/performance', {
        session_id: sessionId,
        limit,
      }),
    ),
  )
}

export function inspectorDocumentFileUrl(
  documentId: string,
  options: { download?: boolean; page?: number | null } = {},
): string {
  const base = `/api/studio/inspector/kb/documents/${encodeURIComponent(documentId)}/file`
  const params = new URLSearchParams()
  if (options.download) params.set('download', 'true')
  const query = params.toString()
  const anchor =
    options.page && Number.isFinite(options.page) && options.page > 0
      ? `#page=${Math.floor(options.page)}`
      : ''
  return `${base}${query ? `?${query}` : ''}${anchor}`
}
