/**
 * Typed client for the `/api/playground` endpoints.
 *
 * The client relies on the same-origin backend authentication boundary and
 * never sends or stores credentials. Every response is rendered with the
 * evidence labels returned by the backend (`actual`, `estimated`,
 * `simulated`); the UI never upgrades a label on its own.
 */

import { studioSessionHeaders } from '../lib/studioSession'
import { readError as readSharedError } from './errors'
import type { StudioRerankRecord } from './studio'

const JSON_HEADERS = { 'Content-Type': 'application/json' }

const PLAYGROUND_ERROR_OVERRIDES: Record<number, string> = {
  401: 'Sign in to use the AI Engineering Playground.',
  403: 'You do not have access to this Playground resource.',
  404: 'Playground resource not found.',
  409: 'This Playground action conflicts with the current state.',
  503: 'This Playground capability is unavailable right now.',
}

function readError(response: Response): Promise<string> {
  return readSharedError(response, PLAYGROUND_ERROR_OVERRIDES)
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as T
}

async function studioFetch(
  input: string,
  init: RequestInit = {},
  moduleId?: string,
): Promise<Response> {
  return fetch(input, {
    ...init,
    headers: {
      ...((init.headers as Record<string, string> | undefined) ?? {}),
      ...studioSessionHeaders(moduleId),
    },
  })
}

function encode(value: string): string {
  return encodeURIComponent(value)
}

function queryString(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === '') continue
    search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

// ---------------------------------------------------------------------------
// Shared response shapes
// ---------------------------------------------------------------------------

export type PlaygroundEvidenceKind = 'actual' | 'estimated' | 'simulated'

export type PlaygroundRunStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type PlaygroundStepId =
  | 'learn'
  | 'configure'
  | 'execute'
  | 'visualize'
  | 'compare'
  | 'evaluate'
  | 'debug'
  | 'save'

export interface PlaygroundConfigOption {
  value: string
  label: string
}

export interface PlaygroundConfigField {
  key: string
  label: string
  type: string
  default: unknown
  help?: string
  options?: PlaygroundConfigOption[]
  min?: number
  max?: number
  step?: number
  placeholder?: string
}

export interface PlaygroundLearnConcept {
  title: string
  body: string
}

export interface PlaygroundLearn {
  objectives: string[]
  concepts: PlaygroundLearnConcept[]
  evidence_guide: string[]
}

export interface PlaygroundPreset {
  id: string
  label: string
  description: string
  config: Record<string, unknown>
}

export interface PlaygroundLabMeta {
  id: string
  label: string
  tagline: string
  description: string
  icon: string
  category?: string
  step_labels: string[]
  learn: PlaygroundLearn
  config_fields: PlaygroundConfigField[]
  default_config: Record<string, unknown>
  presets: PlaygroundPreset[]
  capabilities?: string[]
  notes?: string[]
  available: boolean
  supports_async: boolean
}

export interface PlaygroundMetric {
  key: string
  label: string
  value: number | string | boolean | null
  unit: string
  evidence: PlaygroundEvidenceKind
}

export interface PlaygroundEvidenceItem {
  kind: PlaygroundEvidenceKind
  label: string
  detail: string
  source: string
}

export interface PlaygroundTraceStep {
  name: string
  status: string
  duration_ms: number | null
  summary: string
  evidence_kind?: PlaygroundEvidenceKind
  details?: Record<string, unknown>
  input?: unknown
  output?: unknown
}

export interface PlaygroundEvaluationCheck {
  name: string
  passed: boolean
  detail: string
  weight: number
}

export interface PlaygroundEvaluation {
  score: number
  passed: boolean
  checks: PlaygroundEvaluationCheck[]
  summary: string
}

export interface PlaygroundDebug {
  warnings: string[]
  errors: string[]
  notes: string[]
  details: Record<string, unknown>
}

