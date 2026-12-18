import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import { queryStudioRetrieval } from '../../api/studio'
import type {
  StudioRetrievalHit,
  StudioRetrievalResponse,
  StudioUploadDocument,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import { formatNumber, humanizeKey } from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  UnavailableNotice,
} from './StudioUi'
import SaveExperimentForm from './SaveExperimentForm'
import { scoreExplanation } from './retrievalExplanation'

interface RetrievalLabProps {
  uploads: StudioUploadDocument[]
  configuredAvailable: boolean
  documentId?: string
  documentTitle?: string
}

const TECHNIQUES = [
  {
    value: 'basic',
    label: 'Basic search',
    description: 'Send the query directly to the selected source.',
  },
  {
    value: 'rewrite',
    label: 'Query rewrite',
    description:
      'Expand common words with synonyms and remove filler terms before searching.',
  },
  {
    value: 'decompose',
    label: 'Query decomposition',
    description:
      'Split a multi-part question into sub-queries, search each one, then rerank the combined matches by word overlap.',
  },
  {
    value: 'hybrid',
    label: 'Hybrid rank fusion',
    description:
      'Search two ranked lists and fuse them with reciprocal-rank fusion. Over uploads both lists are keyword-based, so there are no vectors involved.',
  },
  {
    value: 'rerank',
    label: 'Lexical rerank',
    description:
      'Re-order candidate matches by content, title, and section word overlap plus the previous score. This is lexical, not a neural cross-encoder.',
  },
  {
    value: 'advanced',
    label: 'Advanced pipeline',
    description:
      'Run query rewrite, decomposition, lexical rerank, hybrid fusion when a corpus is available, and context compression together.',
  },
] as const

function techniqueDescription(value: string): string {
  return (
    TECHNIQUES.find((item) => item.value === value)?.description ||
    'Runs the selected retrieval technique.'
  )
}

function friendlyBackend(backend?: string): string {
  const value = (backend || '').toLowerCase()
  if (!value) return 'Retriever'
  if (value === 'uploads-bm25' || value.includes('bm25')) {
    return 'Keyword search (BM25)'
  }
  if (value === 'faiss') return 'FAISS vector search'
  if (value === 'pgvector') return 'pgvector vector search'
  if (value === 'hybrid') return 'Hybrid rank fusion'
  if (value === 'reranked') return 'Lexical rerank'
  if (value === 'decomposed') return 'Decomposed search + rerank'
  if (value === 'advanced') return 'Advanced pipeline'
  return humanizeKey(backend || '')
}

function friendlySource(source: string): string {
  if (source === 'uploads') return 'My uploaded documents'
  if (source === 'configured') return 'Shared knowledge base'
  if (source === 'both') return 'Both sources'
  return humanizeKey(source)
}

function techniqueRanLabel(result: StudioRetrievalResponse): string {
  const technique = result.query_processing?.technique || result.technique
  const backend = (result.backend || result.query_processing?.backend || '').toLowerCase()
  if (technique === 'basic') {
    return backend.includes('bm25') || result.source === 'uploads'
      ? 'BM25 keyword search'
      : 'Direct search'
  }
  if (technique === 'rewrite') return 'Query rewrite'
  if (technique === 'decompose' && result.subqueries?.length) {
    return 'Decompose + rerank'
  }
  if (technique === 'hybrid' || backend === 'hybrid') {
    const uploadsOnly =
      (result.sources_used ?? [result.source]).length === 1 &&
      (result.sources_used ?? [result.source])[0] === 'uploads'
    return uploadsOnly
      ? 'Hybrid rank fusion (keyword lists only)'
      : 'Hybrid rank fusion'
  }
  if (technique === 'rerank' || backend === 'reranked') return 'Lexical rerank'
  if (technique === 'advanced' || backend === 'advanced') {
    return 'Advanced pipeline'
  }
  return `${humanizeKey(technique || 'basic')} search`
}

function formatHitScore(score?: number | null): string {
  if (typeof score !== 'number' || !Number.isFinite(score)) return '—'
  return score.toFixed(3)
}

function hitBarWidth(
  score: number | undefined,
  maxScore: number,
): number {
  if (typeof score !== 'number' || !Number.isFinite(score)) return 2
  if (score > 1 && maxScore > 0) {
    return Math.max(2, Math.min(100, (score / maxScore) * 100))
  }
  return Math.max(2, Math.min(100, Math.abs(score) * 100))
}

