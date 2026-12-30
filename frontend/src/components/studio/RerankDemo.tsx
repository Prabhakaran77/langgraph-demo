import { useRef, useState } from 'react'
import type { FormEvent } from 'react'

import { queryStudioRetrieval } from '../../api/studio'
import type {
  StudioRerankRecord,
  StudioRetrievalResponse,
  StudioUploadDocument,
} from '../../api/studio'
import { truncate } from '../../lib/format'
import { EmptyState, InlineError } from './StudioUi'

export type RerankStrategy = 'lexical' | 'cross_encoder' | 'llm'

export interface RerankComparisonInput {
  available: boolean
  reason?: string
  rerank?: {
    strategy?: string
    fallback_used?: boolean
    fallback_reason?: string
    proxy?: boolean
    initial_order_simulated?: boolean
    original_retrieval_order?: StudioRerankRecord[]
    before?: StudioRerankRecord[]
    after?: StudioRerankRecord[]
  } | null
}

const RERANK_STRATEGIES: Array<{
  value: RerankStrategy
  label: string
}> = [
  { value: 'lexical', label: 'Lexical' },
  { value: 'cross_encoder', label: 'Cross-Encoder' },
  { value: 'llm', label: 'LLM' },
]

const DEFAULT_TOP_K = 5

type MovementTone = 'up' | 'down' | 'same' | 'new' | 'removed'

interface RankedRecord {
  key: string
  record: StudioRerankRecord
  rank: number | null
}

interface ComparisonItem extends RankedRecord {
  movement: {
    tone: MovementTone
    label: string
  } | null
}

function finiteRank(record: StudioRerankRecord | undefined): number | null {
  const rank = record?.rank
  return typeof rank === 'number' && Number.isFinite(rank) && rank > 0
    ? rank
    : null
}

function recordKey(record: StudioRerankRecord, index: number): string {
  const chunkId = typeof record.chunk_id === 'string' ? record.chunk_id.trim() : ''
  if (chunkId) return `chunk:${chunkId}`
  const documentId =
    typeof record.document_id === 'string' ? record.document_id.trim() : ''
  const section =
    typeof record.section === 'string' ? record.section.trim() : ''
  const title = typeof record.title === 'string' ? record.title.trim() : ''
  if (
    documentId ||
    section ||
    title ||
    (record.page !== null && record.page !== undefined)
  ) {
    return `location:${documentId}|${record.page ?? ''}|${section}|${title}`
  }
  return `unreported:${index}`
}

function indexRecords(records: StudioRerankRecord[]): RankedRecord[] {
  return records.map((record, index) => ({
    key: recordKey(record, index),
    record,
    rank: finiteRank(record) ?? index + 1,
  }))
}

function movementForAfter(
  initialRank: number | null | undefined,
  finalRank: number | null,
): { tone: MovementTone; label: string } {
  if (initialRank === null || initialRank === undefined) {
    return { tone: 'new', label: 'New' }
  }
  if (finalRank === null) return { tone: 'same', label: 'No change' }
  const delta = initialRank - finalRank
  if (delta > 0) return { tone: 'up', label: `↑ ${delta}` }
  if (delta < 0) return { tone: 'down', label: `↓ ${Math.abs(delta)}` }
  return { tone: 'same', label: 'No change' }
}

function buildComparison(
  before: StudioRerankRecord[],
  after: StudioRerankRecord[],
): { beforeRows: ComparisonItem[]; afterRows: ComparisonItem[] } {
  const initialRows = indexRecords(before)
  const finalRows = indexRecords(after)
  const initialByKey = new Map(initialRows.map((row) => [row.key, row]))
  const finalByKey = new Map(finalRows.map((row) => [row.key, row]))

  const beforeRows = initialRows.map((row) => {
    const final = finalByKey.get(row.key)
    if (!final) {
      return {
        ...row,
        movement: { tone: 'removed' as const, label: 'Not in final list' },
      }
    }
    const delta = row.rank === null ? 0 : row.rank - (final.rank ?? row.rank)
    if (delta > 0) {
      return {
        ...row,
        movement: { tone: 'up' as const, label: `→ #${final.rank}` },
      }
    }
    if (delta < 0) {
      return {
        ...row,
        movement: { tone: 'down' as const, label: `→ #${final.rank}` },
      }
    }
    return { ...row, movement: null }
  })

  const afterRows = finalRows.map((row) => {
    const initial = initialByKey.get(row.key)
    return {
      ...row,
      movement: movementForAfter(initial?.rank, row.rank),
    }
  })

  return { beforeRows, afterRows }
}

