import { useMemo, useState } from 'react'

import { compareStudioEmbeddingModels } from '../../../api/studio'
import type { StudioEmbeddingModelComparison } from '../../../api/studio'
import { classNames } from '../../../lib/format'
import { OFFLINE_HASHING_ENABLED } from '../../../lib/features'
import { formatNumber } from '../../../lib/studio'
import { InlineError, StudioPill } from '../StudioUi'
import ConceptPlayer from './ConceptPlayer'
import type { ConceptModes, WatchStep } from './ConceptPlayer'
import { hashFeatures, hashWords, simulateHashVector } from './simulations'
import { ConceptVectorBars, ConceptVectorGrid } from './VectorVisuals'

const DEFAULT_TEXT = 'The desktop app will not connect'

function FeatureChips({ text, limit = 20 }: { text: string; limit?: number }) {
  const items = hashFeatures(text).slice(0, limit)
  return (
    <div className="learn-chip-row">
      {items.map((item, index) => (
        <span
          className={classNames(
            'learn-chip',
            index >= hashWords(text).length && 'learn-chip--info',
          )}
          key={`${item}-${index}`}
        >
          {item}
        </span>
      ))}
    </div>
  )
}

function VectorDemo({ text, dimensions }: { text: string; dimensions: number }) {
  const vector = simulateHashVector(text, dimensions)
  const nonzero = vector.filter((value) => value !== 0).length
  return (
    <div className="learn-stack">
      <div className="learn-chip-row">
        <StudioPill tone="info">{formatNumber(dimensions)} dimensions</StudioPill>
        <StudioPill tone="muted">{nonzero} non-zero positions</StudioPill>
      </div>
      <ConceptVectorBars values={vector} />
      <p className="studio__muted">
        Illustrative browser hash: each word and word pair lands in a signed
        position, then the vector is normalized. This is not backend output and
        not a semantic model.
      </p>
    </div>
  )
}

