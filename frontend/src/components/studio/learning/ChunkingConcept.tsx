import { useMemo, useState } from 'react'

import { getStudioDocument } from '../../../api/studio'
import type { StudioUploadDocument } from '../../../api/studio'
import { classNames } from '../../../lib/format'
import { formatNumber } from '../../../lib/studio'
import { EmptyState, InlineError, StudioPill } from '../StudioUi'
import { useStudioResource } from '../useStudioResource'
import ConceptPlayer from './ConceptPlayer'
import type { ConceptModes, WatchStep } from './ConceptPlayer'
import { simulateFixedChunks } from './simulations'

const SAMPLE_TEXT =
  'Chunking splits a document into smaller passages. Overlap repeats the end of one chunk at the start of the next so a sentence cut by a boundary can still be found. Small chunks are precise but lose context; large chunks keep context but dilute the match.'

function ChunkRuler({
  text,
  size,
  overlap,
}: {
  text: string
  size: number
  overlap: number
}) {
  const chunks = simulateFixedChunks(text, size, overlap)
  const length = Math.max(1, text.length)
  return (
    <div className="chunk-ruler">
      <div className="chunk-ruler__bar" aria-label="Chunk positions">
        {chunks.map((chunk) => (
          <span
            className={`chunk-ruler__span chunk-ruler__span--${chunk.index % 6}`}
            key={chunk.index}
            style={{
              left: `${(chunk.start / length) * 100}%`,
              width: `${((chunk.end - chunk.start) / length) * 100}%`,
            }}
            title={`Chunk ${chunk.index + 1}: characters ${chunk.start}–${chunk.end}`}
          >
            {chunk.index + 1}
          </span>
        ))}
      </div>
      <div className="chunk-ruler__legend">
        <span>{chunks.length} chunk(s)</span>
        <span>
          size {size} · overlap {overlap}
        </span>
      </div>
      <div className="chunk-ruler__chunks">
        {chunks.slice(0, 8).map((chunk) => (
          <article className="chunk-ruler__chunk" key={chunk.index}>
            <header>
              <strong>Chunk {chunk.index + 1}</strong>
              <span className="studio__muted">
                chars {chunk.start}–{chunk.end}
              </span>
            </header>
            <p>{chunk.text}</p>
          </article>
        ))}
      </div>
      {chunks.length > 8 ? (
        <p className="studio__muted">Showing the first 8 chunks.</p>
      ) : null}
    </div>
  )
}

function ChunkingExperiment({ document }: { document?: StudioUploadDocument }) {
  const documentId = document?.document_id || ''
  const resource = useStudioResource(() =>
    documentId ? getStudioDocument(documentId) : Promise.resolve(null),
  )
  if (!documentId) {
    return (
      <EmptyState title="No document selected.">
        Upload a document and run Stage 2 chunking to see real stored chunks.
      </EmptyState>
    )
  }
  if (resource.busy && !resource.data) {
    return (
      <div className="studio__loading" role="status">
        <span className="spinner" aria-hidden="true" />
        Loading stored chunks for {document?.filename || documentId}…
      </div>
    )
  }
  if (resource.error) {
    return <InlineError message={resource.error} onRetry={resource.reload} />
  }
  const chunks = resource.data?.chunks ?? []
  return (
    <div className="learn-stack">
      <div className="learn-chip-row">
        <StudioPill tone="ok">{document?.filename || documentId}</StudioPill>
        <StudioPill tone={chunks.length ? 'info' : 'muted'}>
          {formatNumber(chunks.length)} stored chunk(s)
        </StudioPill>
        {document?.chunking?.active_strategy ? (
          <StudioPill tone="info">
            {String(document.chunking.active_strategy)}
          </StudioPill>
        ) : null}
      </div>
      {chunks.length ? (
        chunks.slice(0, 5).map((chunk) => (
          <article className="chunk-ruler__chunk" key={chunk.chunk_id}>
            <header>
              <strong>Chunk {chunk.ordinal}</strong>
              <span className="studio__muted">
                {formatNumber(chunk.char_count)} chars
                {chunk.page !== null ? ` · p.${chunk.page}` : ''}
              </span>
            </header>
            <p>{chunk.content}</p>
          </article>
        ))
      ) : (
        <EmptyState title="No active chunks stored yet.">
          Run chunking in the real lab below.
        </EmptyState>
      )}
      {chunks.length > 5 ? (
        <p className="studio__muted">
          Showing the first 5 of {formatNumber(chunks.length)} chunks. Use the
          real lab below for the complete result.
        </p>
      ) : null}
    </div>
  )
}

