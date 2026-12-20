import { useCallback, useEffect, useMemo, useState } from 'react'

import {
  applyInspectorChunkCleaning,
  compareInspectorVersions,
  deleteInspectorDocument,
  getInspectorChunkDetail,
  getInspectorChunks,
  getInspectorDocumentEmbeddings,
  getInspectorDocumentHistory,
  getInspectorEmbeddings,
  getInspectorKb,
  getInspectorRuntimeVectors,
  inspectorDocumentFileUrl,
  previewInspectorChunkCleaning,
  replaceInspectorDocument,
  reprocessInspectorDocument,
  rollbackInspectorDocument,
  searchInspectorRuntime,
} from '../../api/studio'
import { uploadKnowledgeDocument } from '../../api/client'
import type {
  StudioChunkCleaningApplyResponse,
  StudioChunkDetailResponse,
  StudioCleaningPreview,
  StudioInspectorChunksResponse,
  StudioInspectorCompareResponse,
  StudioInspectorDocument,
  StudioInspectorDocumentEmbeddings,
  StudioInspectorEmbeddingsOverview,
  StudioInspectorHistoryResponse,
  StudioInspectorKbResponse,
  StudioInspectorOperationResponse,
  StudioInspectorRuntimeVectors,
  StudioRetrievalResponse,
} from '../../api/studio'
import {
  CHUNK_VIEW_MODES,
  canApplyCleaning,
  cleaningChangeSummary,
  defaultCleaningSelection,
  downloadText,
  resolveChunkView,
  toggleExpandedChunk,
} from '../../lib/chunkViewer'
import type { ChunkViewMode } from '../../lib/chunkViewer'
import { classNames } from '../../lib/format'
import { formatBytes, formatDateTime, formatNumber } from '../../lib/studio'
import Icon from '../Icon'
import { EmptyState, InlineError, KeyValueList, StudioPill } from '../studio/StudioUi'
import {
  CopyButton,
  InspectorSection,
  JsonBlock,
  StatusPill,
  UnavailableLine,
} from './InspectorShared'

const STRATEGIES = [
  'fixed',
  'recursive',
  'heading',
  'sentence',
  'structure',
  'sliding_window',
  'semantic_embedding',
  'parent_child',
]

type KbSubView = 'documents' | 'chunks' | 'embeddings' | 'vectors'

function errorText(caught: unknown, fallback: string): string {
  return caught instanceof Error ? caught.message : fallback
}

