import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'

import { compareStudioEmbeddings, getStudioDocument } from '../../api/studio'
import type {
  StudioDocumentDetail,
  StudioEmbeddingCandidate,
  StudioEmbeddingCompare,
  StudioRagOverview,
  StudioUploadDocument,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import { formatNumber, humanizeKey } from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
} from './StudioUi'
import SaveExperimentForm from './SaveExperimentForm'

const FALLBACK_DIMENSIONS = [128, 384, 1536]
const MAX_SAMPLES = 8

interface EmbeddingLabProps {
  offline: StudioRagOverview['embeddings']['offline']
  live: StudioRagOverview['embeddings']['live']
  ollama: StudioRagOverview['embeddings']['ollama']
  document?: StudioUploadDocument
  documentTitle?: string
  dirty?: boolean
  onEmbeddingsPersisted?: (result: StudioEmbeddingCompare) => void
  onEmbeddingDirtyChange?: (dirty: boolean) => void
}

function providerTitle(provider: string): string {
  if (provider === 'fake') return 'Offline hash probe'
  if (provider === 'gemini') return 'Google Gemini'
  if (provider === 'ollama') return 'Local Ollama'
  return humanizeKey(provider)
}

function isOfflineProbe(candidate: StudioEmbeddingCandidate): boolean {
  return Boolean(candidate.offline_probe) || candidate.provider === 'fake'
}

function similarityWidth(value: number): number {
  const clamped = Math.max(-1, Math.min(1, Number.isFinite(value) ? value : 0))
  return Math.max(2, Math.min(100, ((clamped + 1) / 2) * 100))
}

function FullVectorValues({
  values,
  label,
}: {
  values: number[]
  label: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <details
      className="studio__details learn-vector-all"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>{label}</summary>
      {open ? (
        <div className="learn-vector-grid" aria-label={label}>
          {values.map((value, index) => (
            <span className="learn-vector-cell" key={index}>
              <em>{index}</em>
              <code>{value}</code>
            </span>
          ))}
        </div>
      ) : null}
    </details>
  )
}

function VectorBars({ values }: { values: number[] }) {
  return (
    <div className="learn-vector-bars">
      {values.map((value, index) => (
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
              style={{ width: `${Math.min(100, Math.abs(value) * 100)}%` }}
            />
          </div>
          <code>{value}</code>
        </div>
      ))}
    </div>
  )
}

function SimilarityList({
  candidate,
  texts,
}: {
  candidate: StudioEmbeddingCandidate
  texts: string[]
}) {
  const similarities = candidate.similarities ?? []
  if (!similarities.length) return null
  return (
    <div className="learn-similarities">
      <div className="learn-similarities__head">
        <strong>Query vs samples</strong>
        <span className="studio__muted">
          {candidate.top_match
            ? `Closest: sample ${candidate.top_match.index + 1} (${candidate.top_match.similarity.toFixed(3)})`
            : 'No similarity values'}
        </span>
      </div>
      {similarities.map((value, index) => {
        const sampleText = texts[index] ?? `Sample ${index + 1}`
        const isTop = candidate.top_match?.index === index
        return (
          <div
            className={classNames('learn-sim', isTop && 'learn-sim--top')}
            key={index}
          >
            <div className="learn-sim__label" title={sampleText}>
              <span>{isTop ? '★' : `${index + 1}.`}</span>
              {truncate(sampleText.replace(/\s+/g, ' '), 90)}
            </div>
            <div className="learn-sim__row">
              <div className="learn-sim__track">
                <span
                  className={classNames(
                    'learn-sim__fill',
                    value < 0 && 'learn-sim__fill--negative',
                  )}
                  style={{ width: `${similarityWidth(value)}%` }}
                />
              </div>
              <code className="learn-sim__value">{value.toFixed(3)}</code>
            </div>
          </div>
        )
      })}
      {similarities.length < texts.length ? (
        <p className="studio__muted">
          This provider compared the first {similarities.length} of{' '}
          {texts.length} sample(s) to keep live calls bounded.
        </p>
      ) : null}
    </div>
  )
}

