import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import {
  compareStudioEmbeddingModels,
  generateStudioEmbeddings,
  getStudioDocument,
  getStudioEmbeddingModels,
  getStudioOllamaPull,
  getStudioTokenRepresentations,
  getStudioVectorStore,
  runStudioEmbeddingInfluence,
  runStudioEmbeddingSimilarity,
  startStudioOllamaPull,
  testStudioEmbeddingModel,
  tokenizeStudioEmbeddingText,
} from '../../api/studio'
import type {
  StudioDocumentDetail,
  StudioEmbeddingCandidate,
  StudioEmbeddingChunkResult,
  StudioEmbeddingCompare,
  StudioEmbeddingGenerateResponse,
  StudioEmbeddingInfluence,
  StudioEmbeddingModel,
  StudioEmbeddingModelComparison,
  StudioEmbeddingModelsResponse,
  StudioEmbeddingSimilarity,
  StudioEmbeddingToken,
  StudioModelExplanation,
  StudioOllamaPullJob,
  StudioOllamaSuggestion,
  StudioRagOverview,
  StudioTokenization,
  StudioTokenRepresentation,
  StudioUploadDocument,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import {
  OFFLINE_HASHING_ENABLED,
  VISUAL_LEARNING_ENABLED,
} from '../../lib/features'
import { formatNumber, humanizeKey } from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
} from './StudioUi'
import SaveExperimentForm from './SaveExperimentForm'
import { ProviderAvailabilityList } from './EmbeddingProviderStatus'
import EmbeddingConcept from './learning/EmbeddingConcept'
import { preferredModelId } from './embeddingModelSelection'
import { restoredEmbeddings } from './ragStageRestore'
import type { RestoredEmbeddingSummary } from './ragStageRestore'

const MAX_INFLUENCE_WORDS = 24
const EMBEDDING_TEXT_LIMIT = 8000
const EMPTY_MODELS: StudioEmbeddingModel[] = []
const PIPELINE_STAGES: Array<{ id: string; label: string }> = [
  { id: 'text', label: 'Original text' },
  { id: 'tokens', label: 'Tokens' },
  { id: 'process', label: 'Processing (illustration)' },
  { id: 'pooling', label: 'Pooling (illustration)' },
  { id: 'vector', label: 'Final embedding vector' },
]
const DEFAULT_SENTENCES = [
  'How do I install the VPN client?',
  'Steps to set up VPN software.',
  'What is the weather today?',
]