function FileUpload({
  onUploaded,
}: {
  onUploaded: (documentId: string) => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function upload(): Promise<void> {
    if (!file) return
    setBusy(true)
    setError('')
    try {
      const name = file.name
      const lower = name.toLowerCase()
      const isPdf = lower.endsWith('.pdf')
      if (isPdf) {
        const dataUrl = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader()
          reader.onload = () => resolve(String(reader.result || ''))
          reader.onerror = () => reject(new Error('Could not read file.'))
          reader.readAsDataURL(file)
        })
        const base64 = dataUrl.includes(',') ? dataUrl.split(',')[1] : dataUrl
        const uploaded = await uploadKnowledgeDocument({
          filename: name,
          content_base64: base64,
        })
        const id = String((uploaded as unknown as Record<string, unknown>).document_id || uploaded.id || '')
        setFile(null)
        onUploaded(id)
      } else {
        const content = await file.text()
        const uploaded = await uploadKnowledgeDocument({ filename: name, content })
        const id = String((uploaded as unknown as Record<string, unknown>).document_id || uploaded.id || '')
        setFile(null)
        onUploaded(id)
      }
    } catch (caught) {
      setError(errorText(caught, 'Upload failed.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="inspector__form inspector__form--inline">
      <input
        type="file"
        accept=".md,.markdown,.html,.htm,.txt,.pdf"
        aria-label="Upload document"
        onChange={(event) => setFile(event.target.files?.[0] ?? null)}
      />
      <button
        type="button"
        className="studio__button studio__button--primary studio__button--small"
        disabled={!file || busy}
        onClick={() => void upload()}
      >
        {busy ? 'Uploading…' : 'Upload'}
      </button>
      {error ? <InlineError message={error} /> : null}
    </div>
  )
}

function DocumentRow({
  doc,
  active,
  onSelect,
}: {
  doc: StudioInspectorDocument
  active: boolean
  onSelect: () => void
}) {
  return (
    <button
      type="button"
      className={classNames(
        'inspector__doc-row',
        active && 'inspector__doc-row--active',
      )}
      onClick={onSelect}
    >
      <span className="inspector__doc-main">
        <strong title={doc.title || doc.filename}>{doc.title || doc.filename}</strong>
        <span>
          {doc.source_collection === 'shared_corpus' ? 'Shared corpus' : 'Upload'} ·{' '}
          {doc.source_type} · {doc.chunk_count} chunk(s) · {doc.vector_count ?? 0}{' '}
          vector(s)
        </span>
      </span>
      <span className="inspector__doc-badges">
        {doc.read_only ? <StudioPill tone="muted">read-only</StudioPill> : null}
        {doc.pdf_available ? <StudioPill tone="info">PDF</StudioPill> : null}
        <StudioPill tone="muted">rev {doc.revision ?? doc.version ?? 1}</StudioPill>
      </span>
    </button>
  )
}

function DocumentDetail({
  documentId,
  refreshKey,
  onChanged,
}: {
  documentId: string
  refreshKey: number
  onChanged: () => void
}) {
  const [kb, setKb] = useState<StudioInspectorKbResponse | null>(null)
  const [history, setHistory] = useState<StudioInspectorHistoryResponse | null>(
    null,
  )
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [result, setResult] = useState<StudioInspectorOperationResponse | null>(
    null,
  )
  const [compare, setCompare] = useState<StudioInspectorCompareResponse | null>(
    null,
  )
  const [leftVersion, setLeftVersion] = useState('')
  const [rightVersion, setRightVersion] = useState('')
  const [operation, setOperation] = useState('rechunk_reembed')
  const [strategy, setStrategy] = useState('recursive')
  const [chunkSize, setChunkSize] = useState('')
  const [chunkOverlap, setChunkOverlap] = useState('')
  const [boundaryPolicy, setBoundaryPolicy] = useState('continuous')
  const [provider, setProvider] = useState('')
  const [model, setModel] = useState('')
  const [dimensions, setDimensions] = useState('')
  const [note, setNote] = useState('')
  const [replaceName, setReplaceName] = useState('')
  const [replaceText, setReplaceText] = useState('')
  const [confirmReplace, setConfirmReplace] = useState(false)
  const [showReplace, setShowReplace] = useState(false)

  const load = useCallback(async () => {
    try {
      const [kbBody, hist] = await Promise.all([
        getInspectorKb(),
        getInspectorDocumentHistory(documentId).catch(() => null),
      ])
      setKb(kbBody)
      setHistory(hist)
      setError('')
      const all = [
        ...kbBody.uploads.documents,
        ...kbBody.shared_corpus.documents,
      ]
      const found = all.find((item) => item.document_id === documentId)
      if (found) setReplaceName(found.filename)
      const versions = hist?.versions ?? []
      if (versions.length >= 2 && !leftVersion) {
        setLeftVersion(versions[versions.length - 1].version_id)
        setRightVersion(versions[0].version_id)
      }
    } catch (caught) {
      setError(errorText(caught, 'Unable to load document details.'))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [documentId])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load, refreshKey])

  const doc = useMemo(() => {
    if (!kb) return null
    return (
      [...kb.uploads.documents, ...kb.shared_corpus.documents].find(
        (item) => item.document_id === documentId,
      ) ?? null
    )
  }, [kb, documentId])

  async function runAction(
    label: string,
    action: () => Promise<unknown>,
  ): Promise<unknown> {
    setBusy(label)
    setError('')
    try {
      const response = await action()
      await load()
      onChanged()
      return response
    } catch (caught) {
      setError(errorText(caught, `${label} failed.`))
      return null
    } finally {
      setBusy('')
    }
  }

  if (error && !doc) {
    return <InlineError message={error} onRetry={() => void load()} />
  }
  if (!doc) {
    return <div className="studio__loading">Loading document…</div>
  }

  const readOnly = Boolean(doc.read_only)
  const fileUrl = inspectorDocumentFileUrl(documentId)

  async function submitReprocess(): Promise<void> {
    const payload: Parameters<typeof reprocessInspectorDocument>[1] = {
      operation,
      note: note || undefined,
    }
    if (operation === 'rechunk' || operation === 'rechunk_reembed') {
      payload.strategy = strategy
      payload.boundary_policy = boundaryPolicy
      if (chunkSize.trim()) payload.chunk_size = Number(chunkSize)
      if (chunkOverlap.trim()) payload.chunk_overlap = Number(chunkOverlap)
    }
    if (operation === 'reembed' || operation === 'rechunk_reembed') {
      if (provider.trim()) payload.provider = provider.trim()
      if (model.trim()) payload.model = model.trim()
      if (dimensions.trim()) payload.dimensions = Number(dimensions)
    }
    const response = await runAction(
      'Reprocess',
      () => reprocessInspectorDocument(documentId, payload),
    )
    if (response) setResult(response as StudioInspectorOperationResponse)
  }

  async function submitReplace(): Promise<void> {
    if (!confirmReplace) {
      setError('Confirm the replacement before submitting.')
      return
    }
    const response = await runAction(
      'Replace',
      () =>
        replaceInspectorDocument(documentId, {
          filename: replaceName.trim(),
          content: replaceText,
          confirm: true,
          note: note || undefined,
        }),
    )
    if (response) {
      setResult(response as StudioInspectorOperationResponse)
      setConfirmReplace(false)
      setShowReplace(false)
      setReplaceText('')
    }
  }

  async function rollback(versionId: string): Promise<void> {
    if (
      typeof window !== 'undefined' &&
      !window.confirm(
        `Roll back to version ${versionId}? A new active version will be created and the current version stays in history.`,
      )
    ) {
      return
    }
    const response = await runAction('Rollback', () =>
      rollbackInspectorDocument(documentId, versionId, note || undefined),
    )
    if (response) setResult(response as StudioInspectorOperationResponse)
  }

  async function remove(): Promise<void> {
    if (
      typeof window !== 'undefined' &&
      !window.confirm(
        'Delete this uploaded document, all its versions, chunks, embeddings, vectors, and temporary files? This cannot be undone.',
      )
    ) {
      return
    }
    await runAction('Delete', () => deleteInspectorDocument(documentId))
    onChanged()
  }

  async function runCompare(): Promise<void> {
    if (!leftVersion || !rightVersion) return
    setBusy('Compare')
    setError('')
    try {
      const response = await compareInspectorVersions(
        documentId,
        leftVersion,
        rightVersion,
      )
      setCompare(response)
    } catch (caught) {
      setError(errorText(caught, 'Version compare failed.'))
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="inspector__stack">
      <InspectorSection
        title={doc.title || doc.filename}
        subtitle={`${doc.source_collection === 'shared_corpus' ? 'Shared read-only corpus document' : 'Caller-scoped upload'} · ${doc.document_id}`}
        actions={
          <>
            <a
              className="studio__button studio__button--ghost studio__button--small"
              href={fileUrl}
              target="_blank"
              rel="noreferrer"
            >
              <Icon name="external" size={12} /> Preview
            </a>
            <a
              className="studio__button studio__button--ghost studio__button--small"
              href={inspectorDocumentFileUrl(documentId, { download: true })}
              download={doc.filename}
            >
              Download
            </a>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={() => void load()}
              disabled={Boolean(busy)}
            >
              Refresh
            </button>
          </>
        }
      >
        <div className="inspector__stats">
          <div><span>Type</span><strong>{doc.source_type}</strong></div>
          <div><span>Size</span><strong>{formatBytes(doc.size_bytes)}</strong></div>
          <div><span>Chunks</span><strong>{doc.chunk_count}</strong></div>
          <div><span>Vectors</span><strong>{doc.vector_count ?? 0}</strong></div>
          <div><span>Active version</span><strong>{doc.active_version_id ?? 'v1'}</strong></div>
          <div><span>Revision</span><strong>{doc.revision ?? 1}</strong></div>
        </div>
        {readOnly ? (
          <UnavailableLine>
            Shared corpus documents are read-only reference material. Upload a
            document to change chunks, embeddings, or versions.
          </UnavailableLine>
        ) : null}
        {doc.lifecycle?.length ? (
          <details className="studio__details" open>
            <summary>Ingestion &amp; processing lifecycle</summary>
            <div className="inspector__step-list">
              {doc.lifecycle.map((stage, index) => (
                <div className="inspector__step" key={`${stage.stage}-${index}`}>
                  <div>
                    <StatusPill status={stage.status} />
                    <strong>{stage.stage}</strong>
                  </div>
                  <span>{stage.detail}</span>
                  {stage.error ? <em>{stage.error}</em> : null}
                </div>
              ))}
            </div>
          </details>
        ) : null}
      </InspectorSection>

      {doc.source_type === 'pdf' && doc.pdf_available ? (
        <InspectorSection title="PDF preview" subtitle="Served by the backend for this authorized document.">
          <iframe
            className="inspector__pdf"
            title={`PDF preview for ${doc.title || doc.filename}`}
            src={fileUrl}
          />
        </InspectorSection>
      ) : null}

      {!readOnly ? (
        <InspectorSection
          title="Reprocess, replace, delete"
          subtitle="Each reprocess prepares a new version first; the active version stays intact if a stage fails."
        >
          <div className="inspector__form-grid">
            <label>
              Operation
              <select value={operation} onChange={(e) => setOperation(e.target.value)}>
                <option value="rechunk_reembed">Rechunk + re-embed</option>
                <option value="rechunk">Rechunk only</option>
                <option value="reembed">Re-embed active chunks</option>
                <option value="reindex">Re-index existing vectors</option>
              </select>
            </label>
            <label>
              Strategy
              <select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
                {STRATEGIES.map((item) => (
                  <option key={item} value={item}>{item}</option>
                ))}
              </select>
            </label>
            <label>
              Chunk size
              <input
                type="number"
                min={1}
                value={chunkSize}
                placeholder="default"
                onChange={(e) => setChunkSize(e.target.value)}
              />
            </label>
            <label>
              Overlap
              <input
                type="number"
                min={0}
                value={chunkOverlap}
                placeholder="default"
                onChange={(e) => setChunkOverlap(e.target.value)}
              />
            </label>
            <label>
              Boundary policy
              <select
                value={boundaryPolicy}
                onChange={(e) => setBoundaryPolicy(e.target.value)}
              >
                <option value="continuous">continuous</option>
                <option value="page_aware">page_aware</option>
              </select>
            </label>
            <label>
              Embedding provider
              <input
                value={provider}
                placeholder="keep current / fake / ollama"
                onChange={(e) => setProvider(e.target.value)}
              />
            </label>
            <label>
              Embedding model
              <input
                value={model}
                placeholder="keep current / fake-hash-v1 / nomic-embed-text:latest"
                onChange={(e) => setModel(e.target.value)}
              />
            </label>
            <label>
              Dimensions
              <input
                type="number"
                value={dimensions}
                placeholder="provider default"
                onChange={(e) => setDimensions(e.target.value)}
              />
            </label>
            <label>
              Note
              <input value={note} onChange={(e) => setNote(e.target.value)} />
            </label>
          </div>
          <div className="inspector__actions">
            <button
              type="button"
              className="studio__button studio__button--primary studio__button--small"
              disabled={Boolean(busy)}
              onClick={() => void submitReprocess()}
            >
              {busy === 'Reprocess' ? 'Running pipeline…' : 'Run staged reprocess'}
            </button>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={() => setShowReplace((value) => !value)}
            >
              {showReplace ? 'Hide replace' : 'Replace content'}
            </button>
            <button
              type="button"
              className="studio__button studio__button--danger studio__button--small"
              disabled={Boolean(busy)}
              onClick={() => void remove()}
            >
              Delete document
            </button>
          </div>
          {showReplace ? (
            <div className="inspector__replace">
              <div className="inspector__form-grid">
                <label>
                  Replacement filename
                  <input
                    value={replaceName}
                    onChange={(e) => setReplaceName(e.target.value)}
                  />
                </label>
              </div>
              <label className="inspector__full">
                Replacement text content (Markdown, HTML, or plain text)
                <textarea
                  rows={4}
                  value={replaceText}
                  onChange={(e) => setReplaceText(e.target.value)}
                />
              </label>
              <label className="inspector__check">
                <input
                  type="checkbox"
                  checked={confirmReplace}
                  onChange={(e) => setConfirmReplace(e.target.checked)}
                />
                I understand replacing creates a new version and clears vectors
                for the new content.
              </label>
              <button
                type="button"
                className="studio__button studio__button--primary studio__button--small"
                disabled={!confirmReplace || Boolean(busy) || !replaceText.trim()}
                onClick={() => void submitReplace()}
              >
                {busy === 'Replace' ? 'Replacing…' : 'Confirm replace'}
              </button>
            </div>
          ) : null}
          {error ? <InlineError message={error} onRetry={() => void load()} /> : null}
          {result ? (
            <div className="inspector__result" role="status">
              <div className="inspector__result-head">
                <strong>
                  {result.pipeline.operation}: {result.status}
                </strong>
                <StatusPill status={result.status} />
                {result.before_version_id ? (
                  <StudioPill tone="info">
                    {result.before_version_id} → {result.after_version_id ?? 'unchanged'}
                  </StudioPill>
                ) : null}
                {result.preserved ? (
                  <StudioPill tone="warn">previous version preserved</StudioPill>
                ) : null}
              </div>
              {result.error ? <InlineError message={result.error} /> : null}
              <div className="inspector__step-list">
                {result.pipeline.steps.map((step, index) => (
                  <div className="inspector__step" key={`${step.stage}-${index}`}>
                    <div>
                      <StatusPill status={step.status} />
                      <strong>{step.stage}</strong>
                      <span className="studio__muted">
                        {step.duration_ms != null ? `${step.duration_ms} ms` : ''}
                      </span>
                    </div>
                    <span>{step.detail}</span>
                    {step.error ? <em>{step.error}</em> : null}
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </InspectorSection>
      ) : null}

      {history ? (
        <>
          <InspectorSection
            title="Version history"
            subtitle="Immutable snapshots of real chunk/embedding configuration and counts."
          >
            {history.versions.length ? (
              <div className="inspector__table-wrap">
                <table className="inspector__table">
                  <thead>
                    <tr>
                      <th>Version</th>
                      <th>Operation</th>
                      <th>Status</th>
                      <th>Strategy</th>
                      <th>Chunks</th>
                      <th>Vectors</th>
                      <th>Embedding</th>
                      <th>Created</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {history.versions.map((version) => (
                      <tr key={version.version_id}>
                        <td><strong>{version.version_id}</strong></td>
                        <td>{version.operation}</td>
                        <td>
                          <StatusPill status={version.status} />
                          {version.restored_from ? (
                            <span className="studio__muted"> from {version.restored_from}</span>
                          ) : null}
                        </td>
                        <td>
                          {version.config.strategy || '—'} / {version.config.chunk_size ?? '—'} / {version.config.chunk_overlap ?? '—'}
                        </td>
                        <td>{version.counts.chunk_count ?? 0}</td>
                        <td>{version.counts.vector_count ?? 0}</td>
                        <td>
                          {version.config.embedding?.provider
                            ? `${version.config.embedding.provider}/${version.config.embedding.model ?? ''}`
                            : '—'}
                          {version.config.embedding?.dimensions
                            ? ` (${version.config.embedding.dimensions}d)`
                            : ''}
                        </td>
                        <td>{formatDateTime(version.created_at)}</td>
                        <td>
                          {!readOnly && !version.active ? (
                            <button
                              type="button"
                              className="studio__button studio__button--ghost studio__button--small"
                              disabled={Boolean(busy)}
                              onClick={() => void rollback(version.version_id)}
                            >
                              Rollback
                            </button>
                          ) : version.active ? (
                            <StudioPill tone="ok">active</StudioPill>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="No versions recorded yet." />
            )}
            <div className="inspector__compare">
              <select value={leftVersion} onChange={(e) => setLeftVersion(e.target.value)}>
                <option value="">Left version</option>
                {history.versions.map((v) => (
                  <option key={v.version_id} value={v.version_id}>{v.version_id}</option>
                ))}
              </select>
              <select value={rightVersion} onChange={(e) => setRightVersion(e.target.value)}>
                <option value="">Right version</option>
                {history.versions.map((v) => (
                  <option key={v.version_id} value={v.version_id}>{v.version_id}</option>
                ))}
              </select>
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                disabled={!leftVersion || !rightVersion || Boolean(busy)}
                onClick={() => void runCompare()}
              >
                Compare versions
              </button>
            </div>
            {compare ? (
              <div className="inspector__compare-result">
                <div className="inspector__stats">
                  {Object.entries(compare.delta).map(([key, value]) => (
                    <div key={key}>
                      <span>{key.replace('_', ' ')} delta</span>
                      <strong>{value > 0 ? `+${value}` : value}</strong>
                    </div>
                  ))}
                </div>
                <p className="studio__muted">
                  Changed fields:{' '}
                  {compare.changed_fields.length
                    ? compare.changed_fields.join(', ')
                    : 'none'}
                </p>
                <JsonBlock
                  label={`Chunk ids (${compare.chunk_ids.left_count} → ${compare.chunk_ids.right_count})`}
                  value={compare.chunk_ids}
                  maxHeight={160}
                />
              </div>
            ) : null}
          </InspectorSection>

          <InspectorSection
            title="Processing history"
            subtitle="Every staged pipeline run, including failures and preserved versions."
          >
            {history.processing_history.length ? (
              <div className="inspector__stack inspector__stack--tight">
                {[...history.processing_history].reverse().map((run) => (
                  <details className="studio__details" key={run.run_id}>
                    <summary>
                      <StatusPill status={run.status} /> {run.operation} ·{' '}
                      {formatDateTime(run.started_at)} · {run.duration_ms} ms ·{' '}
                      {run.before_version_id} → {run.after_version_id ?? 'unchanged'}
                    </summary>
                    {run.error ? <InlineError message={run.error} /> : null}
                    <div className="inspector__step-list">
                      {run.steps.map((step, index) => (
                        <div className="inspector__step" key={`${step.stage}-${index}`}>
                          <div>
                            <StatusPill status={step.status} />
                            <strong>{step.stage}</strong>
                            <span className="studio__muted">
                              {step.duration_ms != null ? `${step.duration_ms} ms` : ''}
                            </span>
                          </div>
                          <span>{step.detail}</span>
                          {step.error ? <em>{step.error}</em> : null}
                        </div>
                      ))}
                    </div>
                  </details>
                ))}
              </div>
            ) : (
              <p className="studio__muted">No pipeline runs recorded yet.</p>
            )}
          </InspectorSection>
        </>
      ) : (
        <UnavailableLine>
          Version history and mutation controls are only available for uploaded
          documents owned by this access scope.
        </UnavailableLine>
      )}
    </div>
  )
}

function ChunkCleaningPlayground({
  documentId,
  detail,
  onApplied,
}: {
  documentId: string
  detail: StudioChunkDetailResponse
  onApplied: () => void
}) {
  const [selected, setSelected] = useState<string[]>(() =>
    defaultCleaningSelection(detail.cleaning_options),
  )
  const [preview, setPreview] = useState<StudioCleaningPreview | null>(null)
  const [accepted, setAccepted] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<StudioChunkCleaningApplyResponse | null>(
    null,
  )

  const gate = canApplyCleaning(preview, accepted, confirmed)
  const chunkId = detail.chunk.chunk_id

  function resetWorkflow(): void {
    setPreview(null)
    setAccepted(false)
    setConfirmed(false)
    setResult(null)
  }

  function toggleOption(optionId: string): void {
    setSelected((current) =>
      current.includes(optionId)
        ? current.filter((item) => item !== optionId)
        : [...current, optionId],
    )
    resetWorkflow()
  }

  async function runPreview(): Promise<void> {
    setBusy(true)
    setError('')
    setResult(null)
    try {
      setPreview(
        await previewInspectorChunkCleaning(documentId, chunkId, selected),
      )
      setAccepted(false)
      setConfirmed(false)
    } catch (caught) {
      setError(errorText(caught, 'Unable to preview cleaning.'))
    } finally {
      setBusy(false)
    }
  }

  async function apply(): Promise<void> {
    if (!preview || !gate.allowed) return
    setBusy(true)
    setError('')
    try {
      const body = await applyInspectorChunkCleaning(documentId, chunkId, {
        cleaned_content: preview.proposed,
        options: preview.options,
        confirm: true,
        note,
      })
      setResult(body)
      if (body.status === 'success') {
        resetWorkflow()
        onApplied()
      }
    } catch (caught) {
      setError(errorText(caught, 'Unable to save the cleaned chunk.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="inspector__cleaning">
      <div>
        <strong>Content formatting &amp; cleaning playground</strong>
        <p className="studio__muted">
          Preview only. Nothing is stored until you accept the proposal, confirm
          the new version, and apply it.
        </p>
      </div>
      <div className="inspector__cleaning-options">
        {detail.cleaning_options.map((option) => (
          <label key={option.id} title={option.description}>
            <input
              type="checkbox"
              checked={selected.includes(option.id)}
              onChange={() => toggleOption(option.id)}
            />
            <span>{option.label}</span>
            <StudioPill tone={option.risk === 'review' ? 'warn' : 'muted'}>
              {option.risk}
            </StudioPill>
          </label>
        ))}
      </div>
      <div className="inspector__actions">
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          disabled={busy}
          onClick={() => void runPreview()}
        >
          {busy && !result ? 'Working…' : 'Preview cleaning'}
        </button>
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          disabled={busy || (!preview && !result)}
          onClick={resetWorkflow}
        >
          Reset
        </button>
      </div>
      {error ? <InlineError message={error} /> : null}
      {preview ? (
        <>
          <div className="inspector__stats">
            <div>
              <span>Characters</span>
              <strong>
                {formatNumber(preview.stats.chars_before)} →{' '}
                {formatNumber(preview.stats.chars_after)}
              </strong>
            </div>
            <div>
              <span>Lines</span>
              <strong>
                {formatNumber(preview.stats.lines_before)} →{' '}
                {formatNumber(preview.stats.lines_after)}
              </strong>
            </div>
            <div>
              <span>Removed</span>
              <strong>{formatNumber(Math.max(0, preview.stats.removed_chars))}</strong>
            </div>
            <div>
              <span>Options</span>
              <strong>{preview.options.join(', ') || 'none'}</strong>
            </div>
          </div>
          <p className="studio__muted">{cleaningChangeSummary(preview)}</p>
          {preview.changes.length ? (
            <ul className="inspector__cleaning-changes">
              {preview.changes.map((change) => (
                <li key={change.code}>
                  <StudioPill tone={change.risk === 'review' ? 'warn' : 'muted'}>
                    {change.label}
                  </StudioPill>
                  <span>{change.count} change(s)</span>
                  <small>{change.detail}</small>
                </li>
              ))}
            </ul>
          ) : null}
          <div className="inspector__chunk-compare">
            <div>
              <h5>Original (stored)</h5>
              <pre>{preview.original}</pre>
            </div>
            <div>
              <h5>Proposed (preview)</h5>
              <pre>{preview.proposed}</pre>
            </div>
          </div>
          {!accepted ? (
            <div className="inspector__actions">
              <button
                type="button"
                className="studio__button studio__button--small"
                disabled={busy || !preview.stats.changed}
                onClick={() => setAccepted(true)}
              >
                Accept preview
              </button>
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                disabled={busy}
                onClick={resetWorkflow}
              >
                Reject
              </button>
            </div>
          ) : (
            <div className="inspector__confirm">
              <p className="studio__muted">
                Applying creates a new document version: the source is
                re-chunked, embeddings are regenerated, and vectors are
                re-indexed. The previous version stays available for rollback.
              </p>
              <label className="inspector__confirm-check">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(event) => setConfirmed(event.target.checked)}
                />
                <span>
                  I understand this replaces the active version and re-runs
                  chunking, embedding, and indexing.
                </span>
              </label>
              <input
                placeholder="Optional note for the version history"
                value={note}
                maxLength={400}
                onChange={(event) => setNote(event.target.value)}
              />
              <div className="inspector__actions">
                <button
                  type="button"
                  className="studio__button studio__button--small"
                  disabled={busy || !gate.allowed}
                  title={gate.reason || undefined}
                  onClick={() => void apply()}
                >
                  {busy ? 'Applying…' : 'Apply as new version'}
                </button>
                <button
                  type="button"
                  className="studio__button studio__button--ghost studio__button--small"
                  disabled={busy}
                  onClick={() => {
                    setAccepted(false)
                    setConfirmed(false)
                  }}
                >
                  Back to preview
                </button>
              </div>
              {!gate.allowed ? (
                <p className="studio__muted">{gate.reason}</p>
              ) : null}
            </div>
          )}
        </>
      ) : null}
      {result ? (
        <div className="inspector__result">
          <header className="inspector__result-head">
            <StudioPill tone={result.status === 'success' ? 'ok' : 'danger'}>
              {result.status}
            </StudioPill>
            <span>
              {result.before_version_id || '—'} → {result.after_version_id || 'not activated'}
            </span>
          </header>
          {result.error ? <p className="studio__muted">{result.error}</p> : null}
          {result.applied ? (
            <KeyValueList
              data={{
                chunk: result.applied.chunk_id,
                options: result.applied.options.join(', ') || 'none',
                characters: `${result.applied.chars_before} → ${result.applied.chars_after}`,
                rechunked: result.applied.rechunked,
                embeddings_regenerated: result.applied.embeddings_regenerated,
                vectors_reindexed: result.applied.vectors_reindexed,
                original_preserved: result.applied.original_preserved,
              }}
            />
          ) : null}
          {result.counts ? (
            <KeyValueList
              data={{
                chunks: result.counts.chunk_count,
                vectors: result.counts.vector_count,
              }}
            />
          ) : null}
          {result.pipeline?.steps?.length ? (
            <ul className="inspector__pipeline">
              {result.pipeline.steps.map((step, index) => (
                <li key={index}>
                  <StudioPill
                    tone={
                      String(step.status) === 'success'
                        ? 'ok'
                        : String(step.status) === 'failed'
                          ? 'danger'
                          : 'muted'
                    }
                  >
                    {String(step.status || 'unknown')}
                  </StudioPill>
                  <strong>{String(step.stage || 'stage')}</strong>
                  <span>
                    {String(step.detail || step.message || step.reason || '')}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

function ChunkDetailViewer({
  documentId,
  detail,
  onApplied,
}: {
  documentId: string
  detail: StudioChunkDetailResponse
  onApplied: () => void
}) {
  const [mode, setMode] = useState<ChunkViewMode>('raw')
  const view = resolveChunkView(detail, mode)
  const chunk = detail.chunk

  return (
    <div className="inspector__chunk-detail">
      <div className="inspector__chunk-tabs" role="tablist">
        {CHUNK_VIEW_MODES.map((item) => (
          <button
            key={item}
            type="button"
            role="tab"
            aria-selected={mode === item}
            className={classNames(
              'studio__button studio__button--ghost studio__button--small',
              mode === item && 'is-active',
            )}
            onClick={() => setMode(item)}
          >
            {item === 'raw'
              ? 'Raw Text'
              : item === 'formatted'
                ? 'Formatted'
                : item === 'markdown'
                  ? 'Markdown'
                  : 'JSON'}
          </button>
        ))}
      </div>
      <div className="inspector__stats">
        <div><span>Chunk ID</span><strong><code>{chunk.chunk_id}</code></strong></div>
        <div><span>Document</span><strong>{chunk.title || chunk.document_id}</strong></div>
        <div><span>Page</span><strong>{chunk.page ?? 'Not mapped'}</strong></div>
        <div><span>Strategy</span><strong>{chunk.strategy || '—'}</strong></div>
        <div><span>Characters</span><strong>{formatNumber(chunk.char_count)}</strong></div>
        <div><span>Tokens (est.)</span><strong>~{formatNumber(chunk.token_estimate)}</strong></div>
      </div>
      {mode !== 'raw' ? <p className="studio__muted">{view.note}</p> : null}
      {view.inferred.length ? (
        <ul className="inspector__inferred">
          {view.inferred.map((item, index) => (
            <li key={index}>{item}</li>
          ))}
        </ul>
      ) : null}
      {view.available ? (
        <pre className="inspector__chunk-full">{view.text}</pre>
      ) : (
        <UnavailableLine>
          {view.note || 'This view is unavailable; raw text remains available.'}
        </UnavailableLine>
      )}
      <div className="inspector__chunk-actions">
        <CopyButton text={view.text} />
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          onClick={() => downloadText(`${chunk.chunk_id}-${mode}.txt`, view.text)}
        >
          Download
        </button>
        {detail.pdf.available ? (
          <a
            className="studio__button studio__button--ghost studio__button--small"
            href={inspectorDocumentFileUrl(
              documentId,
              detail.pdf.page_mapping_available
                ? { page: detail.pdf.page }
                : {},
            )}
            target="_blank"
            rel="noreferrer"
          >
            {detail.pdf.page_mapping_available
              ? `View original PDF (p.${detail.pdf.page})`
              : 'View original PDF'}
          </a>
        ) : null}
      </div>
      {detail.pdf.available ? (
        <p className="studio__muted">{detail.pdf.reason}</p>
      ) : null}
      <JsonBlock label="Chunk metadata" value={chunk.metadata} maxHeight={180} />
      <div>
        <strong>Data quality indicators</strong>
        {detail.quality.warnings.length ? (
          <ul className="inspector__warnings">
            {detail.quality.warnings.map((warning) => (
              <li key={warning.code}>
                <StudioPill
                  tone={warning.severity === 'warning' ? 'warn' : 'muted'}
                >
                  {warning.severity}
                </StudioPill>
                <span>{warning.message}</span>
                {warning.evidence ? <code>{warning.evidence}</code> : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="studio__muted">
            No evidence-based warnings for this chunk.
          </p>
        )}
      </div>
      <ChunkCleaningPlayground
        documentId={documentId}
        detail={detail}
        onApplied={onApplied}
      />
    </div>
  )
}

function ChunkExplorer({ documentId }: { documentId: string }) {
  const [search, setSearch] = useState('')
  const [section, setSection] = useState('')
  const [pageNumber, setPageNumber] = useState('')
  const [strategy, setStrategy] = useState('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState<StudioInspectorChunksResponse | null>(null)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [details, setDetails] = useState<Record<string, StudioChunkDetailResponse>>(
    {},
  )
  const [detailBusy, setDetailBusy] = useState('')
  const [detailError, setDetailError] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      const response = await getInspectorChunks(documentId, {
        search: search.trim() || undefined,
        section: section || undefined,
        page_number: pageNumber.trim() ? Number(pageNumber) : undefined,
        strategy: strategy || undefined,
        page,
        page_size: 10,
      })
      setData(response)
    } catch (caught) {
      setError(errorText(caught, 'Unable to load chunks.'))
    } finally {
      setBusy(false)
    }
  }, [documentId, search, section, pageNumber, strategy, page])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const loadDetail = useCallback(
    async (chunkId: string) => {
      setDetailBusy(chunkId)
      setDetailError('')
      try {
        const body = await getInspectorChunkDetail(documentId, chunkId)
        setDetails((current) => ({ ...current, [chunkId]: body }))
      } catch (caught) {
        setDetailError(errorText(caught, 'Unable to load the full chunk.'))
      } finally {
        setDetailBusy('')
      }
    },
    [documentId],
  )

  const toggle = useCallback(
    (chunkId: string) => {
      const next = toggleExpandedChunk(expandedId, chunkId)
      setExpandedId(next)
      setDetailError('')
      if (next && !details[next]) void loadDetail(next)
    },
    [details, expandedId, loadDetail],
  )

  const refreshAfterApply = useCallback(() => {
    setDetails({})
    if (expandedId) void loadDetail(expandedId)
    void load()
  }, [expandedId, load, loadDetail])

  const chunks = data?.chunks ?? []

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Chunk Explorer"
        subtitle="Actual chunks with metadata, char/token counts, neighbors, full-content views, quality checks, and PDF page links."
      >
        <div className="inspector__filters">
          <input
            placeholder="Search chunk content, id, metadata…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(1)
            }}
          />
          <select value={section} onChange={(e) => { setSection(e.target.value); setPage(1) }}>
            <option value="">All sections</option>
            {(data?.facets.sections ?? []).map((item) => (
              <option key={item} value={item}>{item}</option>
            ))}
          </select>
          <select value={strategy} onChange={(e) => { setStrategy(e.target.value); setPage(1) }}>
            <option value="">All strategies</option>
            {(data?.facets.strategies ?? []).map((item) => (
              <option key={item} value={item}>{item}</option>
            ))}
          </select>
          <input
            type="number"
            min={1}
            placeholder="Page #"
            value={pageNumber}
            onChange={(e) => { setPageNumber(e.target.value); setPage(1) }}
          />
        </div>
        {error ? <InlineError message={error} onRetry={() => void load()} /> : null}
        {busy && !data ? <div className="studio__loading">Loading chunks…</div> : null}
        {data ? (
          <>
            <p className="studio__muted">
              {data.document.title} · strategy {data.active_strategy} ·{' '}
              {data.total_chunks} matching chunk(s) of {data.all_chunks} ·{' '}
              {data.source_collection === 'shared_corpus'
                ? 'computed from shared read-only corpus content'
                : 'active uploaded version'}
            </p>
            {chunks.length ? (
              <div className="inspector__chunk-list">
                {chunks.map((chunk) => {
                  const expanded = expandedId === chunk.chunk_id
                  return (
                    <article
                      key={chunk.chunk_id}
                      className={classNames(
                        'inspector__chunk',
                        expanded && 'inspector__chunk--active',
                      )}
                    >
                      <header>
                        <div>
                          <strong>#{chunk.ordinal}</strong>{' '}
                          <code>{chunk.chunk_id}</code>
                          {chunk.section ? <span> · {chunk.section}</span> : null}
                          {chunk.page ? <span> · p.{chunk.page}</span> : null}
                        </div>
                        <div className="inspector__chunk-actions">
                          <StudioPill tone="muted">{chunk.char_count} chars</StudioPill>
                          <StudioPill tone="muted">~{chunk.token_estimate} tok</StudioPill>
                          {chunk.quality_count ? (
                            <StudioPill tone="warn">
                              {chunk.quality_count} check(s)
                            </StudioPill>
                          ) : null}
                          {chunk.page ? (
                            <a
                              className="studio__button studio__button--ghost studio__button--small"
                              href={inspectorDocumentFileUrl(documentId, {
                                page: chunk.page,
                              })}
                              target="_blank"
                              rel="noreferrer"
                            >
                              PDF p.{chunk.page}
                            </a>
                          ) : null}
                          <CopyButton text={chunk.content} />
                          <button
                            type="button"
                            className="studio__button studio__button--ghost studio__button--small"
                            aria-expanded={expanded}
                            onClick={() => toggle(chunk.chunk_id)}
                          >
                            {expanded ? 'Collapse' : 'View full content'}
                          </button>
                        </div>
                      </header>
                      {!expanded ? (
                        <p>
                          {chunk.content}
                          {chunk.content_truncated ? '…' : ''}
                        </p>
                      ) : null}
                      {expanded ? (
                        detailBusy === chunk.chunk_id && !details[chunk.chunk_id] ? (
                          <div className="studio__loading">Loading full chunk…</div>
                        ) : details[chunk.chunk_id] ? (
                          <ChunkDetailViewer
                            documentId={documentId}
                            detail={details[chunk.chunk_id]}
                            onApplied={refreshAfterApply}
                          />
                        ) : detailError ? (
                          <InlineError
                            message={detailError}
                            onRetry={() => void loadDetail(chunk.chunk_id)}
                          />
                        ) : null
                      ) : null}
                    </article>
                  )
                })}
              </div>
            ) : (
              <EmptyState title="No chunks match these filters." />
            )}
            <div className="inspector__pager">
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                disabled={page <= 1}
                onClick={() => setPage((value) => Math.max(1, value - 1))}
              >
                Previous
              </button>
              <span>Page {data.page} of {data.total_pages}</span>
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                disabled={data.page >= data.total_pages}
                onClick={() => setPage((value) => value + 1)}
              >
                Next
              </button>
            </div>
          </>
        ) : null}
      </InspectorSection>
    </div>
  )
}

function EmbeddingExplorer({ documentId }: { documentId: string }) {
  const [overview, setOverview] = useState<StudioInspectorEmbeddingsOverview | null>(
    null,
  )
  const [detail, setDetail] = useState<StudioInspectorDocumentEmbeddings | null>(
    null,
  )
  const [includeValues, setIncludeValues] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      const [overviewBody, detailBody] = await Promise.all([
        getInspectorEmbeddings(),
        getInspectorDocumentEmbeddings(documentId, includeValues).catch(
          () => null,
        ),
      ])
      setOverview(overviewBody)
      setDetail(detailBody)
    } catch (caught) {
      setError(errorText(caught, 'Unable to load embeddings.'))
    } finally {
      setBusy(false)
    }
  }, [documentId, includeValues])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Embedding Explorer"
        subtitle="Provider, model, dimensions, timestamps, and real stored vector values. No vectors are reconstructed."
        actions={
          <label className="inspector__check">
            <input
              type="checkbox"
              checked={includeValues}
              onChange={(e) => setIncludeValues(e.target.checked)}
            />
            Include vector values
          </label>
        }
      >
        {error ? <InlineError message={error} onRetry={() => void load()} /> : null}
        {busy && !overview ? <div className="studio__loading">Loading embeddings…</div> : null}
        {overview ? (
          <>
            <div className="inspector__stats">
              <div><span>Documents</span><strong>{overview.document_count}</strong></div>
              <div><span>Stored vectors</span><strong>{overview.vector_count}</strong></div>
              <div><span>Storage</span><strong>{overview.storage?.backend === 'pgvector' ? 'PostgreSQL + pgvector' : 'Process memory (temporary)'}</strong></div>
            </div>
            {overview.documents.length ? (
              <div className="inspector__table-wrap">
                <table className="inspector__table">
                  <thead>
                    <tr>
                      <th>Document</th>
                      <th>Status</th>
                      <th>Provider / model</th>
                      <th>Dims</th>
                      <th>Chunks / vectors</th>
                      <th>Storage</th>
                      <th>Created</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.documents.map((doc) => (
                      <tr key={doc.document_id}>
                        <td>{doc.title || doc.filename}</td>
                        <td><StatusPill status={doc.status} /></td>
                        <td>{doc.provider || '—'} / {doc.model || '—'}<br /><span className="studio__muted">{doc.model_id || ''}</span></td>
                        <td>{doc.dimensions ?? '—'}</td>
                        <td>{doc.chunk_count} / {doc.vector_count}</td>
                        <td>{doc.persistent ? 'pgvector' : doc.storage_backend}</td>
                        <td>{formatDateTime(doc.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="No uploaded embeddings yet.">
                Upload a document, chunk it, and generate embeddings to inspect real vectors.
              </EmptyState>
            )}
            <UnavailableLine>{overview.shared_corpus.reason}</UnavailableLine>
            {overview.storage?.reason ? (
              <UnavailableLine>{overview.storage.reason}</UnavailableLine>
            ) : null}
          </>
        ) : null}
      </InspectorSection>
      {detail ? (
        <InspectorSection
          title="Vectors for selected document"
          subtitle={detail.available ? `${detail.vector_count} stored vector(s)` : detail.reason}
        >
          {detail.available ? (
            <>
              <KeyValueList
                data={{
                  embedding: detail.embedding,
                  indexing: detail.indexing,
                }}
              />
              <div className="inspector__stack inspector__stack--tight">
                {detail.records.map((record) => {
                  const values = record.vector_values ?? []
                  return (
                    <details className="studio__details" key={record.chunk_id}>
                      <summary>
                        <code>{record.chunk_id}</code> · {record.provider}/{record.model} ·{' '}
                        {record.dimensions}d · norm {record.vector_norm ?? '—'}
                      </summary>
                      <div className="inspector__stats">
                        <div><span>Chunk</span><strong>{record.chunk_id}</strong></div>
                        <div><span>Ordinal</span><strong>{record.ordinal ?? '—'}</strong></div>
                        <div><span>Page</span><strong>{record.page ?? '—'}</strong></div>
                        <div><span>Status</span><strong>{record.status || 'stored'}</strong></div>
                        <div><span>Created</span><strong>{formatDateTime(record.created_at)}</strong></div>
                        <div><span>Model id</span><strong>{record.model_id || record.model_version || '—'}</strong></div>
                      </div>
                      <p className="inspector__chunk-preview">{record.content_preview || record.content || ''}</p>
                      {values.length ? (
                        <>
                          <p className="studio__muted">
                            Compact preview (first {Math.min(12, values.length)} of {values.length} values):{' '}
                            <code>[{values.slice(0, 12).map((n) => Number(n).toFixed(4)).join(', ')}{values.length > 12 ? ', …' : ''}]</code>
                          </p>
                          <JsonBlock
                            label={`Full stored vector JSON (${values.length} values)`}
                            value={values}
                            maxHeight={220}
                          />
                          <JsonBlock
                            label="Stored record metadata"
                            value={{
                              provenance: record.provenance,
                              metadata: record.metadata,
                            }}
                            maxHeight={180}
                          />
                        </>
                      ) : (
                        <UnavailableLine>
                          Vector values were not requested (include values is off).
                        </UnavailableLine>
                      )}
                    </details>
                  )
                })}
              </div>
            </>
          ) : (
            <UnavailableLine>{detail.reason}</UnavailableLine>
          )}
        </InspectorSection>
      ) : null}
    </div>
  )
}

function VectorDbExplorer() {
  const [runtime, setRuntime] = useState<StudioInspectorRuntimeVectors | null>(
    null,
  )
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [query, setQuery] = useState('How do I reset the VPN client?')
  const [search, setSearch] = useState<StudioRetrievalResponse | null>(null)
  const [selectedRecordId, setSelectedRecordId] = useState('')

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      setRuntime(await getInspectorRuntimeVectors())
    } catch (caught) {
      setError(errorText(caught, 'Unable to load the agent runtime vector DB.'))
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  async function runSearch(): Promise<void> {
    if (!query.trim()) return
    setBusy(true)
    setError('')
    setSearch(null)
    try {
      setSearch(await searchInspectorRuntime({ query: query.trim(), k: 8 }))
    } catch (caught) {
      setError(errorText(caught, 'Agent vector similarity search failed.'))
    } finally {
      setBusy(false)
    }
  }

  const records = runtime?.records ?? []
  const selectedRecord =
    records.find((record) => record.chunk_id === selectedRecordId) ?? records[0]

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Agent Runtime Vector DB"
        subtitle="Only the selected agent's runtime knowledge-base index. RAG Studio experimental uploads and vectors are excluded."
        actions={
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={() => void load()}
            disabled={busy}
          >
            Refresh
          </button>
        }
      >
        {error ? <InlineError message={error} onRetry={() => void load()} /> : null}
        {busy && !runtime ? (
          <div className="studio__loading">Loading agent runtime vector index…</div>
        ) : null}
        {runtime ? (
          <>
            <div className="inspector__stats">
              <div><span>Backend</span><strong>{runtime.backend}</strong></div>
              <div><span>Persistent</span><strong>{runtime.persistent ? 'yes' : 'no'}</strong></div>
              <div><span>Documents</span><strong>{runtime.document_count}</strong></div>
              <div><span>Vectors</span><strong>{runtime.vector_count}</strong></div>
              <div><span>Dimensions</span><strong>{runtime.index.dimension ? formatNumber(runtime.index.dimension) : 'Not captured'}</strong></div>
              <div><span>Model</span><strong>{runtime.index.model || 'Not captured'}</strong></div>
            </div>
            <UnavailableLine>{runtime.note}</UnavailableLine>
            <div className="inspector__result">
              <strong>Agent runtime index</strong>
              <KeyValueList
                data={{
                  backend: runtime.index.backend,
                  available: runtime.index.available,
                  reason: runtime.index.reason,
                  total_vectors: runtime.index.total_vectors,
                  dimension: runtime.index.dimension,
                  model: runtime.index.model,
                  embedding_available: runtime.index.embedding_available,
                  scope: runtime.scope,
                }}
              />
            </div>
            {runtime.documents.length ? (
              <div className="inspector__table-wrap">
                <table className="inspector__table">
                  <thead>
                    <tr>
                      <th>Agent document</th>
                      <th>Chunks</th>
                      <th>Collection</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runtime.documents.map((doc, index) => (
                      <tr key={`${String(doc.document_id)}-${index}`}>
                        <td>{String(doc.title || doc.document_id || 'Runtime document')}</td>
                        <td>{formatNumber(Number(doc.chunk_count || 0))}</td>
                        <td>agent_runtime</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="No agent runtime documents returned.">
                The configured index did not expose any authorized documents.
              </EmptyState>
            )}

            {records.length ? (
              <div className="learn-stack">
                <div className="learn-record-list" role="list">
                  {records.map((record) => (
                    <button
                      type="button"
                      role="listitem"
                      key={record.chunk_id}
                      className={classNames(
                        'learn-record',
                        selectedRecord?.chunk_id === record.chunk_id && 'learn-record--active',
                      )}
                      aria-pressed={selectedRecord?.chunk_id === record.chunk_id}
                      onClick={() => setSelectedRecordId(record.chunk_id)}
                    >
                      <span className="learn-record__head">
                        <strong>{record.title || record.document_id}</strong>
                        <span className="learn-record__meta">
                          {record.section || 'Whole document'}
                          {record.page !== null ? ` · p.${record.page}` : ''}
                        </span>
                      </span>
                      <span className="learn-record__preview">
                        {record.content_preview || record.content}
                      </span>
                      <span className="learn-record__tags">
                        <span className="studio__tag">{formatNumber(record.dimensions)} dims</span>
                        <span className="studio__tag">{record.model || 'model not reported'}</span>
                        <span className="studio__tag">agent runtime</span>
                      </span>
                    </button>
                  ))}
                </div>
                {selectedRecord ? (
                  <article className="learn-record-detail">
                    <header className="learn-record-detail__head">
                      <div>
                        <p className="learn-kicker">Agent runtime vector record</p>
                        <h4>{selectedRecord.title || selectedRecord.document_id}</h4>
                        <p className="studio__muted">
                          {selectedRecord.section || 'Whole document'}
                          {selectedRecord.page !== null ? ` · page ${selectedRecord.page}` : ''}
                        </p>
                      </div>
                      <StudioPill tone="ok">{formatNumber(selectedRecord.dimensions)} dims</StudioPill>
                    </header>
                    <pre className="studio__chunk-text">{selectedRecord.content || 'Not captured'}</pre>
                    <dl className="learn-facts">
                      <div><dt>Document ID</dt><dd><code>{selectedRecord.document_id}</code></dd></div>
                      <div><dt>Chunk ID</dt><dd><code>{selectedRecord.chunk_id}</code></dd></div>
                      <div><dt>Model</dt><dd>{selectedRecord.model || 'Not reported'}</dd></div>
                      <div><dt>Dimensions</dt><dd>{formatNumber(selectedRecord.dimensions)}</dd></div>
                      <div><dt>Vector norm</dt><dd>{selectedRecord.vector_norm}</dd></div>
                      <div><dt>Storage</dt><dd>Agent runtime FAISS index</dd></div>
                    </dl>
                    <details className="studio__details">
                      <summary>Advanced details: full stored vector values</summary>
                      {selectedRecord.vector_values.length ? (
                        <div className="learn-vector-grid">
                          {selectedRecord.vector_values.map((value, index) => (
                            <span className="learn-vector-cell" key={index}>
                              <em>{index}</em>
                              <code>{value}</code>
                            </span>
                          ))}
                        </div>
                      ) : (
                        <p className="studio__muted">
                          This record returned a preview only; full vector values were not reconstructed.
                        </p>
                      )}
                    </details>
                  </article>
                ) : null}
              </div>
            ) : null}

            {runtime.pgvector ? (
              <details className="studio__details">
                <summary>Agent runtime pgvector status (read-only)</summary>
                <KeyValueList data={runtime.pgvector} />
              </details>
            ) : null}
          </>
        ) : null}
      </InspectorSection>

      <InspectorSection
        title="Agent similarity search"
        subtitle="Search only the agent runtime knowledge-base index. RAG Studio vectors are never used as a fallback."
      >
        <div className="inspector__form inspector__form--inline">
          <input
            placeholder="Query text"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <button
            type="button"
            className="studio__button studio__button--primary studio__button--small"
            disabled={busy || !query.trim()}
            onClick={() => void runSearch()}
          >
            Search agent index
          </button>
        </div>
        {search ? (
          <div className="inspector__stack inspector__stack--tight">
            <KeyValueList
              data={{
                query: search.query,
                backend: search.backend || '',
                hits: search.hit_count ?? search.hits.length,
                scope: search.scope,
                embedding: search.embedding,
              }}
            />
            {search.hits.length ? (
              search.hits.map((hit) => (
                <div className="inspector__chunk" key={`${hit.rank}-${hit.chunk_id}`}>
                  <header>
                    <strong>#{hit.rank} {hit.title}</strong>
                    <span>
                      score {hit.score ?? '—'} · {hit.backend || 'runtime'} · page {hit.page ?? '—'}
                    </span>
                  </header>
                  <p>{hit.snippet}</p>
                  <span className="studio__muted">
                    {hit.section || 'Whole document'} · {hit.chunk_id}
                  </span>
                </div>
              ))
            ) : (
              <UnavailableLine>No agent runtime chunk matched that query.</UnavailableLine>
            )}
          </div>
        ) : null}
      </InspectorSection>
    </div>
  )
}

export default function InspectorKb() {
  const [kb, setKb] = useState<StudioInspectorKbResponse | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [search, setSearch] = useState('')
  const [subview, setSubview] = useState<KbSubView>('documents')
  const [selectedId, setSelectedId] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      const response = await getInspectorKb(search.trim())
      setKb(response)
      if (!selectedId) {
        const first =
          response.uploads.documents[0]?.document_id ||
          response.shared_corpus.documents[0]?.document_id ||
          ''
        if (first) setSelectedId(first)
      }
    } catch (caught) {
      setError(errorText(caught, 'Unable to load knowledge base.'))
    } finally {
      setBusy(false)
    }
  }, [search, selectedId])

  useEffect(() => {
    void Promise.resolve().then(load)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, refreshKey])

  const allDocs = useMemo(
    () => [
      ...(kb?.uploads.documents ?? []),
      ...(kb?.shared_corpus.documents ?? []),
    ],
    [kb],
  )
  const selectedDoc =
    allDocs.find((item) => item.document_id === selectedId) ?? null

  return (
    <div className="inspector__kb">
      <div className="inspector__subnav" role="tablist" aria-label="Knowledge base views">
        {(
          [
            ['documents', 'Documents'],
            ['chunks', 'Chunks'],
            ['embeddings', 'Embeddings'],
            ['vectors', 'Vector DB'],
          ] as Array<[KbSubView, string]>
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={subview === id}
            className={classNames(
              'inspector__subtab',
              subview === id && 'is-active',
            )}
            onClick={() => setSubview(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {subview === 'vectors' ? (
        <VectorDbExplorer />
      ) : (
        <div className="inspector__kb-layout">
          <aside className="inspector__kb-side">
            <InspectorSection
              title="Knowledge Base"
              subtitle="Agent knowledge-base uploads are caller-scoped; shared corpus is read-only."
              actions={
                <button
                  type="button"
                  className="studio__button studio__button--ghost studio__button--small"
                  onClick={() => setRefreshKey((v) => v + 1)}
                  disabled={busy}
                >
                  Refresh
                </button>
              }
            >
              <div className="inspector__form inspector__form--inline">
                <input
                  placeholder="Search documents…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
              <FileUpload
                onUploaded={(id) => {
                  setSelectedId(id)
                  setRefreshKey((v) => v + 1)
                }}
              />
              {error ? <InlineError message={error} onRetry={() => setRefreshKey((v) => v + 1)} /> : null}
              {kb ? (
                <>
                  <div className="inspector__group-label">
                    Agent knowledge-base documents ({kb.uploads.count})
                  </div>
                  {kb.uploads.documents.length ? (
                    kb.uploads.documents.map((doc) => (
                      <DocumentRow
                        key={doc.document_id}
                        doc={doc}
                        active={selectedId === doc.document_id}
                        onSelect={() => setSelectedId(doc.document_id)}
                      />
                    ))
                  ) : (
                    <p className="studio__muted">No uploaded documents in this scope.</p>
                  )}
                  <div className="inspector__group-label">
                    Shared / sample corpus ({kb.shared_corpus.count})
                  </div>
                  {kb.shared_corpus.available ? (
                    kb.shared_corpus.documents.map((doc) => (
                      <DocumentRow
                        key={doc.document_id}
                        doc={doc}
                        active={selectedId === doc.document_id}
                        onSelect={() => setSelectedId(doc.document_id)}
                      />
                    ))
                  ) : (
                    <UnavailableLine>
                      {kb.shared_corpus.reason || 'Shared corpus manifest unavailable.'}
                    </UnavailableLine>
                  )}
                  <p className="studio__muted">
                    Supported upload types: {kb.supported_file_types.join(', ')} ·
                    max {formatBytes(kb.max_upload_bytes)}
                  </p>
                </>
              ) : busy ? (
                <div className="studio__loading">Loading knowledge base…</div>
              ) : null}
            </InspectorSection>
          </aside>
          <div className="inspector__kb-main">
            {subview === 'documents' ? (
              selectedId && selectedDoc ? (
                <DocumentDetail
                  documentId={selectedId}
                  refreshKey={refreshKey}
                  onChanged={() => setRefreshKey((v) => v + 1)}
                />
              ) : (
                <EmptyState title="Select a document to inspect its metadata and versions." />
              )
            ) : null}
            {subview === 'chunks' ? (
              selectedId ? (
                <ChunkExplorer documentId={selectedId} />
              ) : (
                <EmptyState title="Select a document to explore its chunks." />
              )
            ) : null}
            {subview === 'embeddings' ? (
              selectedId ? (
                <EmbeddingExplorer documentId={selectedId} />
              ) : (
                <EmptyState title="Select a document to explore its embeddings." />
              )
            ) : null}
          </div>
        </div>
      )}
    </div>
  )
}
