import { useState } from 'react'
import type { ChangeEvent } from 'react'

import {
  clearPlaygroundDocuments,
  createPlaygroundDataset,
  deletePlaygroundDataset,
  deletePlaygroundDocument,
  getPlaygroundDocument,
  readFileForUpload,
  uploadPlaygroundDocument,
} from '../../api/playground'
import type {
  PlaygroundDataset,
  PlaygroundDocument,
} from '../../api/playground'
import { formatBytes, formatDateTime } from '../../lib/studio'
import Icon from '../Icon'
import { PgEmpty, PgNotice } from './PlaygroundUi'
import { StudioPill } from './StudioUi'

const ACCEPT =
  '.pdf,.docx,.txt,.md,.markdown,.html,.htm'

export interface DocumentManagerProps {
  documents: PlaygroundDocument[]
  datasets: PlaygroundDataset[]
  moduleId?: string
  onReload: () => void
  onNotice: (message: string, error?: boolean) => void
}

export default function DocumentManager({
  documents,
  datasets,
  moduleId = 'default',
  onReload,
  onNotice,
}: DocumentManagerProps) {
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState('')
  const [chunkStrategy, setChunkStrategy] = useState('recursive')
  const [expandedId, setExpandedId] = useState('')
  const [expandedDocument, setExpandedDocument] =
    useState<PlaygroundDocument | null>(null)
  const [detailError, setDetailError] = useState('')
  const [deletingId, setDeletingId] = useState('')

  const [datasetName, setDatasetName] = useState('')
  const [datasetDescription, setDatasetDescription] = useState('')
  const [datasetItems, setDatasetItems] = useState('')
  const [datasetDocumentIds, setDatasetDocumentIds] = useState<string[]>([])
  const [creatingDataset, setCreatingDataset] = useState(false)
  const [datasetError, setDatasetError] = useState('')

  const handleFiles = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!files.length) return
    setUploading(true)
    setUploadError('')
    let uploaded = 0
    try {
      for (const file of files) {
        try {
          const content_base64 = await readFileForUpload(file)
          await uploadPlaygroundDocument(
            {
              filename: file.name,
              content_base64,
              chunk_strategy: chunkStrategy,
            },
            moduleId,
          )
          uploaded += 1
        } catch (caught) {
          setUploadError(
            caught instanceof Error
              ? `${file.name}: ${caught.message}`
              : `${file.name}: upload failed`,
          )
        }
      }
      if (uploaded > 0) {
        onNotice(
          `Uploaded and processed ${uploaded} document${uploaded === 1 ? '' : 's'}.`,
        )
      }
      onReload()
    } finally {
      setUploading(false)
    }
  }

  const handleClearDocuments = async () => {
    if (!documents.length) return
    if (
      typeof window !== 'undefined' &&
      !window.confirm('Clear all documents in this playground session?')
    ) {
      return
    }
    setUploadError('')
    try {
      await clearPlaygroundDocuments(moduleId)
      setDatasetDocumentIds([])
      setExpandedId('')
      setExpandedDocument(null)
      onNotice('Cleared documents for this playground session.')
      onReload()
    } catch (caught) {
      setUploadError(
        caught instanceof Error ? caught.message : 'Unable to clear documents.',
      )
    }
  }

  const handleDelete = async (document: PlaygroundDocument) => {
    setDeletingId(document.id)
    setUploadError('')
    try {
      await deletePlaygroundDocument(document.id, moduleId)
      setDatasetDocumentIds((previous) =>
        previous.filter((id) => id !== document.id),
      )
      onNotice(`Deleted document “${document.title || document.filename}”.`)
      onReload()
    } catch (caught) {
      setUploadError(
        caught instanceof Error ? caught.message : 'Unable to delete document.',
      )
    } finally {
      setDeletingId('')
    }
  }

  const handleToggleDetails = async (document: PlaygroundDocument) => {
    if (expandedId === document.id) {
      setExpandedId('')
      setExpandedDocument(null)
      return
    }
    setDetailError('')
    try {
      const response = await getPlaygroundDocument(document.id, true, moduleId)
      setExpandedDocument(response.document)
      setExpandedId(document.id)
    } catch (caught) {
      setDetailError(
        caught instanceof Error
          ? caught.message
          : 'Unable to load document details.',
      )
    }
  }

  const handleCreateDataset = async () => {
    if (!datasetName.trim()) {
      setDatasetError('Dataset name is required.')
      return
    }
    setCreatingDataset(true)
    setDatasetError('')
    try {
      await createPlaygroundDataset(
        {
          name: datasetName.trim(),
          description: datasetDescription.trim(),
          items: datasetItems.trim() || undefined,
          document_ids: datasetDocumentIds,
        },
        moduleId,
      )
      setDatasetName('')
      setDatasetDescription('')
      setDatasetItems('')
      setDatasetDocumentIds([])
      onNotice('Dataset created.')
      onReload()
    } catch (caught) {
      setDatasetError(
        caught instanceof Error ? caught.message : 'Unable to create dataset.',
      )
    } finally {
      setCreatingDataset(false)
    }
  }

  const handleDeleteDataset = async (dataset: PlaygroundDataset) => {
    setDatasetError('')
    try {
      await deletePlaygroundDataset(dataset.id, moduleId)
      onNotice(`Deleted dataset “${dataset.name}”.`)
      onReload()
    } catch (caught) {
      setDatasetError(
        caught instanceof Error ? caught.message : 'Unable to delete dataset.',
      )
    }
  }

  return (
    <section className="pg-panel pg-doc-manager" aria-label="Documents and datasets">
      <div className="pg-panel__head">
        <h3>Your documents &amp; datasets</h3>
        <div className="pg-actions">
          <span className="pg-muted">
            {documents.length} document(s) · {datasets.length} dataset(s)
          </span>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            disabled={!documents.length}
            onClick={() => void handleClearDocuments()}
          >
            Clear Documents
          </button>
        </div>
      </div>
      <p className="pg-muted">
        Upload your own PDF, DOCX, TXT, MD, or HTML files. Upload is optional:
        every module has a clearly labelled synthetic example when you select
        nothing.
      </p>

      <div className="pg-doc-upload">
        <label className="studio__field pg-field" htmlFor="pg-doc-upload">
          <span>Upload documents</span>
          <input
            id="pg-doc-upload"
            type="file"
            accept={ACCEPT}
            multiple
            disabled={uploading}
            onChange={(event) => void handleFiles(event)}
          />
        </label>
        <label className="studio__field pg-field" htmlFor="pg-doc-strategy">
          <span>Chunking strategy for uploads</span>
          <select
            id="pg-doc-strategy"
            value={chunkStrategy}
            onChange={(event) => setChunkStrategy(event.target.value)}
          >
            <option value="recursive">recursive (default)</option>
            <option value="fixed">fixed</option>
            <option value="heading">heading</option>
          </select>
        </label>
        {uploading ? (
          <span className="pg-muted" role="status">
            Uploading and processing…
          </span>
        ) : null}
      </div>
      {uploadError ? <PgNotice tone="danger">{uploadError}</PgNotice> : null}
      {detailError ? <PgNotice tone="danger">{detailError}</PgNotice> : null}

      {documents.length ? (
        <div className="pg-table-scroll">
          <table className="pg-table pg-table--compact">
            <thead>
              <tr>
                <th>Document</th>
                <th>Type</th>
                <th>Status</th>
                <th>Chunks</th>
                <th>Size</th>
                <th>Uploaded</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {documents.map((document) => (
                <tr key={document.id}>
                  <td>
                    <strong>{document.title || document.filename}</strong>
                    <small className="pg-cell-sub">{document.filename}</small>
                    <small className="pg-cell-sub pg-mono">{document.id}</small>
                  </td>
                  <td>{document.source_type}</td>
                  <td>
                    <StudioPill
                      tone={
                        document.status === 'indexed'
                          ? 'ok'
                          : document.status === 'failed'
                            ? 'danger'
                            : 'warn'
                      }
                    >
                      {document.status}
                    </StudioPill>
                    {document.error ? (
                      <small className="pg-cell-sub pg-error-text">
                        {document.error}
                      </small>
                    ) : null}
                  </td>
                  <td>{document.chunk_count}</td>
                  <td>{formatBytes(document.size_bytes)}</td>
                  <td>{formatDateTime(document.created_at)}</td>
                  <td>
                    <div className="pg-actions">
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => void handleToggleDetails(document)}
                      >
                        {expandedId === document.id ? 'Hide' : 'Details'}
                      </button>
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        disabled={deletingId === document.id}
                        onClick={() => void handleDelete(document)}
                      >
                        <Icon name="trash" size={12} />
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <PgEmpty title="No documents uploaded yet.">
          Upload a file above, or run with the labelled synthetic sample.
        </PgEmpty>
      )}

      {expandedDocument && expandedDocument.id === expandedId ? (
        <div className="pg-doc-details">
          <h4>Processing pipeline: {expandedDocument.title}</h4>
          <div className="pg-table-scroll">
            <table className="pg-table pg-table--compact">
              <thead>
                <tr>
                  <th>Stage</th>
                  <th>Status</th>
                  <th>Duration</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {expandedDocument.pipeline.map((stage, index) => (
                  <tr key={`${stage.stage}-${index}`}>
                    <td>{stage.stage}</td>
                    <td>{stage.status}</td>
                    <td>
                      {typeof stage.duration_ms === 'number'
                        ? `${stage.duration_ms} ms`
                        : '—'}
                    </td>
                    <td>{stage.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h4>
            Chunks ({expandedDocument.chunks?.length ?? expandedDocument.chunk_count})
          </h4>
          <div className="pg-doc-chunks">
            {(expandedDocument.chunks ?? []).slice(0, 20).map((chunk) => (
              <article key={chunk.chunk_id} className="pg-doc-chunk">
                <header>
                  <strong>#{chunk.ordinal}</strong>
                  <StudioPill>{chunk.section || 'Document'}</StudioPill>
                  {chunk.page !== null && chunk.page !== undefined ? (
                    <StudioPill>page {chunk.page}</StudioPill>
                  ) : null}
                  <span className="pg-muted">
                    {chunk.char_count} chars · ~{chunk.token_estimate} tokens
                  </span>
                </header>
                <p>{chunk.content}</p>
              </article>
            ))}
          </div>
        </div>
      ) : null}

      <div className="pg-doc-dataset">
        <h4>Create a dataset</h4>
        <p className="pg-muted">
          Paste test cases as JSON (
          <code>{'[{"input":"question","expected":"answer"}]'}</code>) or one
          per line as <code>question | expected answer</code>.
        </p>
        <div className="pg-config-grid">
          <label className="studio__field pg-field" htmlFor="pg-dataset-name">
            <span>Dataset name</span>
            <input
              id="pg-dataset-name"
              type="text"
              value={datasetName}
              maxLength={120}
              onChange={(event) => setDatasetName(event.target.value)}
              placeholder="HR policy questions"
            />
          </label>
          <label
            className="studio__field pg-field"
            htmlFor="pg-dataset-description"
          >
            <span>Description</span>
            <input
              id="pg-dataset-description"
              type="text"
              value={datasetDescription}
              maxLength={500}
              onChange={(event) => setDatasetDescription(event.target.value)}
              placeholder="Questions and expected answers"
            />
          </label>
        </div>
        <label className="studio__field pg-field" htmlFor="pg-dataset-items">
          <span>Test cases</span>
          <textarea
            id="pg-dataset-items"
            rows={3}
            value={datasetItems}
            onChange={(event) => setDatasetItems(event.target.value)}
            placeholder={'How many leave days? | 20 days\nWhat is the support SLA? | four hours'}
          />
        </label>
        {documents.length ? (
          <div className="pg-doc-attach">
            <span className="pg-muted">Attach documents (optional)</span>
            <div className="pg-select-list">
              {documents.map((document) => {
                const selected = datasetDocumentIds.includes(document.id)
                return (
                  <label
                    key={document.id}
                    className={
                      selected
                        ? 'pg-select-item pg-select-item--selected'
                        : 'pg-select-item'
                    }
                  >
                    <input
                      type="checkbox"
                      checked={selected}
                      onChange={() =>
                        setDatasetDocumentIds((previous) =>
                          selected
                            ? previous.filter((id) => id !== document.id)
                            : [...previous, document.id],
                        )
                      }
                    />
                    <span>
                      <strong>{document.title || document.filename}</strong>
                      <small>{document.id}</small>
                    </span>
                  </label>
                )
              })}
            </div>
          </div>
        ) : null}
        {datasetError ? <PgNotice tone="danger">{datasetError}</PgNotice> : null}
        <div className="pg-actions">
          <button
            type="button"
            className="studio__button"
            disabled={creatingDataset}
            onClick={() => void handleCreateDataset()}
          >
            {creatingDataset ? 'Creating…' : 'Create dataset'}
          </button>
        </div>
      </div>

      {datasets.length ? (
        <div className="pg-table-scroll">
          <table className="pg-table pg-table--compact">
            <thead>
              <tr>
                <th>Dataset</th>
                <th>Items</th>
                <th>Attached documents</th>
                <th>Updated</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {datasets.map((dataset) => (
                <tr key={dataset.id}>
                  <td>
                    <strong>{dataset.name}</strong>
                    <small className="pg-cell-sub">{dataset.description}</small>
                    <small className="pg-cell-sub pg-mono">{dataset.id}</small>
                  </td>
                  <td>{dataset.item_count ?? dataset.items?.length ?? 0}</td>
                  <td>
                    {(dataset.document_ids ?? []).length
                      ? (dataset.document_ids ?? []).join(', ')
                      : 'none'}
                  </td>
                  <td>{formatDateTime(dataset.updated_at)}</td>
                  <td>
                    <button
                      type="button"
                      className="studio__button studio__button--ghost studio__button--small"
                      onClick={() => void handleDeleteDataset(dataset)}
                    >
                      <Icon name="trash" size={12} />
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  )
}
