import { useState } from 'react'
import type { FormEvent } from 'react'

import {
  compareStudioVectors,
  createStudioVectorExperiment,
  deleteStudioVectorExperiment,
  getStudioVectorDatabase,
  getStudioVectorRecords,
  listStudioVectorExperiments,
  resetStudioVectorExperiments,
  runStudioVectorSql,
  searchStudioVectors,
  updateStudioVectorExperiment,
} from '../../api/studio'
import type {
  StudioSessionVector,
  StudioUploadDocument,
  StudioVectorCompareResponse,
  StudioVectorExperiment,
  StudioVectorSearchResponse,
  StudioVectorSqlResponse,
  StudioVectorStore,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import { formatMs, formatNumber } from '../../lib/studio'
import { useStudioResource } from './useStudioResource'
import VectorTableBrowser from './VectorTableBrowser'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  LoadingBlock,
  StudioPill,
} from './StudioUi'

type VectorTab =
  | 'overview'
  | 'explorer'
  | 'search'
  | 'sql'
  | 'compare'
  | 'experiments'

function recordTitle(
  record: StudioSessionVector | StudioVectorExperiment,
): string {
  if ('label' in record && record.label) return record.label
  return record.filename || record.document_id || record.chunk_id
}

const TABS: Array<{ id: VectorTab; label: string }> = [
  { id: 'overview', label: 'Overview' },
  { id: 'explorer', label: 'Database Explorer' },
  { id: 'search', label: 'Similarity Search' },
  { id: 'sql', label: 'SQL Playground' },
  { id: 'compare', label: 'Vector Comparison' },
  { id: 'experiments', label: 'Experiments' },
]

const SQL_EXAMPLES: Array<{ label: string; sql: string }> = [
  {
    label: 'Recent chunks',
    sql: 'SELECT chunk_id, document_name, page, section, embedding_model, embedding_dim\nFROM upload_vectors\nORDER BY created_at DESC\nLIMIT 20',
  },
  {
    label: 'Chunks per document',
    sql: 'SELECT document_id, document_name, count(*) AS chunks, min(embedding_dim) AS dimensions\nFROM upload_vectors\nGROUP BY document_id, document_name\nORDER BY chunks DESC',
  },
  {
    label: 'Find text',
    sql: "SELECT chunk_id, document_name, page, section, content\nFROM upload_vectors\nWHERE content ILIKE '%vpn%'\nLIMIT 10",
  },
  {
    label: 'Experiment records',
    sql: 'SELECT id, label, embedding_model, embedding_dim, created_at\nFROM vector_experiments\nORDER BY created_at DESC',
  },
  {
    label: 'Models and dimensions',
    sql: 'SELECT embedding_model, embedding_dim, count(*) AS records\nFROM upload_vectors\nGROUP BY embedding_model, embedding_dim\nORDER BY records DESC',
  },
]

function CopyButton({ value, label = 'Copy' }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  function copy(): void {
    if (!value || typeof navigator === 'undefined' || !navigator.clipboard) {
      return
    }
    navigator.clipboard
      .writeText(value)
      .then(() => {
        setCopied(true)
        window.setTimeout(() => setCopied(false), 1500)
      })
      .catch(() => undefined)
  }
  return (
    <button
      type="button"
      className="studio__button studio__button--ghost studio__button--small"
      onClick={copy}
      disabled={!value}
    >
      {copied ? 'Copied' : label}
    </button>
  )
}

function VectorGrid({ values, label }: { values: number[]; label: string }) {
  const [query, setQuery] = useState('')
  const needle = query.trim().toLowerCase()
  const rows = values
    .map((value, index) => ({ index, value }))
    .filter(
      ({ index, value }) =>
        !needle ||
        String(index).includes(needle) ||
        String(value).toLowerCase().includes(needle),
    )
  return (
    <div className="vector-inspector">
      <input
        type="search"
        className="learn-vector-search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search by dimension index or value…"
        aria-label="Search vector dimensions"
      />
      <p className="studio__muted">
        Showing {rows.length} of {values.length} dimensions.
      </p>
      <div className="learn-vector-grid" aria-label={label}>
        {rows.map(({ index, value }) => (
          <span className="learn-vector-cell" key={index}>
            <em>{index}</em>
            <code>{value}</code>
          </span>
        ))}
      </div>
    </div>
  )
}