function fallbackMessage(
  rerank: RerankComparisonInput['rerank'],
): string {
  if (!rerank || (!rerank.fallback_used && !rerank.proxy)) return ''
  const strategy = String(rerank.strategy || '').toLowerCase()
  const reason = String(rerank.fallback_reason || '').toLowerCase()
  const failed =
    reason.includes('failed') ||
    reason.includes('error') ||
    reason.includes('malformed') ||
    reason.includes('empty')
  if (strategy === 'cross_encoder') {
    return failed
      ? 'Cross-Encoder scoring failed, so the Lexical fallback was used.'
      : 'Cross-Encoder is not available here, so the Lexical fallback was used.'
  }
  if (strategy === 'llm') {
    return failed
      ? 'LLM reranking failed, so the Lexical fallback was used.'
      : 'LLM reranking is not available, so the Lexical fallback was used.'
  }
  return 'The Lexical fallback was used.'
}

function RerankList({
  title,
  items,
  side,
  simulated = false,
}: {
  title: string
  items: ComparisonItem[]
  side: 'before' | 'after'
  simulated?: boolean
}) {
  return (
    <section
      className={`rerank-demo__column rerank-demo__column--${side}`}
      aria-label={title}
    >
      {side === 'before' && simulated ? (
        <span className="rerank-demo__simulated-indicator">
          Simulated initial order
        </span>
      ) : null}
      <h4>{title}</h4>
      {items.length ? (
        <ol className="rerank-demo__list">
          {items.map((item) => {
            const titleText =
              typeof item.record.title === 'string' &&
              item.record.title.trim()
                ? item.record.title.trim()
                : typeof item.record.filename === 'string' &&
                    item.record.filename.trim()
                  ? item.record.filename.trim()
                  : 'Untitled document'
            const snippet = truncate(
              String(item.record.snippet || '').trim(),
              180,
            )
            const tone =
              item.movement?.tone && item.movement.tone !== 'removed'
                ? item.movement.tone
                : ''
            return (
              <li
                key={item.key}
                className={`rerank-demo__item${
                  tone ? ` rerank-demo__item--${tone}` : ''
                }`}
              >
                <div className="rerank-demo__item-head">
                  <span className="rerank-demo__rank">
                    #{item.rank ?? '—'}
                  </span>
                  <strong className="rerank-demo__title">{titleText}</strong>
                  {item.movement ? (
                    <span
                      className={`rerank-demo__movement rerank-demo__movement--${item.movement.tone}`}
                    >
                      {item.movement.label}
                    </span>
                  ) : null}
                </div>
                <p className="rerank-demo__snippet">
                  {snippet || 'No preview available.'}
                </p>
              </li>
            )
          })}
        </ol>
      ) : (
        <p className="rerank-demo__empty">No results returned.</p>
      )}
    </section>
  )
}

export function RerankComparison({
  result,
  beforeTitle = 'Before Reranking',
  afterTitle = 'After Reranking',
  showAfter = true,
  heading = 'Results Comparison',
}: {
  result: RerankComparisonInput
  beforeTitle?: string
  afterTitle?: string
  showAfter?: boolean
  heading?: string
}) {
  if (!result.available) {
    return (
      <EmptyState title="Reranking is unavailable.">
        {result.reason || 'Reranking could not run for this document.'}
      </EmptyState>
    )
  }
  const before = Array.isArray(result.rerank?.before)
    ? result.rerank?.before ?? []
    : []
  const after = Array.isArray(result.rerank?.after)
    ? result.rerank?.after ?? []
    : []
  if (!before.length && !after.length) {
    return (
      <EmptyState title="No matching results.">
        Try a different query or check that this document has active chunks.
      </EmptyState>
    )
  }
  const { beforeRows, afterRows } = showAfter
    ? buildComparison(before, after)
    : {
        beforeRows: indexRecords(before).map((row) => ({
          ...row,
          movement: null,
        })),
        afterRows: [],
      }
  const notice = showAfter ? fallbackMessage(result.rerank) : ''
  return (
    <section
      className="rerank-demo__comparison"
      aria-label={heading || beforeTitle}
    >
      {heading || notice ? (
        <div className="rerank-demo__comparison-head">
          {heading ? <h3>{heading}</h3> : null}
          {notice ? (
            <p className="rerank-demo__notice" role="note">
              {notice}
            </p>
          ) : null}
        </div>
      ) : null}
      <div
        className={
          showAfter
            ? 'rerank-demo__columns'
            : 'rerank-demo__columns rerank-demo__columns--single'
        }
      >
        <RerankList
          title={beforeTitle}
          items={beforeRows}
          side="before"
          simulated={Boolean(result.rerank?.initial_order_simulated)}
        />
        {showAfter ? (
          <RerankList title={afterTitle} items={afterRows} side="after" />
        ) : null}
      </div>
    </section>
  )
}

