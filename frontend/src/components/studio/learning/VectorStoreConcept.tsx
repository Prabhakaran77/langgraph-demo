import { useState } from 'react'

import type { StudioUploadDocument, StudioVectorStore } from '../../../api/studio'
import { classNames } from '../../../lib/format'
import { formatNumber } from '../../../lib/studio'
import { EmptyState, StudioPill } from '../StudioUi'
import ConceptPlayer from './ConceptPlayer'
import type { ConceptModes, WatchStep } from './ConceptPlayer'
import { SAMPLE_POINTS, SAMPLE_QUERY, rankNearest } from './simulations'

import { ConceptVectorBars, ConceptVectorGrid } from './VectorVisuals'

const VECTOR_NODES = [
  'Chunk',
  'Embedding',
  'Metadata',
  'Insert',
  'Index',
  'Query',
  'Top-k',
] as const

function VectorFlow({ active }: { active: number }) {
  return (
    <div className="concept-flow rag-flow" aria-label="Vector storage flow">
      {VECTOR_NODES.map((label, index) => (
        <div
          className={classNames(
            'concept-flow__node',
            index === active && 'concept-flow__node--active',
            index < active && 'concept-flow__node--done',
          )}
          key={label}
        >
          <span>{index + 1}</span>
          <strong>{label}</strong>
        </div>
      ))}
    </div>
  )
}

function ExploreVectors() {
  const [k, setK] = useState(3)
  const nearest = rankNearest(k)
  const nearestIds = new Set(nearest.map((point) => point.id))
  return (
    <div className="learn-stack">
      <label className="studio__field studio__field--narrow">
        <span>Nearest neighbours to return: {k}</span>
        <input
          type="range"
          min={1}
          max={6}
          value={k}
          onChange={(event) => setK(Number(event.target.value))}
        />
      </label>
      <div className="vector-scatter-wrap">
        <svg
          className="vector-scatter"
          viewBox="0 0 100 100"
          role="img"
          aria-label="Illustrative two-dimensional vector space"
        >
          {nearest.map((point) => (
            <line
              key={`line-${point.id}`}
              x1={SAMPLE_QUERY.x}
              y1={SAMPLE_QUERY.y}
              x2={point.x}
              y2={point.y}
              className="vector-scatter__line"
            />
          ))}
          {SAMPLE_POINTS.map((point) => (
            <g key={point.id}>
              <circle
                cx={point.x}
                cy={point.y}
                r={nearestIds.has(point.id) ? 4.2 : 3}
                className={classNames(
                  'vector-scatter__point',
                  nearestIds.has(point.id) && 'vector-scatter__point--near',
                )}
              />
              <text x={point.x + 5} y={point.y + 2} className="vector-scatter__label">
                {point.id}
              </text>
            </g>
          ))}
          <rect
            x={SAMPLE_QUERY.x - 2.4}
            y={SAMPLE_QUERY.y - 2.4}
            width={4.8}
            height={4.8}
            transform={`rotate(45 ${SAMPLE_QUERY.x} ${SAMPLE_QUERY.y})`}
            className="vector-scatter__query"
          />
          <text x={SAMPLE_QUERY.x + 5} y={SAMPLE_QUERY.y - 4} className="vector-scatter__label">
            query
          </text>
        </svg>
      </div>
      <div className="learn-stack">
        {nearest.map((point, index) => (
          <div className="rag-explore__item rag-explore__item--selected" key={point.id}>
            <span>#{index + 1}</span>
            <strong>{point.label}</strong>
            <div className="rag-explore__track">
              <span style={{ width: `${Math.max(6, 100 - point.distance)}%` }} />
            </div>
            <code>{point.distance.toFixed(1)}</code>
            <em>selected</em>
          </div>
        ))}
      </div>
      <p className="studio__muted">
        Illustrative points in two dimensions using Euclidean distance. Real
        pgvector records use cosine similarity over 1,536-dimensional vectors.
      </p>
    </div>
  )
}