function RecordDetail({
  record,
  experiment = false,
}: {
  record: StudioVectorExperiment
  experiment?: boolean
}) {
  return (
    <article className="learn-record-detail">
      <header className="learn-record-detail__head">
        <div>
          <p className="learn-kicker">
            {experiment ? 'Isolated experiment record' : 'Persistent upload record'}
          </p>
          <h4>{experiment ? record.label : record.filename || 'Uploaded document'}</h4>
          <p className="studio__muted">
            {record.section || 'Whole document'}
            {record.page !== null && record.page !== undefined
              ? ` · page ${record.page}`
              : ''}
          </p>
        </div>
        <StudioPill tone={experiment ? 'warn' : 'ok'}>
          {experiment ? 'Experiment only' : 'pgvector upload'}
        </StudioPill>
      </header>
      <div className="studio__row-between">
        <strong>Original chunk text</strong>
        <CopyButton value={record.content || ''} label="Copy text" />
      </div>
      <pre className="studio__chunk-text">{record.content || 'Not captured'}</pre>
      <dl className="learn-facts">
        <div>
          <dt>Document ID</dt>
          <dd>
            <code>{record.document_id}</code>
          </dd>
        </div>
        <div>
          <dt>Chunk ID</dt>
          <dd>
            <code>{record.chunk_id}</code>
          </dd>
        </div>
        <div>
          <dt>Dimensions</dt>
          <dd>{formatNumber(record.dimensions)}</dd>
        </div>
        <div>
          <dt>Embedding model</dt>
          <dd>{record.model || 'Not reported'}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>{record.created_at || 'Not captured'}</dd>
        </div>
      </dl>
      <div className="studio__row-between">
        <strong>Embedding preview</strong>
        <CopyButton
          value={JSON.stringify(record.vector_values ?? [])}
          label="Copy full vector"
        />
      </div>
      <div className="execution-vector-bars">
        {(record.vector_preview ?? []).map((value, index) => (
          <div className="embed-vector-bar" key={index}>
            <span className="embed-vector-bar__index">{index}</span>
            <div className="embed-vector-bar__track">
              <span
                className={classNames(
                  'embed-vector-bar__fill',
                  value < 0 && 'embed-vector-bar__fill--negative',
                )}
                style={{ width: `${Math.min(100, Math.abs(value) * 100)}%` }}
              />
            </div>
            <code>{value.toFixed(6)}</code>
          </div>
        ))}
      </div>
      <details className="studio__details">
        <summary>Advanced details: full vector and metadata</summary>
        <VectorGrid
          values={record.vector_values ?? []}
          label="Full stored vector values"
        />
        <KeyValueList
          data={{
            chunk_id: record.chunk_id,
            document_id: record.document_id,
            model_id: record.model_id || '',
            provider: record.provider || '',
            provider_label: record.provider_label || '',
            dimensions: record.dimensions,
            vector_norm: record.vector_norm ?? null,
            normalized: record.normalized ?? null,
            updated_at: record.updated_at || '',
            provenance: record.provenance ?? record.metadata ?? {},
          }}
        />
      </details>
    </article>
  )
}

