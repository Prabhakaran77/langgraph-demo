import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  StudioDocumentDetail,
  StudioExperimentList,
  StudioRagOverview,
  StudioVectorStore,
} from '../../api/studio'
import RagStudioView from './RagStudioView'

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
    count: 1,
    chunk_count: 2,
    token_estimate: 60,
    process_local: true,
    documents: [
      {
        document_id: 'doc-upload-1',
        filename: 'my-vpn-notes.md',
        source_type: 'markdown',
        chunk_count: 2,
        uploaded_at: '2026-01-01T00:00:00Z',
      },
    ],
  },
  policy_version: 'rag-policy-secret-v7',
}

const DOCUMENT_DETAIL: StudioDocumentDetail = {
  available: true,
  document: { document_id: 'doc-upload-1' },
  original: {
    filename: 'my-vpn-notes.md',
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
    block_count: 1,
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
      index: 0,
      page: 1,
      section: 'VPN',
      char_count: 120,
      token_estimate: 30,
      text: 'Connect through the corporate gateway.',
      text_truncated: false,
    },
  ],
  block_count: 1,
  blocks_truncated: false,
  text_limit: 1200,
  chunks: [
    {
      chunk_id: 'chunk-upload-secret-1',
      ordinal: 1,
      page: 1,
      section: 'VPN',
      char_count: 120,
      token_estimate: 30,
      content: 'Connect through the corporate gateway using the VPN client.',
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
      ended_at: '2026-01-01T00:00:00Z',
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
    {
      stage: 'chunked',
      status: 'completed',
      started_at: null,
      ended_at: null,
      duration_ms: 2,
      detail: '',
      warnings: [],
      error: null,
    },
    {
      stage: 'stored',
      status: 'completed',
      started_at: null,
      ended_at: null,
      duration_ms: 1,
      detail: '',
      warnings: [],
      error: null,
    },
    {
      stage: 'embedded',
      status: 'skipped',
      started_at: null,
      ended_at: null,
      duration_ms: null,
      detail: '',
      warnings: [],
      error: null,
      reason: 'Uploads are not embedded during upload.',
    },
    {
      stage: 'indexed',
      status: 'skipped',
      started_at: null,
      ended_at: null,
      duration_ms: null,
      detail: '',
      warnings: [],
      error: null,
      reason: 'Uploads are stored as text only.',
    },
  ],
  embedding: {
    status: 'not_run',
    provider: null,
    model: null,
    dimensions: null,
    reason: 'Uploads are searched with BM25 keyword matching only.',
  },
  indexing: {
    status: 'not_indexed',
    backend: 'uploads-bm25',
    vector_store: 'none',
    indexed_at: '2026-01-01T00:00:00Z',
    reason: 'Uploaded chunks stay lexical in this session.',
  },
  durations: { parse_ms: 2, chunk_ms: 2, total_ms: 9 },
  pdf_pages: [],
  pdf_pages_truncated: false,
  pdf_error: '',
  process_local: true,
  note: 'Process-local note secret.',
}

const EXPERIMENTS: StudioExperimentList = {
  available: true,
  experiments: [],
  count: 0,
  scope: 'own-experiments-secret',
  durable: true,
  backend: 'sqlite-secret',
  note: 'experiments note secret',
}

