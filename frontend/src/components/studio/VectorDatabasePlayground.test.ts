import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  StudioSessionVector,
  StudioVectorDbOverview,
  StudioVectorDbRecordsResponse,
  StudioVectorExperiment,
  StudioVectorExperimentList,
  StudioVectorStore,
  StudioVectorTableList,
  StudioVectorTableMetadata,
  StudioVectorTableRecords,
} from '../../api/studio'
import VectorDatabasePlayground from './VectorDatabasePlayground'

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

function visibleText(html: string): string {
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/\s+/g, ' ')
    .trim()
}

const UPLOAD_VECTOR: StudioSessionVector = {
  chunk_id: 'chk_upload_1',
  document_id: 'upload-1',
  filename: 'vpn.pdf',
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
  created_at: '2026-01-01T00:00:00Z',
}

const EXPERIMENT: StudioVectorExperiment = {
  ...UPLOAD_VECTOR,
  id: 'exp_1',
  chunk_id: 'exp_1',
  document_id: 'experiment',
  filename: 'Test experiment',
  label: 'Test experiment',
  content: 'Experimental passage about VPN gateways.',
  content_preview: 'Experimental passage about VPN gateways.',
  updated_at: '2026-01-01T00:01:00Z',
  source: 'experiment',
}

const DOCUMENT = {
  document_id: 'upload-1',
  upload_id: 'upload-1',
  filename: 'vpn.pdf',
  title: 'vpn.pdf',
  chunk_count: 1,
  vector_count: 1,
  embedding: { status: 'persisted' },
  workflow_embedding: {
    model: 'gemini-embedding-2',
    model_id: 'gemini:gemini-embedding-2',
    dimensions: 4,
  },
  vectors: [UPLOAD_VECTOR],
  storage_backend: 'pgvector',
  persistent: true,
}

const OVERVIEW: StudioVectorDbOverview = {
  available: true,
  backend: 'pgvector',
  persistent: true,
  process_local: false,
  schema: {
    available: true,
    backend: 'pgvector',
    schema: 'nexus',
    database: 'nexus',
    server_version: 'PostgreSQL 17',
    pgvector_version: '0.8.0',
    configured_vector_dimension: 4,
    tables: [
      {
        name: 'upload_vectors',
        columns: [
          {
            column: 'chunk_id',
            data_type: 'text',
            udt_name: 'text',
            nullable: false,
            default: null,
          },
          {
            column: 'embedding',
            data_type: 'USER-DEFINED',
            udt_name: 'vector',
            nullable: false,
            default: null,
          },
        ],
      },
    ],
    indexes: [
      {
        name: 'upload_vectors_embedding_idx',
        definition:
          'CREATE INDEX upload_vectors_embedding_idx ON nexus.upload_vectors USING hnsw (embedding vector_cosine_ops)',
      },
    ],
    configuration: { schema: 'nexus', vector_dimension: 4 },
    scope: 'access_fingerprint',
  },
  documents: [DOCUMENT],
  document_count: 1,
  chunk_count: 1,
  vector_count: 1,
  experiments: [EXPERIMENT],
  experiment_count: 1,
  note: 'Read from PostgreSQL + pgvector for this access scope.',
}

const RECORDS: StudioVectorDbRecordsResponse = {
  available: true,
  backend: 'pgvector',
  records: [UPLOAD_VECTOR],
  count: 1,
  documents: [DOCUMENT],
  experiments: [EXPERIMENT],
  note: 'Records are scoped by access fingerprint, tenant, and ACL.',
}

const EXPERIMENTS: StudioVectorExperimentList = {
  available: true,
  backend: 'pgvector',
  table: 'vector_experiments',
  experiments: [EXPERIMENT],
  count: 1,
  note: 'Experiments are isolated from uploaded-document records.',
}

const TABLES: StudioVectorTableList = {
  available: true,
  schema: 'nexus',
  tables: [
    {
      schema: 'nexus',
      name: 'upload_vectors',
      type: 'table',
      row_count: 1,
      row_count_exact: true,
      columns: 3,
      vector_column: 'embedding',
    },
  ],
  count: 1,
  note: 'Only access-scoped vector tables are exposed.',
}

const TABLE_METADATA: StudioVectorTableMetadata = {
  available: true,
  schema: 'nexus',
  table: 'upload_vectors',
  type: 'table',
  columns: [
    {
      column: 'chunk_id',
      data_type: 'text',
      udt_name: 'text',
      nullable: false,
      default: null,
      primary_key: false,
      foreign_key: null,
    },
    {
      column: 'content',
      data_type: 'text',
      udt_name: 'text',
      nullable: false,
      default: null,
      primary_key: false,
      foreign_key: null,
    },
    {
      column: 'embedding',
      data_type: 'USER-DEFINED',
      udt_name: 'vector',
      nullable: false,
      default: null,
      primary_key: false,
      foreign_key: null,
    },
  ],
  indexes: [
    {
      name: 'upload_vectors_embedding_idx',
      type: 'hnsw',
      definition:
        'CREATE INDEX upload_vectors_embedding_idx ON nexus.upload_vectors USING hnsw (embedding vector_cosine_ops)',
      columns: ['embedding'],
    },
  ],
  statistics: {
    row_count_exact: 1,
    scoped_row_bytes_exact: 4096,
    table_row_estimate: 12,
    vector_dimensions: [{ dimensions: 4, records: 1 }],
    note: 'Exact scoped values plus an estimate.',
  },
  configured_vector_dimension: 4,
  note: 'Introspected from PostgreSQL.',
}