export interface PlaygroundResult {
  schema_version: string
  lab_id: string
  summary: string
  metrics: Record<string, number | boolean>
  primary_metric: PlaygroundMetric
  result: Record<string, unknown>
  evaluation: PlaygroundEvaluation
  evidence: PlaygroundEvidenceItem[]
  evidence_kinds: PlaygroundEvidenceKind[]
  trace: PlaygroundTraceStep[]
  debug: PlaygroundDebug
  duration_ms: number
  generated_at: string
  note: string
}

export interface PlaygroundExperiment {
  id: string
  lab_id: string
  name: string
  description: string
  config: Record<string, unknown>
  tags: string[]
  created_at: string
  updated_at: string
  durable?: boolean
}

export interface PlaygroundRun {
  id: string
  lab_id: string
  experiment_id: string
  name: string
  config: Record<string, unknown>
  status: PlaygroundRunStatus
  summary: string
  metrics: Record<string, number | boolean>
  primary_metric: Partial<PlaygroundMetric>
  error: string
  job_id: string
  trigger: string
  duration_ms: number
  created_at: string
  started_at: string
  finished_at: string
  durable?: boolean
  evaluation_score?: number | null
  evaluation_passed?: boolean | null
  lineage?: {
    documents?: Array<Record<string, unknown>>
    dataset?: Record<string, unknown> | null
    source?: string
    captured_at?: string
  }
  result?: PlaygroundResult
}

export interface PlaygroundProgressLab {
  lab_id: string
  label: string
  completed_steps: string[]
  completed_count: number
  total_steps: number
  ratio: number
  completions: Record<string, number>
  last_completed_at: string
}

export interface PlaygroundProgressResponse {
  steps: string[]
  labs: Record<string, PlaygroundProgressLab>
  overall: {
    completed: number
    total: number
    ratio: number
  }
}

export interface PlaygroundLabsResponse {
  labs: PlaygroundLabMeta[]
  count: number
  async_jobs_available: boolean
}

export interface PlaygroundLabDetail {
  lab: PlaygroundLabMeta
  recent_runs: PlaygroundRun[]
  experiments: PlaygroundExperiment[]
  progress: Partial<PlaygroundProgressLab>
}

export interface PlaygroundExecuteResponse {
  run: PlaygroundRun
  async: boolean
  job: {
    id: string
    kind: string
    status: string
    progress: string
    error: string
    attempts: number
    max_attempts: number
    created_at: string
    updated_at: string
  } | null
  fallback_reason: string
}

export interface PlaygroundComparisonItem {
  kind: string
  id: string
  run_id: string
  experiment_id: string
  lab_id: string
  lab_label: string
  name: string
  status: string
  summary: string
  metrics: Record<string, number | boolean>
  primary_metric: Partial<PlaygroundMetric>
  evaluation: {
    score: number | null
    passed: boolean | null
    summary: string
  } | null
  evidence_kinds: PlaygroundEvidenceKind[]
  duration_ms: number
  config: Record<string, unknown>
  created_at: string
  finished_at: string
  result_available: boolean
}

export interface PlaygroundComparisonMetricRow {
  key: string
  values: Record<string, number | boolean | null>
  delta: number | null
  changed: boolean
}

export interface PlaygroundComparisonConfigRow {
  key: string
  values: Record<string, unknown>
  changed: boolean
}

export interface PlaygroundComparison {
  items: PlaygroundComparisonItem[]
  same_lab: boolean
  labs: string[]
  comparable: boolean
  metrics: PlaygroundComparisonMetricRow[]
  config: {
    configs: Record<string, Record<string, unknown>>
    differences: PlaygroundComparisonConfigRow[]
    rows: PlaygroundComparisonConfigRow[]
  }
  summary: string
  note: string
  generated_at: string
}

export interface PlaygroundRunSummary {
  id: string
  lab_id: string
  name: string
  summary: string
  primary_metric: Partial<PlaygroundMetric>
  evaluation_score: number | null
  evaluation_passed: boolean | null
  duration_ms: number
  created_at: string
}

export interface PlaygroundPerformanceRow {
  lab_id: string
  lab_label: string
  run_id: string
  name: string
  primary_metric: Partial<PlaygroundMetric>
  previous_value: number | null
  delta: number | null
  evaluation_score: number | null
  evaluation_passed: boolean | null
  duration_ms: number
  created_at: string
}

