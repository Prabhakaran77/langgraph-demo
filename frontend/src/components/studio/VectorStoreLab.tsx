import { useState } from 'react'

import type {
  StudioFaissStatus,
  StudioUploadDocument,
  StudioVectorStore,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import { asRecord, formatNumber } from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  UnavailableNotice,
} from './StudioUi'

interface VectorStoreLabProps {
  store: StudioVectorStore | null
  uploads: StudioUploadDocument[]
  busy: boolean
  error: string
  onRefresh: () => void
}

const CHAIN_STEPS = [
  {
    id: 'document',
    title: 'Document',
    text: 'The original file or knowledge-base article. It is the source everything else is built from.',
  },
  {
    id: 'text',
    title: 'Text',
    text: 'The loader reads the file and normalizes the text: Unicode, whitespace, and clean PDF pages.',
  },
  {
    id: 'chunk',
    title: 'Chunk',
    text: 'The normalized text is split into smaller passages so a search can return a focused piece instead of a whole document.',
  },
  {
    id: 'embedding',
    title: 'Embedding',
    text: 'A model turns each chunk into a list of numbers (a vector). Chunks with related meaning end up pointing in similar directions.',
  },
  {
    id: 'metadata',
    title: 'Metadata',
    text: 'The chunk is paired with provenance such as title, page, section, and access tags so it can be cited and permission-checked.',
  },
  {
    id: 'stored',
    title: 'Stored record',
    text: 'The vector and its metadata are stored together in an index. A search compares the query vector with these stored vectors.',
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
          <p className="learn-kicker">Selected stored record</p>
          <h4>{chunk.title || 'Untitled document'}</h4>
          <p className="studio__muted">
            {chunk.section || 'Whole document'}
            {chunk.page !== null ? ` · page ${chunk.page}` : ''}
          </p>
        </div>
        <StudioPill tone="info">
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
          {chunk.content_truncated ? (
            <small className="studio__muted">
              The Studio returns a 240-character preview of this stored chunk.
            </small>
          ) : null}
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
                <p className="learn-note learn-note--info">
                  {vectorsAvailable
                    ? 'Full vector values are reconstructed for the first five records only; this record shows its first dimensions.'
                    : faiss.vectors?.reason ||
                      'Only a short vector preview is available for this index.'}
                </p>
              ) : null}
            </>
          ) : (
            <p className="learn-note learn-note--warn">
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
              <dd>Visible to you because this record passed the permission check.</dd>
            </div>
          </dl>
        </div>
        <div className="learn-record-chain__item">
          <span>Stored record</span>
          <p>
            This passage, its vector, and its metadata are one record in the
            shared vector index. Searching compares your query with records like
            this one.
          </p>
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

function FaissSection({
  faiss,
  onRefresh,
  busy,
}: {
  faiss: StudioFaissStatus
  onRefresh: () => void
  busy: boolean
}) {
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
      <div className="learn-result-head">
        <div>
          <p className="learn-kicker">Read-only inspection</p>
          <h4>Shared vector index records</h4>
        </div>
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          onClick={onRefresh}
          disabled={busy}
        >
          {busy ? 'Refreshing…' : 'Refresh records'}
        </button>
      </div>
      <p className="studio__muted">
        These are real chunks stored with their vectors. Only records your
        account is allowed to see are listed. Click a record to follow it from
        document to stored vector.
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
      <details className="studio__details">
        <summary>Technical index details</summary>
        <KeyValueList
          data={{
            backend: faiss.backend,
            read_only: faiss.read_only ?? true,
            total_vectors: faiss.index?.total_vectors ?? null,
            dimension: faiss.index?.dimension ?? null,
            accessible_documents: faiss.accessible_document_count ?? null,
            accessible_chunks: faiss.accessible_chunk_count ?? null,
            denied_chunks: faiss.denied_chunk_count ?? null,
            scanned_chunks: faiss.scanned_chunks ?? null,
            embedding_model: faiss.embedding?.model || '',
            embedding_available: faiss.embedding?.available ?? false,
            vector_reconstruction: faiss.vectors ?? null,
            documents: faiss.documents ?? [],
            note: faiss.note || '',
          }}
        />
      </details>
    </div>
  )
}

