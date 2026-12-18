import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'

import { compareStudioEmbeddings, getStudioDocument } from '../../api/studio'
import type {
  StudioDocumentDetail,
  StudioEmbeddingCandidate,
  StudioEmbeddingRequest,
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
  uploads: StudioUploadDocument[]
  defaultDocumentId?: string
}

interface EmbeddingRun {
  result: Awaited<ReturnType<typeof compareStudioEmbeddings>>
  texts: string[]
  originLabel: string
  documentId: string
  documentTitle: string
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

export default function EmbeddingLab({
  offline,
  live,
  ollama,
  uploads,
  defaultDocumentId = '',
}: EmbeddingLabProps) {
  const availableDimensions = useMemo(
    () =>
      offline.dimensions?.length ? offline.dimensions : FALLBACK_DIMENSIONS,
    [offline.dimensions],
  )
  const [mode, setMode] = useState<'texts' | 'chunks'>('texts')
  const [sampleText, setSampleText] = useState(
    'How do I install the VPN client?\nReset my VPN password\nConfigure split tunneling on macOS',
  )
  const [query, setQuery] = useState('vpn client installation')
  const [dimensions, setDimensions] = useState<number[]>(() =>
    availableDimensions.slice(0, 2),
  )
  const initialDocumentId =
    defaultDocumentId && uploads.some((item) => item.document_id === defaultDocumentId)
      ? defaultDocumentId
      : uploads[0]?.document_id || ''
  const [documentId, setDocumentId] = useState(initialDocumentId)
  const [documentDetail, setDocumentDetail] = useState<StudioDocumentDetail | null>(null)
  const [documentBusy, setDocumentBusy] = useState(false)
  const [documentError, setDocumentError] = useState('')
  const [selectedChunkIds, setSelectedChunkIds] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [run, setRun] = useState<EmbeddingRun | null>(null)

  const activeDocumentId = uploads.some(
    (item) => item.document_id === documentId,
  )
    ? documentId
    : uploads[0]?.document_id || ''

  useEffect(() => {
    if (mode !== 'chunks' || !activeDocumentId) return
    let active = true
    async function loadDocument(): Promise<void> {
      setDocumentBusy(true)
      setDocumentError('')
      setDocumentDetail(null)
      setSelectedChunkIds([])
      try {
        const detail = await getStudioDocument(activeDocumentId, 4000)
        if (!active) return
        setDocumentDetail(detail)
        const firstChunk = detail.chunks?.[0]
        if (firstChunk) setSelectedChunkIds([firstChunk.chunk_id])
      } catch (caught) {
        if (!active) return
        setDocumentError(
          caught instanceof Error
            ? caught.message
            : 'Unable to load document chunks.',
        )
      } finally {
        if (active) setDocumentBusy(false)
      }
    }
    void loadDocument()
    return () => {
      active = false
    }
  }, [mode, activeDocumentId])

  const chunks = useMemo(
    () => documentDetail?.chunks ?? [],
    [documentDetail],
  )
  const selectedChunks = useMemo(
    () =>
      chunks.filter((chunk) => selectedChunkIds.includes(chunk.chunk_id)),
    [chunks, selectedChunkIds],
  )

  function toggleDimension(value: number): void {
    setDimensions((current) =>
      current.includes(value)
        ? current.filter((dim) => dim !== value)
        : [...current, value],
    )
  }

  function toggleChunk(chunkId: string): void {
    setError('')
    setSelectedChunkIds((current) => {
      if (current.includes(chunkId)) {
        return current.filter((value) => value !== chunkId)
      }
      if (current.length >= MAX_SAMPLES) {
        setError(`You can embed at most ${MAX_SAMPLES} chunks at once.`)
        return current
      }
      return [...current, chunkId]
    })
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setError('')
    if (!dimensions.length) {
      setError('Select at least one vector size.')
      return
    }
    let texts: string[] = []
    let originLabel = 'My text samples'
    if (mode === 'chunks') {
      if (!activeDocumentId) {
        setError('Choose one of your uploaded documents first.')
        return
      }
      texts = selectedChunks.map((chunk) => chunk.content)
      if (!texts.length) {
        setError('Select at least one chunk to embed.')
        return
      }
      originLabel = `Chunks from ${documentDetail?.original.filename || 'my upload'}`
    } else {
      texts = sampleText
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
      if (!texts.length) {
        setError('Write at least one sample line to embed.')
        return
      }
      if (texts.length > MAX_SAMPLES) {
        setError(`Use at most ${MAX_SAMPLES} sample lines.`)
        return
      }
    }
    if (!texts.every((text) => text.length <= 8000)) {
      setError('Each sample must be at most 8,000 characters.')
      return
    }
    const payload: StudioEmbeddingRequest = {
      texts,
      query: query.trim() || undefined,
      dimensions,
    }
    setBusy(true)
    try {
      const result = await compareStudioEmbeddings(payload)
      const activeUpload =
        mode === 'chunks'
          ? uploads.find((item) => item.document_id === activeDocumentId)
          : uploads.find((item) => item.document_id === initialDocumentId)
      setRun({
        result,
        texts,
        originLabel,
        documentId: activeUpload?.document_id || '',
        documentTitle: activeUpload?.filename || originLabel,
      })
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : 'Embedding comparison failed.',
      )
    } finally {
      setBusy(false)
    }
  }

