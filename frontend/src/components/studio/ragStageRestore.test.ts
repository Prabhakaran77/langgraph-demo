import { describe, expect, it } from 'vitest'

import type {
  StudioDocumentDetail,
  StudioSessionVectorDocument,
  StudioUploadDocument,
} from '../../api/studio'
import { restoredChunkingRun, restoredEmbeddings } from './ragStageRestore'

const document = {
  id: 'doc-1',
  document_id: 'doc-1',
  filename: 'vpn.md',
  title: 'VPN',
  source_type: 'markdown',
  version: '1',
  tenant_id: 'demo',
  acl_tags: ['employee'],
  tags: [],
  synthetic: true,
  language: 'en',
  checksum: 'x',
  size_bytes: 10,
  uploaded_at: '2026-01-01T00:00:00Z',
  block_count: 1,
  chunk_count: 2,
  token_estimate: 8,
  chunking: {
    active_strategy: 'fixed',
    chunk_size: 60,
    chunk_overlap: 10,
    boundary_policy: 'page_aware',
    updated_at: '2026-01-01T00:01:00Z',
  },
} as StudioUploadDocument

const detail = {
  available: true,
  document: {},
  original: {},
  extracted: {},
  normalization: {},
  structure: {},
  blocks: [],
  block_count: 0,
  pdf_pages: [],
  pdf_pages_truncated: false,
  pdf_error: '',
  process_local: true,
  note: '',
  chunks: [
    {
      chunk_id: 'chk_1',
      ordinal: 0,
      page: 2,
      section: 'Reset',
      char_count: 24,
      token_estimate: 6,
      content: 'VPN reset steps',
      content_full: 'VPN reset steps\nHold the button.',
      content_truncated: true,
      metadata: { char_start: 0 },
    },
    {
      chunk_id: 'chk_2',
      ordinal: 1,
      page: 3,
      section: 'Install',
      char_count: 20,
      token_estimate: 5,
      content: 'Install steps',
      content_truncated: false,
      metadata: {},
    },
  ],
  chunks_truncated: false,
} as unknown as StudioDocumentDetail

const vectorDocument = {
  document_id: 'doc-1',
  upload_id: 'doc-1',
  filename: 'vpn.md',
  title: 'VPN',
  chunk_count: 2,
  vector_count: 2,
  embedding: {},
  workflow_embedding: {
    provider: 'fake',
    model: 'fake-hash-v1',
    dimensions: 16,
  },
  persistent: true,
  vectors: [
    {
      chunk_id: 'chk_1',
      ordinal: 0,
      section: 'Reset',
      page: 2,
      content: 'VPN reset steps',
      content_preview: 'VPN reset',
      dimensions: 16,
      vector_preview: [0.1],
      vector_values: [0.1, 0.2],
      vector_norm: 0.22,
      normalized: true,
      provider: 'fake',
      model: 'fake-hash-v1',
    },
  ],
} as unknown as StudioSessionVectorDocument

describe('RAG stage restore', () => {
  it('restores persisted chunking configuration and saved chunks', () => {
    const run = restoredChunkingRun(document, detail, 'fixed')
    expect(run).not.toBeNull()
    expect(run?.requested.chunk_size).toBe(60)
    expect(run?.requested.chunk_overlap).toBe(10)
    expect(run?.requested.boundary_policy).toBe('page_aware')
    expect(run?.strategies[0].strategy).toBe('fixed')
    expect(run?.strategies[0].chunks).toHaveLength(2)
    // Full content is preferred, and raw preview fields are not rewritten.
    expect(run?.strategies[0].chunks[0].content).toBe(
      'VPN reset steps\nHold the button.',
    )
    expect(run?.strategies[0].chunks[0].preview).toBe('VPN reset steps')
    expect(run?.strategies[0].total_chars).toBe(44)
    expect(run?.persisted?.chunk_count).toBe(2)
    expect(run?.measurement.source).toBe('restored_from_backend')
  })

  it('returns null when the document has no saved chunks', () => {
    expect(
      restoredChunkingRun(document, { ...detail, chunks: [] }, 'fixed'),
    ).toBeNull()
  })

  it('restores stored embeddings without regenerating them', () => {
    const restored = restoredEmbeddings(vectorDocument)
    expect(restored).not.toBeNull()
    expect(restored?.summary).toEqual({
      count: 1,
      provider: 'fake',
      model: 'fake-hash-v1',
      dimensions: 16,
      persistent: true,
    })
    expect(restored?.vectors.chk_1.status).toBe('stored')
    expect(restored?.vectors.chk_1.vector_values).toEqual([0.1, 0.2])
    expect(restored?.vectors.chk_1.dimensions).toBe(16)
  })

  it('returns null when no vectors were stored', () => {
    expect(restoredEmbeddings(undefined)).toBeNull()
    expect(
      restoredEmbeddings({ ...vectorDocument, vectors: [] }),
    ).toBeNull()
  })
})
