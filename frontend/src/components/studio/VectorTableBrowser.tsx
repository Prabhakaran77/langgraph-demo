import { useState } from 'react'
import type { FormEvent } from 'react'

import {
  getStudioVectorTable,
  getStudioVectorTableRecord,
  getStudioVectorTableRecords,
  listStudioVectorTables,
} from '../../api/studio'
import type {
  StudioVectorTableColumn,
  StudioVectorTableList,
  StudioVectorTableMetadata,
  StudioVectorTableRecord,
  StudioVectorTableRecords,
  StudioVectorTableSummary,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import { formatMs, formatNumber } from '../../lib/studio'
import { useStudioResource } from './useStudioResource'
import {
  EmptyState,
  InlineError,
  LoadingBlock,
  StudioPill,
} from './StudioUi'

type TableTab = 'records' | 'columns' | 'indexes' | 'statistics'

const TABLE_TABS: Array<{ id: TableTab; label: string }> = [
  { id: 'records', label: 'Records' },
  { id: 'columns', label: 'Columns / Schema' },
  { id: 'indexes', label: 'Indexes' },
  { id: 'statistics', label: 'Statistics' },
]

function clipped(value: unknown, limit = 160): string {
  if (value === null || value === undefined) return 'NULL'
  if (typeof value === 'string') {
    return value.length > limit ? `${value.slice(0, limit)}…` : value
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  if (
    typeof value === 'object' &&
    value !== null &&
    'type' in value &&
    (value as { type?: unknown }).type === 'vector'
  ) {
    const vector = value as {
      dimensions?: number
      preview?: number[]
      norm?: number
    }
    return `vector · ${formatNumber(vector.dimensions ?? 0)} dims · [${(
      vector.preview ?? []
    )
      .map((item) => item.toFixed(4))
      .join(', ')}]${(vector.dimensions ?? 0) > (vector.preview ?? []).length ? ' …' : ''} · norm ${(vector.norm ?? 0).toFixed(4)}`
  }
  try {
    const json = JSON.stringify(value)
    return json.length > limit ? `${json.slice(0, limit)}…` : json
  } catch {
    return String(value)
  }
}

function TableSidebar({
  tables,
  selected,
  onSelect,
}: {
  tables: StudioVectorTableSummary[]
  selected: string
  onSelect: (name: string) => void
}) {
  const [query, setQuery] = useState('')
  const filtered = tables.filter((table) =>
    `${table.schema}.${table.name}`.toLowerCase().includes(query.toLowerCase()),
  )
  const grouped = filtered.reduce<Record<string, StudioVectorTableSummary[]>>(
    (groups, table) => {
      groups[table.schema] = [...(groups[table.schema] ?? []), table]
      return groups
    },
    {},
  )
  return (
    <aside className="table-browser__sidebar" aria-label="Database tables">
      <div className="table-browser__sidebar-head">
        <strong>Schema explorer</strong>
        <span className="studio__muted">{formatNumber(tables.length)} tables</span>
      </div>
      <input
        type="search"
        className="learn-vector-search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Filter table names…"
        aria-label="Filter table names"
      />
      {Object.entries(grouped).map(([schema, items]) => (
        <div className="table-browser__group" key={schema}>
          <p className="table-browser__schema">{schema}</p>
          {items.map((table) => (
            <button
              type="button"
              key={table.name}
              className={classNames(
                'table-browser__table',
                selected === table.name && 'table-browser__table--active',
              )}
              aria-pressed={selected === table.name}
              onClick={() => onSelect(table.name)}
            >
              <span>
                <strong>{table.name}</strong>
                <em>
                  {table.type} · {formatNumber(table.row_count)} row(s)
                  {table.row_count_exact ? '' : ' (estimate)'}
                </em>
              </span>
              <span className="studio__muted">{table.columns} cols</span>
            </button>
          ))}
        </div>
      ))}
      {!filtered.length ? (
        <p className="studio__muted">No table matches that filter.</p>
      ) : null}
    </aside>
  )
}

function ColumnTable({ columns }: { columns: StudioVectorTableColumn[] }) {
  return (
    <div className="vector-table-scroll">
      <table className="vector-data-table">
        <thead>
          <tr>
            <th>Column</th>
            <th>Type</th>
            <th>Nullable</th>
            <th>Default</th>
            <th>Key</th>
          </tr>
        </thead>
        <tbody>
          {columns.map((column) => (
            <tr key={column.column}>
              <td>
                <code>{column.column}</code>
              </td>
              <td>
                {column.data_type}
                {column.udt_name && column.udt_name !== column.data_type
                  ? ` (${column.udt_name})`
                  : ''}
              </td>
              <td>{column.nullable ? 'Yes' : 'No'}</td>
              <td>{clipped(column.default, 120)}</td>
              <td>
                {column.primary_key ? (
                  <StudioPill tone="info">PK</StudioPill>
                ) : column.foreign_key ? (
                  <StudioPill tone="warn">
                    FK → {column.foreign_key.table}.{column.foreign_key.column}
                  </StudioPill>
                ) : (
                  '—'
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TableRecordsView({
  table,
  metadata,
}: {
  table: string
  metadata: StudioVectorTableMetadata
}) {
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(25)
  const [sortColumn, setSortColumn] = useState('')
  const [sortDirection, setSortDirection] = useState('asc')
  const [searchDraft, setSearchDraft] = useState('')
  const [search, setSearch] = useState('')
  const [filterColumn, setFilterColumn] = useState('')
  const [filterDraft, setFilterDraft] = useState('')
  const [filterValue, setFilterValue] = useState('')
  const records = useStudioResource<StudioVectorTableRecords>(() =>
    getStudioVectorTableRecords(table, {
      page,
      page_size: pageSize,
      sort_column: sortColumn || undefined,
      sort_direction: sortDirection,
      search: search || undefined,
      filter_column: filterColumn || undefined,
      filter_value: filterValue || undefined,
    }),
  )
  const [detail, setDetail] = useState<StudioVectorTableRecord | null>(null)
  const [detailBusy, setDetailBusy] = useState(false)
  const [detailError, setDetailError] = useState('')

  function applyQuery(next: {
    page?: number
    pageSize?: number
    sortColumn?: string
    sortDirection?: string
    search?: string
    filterColumn?: string
    filterValue?: string
  }): void {
    if (next.page !== undefined) setPage(next.page)
    if (next.pageSize !== undefined) setPageSize(next.pageSize)
    if (next.sortColumn !== undefined) setSortColumn(next.sortColumn)
    if (next.sortDirection !== undefined) setSortDirection(next.sortDirection)
    if (next.search !== undefined) setSearch(next.search)
    if (next.filterColumn !== undefined) setFilterColumn(next.filterColumn)
    if (next.filterValue !== undefined) setFilterValue(next.filterValue)
    records.reload()
  }

  async function openRow(rowId: unknown): Promise<void> {
    if (rowId === null || rowId === undefined) return
    setDetailBusy(true)
    setDetailError('')
    setDetail(null)
    try {
      setDetail(await getStudioVectorTableRecord(table, String(rowId)))
    } catch (caught) {
      setDetailError(
        caught instanceof Error ? caught.message : 'Record could not be loaded.',
      )
    } finally {
      setDetailBusy(false)
    }
  }

  function handleFilter(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    applyQuery({
      page: 1,
      search: searchDraft.trim(),
      filterColumn,
      filterValue: filterDraft.trim(),
    })
  }

  const data = records.data
  return (
    <div className="table-records">
      <form className="table-records__toolbar" onSubmit={handleFilter}>
        <label className="studio__field studio__field--narrow">
          <span>Search text</span>
          <input
            type="search"
            value={searchDraft}
            onChange={(event) => setSearchDraft(event.target.value)}
            placeholder="Search supported columns…"
          />
        </label>
        <label className="studio__field studio__field--narrow">
          <span>Filter column</span>
          <select
            value={filterColumn}
            onChange={(event) => setFilterColumn(event.target.value)}
          >
            <option value="">No column filter</option>
            {metadata.columns.map((column) => (
              <option value={column.column} key={column.column}>
                {column.column}
              </option>
            ))}
          </select>
        </label>
        <label className="studio__field studio__field--narrow">
          <span>Filter contains</span>
          <input
            type="text"
            value={filterDraft}
            onChange={(event) => setFilterDraft(event.target.value)}
            disabled={!filterColumn}
          />
        </label>
        <label className="studio__field studio__field--narrow">
          <span>Page size</span>
          <select
            value={String(pageSize)}
            onChange={(event) =>
              applyQuery({ page: 1, pageSize: Number(event.target.value) })
            }
          >
            {[10, 25, 50, 100].map((value) => (
              <option value={String(value)} key={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <div className="studio__form-actions">
          <button type="submit" className="studio__button studio__button--small">
            Apply
          </button>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={() => {
              setSearchDraft('')
              setFilterColumn('')
              setFilterDraft('')
              applyQuery({
                page: 1,
                search: '',
                filterColumn: '',
                filterValue: '',
              })
            }}
          >
            Clear
          </button>
        </div>
      </form>

      {records.busy && !data ? <LoadingBlock label="Loading table records…" /> : null}
      {records.error ? (
        <InlineError message={records.error} onRetry={records.reload} />
      ) : null}
      {data ? (
        <>
          <div className="table-records__meta">
            <span>
              {formatNumber(data.total_rows)} row(s) · page {data.page} of{' '}
              {data.total_pages}
            </span>
            <span>{formatMs(data.duration_ms)}</span>
          </div>
          <div className="vector-table-scroll vector-table-scroll--records">
            <table className="vector-data-table">
              <thead>
                <tr>
                  {data.columns.map((column) => {
                    const sorted = data.sort_column === column.column
                    return (
                      <th key={column.column}>
                        <button
                          type="button"
                          className="vector-data-table__sort"
                          onClick={() =>
                            applyQuery({
                              page: 1,
                              sortColumn: column.column,
                              sortDirection:
                                sorted && data.sort_direction === 'asc'
                                  ? 'desc'
                                  : 'asc',
                            })
                          }
                        >
                          {column.column}
                          {sorted ? (data.sort_direction === 'asc' ? ' ↑' : ' ↓') : ''}
                        </button>
                      </th>
                    )
                  })}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((row, index) => (
                  <tr
                    key={String(row._row_id ?? index)}
                    onClick={() => void openRow(row._row_id)}
                    tabIndex={0}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault()
                        void openRow(row._row_id)
                      }
                    }}
                  >
                    {data.columns.map((column) => (
                      <td key={column.column} title={clipped(row[column.column])}>
                        {clipped(row[column.column])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="table-records__pagination">
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              disabled={!data.has_previous || records.busy}
              onClick={() => applyQuery({ page: data.page - 1 })}
            >
              ← Previous
            </button>
            <span className="studio__muted">
              Page {data.page} / {data.total_pages}
            </span>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              disabled={!data.has_next || records.busy}
              onClick={() => applyQuery({ page: data.page + 1 })}
            >
              Next →
            </button>
          </div>
          <p className="studio__muted">{data.note}</p>
        </>
      ) : null}

      {detailBusy ? <LoadingBlock label="Loading complete record…" /> : null}
      {detailError ? <InlineError message={detailError} /> : null}
      {detail ? (
        <article className="learn-record-detail">
          <header className="learn-record-detail__head">
            <div>
              <p className="learn-kicker">Selected row</p>
              <h4>
                {table} · {detail.row_id}
              </h4>
            </div>
            <StudioPill tone="info">
              {formatNumber(detail.vector_dimensions)} vector dims
            </StudioPill>
          </header>
          <dl className="learn-facts">
            {Object.entries(detail.fields).map(([field, value]) => (
              <div key={field}>
                <dt>{field}</dt>
                <dd>{clipped(value, 400)}</dd>
              </div>
            ))}
          </dl>
          {detail.vector_values.length ? (
            <details className="studio__details">
              <summary>Advanced details: complete stored vector</summary>
              <div className="learn-vector-grid">
                {detail.vector_values.map((value, index) => (
                  <span className="learn-vector-cell" key={index}>
                    <em>{index}</em>
                    <code>{value}</code>
                  </span>
                ))}
              </div>
            </details>
          ) : null}
        </article>
      ) : null}
    </div>
  )
}

function TableWorkspace({
  table,
  summary,
  onOpenSql,
}: {
  table: string
  summary: StudioVectorTableSummary
  onOpenSql: (sql: string) => void
}) {
  const [tab, setTab] = useState<TableTab>('records')
  const metadata = useStudioResource(() => getStudioVectorTable(table))
  return (
    <div className="table-browser__main">
      <header className="table-browser__main-head">
        <div>
          <p className="learn-kicker">{summary.schema}</p>
          <h4>{summary.name}</h4>
          <p className="studio__muted">
            {summary.type} · {formatNumber(summary.row_count)} scoped row(s)
            {summary.row_count_exact ? ' (exact)' : ' (estimate)'} ·{' '}
            {summary.columns} column(s)
          </p>
        </div>
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          onClick={() => onOpenSql(`SELECT * FROM ${table} LIMIT 20;`)}
        >
          Open in SQL Playground
        </button>
      </header>
      <div className="vector-tabs vector-tabs--sub" role="tablist" aria-label="Table views">
        {TABLE_TABS.map((item) => (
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
      {metadata.busy && !metadata.data ? (
        <LoadingBlock label="Reading table metadata…" />
      ) : null}
      {metadata.error ? (
        <InlineError
          message={metadata.error}
          onRetry={metadata.reload}
        />
      ) : null}
      {metadata.data ? (
        <>
          {tab === 'records' ? (
            <TableRecordsView table={table} metadata={metadata.data} />
          ) : null}
          {tab === 'columns' ? (
            <ColumnTable columns={metadata.data.columns} />
          ) : null}
          {tab === 'indexes' ? (
            <div className="vector-table-scroll">
              <table className="vector-data-table">
                <thead>
                  <tr>
                    <th>Index</th>
                    <th>Type</th>
                    <th>Columns</th>
                    <th>Definition</th>
                  </tr>
                </thead>
                <tbody>
                  {metadata.data.indexes.map((index) => (
                    <tr key={index.name}>
                      <td>
                        <code>{index.name}</code>
                      </td>
                      <td>{index.type}</td>
                      <td>{index.columns.join(', ') || '—'}</td>
                      <td title={index.definition}>{index.definition}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!metadata.data.indexes.length ? (
                <p className="studio__muted">No indexes reported for this table.</p>
              ) : null}
            </div>
          ) : null}
          {tab === 'statistics' ? (
            <div className="vector-summary-grid">
              <div className="vector-summary-card vector-summary-card--ok">
                <span>Exact scoped rows</span>
                <strong>
                  {formatNumber(metadata.data.statistics.row_count_exact)}
                </strong>
                <small>Counted for your access scope</small>
              </div>
              <div className="vector-summary-card">
                <span>Exact scoped bytes</span>
                <strong>
                  {formatNumber(
                    metadata.data.statistics.scoped_row_bytes_exact,
                  )}
                </strong>
                <small>sum(pg_column_size(row)) for your rows</small>
              </div>
              <div className="vector-summary-card vector-summary-card--warn">
                <span>Whole-table estimate</span>
                <strong>
                  {metadata.data.statistics.table_row_estimate !== null
                    ? formatNumber(metadata.data.statistics.table_row_estimate)
                    : 'Not available'}
                </strong>
                <small>PostgreSQL planner estimate, not exact</small>
              </div>
              <div className="vector-summary-card vector-summary-card--info">
                <span>Vector dimensions</span>
                <strong>
                  {metadata.data.statistics.vector_dimensions.length
                    ? metadata.data.statistics.vector_dimensions
                        .map(
                          (item) =>
                            `${formatNumber(item.dimensions)} (${formatNumber(item.records)})`,
                        )
                        .join(' · ')
                    : 'Not captured'}
                </strong>
                <small>Dimensions (record count) in your scope</small>
              </div>
            </div>
          ) : null}
          {tab === 'statistics' ? (
            <p className="studio__muted">{metadata.data.statistics.note}</p>
          ) : null}
        </>
      ) : null}
    </div>
  )
}

export default function VectorTableBrowser({
  onOpenSql,
}: {
  onOpenSql: (sql: string) => void
}) {
  const tables = useStudioResource<StudioVectorTableList>(() =>
    listStudioVectorTables(),
  )
  const [selected, setSelected] = useState('')
  const items = tables.data?.tables ?? []
  const active = items.find((item) => item.name === selected) ?? items[0]
  return (
    <div className="table-browser">
      {tables.busy && !tables.data ? (
        <LoadingBlock label="Reading the authorized schema…" />
      ) : null}
      {tables.error ? (
        <InlineError message={tables.error} onRetry={tables.reload} />
      ) : null}
      {tables.data ? (
        <div className="table-browser__layout">
          <TableSidebar
            tables={items}
            selected={active?.name ?? ''}
            onSelect={setSelected}
          />
          {active ? (
            <TableWorkspace
              key={active.name}
              table={active.name}
              summary={active}
              onOpenSql={onOpenSql}
            />
          ) : (
            <EmptyState title="No authorized tables available.">
              Configure PostgreSQL + pgvector and store vectors for this caller
              first.
            </EmptyState>
          )}
        </div>
      ) : null}
      {tables.data ? (
        <p className="studio__muted">{tables.data.note}</p>
      ) : null}
    </div>
  )
}