export interface PlaygroundDashboardLab {
  id: string
  label: string
  tagline: string
  icon: string
  run_count: number
  succeeded_runs: number
  failed_runs: number
  success_rate: number
  completed_steps: number
  total_steps: number
  progress_ratio: number
}

export interface PlaygroundBenchmarkLabRow {
  lab_id: string
  label: string
  primary_metric: Partial<PlaygroundMetric>
  evaluation: {
    score?: number | null
    passed?: boolean
    summary?: string
  }
  evidence_kinds?: PlaygroundEvidenceKind[]
  duration_ms?: number
  warnings?: string[]
}

export interface PlaygroundBenchmarkEnvironmentDetails {
  python_version?: string
  platform?: string
  machine?: string
  cpu_count?: number
  tokenizer?: string
  tokenizer_actual?: boolean
  offline?: boolean
  live_provider_calls?: boolean
  [key: string]: unknown
}

export interface PlaygroundBenchmarkReport {
  id: string
  title: string
  kind: string
  path: string
  available: boolean
  reason?: string
  source_label?: string
  generated_at?: string
  environment?: string
  environment_details?: PlaygroundBenchmarkEnvironmentDetails
  live_evidence?: boolean
  not_quality_evidence?: boolean
  note?: string
  label?: string
  benchmark_version?: string
  evidence?: Record<string, unknown>
  labs?: PlaygroundBenchmarkLabRow[]
  retrieval?: {
    dataset?: Record<string, unknown>
    k?: number
    retrievers?: string[]
    results?: Record<
      string,
      {
        available?: boolean
        chunk_count?: number
        retrievers?: Record<string, Record<string, unknown>>
      }
    >
  }
  chunking?: {
    strategies?: string[]
    page_sizes?: number[]
    results?: Record<string, Record<string, Record<string, unknown>>>
  }
  embedding_cache?: Record<string, unknown>
  indexing?: Record<string, unknown>
  corpus_documents?: number
  strategies?: Record<string, Record<string, unknown>>
  reranking_bases?: string[]
  limitations?: string[]
  [key: string]: unknown
}

export interface PlaygroundDashboard {
  generated_at: string
  scope: string
  totals: {
    experiments: number
    saved_configurations: number
    runs: number
    recent_runs_7d: number
    succeeded_runs: number
    failed_runs: number
    cancelled_runs: number
    active_runs: number
    success_rate: number
    documents?: number
    datasets?: number
  }
  status_counts: Record<PlaygroundRunStatus, number>
  labs: PlaygroundDashboardLab[]
  recent_experiments: PlaygroundExperiment[]
  saved_configurations: PlaygroundExperiment[]
  execution_history: PlaygroundRun[]
  recent_runs: PlaygroundRun[]
  recent_failures: PlaygroundRun[]
  frequent_labs: Array<{
    lab_id: string
    label: string
    run_count: number
    share: number
  }>
  performance: {
    latest_by_lab: PlaygroundPerformanceRow[]
    recent_succeeded: PlaygroundRunSummary[]
  }
  learning_progress: PlaygroundProgressResponse & {
    overall_completed: number
    overall_total: number
    overall_ratio: number
  }
  benchmarks: PlaygroundBenchmarkReport[]
  execution: {
    async_jobs_available: boolean
    worker: { running: boolean; poll_seconds: number | null }
    active_runs: number
    mode: string
    note: string
  }
  capabilities: {
    labs: number
    evidence_kinds: string[]
    experiments_crud: boolean
    comparison: boolean
    progress_tracking: boolean
    benchmark_reports: boolean
  }
  note: string
}

// ---------------------------------------------------------------------------
// Dashboard, labs, execution
// ---------------------------------------------------------------------------

export async function getPlaygroundDashboard(): Promise<PlaygroundDashboard> {
  return readJson(await studioFetch('/api/playground/dashboard'))
}