function VectorExperiment({
  store,
  document,
}: {
  store: StudioVectorStore | null
  document?: StudioUploadDocument
}) {
  const session = store?.session
  const records =
    session?.documents.flatMap((item) =>
      (item.vectors ?? []).map((vector) => ({
        ...vector,
        filename: item.filename,
      })),
    ) ?? []
  const record = records[0]
  const backend =
    session?.backend === 'pgvector'
      ? 'PostgreSQL + pgvector'
      : session?.process_local
        ? 'Temporary process memory'
        : 'Not captured'
  return (
    <div className="learn-stack">
      <div className="learn-chip-row">
        <StudioPill tone={session?.backend === 'pgvector' ? 'ok' : 'warn'}>
          {backend}
        </StudioPill>
        <StudioPill tone="muted">
          {formatNumber(session?.document_count ?? 0)} document(s)
        </StudioPill>
        <StudioPill tone="muted">
          {formatNumber(records.length)} record(s)
        </StudioPill>
      </div>
      {record ? (
        <article className="vector-record vector-record--compact">
          <header className="learn-record-detail__head">
            <div>
              <p className="learn-kicker">Actual pgvector record</p>
              <h4>
                Chunk {record.ordinal ?? '?'} ·{' '}
                {record.filename || document?.filename || 'Uploaded document'}
              </h4>
              <p className="studio__muted">
                {record.section || 'Whole document'}
                {record.page !== null && record.page !== undefined
                  ? ` · page ${record.page}`
                  : ''}
              </p>
            </div>
            <StudioPill tone="ok">
              {formatNumber(record.dimensions)} dims
            </StudioPill>
          </header>
          <pre className="studio__chunk-text">
            {record.content || record.content_preview || 'Content not captured'}
          </pre>
          <dl className="learn-facts">
            <div>
              <dt>Chunk ID</dt>
              <dd>
                <code>{record.chunk_id}</code>
              </dd>
            </div>
            <div>
              <dt>Model</dt>
              <dd>{record.model || 'Not reported'}</dd>
            </div>
            <div>
              <dt>Stored in</dt>
              <dd>{backend}</dd>
            </div>
          </dl>
          <ConceptVectorBars values={record.vector_preview ?? []} />
          <details className="studio__details">
            <summary>Advanced: full stored vector</summary>
            {record.vector_values?.length ? (
              <ConceptVectorGrid
                values={record.vector_values}
                label="Full stored vector"
              />
            ) : (
              <p className="studio__muted">Full vector values not captured.</p>
            )}
          </details>
        </article>
      ) : (
        <EmptyState title="No stored records returned.">
          Generate embeddings in Stage 3 to create persistent records.
        </EmptyState>
      )}
      <p className="studio__muted">
        Values come from the vector-store API response, not from a simulation.
      </p>
    </div>
  )
}

export default function VectorStoreConcept({
  store,
  document,
  initialMode,
}: {
  store: StudioVectorStore | null
  document?: StudioUploadDocument
  initialMode?: 'watch' | 'explore' | 'experiment'
}) {
  const steps: WatchStep[] = [
    {
      title: 'A chunk is text',
      detail:
        'Stage 2 produces a passage. It is the unit that will be embedded and retrieved.',
      visual: <VectorFlow active={0} />,
    },
    {
      title: 'The chunk becomes an embedding',
      detail:
        'The model turns the passage into a list of numbers. One chunk produces one vector in one model space.',
      visual: <VectorFlow active={1} />,
    },
    {
      title: 'Metadata travels with it',
      detail:
        'Chunk ID, document, page, section, model, dimensions and access tags are stored beside the vector so results can be explained and authorized.',
      visual: <VectorFlow active={2} />,
    },
    {
      title: 'Insert the record',
      detail:
        'The vector and metadata are written to a vector store. In this app that is PostgreSQL + pgvector for uploads, separate from the shared FAISS corpus index.',
      visual: <VectorFlow active={3} />,
    },
    {
      title: 'Build an index',
      detail:
        'pgvector maintains a vector index (HNSW cosine) so nearest-neighbour search does not have to scan every row.',
      visual: <VectorFlow active={4} />,
    },
    {
      title: 'Embed the query',
      detail:
        'At search time the question is embedded with the same model and dimensions used for the documents. A different model would put the query in a different space.',
      visual: <VectorFlow active={5} />,
    },
    {
      title: 'Return nearest neighbours',
      detail:
        'The store ranks stored vectors by cosine similarity, applies tenant/ACL checks, and returns the top-k chunks as citations.',
      visual: <VectorFlow active={6} />,
    },
  ]

  const modes: ConceptModes = {
    watch: {
      steps,
      note: 'The flow is conceptual. Actual stored values appear in Experiment.',
    },
    explore: {
      controls: null,
      visual: <ExploreVectors />,
      note: 'Change k to see which neighbours would be returned.',
    },
    experiment: {
      content: <VectorExperiment store={store} document={document} />,
      note: 'This tab reads the same backend payload used by the Vector Storage stage.',
    },
  }

  return (
    <ConceptPlayer
      title="Vector storage and nearest-neighbour search"
      subtitle="See why a vector database stores more than numbers, and how a query finds the closest records."
      modes={modes}
      initialMode={initialMode}
      testId="concept-vector-store"
    />
  )
}
