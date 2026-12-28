import type { StudioRerankRecord } from '../../api/studio'
import type { RerankComparisonData } from './rerankStatus'
import { rerankStatus } from './rerankStatus'
import { StudioPill } from './StudioUi'

interface ComparisonRow {
  key: string
  record: StudioRerankRecord
  initialRank: number | null
  initialScore: number | null
  finalRank: number | null
  finalScore: number | null
  movement: string
  movementTone: 'up' | 'down' | 'same' | 'dropped' | 'added' | 'unknown'
}

function finiteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function formatRank(rank: number | null): string {
  return rank === null ? 'Not reported' : `#${rank}`
}

function formatScore(score: number | null): string {
  return score === null ? 'Not reported' : score.toFixed(3)
}

function displayedRank(record: StudioRerankRecord | undefined): number | null {
  const rank = finiteNumber(record?.rank)
  return rank !== null && rank > 0 ? rank : null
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

function recordLabel(record: StudioRerankRecord): string {
  const title = typeof record.title === 'string' && record.title.trim()
    ? record.title.trim()
    : 'Untitled document'
  const parts = [title]
  if (typeof record.section === 'string' && record.section.trim()) {
    parts.push(record.section.trim())
  }
  if (typeof record.page === 'number' && Number.isFinite(record.page)) {
    parts.push(`page ${record.page}`)
  }
  return parts.join(' · ')
}

function buildComparisonRows(
  before: StudioRerankRecord[],
  after: StudioRerankRecord[],
): ComparisonRow[] {
  const initialByKey = new Map<string, StudioRerankRecord>()
  const finalByKey = new Map<string, StudioRerankRecord>()
  before.forEach((record, index) => {
    initialByKey.set(recordKey(record, index), record)
  })
  after.forEach((record, index) => {
    finalByKey.set(recordKey(record, index), record)
  })
  const orderedKeys = [...initialByKey.keys()]
  for (const key of finalByKey.keys()) {
    if (!initialByKey.has(key)) orderedKeys.push(key)
  }
  return orderedKeys.map((key) => {
    const initial = initialByKey.get(key)
    const final = finalByKey.get(key)
    const record = final ?? initial ?? {}
    const initialRank = displayedRank(initial)
    const finalRank = displayedRank(final)
    const initialScore = finiteNumber(initial?.score)
    const finalScore = finiteNumber(final?.score)
    let movement = 'Not comparable (rank not reported)'
    let movementTone: ComparisonRow['movementTone'] = 'unknown'
    if (initial && final) {
      if (initialRank !== null && finalRank !== null) {
        const delta = initialRank - finalRank
        if (delta > 0) {
          movement = `↑ ${delta} (moved up ${delta})`
          movementTone = 'up'
        } else if (delta < 0) {
          movement = `↓ ${Math.abs(delta)} (moved down ${Math.abs(delta)})`
          movementTone = 'down'
        } else {
          movement = '→ 0 (unchanged)'
          movementTone = 'same'
        }
      }
    } else if (initial) {
      movement = 'Dropped from final results'
      movementTone = 'dropped'
    } else {
      movement = 'Added in final results'
      movementTone = 'added'
    }
    return {
      key,
      record,
      initialRank,
      initialScore,
      finalRank,
      finalScore,
      movement,
      movementTone,
    }
  })
}

export function RerankComparisonPanel({
  rerank,
}: {
  rerank?: RerankComparisonData | null
}) {
  if (!rerank) return null
  const status = rerankStatus(rerank)
  const strategy =
    typeof rerank.strategy === 'string' && rerank.strategy.trim()
      ? rerank.strategy.trim()
      : 'Not reported'
  const rerankerName =
    typeof rerank.reranker === 'string' && rerank.reranker.trim()
      ? rerank.reranker.trim()
      : 'Not reported'
  const modelName = String(
    rerank.model_name || rerank.model || '',
  ).trim() || 'Not reported'
  const fallbackUsed = Boolean(rerank.fallback_used)
  const fallbackReason =
    typeof rerank.fallback_reason === 'string' &&
    rerank.fallback_reason.trim()
      ? rerank.fallback_reason.trim()
      : 'None'
  const proxy = Boolean(rerank.proxy)
  const candidateCount = finiteNumber(rerank.candidate_count)
  const outputCount = finiteNumber(rerank.output_count)
  const before = Array.isArray(rerank.before) ? rerank.before : []
  const after = Array.isArray(rerank.after) ? rerank.after : []
  const rows = buildComparisonRows(before, after)

  return (
    <section
      className="learn-rerank-panel"
      aria-label="RAG Reranking comparison"
    >
      <header className="learn-rerank-panel__head">
        <strong>RAG Reranking comparison</strong>
        <StudioPill tone={status.tone}>{status.label}</StudioPill>
      </header>
      <p className="studio__muted">
        {status.genuineCrossEncoder
          ? 'Scores below were produced by the neural Cross-Encoder reranker.'
          : status.fallbackUsed
            ? 'The requested reranker did not run; the deterministic lexical fallback produced the final ordering.'
            : 'The final ordering was produced by the configured reranker (not a neural Cross-Encoder unless stated above).'}
      </p>

      <dl className="learn-facts">
        <div>
          <dt>Strategy</dt>
          <dd>{strategy}</dd>
        </div>
        <div>
          <dt>Reranker</dt>
          <dd>{rerankerName}</dd>
        </div>
        <div>
          <dt>Model</dt>
          <dd>{modelName}</dd>
        </div>
        <div>
          <dt>fallback_used</dt>
          <dd>{String(fallbackUsed)}</dd>
        </div>
        <div>
          <dt>fallback_reason</dt>
          <dd>{fallbackReason}</dd>
        </div>
        <div>
          <dt>proxy</dt>
          <dd>{String(proxy)}</dd>
        </div>
        <div>
          <dt>Candidate count</dt>
          <dd>{candidateCount === null ? 'Not reported' : candidateCount}</dd>
        </div>
        <div>
          <dt>Final result count</dt>
          <dd>{outputCount === null ? 'Not reported' : outputCount}</dd>
        </div>
      </dl>

      <h5>Initial retrieval results</h5>
      {before.length ? (
        <ol className="learn-rerank-list" aria-label="Initial retrieval results">
          {before.map((record, index) => {
            const rank = displayedRank(record)
            return (
              <li key={`initial-${recordKey(record, index)}`}>
                <span className="learn-rerank-list__rank">
                  {formatRank(rank)}
                </span>
                <span className="learn-rerank-list__score">
                  score {formatScore(finiteNumber(record.score))}
                </span>
                <span className="learn-rerank-list__title">
                  {recordLabel(record)}
                </span>
              </li>
            )
          })}
        </ol>
      ) : (
        <p className="studio__muted">
          No initial retrieval records were reported by the backend.
        </p>
      )}

      <h5>Final reranked results</h5>
      {after.length ? (
        <ol className="learn-rerank-list" aria-label="Final reranked results">
          {after.map((record, index) => {
            const rank = displayedRank(record)
            return (
              <li key={`final-${recordKey(record, index)}`}>
                <span className="learn-rerank-list__rank">
                  {formatRank(rank)}
                </span>
                <span className="learn-rerank-list__score">
                  score {formatScore(finiteNumber(record.score))}
                </span>
                <span className="learn-rerank-list__title">
                  {recordLabel(record)}
                </span>
              </li>
            )
          })}
        </ol>
      ) : (
        <p className="studio__muted">
          No final reranked results were reported by the backend.
        </p>
      )}

      <h5>Rank movement for each chunk</h5>
      {rows.length ? (
        <div className="inspector__table-wrap">
          <table className="inspector__table">
            <thead>
              <tr>
                <th>Chunk</th>
                <th>Initial rank</th>
                <th>Initial score</th>
                <th>Final rank</th>
                <th>Final score</th>
                <th>Rank movement</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={`movement-${row.key}`}>
                  <td>{recordLabel(row.record)}</td>
                  <td>{formatRank(row.initialRank)}</td>
                  <td>{formatScore(row.initialScore)}</td>
                  <td>{formatRank(row.finalRank)}</td>
                  <td>{formatScore(row.finalScore)}</td>
                  <td>
                    <span
                      className={`learn-rerank-move learn-rerank-move--${row.movementTone}`}
                    >
                      {row.movement}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="studio__muted">
          No before/after candidate records were reported by the backend.
        </p>
      )}
    </section>
  )
}

export default RerankComparisonPanel