export default function VectorStoreLab({
  store,
  uploads,
  busy,
  error,
  onRefresh,
}: VectorStoreLabProps) {
  const [chainStep, setChainStep] = useState<string>('stored')
  const activeChainStep =
    CHAIN_STEPS.find((step) => step.id === chainStep) ?? CHAIN_STEPS[CHAIN_STEPS.length - 1]

  return (
    <div className="learn-lab">
      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3>Follow one stored record</h3>
            <p>
              A vector record is built in stages. Click a stage to see what it
              means, then inspect real records below.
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
            <h3>Your uploads are keyword-searchable, not vector-indexed</h3>
            <p>
              Uploads take a different, simpler path than the shared vector
              index.
            </p>
          </div>
        </header>
        <div className="learn-note learn-note--warn">
          When you upload a document in this session, it is parsed, split into
          chunks, and searched with BM25 keyword matching. No embedding model is
          called during upload, and your uploaded chunks are not written to
          FAISS or pgvector. Search for them in the Retrieval step using “My
          uploaded documents”.
        </div>
        {uploads.length ? (
          <p className="studio__muted">
            Keyword-searchable in this session:{' '}
            {uploads
              .map((item) => item.filename || item.title || 'Uploaded document')
              .join(', ')}
            . Each chunk is stored as text only, with no vector attached.
          </p>
        ) : (
          <p className="studio__muted">
            You have not uploaded a document yet. Upload one in the Upload step
            to try keyword search.
          </p>
        )}
        <details className="studio__details">
          <summary>Why uploads are not embedded automatically</summary>
          <p className="studio__muted">
            Embedding every upload would call a provider model and require
            choosing a vector store. To keep uploads fast, private to the
            current session, and honest about what ran, uploads stay lexical.
            You can generate real embeddings for individual chunks in the
            Embeddings step.
          </p>
        </details>
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">3</span>
          <div>
            <h3>Inspect the shared vector store</h3>
            <p>
              The shared knowledge index stores real vectors. Inspect authorized
              records and the available backends.
            </p>
          </div>
        </header>
        {error ? <InlineError message={error} onRetry={onRefresh} /> : null}
        {busy && !store ? (
          <div className="studio__loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Inspecting stored vector records…
          </div>
        ) : null}
        {store ? (
          <>
            <FaissSection
              faiss={store.faiss}
              onRefresh={onRefresh}
              busy={busy}
            />
            <div className="learn-status-grid">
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
                    ? 'pgvector is initialized and available as a vector store backend.'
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
                    }}
                  />
                </details>
              </article>
              <article className="learn-status-card learn-status-card--info">
                <header className="learn-status-card__head">
                  <strong>How to read this page</strong>
                  <StudioPill tone="info">Read-only</StudioPill>
                </header>
                <p>
                  Stored records are never modified here. The inspector only
                  reads authorized records, so nothing outside your permissions
                  can appear.
                </p>
                <p className="studio__muted">
                  Policy version and upload storage details are available in the
                  technical disclosure below.
                </p>
                <details className="studio__details">
                  <summary>Technical store metadata</summary>
                  <KeyValueList
                    data={{
                      read_only: store.read_only,
                      policy_version: store.policy_version,
                      upload_chunks_lexical_only: store.uploads.documents.map(
                        (item) => ({
                          filename: item.filename,
                          chunk_count: item.chunk_count,
                          source_type: item.source_type,
                          uploaded_at: item.uploaded_at,
                        }),
                      ),
                    }}
                  />
                </details>
              </article>
            </div>
          </>
        ) : null}
      </section>
    </div>
  )
}