function QueryEmbeddingNote({
  result,
}: {
  result: StudioRetrievalResponse
}) {
  const embedding = result.embedding
  if (embedding?.available) {
    const preview = embedding.vector_preview ?? []
    return (
      <div className="learn-note learn-note--info">
        <strong>Query embedding</strong>
        <p>
          This retriever embedded your query into{' '}
          {formatNumber(embedding.dimensions ?? preview.length)} dimensions
          before searching. First values:
        </p>
        {preview.length ? (
          <div className="learn-vector-bars">
            {preview.map((value, index) => (
              <div
                className="learn-vector-bar"
                key={index}
                title={`Dimension ${index}: ${value}`}
              >
                <span className="learn-vector-index">{index}</span>
                <div className="learn-vector-track">
                  <span
                    className={classNames(
                      'learn-vector-fill',
                      value < 0 && 'learn-vector-fill--negative',
                    )}
                    style={{
                      width: `${Math.min(100, Math.abs(value) * 100)}%`,
                    }}
                  />
                </div>
                <code>{value}</code>
              </div>
            ))}
          </div>
        ) : null}
        {embedding.note ? (
          <p className="studio__muted">{embedding.note}</p>
        ) : null}
      </div>
    )
  }
  return (
    <div className="learn-note learn-note--info">
      <strong>Query embedding</strong>
      <p>
        {embedding?.reason ||
          'No query embedding was returned for this backend.'}
      </p>
    </div>
  )
}

function HitDetail({
  hit,
  index,
  total,
  maxScore,
}: {
  hit: StudioRetrievalHit
  index: number
  total: number
  maxScore: number
}) {
  return (
    <article className="learn-hit-detail" aria-live="polite">
      <header className="learn-hit-detail__head">
        <div>
          <p className="learn-kicker">Match {hit.rank ?? index + 1}</p>
          <h4>{hit.title || 'Untitled document'}</h4>
        </div>
        <StudioPill tone="info">
          score {formatHitScore(hit.score)}
        </StudioPill>
      </header>
      <p className="learn-hit-detail__text">
        {hit.snippet || 'No snippet returned.'}
      </p>
      {typeof hit.score === 'number' && maxScore > 0 ? (
        <div className="learn-hit-detail__bar" aria-hidden="true">
          <span style={{ width: `${hitBarWidth(hit.score, maxScore)}%` }} />
        </div>
      ) : null}
      <dl className="learn-facts">
        <div>
          <dt>Source</dt>
          <dd>{hit.title || 'Document'}</dd>
        </div>
        <div>
          <dt>Section</dt>
          <dd>{hit.section || 'Whole document'}</dd>
        </div>
        <div>
          <dt>Page</dt>
          <dd>{hit.page !== undefined && hit.page !== null ? hit.page : 'Not reported'}</dd>
        </div>
        <div>
          <dt>Match position</dt>
          <dd>
            #{hit.rank ?? index + 1} of {total}
          </dd>
        </div>
        <div>
          <dt>Found by</dt>
          <dd>{friendlyBackend(hit.backend)}</dd>
        </div>
      </dl>
      <details className="studio__details">
        <summary>Technical provenance for this match</summary>
        <KeyValueList
          data={{
            document_id: hit.document_id,
            chunk_id: hit.chunk_id,
            version: hit.version,
            backend: hit.backend || '',
            score: hit.score ?? null,
            rank: hit.rank ?? null,
          }}
        />
      </details>
    </article>
  )
}