const OVERVIEW: StudioRagOverview = {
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
    count: 1,
    process_local: true,
    note: 'upload note secret',
    documents: [
      {
        id: 'doc-upload-1',
        document_id: 'doc-upload-1',
        filename: 'my-vpn-notes.md',
        title: 'My VPN Notes',
        source_type: 'markdown',
        version: 'v3-secret',
        tenant_id: 'tenant-upload-secret',
        acl_tags: ['acl-upload-secret'],
        tags: ['tag-upload-secret'],
        synthetic: false,
        language: 'en',
        checksum: 'checksum-upload-secret',
        size_bytes: 512,
        uploaded_at: '2026-01-01T00:00:00Z',
        block_count: 1,
        chunk_count: 1,
        token_estimate: 30,
        page_count: 1,
        section_count: 1,
        sections: ['VPN'],
        lifecycle: DOCUMENT_DETAIL.lifecycle,
        embedding: DOCUMENT_DETAIL.embedding!,
        indexing: DOCUMENT_DETAIL.indexing!,
        durations: DOCUMENT_DETAIL.durations!,
        process_local: true,
      },
    ],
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
      reason: 'Set OLLAMA_EMBEDDING_MODEL on the server to enable local semantic embeddings.',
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
        strategy: 'sentence',
        available: true,
        reason: '',
        default_chunk_size: 1200,
        default_chunk_overlap: 0,
        unit: 'characters',
        supports_overlap: false,
      },
      {
        strategy: 'heading',
        available: true,
        reason: '',
        default_chunk_size: 1200,
        default_chunk_overlap: 100,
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

beforeEach(() => {
  resourceState.queue.length = 0
})

describe('RagStudioView overview and learning stages', () => {
  it('shows only session uploads, hides RAG settings, and mounts all six staged panels', () => {
    // Render order: RAG overview, vector store, document inspector detail,
    // experiments list.
    queueData(OVERVIEW, VECTOR_STORE, DOCUMENT_DETAIL, EXPERIMENTS)
    const html = renderToStaticMarkup(createElement(RagStudioView))
    const visible = visibleText(html)

    expect(visible).toContain('RAG Studio')
    expect(visible).toContain('Learn by experimenting')
    expect(visible).not.toContain('Loading RAG configuration')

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
    expect(visible).toContain('Your documents this session')
    expect(visible).toContain('Only files you upload here appear.')
    expect(visible).toContain('my-vpn-notes.md')
    expect(visible).toContain(
      'Uploads are parsed, chunked, and searchable with BM25 keyword matching.',
    )

    // Corpus inventory and RAG settings are absent from the learner UI.
    expect(html).not.toContain('Corpus VPN Knowledge Base Secret')
    expect(html).not.toContain('corpus-doc-secret')
    expect(html).not.toContain('secret_setting_key')
    expect(html).not.toContain('secret_setting_value')
    expect(visible).not.toContain('RAG settings')
    expect(visible).not.toContain('RAG configuration')

    // Raw upload metadata stays behind technical disclosures.
    expect(visible).not.toContain('doc-upload-1')
    expect(visible).not.toContain('tenant-upload-secret')
    expect(visible).not.toContain('acl-upload-secret')
    expect(visible).not.toContain('checksum-upload-secret')
    expect(visible).not.toContain('2026-01-01T00:00:00Z')
    expect(visible).not.toContain('uploads-bm25')
    expect(visible).not.toContain('rag-policy-secret-v7')
    expect(visible).not.toContain('Process-local note secret.')
    expect(visible).not.toContain('experiments note secret')
    expect(visible).not.toContain('sqlite-secret')
    expect(visible).not.toContain('corpus-manifest-secret')
    expect(visible).not.toContain('owner-secret')

    // All six panels are mounted; only the Upload stage is visible.
    const panels = html.match(/<div class="studio__stage-panel"[^>]*>/g) ?? []
    expect(panels).toHaveLength(6)
    expect(panels[0]).not.toContain('hidden')
    expect(panels.filter((tag) => /\bhidden\b/.test(tag))).toHaveLength(5)

    // Technical disclosures exist for inspectable metadata.
    expect(html).toContain('Technical upload details')
    expect(html).toContain('Technical document details')
    expect(html).toContain('doc-upload-1')
  })

  it('shows the staged loading shell when configuration is still loading', () => {
    const html = renderToStaticMarkup(createElement(RagStudioView))
    expect(html).toContain('RAG Studio')
    expect(html).toContain('Loading RAG configuration')
    expect(html).not.toContain('studio__stage-panel')
  })
})