export default function ChunkingConcept({
  document,
  initialMode,
}: {
  document?: StudioUploadDocument
  initialMode?: 'watch' | 'explore' | 'experiment'
}) {
  const [text, setText] = useState(SAMPLE_TEXT)
  const [size, setSize] = useState(60)
  const [overlap, setOverlap] = useState(10)

  const watchSteps = useMemo<WatchStep[]>(
    () => [
      {
        title: 'Start with one text',
        detail:
          'The loader normalizes the document into text. Nothing has been split yet.',
        visual: (
          <div className="chunk-demo">
            <div className="chunk-demo__document">{SAMPLE_TEXT}</div>
          </div>
        ),
      },
      {
        title: 'Cut at a fixed size',
        detail:
          'With overlap 0, each chunk starts where the previous one ended. The window can cut through a word or sentence.',
        visual: <ChunkRuler text={SAMPLE_TEXT} size={60} overlap={0} />,
      },
      {
        title: 'Add overlap',
        detail:
          'Overlap repeats the end of one chunk at the start of the next. The shared text helps a sentence that crossed a boundary stay searchable.',
        visual: <ChunkRuler text={SAMPLE_TEXT} size={60} overlap={18} />,
      },
      {
        title: 'Smarter boundaries',
        detail:
          'Recursive chunking first tries paragraph breaks, then lines, sentences and words. It only uses a smaller separator when a piece is still too large.',
        visual: (
          <div className="concept-flow chunk-strategy-flow">
            {['Paragraph', 'Line', 'Sentence', 'Word', 'Character'].map(
              (label, index) => (
                <div
                  className={classNames(
                    'concept-flow__node',
                    index === 0 && 'concept-flow__node--active',
                  )}
                  key={label}
                >
                  <span>{index + 1}</span>
                  <strong>{label}</strong>
                </div>
              ),
            )}
          </div>
        ),
      },
      {
        title: 'Choose the trade-off',
        detail:
          'Small chunks are precise but lose surrounding context. Large chunks keep context but can dilute what a match is about. Overlap costs storage and repeated text.',
        visual: (
          <div className="learn-grid learn-grid--two">
            <div className="learn-note learn-note--info">
              <strong>Small chunks</strong>
              <p>Focused matches, less context, more chunks.</p>
            </div>
            <div className="learn-note">
              <strong>Large chunks</strong>
              <p>More context, broader matches, fewer chunks.</p>
            </div>
          </div>
        ),
      },
    ],
    [],
  )

  const modes: ConceptModes = {
    watch: {
      steps: watchSteps,
      note: 'The ruler is a real fixed-size split of the sample text, not a backend result.',
    },
    explore: {
      controls: (
        <div className="learn-stack">
          <label className="studio__field">
            <span>Text to split</span>
            <textarea
              rows={3}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          <div className="studio__form-row">
            <label className="studio__field">
              <span>Chunk size: {size}</span>
              <input
                type="range"
                min={20}
                max={140}
                value={size}
                onChange={(event) => {
                  const next = Number(event.target.value)
                  setSize(next)
                  setOverlap((current) => Math.min(current, next - 1))
                }}
              />
            </label>
            <label className="studio__field">
              <span>Overlap: {overlap}</span>
              <input
                type="range"
                min={0}
                max={Math.max(0, size - 1)}
                value={overlap}
                onChange={(event) => setOverlap(Number(event.target.value))}
              />
            </label>
          </div>
        </div>
      ),
      visual: <ChunkRuler text={text} size={size} overlap={overlap} />,
      note: 'This simulation runs the fixed-size splitter in your browser. The backend lab below runs the real chunker and persists active chunks.',
    },
    experiment: {
      content: <ChunkingExperiment document={document} />,
      note: 'These chunks come from the stored document detail, not from a simulation.',
    },
  }

  return (
    <ConceptPlayer
      title="Chunking and overlap"
      subtitle="See how one document becomes focused passages before embedding."
      modes={modes}
      initialMode={initialMode}
      testId="concept-chunking"
    />
  )
}
