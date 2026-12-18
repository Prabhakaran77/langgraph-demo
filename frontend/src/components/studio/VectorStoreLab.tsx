import { useState } from 'react'

import type {
  StudioFaissStatus,
  StudioSessionVector,
  StudioSessionVectorDocument,
  StudioUploadDocument,
  StudioVectorStore,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import {
  asRecord,
  formatNumber,
  valueText,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  UnavailableNotice,
} from './StudioUi'

interface VectorStoreLabProps {
  store: StudioVectorStore | null
  document?: StudioUploadDocument
  busy: boolean
  error: string
  onRefresh: () => void
}

const CHAIN_STEPS = [
  {
    id: 'document',
    title: 'Document',
    text: 'The original file. It is the source everything else is built from.',
  },
  {
    id: 'text',
    title: 'Text',
    text: 'The loader reads the file and normalizes the text: Unicode, whitespace, and clean PDF pages.',
  },
  {
    id: 'chunk',
    title: 'Chunk',
    text: 'Stage 2 splits the text into smaller passages so a search can return a focused piece instead of a whole document.',
  },
  {
    id: 'embedding',
    title: 'Embedding',
    text: 'Stage 3 turns each chunk into a list of numbers (a vector). Chunks with related meaning end up pointing in similar directions.',
  },
  {
    id: 'metadata',
    title: 'Metadata',
    text: 'The chunk is paired with provenance such as page, section, and its position so a result can be explained.',
  },
  {
    id: 'stored',
    title: 'Stored record',
    text: 'The vector and its metadata are stored together for this session. A search compares the query vector with these stored vectors.',
  },
] as const

function FullVectorValues({ values, label }: { values: number[]; label: string }) {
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

function SessionVectorDetail({
  vector,
  document,
}: {
  vector: StudioSessionVector
  document: StudioSessionVectorDocument
}) {
  const preview = vector.vector_preview ?? []
  return (
    <article className="learn-record-detail" aria-live="polite">
      <header className="learn-record-detail__head">
        <div>
          <p className="learn-kicker">Session vector</p>
          <h4>
            Chunk {vector.ordinal ?? '?'} · {document.filename || document.title}
          </h4>
          <p className="studio__muted">
            {vector.section || 'Whole document'}
            {vector.page !== null && vector.page !== undefined
              ? ` · page ${vector.page}`
              : ''}
          </p>
        </div>
        <StudioPill tone="info">
          {formatNumber(vector.dimensions)}-dimensional vector
        </StudioPill>
      </header>

      <div className="learn-record-chain">
        <div className="learn-record-chain__item">
          <span>Chunk</span>
          <p>
            {vector.content_preview}
            {vector.content_truncated ? '…' : ''}
          </p>
        </div>
        <div className="learn-record-chain__item">
          <span>Embedding</span>
          {preview.length ? (
            <>
              <VectorBars values={preview} />
              <p className="studio__muted">
                The session store previews the first {preview.length} of{' '}
                {formatNumber(vector.dimensions)} dimensions.
              </p>
            </>
          ) : (
            <p className="learn-note learn-note--warn">
              No vector preview was returned for this record.
            </p>
          )}
        </div>
        <div className="learn-record-chain__item">
          <span>Stored record</span>
          <p>
            This vector is stored for the current session only, scoped to your
            access fingerprint. Shared FAISS and pgvector are never modified by
            this workflow.
          </p>
          <details className="studio__details">
            <summary>Technical record details</summary>
            <KeyValueList
              data={{
                chunk_id: vector.chunk_id,
                dimensions: vector.dimensions,
                vector_norm: vector.vector_norm ?? null,
                provider: vector.provider || '',
                model: vector.model || '',
                char_count: vector.char_count ?? null,
                created_at: vector.created_at || '',
              }}
            />
          </details>
        </div>
      </div>
    </article>
  )
}

function SessionVectors({
  sessionDocument,
  busy,
}: {
  sessionDocument: StudioSessionVectorDocument
  busy: boolean
}) {
  const [selectedKey, setSelectedKey] = useState('')
  const vectors = sessionDocument.vectors ?? []
  const selected =
    vectors.find(
      (vector, index) => (vector.chunk_id || `vector-${index}`) === selectedKey,
    ) ?? vectors[0]
  const workflow = asRecord(sessionDocument.workflow_embedding)
  return (
    <div className="learn-stack">
      <div className="learn-result-head">
        <div>
          <p className="learn-kicker">Your workflow data</p>
          <h4>{sessionDocument.filename || sessionDocument.title}</h4>
        </div>
        <StudioPill tone="ok">
          {formatNumber(sessionDocument.vector_count)} session vector(s)
        </StudioPill>
      </div>
      <dl className="learn-facts">
        <div>
          <dt>Embedding model</dt>
          <dd>{valueText(workflow.model, 'Not reported')}</dd>
        </div>
        <div>
          <dt>Dimensions</dt>
          <dd>{formatNumber(workflow.dimensions)}</dd>
        </div>
        <div>
          <dt>Active chunks</dt>
          <dd>{formatNumber(sessionDocument.chunk_count)}</dd>
        </div>
        <div>
          <dt>Stored vectors</dt>
          <dd>{formatNumber(sessionDocument.vector_count)}</dd>
        </div>
      </dl>
      <div className="learn-record-list" role="list">
        {vectors.map((vector, index) => {
          const key = vector.chunk_id || `vector-${index}`
          const active = selected === vector
          return (
            <button
              type="button"
              role="listitem"
              key={key}
              className={classNames('learn-record', active && 'learn-record--active')}
              aria-pressed={active}
              onClick={() => setSelectedKey(key)}
            >
              <span className="learn-record__head">
                <strong>Chunk {vector.ordinal ?? index + 1}</strong>
                <span className="learn-record__meta">
                  {vector.section || 'Whole document'}
                  {vector.page !== null && vector.page !== undefined
                    ? ` · p.${vector.page}`
                    : ''}
                </span>
              </span>
              <span className="learn-record__preview">
                {vector.content_preview}
                {vector.content_truncated ? '…' : ''}
              </span>
              <span className="learn-record__tags">
                <span className="studio__tag">
                  {formatNumber(vector.dimensions)} dims
                </span>
                {vector.vector_preview?.length ? (
                  <span className="studio__tag">vector stored</span>
                ) : null}
              </span>
            </button>
          )
        })}
      </div>
      {selected ? (
        <SessionVectorDetail vector={selected} document={sessionDocument} />
      ) : null}
      {busy ? <p className="studio__muted">Refreshing session vectors…</p> : null}
    </div>
  )
}

function FaissRecordDetail({
  chunk,
  faiss,
}: {
  chunk: NonNullable<StudioFaissStatus['chunks']>[number]
  faiss: StudioFaissStatus
}) {
  const fullValues = chunk.vector_values ?? []
  const previewValues = chunk.vector_preview ?? []
  const shownValues = fullValues.length ? fullValues : previewValues
  const dimension = chunk.vector_dimension ?? faiss.embedding?.dimension ?? 0
  const vectorsAvailable = Boolean(faiss.vectors?.available)

  return (
    <article className="learn-record-detail" aria-live="polite">
      <header className="learn-record-detail__head">
        <div>
          <p className="learn-kicker">Shared index record</p>
          <h4>{chunk.title || 'Untitled document'}</h4>
          <p className="studio__muted">
            {chunk.section || 'Whole document'}
            {chunk.page !== null ? ` · page ${chunk.page}` : ''}
          </p>
        </div>
        <StudioPill tone="muted">
          {formatNumber(dimension)}-dimensional vector
        </StudioPill>
      </header>

      <div className="learn-record-chain">
        <div className="learn-record-chain__item">
          <span>Document</span>
          <strong>{chunk.title || 'Untitled document'}</strong>
        </div>
        <div className="learn-record-chain__item">
          <span>Chunk</span>
          <p>
            {chunk.content_preview}
            {chunk.content_truncated ? '…' : ''}
          </p>
        </div>
        <div className="learn-record-chain__item">
          <span>Embedding</span>
          {shownValues.length ? (
            <>
              <VectorBars values={shownValues.slice(0, 12)} />
              {fullValues.length > 12 ? (
                <FullVectorValues
                  values={fullValues}
                  label={`Inspect all ${formatNumber(fullValues.length)} stored vector values`}
                />
              ) : null}
              {!fullValues.length && previewValues.length ? (
                <p className="studio__muted">
                  {vectorsAvailable
                    ? 'Full vector values are reconstructed for a bounded number of records; this record shows its first dimensions.'
                    : faiss.vectors?.reason ||
                      'Only a short vector preview is available for this index.'}
                </p>
              ) : null}
            </>
          ) : (
            <p className="studio__muted">
              {vectorsAvailable
                ? 'No reconstructed vector was returned for this record.'
                : faiss.vectors?.reason ||
                  'Raw vector values are held by the index and are not reconstructed by this inspection.'}
            </p>
          )}
        </div>
        <div className="learn-record-chain__item">
          <span>Metadata</span>
          <dl className="learn-facts">
            <div>
              <dt>Section</dt>
              <dd>{chunk.section || 'Whole document'}</dd>
            </div>
            <div>
              <dt>Page</dt>
              <dd>{chunk.page !== null ? chunk.page : 'Not reported'}</dd>
            </div>
            <div>
              <dt>Access</dt>
              <dd>Visible because this record passed the permission check.</dd>
            </div>
          </dl>
          <details className="studio__details">
            <summary>Technical record details</summary>
            <KeyValueList
              data={{
                chunk_id: chunk.chunk_id,
                document_id: chunk.document_id,
                version: chunk.version,
                strategy: chunk.strategy,
                tenant_id: chunk.tenant_id,
                acl_tags: chunk.acl_tags,
                content_truncated: chunk.content_truncated,
              }}
            />
          </details>
        </div>
      </div>
    </article>
  )
}

function SharedFaissSection({ faiss }: { faiss: StudioFaissStatus }) {
  const [selectedKey, setSelectedKey] = useState('')
  if (!faiss.available) {
    return (
      <UnavailableNotice
        title="No shared vector index is attached"
        reason={
          faiss.reason ||
          'No configured FAISS vector store is attached to this runtime.'
        }
      />
    )
  }
  const chunks = faiss.chunks ?? []
  const selectedChunk =
    chunks.find(
      (chunk, index) =>
        (chunk.chunk_id || `${chunk.document_id}-${index}`) === selectedKey,
    ) ?? chunks[0]
  return (
    <div className="learn-stack">
      <p className="studio__muted">
        These are real chunks from the shared corpus stored with their vectors.
        Only records your account is allowed to see are listed. They are
        reference material and are not created or changed by this workflow.
      </p>
      {chunks.length ? (
        <>
          <div className="learn-record-list" role="list">
            {chunks.map((chunk, index) => {
              const key = chunk.chunk_id || `${chunk.document_id}-${index}`
              const active = selectedChunk === chunk
              return (
                <button
                  type="button"
                  role="listitem"
                  key={key}
                  className={classNames(
                    'learn-record',
                    active && 'learn-record--active',
                  )}
                  aria-pressed={active}
                  onClick={() => setSelectedKey(key)}
                >
                  <span className="learn-record__head">
                    <strong>{chunk.title || 'Untitled document'}</strong>
                    <span className="learn-record__meta">
                      {chunk.section || 'Whole document'}
                      {chunk.page !== null ? ` · p.${chunk.page}` : ''}
                    </span>
                  </span>
                  <span className="learn-record__preview">
                    {chunk.content_preview}
                    {chunk.content_truncated ? '…' : ''}
                  </span>
                  <span className="learn-record__tags">
                    {chunk.vector_dimension ? (
                      <span className="studio__tag">
                        {formatNumber(chunk.vector_dimension)} dims
                      </span>
                    ) : null}
                    {chunk.vector_preview?.length ? (
                      <span className="studio__tag">vector stored</span>
                    ) : null}
                  </span>
                </button>
              )
            })}
          </div>
          {faiss.chunks_truncated ? (
            <p className="studio__muted">
              Showing the first {chunks.length} records; the index contains more
              authorized chunks.
            </p>
          ) : null}
          {selectedChunk ? (
            <FaissRecordDetail chunk={selectedChunk} faiss={faiss} />
          ) : null}
        </>
      ) : (
        <EmptyState title="No authorized vector records to inspect.">
          The shared index has no chunks visible to your account, or it is
          empty.
        </EmptyState>
      )}
    </div>
  )
}

export default function VectorStoreLab({
  store,
  document,
  busy,
  error,
  onRefresh,
}: VectorStoreLabProps) {
  const [chainStep, setChainStep] = useState<string>('stored')
  const activeChainStep =
    CHAIN_STEPS.find((step) => step.id === chainStep) ??
    CHAIN_STEPS[CHAIN_STEPS.length - 1]
  const documentId = document?.document_id || ''
  const sessionDocument = documentId
    ? store?.session?.documents.find((item) => item.document_id === documentId) ??
      null
    : null

  return (
    <div className="learn-lab">
      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3>Follow one stored record</h3>
            <p>
              A vector record is built in stages. Click a stage to see what it
              means.
            </p>
          </div>
        </header>
        <ol className="learn-chain" aria-label="Document to stored record chain">
          {CHAIN_STEPS.map((step, index) => (
            <li className="learn-chain__item" key={step.id}>
              <button
                type="button"
                className={classNames(
                  'learn-chain__step',
                  chainStep === step.id && 'learn-chain__step--active',
                )}
                aria-pressed={chainStep === step.id}
                onClick={() => setChainStep(step.id)}
              >
                <span className="learn-chain__index">{index + 1}</span>
                <span>{step.title}</span>
              </button>
              {index < CHAIN_STEPS.length - 1 ? (
                <span className="learn-chain__arrow" aria-hidden="true">
                  →
                </span>
              ) : null}
            </li>
          ))}
        </ol>
        <div className="learn-chain__detail" aria-live="polite">
          <strong>{activeChainStep.title}</strong>
          <p>{activeChainStep.text}</p>
        </div>
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">2</span>
          <div>
            <h3>Session vectors for this document</h3>
            <p>
              Vectors generated in Stage 3 for the current document. They live
              in this session only.
            </p>
          </div>
        </header>
        {error ? <InlineError message={error} onRetry={onRefresh} /> : null}
        {busy && !store ? (
          <div className="studio__loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Inspecting session vectors…
          </div>
        ) : null}
        {!document ? (
          <EmptyState title="No document selected.">
            Upload a document in Stage 1, then chunk and embed it to see
            session vectors here.
          </EmptyState>
        ) : !sessionDocument || !sessionDocument.vectors.length ? (
          <EmptyState title="No session vectors for this document yet.">
            Run Stage 2 chunking and Stage 3 embeddings for{' '}
            {document.filename || document.title || 'this document'} to store
            vectors in this session.
          </EmptyState>
        ) : (
          <SessionVectors sessionDocument={sessionDocument} busy={busy} />
        )}
        {store?.session?.note ? (
          <p className="studio__muted">{store.session.note}</p>
        ) : null}
        <div className="learn-form-actions">
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={onRefresh}
            disabled={busy}
          >
            {busy ? 'Refreshing…' : 'Refresh vectors'}
          </button>
        </div>
      </section>

      <details className="studio__details learn-reference">
        <summary>
          Shared/system vector index reference (read-only, not part of this
          workflow)
        </summary>
        <div className="learn-stack">
          <p className="studio__muted">
            These records belong to the shared corpus and the system vector
            backends. This workflow never writes to them.
          </p>
          {store ? (
            <>
              <SharedFaissSection faiss={store.faiss} />
              <article
                className={classNames(
                  'learn-status-card',
                  store.pgvector.available
                    ? 'learn-status-card--ok'
                    : 'learn-status-card--muted',
                )}
              >
                <header className="learn-status-card__head">
                  <strong>PostgreSQL vector store (pgvector)</strong>
                  <StudioPill tone={store.pgvector.available ? 'ok' : 'warn'}>
                    {store.pgvector.available ? 'Available' : 'Not available'}
                  </StudioPill>
                </header>
                <p>
                  {store.pgvector.available
                    ? 'pgvector is initialized and available as a shared vector backend.'
                    : store.pgvector.reason ||
                      'pgvector is not configured on this runtime.'}
                </p>
                <details className="studio__details">
                  <summary>Technical pgvector details</summary>
                  <KeyValueList
                    data={{
                      backend: store.pgvector.backend,
                      configured: store.pgvector.configured ?? false,
                      schema: store.pgvector.schema,
                      reason: store.pgvector.reason,
                      status: asRecord(store.pgvector.status),
                      read_only: store.read_only,
                      policy_version: store.policy_version,
                    }}
                  />
                </details>
              </article>
            </>
          ) : (
            <p className="studio__muted">Shared vector data is still loading.</p>
          )}
        </div>
      </details>
    </div>
  )
}
