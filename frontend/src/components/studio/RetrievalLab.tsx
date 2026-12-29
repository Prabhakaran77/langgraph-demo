import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import { queryStudioRetrieval } from '../../api/studio'
import type {
  StudioRetrievalHit,
  StudioRetrievalResponse,
  StudioUploadDocument,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import { formatNumber, humanizeKey } from '../../lib/studio'
import { readStageState, writeStageState } from '../../lib/stageState'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  UnavailableNotice,
} from './StudioUi'
import RerankComparisonPanel from './RerankComparisonPanel'
import { rerankStatus } from './rerankStatus'
import SaveExperimentForm from './SaveExperimentForm'
import { scoreExplanation } from './retrievalExplanation'

interface RetrievalLabProps {
  document?: StudioUploadDocument
  configuredAvailable: boolean
  onResultChange?: (hasResult: boolean) => void
}

interface RetrievalSnapshot {
  query: string
  k: string
  scope: 'document' | 'corpus'
  technique: string
  result: StudioRetrievalResponse | null
  selectedHit: number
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
      'Search two ranked lists and fuse them with reciprocal-rank fusion. Over uploads without stored real embeddings both lists are keyword-based.',
  },
  {
    value: 'rerank',
    label: 'Rerank',
    description:
      'Re-order candidates with the configured reranker. Uses the lexical proxy by default, or the optional neural Cross-Encoder when installed/configured; any fallback is labeled in the results.',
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

function isSemanticUploadBackend(backend?: string): boolean {
  const value = (backend || '').toLowerCase()
  return value.includes('semantic') || value === 'pgvector-upload'
}

function usedSemanticUploads(result: StudioRetrievalResponse): boolean {
  if (isSemanticUploadBackend(result.backend)) return true
  if (result.hits.some((hit) => isSemanticUploadBackend(hit.backend))) {
    return true
  }
  return (result.notes ?? []).some((note) =>
    note.toLowerCase().includes('stored session model'),
  )
}

function friendlyBackend(backend?: string): string {
  const value = (backend || '').toLowerCase()
  if (!value) return 'Retriever'
  if (value === 'uploads-bm25' || value.includes('bm25')) {
    return 'Keyword search (BM25)'
  }
  if (isSemanticUploadBackend(value)) {
    return 'Semantic search (embeddings)'
  }
  if (value === 'faiss') return 'FAISS vector search'
  if (value === 'pgvector') return 'pgvector vector search'
  if (value === 'hybrid') return 'Hybrid rank fusion'
  if (value === 'reranked') return 'Reranked results'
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
    if (isSemanticUploadBackend(backend)) {
      return 'Semantic search (embeddings)'
    }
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
    if (!uploadsOnly) return 'Hybrid rank fusion'
    return usedSemanticUploads(result)
      ? 'Hybrid rank fusion (semantic + keyword)'
      : 'Hybrid rank fusion (keyword lists only)'
  }
  if (technique === 'rerank' || backend === 'reranked') {
    return result.rerank
      ? `Rerank · ${rerankStatus(result.rerank).label}`
      : 'Rerank'
  }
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
                ? usedSemanticUploads(result)
                  ? 'Semantic search over my uploads (embeddings)'
                  : 'Keyword search over my uploads (BM25)'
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

      {result.scope?.restricted ? (
        <div className="learn-note learn-note--info">
          <strong>Search scope</strong>
          <p>
            Results are restricted to{' '}
            {result.scope.title || result.scope.document_id || 'one document'} (
            {result.scope.kind === 'upload'
              ? 'your uploaded document'
              : 'shared corpus document'}
            ).
          </p>
        </div>
      ) : null}

      <QueryEmbeddingNote result={result} />

      <RerankComparisonPanel rerank={result.rerank} />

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
          documentId={result.scope?.document_id || documentId}
          documentTitle={
            result.scope?.title || documentTitle || 'Retrieval experiment'
          }
          defaultName={`Retrieval · ${result.technique}`}
          config={{
            retrieval: {
              k: result.k ?? Math.max(1, Math.min(20, Number(k) || 4)),
              source: result.source,
              technique: result.technique,
              scope: result.scope?.kind ?? '',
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
            scope: result.scope ?? null,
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
  document,
  configuredAvailable,
  onResultChange,
}: RetrievalLabProps) {
  const documentId = document?.document_id || ''
  const documentTitle = document?.filename || document?.title || ''
  const hasChunks = Boolean(document && (document.chunk_count ?? 0) > 0)
  const embedding = document?.embedding
  const hasSemanticEmbeddings = Boolean(
    embedding &&
      embedding.status === 'completed' &&
      embedding.provider &&
      embedding.provider !== 'fake',
  )
  const snapshotKey = documentId ? `retrieval:${documentId}` : ''
  const saved = useMemo(
    () => (snapshotKey ? readStageState<RetrievalSnapshot>(snapshotKey) : null),
    [snapshotKey],
  )
  const [query, setQuery] = useState(
    saved?.query ?? 'What does the policy say about annual leave?',
  )
  const [k, setK] = useState(saved?.k ?? '4')
  const [scope, setScope] = useState<'document' | 'corpus'>(
    saved?.scope ?? 'document',
  )
  const [technique, setTechnique] = useState(saved?.technique ?? 'basic')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<StudioRetrievalResponse | null>(
    saved?.result ?? null,
  )
  const [selectedHit, setSelectedHit] = useState(saved?.selectedHit ?? 0)
  const requestRef = useRef(0)
  const onResultChangeRef = useRef(onResultChange)
  const restoredRef = useRef(false)

  useEffect(() => {
    onResultChangeRef.current = onResultChange
  }, [onResultChange])

  useEffect(() => {
    if (!snapshotKey) return
    writeStageState<RetrievalSnapshot>(snapshotKey, {
      query,
      k,
      scope,
      technique,
      result,
      selectedHit,
    })
  }, [snapshotKey, query, k, scope, technique, result, selectedHit])

  useEffect(() => {
    if (restoredRef.current || !snapshotKey) return
    restoredRef.current = true
    if (result) onResultChangeRef.current?.(Boolean(result.available))
  }, [snapshotKey, result])

  function invalidate(): void {
    requestRef.current += 1
    setResult(null)
    setError('')
    setSelectedHit(0)
    onResultChangeRef.current?.(false)
  }

  function changeScope(value: 'document' | 'corpus'): void {
    if (value === scope) return
    invalidate()
    setScope(value)
  }

  function changeQuery(value: string): void {
    invalidate()
    setQuery(value)
  }

  function changeK(value: string): void {
    invalidate()
    setK(value)
  }

  function changeTechnique(value: string): void {
    invalidate()
    setTechnique(value)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setError('')
    const cleaned = query.trim()
    if (!cleaned) {
      setError('Type a question to search for.')
      return
    }
    if (scope === 'document' && !documentId) {
      setError('Upload a document in Stage 1 first.')
      return
    }
    if (scope === 'document' && !hasChunks) {
      setError('Run Stage 2 chunking for this document first.')
      return
    }
    const topK = Math.max(1, Math.min(20, Number(k) || 4))
    const requestId = requestRef.current + 1
    requestRef.current = requestId
    setBusy(true)
    setResult(null)
    setSelectedHit(0)
    onResultChangeRef.current?.(false)
    try {
      const response = await queryStudioRetrieval(
        scope === 'document'
          ? {
              query: cleaned,
              k: topK,
              source: 'uploads',
              technique,
              document_id: documentId,
            }
          : {
              query: cleaned,
              k: topK,
              source: 'configured',
              technique,
            },
      )
      if (requestRef.current !== requestId) return
      setResult(response)
      setSelectedHit(0)
      onResultChangeRef.current?.(Boolean(response.available))
    } catch (caught) {
      if (requestRef.current !== requestId) return
      setError(
        caught instanceof Error ? caught.message : 'Retrieval query failed.',
      )
    } finally {
      if (requestRef.current === requestId) setBusy(false)
    }
  }

  if (!document) {
    return (
      <div className="learn-lab">
        <section className="learn-panel">
          <EmptyState title="No document selected.">
            Upload a document in Stage 1 to search it here. Retrieval is scoped
            to the current session document or the shared knowledge base.
          </EmptyState>
        </section>
      </div>
    )
  }

  if (!hasChunks) {
    return (
      <div className="learn-lab">
        <section className="learn-panel">
          <EmptyState title="This document has no active chunks yet.">
            Go back to Stage 2 and run chunking for{' '}
            {documentTitle || 'this document'} before searching it.
          </EmptyState>
        </section>
      </div>
    )
  }

  return (
    <div className="learn-lab">
      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3>Ask a question</h3>
            <p>
              Search the current document or the shared knowledge base. Only
              searches that really run are reported.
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
              onChange={(event) => changeQuery(event.target.value)}
              placeholder="What do you want to find?"
            />
          </label>
          <div className="studio__form-row">
            <label className="studio__field">
              <span>Search in</span>
              <select
                value={scope}
                onChange={(event) =>
                  changeScope(event.target.value as 'document' | 'corpus')
                }
              >
                <option value="document">
                  This document only — {documentTitle || 'current upload'}
                </option>
                <option value="corpus">
                  Shared knowledge base (demo corpus)
                  {!configuredAvailable ? ' — unavailable here' : ''}
                </option>
              </select>
            </label>
            <label className="studio__field studio__field--narrow">
              <span>Top results</span>
              <input
                type="number"
                min={1}
                max={20}
                value={k}
                onChange={(event) => changeK(event.target.value)}
              />
            </label>
          </div>
          <p className="studio__muted">
            {scope === 'document'
              ? hasSemanticEmbeddings
                ? `Searches only the active chunks of this document with semantic vector similarity using its stored ${embedding?.provider_label || embedding?.provider || ''} embedding model${embedding?.model ? ` (${embedding.model})` : ''}.`
                : 'Searches only the active chunks of this document with keyword matching (BM25). It is not embedded or vector-indexed here.'
              : configuredAvailable
                ? 'Searches the shared knowledge base with the configured retriever. Shared corpus documents are read-only reference material.'
                : 'No configured retriever is attached on this runtime, so the result will explain that it is unavailable.'}
          </p>
          <details className="studio__details learn-advanced">
            <summary>Advanced options: retrieval technique</summary>
            <label className="studio__field">
              <span>Technique</span>
              <select
                value={technique}
                onChange={(event) => changeTechnique(event.target.value)}
              >
                {TECHNIQUES.map((item) => (
                  <option value={item.value} key={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <p className="studio__muted">{techniqueDescription(technique)}</p>
            {scope === 'document' &&
            (technique === 'hybrid' || technique === 'advanced') ? (
              <p className="learn-note learn-note--warn">
                {hasSemanticEmbeddings
                  ? 'Over this document hybrid fusion combines one semantic (vector) ranked list with one keyword-ranked list.'
                  : 'Over this document there are no vectors involved, so hybrid fusion combines two keyword-ranked lists only.'}
              </p>
            ) : null}
          </details>
          <div className="learn-run-summary">
            <span>
              {scope === 'document'
                ? `Scoped to ${documentTitle || 'this document'}`
                : 'Shared knowledge base'}
            </span>
            <span>Top {Math.max(1, Math.min(20, Number(k) || 4))}</span>
            <span>
              {TECHNIQUES.find((item) => item.value === technique)?.label ||
                technique}
            </span>
          </div>
          <div className="studio__form-actions">
            <button
              type="submit"
              className="studio__button"
              disabled={busy || (scope === 'document' && !hasChunks)}
            >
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
            the selected scope.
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

