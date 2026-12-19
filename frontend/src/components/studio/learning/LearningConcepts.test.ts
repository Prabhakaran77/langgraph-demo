import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type {
  StudioUploadDocument,
  StudioVectorStore,
} from '../../../api/studio'
import ChunkingConcept from './ChunkingConcept'
import EmbeddingConcept from './EmbeddingConcept'
import RagPipelineConcept from './RagPipelineConcept'
import VectorStoreConcept from './VectorStoreConcept'
import {
  rankNearest,
  simulateFixedChunks,
  simulateHashVector,
} from './simulations'

const UPLOAD: StudioUploadDocument = {
  id: 'upload-1',
  document_id: 'upload-1',
  filename: 'vpn.pdf',
  title: 'VPN Guide',
  source_type: 'pdf',
  version: '1',
  tenant_id: 'demo',
  acl_tags: ['employee'],
  tags: [],
  synthetic: true,
  language: 'en',
  checksum: 'checksum',
  size_bytes: 1234,
  uploaded_at: '2026-01-01T00:00:00Z',
  block_count: 2,
  chunk_count: 2,
  token_estimate: 40,
  chunking: {
    status: 'completed',
    active_strategy: 'recursive',
    chunk_count: 2,
  },
  process_local: true,
}

const STORE: StudioVectorStore = {
  available: true,
  read_only: true,
  faiss: {
    available: false,
    backend: 'faiss',
    reason: 'No shared FAISS index attached.',
  },
  pgvector: {
    available: true,
    backend: 'pgvector',
    configured: true,
    schema: 'nexus',
    reason: '',
  },
  uploads: {
    available: true,
    count: 1,
    chunk_count: 2,
    token_estimate: 40,
    documents: [
      {
        document_id: 'upload-1',
        filename: 'vpn.pdf',
        source_type: 'pdf',
        chunk_count: 2,
        uploaded_at: '2026-01-01T00:00:00Z',
      },
    ],
  },
  session: {
    available: true,
    backend: 'pgvector',
    persistent: true,
    storage_status: 'persisted',
    scope: 'access_fingerprint',
    process_local: false,
    note: 'Persisted in PostgreSQL + pgvector.',
    document_count: 1,
    vector_count: 1,
    documents: [
      {
        document_id: 'upload-1',
        filename: 'vpn.pdf',
        title: 'VPN Guide',
        chunk_count: 1,
        vector_count: 1,
        embedding: { status: 'persisted' },
        workflow_embedding: {
          model: 'gemini-embedding-2',
          model_id: 'gemini:gemini-embedding-2',
          dimensions: 4,
        },
        vectors: [
          {
            chunk_id: 'chk_1',
            ordinal: 1,
            page: 2,
            section: 'Reset',
            content: 'Reset the VPN profile from Settings.',
            content_preview: 'Reset the VPN profile from Settings.',
            dimensions: 4,
            vector_preview: [0.1, 0.2, 0.3, 0.4],
            vector_values: [0.1, 0.2, 0.3, 0.4],
            vector_norm: 0.5477,
            provider: 'gemini',
            provider_label: 'Google Gemini',
            model: 'gemini-embedding-2',
            model_id: 'gemini:gemini-embedding-2',
          },
        ],
      },
    ],
  },
  policy_version: 'v1',
}

