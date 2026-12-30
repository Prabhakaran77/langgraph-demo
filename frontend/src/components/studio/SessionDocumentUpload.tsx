import { useState } from 'react'
import type { ChangeEvent } from 'react'

import {
  clearPlaygroundDocuments,
  deletePlaygroundDocument,
  listPlaygroundDocuments,
  readFileForUpload,
  uploadPlaygroundDocument,
} from '../../api/playground'
import type { PlaygroundDocument } from '../../api/playground'
import { classNames } from '../../lib/format'
import {
  documentStatusLabel,
  documentTypeLabel,
  fileSizeLabel,
  fileTypeLabel,
} from '../../lib/rerankDocuments'
import { useStudioResource } from './useStudioResource'

interface PendingFile {
  id: string
  file: File
  name: string
  sizeLabel: string
  typeLabel: string
}

const UPLOAD_ACCEPT = '.pdf,.docx,.txt,.md,.markdown,.html,.htm'
const MAX_UPLOAD_BYTES = 4 * 1024 * 1024

let pendingSequence = 0

export default function SessionDocumentUpload({
  moduleId,
  title = 'Session documents',
  onChange,
}: {
  moduleId: string
  title?: string
  onChange?: (documents: PlaygroundDocument[], selectedIds: string[]) => void
}) {
  const resource = useStudioResource(() => listPlaygroundDocuments(moduleId))
  const [localDocuments, setLocalDocuments] =
    useState<PlaygroundDocument[] | null>(null)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([])
  const [pendingErrors, setPendingErrors] = useState<Record<string, string>>({})
  const [uploading, setUploading] = useState(false)
  const [uploadingName, setUploadingName] = useState('')
  const [statusMessage, setStatusMessage] = useState('')
  const [error, setError] = useState('')
  const documents = localDocuments ?? resource.data?.documents ?? []

  function emit(nextDocuments: PlaygroundDocument[], nextSelected: string[]) {
    setLocalDocuments(nextDocuments)
    setSelectedIds(nextSelected)
    onChange?.(nextDocuments, nextSelected)
  }

  function handleFiles(event: ChangeEvent<HTMLInputElement>): void {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!files.length) return
    setError('')
    setStatusMessage('')
    const next = [...pendingFiles]
    const errors: string[] = []
    for (const file of files) {
      const extension = file.name.includes('.')
        ? `.${file.name.split('.').pop()!.toLowerCase()}`
        : ''
      if (
        ![
          '.pdf',
          '.docx',
          '.txt',
          '.md',
          '.markdown',
          '.html',
          '.htm',
        ].includes(extension)
      ) {
        errors.push(`${file.name}: unsupported file type.`)
        continue
      }
      if (file.size <= 0) {
        errors.push(`${file.name}: file is empty.`)
        continue
      }
      if (file.size > MAX_UPLOAD_BYTES) {
        errors.push(`${file.name}: file exceeds the 4 MB limit.`)
        continue
      }
      if (
        documents.some((doc) => doc.filename.toLowerCase() === file.name.toLowerCase()) ||
        next.some((item) => item.name.toLowerCase() === file.name.toLowerCase())
      ) {
        errors.push(`${file.name}: already uploaded or selected.`)
        continue
      }
      pendingSequence += 1
      next.push({
        id: `session-pending-${pendingSequence}`,
        file,
        name: file.name,
        sizeLabel: fileSizeLabel(file.size),
        typeLabel: fileTypeLabel(file),
      })
    }
    setPendingFiles(next)
    if (errors.length) setError(errors.join(' '))
  }

  async function handleUpload(): Promise<void> {
    if (uploading || !pendingFiles.length) return
    setUploading(true)
    setError('')
    setStatusMessage('')
    const nextDocuments = [...documents]
    const nextSelected = [...selectedIds]
    const failed: PendingFile[] = []
    const failures: Record<string, string> = {}
    const errors: string[] = []
    let uploaded = 0
    for (const pending of pendingFiles) {
      setUploadingName(pending.name)
      try {
        const content_base64 = await readFileForUpload(pending.file)
        const response = await uploadPlaygroundDocument(
          {
            filename: pending.name,
            content_base64,
            chunk_strategy: 'recursive',
            chunk_size: 360,
            chunk_overlap: 40,
          },
          moduleId,
        )
        const uploadedDocument = response.document
        if (
          uploadedDocument.status === 'failed' ||
          (uploadedDocument.chunk_count ?? 0) < 1
        ) {
          const message =
            uploadedDocument.error || 'Document could not be processed.'
          failed.push(pending)
          failures[pending.id] = message
          errors.push(`${pending.name}: ${message}`)
          continue
        }
        nextDocuments.unshift(uploadedDocument)
        if (!nextSelected.includes(uploadedDocument.id)) {
          nextSelected.push(uploadedDocument.id)
        }
        uploaded += 1
      } catch (caught) {
        const message =
          caught instanceof Error ? caught.message : 'Unable to upload document.'
        failed.push(pending)
        failures[pending.id] = message
        errors.push(`${pending.name}: ${message}`)
      } finally {
        setUploadingName('')
      }
    }
    setPendingFiles(failed)
    setPendingErrors(failures)
    emit(nextDocuments, Array.from(new Set(nextSelected)))
    if (uploaded > 0) {
      setStatusMessage(
        `${uploaded} document${uploaded === 1 ? '' : 's'} uploaded in this session.`,
      )
    }
    if (errors.length) setError(errors.join(' '))
    setUploading(false)
  }

  function toggleDocument(documentId: string): void {
    const nextSelected = selectedIds.includes(documentId)
      ? selectedIds.filter((id) => id !== documentId)
      : [...selectedIds, documentId]
    emit(documents, nextSelected)
  }

  async function removeDocument(document: PlaygroundDocument): Promise<void> {
    setError('')
    try {
      await deletePlaygroundDocument(document.id, moduleId)
      const nextDocuments = documents.filter((item) => item.id !== document.id)
      const nextSelected = selectedIds.filter((id) => id !== document.id)
      emit(nextDocuments, nextSelected)
      setStatusMessage(`Removed ${document.filename} from this session.`)
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'Unable to remove document.',
      )
    }
  }

  async function clearAllDocuments(): Promise<void> {
    if (!documents.length && !pendingFiles.length) return
    setError('')
    try {
      if (documents.length) {
        await clearPlaygroundDocuments(moduleId)
      }
      setPendingFiles([])
      setPendingErrors({})
      emit([], [])
      setStatusMessage('Cleared all documents for this playground session.')
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'Unable to clear documents.',
      )
    }
  }

  return (
    <section
      className="session-docs"
      aria-label={`${title} for ${moduleId}`}
    >
      <header className="session-docs__head">
        <div>
          <h4>{title}</h4>
          <span className="session-docs__count">
            {documents.length} document{documents.length === 1 ? '' : 's'} in this
            session
          </span>
        </div>
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          disabled={uploading || (!documents.length && !pendingFiles.length)}
          onClick={() => void clearAllDocuments()}
        >
          Clear Documents
        </button>
      </header>

      <div className="session-docs__upload-row">
        <label className="studio__field session-docs__file-field" htmlFor={`session-docs-${moduleId}`}>
          <span>Upload documents</span>
          <input
            id={`session-docs-${moduleId}`}
            type="file"
            accept={UPLOAD_ACCEPT}
            multiple
            disabled={uploading}
            onChange={handleFiles}
          />
        </label>
        <button
          type="button"
          className="studio__button session-docs__upload-button"
          disabled={uploading || !pendingFiles.length}
          onClick={() => void handleUpload()}
        >
          {uploading ? 'Uploading…' : 'Upload Files'}
        </button>
      </div>

      {pendingFiles.length ? (
        <ul className="session-docs__pending">
          {pendingFiles.map((file) => {
            const fileError = pendingErrors[file.id] || ''
            const isUploading = uploading && uploadingName === file.name
            return (
              <li
                key={file.id}
                className={classNames(
                  'session-docs__pending-item',
                  fileError && 'session-docs__pending-item--failed',
                )}
              >
                <span className="session-docs__name">{file.name}</span>
                <span className="session-docs__meta">
                  {file.typeLabel}
                  {file.sizeLabel ? ` · ${file.sizeLabel}` : ''}
                </span>
                {isUploading ? (
                  <span className="session-docs__status">Uploading</span>
                ) : fileError ? (
                  <span className="session-docs__status session-docs__status--failed">
                    Failed
                  </span>
                ) : (
                  <span className="session-docs__status">Pending</span>
                )}
                {fileError ? (
                  <small className="session-docs__error">{fileError}</small>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : null}

      {uploading ? (
        <p className="session-docs__status-line" role="status">
          <span className="spinner" aria-hidden="true" />
          Uploading {uploadingName || 'document'}…
        </p>
      ) : null}
      {statusMessage ? (
        <p className="session-docs__status-line" role="status">
          {statusMessage}
        </p>
      ) : null}
      {error ? (
        <p className="session-docs__error-box" role="alert">
          {error}
        </p>
      ) : null}

      {documents.length ? (
        <div
          className="session-docs__list"
          role="group"
          aria-label="Uploaded documents"
        >
          {documents.map((document) => {
            const selected = selectedIds.includes(document.id)
            return (
              <div
                key={document.id}
                className={classNames(
                  'session-docs__item',
                  selected && 'session-docs__item--selected',
                )}
              >
                <label className="session-docs__select">
                  <input
                    type="checkbox"
                    checked={selected}
                    onChange={() => toggleDocument(document.id)}
                  />
                  <span className="session-docs__name">
                    {document.filename || document.title || 'Unnamed document'}
                  </span>
                  <span className="session-docs__meta">
                    {documentTypeLabel(document)}
                    {document.size_bytes
                      ? ` · ${fileSizeLabel(document.size_bytes)}`
                      : ''}
                    {' · '}
                    {document.chunk_count ?? 0} chunk(s)
                  </span>
                </label>
                <span className="session-docs__status">
                  {documentStatusLabel(document)}
                  {selected ? ' · Selected' : ''}
                </span>
                <button
                  type="button"
                  className="studio__button studio__button--ghost studio__button--small"
                  onClick={() => void removeDocument(document)}
                >
                  Remove
                </button>
              </div>
            )
          })}
        </div>
      ) : (
        <p className="session-docs__empty">
          No documents uploaded in this session.
Upload one or more documents,
          or continue without upload to use the built-in sample/demo mode.
        </p>
      )}
      {documents.length ? (
        <p className="pg-muted">
          Only selected documents ({selectedIds.length}) are sent to this module.
        </p>
      ) : null}
    </section>
  )
}
