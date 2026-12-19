import { useState } from 'react'

import type {
  StudioFaissStatus,
  StudioSessionVector,
  StudioSessionVectorDocument,
  StudioUploadDocument,
  StudioVectorStore,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import { VISUAL_LEARNING_ENABLED } from '../../lib/features'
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
import VectorStoreConcept from './learning/VectorStoreConcept'
import VectorDatabasePlayground from './VectorDatabasePlayground'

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
    title: 'Chunks',
    text: 'Stage 2 splits the text into smaller passages so a search can return a focused piece instead of a whole document.',
  },
  {
    id: 'embedding',
    title: 'Embeddings',
    text: 'Stage 3 turns each chunk into a list of numbers (a vector). Chunks with related meaning end up pointing in similar directions.',
  },
  {
    id: 'metadata',
    title: 'Metadata',
    text: 'The chunk is paired with provenance such as page, section, and its position so a result can be explained.',
  },
  {
    id: 'stored',
    title: 'Stored vectors',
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

function SummaryCard({
  label,
  value,
  hint,
  tone = 'default',
}: {
  label: string
  value: string
  hint: string
  tone?: 'default' | 'ok' | 'warn' | 'info'
}) {
  return (
    <article
      className={classNames(
        'vector-summary-card',
        `vector-summary-card--${tone}`,
      )}
    >
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{hint}</small>
    </article>
  )
}

function SessionSummary({ store }: { store: StudioVectorStore | null }) {
  const session = store?.session
  const documents = session?.documents ?? []
  const chunkTotal = documents.reduce(
    (total, item) => total + (item.chunk_count || 0),
    0,
  )
  const embeddingTotal = documents.reduce(
    (total, item) => total + (item.vector_count || 0),
    0,
  )
  const storedTotal = documents.reduce(
    (total, item) => total + (item.vectors?.length || 0),
    0,
  )
  const dimensions = Array.from(
    new Set(
      documents.flatMap((item) =>
        (item.vectors ?? [])
          .map((vector) => vector.dimensions)
          .filter(
            (value): value is number =>
              typeof value === 'number' && Number.isFinite(value),
          ),
      ),
    ),
  ).sort((left, right) => left - right)
  return (
    <div className="learn-stack">
      <div className="vector-summary-grid">
        <SummaryCard
          label="Documents processed"
          value={formatNumber(session?.document_count ?? 0)}
          hint="Documents with vectors in this session"
        />
        <SummaryCard
          label="Chunks created"
          value={formatNumber(chunkTotal)}
          hint="Text pieces from Stage 2"
        />
        <SummaryCard
          label="Embeddings generated"
          value={formatNumber(embeddingTotal)}
          hint="One vector per embedded chunk"
        />
        <SummaryCard
          label="Vector dimensions"
          value={
            dimensions.length
              ? dimensions.map((value) => formatNumber(value)).join(' / ')
              : 'Not captured'
          }
          hint="Numbers inside each vector"
          tone={dimensions.length > 1 ? 'warn' : 'info'}
        />
        <SummaryCard
          label="Stored vector records"
          value={formatNumber(storedTotal)}
          hint="Vectors actually returned by the store"
          tone="ok"
        />
        <SummaryCard
          label="Storage backend"
          value={
            session?.backend === 'pgvector'
              ? 'PostgreSQL + pgvector'
              : session?.process_local
                ? 'Session memory (temporary)'
                : 'Not captured'
          }
          hint={
            session?.backend === 'pgvector'
              ? 'Persistent · shared FAISS corpus index is separate'
              : 'Temporary process memory · does not survive restart'
          }
        />
      </div>
      <div className="learn-note learn-note--info">
        <strong>These counts mean different things</strong>
        <p>
          A <strong>chunk</strong> is a piece of text. An{' '}
          <strong>embedding</strong> is one vector generated from a chunk. A{' '}
          <strong>dimension</strong> is one number inside that vector. A{' '}
          <strong>stored record</strong> is a vector plus its metadata. More
          dimensions do not mean more chunks or better quality.
        </p>
      </div>
      {embeddingTotal !== storedTotal ? (
        <div className="learn-note learn-note--warn" role="status">
          <strong>Counts do not match</strong>
          <p>
            The embedding metadata reports {formatNumber(embeddingTotal)}{' '}
            vector(s), but the store returned {formatNumber(storedTotal)}{' '}
            record(s). Both values are shown exactly as reported; nothing is
            inferred.
          </p>
        </div>
      ) : null}
    </div>
  )
}

function StorageConcepts() {
  return (
    <div className="learn-grid learn-grid--two">
      <div className="learn-note learn-note--info">
        <strong>Why do we need vector storage?</strong>
        <p>
          Semantic search compares your question with each chunk by comparing
          numbers. Those numbers (vectors) are computed once and stored. At
          query time only your question is embedded, then compared with the
          stored vectors. Without storage, every question would re-embed the
          whole document.
        </p>
      </div>
      <div className="learn-note">
        <strong>What is metadata?</strong>
        <p>
          Metadata is the information stored next to a vector: chunk ID,
          document, page, section, position, model, and dimensions. It lets a
          result be traced to its source, checked against permissions, and
          shown as a citation. A vector alone cannot tell you where it came
          from.
        </p>
      </div>
    </div>
  )
}

function SessionVectorDetail({
  vector,
  document,
  persistent,
}: {
  vector: StudioSessionVector
  document: StudioSessionVectorDocument
  persistent: boolean
}) {
  const preview = vector.vector_preview ?? []
  const full = vector.vector_values ?? []
  const content = vector.content || vector.content_preview || ''
  const contentWasPreviewOnly = !vector.content && Boolean(vector.content_preview)
  return (
    <article className="learn-record-detail vector-record" aria-live="polite">
      <header className="learn-record-detail__head">
        <div>
          <p className="learn-kicker">Session vector record</p>
          <h4>
            Chunk {vector.ordinal ?? '?'} ·{' '}
            {document.filename || document.title || 'Uploaded document'}
          </h4>
          <p className="studio__muted">
            {vector.section || 'Whole document'}
            {vector.page !== null && vector.page !== undefined
              ? ` · page ${vector.page}`
              : ''}
          </p>
        </div>
        <StudioPill tone="ok">Stored in this session</StudioPill>
      </header>

      <div className="vector-record__text">
        <div className="studio__row-between">
          <strong>Original chunk text</strong>
          <span className="studio__muted">
            {formatNumber(vector.char_count ?? content.length)} characters
          </span>
        </div>
        <pre className="studio__chunk-text">
          {content || 'Not captured'}
          {contentWasPreviewOnly && vector.content_truncated ? '…' : ''}
        </pre>
        {contentWasPreviewOnly ? (
          <p className="studio__muted">
            The session store returned a preview of this chunk, not its full
            text.
          </p>
        ) : null}
      </div>

      <dl className="learn-facts vector-record__facts">
        <div>
          <dt>Chunk ID</dt>
          <dd>
            <code>{vector.chunk_id}</code>
          </dd>
        </div>
        <div>
          <dt>Page</dt>
          <dd>
            {vector.page !== null && vector.page !== undefined
              ? vector.page
              : 'Not reported'}
          </dd>
        </div>
        <div>
          <dt>Section</dt>
          <dd>{vector.section || 'Whole document'}</dd>
        </div>
        <div>
          <dt>Embedding model</dt>
          <dd>{vector.model || 'Not reported'}</dd>
        </div>
        <div>
          <dt>Dimensions</dt>
          <dd>{formatNumber(vector.dimensions)}</dd>
        </div>
        <div>
          <dt>Storage status</dt>
          <dd>
            {persistent
              ? 'Stored in PostgreSQL + pgvector'
              : 'Stored in temporary session memory'}
          </dd>
        </div>
      </dl>

      <div className="vector-record__embedding">
        <div className="studio__row-between">
          <strong>Embedding values</strong>
          <span className="studio__muted">
            {formatNumber(vector.dimensions)} dimensions
          </span>
        </div>
        {preview.length ? (
          <>
            <VectorBars values={preview} />
            <p className="studio__muted">
              Preview of the first {preview.length} of{' '}
              {formatNumber(vector.dimensions)} numbers. Each number is one
              dimension of this chunk&apos;s embedding.
            </p>
          </>
        ) : (
          <p className="learn-note learn-note--warn">
            No vector preview was returned for this record.
          </p>
        )}
      </div>

      <details className="studio__details vector-advanced">
        <summary>Advanced details: full vector and storage metadata</summary>
        {full.length ? (
          <FullVectorValues
            values={full}
            label={`Inspect all ${formatNumber(full.length)} vector values`}
          />
        ) : (
          <p className="studio__muted">
            Full vector values were not returned; only the preview is
            available.
          </p>
        )}
        <KeyValueList
          data={{
            model_id: vector.model_id || '',
            provider: vector.provider || '',
            provider_label: vector.provider_label || '',
            dimensions: vector.dimensions,
            vector_norm: vector.vector_norm ?? null,
            normalized: vector.normalized ?? null,
            created_at: vector.created_at || '',
            storage_scope: persistent
              ? 'PostgreSQL + pgvector (access fingerprint)'
              : 'Session process memory (access fingerprint)',
            shared_corpus_index: false,
          }}
        />
        {vector.provenance ? (
          <details className="studio__details">
            <summary>Record provenance</summary>
            <KeyValueList data={vector.provenance} />
          </details>
        ) : null}
      </details>

      <div className="learn-note learn-note--info">
        <strong>
          {persistent
            ? 'Persisted upload record, not the shared corpus index'
            : 'Temporary session record, not shared storage'}
        </strong>
        <p>
          {persistent
            ? 'This vector is stored in PostgreSQL + pgvector for your access scope. It is separate from the shared FAISS corpus index and survives an application restart.'
            : 'This vector is held in process memory for your access fingerprint and will not survive a restart. It was not written to FAISS or the shared corpus index.'}
        </p>
      </div>
    </article>
  )
}

function SessionVectors({
  sessionDocument,
  busy,
  persistent,
}: {
  sessionDocument: StudioSessionVectorDocument
  busy: boolean
  persistent: boolean
}) {
  const [selectedKey, setSelectedKey] = useState('')
  const vectors = sessionDocument.vectors ?? []
  const selected =
    vectors.find(
      (vector, index) => (vector.chunk_id || `vector-${index}`) === selectedKey,
    ) ?? vectors[0]
  const workflow = asRecord(sessionDocument.workflow_embedding)
  const activeChunks = sessionDocument.chunk_count
  const storedVectors = vectors.length
  const reportedVectors = sessionDocument.vector_count
  return (
    <div className="learn-stack">
      <div className="learn-result-head">
        <div>
          <p className="learn-kicker">Current document</p>
          <h4>{sessionDocument.filename || sessionDocument.title}</h4>
        </div>
        <StudioPill tone="ok">
          {formatNumber(storedVectors)} stored record(s)
        </StudioPill>
      </div>
      <dl className="learn-facts vector-session-facts">
        <div>
          <dt>{persistent ? 'Stored chunks' : 'Active chunks'}</dt>
          <dd>{formatNumber(activeChunks)}</dd>
          <small>
            {persistent
              ? 'Chunks with a persisted vector'
              : 'Text pieces from Stage 2'}
          </small>
        </div>
        <div>
          <dt>Stored vectors</dt>
          <dd>{formatNumber(storedVectors)}</dd>
          <small>Embedded chunks returned by the store</small>
        </div>
        <div>
          <dt>Dimensions</dt>
          <dd>{formatNumber(workflow.dimensions ?? vectors[0]?.dimensions)}</dd>
          <small>Numbers inside each vector</small>
        </div>
        <div>
          <dt>Embedding model</dt>
          <dd>{valueText(workflow.model, 'Not reported')}</dd>
          <small>{valueText(workflow.provider_label ?? workflow.provider, '')}</small>
        </div>
      </dl>
      {reportedVectors !== storedVectors ? (
        <div className="learn-note learn-note--warn" role="status">
          <strong>Vector count mismatch</strong>
          <p>
            Embedding metadata reports {formatNumber(reportedVectors)}{' '}
            vector(s), but {formatNumber(storedVectors)} record(s) were returned
            by the store. Both values are shown as reported.
          </p>
        </div>
      ) : null}
      {activeChunks > storedVectors ? (
        <div className="learn-note learn-note--warn" role="status">
          <strong>Some chunks are not embedded yet</strong>
          <p>
            {formatNumber(activeChunks - storedVectors)} of{' '}
            {formatNumber(activeChunks)} active chunk(s) have no stored vector.
            They cannot be compared semantically until you embed them in Stage
            3.
          </p>
        </div>
      ) : null}

      <div className="vector-record-layout">
        <div className="learn-record-list" role="list">
          {vectors.map((vector, index) => {
            const key = vector.chunk_id || `vector-${index}`
            const active = selected === vector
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
                  <span className="studio__tag">
                    {vector.model || 'model not reported'}
                  </span>
                  {vector.vector_preview?.length ? (
                    <span className="studio__tag">stored in session</span>
                  ) : null}
                </span>
              </button>
            )
          })}
        </div>
        {selected ? (
          <SessionVectorDetail
            vector={selected}
            document={sessionDocument}
            persistent={persistent}
          />
        ) : null}
      </div>
      {busy ? (
        <p className="studio__muted">Refreshing session vectors…</p>
      ) : null}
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
            <h3>How a chunk becomes a stored vector</h3>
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

      {VISUAL_LEARNING_ENABLED ? (
        <VectorStoreConcept store={store} document={document} />
      ) : null}

      <VectorDatabasePlayground
        store={store}
        document={document}
        busy={busy}
        error={error}
        onRefresh={onRefresh}
      />

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">2</span>
          <div>
            <h3>Vector storage at a glance</h3>
            <p>
              What was embedded and stored for this caller, and what the counts
              mean.
            </p>
          </div>
        </header>
        <StorageConcepts />
        {store ? (
          <SessionSummary store={store} />
        ) : busy ? (
          <div className="studio__loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Loading session vector summary…
          </div>
        ) : (
          <EmptyState title="Session vector summary is unavailable.">
            Refresh to load the vector store inspection.
          </EmptyState>
        )}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">3</span>
          <div>
            <h3>Chunk records: text → vector</h3>
            <p>
              Select a chunk to see its original text, metadata, embedding
              values, and storage status.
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
          <EmptyState
            title={
              store?.session?.persistent
                ? 'No persisted vectors for this document yet.'
                : 'No session vectors for this document yet.'
            }
          >
            Run Stage 2 chunking and Stage 3 embeddings for{' '}
            {document.filename || document.title || 'this document'} to store
            vectors in this session.
          </EmptyState>
        ) : (
          <SessionVectors
            sessionDocument={sessionDocument}
            busy={busy}
            persistent={store?.session?.persistent === true}
          />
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
          Shared FAISS / pgvector reference (read-only · separate from session
          vectors)
        </summary>
        <div className="learn-stack">
          <div className="learn-note learn-note--warn">
            <strong>Separate storage, separate counts</strong>
            <p>
              These records belong to the shared corpus and the system vector
              backends. Nothing generated in Stage 3 was written here, and
              these counts are never combined with your session vectors.
            </p>
          </div>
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