export async function getPlaygroundLabs(): Promise<PlaygroundLabsResponse> {
  return readJson(await studioFetch('/api/playground/labs'))
}

export async function getPlaygroundLab(
  labId: string,
): Promise<PlaygroundLabDetail> {
  return readJson(await studioFetch(`/api/playground/labs/${encode(labId)}`))
}

export interface ExecuteLabInput {
  config?: Record<string, unknown>
  experiment_id?: string
  name?: string
  async?: boolean
}

export async function executePlaygroundLab(
  labId: string,
  input: ExecuteLabInput = {},
): Promise<PlaygroundExecuteResponse> {
  return readJson(
    await studioFetch(`/api/playground/labs/${encode(labId)}/execute`, {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(input),
    }),
  )
}

// ---------------------------------------------------------------------------
// Experiments
// ---------------------------------------------------------------------------

export interface ListExperimentsParams {
  lab_id?: string
  tag?: string
  limit?: number
}

export async function listPlaygroundExperiments(
  params: ListExperimentsParams = {},
): Promise<{ experiments: PlaygroundExperiment[]; count: number }> {
  const query = queryString({
    lab_id: params.lab_id,
    tag: params.tag,
    limit: params.limit,
  })
  return readJson(await studioFetch(`/api/playground/experiments${query}`))
}

export interface CreateExperimentInput {
  lab_id: string
  name: string
  description?: string
  config?: Record<string, unknown>
  tags?: string[]
}

export async function createPlaygroundExperiment(
  input: CreateExperimentInput,
): Promise<{ experiment: PlaygroundExperiment }> {
  return readJson(
    await studioFetch('/api/playground/experiments', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(input),
    }),
  )
}

export async function getPlaygroundExperiment(
  experimentId: string,
): Promise<{ experiment: PlaygroundExperiment }> {
  return readJson(
    await studioFetch(`/api/playground/experiments/${encode(experimentId)}`),
  )
}

export interface UpdateExperimentInput {
  name?: string
  description?: string
  config?: Record<string, unknown>
  tags?: string[]
}

export async function updatePlaygroundExperiment(
  experimentId: string,
  input: UpdateExperimentInput,
): Promise<{ experiment: PlaygroundExperiment }> {
  return readJson(
    await studioFetch(`/api/playground/experiments/${encode(experimentId)}`, {
      method: 'PATCH',
      headers: JSON_HEADERS,
      body: JSON.stringify(input),
    }),
  )
}

export async function deletePlaygroundExperiment(
  experimentId: string,
): Promise<{ deleted: boolean; id: string }> {
  return readJson(
    await studioFetch(`/api/playground/experiments/${encode(experimentId)}`, {
      method: 'DELETE',
    }),
  )
}

export async function duplicatePlaygroundExperiment(
  experimentId: string,
): Promise<{ experiment: PlaygroundExperiment }> {
  return readJson(
    await studioFetch(
      `/api/playground/experiments/${encode(experimentId)}/duplicate`,
      { method: 'POST' },
    ),
  )
}

export async function executePlaygroundExperiment(
  experimentId: string,
  input: { name?: string; async?: boolean } = {},
): Promise<PlaygroundExecuteResponse> {
  return readJson(
    await studioFetch(
      `/api/playground/experiments/${encode(experimentId)}/execute`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(input),
      },
    ),
  )
}

// ---------------------------------------------------------------------------
// Runs
// ---------------------------------------------------------------------------

export interface ListRunsParams {
  lab_id?: string
  status?: string
  experiment_id?: string
  limit?: number
}

export async function listPlaygroundRuns(
  params: ListRunsParams = {},
): Promise<{ runs: PlaygroundRun[]; count: number }> {
  const query = queryString({
    lab_id: params.lab_id,
    status: params.status,
    experiment_id: params.experiment_id,
    limit: params.limit,
  })
  return readJson(await studioFetch(`/api/playground/runs${query}`))
}

export async function getPlaygroundRun(
  runId: string,
  includeResult = true,
): Promise<{ run: PlaygroundRun }> {
  const query = includeResult ? '' : '?include_result=false'
  return readJson(await studioFetch(`/api/playground/runs/${encode(runId)}${query}`))
}

