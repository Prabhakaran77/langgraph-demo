/**
 * Map persisted backend records back to the RAG Studio stage view models.
 *
 * These functions are pure and read-only: they never trigger processing and
 * never alter the stored content. They exist so returning to a completed stage
 * shows the real saved data instead of an empty state.
 */

import type {
  StudioChunkPreview,
  StudioChunkingRun,
  StudioChunkingStrategyResult,
  StudioDocumentDetail,
  StudioEmbeddingChunkResult,
  StudioSessionVectorDocument,
  StudioUploadDocument,
} from '../../api/studio'

export interface RestoredEmbeddingSummary {
  count: number
  provider: string
  model: string
  dimensions: number
  persistent: boolean
}

export interface RestoredEmbeddings {
  vectors: Record<string, StudioEmbeddingChunkResult>
  summary: RestoredEmbeddingSummary
}

function chunkPreview(item: NonNullable<StudioDocumentDetail['chunks']>[number]): StudioChunkPreview {
  return {
    chunk_id: item.chunk_id,
    ordinal: item.ordinal,
    section: item.section,
    page: item.page,
    char_count: item.char_count,
    token_estimate: item.token_estimate,
    preview: item.content,
    preview_truncated: item.content_truncated,
    content: item.content_full ?? item.content,
    content_truncated: item.content_truncated,
    parent_context_available: false,
    metadata: item.metadata,
  }
}

export function restoredChunkingRun(
  document: StudioUploadDocument,
  detail: StudioDocumentDetail,
  strategy: string,
): StudioChunkingRun | null {
  const saved = detail.chunks ?? []
  if (!saved.length) return null
  const chunks = saved.map(chunkPreview)
  const result: StudioChunkingStrategyResult = {
    strategy,
    available: true,
    reason: '',
    chunk_count: chunks.length,
    total_chars: chunks.reduce((sum, item) => sum + item.char_count, 0),
    total_tokens: chunks.reduce((sum, item) => sum + item.token_estimate, 0),
    latency_ms: 0,
    preview_count: chunks.length,
    chunks_truncated: Boolean(detail.chunks_truncated),
    chunks,
  }
  return {
    available: true,
    document: detail.document,
    requested: {
      strategies: [strategy],
      chunk_size: document.chunking?.chunk_size ?? null,
      chunk_overlap: document.chunking?.chunk_overlap ?? null,
      boundary_policy: document.chunking?.boundary_policy ?? 'continuous',
    },
    strategies: [result],
    persisted: {
      document_id: document.document_id,
      active_strategy: strategy,
      chunk_count: chunks.length,
      chunk_config: document.chunking ?? {},
      chunks_updated_at: document.chunking?.updated_at ?? null,
      downstream_invalidated: false,
      note: 'Restored from the persisted active chunks; no processing was run.',
    },
    latency_ms: 0,
    measurement: {
      source: 'restored_from_backend',
      process_local: Boolean(document.process_local),
    },
  }
}

export function restoredEmbeddings(
  entry: StudioSessionVectorDocument | undefined,
): RestoredEmbeddings | null {
  const records = entry?.vectors ?? []
  if (!entry || !records.length) return null
  const vectors: Record<string, StudioEmbeddingChunkResult> = {}
  for (const vector of records) {
    vectors[vector.chunk_id] = {
      chunk_id: vector.chunk_id,
      ordinal: Number(vector.ordinal ?? 0),
      page: vector.page ?? null,
      section: vector.section ?? null,
      status: 'stored',
      char_count: Number(vector.char_count ?? (vector.content?.length || 0)),
      content_preview:
        vector.content_preview || (vector.content ?? '').slice(0, 240),
      content_truncated: Boolean(vector.content_truncated),
      dimensions: Number(vector.dimensions ?? 0),
      vector_preview: vector.vector_preview ?? [],
      vector_values: vector.vector_values ?? [],
      vector_norm: Number(vector.vector_norm ?? 0),
      normalized: Boolean(vector.normalized),
      provider: String(vector.provider ?? ''),
      provider_label: String(vector.provider_label ?? ''),
      model: String(vector.model ?? ''),
      model_id: String(vector.model_id ?? ''),
    }
  }
  const workflow = entry.workflow_embedding ?? {}
  return {
    vectors,
    summary: {
      count: records.length,
      provider: String(workflow.provider ?? ''),
      model: String(workflow.model ?? ''),
      dimensions: Number(workflow.dimensions ?? 0),
      persistent: Boolean(entry.persistent),
    },
  }
}