describe('learning concepts', () => {
  it('renders the RAG concept in watch, explore, and experiment modes', () => {
    const watch = renderToStaticMarkup(createElement(RagPipelineConcept))
    expect(watch).toContain('RAG end to end')
    expect(watch).toContain('Query')
    expect(watch).toContain('Retrieve')
    expect(watch).toContain('Step 1 of 7')
    expect(watch).toContain('Play')

    const explore = renderToStaticMarkup(
      createElement(RagPipelineConcept, { initialMode: 'explore' }),
    )
    expect(explore).toContain('How many chunks go into the context?')
    expect(explore).toContain('Context sent to the LLM')
    expect(explore).toContain('Illustrative sample scores')

    const experiment = renderToStaticMarkup(
      createElement(RagPipelineConcept, {
        initialMode: 'experiment',
        documentTitle: 'vpn.pdf',
        stages: [
          { label: 'Upload', status: 'Completed' },
          { label: 'Retrieval', status: 'Available' },
        ],
        chunkCount: 3,
        vectorCount: 2,
        retrievalAvailable: true,
      }),
    )
    expect(experiment).toContain('vpn.pdf')
    expect(experiment).toContain('3 active chunk(s)')
    expect(experiment).toContain('2 stored vector(s)')
    expect(experiment).toContain('Retrieval has run')
    expect(experiment).toContain('Completed')
    expect(experiment).toContain('Available')
  })

  it('renders the chunking concept and real stored-chunk experiment shell', () => {
    const watch = renderToStaticMarkup(createElement(ChunkingConcept))
    expect(watch).toContain('Chunking and overlap')
    expect(watch).toContain('Start with one text')

    const explore = renderToStaticMarkup(
      createElement(ChunkingConcept, { initialMode: 'explore' }),
    )
    expect(explore).toContain('Text to split')
    expect(explore).toContain('Chunk size: 60')
    expect(explore).toContain('Overlap: 10')

    const experiment = renderToStaticMarkup(
      createElement(ChunkingConcept, {
        initialMode: 'experiment',
        document: UPLOAD,
      }),
    )
    expect(experiment).toContain('vpn.pdf')
    expect(experiment).toContain('Loading stored chunks for vpn.pdf')
  })

  it('renders the embedding concept and backend experiment controls', () => {
    const watch = renderToStaticMarkup(createElement(EmbeddingConcept))
    expect(watch).toContain('Text becomes a vector')
    expect(watch).toContain('Text is the input')

    const explore = renderToStaticMarkup(
      createElement(EmbeddingConcept, { initialMode: 'explore' }),
    )
    expect(explore).toContain('Text to embed')
    expect(explore).toContain('Dimensions')
    expect(explore).toContain('Illustrative browser hash')

    const experiment = renderToStaticMarkup(
      createElement(EmbeddingConcept, { initialMode: 'experiment' }),
    )
    expect(experiment).not.toContain('Text to embed with the real backend')
    expect(experiment).not.toContain('Run backend hash embedding')
  })

  it('renders the vector-store concept with actual persisted records', () => {
    const watch = renderToStaticMarkup(
      createElement(VectorStoreConcept, { store: STORE, document: UPLOAD }),
    )
    expect(watch).toContain('Vector storage and nearest-neighbour search')
    expect(watch).toContain('A chunk is text')
    expect(watch).toContain('Build an index')

    const explore = renderToStaticMarkup(
      createElement(VectorStoreConcept, {
        store: STORE,
        document: UPLOAD,
        initialMode: 'explore',
      }),
    )
    expect(explore).toContain('Nearest neighbours to return: 3')
    expect(explore).toContain('MFA prompt')
    expect(explore).toContain('Illustrative points in two dimensions')

    const experiment = renderToStaticMarkup(
      createElement(VectorStoreConcept, {
        store: STORE,
        document: UPLOAD,
        initialMode: 'experiment',
      }),
    )
    expect(experiment).toContain('PostgreSQL + pgvector')
    expect(experiment).toContain('chk_1')
    expect(experiment).toContain('Reset the VPN profile from Settings.')
    expect(experiment).toContain('gemini-embedding-2')
    expect(experiment).toContain('4 dims')
    expect(experiment).toContain('Advanced: full stored vector')
  })
})

describe('learning simulations', () => {
  it('changes chunk boundaries when size and overlap change', () => {
    const text = 'abcdefghijklmnopqrstuvwxyz'
    const noOverlap = simulateFixedChunks(text, 10, 0)
    assertFirstChunk(noOverlap, 0, 10)
    expect(noOverlap[1].start).toBe(10)

    const overlap = simulateFixedChunks(text, 10, 4)
    assertFirstChunk(overlap, 0, 10)
    expect(overlap[1].start).toBe(6)
    expect(overlap[1].text.slice(0, 4)).toBe(noOverlap[0].text.slice(-4))

    const clamped = simulateFixedChunks(text, 10, 99)
    expect(clamped[1].start).toBe(1)
  })

  it('produces deterministic, normalized hash vectors at any dimension', () => {
    const first = simulateHashVector('reset the vpn profile', 16)
    const second = simulateHashVector('reset the vpn profile', 16)
    expect(first).toEqual(second)
    expect(first).toHaveLength(16)
    const norm = Math.sqrt(
      first.reduce((total, value) => total + value * value, 0),
    )
    expect(norm).toBeCloseTo(1, 6)
    expect(simulateHashVector('different words entirely', 16)).not.toEqual(first)
    expect(simulateHashVector('reset the vpn profile', 8)).toHaveLength(8)
  })

  it('returns sorted nearest neighbours for the requested k', () => {
    const nearest = rankNearest(3)
    expect(nearest).toHaveLength(3)
    expect([...nearest].sort((a, b) => a.distance - b.distance)).toEqual(nearest)
    expect(rankNearest(1)).toHaveLength(1)
    expect(rankNearest(6)).toHaveLength(6)
  })
})

function assertFirstChunk(
  chunks: Array<{ start: number; end: number }>,
  start: number,
  end: number,
): void {
  expect(chunks[0].start).toBe(start)
  expect(chunks[0].end).toBe(end)
}
