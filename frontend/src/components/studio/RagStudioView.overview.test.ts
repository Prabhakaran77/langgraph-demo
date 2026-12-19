import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  StudioDocumentDetail,
  StudioRagOverview,
  StudioUploadDocument,
  StudioVectorStore,
} from '../../api/studio'
import RagStudioView from './RagStudioView'
import { fallbackRagStage, resolveRagStages } from './ragStages'
import type { RagStageInputs } from './ragStages'

const resourceState = vi.hoisted(() => ({
  queue: [] as Array<{
    data: unknown
    error: string
    busy: boolean
    reload: () => void
  }>,
}))

vi.mock('./useStudioResource', () => ({
  useStudioResource: () =>
    resourceState.queue.shift() ?? {
      data: null,
      error: '',
      busy: true,
      reload: () => undefined,
    },
}))

function queueData(...items: unknown[]): void {
  for (const data of items) {
    resourceState.queue.push({
      data,
      error: '',
      busy: false,
      reload: () => undefined,
    })
  }
}

function stripDetails(html: string): string {
  let output = ''
  let depth = 0
  const tokens = html.split(/(<\/?details\b[^>]*>)/i)
  for (const token of tokens) {
    if (/^<details\b/i.test(token)) {
      depth += 1
      continue
    }
    if (/^<\/details>/i.test(token)) {
      depth = Math.max(0, depth - 1)
      continue
    }
    if (depth === 0) output += token
  }
  return output
}

