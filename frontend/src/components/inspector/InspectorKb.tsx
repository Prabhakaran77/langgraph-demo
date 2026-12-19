import { useCallback, useEffect, useMemo, useState } from 'react'

import {
  compareInspectorVersions,
  deleteInspectorDocument,
  getInspectorChunks,
  getInspectorDocumentEmbeddings,
  getInspectorDocumentHistory,
  getInspectorEmbeddings,
  getInspectorKb,
  getStudioVectorDatabase,
  getStudioVectorRecords,
  getStudioVectorStore,
  inspectorDocumentFileUrl,
  replaceInspectorDocument,
  reprocessInspectorDocument,
  rollbackInspectorDocument,
  searchStudioVectors,
  uploadStudioDocument,
} from '../../api/studio'
import type {
  StudioInspectorChunk,
  StudioInspectorChunksResponse,
  StudioInspectorCompareResponse,
  StudioInspectorDocument,
  StudioInspectorDocumentEmbeddings,
  StudioInspectorEmbeddingsOverview,
  StudioInspectorHistoryResponse,
  StudioInspectorKbResponse,
  StudioInspectorOperationResponse,
  StudioVectorDbOverview,
  StudioVectorDbRecordsResponse,
  StudioVectorSearchResponse,
  StudioVectorStore,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import { formatBytes, formatDateTime } from '../../lib/studio'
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
        const uploaded = await uploadStudioDocument({
          filename: name,
          content_base64: base64,
        })
        const id = String((uploaded as unknown as Record<string, unknown>).document_id || uploaded.id || '')
        setFile(null)
        onUploaded(id)
      } else {
        const content = await file.text()
        const uploaded = await uploadStudioDocument({ filename: name, content })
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

function ChunkExplorer({ documentId }: { documentId: string }) {
  const [search, setSearch] = useState('')
  const [section, setSection] = useState('')
  const [pageNumber, setPageNumber] = useState('')
  const [strategy, setStrategy] = useState('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState<StudioInspectorChunksResponse | null>(null)
  const [selected, setSelected] = useState<StudioInspectorChunk | null>(null)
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

  const chunks = data?.chunks ?? []
  const selectedIndex = selected
    ? chunks.findIndex((item) => item.chunk_id === selected.chunk_id)
    : -1

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Chunk Explorer"
        subtitle="Actual active chunks with metadata, char/token counts, neighbors, and PDF page links."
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
                {chunks.map((chunk) => (
                  <article
                    key={chunk.chunk_id}
                    className={classNames(
                      'inspector__chunk',
                      selected?.chunk_id === chunk.chunk_id &&
                        'inspector__chunk--active',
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
                          onClick={() =>
                            setSelected(
                              selected?.chunk_id === chunk.chunk_id ? null : chunk,
                            )
                          }
                        >
                          {selected?.chunk_id === chunk.chunk_id ? 'Collapse' : 'Details'}
                        </button>
                      </div>
                    </header>
                    <p className={selected?.chunk_id === chunk.chunk_id ? 'is-full' : ''}>
                      {chunk.content}
                      {chunk.content_truncated ? '…' : ''}
                    </p>
                    {selected?.chunk_id === chunk.chunk_id ? (
                      <div className="inspector__chunk-detail">
                        <div className="inspector__stats">
                          <div><span>Document</span><strong>{chunk.document_id}</strong></div>
                          <div><span>Version</span><strong>{chunk.document_version}</strong></div>
                          <div><span>Strategy</span><strong>{chunk.strategy}</strong></div>
                          <div><span>Size / overlap</span><strong>{chunk.chunk_size ?? '—'} / {chunk.chunk_overlap ?? '—'}</strong></div>
                          <div><span>Boundary</span><strong>{chunk.boundary_policy ?? '—'}</strong></div>
                          <div><span>Prev / next</span><strong>{chunk.prev_chunk_id ? 'prev' : '—'} / {chunk.next_chunk_id ? 'next' : '—'}</strong></div>
                        </div>
                        <JsonBlock label="Chunk metadata" value={chunk.metadata} maxHeight={200} />
                        <div className="inspector__actions">
                          <button
                            type="button"
                            className="studio__button studio__button--ghost studio__button--small"
                            disabled={selectedIndex <= 0}
                            onClick={() => {
                              const prevId = chunk.prev_chunk_id
                              const match = chunks.find((item) => item.chunk_id === prevId)
                              if (match) setSelected(match)
                            }}
                          >
                            Previous chunk
                          </button>
                          <button
                            type="button"
                            className="studio__button studio__button--ghost studio__button--small"
                            disabled={selectedIndex < 0 || selectedIndex >= chunks.length - 1}
                            onClick={() => {
                              const nextId = chunk.next_chunk_id
                              const match = chunks.find((item) => item.chunk_id === nextId)
                              if (match) setSelected(match)
                            }}
                          >
                            Next chunk
                          </button>
                        </div>
                      </div>
                    ) : null}
                  </article>
                ))}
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
              <div><span>Storage</span><strong>process memory / pgvector</strong></div>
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
  const [overview, setOverview] = useState<StudioVectorDbOverview | null>(null)
  const [records, setRecords] = useState<StudioVectorDbRecordsResponse | null>(
    null,
  )
  const [store, setStore] = useState<StudioVectorStore | null>(null)
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState<StudioVectorSearchResponse | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      const [db, rec, st] = await Promise.all([
        getStudioVectorDatabase().catch(() => null),
        getStudioVectorRecords(undefined, 50),
        getStudioVectorStore().catch(() => null),
      ])
      setOverview(db)
      setRecords(rec)
      setStore(st)
    } catch (caught) {
      setError(errorText(caught, 'Unable to load vector database.'))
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
    try {
      const response = await searchStudioVectors({ query: query.trim(), top_k: 8 })
      setSearch(response)
    } catch (caught) {
      setError(errorText(caught, 'Vector similarity search failed.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Vector DB Explorer"
        subtitle="Actual persisted records and similarity search against the real index."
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
        {busy && !overview && !records ? (
          <div className="studio__loading">Loading vector store…</div>
        ) : null}
        {overview ? (
          <>
            <div className="inspector__stats">
              <div><span>Backend</span><strong>{overview.backend}</strong></div>
              <div><span>Persistent</span><strong>{overview.persistent ? 'yes' : 'no (process memory)'}</strong></div>
              <div><span>Documents</span><strong>{overview.document_count}</strong></div>
              <div><span>Vectors</span><strong>{overview.vector_count}</strong></div>
              <div><span>Schema / dims</span><strong>{overview.schema.schema} / {overview.schema.configured_vector_dimension}</strong></div>
              <div><span>Experiments</span><strong>{overview.experiment_count}</strong></div>
            </div>
            <UnavailableLine>{overview.note}</UnavailableLine>
            {store ? (
              <div className="inspector__result">
                <strong>Shared / sample corpus index (read-only)</strong>
                <KeyValueList
                  data={{
                    faiss_available: store.faiss?.available,
                    faiss_reason: store.faiss?.reason,
                    chunk_count: store.faiss?.chunk_count,
                    embedding: store.faiss?.embedding,
                    pgvector: store.pgvector,
                  }}
                />
              </div>
            ) : null}
            {overview.documents.length ? (
              <div className="inspector__table-wrap">
                <table className="inspector__table">
                  <thead>
                    <tr>
                      <th>Document</th>
                      <th>Collection</th>
                      <th>Chunks</th>
                      <th>Vectors</th>
                      <th>Storage</th>
                      <th>Model</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.documents.map((doc) => (
                      <tr key={doc.document_id}>
                        <td>{doc.title || doc.filename}</td>
                        <td>upload</td>
                        <td>{doc.chunk_count}</td>
                        <td>{doc.vector_count}</td>
                        <td>{doc.persistent ? 'pgvector' : doc.storage_backend || 'session'}</td>
                        <td>{String(doc.embedding?.provider || '—')} / {String(doc.embedding?.model || '—')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="No upload vectors in the vector database yet." />
            )}
            {overview.experiments.length ? (
              <details className="studio__details">
                <summary>{overview.experiments.length} vector experiment record(s)</summary>
                {overview.experiments.slice(0, 20).map((item) => (
                  <JsonBlock
                    key={item.id}
                    label={`${item.label} · ${item.chunk_id}`}
                    value={item}
                    maxHeight={180}
                  />
                ))}
              </details>
            ) : null}
          </>
        ) : null}
      </InspectorSection>

      <InspectorSection
        title="Similarity search"
        subtitle="Query against the actual configured vector index; scores are returned by the backend."
      >
        <div className="inspector__form inspector__form--inline">
          <input
            placeholder="Query text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button
            type="button"
            className="studio__button studio__button--primary studio__button--small"
            disabled={busy || !query.trim()}
            onClick={() => void runSearch()}
          >
            Search vectors
          </button>
        </div>
        {search ? (
          <div className="inspector__stack inspector__stack--tight">
            <KeyValueList
              data={{
                query: search.query,
                metric: search.metric,
                top_k: search.top_k,
                model: `${search.model} (${search.dimensions}d)`,
                embedding: search.embedding,
                note: search.note,
              }}
            />
            {search.results.length ? (
              search.results.map((hit) => (
                <div className="inspector__chunk" key={`${hit.rank}-${hit.chunk_id}`}>
                  <header>
                    <strong>#{hit.rank} {hit.document_name}</strong>
                    <span>
                      score {hit.score ?? '—'} · distance {hit.distance ?? '—'} ·{' '}
                      {hit.source} · {hit.backend}
                    </span>
                  </header>
                  <p>{hit.content}</p>
                </div>
              ))
            ) : (
              <UnavailableLine>{search.explanation || search.note}</UnavailableLine>
            )}
          </div>
        ) : null}
      </InspectorSection>

      {records ? (
        <InspectorSection
          title="Stored vector records"
          subtitle={`${records.count} record(s) returned from the vector store.`}
        >
          {records.records.length ? (
            <div className="inspector__stack inspector__stack--tight">
              {records.records.slice(0, 25).map((record, index) => (
                <details
                  className="studio__details"
                  key={`${record.chunk_id}-${record.document_id || index}`}
                >
                  <summary>
                    <code>{record.chunk_id}</code> · {record.filename || record.document_id} ·{' '}
                    {record.dimensions}d · {record.provider}/{record.model}
                  </summary>
                  <JsonBlock label="Stored record" value={record} maxHeight={200} />
                </details>
              ))}
            </div>
          ) : (
            <EmptyState title="No stored vector records returned." />
          )}
        </InspectorSection>
      ) : null}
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
              subtitle="Uploads are caller-scoped; shared corpus is read-only."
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
                    Uploaded documents ({kb.uploads.count})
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