export async function cancelPlaygroundRun(
  runId: string,
): Promise<{ run: PlaygroundRun }> {
  return readJson(
    await studioFetch(`/api/playground/runs/${encode(runId)}/cancel`, {
      method: 'POST',
    }),
  )
}

// ---------------------------------------------------------------------------
// Compare and progress
// ---------------------------------------------------------------------------

export interface ComparePlaygroundInput {
  run_ids?: string[]
  experiment_ids?: string[]
}

export async function comparePlayground(
  input: ComparePlaygroundInput,
): Promise<{ comparison: PlaygroundComparison }> {
  return readJson(
    await studioFetch('/api/playground/compare', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({
        run_ids: input.run_ids ?? [],
        experiment_ids: input.experiment_ids ?? [],
      }),
    }),
  )
}

export async function getPlaygroundProgress(): Promise<PlaygroundProgressResponse> {
  return readJson(await studioFetch('/api/playground/progress'))
}

export interface RecordProgressInput {
  lab_id: string
  steps: string[]
  merge?: boolean
}

export async function recordPlaygroundProgress(
  input: RecordProgressInput,
): Promise<{
  recorded: boolean
  lab_id: string
  steps: string[]
  progress: PlaygroundProgressResponse
}> {
  return readJson(
    await studioFetch('/api/playground/progress', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(input),
    }),
  )
}

// ---------------------------------------------------------------------------
// Independent documents and datasets
// ---------------------------------------------------------------------------

export interface PlaygroundPipelineStage {
  stage: string
  status: string
  duration_ms?: number
  detail: string
}

export interface PlaygroundDocument {
  id: string
  filename: string
  title: string
  source_type: string
  status: string
  error: string
  size_bytes: number
  checksum: string
  version: number
  chunk_count: number
  chunk_strategy: string
  chunk_size: number
  chunk_overlap: number
  embedding_model: string
  embedding_dimensions: number
  indexed: boolean
  metadata: Record<string, unknown>
  pipeline: PlaygroundPipelineStage[]
  synthetic: boolean
  created_at: string
  updated_at: string
  text_preview?: string
  text_truncated?: boolean
  chunks?: Array<{
    chunk_id: string
    document_id: string
    ordinal: number
    section: string
    page: number | null
    content: string
    char_count: number
    token_estimate: number
    indexed: boolean
  }>
}

export interface PlaygroundDocumentsResponse {
  documents: PlaygroundDocument[]
  count: number
  supported_extensions: string[]
  built_in_samples: Array<{
    id: string
    title: string
    synthetic: boolean
  }>
}

export interface PlaygroundDocumentUploadInput {
  filename: string
  content?: string
  content_base64?: string
  chunk_strategy?: string
  chunk_size?: number
  chunk_overlap?: number
  process_embeddings?: boolean
}

export interface PlaygroundDocumentQueryResponse {
  document_id: string
  query: string
  strategy: string
  top_k: number
  hit_count: number
  hits: Array<Record<string, unknown>>
}

export interface PlaygroundDataset {
  id: string
  name: string
  description: string
  kind: string
  version: number
  item_count: number
  items: Array<{
    id: string
    dataset_id: string
    ordinal: number
    input: string
    expected: string
    context: string
    expected_terms?: string[]
    metadata: Record<string, unknown>
  }>
  document_ids: string[]
  created_at: string
  updated_at: string
}

export interface PlaygroundDatasetsResponse {
  datasets: PlaygroundDataset[]
  count: number
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = ''
  const chunkSize = 0x8000
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(
      ...bytes.subarray(i, Math.min(bytes.length, i + chunkSize)),
    )
  }
  return btoa(binary)
}

export async function readFileForUpload(file: File): Promise<string> {
  const buffer = await file.arrayBuffer()
  return bytesToBase64(new Uint8Array(buffer))
}