export default function VectorDatabasePlayground({
  store,
  document,
  busy,
  error,
  onRefresh,
  initialTab,
}: {
  store: StudioVectorStore | null
  document?: StudioUploadDocument
  busy: boolean
  error: string
  onRefresh: () => void
  initialTab?: VectorTab
}) {
  const [tab, setTab] = useState<VectorTab>(initialTab ?? 'overview')
  const database = useStudioResource(() => getStudioVectorDatabase())
  const records = useStudioResource(() => getStudioVectorRecords())
  const experiments = useStudioResource(() => listStudioVectorExperiments())

  const uploadRecords = records.data?.records ?? []
  const experimentRecords = experiments.data?.experiments ?? []
  const allRecords = [...uploadRecords, ...experimentRecords]

  const [searchQuery, setSearchQuery] = useState('How do I reset the VPN client?')
  const [searchTopK, setSearchTopK] = useState('5')
  const [searchMetric, setSearchMetric] = useState('cosine')
  const [searchDocument, setSearchDocument] = useState(
    document?.document_id ?? '',
  )
  const [includeExperiments, setIncludeExperiments] = useState(false)
  const [searchBusy, setSearchBusy] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [searchResult, setSearchResult] =
    useState<StudioVectorSearchResponse | null>(null)

  const [sqlText, setSqlText] = useState(SQL_EXAMPLES[0].sql)
  const [sqlBusy, setSqlBusy] = useState(false)
  const [sqlError, setSqlError] = useState('')
  const [sqlResult, setSqlResult] = useState<StudioVectorSqlResponse | null>(null)

  const [compareLeft, setCompareLeft] = useState('')
  const [compareRight, setCompareRight] = useState('')
  const [compareMetric, setCompareMetric] = useState('cosine')
  const [compareBusy, setCompareBusy] = useState(false)
  const [compareError, setCompareError] = useState('')
  const [compareResult, setCompareResult] =
    useState<StudioVectorCompareResponse | null>(null)

  const [experimentLabel, setExperimentLabel] = useState('')
  const [experimentContent, setExperimentContent] = useState('')
  const [experimentBusy, setExperimentBusy] = useState(false)
  const [experimentError, setExperimentError] = useState('')
  const [editingId, setEditingId] = useState('')
  const [editingLabel, setEditingLabel] = useState('')
  const [editingContent, setEditingContent] = useState('')

  const documentOptions = database.data?.documents ?? []
  const schema = database.data?.schema

  function refreshAll(): void {
    database.reload()
    records.reload()
    experiments.reload()
    onRefresh()
  }

  async function handleSearch(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setSearchBusy(true)
    setSearchError('')
    setSearchResult(null)
    try {
      const result = await searchStudioVectors({
        query: searchQuery.trim(),
        top_k: Math.max(1, Math.min(20, Number(searchTopK) || 5)),
        metric: searchMetric,
        document_id: searchDocument || undefined,
        include_experiments: includeExperiments,
      })
      setSearchResult(result)
    } catch (caught) {
      setSearchError(
        caught instanceof Error ? caught.message : 'Similarity search failed.',
      )
    } finally {
      setSearchBusy(false)
    }
  }

  async function handleSql(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setSqlBusy(true)
    setSqlError('')
    setSqlResult(null)
    try {
      setSqlResult(await runStudioVectorSql(sqlText))
    } catch (caught) {
      setSqlError(
        caught instanceof Error ? caught.message : 'SQL execution failed.',
      )
    } finally {
      setSqlBusy(false)
    }
  }

  async function handleCompare(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (!compareLeft || !compareRight) {
      setCompareError('Select two records to compare.')
      return
    }
    setCompareBusy(true)
    setCompareError('')
    setCompareResult(null)
    try {
      setCompareResult(
        await compareStudioVectors({
          left_id: compareLeft,
          right_id: compareRight,
          metric: compareMetric,
        }),
      )
    } catch (caught) {
      setCompareError(
        caught instanceof Error ? caught.message : 'Vector comparison failed.',
      )
    } finally {
      setCompareBusy(false)
    }
  }

  async function handleCreateExperiment(
    event: FormEvent<HTMLFormElement>,
  ): Promise<void> {
    event.preventDefault()
    setExperimentBusy(true)
    setExperimentError('')
    try {
      await createStudioVectorExperiment({
        label: experimentLabel.trim(),
        content: experimentContent.trim(),
      })
      setExperimentLabel('')
      setExperimentContent('')
      experiments.reload()
      records.reload()
      database.reload()
    } catch (caught) {
      setExperimentError(
        caught instanceof Error
          ? caught.message
          : 'Experiment could not be created.',
      )
    } finally {
      setExperimentBusy(false)
    }
  }

  async function handleSaveExperiment(id: string): Promise<void> {
    setExperimentBusy(true)
    setExperimentError('')
    try {
      await updateStudioVectorExperiment(id, {
        label: editingLabel,
        content: editingContent,
      })
      setEditingId('')
      experiments.reload()
      records.reload()
      database.reload()
    } catch (caught) {
      setExperimentError(
        caught instanceof Error
          ? caught.message
          : 'Experiment could not be updated.',
      )
    } finally {
      setExperimentBusy(false)
    }
  }

  async function handleDeleteExperiment(id: string): Promise<void> {
    setExperimentBusy(true)
    setExperimentError('')
    try {
      await deleteStudioVectorExperiment(id)
      experiments.reload()
      records.reload()
      database.reload()
    } catch (caught) {
      setExperimentError(
        caught instanceof Error
          ? caught.message
          : 'Experiment could not be deleted.',
      )
    } finally {
      setExperimentBusy(false)
    }
  }

  async function handleResetExperiments(): Promise<void> {
    if (
      typeof window !== 'undefined' &&
      !window.confirm('Delete every isolated experiment record for this caller?')
    ) {
      return
    }
    setExperimentBusy(true)
    setExperimentError('')
    try {
      await resetStudioVectorExperiments()
      experiments.reload()
      records.reload()
      database.reload()
    } catch (caught) {
      setExperimentError(
        caught instanceof Error
          ? caught.message
          : 'Experiments could not be reset.',
      )
    } finally {
      setExperimentBusy(false)
    }
  }

  return (
    <section className="learn-panel vector-playground" aria-label="Vector database playground">
      <header className="learn-panel__head">
        <span className="learn-step-badge">DB</span>
        <div>
          <h3>Vector Database Playground</h3>
          <p>
            Inspect, query, compare, and experiment with the vectors stored for
            your own uploaded documents in PostgreSQL + pgvector.
          </p>
        </div>
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          onClick={refreshAll}
          disabled={database.busy || records.busy || busy}
        >
          Refresh database data
        </button>
      </header>

      <div className="vector-tabs" role="tablist" aria-label="Vector database views">
        {TABS.map((item) => (
          <button
            type="button"
            role="tab"
            key={item.id}
            aria-selected={tab === item.id}
            className={classNames(
              'vector-tab',
              tab === item.id && 'vector-tab--active',
            )}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === 'overview' ? (
        <div className="learn-stack">
          {database.busy && !database.data ? (
            <LoadingBlock label="Reading pgvector schema…" />
          ) : null}
          {database.error ? (
            <InlineError message={database.error} onRetry={database.reload} />
          ) : null}
          {database.data ? (
            <>
              <div className="vector-summary-grid">
                <div className="vector-summary-card vector-summary-card--ok">
                  <span>Storage backend</span>
                  <strong>PostgreSQL + pgvector</strong>
                  <small>Persistent database storage</small>
                </div>
                <div className="vector-summary-card">
                  <span>Vector dimension</span>
                  <strong>{formatNumber(schema?.configured_vector_dimension ?? 0)}</strong>
                  <small>Fixed by the pgvector column type</small>
                </div>
                <div className="vector-summary-card">
                  <span>Upload documents</span>
                  <strong>{formatNumber(database.data.document_count)}</strong>
                  <small>Scoped to your access</small>
                </div>
                <div className="vector-summary-card">
                  <span>Stored vectors</span>
                  <strong>{formatNumber(database.data.vector_count)}</strong>
                  <small>{formatNumber(database.data.chunk_count)} chunks</small>
                </div>
                <div className="vector-summary-card">
                  <span>Isolated experiments</span>
                  <strong>{formatNumber(database.data.experiment_count)}</strong>
                  <small>Separate from uploads</small>
                </div>
                <div className="vector-summary-card">
                  <span>pgvector version</span>
                  <strong>{schema?.pgvector_version || 'Not captured'}</strong>
                  <small>{schema?.database || ''}</small>
                </div>
              </div>
              <div className="learn-note learn-note--info">
                <strong>Your records only</strong>
                <p>{database.data.note}</p>
              </div>
              {documentOptions.length ? (
                <div className="learn-record-list" role="list">
                  {documentOptions.map((item) => (
                    <article className="learn-upload-card" key={item.upload_id || item.document_id}>
                      <div className="learn-upload-card__top">
                        <div>
                          <strong>{item.filename || item.title}</strong>
                          <span className="studio__muted">
                            {formatNumber(item.chunk_count)} chunk(s) ·{' '}
                            {formatNumber(item.vector_count)} vector(s) ·{' '}
                            {String(item.workflow_embedding?.model_id || item.workflow_embedding?.model || 'model not reported')}
                          </span>
                        </div>
                        <StudioPill tone="ok">persistent</StudioPill>
                      </div>
                    </article>
                  ))}
                </div>
              ) : (
                <EmptyState title="No uploaded vectors yet.">
                  Upload a document, chunk it, and generate embeddings to see
                  records here.
                </EmptyState>
              )}
              {schema ? (
                <details className="studio__details">
                  <summary>Schema, tables, columns, and indexes</summary>
                  <dl className="learn-facts">
                    <div>
                      <dt>Database</dt>
                      <dd>{schema.database}</dd>
                    </div>
                    <div>
                      <dt>Schema</dt>
                      <dd>{schema.schema}</dd>
                    </div>
                    <div>
                      <dt>Server</dt>
                      <dd>{schema.server_version}</dd>
                    </div>
                    <div>
                      <dt>Configured dimension</dt>
                      <dd>{formatNumber(schema.configured_vector_dimension)}</dd>
                    </div>
                  </dl>
                  {schema.tables.map((table) => (
                    <details className="studio__details" key={table.name}>
                      <summary>
                        {table.name} ({table.columns.length} columns)
                      </summary>
                      <KeyValueList
                        data={Object.fromEntries(
                          table.columns.map((column) => [
                            column.column,
                            `${column.data_type}${column.udt_name ? ` (${column.udt_name})` : ''}${column.nullable ? ' · nullable' : ''}`,
                          ]),
                        )}
                      />
                    </details>
                  ))}
                  <details className="studio__details">
                    <summary>Indexes ({schema.indexes.length})</summary>
                    <ul className="execution__list">
                      {schema.indexes.map((index) => (
                        <li key={index.name}>
                          <strong>{index.name}</strong>
                          <pre className="execution__code">{index.definition}</pre>
                        </li>
                      ))}
                    </ul>
                  </details>
                  <details className="studio__details">
                    <summary>Database configuration</summary>
                    <KeyValueList data={schema.configuration} />
                  </details>
                </details>
              ) : null}
            </>
          ) : null}
        </div>
      ) : null}

      {tab === 'explorer' ? (
        <VectorTableBrowser
          onOpenSql={(sqlText) => {
            setSqlText(sqlText)
            setTab('sql')
          }}
        />
      ) : null}

      {tab === 'search' ? (
        <div className="learn-stack">
          <form className="studio__form" onSubmit={(event) => void handleSearch(event)}>
            <label className="studio__field">
              <span>Natural-language query</span>
              <input
                type="text"
                value={searchQuery}
                maxLength={2000}
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="Ask about the content of your uploaded documents"
              />
            </label>
            <div className="studio__form-row">
              <label className="studio__field">
                <span>Document scope</span>
                <select
                  value={searchDocument}
                  onChange={(event) => setSearchDocument(event.target.value)}
                >
                  <option value="">All my documents</option>
                  {documentOptions.map((item) => (
                    <option value={item.document_id} key={item.upload_id || item.document_id}>
                      {item.filename || item.document_id}
                    </option>
                  ))}
                </select>
              </label>
              <label className="studio__field studio__field--narrow">
                <span>Top-K</span>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={searchTopK}
                  onChange={(event) => setSearchTopK(event.target.value)}
                />
              </label>
              <label className="studio__field studio__field--narrow">
                <span>Similarity metric</span>
                <select
                  value={searchMetric}
                  onChange={(event) => setSearchMetric(event.target.value)}
                >
                  <option value="cosine">Cosine</option>
                  <option value="l2">Euclidean (L2)</option>
                  <option value="inner_product">Inner product</option>
                </select>
              </label>
            </div>
            <label className="studio__check">
              <input
                type="checkbox"
                checked={includeExperiments}
                onChange={(event) => setIncludeExperiments(event.target.checked)}
              />
              <span>Include isolated experiment records</span>
            </label>
            <div className="studio__form-actions">
              <button
                type="submit"
                className="studio__button"
                disabled={searchBusy || !searchQuery.trim()}
              >
                {searchBusy ? 'Embedding query and searching…' : 'Search my vectors'}
              </button>
            </div>
          </form>
          {searchError ? <InlineError message={searchError} /> : null}
          {searchResult ? (
            <>
              <div className="learn-chip-row">
                <StudioPill tone="ok">{searchResult.model_id}</StudioPill>
                <StudioPill tone="info">{formatNumber(searchResult.dimensions)} dims</StudioPill>
                <StudioPill tone="muted">{searchResult.metric}</StudioPill>
                <StudioPill tone="muted">
                  {formatNumber(searchResult.result_count)} result(s)
                </StudioPill>
              </div>
              <div className="learn-note learn-note--info">
                <strong>How ranking works</strong>
                <p>{searchResult.explanation}</p>
                <p className="studio__muted">{searchResult.note}</p>
              </div>
              {searchResult.results.length ? (
                searchResult.results.map((item) => (
                  <article className="learn-hit" key={`${item.backend}-${item.chunk_id}`}>
                    <header className="learn-hit__top">
                      <span className="learn-hit__rank">#{item.rank}</span>
                      <span className="learn-hit__title">
                        {item.document_name || 'Uploaded document'}
                      </span>
                      <StudioPill tone={item.source === 'experiment' ? 'warn' : 'ok'}>
                        {item.source}
                      </StudioPill>
                    </header>
                    <p className="learn-hit__meta">
                      {item.section || 'Whole document'}
                      {item.page !== null && item.page !== undefined
                        ? ` · page ${item.page}`
                        : ''}
                      {` · ${item.chunk_id}`}
                    </p>
                    <p className="learn-hit__preview">{item.content}</p>
                    <div className="learn-chip-row">
                      <span className="learn-chip">
                        score {item.score !== null ? item.score.toFixed(6) : 'Not captured'}
                      </span>
                      <span className="learn-chip">
                        distance {item.distance !== null ? item.distance.toFixed(6) : 'Not captured'}
                      </span>
                      <span className="learn-chip">{item.backend}</span>
                    </div>
                  </article>
                ))
              ) : (
                <EmptyState title="No matching vectors.">
                  Try a different query or include more records.
                </EmptyState>
              )}
            </>
          ) : null}
        </div>
      ) : null}

      {tab === 'sql' ? (
        <div className="learn-stack">
          <div className="learn-chip-row">
            {SQL_EXAMPLES.map((example) => (
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                key={example.label}
                onClick={() => setSqlText(example.sql)}
              >
                {example.label}
              </button>
            ))}
          </div>
          <form className="studio__form" onSubmit={(event) => void handleSql(event)}>
            <label className="studio__field">
              <span>Read-only SQL</span>
              <textarea
                rows={8}
                className="vector-sql-editor"
                value={sqlText}
                maxLength={8000}
                onChange={(event) => setSqlText(event.target.value)}
              />
            </label>
            <div className="studio__form-actions">
              <button type="submit" className="studio__button" disabled={sqlBusy}>
                {sqlBusy ? 'Executing…' : 'Run query'}
              </button>
            </div>
          </form>
          <div className="learn-note learn-note--warn">
            <strong>Read-only and scoped</strong>
            <p>
              Only one SELECT is allowed against temporary tables containing
              your own records. Destructive keywords, schema-qualified names and
              system catalogs are rejected before execution.
            </p>
          </div>
          {sqlError ? <InlineError message={sqlError} /> : null}
          {sqlResult ? (
            <>
              <div className="learn-chip-row">
                <StudioPill tone="ok">read-only</StudioPill>
                <StudioPill tone="info">{formatMs(sqlResult.duration_ms)}</StudioPill>
                <StudioPill tone="muted">
                  {formatNumber(sqlResult.row_count)} row(s)
                </StudioPill>
                {sqlResult.truncated ? (
                  <StudioPill tone="warn">truncated at {sqlResult.max_rows}</StudioPill>
                ) : null}
              </div>
              <div className="vector-sql-results">
                <table>
                  <thead>
                    <tr>
                      {sqlResult.columns.map((column) => (
                        <th key={column}>{column}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {sqlResult.rows.map((row, index) => (
                      <tr key={index}>
                        {sqlResult.columns.map((column) => {
                          const value = row[column]
                          const display =
                            typeof value === 'string'
                              ? value
                              : JSON.stringify(value)
                          return (
                            <td key={column} title={display}>
                              {display === undefined
                                ? 'NULL'
                                : display.length > 240
                                  ? `${display.slice(0, 240)}…`
                                  : display}
                            </td>
                          )
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="studio__muted">{sqlResult.note}</p>
            </>
          ) : null}
        </div>
      ) : null}

      {tab === 'compare' ? (
        <div className="learn-stack">
          <form className="studio__form" onSubmit={(event) => void handleCompare(event)}>
            <div className="studio__form-row">
              <label className="studio__field">
                <span>Record A</span>
                <select
                  value={compareLeft}
                  onChange={(event) => setCompareLeft(event.target.value)}
                >
                  <option value="">Select a record…</option>
                  {allRecords.map((record) => (
                    <option value={record.chunk_id} key={`left-${record.chunk_id}`}>
                      {recordTitle(record)} · {record.chunk_id}
                    </option>
                  ))}
                </select>
              </label>
              <label className="studio__field">
                <span>Record B</span>
                <select
                  value={compareRight}
                  onChange={(event) => setCompareRight(event.target.value)}
                >
                  <option value="">Select a record…</option>
                  {allRecords.map((record) => (
                    <option value={record.chunk_id} key={`right-${record.chunk_id}`}>
                      {recordTitle(record)} · {record.chunk_id}
                    </option>
                  ))}
                </select>
              </label>
              <label className="studio__field studio__field--narrow">
                <span>Primary metric</span>
                <select
                  value={compareMetric}
                  onChange={(event) => setCompareMetric(event.target.value)}
                >
                  <option value="cosine">Cosine similarity</option>
                  <option value="l2">Euclidean distance</option>
                  <option value="inner_product">Inner product</option>
                </select>
              </label>
            </div>
            <div className="studio__form-actions">
              <button type="submit" className="studio__button" disabled={compareBusy}>
                {compareBusy ? 'Comparing vectors…' : 'Compare vectors'}
              </button>
            </div>
          </form>
          {compareError ? <InlineError message={compareError} /> : null}
          {compareResult ? (
            <>
              <div className="execution-attempts__grid">
                <RecordDetail record={compareResult.left as StudioVectorExperiment} experiment={compareResult.left.source === 'experiment'} />
                <RecordDetail record={compareResult.right as StudioVectorExperiment} experiment={compareResult.right.source === 'experiment'} />
              </div>
              <div className="vector-summary-grid">
                <div className="vector-summary-card vector-summary-card--ok">
                  <span>Cosine similarity</span>
                  <strong>{compareResult.metrics.cosine_similarity ?? 'Not captured'}</strong>
                  <small>1 = same direction</small>
                </div>
                <div className="vector-summary-card">
                  <span>Euclidean distance</span>
                  <strong>{compareResult.metrics.l2_distance ?? 'Not captured'}</strong>
                  <small>0 = identical vectors</small>
                </div>
                <div className="vector-summary-card">
                  <span>Inner product</span>
                  <strong>{compareResult.metrics.inner_product ?? 'Not captured'}</strong>
                  <small>Depends on length and direction</small>
                </div>
                <div className="vector-summary-card">
                  <span>Manhattan distance</span>
                  <strong>{compareResult.metrics.manhattan_distance ?? 'Not captured'}</strong>
                  <small>Sum of absolute differences</small>
                </div>
                <div className="vector-summary-card">
                  <span>Mean absolute delta</span>
                  <strong>{compareResult.metrics.mean_abs_delta ?? 'Not captured'}</strong>
                  <small>Average per-dimension change</small>
                </div>
                <div className="vector-summary-card vector-summary-card--warn">
                  <span>Largest delta</span>
                  <strong>{compareResult.metrics.max_abs_delta ?? 'Not captured'}</strong>
                  <small>One coordinate changed this much</small>
                </div>
              </div>
              <div className="learn-note learn-note--info">
                <strong>What these numbers mean</strong>
                <p>{compareResult.explanation}</p>
                <p className="studio__muted">{compareResult.note}</p>
              </div>
              <div className="learn-stack">
                <strong>Largest numerical differences</strong>
                {compareResult.top_differences.map((item) => (
                  <div className="vector-diff-row" key={item.index}>
                    <span>#{item.index}</span>
                    <code>{item.left.toFixed(6)}</code>
                    <span className="vector-diff-track">
                      <span
                        className={classNames(
                          'vector-diff-fill',
                          item.delta < 0 && 'vector-diff-fill--negative',
                        )}
                        style={{
                          width: `${Math.min(100, item.abs_delta * 100)}%`,
                        }}
                      />
                    </span>
                    <code>{item.right.toFixed(6)}</code>
                    <em>{item.delta >= 0 ? '+' : ''}{item.delta.toFixed(6)}</em>
                  </div>
                ))}
              </div>
            </>
          ) : null}
        </div>
      ) : null}

      {tab === 'experiments' ? (
        <div className="learn-stack">
          <div className="learn-note learn-note--warn">
            <strong>Experiments are isolated</strong>
            <p>
              These records live in `vector_experiments`. They never modify or
              delete uploaded-document records, but you can include them in a
              similarity search to see how they change the ranking.
            </p>
          </div>
          <form className="studio__form" onSubmit={(event) => void handleCreateExperiment(event)}>
            <div className="studio__form-row">
              <label className="studio__field">
                <span>Label</span>
                <input
                  type="text"
                  value={experimentLabel}
                  maxLength={160}
                  onChange={(event) => setExperimentLabel(event.target.value)}
                  placeholder="Experiment label"
                />
              </label>
            </div>
            <label className="studio__field">
              <span>Text to embed and store</span>
              <textarea
                rows={3}
                value={experimentContent}
                maxLength={8000}
                onChange={(event) => setExperimentContent(event.target.value)}
                placeholder="A passage to experiment with…"
              />
            </label>
            <div className="studio__form-actions">
              <button
                type="submit"
                className="studio__button"
                disabled={experimentBusy || !experimentContent.trim()}
              >
                {experimentBusy ? 'Saving experiment…' : 'Create experiment record'}
              </button>
              <button
                type="button"
                className="studio__button studio__button--ghost"
                onClick={() => void handleResetExperiments()}
                disabled={experimentBusy || !experimentRecords.length}
              >
                Reset all experiments
              </button>
            </div>
          </form>
          {experimentError ? <InlineError message={experimentError} /> : null}
          {experiments.busy && !experiments.data ? (
            <LoadingBlock label="Loading experiment records…" />
          ) : null}
          {experiments.error ? (
            <InlineError message={experiments.error} onRetry={experiments.reload} />
          ) : null}
          {experimentRecords.length ? (
            experimentRecords.map((record) => (
              <article className="learn-experiment" key={record.id}>
                <div className="learn-experiment__row">
                  <div>
                    <strong>{record.label}</strong>
                    <span className="studio__muted">
                      {record.model_id} · {formatNumber(record.dimensions)} dims ·{' '}
                      {record.created_at || 'time not captured'}
                    </span>
                  </div>
                  <div className="studio__experiment-side">
                    <StudioPill tone="warn">experiment</StudioPill>
                    <button
                      type="button"
                      className="studio__button studio__button--ghost studio__button--small"
                      onClick={() => {
                        setEditingId(record.id)
                        setEditingLabel(record.label)
                        setEditingContent(record.content || '')
                      }}
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      className="studio__button studio__button--ghost studio__button--small"
                      onClick={() => void handleDeleteExperiment(record.id)}
                      disabled={experimentBusy}
                    >
                      Delete
                    </button>
                  </div>
                </div>
                {editingId === record.id ? (
                  <div className="learn-stack">
                    <label className="studio__field">
                      <span>Label</span>
                      <input
                        type="text"
                        value={editingLabel}
                        onChange={(event) => setEditingLabel(event.target.value)}
                      />
                    </label>
                    <label className="studio__field">
                      <span>Content</span>
                      <textarea
                        rows={3}
                        value={editingContent}
                        onChange={(event) => setEditingContent(event.target.value)}
                      />
                    </label>
                    <div className="studio__form-actions">
                      <button
                        type="button"
                        className="studio__button studio__button--small"
                        onClick={() => void handleSaveExperiment(record.id)}
                        disabled={experimentBusy}
                      >
                        Save changes
                      </button>
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => setEditingId('')}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <p className="studio__muted">{record.content}</p>
                )}
                <details className="studio__details">
                  <summary>Advanced: stored experiment vector</summary>
                  <VectorGrid
                    values={record.vector_values ?? []}
                    label="Experiment vector values"
                  />
                </details>
              </article>
            ))
          ) : (
            <EmptyState title="No experiment records yet.">
              Create one above, then include it in Similarity Search.
            </EmptyState>
          )}
        </div>
      ) : null}

      {error ? <InlineError message={error} onRetry={onRefresh} /> : null}
      {store?.session?.note ? (
        <p className="studio__muted">{store.session.note}</p>
      ) : null}
    </section>
  )
}