  const offlineReady = offline.available
  const liveLabel = live.available ? 'Ready' : 'Unavailable'
  const ollamaLabel = ollama.available
    ? 'Ready'
    : ollama.configured
      ? 'Unavailable'
      : 'Not configured'

  return (
    <div className="learn-lab">
      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3>Choose models</h3>
            <p>
              Every reachable model is included automatically when you generate.
              Offline hash probes are limited to hashing; Gemini and local
              Ollama return real semantic vectors when available.
            </p>
          </div>
        </header>
        <div className="learn-status-grid">
          <article
            className={classNames(
              'learn-status-card',
              offlineReady ? 'learn-status-card--info' : 'learn-status-card--warn',
            )}
          >
            <header className="learn-status-card__head">
              <strong>Offline hash probe</strong>
              <StudioPill tone={offlineReady ? 'info' : 'warn'}>
                {offlineReady ? 'Always ready' : 'Unavailable'}
              </StudioPill>
            </header>
            <p>
              {offline.note ||
                'Deterministic hashed vectors for plumbing checks, not meaning.'}
            </p>
            <span className="studio__muted">
              {offline.model}
              {offline.dimensions?.length
                ? ` · ${offline.dimensions.join(', ')} dimensions`
                : ''}
            </span>
          </article>
          <article
            className={classNames(
              'learn-status-card',
              live.available ? 'learn-status-card--ok' : 'learn-status-card--warn',
            )}
          >
            <header className="learn-status-card__head">
              <strong>Google Gemini</strong>
              <StudioPill tone={live.available ? 'ok' : 'warn'}>
                {liveLabel}
              </StudioPill>
            </header>
            <p>
              {live.available
                ? `Live calls are enabled for ${live.model}. Included automatically when you generate.`
                : live.reason ||
                  'Live provider calls are not enabled on this runtime.'}
            </p>
            <span className="studio__muted">
              Included automatically · real semantic embeddings
            </span>
          </article>
          <article
            className={classNames(
              'learn-status-card',
              ollama.available
                ? 'learn-status-card--ok'
                : ollama.configured
                  ? 'learn-status-card--warn'
                  : 'learn-status-card--muted',
            )}
          >
            <header className="learn-status-card__head">
              <strong>Local Ollama</strong>
              <StudioPill tone={ollama.available ? 'ok' : 'warn'}>
                {ollamaLabel}
              </StudioPill>
            </header>
            <p>
              {ollama.available
                ? `${ollama.model} is running on this machine. Included automatically when you generate.`
                : ollama.reason ||
                  'Set OLLAMA_EMBEDDING_MODEL on the server to enable local semantic embeddings.'}
            </p>
            <span className="studio__muted">
              {ollama.model
                ? `${ollama.model} · runs locally over HTTP`
                : 'No API key needed once a local model is configured'}
            </span>
          </article>
        </div>
        <label className="studio__field studio__field--narrow">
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
        </label>
        <p className="studio__muted">
          Each selected size adds an offline hash probe candidate. Smaller
          vectors use less storage; larger vectors can preserve more detail.
        </p>
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">2</span>
          <div>
            <h3>Select text or chunks</h3>
            <p>
              Write a few short samples, or pick real chunks from a document you
              uploaded in this session.
            </p>
          </div>
        </header>
        <div className="learn-tabs" role="radiogroup" aria-label="Embedding input source">
          <button
            type="button"
            role="radio"
            aria-checked={mode === 'texts'}
            className={classNames('learn-tab', mode === 'texts' && 'learn-tab--active')}
            onClick={() => setMode('texts')}
          >
            Type samples
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={mode === 'chunks'}
            className={classNames('learn-tab', mode === 'chunks' && 'learn-tab--active')}
            onClick={() => setMode('chunks')}
          >
            Use my document chunks
          </button>
        </div>

        {mode === 'texts' ? (
          <label className="studio__field">
            <span>Sample texts (one per line, up to {MAX_SAMPLES})</span>
            <textarea
              rows={4}
              value={sampleText}
              onChange={(event) => setSampleText(event.target.value)}
            />
          </label>
        ) : (
          <div className="learn-stack">
            {!uploads.length ? (
              <EmptyState title="No uploaded documents yet.">
                Go to the Upload step and add a document, or switch back to
                “Type samples”.
              </EmptyState>
            ) : (
              <>
                <label className="studio__field studio__field--narrow">
                  <span>Uploaded document</span>
                  <select
                    value={activeDocumentId}
                    onChange={(event) => setDocumentId(event.target.value)}
                  >
                    <option value="">Select a document…</option>
                    {uploads.map((item) => (
                      <option value={item.document_id} key={item.document_id}>
                        {item.filename || item.title || 'Uploaded document'}
                      </option>
                    ))}
                  </select>
                </label>
                {documentBusy ? (
                  <div className="studio__loading" role="status">
                    <span className="spinner" aria-hidden="true" />
                    Loading stored chunks…
                  </div>
                ) : null}
                {documentError ? (
                  <InlineError message={documentError} />
                ) : null}
                {documentDetail && chunks.length ? (
                  <>
                    <div className="learn-pick-grid" role="group" aria-label="Stored chunks">
                      {chunks.map((chunk) => {
                        const active = selectedChunkIds.includes(chunk.chunk_id)
                        return (
                          <button
                            type="button"
                            key={chunk.chunk_id}
                            className={classNames(
                              'learn-pick',
                              active && 'learn-pick--active',
                            )}
                            aria-pressed={active}
                            onClick={() => toggleChunk(chunk.chunk_id)}
                          >
                            <span className="learn-pick__head">
                              <strong>Chunk {chunk.ordinal}</strong>
                              <span className="learn-pick__meta">
                                {formatNumber(chunk.char_count)} chars
                                {chunk.page !== null ? ` · p.${chunk.page}` : ''}
                              </span>
                            </span>
                            <span className="learn-pick__section">
                              {chunk.section || 'Document'}
                            </span>
                            <span className="learn-pick__preview">
                              {truncate(chunk.content, 110)}
                              {chunk.content_truncated ? '…' : ''}
                            </span>
                          </button>
                        )
                      })}
                    </div>
                    <p className="studio__muted">
                      Selected {selectedChunks.length} of {chunks.length} stored
                      chunk(s). Up to {MAX_SAMPLES} chunks can be compared at once.
                    </p>
                  </>
                ) : null}
                {documentDetail && !chunks.length && !documentBusy ? (
                  <EmptyState title="This document has no stored chunks.">
                    Uploaded documents are chunked automatically during upload.
                  </EmptyState>
                ) : null}
              </>
            )}
          </div>
        )}

        <label className="studio__field">
          <span>Compare against this query</span>
          <input
            type="text"
            value={query}
            maxLength={8000}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="What do you want to compare the samples with?"
          />
        </label>

        <form onSubmit={(event) => void handleSubmit(event)}>
          <div className="learn-run-summary">
            <span>{mode === 'chunks' ? 'Stored chunks' : 'Typed samples'}</span>
            <span>
              {mode === 'chunks'
                ? `${selectedChunks.length} selected`
                : `${sampleText.split('\n').filter((line) => line.trim()).length} lines`}
            </span>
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
              disabled={
                busy ||
                !dimensions.length ||
                (mode === 'chunks'
                  ? !selectedChunks.length
                  : !sampleText.trim())
              }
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
              Compare the real returned dimensions, values, and cosine similarity
              across every available model.
            </p>
          </div>
        </header>
        {!run ? (
          <EmptyState title="No embeddings generated yet.">
            Choose your input and select “Generate & compare embeddings” to see
            real vector values and similarity scores.
          </EmptyState>
        ) : (
          <>
            <div className="learn-result-head">
              <div>
                <p className="learn-kicker">Actual result</p>
                <h4>
                  {run.originLabel} · {run.result.sample_count} sample(s)
                </h4>
              </div>
              <p className="studio__muted">
                Query: “{run.result.query}”
              </p>
            </div>
            <p className="learn-note learn-note--info">
              {run.result.note}
            </p>
            <div className="learn-candidate-grid">
              {run.result.candidates.map((candidate, index) => (
                <CandidateCard
                  key={`${candidate.provider}-${candidate.model}-${candidate.dimensions}-${index}`}
                  candidate={candidate}
                  texts={run.texts}
                />
              ))}
            </div>
            <p className="studio__muted">
              {run.result.vector_preview_note} Similarity numbers are only
              comparable within one model; do not compare scores across
              different providers.
            </p>
            <details className="studio__details">
              <summary>Technical embedding details</summary>
              <KeyValueList
                data={{
                  source: run.result.source,
                  sample_count: run.result.sample_count,
                  query: run.result.query,
                  process_local: run.result.process_local,
                  tokenization_available: run.result.tokenization.available,
                  tokenization_reason: run.result.tokenization.reason,
                  settings: run.result.settings,
                }}
              />
            </details>
            <details className="studio__details">
              <summary>Save this embedding experiment</summary>
              <SaveExperimentForm
                kind="embedding"
                documentId={run.documentId}
                documentTitle={run.documentTitle}
                defaultName={`Embedding · ${dimensions.join(', ')} dims`}
                config={{
                  embedding: {
                    mode,
                    dimensions,
                    provider_models: run.result.candidates.map(
                      (candidate) => `${candidate.provider}:${candidate.model}`,
                    ),
                  },
                }}
                metrics={{
                  samples: run.result.sample_count,
                  candidates: run.result.candidates.filter(
                    (candidate) => candidate.available,
                  ).length,
                  top_similarity:
                    run.result.candidates.find((candidate) => candidate.available)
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