const TABLE_RECORDS: StudioVectorTableRecords = {
  available: true,
  schema: 'nexus',
  table: 'upload_vectors',
  type: 'table',
  columns: TABLE_METADATA.columns,
  rows: [
    {
      _row_id: 'row-1',
      chunk_id: 'chk_upload_1',
      content: 'Reset the VPN profile from Settings.',
      embedding: {
        type: 'vector',
        dimensions: 4,
        preview: [0.1, 0.2, 0.3, 0.4],
        norm: 0.5477,
      },
    },
  ],
  page: 1,
  page_size: 25,
  total_rows: 1,
  total_pages: 1,
  has_next: false,
  has_previous: false,
  sort_column: null,
  sort_direction: 'asc',
  search: '',
  filter_column: null,
  filter_value: '',
  duration_ms: 1.2,
  note: 'Rows are access-scoped.',
}

const STORE: StudioVectorStore = {
  available: true,
  read_only: true,
  faiss: { available: false, backend: 'faiss', reason: 'No FAISS index.' },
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
    chunk_count: 1,
    token_estimate: 10,
    documents: [],
  },
  session: {
    available: true,
    backend: 'pgvector',
    persistent: true,
    process_local: false,
    scope: 'access_fingerprint',
    documents: [DOCUMENT],
    document_count: 1,
    vector_count: 1,
    note: 'Persisted in PostgreSQL + pgvector.',
  },
  policy_version: 'v1',
}

function render(initialTab?: 'overview' | 'explorer' | 'search' | 'sql' | 'compare' | 'experiments'): string {
  return renderToStaticMarkup(
    createElement(VectorDatabasePlayground, {
      store: STORE,
      document: undefined,
      busy: false,
      error: '',
      onRefresh: () => undefined,
      initialTab,
    }),
  )
}

beforeEach(() => {
  resourceState.queue.length = 0
})

describe('VectorDatabasePlayground', () => {
  it('renders the six tabs and the real schema overview', () => {
    queueData(OVERVIEW, RECORDS, EXPERIMENTS)
    const html = render()
    const visible = visibleText(html)

    for (const label of [
      'Overview',
      'Database Explorer',
      'Similarity Search',
      'SQL Playground',
      'Vector Comparison',
      'Experiments',
    ]) {
      expect(visible).toContain(label)
    }
    expect(visible).toContain('PostgreSQL + pgvector')
    expect(visible).toContain('vpn.pdf')
    expect(html).toContain('Schema, tables, columns, and indexes')
    expect(html).toContain('upload_vectors')
    expect(html).toContain('upload_vectors_embedding_idx')
  })

  it('browses authorized tables with records, columns, indexes and statistics', () => {
    queueData(
      OVERVIEW,
      RECORDS,
      EXPERIMENTS,
      TABLES,
      TABLE_METADATA,
      TABLE_RECORDS,
    )
    const html = render('explorer')

    expect(html).toContain('Schema explorer')
    expect(html).toContain('upload_vectors')
    expect(html).toContain('Records')
    expect(html).toContain('Columns / Schema')
    expect(html).toContain('Indexes')
    expect(html).toContain('Statistics')
    expect(html).toContain('chk_upload_1')
    expect(html).toContain('Reset the VPN profile from Settings.')
    expect(html).toContain('Open in SQL Playground')
    expect(html).toContain('Page 1 / 1')
  })

  it('renders the similarity and SQL playground controls', () => {
    queueData(OVERVIEW, RECORDS, EXPERIMENTS)
    const search = render('search')
    expect(search).toContain('Natural-language query')
    expect(search).toContain('Top-K')
    expect(search).toContain('Cosine')
    expect(search).toContain('Euclidean (L2)')
    expect(search).toContain('Inner product')
    expect(search).toContain('Include isolated experiment records')

    queueData(OVERVIEW, RECORDS, EXPERIMENTS)
    const sqlView = render('sql')
    expect(sqlView).toContain('Read-only SQL')
    expect(sqlView).toContain('Recent chunks')
    expect(sqlView).toContain('Chunks per document')
    expect(sqlView).toContain('Run query')
  })

  it('renders comparison selectors and sandboxed experiment controls', () => {
    queueData(OVERVIEW, RECORDS, EXPERIMENTS)
    const compare = render('compare')
    expect(compare).toContain('Record A')
    expect(compare).toContain('Record B')
    expect(compare).toContain('Cosine similarity')
    expect(compare).toContain('Compare vectors')

    queueData(OVERVIEW, RECORDS, EXPERIMENTS)
    const experiments = render('experiments')
    expect(experiments).toContain('Experiments are isolated')
    expect(experiments).toContain('Test experiment')
    expect(experiments).toContain('Create experiment record')
    expect(experiments).toContain('Reset all experiments')
  })
})