export function CandidateCard({
  candidate,
  texts,
}: {
  candidate: StudioEmbeddingCandidate
  texts: string[]
}) {
  const offlineProbe = isOfflineProbe(candidate)
  const dimensionValues = candidate.vector_values ?? []
  const dimensionCount =
    candidate.dimensions || dimensionValues.length || candidate.vector_preview?.length || 0
  const barValues = (dimensionValues.length ? dimensionValues : candidate.vector_preview ?? []).slice(
    0,
    12,
  )
  const queryValues =
    candidate.query_vector_values ?? candidate.query_vector_preview ?? []
  const dimensionsLabel =
    dimensionCount > 0 ? `${formatNumber(dimensionCount)} dimensions` : 'Unavailable'
  const statusTone = candidate.available ? (offlineProbe ? 'info' : 'ok') : 'warn'
  const statusLabel = candidate.available
    ? offlineProbe
      ? 'Measured · hash probe'
      : 'Measured · live'
    : 'Unavailable'

  return (
    <article
      className={classNames(
        'learn-candidate',
        !candidate.available && 'learn-candidate--unavailable',
      )}
    >
      <header className="learn-candidate__head">
        <div>
          <p className="learn-kicker">Model candidate</p>
          <h4>{providerTitle(candidate.provider)}</h4>
          <p className="learn-candidate__model">
            {candidate.model || 'model not reported'}
            {offlineProbe ? ' · deterministic hash probe' : ' · semantic embeddings'}
          </p>
        </div>
        <StudioPill tone={statusTone}>{statusLabel}</StudioPill>
      </header>

      {!candidate.available ? (
        <p className="learn-note learn-note--warn">
          {candidate.reason || 'This provider is not available on this runtime.'}
        </p>
      ) : (
        <>
          <p
            className={classNames(
              'learn-note',
              offlineProbe ? 'learn-note--warn' : 'learn-note--info',
            )}
          >
            {offlineProbe
              ? 'This is a deterministic bag-of-words hash, not a semantic model. It tests vector plumbing, dimensions, and storage — similar words score higher, similar meanings do not.'
              : candidate.note || 'Real semantic embeddings returned by the selected model.'}
          </p>

          <dl className="learn-facts">
            <div>
              <dt>Vector size</dt>
              <dd>{dimensionsLabel}</dd>
            </div>
            <div>
              <dt>Storage per vector</dt>
              <dd>
                {candidate.vector_bytes_estimate !== undefined
                  ? `${formatNumber(candidate.vector_bytes_estimate)} bytes`
                  : '—'}
              </dd>
            </div>
            <div>
              <dt>Average similarity</dt>
              <dd>
                {candidate.avg_similarity !== undefined
                  ? candidate.avg_similarity.toFixed(3)
                  : '—'}
              </dd>
            </div>
          </dl>

          {barValues.length ? (
            <div className="learn-vector-panel">
              <div className="learn-vector-panel__head">
                <strong>Vector values</strong>
                <span className="studio__muted">
                  first {barValues.length} of {formatNumber(dimensionCount)} dimensions
                </span>
              </div>
              <VectorBars values={barValues} />
              {dimensionValues.length > barValues.length ? (
                <FullVectorValues
                  values={dimensionValues}
                  label={`Inspect all ${formatNumber(dimensionValues.length)} vector values`}
                />
              ) : null}
            </div>
          ) : null}

          {queryValues.length ? (
            <div className="learn-vector-panel">
              <div className="learn-vector-panel__head">
                <strong>Query vector</strong>
                <span className="studio__muted">
                  first {Math.min(8, queryValues.length)} of{' '}
                  {formatNumber(queryValues.length)} values
                </span>
              </div>
              <VectorBars values={queryValues.slice(0, 8)} />
              {queryValues.length > 8 ? (
                <FullVectorValues
                  values={queryValues}
                  label={`Inspect all ${formatNumber(queryValues.length)} query values`}
                />
              ) : null}
            </div>
          ) : null}

          <SimilarityList candidate={candidate} texts={texts} />
          <p className="studio__muted">
            {offlineProbe
              ? 'Cosine similarity compares vector direction: 1 means the same direction, -1 means opposite. With the offline hash probe, shared words are the only reason texts look similar.'
              : 'Cosine similarity compares vector direction: 1 means the same direction, -1 means opposite, and 0 means unrelated. Real embedding models place related meanings closer together.'}
          </p>

          <details className="studio__details">
            <summary>Technical measurements for this candidate</summary>
            <KeyValueList
              data={{
                provider: candidate.provider,
                model: candidate.model,
                dimensions: candidate.dimensions || null,
                samples_compared: candidate.sample_count ?? null,
                live: candidate.live,
                offline_probe: offlineProbe,
                total_latency_ms: candidate.latency_ms ?? null,
                document_latency_ms: candidate.document_latency_ms ?? null,
                query_latency_ms: candidate.query_latency_ms ?? null,
                vector_norm: candidate.vector_norm ?? null,
                storage_bytes_estimate: candidate.storage_bytes_estimate ?? null,
                note: candidate.note || '',
              }}
            />
          </details>
        </>
      )}
    </article>
  )
}