export async function listPlaygroundDocuments(
  moduleId?: string,
): Promise<PlaygroundDocumentsResponse> {
  return readJson(
    await studioFetch('/api/playground/documents', {}, moduleId),
  )
}

export async function uploadPlaygroundDocument(
  input: PlaygroundDocumentUploadInput,
  moduleId?: string,
): Promise<{ document: PlaygroundDocument }> {
  return readJson(
    await studioFetch(
      '/api/playground/documents',
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(input),
      },
      moduleId,
    ),
  )
}

export async function getPlaygroundDocument(
  documentId: string,
  includeChunks = true,
  moduleId?: string,
): Promise<{ document: PlaygroundDocument }> {
  const query = includeChunks ? '' : '?include_chunks=false'
  return readJson(
    await studioFetch(
      `/api/playground/documents/${encode(documentId)}${query}`,
      {},
      moduleId,
    ),
  )
}

export async function deletePlaygroundDocument(
  documentId: string,
  moduleId?: string,
): Promise<{ deleted: boolean; id: string }> {
  return readJson(
    await studioFetch(
      `/api/playground/documents/${encode(documentId)}`,
      { method: 'DELETE' },
      moduleId,
    ),
  )
}

export async function clearPlaygroundDocuments(
  moduleId?: string,
): Promise<{ cleared: boolean; module_id: string; documents_removed: number }> {
  return readJson(
    await studioFetch(
      '/api/playground/documents',
      { method: 'DELETE' },
      moduleId,
    ),
  )
}

export async function clearPlaygroundSession(): Promise<{
  cleared: boolean;
  documents_removed: number;
}> {
  return readJson(
    await studioFetch('/api/playground/session', { method: 'DELETE' }),
  )
}

export async function reprocessPlaygroundDocument(
  documentId: string,
  input: {
    chunk_strategy?: string
    chunk_size?: number
    chunk_overlap?: number
    process_embeddings?: boolean
  } = {},
  moduleId?: string,
): Promise<{ document: PlaygroundDocument }> {
  return readJson(
    await studioFetch(
      `/api/playground/documents/${encode(documentId)}/reprocess`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(input),
      },
      moduleId,
    ),
  )
}

export async function queryPlaygroundDocument(
  documentId: string,
  input: { query: string; strategy?: string; top_k?: number },
  moduleId?: string,
): Promise<PlaygroundDocumentQueryResponse> {
  return readJson(
    await studioFetch(
      `/api/playground/documents/${encode(documentId)}/query`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(input),
      },
      moduleId,
    ),
  )
}

export async function listPlaygroundDatasets(
  moduleId?: string,
): Promise<PlaygroundDatasetsResponse> {
  return readJson(
    await studioFetch('/api/playground/datasets', {}, moduleId),
  )
}

export async function createPlaygroundDataset(
  input: {
    name: string
    description?: string
    kind?: string
    items?: unknown
    document_ids?: string[]
  },
  moduleId?: string,
): Promise<{ dataset: PlaygroundDataset }> {
  return readJson(
    await studioFetch(
      '/api/playground/datasets',
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(input),
      },
      moduleId,
    ),
  )
}

export async function getPlaygroundDataset(
  datasetId: string,
  moduleId?: string,
): Promise<{ dataset: PlaygroundDataset }> {
  return readJson(
    await studioFetch(
      `/api/playground/datasets/${encode(datasetId)}`,
      {},
      moduleId,
    ),
  )
}

export async function attachPlaygroundDatasetDocuments(
  datasetId: string,
  documentIds: string[],
  moduleId?: string,
): Promise<{ dataset: PlaygroundDataset }> {
  return readJson(
    await studioFetch(
      `/api/playground/datasets/${encode(datasetId)}/documents`,
      {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify({ document_ids: documentIds }),
      },
      moduleId,
    ),
  )
}

export async function deletePlaygroundDataset(
  datasetId: string,
  moduleId?: string,
): Promise<{ deleted: boolean; id: string }> {
  return readJson(
    await studioFetch(
      `/api/playground/datasets/${encode(datasetId)}`,
      { method: 'DELETE' },
      moduleId,
    ),
  )
}