interface EmbeddingLabProps {
  offline: StudioRagOverview['embeddings']['offline']
  live: StudioRagOverview['embeddings']['live']
  ollama: StudioRagOverview['embeddings']['ollama']
  document?: StudioUploadDocument
  documentTitle?: string
  storageDimensions?: number
  dirty?: boolean
  onEmbeddingsPersisted?: (
    result: StudioEmbeddingCompare | StudioEmbeddingGenerateResponse,
  ) => void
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

function similarityInterpretation(value: number): string {
  // Illustrative heuristic only; there are no universal cosine cutoffs.
  if (value >= 0.8) return 'very similar direction'
  if (value >= 0.5) return 'related direction'
  if (value >= 0) return 'weak or orthogonal relationship'
  return 'opposite direction'
}

function FullVectorValues({
  values,
  label,
}: {
  values: number[]
  label: string
}) {
  const [open, setOpen] = useState(false)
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
    <details
      className="studio__details learn-vector-all"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>{label}</summary>
      {open ? (
        <div className="learn-vector-inspector">
          <input
            type="search"
            className="learn-vector-search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search dimensions by index or value…"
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

function EmbeddingBars({
  values,
  limit = 12,
}: {
  values: number[]
  limit?: number
}) {
  const shown = values.slice(0, limit)
  const peak = Math.max(...shown.map((value) => Math.abs(value)), 0.0001)
  return (
    <div className="embed-vector-bars">
      {shown.map((value, index) => (
        <div
          className="embed-vector-bar"
          key={index}
          title={`Dimension ${index}: ${value}`}
        >
          <span className="embed-vector-bar__index">{index}</span>
          <div className="embed-vector-bar__track">
            <span
              className={classNames(
                'embed-vector-bar__fill',
                value < 0 && 'embed-vector-bar__fill--negative',
              )}
              style={{ width: `${Math.min(100, (Math.abs(value) / peak) * 100)}%` }}
            />
          </div>
          <code>{value.toFixed(6)}</code>
        </div>
      ))}
    </div>
  )
}

// Mirrors FAKE_DIMENSIONS in support_agent/rag/embedding_lab.py.
const HASH_DIMENSIONS = [64, 128, 256, 384, 768, 1536]

function OfflineHashingLab({ dimensions }: { dimensions: number[] }) {
  const options = useMemo(() => {
    const merged = new Set<number>([...HASH_DIMENSIONS, ...dimensions])
    return Array.from(merged)
      .filter((value) => Number.isFinite(value) && value > 0)
      .sort((left, right) => left - right)
  }, [dimensions])
  const [text, setText] = useState(
    'Install the VPN client, then reset the saved profile.',
  )
  const [hashDimensions, setHashDimensions] = useState(
    options.includes(128) ? 128 : options[0],
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [comparison, setComparison] =
    useState<StudioEmbeddingModelComparison | null>(null)

  const vector = comparison?.results[0]?.vector_values ?? []
  const nonzero = vector
    .map((value, index) => ({ index, value }))
    .filter((item) => item.value !== 0)

  async function handleHash(): Promise<void> {
    if (!text.trim()) {
      setError('Enter some text to hash.')
      return
    }
    setBusy(true)
    setError('')
    setComparison(null)
    try {
      const result = await compareStudioEmbeddingModels({
        text: text.trim(),
        models: [
          {
            provider: 'fake',
            model: 'fake-hash-v1',
            dimensions: hashDimensions,
          },
        ],
      })
      setComparison(result)
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : 'The offline hash vector could not be generated.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="learn-panel learn-hash-lab">
      <header className="learn-panel__head">
        <span className="learn-step-badge">#</span>
        <div>
          <h3>Offline Hashing – Learn How Text Becomes Numbers</h3>
          <p>
            A hands-on look at how words can be turned into a fixed list of
            numbers without any model weights or network calls.
          </p>
        </div>
      </header>

      <div className="learn-note learn-note--warn">
        <strong>This is not a semantic embedding</strong>
        <p>
          Hashing maps surface features such as words and word pairs into
          positions. Texts that share words land in similar places, but texts
          with the same meaning and no shared words do not. Use it to learn and
          test plumbing, not to judge meaning.
        </p>
      </div>

      <details className="studio__details">
        <summary>How the offline hash works</summary>
        <ol className="learn-hash-steps">
          <li>
            <strong>Text features</strong>
            <p>
              The text is lowercased and split into word runs. Each word and
              each adjacent pair of words becomes a feature.
            </p>
          </li>
          <li>
            <strong>Hash each feature</strong>
            <p>
              Each feature is hashed deterministically. The hash decides a
              position in the vector and a positive or negative sign.
            </p>
          </li>
          <li>
            <strong>Map into positions</strong>
            <p>
              Signed counts are added into those positions. Collisions are
              possible: different features can land in the same position.
            </p>
          </li>
          <li>
            <strong>Normalize</strong>
            <p>
              The vector is scaled to unit length so its direction can be
              compared with cosine similarity.
            </p>
          </li>
          <li>
            <strong>Why it is deterministic</strong>
            <p>
              The same text and dimension count always produce the same hash
              positions and therefore the same vector. No sampling or model
              weights are involved.
            </p>
          </li>
          <li>
            <strong>Why it is useful</strong>
            <p>
              It works offline, needs no credentials, and exercises vector
              generation, storage, similarity, and retrieval code paths with
              honest, inspectable numbers.
            </p>
          </li>
        </ol>
      </details>

      <div className="studio__form-row">
        <label className="studio__field studio__field--narrow">
          <span>Vector size</span>
          <select
            value={String(hashDimensions)}
            onChange={(event) => {
              setHashDimensions(Number(event.target.value))
              setComparison(null)
            }}
          >
            {options.map((value) => (
              <option value={String(value)} key={value}>
                {formatNumber(value)} dimensions
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="studio__field">
        <span>Text to hash</span>
        <textarea
          rows={3}
          value={text}
          maxLength={8000}
          onChange={(event) => {
            setText(event.target.value)
            setComparison(null)
          }}
          placeholder="Type a sentence to see it become a hash vector…"
        />
      </label>
      <div className="studio__form-actions">
        <button
          type="button"
          className="studio__button"
          onClick={() => void handleHash()}
          disabled={busy || !text.trim()}
        >
          {busy ? 'Hashing text…' : 'Hash this text'}
        </button>
      </div>
      {error ? <InlineError message={error} /> : null}

      {vector.length ? (
        <>
          <div className="learn-result-head">
            <div>
              <p className="learn-kicker">Actual output</p>
              <h4>
                {formatNumber(vector.length)} dimensions ·{' '}
                {formatNumber(nonzero.length)} non-zero positions
              </h4>
            </div>
            <p className="studio__muted">
              {formatNumber(comparison?.results[0]?.dimensions ?? vector.length)}{' '}
              dims · {comparison?.results[0]?.latency_ms?.toFixed(1) ?? '—'} ms ·
              norm {comparison?.results[0]?.vector_norm?.toFixed(4) ?? '—'}
            </p>
          </div>
          <EmbeddingBars values={vector} limit={16} />
          <FullVectorValues
            values={vector}
            label={`Inspect all ${formatNumber(vector.length)} hash dimensions`}
          />
          <details className="studio__details">
            <summary>Non-zero positions in this vector</summary>
            <div className="learn-chip-row">
              {nonzero.slice(0, 48).map((item) => (
                <span className="learn-chip" key={item.index}>
                  #{item.index} = {item.value.toFixed(4)}
                </span>
              ))}
            </div>
            {nonzero.length > 48 ? (
              <p className="studio__muted">
                Showing 48 of {formatNumber(nonzero.length)} non-zero
                positions.
              </p>
            ) : null}
            <p className="studio__muted">
              These positions come from the actual returned vector after
              normalization. The raw signed counts before normalization are not
              returned.
            </p>
          </details>
          <p className="studio__muted">
            Try changing one word: the hashed features change, so some
            positions and values change too. Try the same text twice: the
            output is identical.
          </p>
        </>
      ) : (
        <EmptyState title="No hash vector yet.">
          Enter text and choose “Hash this text” to inspect the actual output.
        </EmptyState>
      )}
    </section>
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

function fullChunkContent(
  chunk: NonNullable<StudioDocumentDetail['chunks']>[number] | undefined,
): string {
  if (!chunk) return ''
  return chunk.content_full || chunk.content
}

function defaultDimensionInput(
  model?: StudioEmbeddingModel,
  storageDimensions?: number,
): string {
  if (!model) return ''
  if (model.provider === 'ollama' || model.provider === 'sentence_transformers') {
    return ''
  }
  if (model.provider === 'fake') return '128'
  if (model.provider === 'gemini') {
    if (storageDimensions && Number.isFinite(storageDimensions)) {
      return String(storageDimensions)
    }
    return model.dimensions ? String(model.dimensions) : '1536'
  }
  if (model.provider === 'openai_compat') {
    return storageDimensions ? String(storageDimensions) : ''
  }
  if (model.dimensions) return String(model.dimensions)
  return ''
}

function parseDimension(value: string): number | undefined {
  const trimmed = value.trim()
  if (!trimmed) return undefined
  const parsed = Number(trimmed)
  return Number.isFinite(parsed) && parsed > 0 ? Math.trunc(parsed) : undefined
}

function extractWords(text: string): string[] {
  const words = text.match(/[A-Za-z0-9][A-Za-z0-9'-]*/g) ?? []
  const unique: string[] = []
  for (const word of words) {
    if (!unique.includes(word)) unique.push(word)
    if (unique.length >= MAX_INFLUENCE_WORDS) break
  }
  return unique
}

function explanationText(
  stage: string,
  explanation: StudioModelExplanation | undefined,
  tokenization: StudioTokenization | null,
  vector: StudioEmbeddingChunkResult | undefined,
): string {
  if (stage === 'text') {
    return 'Everything starts with the selected chunk. The embedding model and the token experiments both use the same input shown on the left; chunks longer than 8,000 characters are capped at the 8,000-character provider budget.'
  }
  if (stage === 'tokens') {
    if (tokenization?.available) {
      return `This model produced ${tokenization.token_count ?? tokenization.tokens.length} tokens with ${tokenization.tokenizer}. Words can split into multiple subword tokens because the tokenizer breaks unfamiliar or rare strings into smaller pieces it knows.`
    }
    return (
      tokenization?.reason ||
      'Token boundaries are not available from this provider. Nothing is fabricated here.'
    )
  }
  if (stage === 'process') {
    const parts = [explanation?.architecture, explanation?.processing].filter(Boolean)
    return `Illustration, not an observation: ${
      parts.join(' ') ||
      'the model encodes tokens into contextual numerical representations. The provider exposes only the final vector unless stated otherwise.'
    }`
  }
  if (stage === 'pooling') {
    return `Illustration, not an observation: ${
      explanation?.pooling ||
      'pooling combines token representations into one chunk vector. This provider does not expose its pooling step.'
    }`
  }
  const parts = [explanation?.normalization].filter(Boolean)
  if (vector) {
    parts.push(
      `The returned vector has ${formatNumber(vector.dimensions)} dimensions with an observed length of ${vector.vector_norm.toFixed(4)}.`,
    )
  }
  return (
    parts.join(' ') ||
    'The final vector is a list of learned numerical features. Individual dimensions generally do not correspond to individual words or human-readable meanings.'
  )
}

export default function EmbeddingLab({
  offline,
  live,
  ollama,
  document,
  documentTitle = '',
  storageDimensions,
  dirty = false,
  onEmbeddingsPersisted,
  onEmbeddingDirtyChange,
}: EmbeddingLabProps) {
  const documentId = document?.document_id || ''
  const activeChunkCount = document?.chunk_count ?? 0
  const hasChunks = Boolean(documentId && activeChunkCount > 0)
  const documentLabel =
    document?.filename || document?.title || documentTitle || 'this document'

  const [chunks, setChunks] = useState<
    NonNullable<StudioDocumentDetail['chunks']>
  >([])
  const [chunksBusy, setChunksBusy] = useState(hasChunks)
  const [chunksError, setChunksError] = useState('')

  const [modelsData, setModelsData] = useState<StudioEmbeddingModelsResponse | null>(null)
  const [modelsBusy, setModelsBusy] = useState(true)
  const [modelsError, setModelsError] = useState('')
  const [selectedModelId, setSelectedModelId] = useState('')
  const [dimensionInput, setDimensionInput] = useState('')
  const [testResults, setTestResults] = useState<
    Record<string, { available: boolean; message: string }>
  >({})
  const [testBusyId, setTestBusyId] = useState('')

  const [selectedChunkId, setSelectedChunkId] = useState('')
  const [pipelineStage, setPipelineStage] = useState('text')

  const [tokenResult, setTokenResult] = useState<StudioTokenization | null>(null)
  const [tokenBusy, setTokenBusy] = useState(false)
  const [tokenError, setTokenError] = useState('')
  const [selectedTokenIndex, setSelectedTokenIndex] = useState<number | null>(null)
  const [selectedWord, setSelectedWord] = useState('')
  const [tokenReps, setTokenReps] = useState<StudioTokenRepresentation | null>(null)
  const [tokenRepsBusy, setTokenRepsBusy] = useState(false)

  const [vectorsByChunk, setVectorsByChunk] = useState<
    Record<string, StudioEmbeddingChunkResult>
  >({})
  const [genBusy, setGenBusy] = useState('')
  const [genError, setGenError] = useState('')
  const [lastRun, setLastRun] = useState<StudioEmbeddingGenerateResponse | null>(null)
  const [copiedChunkId, setCopiedChunkId] = useState('')
  const [restoredSummary, setRestoredSummary] =
    useState<RestoredEmbeddingSummary | null>(null)
  const restoredModelRef = useRef<{ provider: string; model: string } | null>(null)
  const restoredModelApplied = useRef(false)

  const [influence, setInfluence] = useState<StudioEmbeddingInfluence | null>(null)
  const [influenceBusy, setInfluenceBusy] = useState(false)
  const [influenceError, setInfluenceError] = useState('')

  const [compareIds, setCompareIds] = useState<string[]>([])
  const [compareResult, setCompareResult] =
    useState<StudioEmbeddingModelComparison | null>(null)
  const [compareBusy, setCompareBusy] = useState(false)
  const [compareError, setCompareError] = useState('')

  const [simSentences, setSimSentences] = useState<string[]>(DEFAULT_SENTENCES)
  const [similarity, setSimilarity] = useState<StudioEmbeddingSimilarity | null>(null)
  const [similarityBusy, setSimilarityBusy] = useState(false)
  const [similarityError, setSimilarityError] = useState('')

  const [pullModel, setPullModel] = useState('')
  const [pullJob, setPullJob] = useState<StudioOllamaPullJob | null>(null)
  const [pullError, setPullError] = useState('')
  const [pullStarting, setPullStarting] = useState(false)

  const loadModels = useCallback(async (refresh = false) => {
    setModelsBusy(true)
    setModelsError('')
    try {
      const data = await getStudioEmbeddingModels(refresh)
      setModelsData(data)
      setSelectedModelId((current) => {
        const selectable = data.models.filter(
          (item) =>
            item.available &&
            (OFFLINE_HASHING_ENABLED || item.provider !== 'fake'),
        )
        if (current && selectable.some((item) => item.id === current)) {
          return current
        }
        return preferredModelId(selectable)
      })
    } catch (caught) {
      setModelsError(
        caught instanceof Error
          ? caught.message
          : 'Unable to discover embedding models.',
      )
    } finally {
      setModelsBusy(false)
    }
  }, [])

  useEffect(() => {
    void loadModels()
  }, [loadModels])

  useEffect(() => {
    if (!documentId || !hasChunks) return
    let active = true
    getStudioDocument(documentId)
      .then((detail) => {
        if (!active) return
        const loaded = detail.chunks ?? []
        setChunks(loaded)
        setSelectedChunkId((current) =>
          current && loaded.some((chunk) => chunk.chunk_id === current)
            ? current
            : (loaded[0]?.chunk_id ?? ''),
        )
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

  // Restore embeddings that were already generated and stored for this
  // document. This reads backend state only; it never regenerates anything.
  useEffect(() => {
    if (!documentId) return
    let active = true
    getStudioVectorStore()
      .then((store) => {
        if (!active) return
        const entry = (store.session?.documents ?? []).find(
          (item) =>
            item.document_id === documentId || item.upload_id === documentId,
        )
        const restored = restoredEmbeddings(entry)
        if (!restored) return
        setVectorsByChunk((current) =>
          Object.keys(current).length ? current : restored.vectors,
        )
        restoredModelRef.current = {
          provider: restored.summary.provider,
          model: restored.summary.model,
        }
        setRestoredSummary(restored.summary)
      })
      .catch(() => {
        // Stored embeddings could not be read; nothing is cleared and no
        // generation is triggered.
      })
    return () => {
      active = false
    }
  }, [documentId])

  const models = modelsData?.models ?? EMPTY_MODELS
  const selectedModel = models.find((item) => item.id === selectedModelId)
  const selectedModelProvider = selectedModel?.provider
  const selectedModelName = selectedModel?.model
  const selectedChunk = chunks.find((chunk) => chunk.chunk_id === selectedChunkId)
  const selectedChunkIdValue = selectedChunk?.chunk_id
  const selectedChunkContent = fullChunkContent(selectedChunk)
  const selectedChunkEmbeddingText = selectedChunkContent.slice(
    0,
    EMBEDDING_TEXT_LIMIT,
  )
  const selectedVector = selectedChunk
    ? vectorsByChunk[selectedChunk.chunk_id]
    : undefined
  const ollamaProvider = modelsData?.providers.find(
    (provider) => provider.provider === 'ollama',
  )
  const pullJobId = pullJob?.job_id
  const pullJobStatus = pullJob?.status

  useEffect(() => {
    const current = models.find((item) => item.id === selectedModelId)
    if (!current) return
    setDimensionInput(defaultDimensionInput(current, storageDimensions))
  }, [selectedModelId, models, storageDimensions])

  // Select the model that produced the restored embeddings, once the model
  // catalog is available. This is a selection only; it never regenerates.
  useEffect(() => {
    const target = restoredModelRef.current
    if (!target || restoredModelApplied.current || !models.length) return
    const match = models.find(
      (item) =>
        item.provider === target.provider && item.model === target.model,
    )
    if (!match) return
    restoredModelApplied.current = true
    setSelectedModelId(match.id)
  }, [models])

  useEffect(() => {
    if (
      !selectedModelProvider ||
      !selectedModelName ||
      !selectedChunkIdValue
    ) {
      setTokenResult(null)
      return
    }
    let active = true
    setTokenBusy(true)
    setTokenError('')
    setSelectedTokenIndex(null)
    setSelectedWord('')
    setTokenReps(null)
    tokenizeStudioEmbeddingText({
      provider: selectedModelProvider,
      model: selectedModelName,
      text: selectedChunkEmbeddingText,
    })
      .then((result) => {
        if (active) setTokenResult(result)
      })
      .catch((caught: unknown) => {
        if (!active) return
        setTokenResult(null)
        setTokenError(
          caught instanceof Error
            ? caught.message
            : 'Tokenization could not be inspected.',
        )
      })
      .finally(() => {
        if (active) setTokenBusy(false)
      })
    return () => {
      active = false
    }
  }, [
    selectedModelProvider,
    selectedModelName,
    selectedChunkIdValue,
    selectedChunkEmbeddingText,
  ])

  useEffect(() => {
    if (
      !pullJobId ||
      (pullJobStatus !== 'queued' && pullJobStatus !== 'pulling')
    ) {
      return
    }
    let active = true
    const timer = window.setInterval(() => {
      getStudioOllamaPull(pullJobId)
        .then((job) => {
          if (!active) return
          setPullJob(job)
          if (job.status === 'success') {
            void loadModels(true)
          }
        })
        .catch((caught: unknown) => {
          if (!active) return
          setPullError(
            caught instanceof Error
              ? caught.message
              : 'Unable to read pull progress.',
          )
        })
    }, 700)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [pullJobId, pullJobStatus, loadModels])

  const influenceTokens = useMemo(
    () =>
      (tokenResult?.tokens ?? []).filter(
        (token) => !token.special,
      ),
    [tokenResult],
  )
  const selectedToken: StudioEmbeddingToken | undefined = useMemo(() => {
    if (selectedTokenIndex === null) return undefined
    return influenceTokens.find((token) => token.index === selectedTokenIndex)
  }, [influenceTokens, selectedTokenIndex])
  const fallbackWords = useMemo(
    () => (selectedChunk ? extractWords(selectedChunkEmbeddingText) : []),
    [selectedChunk, selectedChunkEmbeddingText],
  )

  function markModelDirty(): void {
    if (lastRun?.persisted || Object.keys(vectorsByChunk).length > 0) {
      onEmbeddingDirtyChange?.(true)
    }
  }

  function handleModelSelect(modelId: string): void {
    if (modelId === selectedModelId) return
    markModelDirty()
    setSelectedModelId(modelId)
    setVectorsByChunk({})
    setLastRun(null)
    setInfluence(null)
    setInfluenceError('')
    setCompareResult(null)
    setComparisonSelection([])
    setTestResults((current) => {
      const next = { ...current }
      return next
    })
    setPipelineStage('text')
  }

  function setComparisonSelection(next: string[]): void {
    setCompareIds(next)
  }

  function handleDimensionChange(value: string): void {
    if (value === dimensionInput) return
    markModelDirty()
    setDimensionInput(value)
    setVectorsByChunk({})
    setLastRun(null)
    setInfluence(null)
  }

  function handleChunkSelect(chunkId: string): void {
    setSelectedChunkId(chunkId)
    setPipelineStage('text')
    setInfluence(null)
    setInfluenceError('')
    setCompareResult(null)
  }

  function modelSpec(model: StudioEmbeddingModel, dims = dimensionInput) {
    return {
      provider: model.provider,
      model: model.model,
      dimensions:
        model.provider === 'ollama' || model.provider === 'sentence_transformers'
          ? undefined
          : parseDimension(dims),
    }
  }

  function toggleCompare(modelId: string): void {
    setCompareIds((current) =>
      current.includes(modelId)
        ? current.filter((item) => item !== modelId)
        : [...current, modelId],
    )
  }

  async function handleTestModel(model: StudioEmbeddingModel): Promise<void> {
    setTestBusyId(model.id)
    setTestResults((current) => {
      const next = { ...current }
      delete next[model.id]
      return next
    })
    try {
      const result = await testStudioEmbeddingModel(
        modelSpec(
          model,
          model.id === selectedModelId
            ? dimensionInput
            : defaultDimensionInput(model, storageDimensions),
        ),
      )
      if (result.available) {
        setTestResults((current) => ({
          ...current,
          [model.id]: {
            available: true,
            message: `Connected · ${formatNumber(result.dimensions ?? 0)} dimensions · ${result.latency_ms?.toFixed(1) ?? '—'} ms`,
          },
        }))
        if (result.dimensions) {
          setModelsData((current) => {
            if (!current) return current
            return {
              ...current,
              models: current.models.map((item) =>
                item.id === model.id
                  ? {
                      ...item,
                      available: true,
                      dimensions: result.dimensions ?? item.dimensions,
                      reason: '',
                      explanation: result.explanation ?? item.explanation,
                    }
                  : item,
              ),
            }
          })
        }
      } else {
        setTestResults((current) => ({
          ...current,
          [model.id]: {
            available: false,
            message: result.reason || 'Connection test failed.',
          },
        }))
      }
    } catch (caught) {
      setTestResults((current) => ({
        ...current,
        [model.id]: {
          available: false,
          message:
            caught instanceof Error ? caught.message : 'Connection test failed.',
        },
      }))
    } finally {
      setTestBusyId('')
    }
  }

  async function generate(mode: 'selected' | 'all'): Promise<void> {
    if (!documentId || !selectedModel) return
    if (!selectedChunk && mode === 'selected') return
    setGenError('')
    setGenBusy(mode === 'all' ? 'all' : 'selected')
    try {
      const payload = {
        ...modelSpec(selectedModel),
        document_id: documentId,
        ...(mode === 'selected' && selectedChunk
          ? { chunk_ids: [selectedChunk.chunk_id] }
          : {}),
      }
      const result = await generateStudioEmbeddings(payload)
      const next: Record<string, StudioEmbeddingChunkResult> = {}
      for (const item of result.results) {
        next[item.chunk_id] = item
      }
      setVectorsByChunk((current) => ({ ...current, ...next }))
      setLastRun(result)
      setRestoredSummary(null)
      if (result.persisted) {
        onEmbeddingDirtyChange?.(false)
        onEmbeddingsPersisted?.(result)
      }
    } catch (caught) {
      setGenError(
        caught instanceof Error
          ? caught.message
          : 'Embedding generation failed.',
      )
    } finally {
      setGenBusy('')
    }
  }

  async function handleInfluence(
    tokenIndex?: number,
    word?: string,
  ): Promise<void> {
    if (!selectedModel || !selectedChunk) return
    setInfluenceBusy(true)
    setInfluenceError('')
    try {
      const result = await runStudioEmbeddingInfluence({
        ...modelSpec(selectedModel),
        text: selectedChunkEmbeddingText,
        ...(tokenIndex !== undefined ? { token_index: tokenIndex } : {}),
        ...(word ? { word } : {}),
      })
      setInfluence(result)
    } catch (caught) {
      setInfluenceError(
        caught instanceof Error
          ? caught.message
          : 'Influence analysis failed.',
      )
    } finally {
      setInfluenceBusy(false)
    }
  }

  async function handleTokenRepresentations(): Promise<void> {
    if (!selectedModel || !selectedChunk) return
    setTokenRepsBusy(true)
    try {
      const result = await getStudioTokenRepresentations({
        provider: selectedModel.provider,
        model: selectedModel.model,
        text: selectedChunkEmbeddingText,
      })
      setTokenReps(result)
    } catch (caught) {
      setTokenReps({
        available: false,
        tokens: [],
        reason:
          caught instanceof Error
            ? caught.message
            : 'Token representations are unavailable.',
      })
    } finally {
      setTokenRepsBusy(false)
    }
  }

  async function handleCompareModels(): Promise<void> {
    if (!documentId || !selectedChunk) return
    const selected = models.filter(
      (item) => compareIds.includes(item.id) && item.available,
    )
    if (selected.length < 2) {
      setCompareError('Tick at least two models to compare on this chunk.')
      return
    }
    setCompareBusy(true)
    setCompareError('')
    try {
      const result = await compareStudioEmbeddingModels({
        document_id: documentId,
        chunk_id: selectedChunk.chunk_id,
        models: selected.map((item) =>
          modelSpec(
            item,
            item.id === selectedModelId
              ? dimensionInput
              : defaultDimensionInput(item, storageDimensions),
          ),
        ),
      })
      setCompareResult(result)
    } catch (caught) {
      setCompareError(
        caught instanceof Error
          ? caught.message
          : 'Model comparison failed.',
      )
    } finally {
      setCompareBusy(false)
    }
  }

  async function handleSimilarity(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (!selectedModel) return
    const sentences = simSentences.map((item) => item.trim()).filter(Boolean)
    if (sentences.length < 2) {
      setSimilarityError('Enter at least two sentences to compare.')
      return
    }
    setSimilarityBusy(true)
    setSimilarityError('')
    try {
      const result = await runStudioEmbeddingSimilarity({
        ...modelSpec(selectedModel),
        sentences,
      })
      setSimilarity(result)
    } catch (caught) {
      setSimilarityError(
        caught instanceof Error
          ? caught.message
          : 'Similarity experiment failed.',
      )
    } finally {
      setSimilarityBusy(false)
    }
  }

  async function handlePull(modelName: string, event?: FormEvent<HTMLFormElement>): Promise<void> {
    if (event) event.preventDefault()
    const name = modelName.trim()
    if (!name) return
    setPullStarting(true)
    setPullError('')
    try {
      const job = await startStudioOllamaPull(name)
      setPullJob(job)
      setPullModel('')
    } catch (caught) {
      setPullError(
        caught instanceof Error ? caught.message : 'Unable to start download.',
      )
    } finally {
      setPullStarting(false)
    }
  }

  function copyVector(chunkId: string, values: number[]): void {
    if (typeof navigator === 'undefined' || !navigator.clipboard) return
    navigator.clipboard
      .writeText(JSON.stringify(values))
      .then(() => {
        setCopiedChunkId(chunkId)
        window.setTimeout(() => setCopiedChunkId(''), 1600)
      })
      .catch(() => undefined)
  }

  function downloadJson(filename: string, payload: unknown): void {
    if (typeof window === 'undefined' || typeof URL === 'undefined') return
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
      type: 'application/json',
    })
    const href = URL.createObjectURL(blob)
    const anchor = window.document.createElement('a')
    anchor.href = href
    anchor.download = filename
    window.document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(href)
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
        {VISUAL_LEARNING_ENABLED ? <EmbeddingConcept /> : null}
        {OFFLINE_HASHING_ENABLED ? (
          <OfflineHashingLab dimensions={offline.dimensions ?? []} />
        ) : null}
      </div>
    )
  }

  if (!hasChunks) {
    return (
      <div className="learn-lab">
        <section className="learn-panel">
          <EmptyState title="This document has no active chunks yet.">
            Go back to Stage 2 and run chunking for {documentLabel}. Embeddings
            are generated from the active chunks of this document.
          </EmptyState>
        </section>
        {VISUAL_LEARNING_ENABLED ? <EmbeddingConcept /> : null}
        {OFFLINE_HASHING_ENABLED ? (
          <OfflineHashingLab dimensions={offline.dimensions ?? []} />
        ) : null}
      </div>
    )
  }

  const explanation: StudioModelExplanation | undefined =
    lastRun?.explanation ?? selectedModel?.explanation
  const selectedWordToUse = selectedToken?.text ?? (selectedWord || '')
  const canGenerate = Boolean(
    selectedModel?.available && selectedChunk && !genBusy,
  )
  const compareCandidates = models.filter(
    (item) => compareIds.includes(item.id) && item.available,
  )
  const realModels = models.filter(
    (item) => item.provider !== 'fake' && item.available,
  )
  const offlineModels = models.filter((item) => item.provider === 'fake')
  const unavailableProviders = (modelsData?.providers ?? []).filter(
    (provider) => !provider.available,
  )

  return (
    <div className="learn-lab embed-lab">
      {dirty ? (
        <div className="learn-note learn-note--warn" role="status">
          <strong>Embedding settings changed</strong>
          <p>
            Generate embeddings again to refresh this document&apos;s session
            vectors. Vector storage waits for the updated embeddings.
          </p>
        </div>
      ) : null}

      {restoredSummary ? (
        <div className="learn-note learn-note--info" role="status">
          <strong>Saved embeddings restored</strong>
          <p>
            {formatNumber(restoredSummary.count)} embedding record(s) for{' '}
            {documentLabel}
            {restoredSummary.model
              ? ` · ${restoredSummary.provider}/${restoredSummary.model}`
              : ''}
            {restoredSummary.dimensions
              ? ` · ${formatNumber(restoredSummary.dimensions)} dimensions`
              : ''}
            {restoredSummary.persistent
              ? ' · stored in pgvector'
              : ' · stored in this session'}
            . Nothing was regenerated.
          </p>
        </div>
      ) : null}

      {VISUAL_LEARNING_ENABLED ? <EmbeddingConcept /> : null}

      <section className="learn-panel">        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3>Choose an embedding model</h3>
            <p>
              Each model turns text into numbers in its own way. Pick one to
              explore, or tick several to compare them on the same chunk.
            </p>
          </div>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={() => void loadModels(true)}
            disabled={modelsBusy}
          >
            {modelsBusy ? 'Refreshing…' : 'Refresh models'}
          </button>
        </header>
        {modelsError ? (
          <InlineError message={modelsError} onRetry={() => void loadModels(true)} />
        ) : null}
        {modelsBusy && !modelsData ? (
          <div className="studio__loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Discovering embedding models…
          </div>
        ) : null}
        {modelsData ? (
          <>
            <div className="embed-model-grid" role="list">
              {realModels.map((model) => {
                const selected = model.id === selectedModelId
                const test = testResults[model.id]
                return (
                  <article
                    className={classNames(
                      'embed-model-card',
                      selected && 'embed-model-card--selected',
                      !model.available && 'embed-model-card--unavailable',
                    )}
                    role="listitem"
                    key={model.id}
                  >
                    <label className="embed-model-card__main">
                      <input
                        type="radio"
                        name="embedding-model"
                        checked={selected}
                        onChange={() => handleModelSelect(model.id)}
                      />
                      <div>
                        <header>
                          <strong>{model.model}</strong>
                          <span className="embed-model-card__provider">
                            {model.provider_label}
                          </span>
                        </header>
                        <div className="embed-model-card__meta">
                          <span>{model.local ? 'Local' : 'Cloud'}</span>
                          <span>
                            {model.dimensions
                              ? `${formatNumber(model.dimensions)} dimensions${
                                  model.dimensions_verified === false
                                    ? ' (reference)'
                                    : ''
                                }${
                                  model.native_dimensions &&
                                  model.native_dimensions !== model.dimensions
                                    ? ` (native ${formatNumber(model.native_dimensions)})`
                                    : ''
                                }`
                              : model.test_required
                                ? 'Test to read dimensions'
                                : 'Dimensions reported after connecting'}
                          </span>
                          <span
                            className={classNames(
                              'embed-model-card__status',
                              model.available && 'embed-model-card__status--ok',
                            )}
                          >
                            {model.available ? 'Available' : 'Unavailable'}
                          </span>
                        </div>
                        {model.suitable_for ? (
                          <p className="embed-model-card__suitable">
                            {model.suitable_for}
                          </p>
                        ) : null}
                        {!model.available && model.reason ? (
                          <p className="embed-model-card__reason">{model.reason}</p>
                        ) : null}
                        {test ? (
                          <p
                            className={classNames(
                              'embed-model-card__test',
                              test.available
                                ? 'embed-model-card__test--ok'
                                : 'embed-model-card__test--warn',
                            )}
                          >
                            {test.message}
                          </p>
                        ) : null}
                      </div>
                    </label>
                    <footer className="embed-model-card__actions">
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => void handleTestModel(model)}
                        disabled={testBusyId === model.id}
                      >
                        {testBusyId === model.id ? 'Testing…' : 'Test connection'}
                      </button>
                      {model.available ? (
                        <label className="embed-compare-check">
                          <input
                            type="checkbox"
                            checked={compareIds.includes(model.id)}
                            onChange={() => toggleCompare(model.id)}
                          />
                          <span>Compare</span>
                        </label>
                      ) : null}
                    </footer>
                  </article>
                )
              })}
            </div>

            {!realModels.length && !OFFLINE_HASHING_ENABLED ? (
              <>
                <EmptyState title="No real embedding model is available.">
                  Review the provider status and setup instructions below,
                  then choose Refresh models.
Offline hashing is disabled by
                  configuration.
                </EmptyState>
                <ProviderAvailabilityList providers={unavailableProviders} />
              </>
            ) : null}

            {OFFLINE_HASHING_ENABLED && offlineModels.length ? (
              <details
                className="studio__details embed-offline-models"
                open={selectedModel?.provider === 'fake'}
              >
                <summary>Advanced: Offline Test Embedding (Non-semantic)</summary>
                <p className="studio__muted">
                  This deterministic hash-based test implementation is for
                  plumbing checks only. It is <strong>not</strong> a semantic
                  embedding model and must not be used to judge meaning or
                  retrieval quality.
                </p>
                {offlineModels.map((model) => (
                  <label className="embed-offline-option" key={model.id}>
                    <input
                      type="radio"
                      name="embedding-model"
                      checked={model.id === selectedModelId}
                      onChange={() => handleModelSelect(model.id)}
                    />
                    <span>
                      <strong>
                        {model.display_name ||
                          'Offline Test Embedding (Non-semantic)'}
                      </strong>
                      <span className="studio__muted">
                        {model.model} ·{' '}
                        {model.dimensions
                          ? `${formatNumber(model.dimensions)} dimensions`
                          : 'selectable dimensions'}{' '}
                        · deterministic hash, not meaning
                      </span>
                    </span>
                  </label>
                ))}
              </details>
            ) : null}

            {selectedModel?.provider === 'fake' ? (
              <div className="learn-note learn-note--warn" role="status">
                <strong>Offline test embedding selected</strong>
                <p>
                  The vectors below come from a deterministic hash, not a
                  semantic model. Choose a local Ollama or Gemini model for
                  real embeddings.
                </p>
              </div>
            ) : null}

            {selectedModel ? (
              <div className="embed-model-settings">
                <div>
                  <span className="studio__muted">Selected model</span>
                  <strong>
                    {selectedModel.provider_label} · {selectedModel.model}
                  </strong>
                </div>
                {selectedModel.provider === 'fake' ? (
                  <label className="studio__field embed-dimension-field">
                    <span>Output dimensions</span>
                    <select
                      value={dimensionInput}
                      onChange={(event) => handleDimensionChange(event.target.value)}
                    >
                      {(selectedModel.supported_dimensions ?? [128]).map((dim) => (
                        <option key={dim} value={String(dim)}>
                          {dim} dimensions
                        </option>
                      ))}
                    </select>
                  </label>
                ) : selectedModel.provider === 'ollama' ||
                  selectedModel.provider === 'sentence_transformers' ? (
                  <span className="studio__muted">
                    Dimensions come from the model itself
                    {selectedModel.dimensions
                      ? ` (${formatNumber(selectedModel.dimensions)}).`
                      : '.'}
                  </span>
                ) : (
                  <>
                    <label className="studio__field embed-dimension-field">
                      <span>Output dimensions (optional)</span>
                      <input
                        type="number"
                        min={8}
                        max={selectedModel.max_dimensions ?? 2000}
                        value={dimensionInput}
                        onChange={(event) => handleDimensionChange(event.target.value)}
                        placeholder={
                          selectedModel.dimensions
                            ? `Default (${formatNumber(selectedModel.dimensions)})`
                            : 'Default'
                        }
                      />
                    </label>
                    {selectedModel.provider === 'gemini' && storageDimensions ? (
                      <span className="studio__muted">
                        Persistent pgvector storage uses{' '}
                        {formatNumber(storageDimensions)} dimensions. Generate at
                        that size to store upload vectors; other sizes are
                        rejected.
                      </span>
                    ) : null}
                  </>
                )}
              </div>
            ) : null}

            {ollamaProvider ? (
              <details className="studio__details embed-provider-details">
                <summary>Local provider: Ollama models &amp; downloads</summary>
                {!ollamaProvider.reachable ? (
                  <p className="learn-note learn-note--warn">
                    {ollamaProvider.reason} {ollamaProvider.setup}
                  </p>
                ) : null}
                <div className="embed-pull-suggestions">
                  {(ollamaProvider.suggested ?? []).map(
                    (suggestion: StudioOllamaSuggestion) => (
                      <button
                        type="button"
                        key={suggestion.model}
                        className="studio__button studio__button--ghost studio__button--small"
                        title={suggestion.suitable_for}
                        onClick={() => void handlePull(suggestion.model)}
                        disabled={pullStarting}
                      >
                        Pull {suggestion.model}
                      </button>
                    ),
                  )}
                </div>
                <form
                  className="embed-pull-form"
                  onSubmit={(event) => void handlePull(pullModel, event)}
                >
                  <input
                    type="text"
                    value={pullModel}
                    onChange={(event) => setPullModel(event.target.value)}
                    placeholder="Pull another Ollama model (for example nomic-embed-text)"
                    maxLength={120}
                  />
                  <button
                    type="submit"
                    className="studio__button studio__button--ghost studio__button--small"
                    disabled={pullStarting || !pullModel.trim()}
                  >
                    {pullStarting ? 'Starting…' : 'Pull model'}
                  </button>
                </form>
                {pullJob ? (
                  <div className="embed-pull-progress" role="status">
                    <div className="embed-pull-progress__head">
                      <strong>{pullJob.model}</strong>
                      <span>
                        {pullJob.status === 'success'
                          ? 'Downloaded'
                          : pullJob.status === 'failed'
                            ? pullJob.error || 'Download failed'
                            : `${pullJob.percent.toFixed(0)}% · ${pullJob.detail || 'Pulling…'}`}
                      </span>
                    </div>
                    <div className="embed-pull-progress__track">
                      <span
                        className={classNames(
                          'embed-pull-progress__fill',
                          pullJob.status === 'failed' && 'embed-pull-progress__fill--failed',
                        )}
                        style={{ width: `${Math.max(2, pullJob.percent)}%` }}
                      />
                    </div>
                  </div>
                ) : null}
                {pullError ? <InlineError message={pullError} /> : null}
              </details>
            ) : null}

            <details className="studio__details">
              <summary>Provider availability &amp; setup</summary>
              <ul className="embed-provider-list">
                {modelsData.providers.map((provider) => (
                  <li key={provider.provider}>
                    <strong>{provider.provider_label}</strong>{' '}
                    {provider.available ? (
                      <span>is ready.</span>
                    ) : (
                      <span>
                        is unavailable. {provider.reason} {provider.setup}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
              {!live.available && live.reason ? (
                <p className="studio__muted">Gemini: {live.reason}</p>
              ) : null}
              {!ollama.available &&
              ollama.reason &&
              !ollamaProvider?.models.some((item) => item.available) ? (
                <p className="studio__muted">Ollama: {ollama.reason}</p>
              ) : null}
              <p className="studio__muted">
                Offline hash probe model: {offline.model} (plumbing checks only).
              </p>
            </details>
          </>
        ) : null}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">2</span>
          <div>
            <h3>Pick a chunk from {documentLabel}</h3>
            <p>
              These are the active chunks saved in Stage 2. Select one to
              explore how its text becomes an embedding.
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
                .then((detail) => {
                  const loaded = detail.chunks ?? []
                  setChunks(loaded)
                  setSelectedChunkId(loaded[0]?.chunk_id ?? '')
                })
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
        {chunks.length ? (
          <div className="embed-chunk-grid" role="list">
            {chunks.map((chunk) => {
              const vector = vectorsByChunk[chunk.chunk_id]
              return (
                <button
                  type="button"
                  role="listitem"
                  key={chunk.chunk_id}
                  className={classNames(
                    'embed-chunk-box',
                    chunk.chunk_id === selectedChunkId && 'embed-chunk-box--selected',
                  )}
                  onClick={() => handleChunkSelect(chunk.chunk_id)}
                >
                  <header>
                    <strong>{chunkLabel(chunk)}</strong>
                    <span>
                      {vector
                        ? `${formatNumber(vector.dimensions)} dims`
                        : `${formatNumber(chunk.char_count)} chars`}
                    </span>
                  </header>
                  <p>{truncate(chunk.content.replace(/\s+/g, ' '), 120)}</p>
                  <footer>
                    {vector ? `✓ Embedded · ${vector.model}` : 'Not embedded yet'}
                  </footer>
                </button>
              )
            })}
          </div>
        ) : !chunksBusy && !chunksError ? (
          <EmptyState title="No active chunks were returned.">
            Run Stage 2 chunking again for this document.
          </EmptyState>
        ) : null}
        {chunks.length < activeChunkCount ? (
          <p className="studio__muted">
            Showing the first {chunks.length} of {formatNumber(activeChunkCount)}{' '}
            active chunks returned by the inspector.
          </p>
        ) : null}
        <div className="studio__form-actions embed-generate-actions">
          <button
            type="button"
            className="studio__button"
            onClick={() => void generate('selected')}
            disabled={!canGenerate}
          >
            {genBusy === 'selected'
              ? 'Generating embedding…'
              : 'Generate embedding for this chunk'}
          </button>
          <button
            type="button"
            className="studio__button studio__button--ghost"
            onClick={() => void generate('all')}
            disabled={!selectedModel?.available || Boolean(genBusy) || !chunks.length}
          >
            {genBusy === 'all'
              ? `Generating ${formatNumber(chunks.length)} embeddings…`
              : `Generate embeddings for all ${formatNumber(chunks.length)} chunks`}
          </button>
        </div>
        {genBusy ? (
          <div className="embed-progress" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>
              {genBusy === 'all'
                ? `Embedding all ${formatNumber(chunks.length)} active chunks with ${selectedModel?.model ?? 'the selected model'}…`
                : `Embedding the selected chunk with ${selectedModel?.model ?? 'the selected model'}…`}
            </span>
          </div>
        ) : null}
        {!selectedModel?.available && selectedModel ? (
          <p className="learn-note learn-note--warn">
            {selectedModel.model} is unavailable: {selectedModel.reason}
          </p>
        ) : null}
        {genError ? <InlineError message={genError} /> : null}
        {lastRun?.persisted ? (
          <div className="learn-note learn-note--info" role="status">
            <strong>
              {formatNumber(lastRun.persisted.vector_count)} session vector(s)
              saved for this document
            </strong>
            <p>
              Model {lastRun.model} · {formatNumber(lastRun.dimensions)}{' '}
              dimensions. Continue to Vector storage to inspect the stored
              vectors and their provenance.
              {lastRun.persisted.replaced_incompatible
                ? ' Previous vectors from an incompatible model or dimension were replaced; retrieval results were invalidated.'
                : ''}
            </p>
          </div>
        ) : null}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">3</span>
          <div>
            <h3>Watch text become a vector</h3>
            <p>
              Click any stage to see what happens there. Text and tokens are on
              the left, model processing in the middle, and the real vector on
              the right.
            </p>
          </div>
        </header>
        {!selectedChunk ? (
          <EmptyState title="Select a chunk to explore.">
            Pick one of the chunk boxes above.
          </EmptyState>
        ) : (
          <>
            <div className="embed-workbench">
              <div className="embed-column embed-column--text">
                <h4>Original text &amp; tokens</h4>
                <div className="embed-chunk-text">
                  {selectedChunkEmbeddingText}
                  {selectedChunk.content_truncated &&
                  !selectedChunk.content_full ? (
                    <span className="studio__muted">
                      {' '}
                      (preview truncated at 2000 characters; embeddings use the
                      full chunk)
                    </span>
                  ) : null}
                </div>
                {selectedChunkContent.length > EMBEDDING_TEXT_LIMIT ? (
                  <p className="studio__muted">
                    This chunk is {formatNumber(selectedChunkContent.length)}{' '}
                    characters long. Embedding and token experiments use the
                    first {formatNumber(EMBEDDING_TEXT_LIMIT)} characters, so
                    the text, tokens, and vector stay in sync.
                  </p>
                ) : null}
                <div className="embed-token-head">
                  <strong>Tokens</strong>
                  <span className="studio__muted">
                    {tokenBusy
                      ? 'Inspecting tokenizer…'
                      : tokenResult?.available
                        ? `${tokenResult.token_count ?? tokenResult.tokens.length} tokens · ${tokenResult.tokenizer}`
                        : tokenResult?.token_count !== null &&
                            tokenResult?.token_count !== undefined
                          ? `${tokenResult.token_count} tokens reported`
                          : 'Tokenizer details'}
                  </span>
                </div>
                {tokenError ? <InlineError message={tokenError} /> : null}
                {tokenResult?.available ? (
                  <>
                    <div className="embed-token-row" role="list">
                      {tokenResult.tokens.map((token) => (
                        <button
                          type="button"
                          role="listitem"
                          key={`${token.index}-${token.text}`}
                          className={classNames(
                            'embed-token',
                            token.special && 'embed-token--special',
                            selectedToken?.index === token.index &&
                              'embed-token--selected',
                          )}
                          onClick={() => {
                            setSelectedTokenIndex(token.index)
                            setSelectedWord('')
                            setPipelineStage('tokens')
                          }}
                          title={
                            token.id !== null
                              ? `Token ${token.index} · ID ${token.id}`
                              : `Token ${token.index}`
                          }
                        >
                          <span>{token.text || '·'}</span>
                          {token.id !== null ? <em>#{token.id}</em> : null}
                        </button>
                      ))}
                    </div>
                    {selectedToken ? (
                      <div className="embed-token-detail">
                        <strong>Token {selectedToken.index}</strong>
                        <dl>
                          <div>
                            <dt>Text</dt>
                            <dd>{selectedToken.text}</dd>
                          </div>
                          <div>
                            <dt>Token ID</dt>
                            <dd>
                              {selectedToken.id !== null
                                ? selectedToken.id
                                : 'Not exposed'}
                            </dd>
                          </div>
                          <div>
                            <dt>Characters</dt>
                            <dd>
                              {selectedToken.start !== null &&
                              selectedToken.end !== null
                                ? `${selectedToken.start}–${selectedToken.end}`
                                : 'Not exposed'}
                            </dd>
                          </div>
                        </dl>
                      </div>
                    ) : null}
                    {tokenResult.note ? (
                      <p className="studio__muted">{tokenResult.note}</p>
                    ) : null}
                  </>
                ) : tokenResult && !tokenBusy ? (
                  <div className="learn-note learn-note--warn">
                    <strong>Tokenization is not exposed by this provider</strong>
                    <p>{tokenResult.reason}</p>
                    {tokenResult.note ? <p>{tokenResult.note}</p> : null}
                  </div>
                ) : null}
                {!tokenResult?.available && !tokenBusy ? (
                  <div className="embed-word-fallback">
                    <p className="studio__muted">
                      For the perturbation experiment you can still choose a
                      word to remove. These are words, not model tokens:
                    </p>
                    <div className="embed-token-row">
                      {fallbackWords.map((word) => (
                        <button
                          type="button"
                          key={word}
                          className={classNames(
                            'embed-token embed-token--word',
                            selectedWord === word && 'embed-token--selected',
                          )}
                          onClick={() => {
                            setSelectedWord(word)
                            setSelectedTokenIndex(null)
                          }}
                        >
                          <span>{word}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>

              <div className="embed-column embed-column--process">
                <h4>Model processing</h4>
                <div className="embed-pipeline" role="list">
                  {PIPELINE_STAGES.map((stage, index) => (
                    <button
                      type="button"
                      role="listitem"
                      key={stage.id}
                      className={classNames(
                        'embed-pipeline__stage',
                        pipelineStage === stage.id && 'embed-pipeline__stage--active',
                      )}
                      onClick={() => setPipelineStage(stage.id)}
                    >
                      <span>{index + 1}</span>
                      <strong>{stage.label}</strong>
                    </button>
                  ))}
                </div>
                <div className="embed-stage-explainer" aria-live="polite">
                  <strong>
                    {PIPELINE_STAGES.find((stage) => stage.id === pipelineStage)
                      ?.label ?? 'Stage'}
                  </strong>
                  <p>{explanationText(pipelineStage, explanation, tokenResult, selectedVector)}</p>
                  {pipelineStage === 'process' || pipelineStage === 'pooling' ? (
                    <p className="studio__muted">
                      Conceptual illustration only. This provider does not
                      expose transformer layers, internal token vectors,
                      pooling, or projection.
                    </p>
                  ) : null}
                  {pipelineStage === 'tokens' && tokenResult?.available ? (
                    <p className="studio__muted">{tokenResult.note}</p>
                  ) : null}
                </div>
                <p className="studio__muted">
                  {selectedModel
                    ? `${selectedModel.provider_label} · ${selectedModel.model}`
                    : 'No model selected'}
                </p>
              </div>

              <div className="embed-column embed-column--vector">
                <h4>Final embedding vector</h4>
                {selectedVector ? (
                  <>
                    <dl className="learn-facts embed-vector-facts">
                      <div>
                        <dt>Dimensions</dt>
                        <dd>{formatNumber(selectedVector.dimensions)}</dd>
                      </div>
                      <div>
                        <dt>Generation time</dt>
                        <dd>
                          {lastRun?.latency_ms !== undefined
                            ? `${lastRun.latency_ms.toFixed(1)} ms`
                            : '—'}
                        </dd>
                      </div>
                      <div>
                        <dt>Vector length</dt>
                        <dd>{selectedVector.vector_norm.toFixed(4)}</dd>
                      </div>
                      <div>
                        <dt>Unit length</dt>
                        <dd>
                          {selectedVector.normalized
                            ? 'Observed'
                            : 'Not observed'}
                        </dd>
                      </div>
                    </dl>
                    <p className="studio__muted">
                      Showing the first 12 of {formatNumber(selectedVector.dimensions)}{' '}
                      dimensions. Full values are returned by the model,
                      previews are rounded to 6 decimals.
                    </p>
                    <EmbeddingBars values={selectedVector.vector_values} />
                    <FullVectorValues
                      values={selectedVector.vector_values}
                      label={`Inspect all ${formatNumber(selectedVector.dimensions)} vector values`}
                    />
                    <div className="embed-vector-actions">
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() =>
                          copyVector(
                            selectedChunk.chunk_id,
                            selectedVector.vector_values,
                          )
                        }
                      >
                        {copiedChunkId === selectedChunk.chunk_id
                          ? 'Copied'
                          : 'Copy vector'}
                      </button>
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() =>
                          downloadJson(
                            `embedding-${selectedVector.model_id.replace(/[^a-zA-Z0-9._-]+/g, '-')}-chunk-${selectedVector.ordinal}.json`,
                            {
                              model: selectedVector.model_id,
                              dimensions: selectedVector.dimensions,
                              chunk_id: selectedVector.chunk_id,
                              text: selectedChunkEmbeddingText,
                              vector: selectedVector.vector_values,
                            },
                          )
                        }
                      >
                        Export JSON
                      </button>
                    </div>
                    <p className="studio__muted">
                      Individual dimensions are learned numerical features.
                      They generally do not correspond to individual words or
                      human-readable meanings.
                    </p>
                  </>
                ) : (
                  <div className="embed-vector-empty">
                    <EmptyState title="No vector for this chunk yet.">
                      Use “Generate embedding for this chunk” above to create
                      a real vector with the selected model.
                    </EmptyState>
                    <button
                      type="button"
                      className="studio__button"
                      onClick={() => void generate('selected')}
                      disabled={!canGenerate}
                    >
                      {genBusy === 'selected'
                        ? 'Generating embedding…'
                        : 'Generate vector for this chunk'}
                    </button>
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">4</span>
          <div>
            <h3>How does each word contribute?</h3>
            <p>
              Remove one token or word, embed the text again, and measure how
              the vector changes. This is approximate influence, not exact
              attribution.
            </p>
          </div>
        </header>
        {selectedChunk ? (
          <>
            <div className="embed-influence-controls">
              <div>
                <span className="studio__muted">Selected for removal</span>
                <strong>
                  {selectedWordToUse
                    ? `“${selectedWordToUse}”`
                    : 'Choose a token or word on the left'}
                </strong>
              </div>
              {tokenResult?.available && selectedToken ? (
                <button
                  type="button"
                  className="studio__button"
                  onClick={() => void handleInfluence(selectedToken.index)}
                  disabled={influenceBusy || !selectedModel?.available}
                >
                  {influenceBusy
                    ? 'Re-embedding without token…'
                    : `Measure influence of “${selectedToken.text}”`}
                </button>
              ) : selectedWord ? (
                <button
                  type="button"
                  className="studio__button"
                  onClick={() => void handleInfluence(undefined, selectedWord)}
                  disabled={influenceBusy || !selectedModel?.available}
                >
                  {influenceBusy
                    ? 'Re-embedding without word…'
                    : `Measure influence of “${selectedWord}”`}
                </button>
              ) : (
                <span className="studio__muted">
                  Select a token (or a fallback word) to run the experiment.
                </span>
              )}
            </div>
            {selectedModel?.token_level_vectors ? (
              <div className="embed-token-reps">
                <button
                  type="button"
                  className="studio__button studio__button--ghost studio__button--small"
                  onClick={() => void handleTokenRepresentations()}
                  disabled={tokenRepsBusy}
                >
                  {tokenRepsBusy
                    ? 'Extracting token representations…'
                    : 'Inspect token-level representations'}
                </button>
                {tokenReps ? (
                  tokenReps.available ? (
                    <div className="embed-token-reps__list">
                      {tokenReps.tokens.map((token) => (
                        <div key={token.index} className="embed-token-rep">
                          <strong>{token.text}</strong>
                          <span className="studio__muted">
                            #{token.id} · {token.dimensions} dims · norm{' '}
                            {token.norm}
                          </span>
                          <code>{token.vector_preview.join(', ')} …</code>
                        </div>
                      ))}
                      {tokenReps.note ? (
                        <p className="studio__muted">{tokenReps.note}</p>
                      ) : null}
                    </div>
                  ) : (
                    <p className="learn-note learn-note--warn">
                      {tokenReps.reason}
                    </p>
                  )
                ) : null}
              </div>
            ) : null}
            {influenceError ? <InlineError message={influenceError} /> : null}
            {influence ? (
              <div className="embed-influence-result">
                <ol className="learn-influence-steps">
                  <li>
                    <strong>Original sentence</strong>
                    <p>{influence.original_text}</p>
                  </li>
                  <li>
                    <strong>Selected word</strong>
                    <p>
                      “{influence.token.text}” at characters{' '}
                      {influence.token.start}–{influence.token.end}
                    </p>
                  </li>
                  <li>
                    <strong>Modified sentence</strong>
                    <p>{influence.masked_text}</p>
                  </li>
                  <li>
                    <strong>New embedding generated</strong>
                    <p>
                      {influence.provider_label} · {influence.model} ·{' '}
                      {formatNumber(influence.dimensions)} dimensions ·{' '}
                      {influence.latency_ms.toFixed(1)} ms
                    </p>
                  </li>
                  <li>
                    <strong>Vectors compared</strong>
                    <p>
                      Cosine similarity{' '}
                      {influence.cosine_similarity !== null
                        ? influence.cosine_similarity.toFixed(6)
                        : 'unavailable'}{' '}
                      · L2 distance {influence.l2_distance.toFixed(6)}
                    </p>
                  </li>
                </ol>
                <p className="learn-note learn-note--info">
                  Removed “{influence.token.text}”. Cosine similarity between
                  the original and modified vector:{' '}
                  <strong>
                    {influence.cosine_similarity !== null
                      ? influence.cosine_similarity.toFixed(4)
                      : 'unavailable'}
                  </strong>
                  . A lower similarity means that token influenced this
                  chunk&apos;s vector more strongly.
                </p>
                <div className="embed-influence-grid">
                  <div>
                    <span className="studio__muted">Original text</span>
                    <p>{influence.original_text}</p>
                  </div>
                  <div>
                    <span className="studio__muted">Text after removal</span>
                    <p>{influence.masked_text}</p>
                  </div>
                </div>
                <dl className="learn-facts">
                  <div>
                    <dt>Cosine similarity</dt>
                    <dd>
                      {influence.cosine_similarity !== null
                        ? influence.cosine_similarity.toFixed(6)
                        : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt>Cosine distance</dt>
                    <dd>
                      {influence.distance !== null
                        ? influence.distance.toFixed(6)
                        : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt>L2 distance</dt>
                    <dd>{influence.l2_distance.toFixed(6)}</dd>
                  </div>
                  <div>
                    <dt>Largest change</dt>
                    <dd>{influence.max_abs_delta.toFixed(6)}</dd>
                  </div>
                </dl>
                <div className="embed-influence-vectors">
                  <div>
                    <strong>Original vector preview</strong>
                    <EmbeddingBars values={influence.original_vector_values} limit={8} />
                  </div>
                  <div>
                    <strong>Modified vector preview</strong>
                    <EmbeddingBars values={influence.masked_vector_values} limit={8} />
                  </div>
                </div>
                <details className="studio__details">
                  <summary>Dimensions that changed the most</summary>
                  <div className="embed-delta-list">
                    {influence.changed_dimensions.map((item) => (
                      <span key={item.index}>
                        <em>#{item.index}</em>
                        <code>
                          {item.original.toFixed(6)} → {item.masked.toFixed(6)} (
                          {item.delta >= 0 ? '+' : ''}
                          {item.delta.toFixed(6)})
                        </code>
                      </span>
                    ))}
                  </div>
                  <p className="studio__muted">
                    These are the dimensions with the largest measured change
                    for this removal. That does not mean a dimension belongs
                    to this word.
                  </p>
                </details>
                <p className="studio__muted">{influence.note}</p>
              </div>
            ) : (
              <p className="studio__muted">
                {tokenResult?.available
                  ? 'Click a token box on the left, then run the perturbation experiment.'
                  : 'The provider does not expose token-level vectors, so the perturbation experiment is the honest way to explore word influence.'}
              </p>
            )}
          </>
        ) : null}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">5</span>
          <div>
            <h3>Compare models on the same chunk</h3>
            <p>
              Tick two or more models in step 1. Each model embeds the same
              selected chunk in its own vector space.
            </p>
          </div>
        </header>
        <div className="embed-compare-controls">
          <span className="studio__muted">
            {compareCandidates.length
              ? `${compareCandidates.length} model(s) selected: ${compareCandidates
                  .map((item) => item.model)
                  .join(', ')}`
              : 'No models ticked yet.'}
          </span>
          <button
            type="button"
            className="studio__button"
            onClick={() => void handleCompareModels()}
            disabled={compareBusy || !selectedChunk || compareCandidates.length < 2}
          >
            {compareBusy ? 'Embedding with each model…' : 'Compare models on this chunk'}
          </button>
        </div>
        {compareError ? <InlineError message={compareError} /> : null}
        {compareResult ? (
          <>
            <p className="studio__muted">{compareResult.note}</p>
            <div className="learn-note learn-note--warn">
              <strong>Each model has its own vector space</strong>
              <p>
                Do not compare raw coordinates across models, and do not treat
                more dimensions as better quality. Compare each model&apos;s
                dimensions, latency, and preview only within its own card.
              </p>
            </div>
            <p className="studio__muted">
              Chunk: {truncate(compareResult.text, 180)}
            </p>
            <div className="embed-compare-grid">
              {compareResult.results.map((result, index) => (
                <article className="learn-candidate" key={`${result.provider}-${result.model}-${index}`}>
                  <header className="learn-candidate__head">
                    <div>
                      <p className="learn-kicker">Model output</p>
                      <h4>{result.provider_label || providerTitle(result.provider)}</h4>
                      <p className="learn-candidate__model">{result.model}</p>
                    </div>
                    <StudioPill tone={result.available ? 'ok' : 'warn'}>
                      {result.available ? 'Measured · live' : 'Unavailable'}
                    </StudioPill>
                  </header>
                  {!result.available ? (
                    <p className="learn-note learn-note--warn">
                      {result.reason || 'This model could not generate a vector.'}
                    </p>
                  ) : (
                    <>
                      <dl className="learn-facts">
                        <div>
                          <dt>Dimensions</dt>
                          <dd>{formatNumber(result.dimensions ?? 0)}</dd>
                        </div>
                        <div>
                          <dt>Generation time</dt>
                          <dd>
                            {result.latency_ms !== undefined
                              ? `${result.latency_ms.toFixed(1)} ms`
                              : '—'}
                          </dd>
                        </div>
                        <div>
                          <dt>Unit length</dt>
                          <dd>
                            {result.observed_unit_length
                              ? `Observed (${result.vector_norm?.toFixed(4) ?? '—'})`
                              : `Not observed (${result.vector_norm?.toFixed(4) ?? '—'})`}
                          </dd>
                        </div>
                      </dl>
                      {result.vector_values?.length ? (
                        <>
                          <EmbeddingBars values={result.vector_values} limit={8} />
                          <FullVectorValues
                            values={result.vector_values}
                            label={`Inspect all ${formatNumber(result.vector_values.length)} vector values`}
                          />
                        </>
                      ) : null}
                      {result.explanation ? (
                        <div className="embed-compare-explainer">
                          <p>
                            <strong>How it processes text:</strong>{' '}
                            {result.explanation.processing}
                          </p>
                          <p>
                            <strong>Pooling:</strong> {result.explanation.pooling}
                          </p>
                        </div>
                      ) : null}
                    </>
                  )}
                </article>
              ))}
            </div>
          </>
        ) : null}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">6</span>
          <div>
            <h3>Similarity experiment</h3>
            <p>
              Enter two or three sentences. Their vectors are generated with
              the selected model and compared with real cosine similarity.
            </p>
          </div>
        </header>
        <form className="embed-similarity-form" onSubmit={(event) => void handleSimilarity(event)}>
          {simSentences.map((sentence, index) => (
            <label className="studio__field" key={index}>
              <span>Sentence {String.fromCharCode(65 + index)}</span>
              <input
                type="text"
                value={sentence}
                maxLength={8000}
                onChange={(event) => {
                  const next = [...simSentences]
                  next[index] = event.target.value
                  setSimSentences(next)
                  setSimilarity(null)
                }}
              />
            </label>
          ))}
          <div className="learn-form-actions">
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={() => {
                setSimSentences((current) =>
                  current.length >= 3 ? current : [...current, ''],
                )
                setSimilarity(null)
              }}
              disabled={simSentences.length >= 3}
            >
              Add sentence
            </button>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={() => {
                setSimSentences((current) =>
                  current.length <= 2 ? current : current.slice(0, -1),
                )
                setSimilarity(null)
              }}
              disabled={simSentences.length <= 2}
            >
              Remove last
            </button>
          </div>
          <div className="studio__form-actions">
            <button
              type="submit"
              className="studio__button"
              disabled={similarityBusy || !selectedModel?.available}
            >
              {similarityBusy
                ? 'Generating embeddings & scores…'
                : 'Generate embeddings & measure similarity'}
            </button>
          </div>
          {!selectedModel?.available && selectedModel ? (
            <p className="studio__muted">
              Select an available model to run this experiment.
            </p>
          ) : null}
        </form>
        {similarityError ? <InlineError message={similarityError} /> : null}
        {similarity ? (
          <div className="embed-similarity-result">
            <p className="studio__muted">
              {similarity.provider_label} · {similarity.model} ·{' '}
              {formatNumber(similarity.dimensions)} dimensions ·{' '}
              {similarity.latency_ms.toFixed(1)} ms
            </p>
            <div className="learn-note learn-note--info">
              <strong>How to read cosine similarity</strong>
              <p>
                It measures the angle between two vectors and ranges from -1 to
                1 — it is not a percentage. 1 means the same direction, 0 means
                orthogonal, and -1 means opposite. There are no universal
                “good” cutoffs; the labels below are illustrative heuristics.
              </p>
            </div>
            <div className="learn-similarities">
              {similarity.pairs.map((pair) => (
                <div className="learn-sim" key={`${pair.a}-${pair.b}`}>
                  <div className="learn-sim__label">
                    <span>
                      {String.fromCharCode(65 + pair.a)} ↔{' '}
                      {String.fromCharCode(65 + pair.b)} ·{' '}
                      {similarityInterpretation(pair.similarity)}
                    </span>
                    {truncate(similarity.sentences[pair.a]?.text ?? '', 60)} vs{' '}
                    {truncate(similarity.sentences[pair.b]?.text ?? '', 60)}
                  </div>
                  <div className="learn-sim__row">
                    <div className="learn-sim__track">
                      <span
                        className={classNames(
                          'learn-sim__fill',
                          pair.similarity < 0 && 'learn-sim__fill--negative',
                        )}
                        style={{ width: `${similarityWidth(pair.similarity)}%` }}
                      />
                    </div>
                    <code className="learn-sim__value">
                      {pair.similarity.toFixed(3)}
                    </code>
                  </div>
                </div>
              ))}
            </div>
            <p className="studio__muted">{similarity.note}</p>
            <details className="studio__details">
              <summary>Sentence vector previews</summary>
              {similarity.sentences.map((sentence) => (
                <div key={sentence.index} className="embed-sim-vector">
                  <strong>
                    {String.fromCharCode(65 + sentence.index)}:{' '}
                    {truncate(sentence.text, 100)}
                  </strong>
                  <code>{sentence.vector_preview.map((value) => value.toFixed(5)).join(', ')} …</code>
                  <span className="studio__muted">
                    {formatNumber(sentence.vector_values.length)} dims · norm{' '}
                    {sentence.norm.toFixed(4)}
                  </span>
                </div>
              ))}
            </details>
          </div>
        ) : null}
      </section>

      {OFFLINE_HASHING_ENABLED ? (
        <OfflineHashingLab dimensions={offline.dimensions ?? []} />
      ) : null}

      {lastRun ? (
        <details className="studio__details">
          <summary>Save this embedding experiment</summary>
          <SaveExperimentForm
            kind="embedding"
            documentId={documentId}
            documentTitle={documentTitle || documentLabel}
            defaultName={`Embedding · ${lastRun.model} · ${lastRun.dimensions} dims`}
            config={{
              embedding: {
                document_id: documentId,
                model_id: lastRun.model_id,
                dimensions: lastRun.dimensions,
                embedded_chunks: lastRun.embedded_count,
              },
            }}
            metrics={{
              chunks: lastRun.embedded_count,
              dimensions: lastRun.dimensions,
              vectors: lastRun.persisted?.vector_count ?? 0,
              latency_ms: lastRun.latency_ms,
            }}
          />
        </details>
      ) : null}
    </div>
  )
}