function chunkLabel(chunk: NonNullable<StudioDocumentDetail['chunks']>[number]): string {
  const page = chunk.page !== null && chunk.page !== undefined ? ` · p.${chunk.page}` : ''
  return `Chunk ${chunk.ordinal}${page}`
}

export default function EmbeddingLab({
  offline,
  live,
  ollama,
  document,
  documentTitle = '',
  dirty = false,
  onEmbeddingsPersisted,
  onEmbeddingDirtyChange,
}: EmbeddingLabProps) {
  const availableDimensions = useMemo(
    () =>
      offline.dimensions?.length ? offline.dimensions : FALLBACK_DIMENSIONS,
    [offline.dimensions],
  )
  const documentId = document?.document_id || ''
  const activeChunkCount = document?.chunk_count ?? 0
  const hasChunks = Boolean(documentId && activeChunkCount > 0)
  const documentLabel =
    document?.filename || document?.title || documentTitle || 'this document'
  const [dimensions, setDimensions] = useState<number[]>(() =>
    availableDimensions.slice(0, 1),
  )
  const [query, setQuery] = useState('vpn client installation')
  const [chunks, setChunks] = useState<
    NonNullable<StudioDocumentDetail['chunks']>
  >([])
  const [chunksBusy, setChunksBusy] = useState(hasChunks)
  const [chunksError, setChunksError] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [run, setRun] = useState<StudioEmbeddingCompare | null>(null)

  useEffect(() => {
    if (!documentId || !hasChunks) return
    let active = true
    getStudioDocument(documentId)
      .then((detail) => {
        if (active) setChunks(detail.chunks ?? [])
      })
      .catch((caught: unknown) => {
        if (!active) return
        setChunksError(
          caught instanceof Error
            ? caught.message
            : 'Unable to load active chunks.',
        )
      })
      .finally(() => {
        if (active) setChunksBusy(false)
      })
    return () => {
      active = false
    }
  }, [documentId, hasChunks])

  const visibleChunks = useMemo(() => chunks.slice(0, MAX_SAMPLES), [chunks])
  const chunkTexts = useMemo(
    () => visibleChunks.map((chunk) => chunk.content),
    [visibleChunks],
  )

  function resetRun(): void {
    setRun(null)
    setError('')
  }

  function toggleDimension(value: number): void {
    if (run) onEmbeddingDirtyChange?.(true)
    resetRun()
    setDimensions((current) =>
      current.includes(value)
        ? current.filter((dim) => dim !== value)
        : [...current, value],
    )
  }

  function changeQuery(value: string): void {
    if (run) resetRun()
    setQuery(value)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setError('')
    if (!documentId) {
      setError('Upload a document in Stage 1 first.')
      return
    }
    if (!hasChunks) {
      setError('Run Stage 2 chunking for this document first.')
      return
    }
    if (!dimensions.length) {
      setError('Select at least one vector size.')
      return
    }
    if (dimensions.length > 5) {
      setError('Select at most five vector sizes.')
      return
    }
    setBusy(true)
    try {
      const result = await compareStudioEmbeddings({
        document_id: documentId,
        query: query.trim() || undefined,
        dimensions,
      })
      setRun(result)
      if (result.persisted) {
        onEmbeddingDirtyChange?.(false)
        onEmbeddingsPersisted?.(result)
      }
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'Embedding comparison failed.',
      )
    } finally {
      setBusy(false)
    }
  }

  if (!document) {
    return (
      <div className="learn-lab">
        <section className="learn-panel">
          <EmptyState title="No document selected.">
            Upload a document in Stage 1 to generate embeddings from its
            chunks. Embeddings always describe the current session document.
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
            {documentLabel}. Embeddings are generated from the active chunks of
            this document.
          </EmptyState>
        </section>
      </div>
    )
  }

  return (
    <div className="learn-lab">
      {dirty ? (
        <div className="learn-note learn-note--warn" role="status">
          <strong>Embedding settings changed</strong>
          <p>
            Generate embeddings again to refresh this document&apos;s session
            vectors. Vector storage waits for the updated embeddings.
          </p>
        </div>
      ) : null}

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3>Embed {documentLabel}</h3>
            <p>
              These are the active chunks saved in Stage 2. Up to {MAX_SAMPLES}{' '}
              chunks are embedded and kept as session vectors for this
              document only.
            </p>
          </div>
        </header>
        {chunksBusy ? (
          <div className="studio__loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Loading active chunks…
          </div>
        ) : null}
        {chunksError ? (
          <InlineError
            message={chunksError}
            onRetry={() => {
              setChunksError('')
              setChunksBusy(true)
              getStudioDocument(documentId)
                .then((detail) => setChunks(detail.chunks ?? []))
                .catch((caught: unknown) =>
                  setChunksError(
                    caught instanceof Error
                      ? caught.message
                      : 'Unable to load active chunks.',
                  ),
                )
                .finally(() => setChunksBusy(false))
            }}
          />
        ) : null}
        {visibleChunks.length ? (
          <div className="learn-embed-chunk-grid" role="list">
            {visibleChunks.map((chunk) => (
              <article className="learn-embed-chunk" role="listitem" key={chunk.chunk_id}>
                <header>
                  <strong>{chunkLabel(chunk)}</strong>
                  <span className="studio__muted">
                    {formatNumber(chunk.char_count)} chars
                  </span>
                </header>
                <p>
                  {truncate(chunk.content, 180)}
                  {chunk.content_truncated ? '…' : ''}
                </p>
              </article>
            ))}
          </div>
        ) : !chunksBusy && !chunksError ? (
          <EmptyState title="No active chunks were returned.">
            Run Stage 2 chunking again for this document.
          </EmptyState>
        ) : null}
        {chunks.length > visibleChunks.length ? (
          <p className="studio__muted">
            Showing the first {visibleChunks.length} of {formatNumber(chunks.length)}{' '}
            active chunks; embeddings use the same first {MAX_SAMPLES}.
          </p>
        ) : null}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">2</span>
          <div>
            <h3>Choose vector size and query</h3>
            <p>
              The offline hash probe is always available. Gemini and local
              Ollama return real semantic vectors when reachable.
            </p>
          </div>
        </header>
        <div className="learn-chip-row">
          <span className="learn-chip learn-chip--info">
            Offline hash probe · {offline.model}
          </span>
          <span className={classNames('learn-chip', live.available && 'learn-chip--ok')}>
            Google Gemini · {live.available ? 'Ready' : 'Unavailable'}
          </span>
          <span
            className={classNames('learn-chip', ollama.available && 'learn-chip--ok')}
          >
            Local Ollama ·{' '}
            {ollama.available ? 'Ready' : ollama.configured ? 'Unavailable' : 'Not configured'}
          </span>
        </div>
        <p className="studio__muted">
          {!live.available && live.reason
            ? live.reason
            : !ollama.available && ollama.reason
              ? ollama.reason
              : 'Every reachable provider is measured in one run; scores are only comparable within a provider.'}
        </p>
        <div className="studio__field">
          <span>Vector sizes to compare</span>
          <div className="studio__checks">
            {availableDimensions.map((dim) => (
              <label className="studio__check" key={dim}>
                <input
                  type="checkbox"
                  checked={dimensions.includes(dim)}
                  onChange={() => toggleDimension(dim)}
                />
                <span>{dim} dimensions</span>
              </label>
            ))}
          </div>
        </div>
        <label className="studio__field">
          <span>Compare against this query</span>
          <input
            type="text"
            value={query}
            maxLength={8000}
            onChange={(event) => changeQuery(event.target.value)}
            placeholder="What do you want to compare the chunks with?"
          />
        </label>
        <form onSubmit={(event) => void handleSubmit(event)}>
          <div className="learn-run-summary">
            <span>{activeChunkCount} active chunk(s)</span>
            <span>{Math.min(activeChunkCount, MAX_SAMPLES)} to embed</span>
            <span>
              {dimensions.length
                ? dimensions.map((dim) => `${dim} dims`).join(', ')
                : 'No vector size selected'}
            </span>
          </div>
          <div className="studio__form-actions">
            <button
              type="submit"
              className="studio__button"
              disabled={busy || !dimensions.length || !visibleChunks.length}
            >
              {busy ? 'Generating embeddings…' : 'Generate & compare embeddings'}
            </button>
          </div>
        </form>
        {error ? <InlineError message={error} /> : null}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">3</span>
          <div>
            <h3>Inspect vectors & similarity</h3>
            <p>
              Compare the real returned dimensions, values, and cosine
              similarity for this document.
            </p>
          </div>
        </header>
        {!run ? (
          <EmptyState title="No embeddings generated yet.">
            Choose a vector size and query, then select “Generate &amp; compare
            embeddings” to see real vector values and similarity scores.
          </EmptyState>
        ) : (
          <>
            <div className="learn-result-head">
              <div>
                <p className="learn-kicker">Actual result</p>
                <h4>
                  {documentLabel} · {run.sample_count} chunk(s) embedded
                </h4>
              </div>
              <p className="studio__muted">Query: “{run.query}”</p>
            </div>
            {run.persisted ? (
              <div className="learn-note learn-note--info" role="status">
                <strong>Session vectors saved for this document</strong>
                <p>
                  {formatNumber(run.persisted.vector_count)} vector(s) are held
                  in this session only. Shared FAISS and pgvector are not
                  modified. Continue to Stage 4 to inspect them.
                </p>
              </div>
            ) : null}
            <p className="learn-note learn-note--info">{run.note}</p>
            <div className="learn-candidate-grid">
              {run.candidates.map((candidate, index) => (
                <CandidateCard
                  key={`${candidate.provider}-${candidate.model}-${candidate.dimensions}-${index}`}
                  candidate={candidate}
                  texts={chunkTexts}
                />
              ))}
            </div>
            <p className="studio__muted">
              {run.vector_preview_note} Similarity numbers are only comparable
              within one model; do not compare scores across different
              providers.
            </p>
            <details className="studio__details">
              <summary>Technical embedding details</summary>
              <KeyValueList
                data={{
                  source: run.source,
                  sample_count: run.sample_count,
                  query: run.query,
                  vector_count: run.vector_count ?? null,
                  process_local: run.process_local,
                  tokenization_available: run.tokenization.available,
                  tokenization_reason: run.tokenization.reason,
                  settings: run.settings,
                }}
              />
            </details>
            <details className="studio__details">
              <summary>Save this embedding experiment</summary>
              <SaveExperimentForm
                kind="embedding"
                documentId={documentId}
                documentTitle={documentTitle || documentLabel}
                defaultName={`Embedding · ${dimensions.join(', ')} dims`}
                config={{
                  embedding: {
                    document_id: documentId,
                    dimensions,
                    provider_models: run.candidates.map(
                      (candidate) => `${candidate.provider}:${candidate.model}`,
                    ),
                  },
                }}
                metrics={{
                  chunks: run.sample_count,
                  candidates: run.candidates.filter(
                    (candidate) => candidate.available,
                  ).length,
                  vectors: run.persisted?.vector_count ?? 0,
                  top_similarity:
                    run.candidates.find((candidate) => candidate.available)
                      ?.top_match?.similarity ?? null,
                }}
              />
            </details>
          </>
        )}
      </section>
    </div>
  )
}