export default function RerankDemo({
  document,
  onResultChange,
}: {
  document?: StudioUploadDocument
  onResultChange?: (hasResult: boolean) => void
}) {
  const documentId = document?.document_id || ''
  const documentTitle = document?.filename || document?.title || ''
  const hasChunks = Boolean(document && (document.chunk_count ?? 0) > 0)
  const defaultQuery =
    documentTitle.replace(/\.[a-z0-9]+$/i, '').trim() || 'document'

  const [query, setQuery] = useState(defaultQuery)
  const [strategy, setStrategy] = useState<RerankStrategy>('lexical')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<StudioRetrievalResponse | null>(null)
  const requestRef = useRef(0)

  if (!document) {
    return (
      <section className="learn-panel">
        <EmptyState title="No document selected.">
          Upload a document in Stage 1 to run the reranking demo.
        </EmptyState>
      </section>
    )
  }

  if (!hasChunks) {
    return (
      <section className="learn-panel">
        <EmptyState title="This document has no active chunks yet.">
          Go back to Stage 2 and run chunking for {documentTitle || 'this document'} before
          running reranking.
        </EmptyState>
      </section>
    )
  }

  async function handleRun(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    const cleaned = query.trim()
    if (!cleaned) {
      setError('Enter a query to rerank.')
      return
    }
    const requestId = requestRef.current + 1
    requestRef.current = requestId
    setBusy(true)
    setError('')
    setResult(null)
    onResultChange?.(false)
    try {
      const response = await queryStudioRetrieval({
        query: cleaned,
        k: DEFAULT_TOP_K,
        source: 'uploads',
        technique: 'rerank',
        document_id: documentId,
        rerank_strategy: strategy,
        retrieval_top_k: DEFAULT_TOP_K,
        rerank_top_n: DEFAULT_TOP_K,
      })
      if (requestRef.current !== requestId) return
      setResult(response)
      onResultChange?.(Boolean(response.available))
    } catch (caught) {
      if (requestRef.current !== requestId) return
      setError(
        caught instanceof Error ? caught.message : 'Reranking failed.',
      )
    } finally {
      if (requestRef.current === requestId) setBusy(false)
    }
  }

  return (
    <div className="rerank-demo">
      <section className="learn-panel rerank-demo__controls">
        <h3>Reranking Demo</h3>
        <p className="rerank-demo__intro">
          Compare the initial retrieved order with the reranked order.
        </p>
        <form className="studio__form" onSubmit={(event) => void handleRun(event)}>
          <label className="studio__field" htmlFor="rerank-demo-query">
            <span>Query</span>
            <input
              id="rerank-demo-query"
              type="text"
              value={query}
              maxLength={2000}
              disabled={busy}
              onChange={(event) => {
                setQuery(event.target.value)
                setResult(null)
                setError('')
                onResultChange?.(false)
              }}
              placeholder="What do you want to find?"
            />
          </label>
          <label
            className="studio__field studio__field--narrow"
            htmlFor="rerank-demo-strategy"
          >
            <span>Reranking Strategy</span>
            <select
              id="rerank-demo-strategy"
              value={strategy}
              disabled={busy}
              onChange={(event) => {
                setStrategy(event.target.value as RerankStrategy)
                setResult(null)
                setError('')
                onResultChange?.(false)
              }}
            >
              {RERANK_STRATEGIES.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <div className="rerank-demo__actions">
            <button
              type="submit"
              className="studio__button rerank-demo__run"
              disabled={busy}
            >
              {busy ? 'Reranking…' : 'Run Reranking'}
            </button>
          </div>
        </form>
        {error ? <InlineError message={error} /> : null}
      </section>

      {busy ? (
        <section className="learn-panel">
          <div className="studio__loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Reranking results…
          </div>
        </section>
      ) : result ? (
        <section className="learn-panel">
          <RerankComparison result={result} />
        </section>
      ) : (
        <section className="learn-panel">
          <EmptyState title="No comparison yet.">
            Enter a query and choose “Run Reranking” to compare results before
            and after reranking.
          </EmptyState>
        </section>
      )}
    </div>
  )
}