// ---------------------------------------------------------------------------
// RAG Engineering two-action reranking demo
// ---------------------------------------------------------------------------

export interface PlaygroundRerankRetrievalPayload {
  available: boolean
  action: 'retrieve'
  retrieval_id: string
  query: string
  strategy: string
  input_source: string
  synthetic: boolean
  documents: Array<Record<string, unknown>>
  initial_order_simulated: boolean
  demo_permutation: string
  original_retrieval_order: StudioRerankRecord[]
  initial_results: StudioRerankRecord[]
  result_count: number
  chunks_available: number
  retrieval_latency_ms: number
  retrieved_at: string
}

export interface PlaygroundRerankRetrieveResponse {
  available: boolean
  action: 'retrieve'
  retrieval: PlaygroundRerankRetrievalPayload
}

export interface PlaygroundRerankResultPayload {
  available: boolean
  action: 'rerank'
  retrieval_id: string
  query: string
  strategy: string
  reranker: string
  model_name: string
  fallback_used: boolean
  fallback_reason: string
  fallback_reranker: string
  proxy: boolean
  retrieval_top_k: number
  rerank_top_n: number
  candidate_count: number
  output_count: number
  reordered: boolean
  initial_order_simulated: boolean
  demo_permutation: string
  original_retrieval_order: StudioRerankRecord[]
  before: StudioRerankRecord[]
  after: StudioRerankRecord[]
  rank_changes: Record<string, unknown>
  latency_ms: number
  label: string
}

export interface PlaygroundRerankActionResponse {
  available: boolean
  action: 'rerank'
  rerank: PlaygroundRerankResultPayload
}

export async function retrieveRagEngineeringCandidates(input: {
  config: Record<string, unknown>
}): Promise<PlaygroundRerankRetrieveResponse> {
  return readJson(
    await studioFetch('/api/playground/labs/rag-engineering/retrieve', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(input),
    }),
  )
}

export async function rerankRagEngineeringCandidates(input: {
  retrieval_id: string
  rerank_strategy: string
}): Promise<PlaygroundRerankActionResponse> {
  return readJson(
    await studioFetch('/api/playground/labs/rag-engineering/rerank', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(input),
    }),
  )
}

export async function deleteRagEngineeringRetrieval(
  retrievalId: string,
): Promise<{ deleted: boolean; retrieval_id: string }> {
  return readJson(
    await studioFetch(
      `/api/playground/labs/rag-engineering/retrievals/${encode(retrievalId)}`,
      { method: 'DELETE' },
    ),
  )
}