export function RetrievalResults({
  result,
  selectedHit,
  onSelectHit,
  k,
  documentId,
  documentTitle,
}: {
  result: StudioRetrievalResponse
  selectedHit: number
  onSelectHit: (index: number) => void
  k: string
  documentId: string
  documentTitle: string
}) {
  const maxScore = Math.max(
    0,
    ...result.hits.map((hit) =>
      typeof hit.score === 'number' && Number.isFinite(hit.score) ? hit.score : 0,
    ),
  )
  const activeHit = result.hits.length
    ? result.hits[Math.min(selectedHit, result.hits.length - 1)]
    : null
  return (
    <>
      <div className="learn-result-head">
        <div>
          <p className="learn-kicker">Actual result</p>
          <h4>
            {result.hit_count ?? result.hits.length} match
            {(result.hit_count ?? result.hits.length) === 1 ? '' : 'es'} for “
            {result.query}”
          </h4>
        </div>
        <p className="studio__muted">
          {friendlySource(result.source)}
          {result.k ? ` · top ${result.k}` : ''}
        </p>
      </div>

      <div className="learn-what-ran">
        <p className="learn-kicker">What actually ran</p>
        <div className="learn-chip-row">
          {(result.sources_used?.length
            ? result.sources_used
            : [result.source]
          ).map((item) => (
            <span className="learn-chip learn-chip--info" key={item}>
              {item === 'uploads'
                ? 'Keyword search over my uploads (BM25)'
                : item === 'configured'
                  ? 'Shared knowledge base'
                  : friendlySource(item)}
            </span>
          ))}
          <span className="learn-chip">{techniqueRanLabel(result)}</span>
          {result.rewritten_query ? (
            <span className="learn-chip">Query rewritten</span>
          ) : null}
          {result.subqueries?.length ? (
            <span className="learn-chip">
              Split into {result.subqueries.length} sub-queries
            </span>
          ) : null}
          {result.fallback_used ? (
            <span className="learn-chip learn-chip--warn">
              Fallback was used
            </span>
          ) : null}
        </div>
        {result.rewritten_query ? (
          <p className="studio__muted">
            Searched as: “{result.rewritten_query}”
          </p>
        ) : null}
        {result.subqueries?.length ? (
          <div className="learn-chip-row">
            {result.subqueries.map((subquery) => (
              <span className="learn-chip" key={subquery}>
                Sub-query: {subquery}
              </span>
            ))}
          </div>
        ) : null}
      </div>

      <QueryEmbeddingNote result={result} />

      <div className="learn-note learn-note--info">
        <strong>How these scores work</strong>
        <p>{scoreExplanation(result)}</p>
      </div>

      {result.hits.length ? (
        <>
          <div className="learn-hit-grid" role="list">
            {result.hits.map((hit, index) => {
              const active = activeHit === hit
              const scoreText = formatHitScore(hit.score)
              return (
                <button
                  type="button"
                  role="listitem"
                  key={hit.chunk_id || `${hit.document_id}-${index}`}
                  className={classNames('learn-hit', active && 'learn-hit--active')}
                  aria-pressed={active}
                  onClick={() => onSelectHit(index)}
                >
                  <span className="learn-hit__top">
                    <span className="learn-hit__rank">
                      #{hit.rank ?? index + 1}
                    </span>
                    <span className="learn-hit__title">
                      {hit.title || 'Untitled document'}
                    </span>
                  </span>
                  <span className="learn-hit__meta">
                    {hit.section || 'Whole document'}
                    {hit.page !== undefined && hit.page !== null
                      ? ` · page ${hit.page}`
                      : ''}
                  </span>
                  <span className="learn-hit__preview">
                    {truncate(hit.snippet || '', 150)}
                  </span>
                  <span className="learn-hit__score">
                    <span>{scoreText}</span>
                    <span className="learn-hit__bar" aria-hidden="true">
                      <span
                        style={{
                          width: `${hitBarWidth(hit.score, maxScore)}%`,
                        }}
                      />
                    </span>
                  </span>
                </button>
              )
            })}
          </div>
          {activeHit ? (
            <HitDetail
              hit={activeHit}
              index={Math.min(selectedHit, result.hits.length - 1)}
              total={result.hits.length}
              maxScore={maxScore}
            />
          ) : null}
        </>
      ) : (
        <EmptyState title="No matches for that query.">
          Try different words, increase the number of results, or search a
          different source.
        </EmptyState>
      )}

      {result.notes?.length ? (
        <ul className="studio__notes">
          {result.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}

      <details className="studio__details">
        <summary>Save this retrieval experiment</summary>
        <SaveExperimentForm
          kind="retrieval"
          documentId={documentId}
          documentTitle={documentTitle || 'Retrieval experiment'}
          defaultName={`Retrieval · ${result.technique}`}
          config={{
            retrieval: {
              k: result.k ?? Math.max(1, Math.min(20, Number(k) || 4)),
              source: result.source,
              technique: result.technique,
            },
          }}
          metrics={{
            hits: result.hit_count ?? result.hits.length,
            latency_ms: result.latency_ms ?? 0,
            top_score: result.top_score ?? null,
            denied: result.denied_count ?? 0,
          }}
        />
      </details>

      <details className="studio__details">
        <summary>Technical retrieval details</summary>
        <KeyValueList
          data={{
            backend: result.backend || '',
            technique: result.technique,
            latency_ms: result.latency_ms ?? null,
            candidate_count: result.candidate_count ?? null,
            denied_count: result.denied_count ?? null,
            fallback_used: result.fallback_used ?? false,
            primary_error_category: result.primary_error_category || '',
            top_score: result.top_score ?? null,
            policy_version: result.policy_version,
            corpus: result.corpus ?? null,
            authorization: result.authorization ?? null,
            score_summary: result.score_summary ?? null,
            query_processing: result.query_processing ?? null,
            embedding: {
              available: result.embedding?.available ?? false,
              backend: result.embedding?.backend ?? '',
              model: result.embedding?.model ?? '',
              dimensions: result.embedding?.dimensions ?? null,
              latency_ms: result.embedding?.latency_ms ?? null,
              reason: result.embedding?.reason ?? '',
              note: result.embedding?.note ?? '',
            },
            process_local: result.process_local ?? false,
            notes: result.notes ?? [],
          }}
        />
      </details>
    </>
  )
}

export default function RetrievalLab({
  uploads,
  configuredAvailable,
  documentId = '',
  documentTitle = '',
}: RetrievalLabProps) {
  const hasUploads = uploads.length > 0
  const [query, setQuery] = useState('How do I install the VPN client?')
  const [k, setK] = useState('4')
  const [source, setSource] = useState<'configured' | 'uploads' | 'both'>(
    hasUploads ? 'uploads' : 'configured',
  )
  const [technique, setTechnique] = useState('basic')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<StudioRetrievalResponse | null>(null)
  const [selectedHit, setSelectedHit] = useState(0)
  const previousHasUploads = useRef(hasUploads)

  useEffect(() => {
    if (!previousHasUploads.current && hasUploads) {
      setSource('uploads')
    }
    previousHasUploads.current = hasUploads
  }, [hasUploads])

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setError('')
    const cleaned = query.trim()
    if (!cleaned) {
      setError('Type a question to search for.')
      return
    }
    const topK = Math.max(1, Math.min(20, Number(k) || 4))
    setBusy(true)
    setResult(null)
    setSelectedHit(0)
    try {
      const response = await queryStudioRetrieval({
        query: cleaned,
        k: topK,
        source,
        technique,
      })
      setResult(response)
      setSelectedHit(0)
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'Retrieval query failed.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="learn-lab">
      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3>Ask a question</h3>
            <p>
              Search your uploaded documents, the shared knowledge base, or
              both. Only searches that really run are reported.
            </p>
          </div>
        </header>
        <form className="studio__form" onSubmit={(event) => void handleSubmit(event)}>
          <label className="studio__field">
            <span>Your question</span>
            <input
              type="text"
              value={query}
              maxLength={2000}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="What do you want to find?"
            />
          </label>
          <div className="studio__form-row">
            <label className="studio__field">
              <span>Search in</span>
              <select
                value={source}
                onChange={(event) =>
                  setSource(
                    event.target.value as 'configured' | 'uploads' | 'both',
                  )
                }
              >
                <option value="uploads">
                  My uploaded documents (keyword search)
                  {!hasUploads ? ' — none yet' : ''}
                </option>
                <option value="configured">
                  Shared knowledge base
                  {!configuredAvailable ? ' — unavailable here' : ''}
                </option>
                <option value="both">Both sources</option>
              </select>
            </label>
            <label className="studio__field studio__field--narrow">
              <span>Top results</span>
              <input
                type="number"
                min={1}
                max={20}
                value={k}
                onChange={(event) => setK(event.target.value)}
              />
            </label>
          </div>
          <p className="studio__muted">
            {source === 'uploads'
              ? 'Uploads are searched with keyword matching (BM25). They are not embedded or vector-indexed.'
              : source === 'configured'
                ? configuredAvailable
                  ? 'Searches the shared knowledge base with the configured retriever.'
                  : 'No configured retriever is attached on this runtime, so the result will explain that it is unavailable.'
                : 'Searches both sources. Uploaded documents still use keyword matching only.'}
          </p>
          <details className="studio__details learn-advanced">
            <summary>Advanced options: retrieval technique</summary>
            <label className="studio__field">
              <span>Technique</span>
              <select
                value={technique}
                onChange={(event) => setTechnique(event.target.value)}
              >
                {TECHNIQUES.map((item) => (
                  <option value={item.value} key={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <p className="studio__muted">{techniqueDescription(technique)}</p>
            {source === 'uploads' &&
            (technique === 'hybrid' || technique === 'advanced') ? (
              <p className="learn-note learn-note--warn">
                Over uploaded documents there are no vectors, so hybrid fusion
                combines two keyword-ranked lists only.
              </p>
            ) : null}
          </details>
          <div className="learn-run-summary">
            <span>{friendlySource(source)}</span>
            <span>Top {Math.max(1, Math.min(20, Number(k) || 4))}</span>
            <span>
              {TECHNIQUES.find((item) => item.value === technique)?.label ||
                technique}
            </span>
          </div>
          <div className="studio__form-actions">
            <button type="submit" className="studio__button" disabled={busy}>
              {busy ? 'Searching…' : 'Search'}
            </button>
          </div>
        </form>
        {error ? <InlineError message={error} /> : null}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">2</span>
          <div>
            <h3>Inspect matches & scores</h3>
            <p>
              Click a match card to see its full snippet, source position, and
              how its score was computed.
            </p>
          </div>
        </header>
        {!result ? (
          <EmptyState title="No search yet.">
            Ask a question above and choose “Search” to see real matches from
            the selected source.
          </EmptyState>
        ) : !result.available ? (
          <UnavailableNotice
            title="Search unavailable"
            reason={result.reason || 'No retriever is available for this query.'}
          />
        ) : (
          <RetrievalResults
            result={result}
            selectedHit={selectedHit}
            onSelectHit={setSelectedHit}
            k={k}
            documentId={documentId}
            documentTitle={documentTitle}
          />
        )}
      </section>
    </div>
  )
}