function EmbeddingExperiment() {
  const [text, setText] = useState(DEFAULT_TEXT)
  const [dimensions, setDimensions] = useState(16)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<StudioEmbeddingModelComparison | null>(
    null,
  )

  async function run(): Promise<void> {
    if (!text.trim()) {
      setError('Enter some text to embed.')
      return
    }
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const response = await compareStudioEmbeddingModels({
        text: text.trim(),
        models: [
          {
            provider: 'fake',
            model: 'fake-hash-v1',
            dimensions,
          },
        ],
      })
      setResult(response)
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : 'The backend embedding request failed.',
      )
    } finally {
      setBusy(false)
    }
  }

  const output = result?.results[0]
  return (
    <div className="learn-stack">
      <label className="studio__field">
        <span>Text to embed with the real backend</span>
        <textarea
          rows={2}
          value={text}
          maxLength={8000}
          onChange={(event) => {
            setText(event.target.value)
            setResult(null)
          }}
        />
      </label>
      <div className="studio__form-row">
        <label className="studio__field studio__field--narrow">
          <span>Dimensions</span>
          <select
            value={String(dimensions)}
            onChange={(event) => {
              setDimensions(Number(event.target.value))
              setResult(null)
            }}
          >
            {[8, 16, 32, 64].map((value) => (
              <option value={String(value)} key={value}>
                {value} dimensions
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="studio__form-actions">
        <button
          type="button"
          className="studio__button"
          onClick={() => void run()}
          disabled={busy || !text.trim()}
        >
          {busy ? 'Running backend hash…' : 'Run backend hash embedding'}
        </button>
      </div>
      {error ? <InlineError message={error} /> : null}
      {output ? (
        <div className="learn-stack">
          <div className="learn-chip-row">
            <StudioPill tone="ok">
              {output.provider_label || output.provider} · {output.model}
            </StudioPill>
            <StudioPill tone="info">
              {formatNumber(output.dimensions ?? 0)} dimensions
            </StudioPill>
            <StudioPill tone="muted">
              {output.latency_ms?.toFixed(1) ?? '—'} ms
            </StudioPill>
            <StudioPill tone="warn">Offline hash · non-semantic</StudioPill>
          </div>
          <ConceptVectorBars values={output.vector_values ?? []} />
          <details className="studio__details">
            <summary>Advanced: all returned dimensions</summary>
            <ConceptVectorGrid
              values={output.vector_values ?? []}
              label="Full backend hash vector"
            />
          </details>
        </div>
      ) : null}
      <p className="studio__muted">
        This calls the real backend offline hash. For Gemini semantic
        embeddings, use the model selector and generation controls in this
        stage.
      </p>
    </div>
  )
}

export default function EmbeddingConcept({
  initialMode,
}: {
  initialMode?: 'watch' | 'explore' | 'experiment'
}) {
  const [exploreText, setExploreText] = useState(DEFAULT_TEXT)
  const [dimensions, setDimensions] = useState(16)

  const watchSteps = useMemo<WatchStep[]>(
    () => [
      {
        title: 'Text is the input',
        detail:
          'An embedding model receives text. The chunk boundaries were already decided in Stage 2.',
        visual: (
          <div className="chunk-demo">
            <div className="chunk-demo__document">{DEFAULT_TEXT}</div>
          </div>
        ),
      },
      {
        title: 'Features are extracted',
        detail:
          'A tokenizer (or the offline probe) turns text into units. The offline probe uses words and adjacent word pairs; real models use learned subword tokens.',
        visual: <FeatureChips text={DEFAULT_TEXT} />,
      },
      {
        title: 'Each feature is hashed',
        detail:
          'A hash function maps a feature to a number. The same feature always gets the same number, which is why the output is deterministic.',
        visual: (
          <div className="concept-flow chunk-strategy-flow">
            {['feature', 'hash', 'position', 'sign'].map((label, index) => (
              <div className="concept-flow__node" key={label}>
                <span>{index + 1}</span>
                <strong>{label}</strong>
              </div>
            ))}
          </div>
        ),
      },
      {
        title: 'Values land in positions',
        detail:
          'The vector is a row of positions (dimensions). Each hashed feature adds a signed count to one position. Different features can collide in the same position.',
        visual: <VectorDemo text={DEFAULT_TEXT} dimensions={16} />,
      },
      {
        title: 'Normalize for comparison',
        detail:
          'The vector is scaled to unit length so cosine similarity compares direction rather than magnitude.',
        visual: <VectorDemo text={DEFAULT_TEXT} dimensions={16} />,
      },
      {
        title: 'Meaning depends on the model',
        detail:
          'The offline hash reflects shared words, not meaning. A trained semantic model places related meanings closer together.',
        visual: (
          <div className="learn-grid learn-grid--two">
            <div className="learn-note learn-note--warn">
              <strong>Offline hash</strong>
              <p>Deterministic, fast, non-semantic. Good for plumbing.</p>
            </div>
            <div className="learn-note learn-note--info">
              <strong>Semantic model</strong>
              <p>Learned vectors. Related meanings can be close without shared words.</p>
            </div>
          </div>
        ),
      },
    ],
    [],
  )

  const modes: ConceptModes = {
    watch: { steps: watchSteps },
    explore: {
      controls: (
        <div className="learn-stack">
          <label className="studio__field">
            <span>Text to embed</span>
            <textarea
              rows={2}
              value={exploreText}
              onChange={(event) => setExploreText(event.target.value)}
            />
          </label>
          <label className="studio__field studio__field--narrow">
            <span>Dimensions</span>
            <select
              value={String(dimensions)}
              onChange={(event) => setDimensions(Number(event.target.value))}
            >
              {[8, 16, 32].map((value) => (
                <option value={String(value)} key={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
        </div>
      ),
      visual: <VectorDemo text={exploreText} dimensions={dimensions} />,
      note: 'Explore uses a simplified browser hash for learning. Experiment calls the real backend.',
    },
    experiment: {
      content: <EmbeddingExperiment />,
      note: 'The real backend call returns actual vector values, dimensions and latency.',
    },
  }
  if (!OFFLINE_HASHING_ENABLED) {
    delete modes.experiment
  }

  return (
    <ConceptPlayer
      title="Text becomes a vector"
      subtitle="Watch features turn into numbered positions, then compare a real backend output."
      modes={modes}
      initialMode={initialMode}
      testId="concept-embedding"
    />
  )
}