export interface PlaygroundRerankStrategyInfo {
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

export interface PlaygroundRerankStrategiesResponse {
  strategies: PlaygroundRerankStrategyInfo[]
  llm_provider: string
  llm_model: string
  cross_encoder_model: string
}

export async function getRagEngineeringRerankStrategies(): Promise<PlaygroundRerankStrategiesResponse> {
  return readJson(
    await studioFetch('/api/playground/labs/rag-engineering/rerank-strategies'),
  )
}

// ---------------------------------------------------------------------------
// Query Transformation Playground
// ---------------------------------------------------------------------------

export interface QueryTransformationStage {
  id: string
  name: string
  purpose: string
  status: string
  duration_ms: number
  input: unknown
  processing: unknown
  output: unknown
}

export interface QueryTransformationSubquery {
  index: number
  subquery: string
  search_query: string
  why_generated: string
  information_goal: string
  transformation_status: string
  retrieval_status: string
  hit_count: number
  hits: Array<Record<string, unknown>>
  retrieval_duration_ms?: number
  retrieval_error?: string
}

export interface QueryTransformationResult {
  query: string
  pipeline: {
    stage_order: string[]
    stages: QueryTransformationStage[]
  }
  rewriting: Record<string, unknown>
  decomposition: Record<string, unknown>
  llm_agent: Record<string, unknown>
  retrieval: Record<string, unknown>
  aggregation: Record<string, unknown>
  final_output: Record<string, unknown>
  architecture: {
    nodes: Array<{
      id: string
      label: string
      kind: string
      active: boolean
      detail: string
    }>
    edges: Array<{ source: string; target: string; label: string }>
    mermaid: string
  }
  execution: Record<string, unknown>
  label: string
}

export async function runQueryTransformation(config: {
  query: string
  document_ids?: string[]
  top_k?: number
}): Promise<PlaygroundExecuteResponse> {
  return executePlaygroundLab('query-transformation', {
    config,
    async: false,
  })
}

// ---------------------------------------------------------------------------
// RAG Evaluation Playground
// ---------------------------------------------------------------------------

export interface RagEvaluationGoldRow {
  label: string
  input_kind?: string
  document_id: string
  matched_to_corpus: boolean
  title: string
  filename?: string
  ambiguous?: boolean
  match_method?: string
  match_explanation?: string
  candidate_document_ids?: string[]
  aliases?: string[]
  found: boolean
  retrieved_rank: number | null
  status?: string
  status_label?: string
  missing_reason?: string
}

export interface RagEvaluationRetrievedDocument {
  rank: number
  chunk_id: string
  document_id: string
  title: string
  filename: string
  section: string
  page: number | null
  score: number | null
  snippet: string
  relevant: boolean
  relevance_reason?: string
  gold_set_labels?: string[]
  match_level?: string
  backend: string
}

export interface RagEvaluationCaseResult {
  query: string
  top_k: number
  expected_documents: Array<{
    label: string
    document_id: string
    matched_to_corpus: boolean
    title: string
  }>
  expected_document_ids: string[]
  retrieved: RagEvaluationRetrievedDocument[]
  retrieved_ids: string[]
  retrieved_count: number
  gold_set: {
    rows: RagEvaluationGoldRow[]
    found_count: number
    missing_count: number
    unmatched_count?: number
    ambiguous_count?: number
    found: RagEvaluationGoldRow[]
    missing: RagEvaluationGoldRow[]
    unmatched?: RagEvaluationGoldRow[]
    expected_count: number
    note?: string
  }
  relevance_method?: Record<string, unknown>
  zero_score_explanation?: string
  metrics: {
    recall_at_k: number
    mrr: number
    ndcg_at_k: number
    precision_at_k: number
    k: number
  }
  summaries: {
    recall_at_k: string
    mrr: string
    ndcg_at_k: string
  }
  calculations: Record<string, Record<string, unknown>>
  case_report: Record<string, unknown>
}

export interface RagEvaluationStage {
  id: string
  name: string
  purpose: string
  status: string
  duration_ms: number
  input: unknown
  processing: unknown
  output: unknown
}

export interface RagEvaluationBenchmark {
  mode: 'benchmark'
  test_query_count: number
  successful_evaluations: number
  queries_with_relevant_hits: number
  k: number
  dataset_source: string
  average_metrics: {
    average_recall_at_k: number
    average_mrr: number
    average_ndcg_at_k: number
    average_precision_at_k: number
  }
  cases: RagEvaluationCaseResult[]
  comparison_note: string
}

export interface RagEvaluationResult {
  mode: 'single' | 'benchmark'
  query: string
  top_k: number
  knowledge_base: {
    source: string
    synthetic: boolean
    document_count: number
    documents: Array<{
      id: string
      title: string
      filename: string
      synthetic: boolean
    }>
  }
  single: RagEvaluationCaseResult | null
  benchmark: RagEvaluationBenchmark | null
  pipeline: {
    stage_order: string[]
    stages: RagEvaluationStage[]
  }
  label: string
}

export interface RagEvaluationConfig {
  mode?: 'single' | 'benchmark'
  query?: string
  expected_documents?: string
  expected_document_ids?: string[]
  top_k?: number
  document_ids?: string[]
  dataset_id?: string
}

export async function runRagEvaluation(
  config: RagEvaluationConfig,
): Promise<PlaygroundExecuteResponse> {
  return executePlaygroundLab('rag-evaluation', {
    config: { ...config },
    async: false,
  })
}