function visibleText(html: string): string {
  return stripDetails(html)
    .replace(/<[^>]+>/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/&nbsp;/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function uploadDocument(
  overrides: Partial<StudioUploadDocument> = {},
): StudioUploadDocument {
  return {
    id: 'doc-upload-1',
    document_id: 'doc-upload-1',
    filename: 'vpn-notes.md',
    title: 'VPN Notes',
    source_type: 'markdown',
    version: 'v1',
    tenant_id: 'tenant-upload-secret',
    acl_tags: ['acl-upload-secret'],
    tags: ['tag-upload-secret'],
    synthetic: true,
    language: 'en',
    checksum: 'checksum-upload-secret',
    size_bytes: 512,
    uploaded_at: '2026-01-01T00:00:00Z',
    block_count: 2,
    extracted_chars: 120,
    extracted_token_estimate: 30,
    chunk_count: 0,
    token_estimate: 0,
    page_count: 1,
    section_count: 1,
    sections: ['VPN'],
    chunking: {
      status: 'not_run',
      active_strategy: null,
      chunk_count: 0,
      updated_at: null,
    },
    vector_count: 0,
    lifecycle: [],
    embedding: {
      status: 'not_run',
      provider: null,
      model: null,
      dimensions: null,
      reason: '',
    },
    indexing: {
      status: 'not_indexed',
      backend: 'none',
      vector_store: 'none',
      indexed_at: '',
      reason: '',
    },
    durations: { parse_ms: 2, total_ms: 5 },
    process_local: true,
    ...overrides,
  }
}

const VECTOR_STORE: StudioVectorStore = {
  available: true,
  read_only: true,
  faiss: {
    available: false,
    backend: 'faiss',
    reason: 'No configured FAISS vector store is attached to this runtime.',
  },
  pgvector: {
    available: false,
    backend: 'pgvector',
    configured: false,
    schema: 'pgvector',
    reason: 'PostgreSQL is not configured on this runtime.',
  },
  uploads: {
    available: true,
    count: 0,
    chunk_count: 0,
    token_estimate: 0,
    process_local: true,
    documents: [],
  },
  session: {
    available: true,
    scope: 'access_fingerprint',
    documents: [],
    document_count: 0,
    vector_count: 0,
    process_local: true,
    note: 'Session vectors are process-local.',
  },
  policy_version: 'rag-policy-secret-v7',
}

function overview(uploads: StudioUploadDocument[] = []): StudioRagOverview {
  return {
    available: true,
    corpus: {
      available: true,
      reason: '',
      manifest_version: 'corpus-manifest-secret',
      document_count: 1,
      policy_version: 'rag-policy-secret-v7',
      note: 'corpus note secret',
      documents: [
        {
          id: 'corpus-doc-secret',
          document_id: 'corpus-doc-secret',
          title: 'Corpus VPN Knowledge Base Secret',
          source: 'corpus-secret-source',
          source_type: 'markdown',
          version: 'v1',
          owner: 'owner-secret',
          tenant_id: 'tenant-corpus-secret',
          acl_tags: ['acl-corpus-secret'],
          tags: ['corpus-tag-secret'],
          synthetic: false,
          language: 'en',
          checksum: 'checksum-corpus-secret',
          size_bytes: 1000,
        },
      ],
    },
    uploads: {
      available: true,
      count: uploads.length,
      documents: uploads,
      process_local: true,
      note: 'upload note secret',
    },
    settings: {
      secret_setting_key: 'secret_setting_value',
      chunker: 'recursive',
    },
    retrieval: {
      configured: false,
      backend: 'faiss-secret-backend',
      reason: 'configured retriever unavailable secret',
    },
    embeddings: {
      offline: {
        available: true,
        model: 'fake-hash-v1',
        dimensions: [128, 384],
        note: 'Deterministic hashed vectors for plumbing checks, not meaning.',
      },
      live: {
        available: false,
        provider: 'gemini',
        model: 'gemini-embedding-001',
        reason: 'Live provider calls are disabled on this server.',
      },
      ollama: {
        available: false,
        configured: false,
        model: 'nomic-embed-text',
        reason: 'Set OLLAMA_EMBEDDING_MODEL to enable local embeddings.',
      },
    },
    chunking: {
      available: true,
      fail_closed: ['semantic'],
      strategies: [
        {
          strategy: 'fixed',
          available: true,
          reason: '',
          default_chunk_size: 1200,
          default_chunk_overlap: 0,
          unit: 'characters',
          supports_overlap: true,
        },
        {
          strategy: 'recursive',
          available: true,
          reason: '',
          default_chunk_size: 1600,
          default_chunk_overlap: 200,
          unit: 'characters',
          supports_overlap: true,
        },
        {
          strategy: 'semantic',
          available: false,
          reason: 'semantic chunking is not implemented',
          default_chunk_size: null,
          default_chunk_overlap: null,
          unit: 'characters',
          supports_overlap: false,
        },
      ],
    },
    vector_store: VECTOR_STORE,
  }
}

const DOCUMENT_DETAIL: StudioDocumentDetail = {
  available: true,
  document: { document_id: 'doc-upload-1' },
  original: {
    filename: 'vpn-notes.md',
    source_type: 'markdown',
    size_bytes: 512,
    version: 'v3-secret',
    checksum: 'checksum-upload-secret',
    tenant_id: 'tenant-upload-secret',
    acl_tags: ['acl-upload-secret'],
    path_available: true,
  },
  extracted: {
    source_type: 'markdown',
    block_count: 2,
    total_chars: 120,
    token_estimate: 30,
  },
  normalization: {
    applied: true,
    original_bytes: 512,
    structured_chars: 120,
    removed_pdf_lines: null,
    page_diagnostics: false,
    note: 'Unicode and whitespace normalized.',
  },
  structure: {
    section_count: 1,
    sections: ['VPN'],
    page_count: 1,
    pages: [1],
  },
  blocks: [
    {
      index: 1,
      page: 1,
      section: 'VPN',
      char_count: 60,
      token_estimate: 15,
      text: 'Connect through the corporate gateway.',
      text_truncated: false,
    },
    {
      index: 2,
      page: 1,
      section: 'VPN',
      char_count: 60,
      token_estimate: 15,
      text: 'Then open the VPN client and sign in.',
      text_truncated: false,
    },
  ],
  block_count: 2,
  blocks_truncated: false,
  chunks: [
    {
      chunk_id: 'chunk-upload-secret-1',
      ordinal: 1,
      page: 1,
      section: 'VPN',
      char_count: 120,
      token_estimate: 30,
      content: 'Stale chunk content that Stage 1 must not show.',
      content_truncated: false,
      metadata: { char_start: 0, overlap_with_previous: 0 },
    },
  ],
  chunk_count: 1,
  chunks_truncated: false,
  lifecycle: [
    {
      stage: 'received',
      status: 'completed',
      started_at: '2026-01-01T00:00:00Z',
      ended_at: null,
      duration_ms: 1,
      detail: '',
      warnings: [],
      error: null,
    },
    {
      stage: 'parsed',
      status: 'completed',
      started_at: null,
      ended_at: null,
      duration_ms: 2,
      detail: '',
      warnings: [],
      error: null,
    },
  ],
  embedding: {
    status: 'not_run',
    provider: null,
    model: null,
    dimensions: null,
    reason: 'Uploads are not embedded during upload.',
  },
  indexing: {
    status: 'not_indexed',
    backend: 'none',
    vector_store: 'none',
    indexed_at: '',
    reason: 'Uploads are stored as text only.',
  },
  durations: { parse_ms: 2, chunk_ms: 0, total_ms: 4 },
  pdf_pages: [],
  pdf_pages_truncated: false,
  pdf_error: '',
  process_local: true,
  note: 'Process-local note secret.',
}

beforeEach(() => {
  resourceState.queue.length = 0
})

describe('RagStudioView workflow', () => {
  it('renders the six-stage navigator and only the Stage 1 upload panel', () => {
    queueData(overview(), VECTOR_STORE)
    const html = renderToStaticMarkup(createElement(RagStudioView))
    const visible = visibleText(html)

    expect(visible).toContain('RAG Studio')
    expect(visible).toContain('Learn by experimenting')
    expect(visible).toContain('Start fresh')
    expect(visible).not.toContain('RAG end to end')
    for (const label of [
      'Upload',
      'Chunking',
      'Embeddings',
      'Vector storage',
      'Retrieval',
      'Compare',
    ]) {
      expect(visible).toContain(label)
    }

    expect(visible).toContain('Upload a document')
    expect(visible).toContain('Choose files')
    expect(visible).toContain('Choose a folder')
    expect(visible).toContain('No document uploaded yet.')
    expect(visible).toContain('Current')
    expect(visible).toContain('Waiting')

    // Strict stage separation: only the active stage is rendered.
    expect(html.match(/class="studio__stage-panel"/g) ?? []).toHaveLength(1)
    expect(visible).not.toContain('Select chunking strategy')
    expect(visible).not.toContain('Choose vector size and query')
    expect(visible).not.toContain('Ask a question')
    expect(visible).not.toContain('Compare experiments')
    expect(visible).not.toContain('Your documents this session')

    // Corpus inventory and RAG settings are absent from the learner UI.
    expect(html).not.toContain('Corpus VPN Knowledge Base Secret')
    expect(html).not.toContain('secret_setting_key')
    expect(html).not.toContain('secret_setting_value')
  })

  it('shows extraction-only Stage 1 content and hides stored chunks', () => {
    queueData(overview([uploadDocument()]), VECTOR_STORE, DOCUMENT_DETAIL)
    const html = renderToStaticMarkup(createElement(RagStudioView))
    const visible = visibleText(html)

    expect(visible).toContain('Selected document: vpn-notes.md')
    expect(visible).toContain('Extracted text preview')
    expect(visible).toContain('Extraction only')
    expect(visible).toContain('Connect through the corporate gateway.')
    expect(visible).toContain('Then open the VPN client and sign in.')
    expect(visible).toContain('120 characters extracted')

    // Chunking, embeddings, vectors, and lifecycle details stay out of Stage 1.
    expect(visible).not.toContain('Stale chunk content that Stage 1 must not show.')
    expect(visible).not.toContain('Saved during upload')
    expect(visible).not.toContain('Ingestion steps')
    expect(visible).not.toContain('Received file')
    expect(visible).not.toContain('Keyword search only')
    expect(visible).not.toContain('Not embedded')
    expect(html).not.toContain('Technical document details')
    expect(html).not.toContain('chunk-upload-secret-1')
  })

  it('marks later stages available once chunks exist and waits for vectors', () => {
    const chunked = uploadDocument({
      chunk_count: 2,
      token_estimate: 60,
      chunking: {
        status: 'completed',
        active_strategy: 'recursive',
        chunk_count: 2,
        updated_at: '2026-01-01T00:01:00Z',
      },
    })
    queueData(overview([chunked]), VECTOR_STORE, DOCUMENT_DETAIL)
    const html = renderToStaticMarkup(createElement(RagStudioView))
    const visible = visibleText(html)

    expect(visible).toContain('Completed')
    expect(visible).toContain('Available')
    expect(visible).toContain('Generate embeddings in Stage 3 first.')
  })

  it('falls back to an earlier stage when the requested stage is blocked', () => {
    queueData(overview(), VECTOR_STORE)
    const html = renderToStaticMarkup(
      createElement(RagStudioView, { initialStage: 'chunking' }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Upload a document')
    expect(visible).not.toContain('Select chunking strategy')
  })

  it('renders a requested stage directly when its inputs exist', () => {
    queueData(overview([uploadDocument()]), VECTOR_STORE)
    const html = renderToStaticMarkup(
      createElement(RagStudioView, { initialStage: 'chunking' }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Select chunking strategy')
    expect(visible).toContain('Run chunking')
    expect(visible).not.toContain('Choose files')
  })

  it('shows the staged loading shell when configuration is still loading', () => {
    const html = renderToStaticMarkup(createElement(RagStudioView))
    expect(html).toContain('RAG Studio')
    expect(html).toContain('Loading RAG configuration')
    expect(html).not.toContain('studio__stage-panel')
  })
})

function stageInputs(overrides: Partial<RagStageInputs> = {}): RagStageInputs {
  return {
    activeStage: 'upload',
    hasDocument: false,
    hasChunks: false,
    hasVectors: false,
    hasRetrieval: false,
    experimentCount: 0,
    chunkingDirty: false,
    embeddingDirty: false,
    ...overrides,
  }
}

describe('resolveRagStages', () => {
  it('blocks every downstream stage until a document is uploaded', () => {
    const stages = resolveRagStages(stageInputs())
    const byId = Object.fromEntries(stages.map((stage) => [stage.id, stage]))

    expect(byId.upload.status).toBe('current')
    for (const id of ['chunking', 'embedding', 'vector', 'retrieval', 'experiments']) {
      expect(byId[id].blocked).toBe(true)
      expect(byId[id].status).toBe('waiting')
      expect(byId[id].prerequisite).toContain('Upload a document')
    }
  })

  it('marks chunking complete and unblocks retrieval once chunks exist', () => {
    const stages = resolveRagStages(
      stageInputs({ hasDocument: true, hasChunks: true }),
    )
    const byId = Object.fromEntries(stages.map((stage) => [stage.id, stage]))

    expect(byId.upload.complete).toBe(true)
    expect(byId.chunking.status).toBe('completed')
    expect(byId.embedding.status).toBe('available')
    expect(byId.retrieval.status).toBe('available')
    expect(byId.vector.blocked).toBe(true)
    expect(byId.vector.prerequisite).toContain('Generate embeddings')
    expect(byId.experiments.status).toBe('available')
  })

  it('completes vector storage and retrieval when their results exist', () => {
    const stages = resolveRagStages(
      stageInputs({
        activeStage: 'vector',
        hasDocument: true,
        hasChunks: true,
        hasVectors: true,
        hasRetrieval: true,
        experimentCount: 2,
      }),
    )
    const byId = Object.fromEntries(stages.map((stage) => [stage.id, stage]))

    expect(byId.vector.status).toBe('current')
    expect(byId.vector.complete).toBe(true)
    expect(byId.embedding.status).toBe('completed')
    expect(byId.retrieval.status).toBe('completed')
    expect(byId.experiments.status).toBe('completed')
  })

  it('blocks embeddings, vectors, and retrieval after chunk settings change', () => {
    const stages = resolveRagStages(
      stageInputs({
        activeStage: 'chunking',
        hasDocument: true,
        hasChunks: true,
        hasVectors: true,
        chunkingDirty: true,
      }),
    )
    const byId = Object.fromEntries(stages.map((stage) => [stage.id, stage]))

    expect(byId.chunking.status).toBe('current')
    expect(byId.chunking.complete).toBe(false)
    expect(byId.embedding.blocked).toBe(true)
    expect(byId.embedding.prerequisite).toContain('Re-run Stage 2 chunking')
    expect(byId.vector.blocked).toBe(true)
    expect(byId.retrieval.blocked).toBe(true)
  })

  it('blocks only vector storage after the embedding size changes', () => {
    const stages = resolveRagStages(
      stageInputs({
        hasDocument: true,
        hasChunks: true,
        hasVectors: true,
        embeddingDirty: true,
      }),
    )
    const byId = Object.fromEntries(stages.map((stage) => [stage.id, stage]))

    expect(byId.embedding.status).toBe('available')
    expect(byId.vector.blocked).toBe(true)
    expect(byId.vector.prerequisite).toContain('Re-run Stage 3 embeddings')
    expect(byId.retrieval.blocked).toBe(false)
  })

  it('falls back to the nearest earlier open stage', () => {
    const stages = resolveRagStages(stageInputs({ activeStage: 'retrieval' }))
    expect(fallbackRagStage(stages, 'retrieval')).toBe('upload')

    const open = resolveRagStages(
      stageInputs({ activeStage: 'retrieval', hasDocument: true, hasChunks: true }),
    )
    expect(fallbackRagStage(open, 'retrieval')).toBe('embedding')
  })
})
