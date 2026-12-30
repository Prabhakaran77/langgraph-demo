import type { PlaygroundDocument } from '../../api/playground'
import {
  documentDisplayFilename,
  documentSizeLabel,
  documentStatusLabel,
  documentTypeLabel,
} from '../../lib/rerankDocuments'

export interface UploadedDocumentsListProps {
  documents: PlaygroundDocument[]
  selectedIds: string[]
  uploadingName?: string
  busy?: boolean
  canClear?: boolean
  onToggle: (documentId: string) => void
  onRemove?: (documentId: string) => void
  onClear: () => void
  onReset: () => void
}

export default function UploadedDocumentsList({
  documents,
  selectedIds,
  uploadingName = '',
  busy = false,
  canClear,
  onToggle,
  onRemove,
  onClear,
  onReset,
}: UploadedDocumentsListProps) {
  const clearEnabled = canClear ?? documents.length > 0
  return (
    <section
      className="rerank-engineering__documents-panel"
      aria-label="Uploaded documents"
    >
      <div className="rerank-engineering__documents-head">
        <div className="rerank-engineering__documents-title">
          <h4>Uploaded documents</h4>
          <span className="rerank-engineering__count">
            {documents.length} uploaded
          </span>
        </div>
        <div className="rerank-engineering__documents-actions">
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            disabled={busy || !clearEnabled}
            onClick={onClear}
          >
            Clear Documents
          </button>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            disabled={busy}
            onClick={onReset}
          >
            Reset Demo
          </button>
        </div>
      </div>

      {documents.length || uploadingName ? (
        <div
          className="rerank-engineering__documents"
          role="group"
          aria-label="Uploaded documents selection"
        >
          {uploadingName ? (
            <div className="rerank-engineering__document rerank-engineering__document--uploading">
              <span className="rerank-engineering__filename">{uploadingName}</span>
              <span className="rerank-engineering__status rerank-engineering__status--uploading">
                Uploading
              </span>
            </div>
          ) : null}
          {documents.map((document) => {
            const selected = selectedIds.includes(document.id)
            const status = documentStatusLabel(document)
            const failed = status === 'Failed'
            const typeLabel = documentTypeLabel(document)
            const sizeLabel = documentSizeLabel(document)
            return (
              <label
                key={document.id}
                className={
                  selected
                    ? 'rerank-engineering__document rerank-engineering__document--selected'
                    : 'rerank-engineering__document'
                }
              >
                <input
                  type="checkbox"
                  checked={selected}
                  disabled={failed || busy}
                  aria-label={`Select ${documentDisplayFilename(document)}`}
                  onChange={() => onToggle(document.id)}
                />
                <span className="rerank-engineering__file-info">
                  <span className="rerank-engineering__filename">
                    {documentDisplayFilename(document)}
                  </span>
                  <span className="rerank-engineering__file-meta">
                    {typeLabel}
                    {sizeLabel ? ` · ${sizeLabel}` : ''}
                  </span>
                </span>
                <span
                  className={`rerank-engineering__status rerank-engineering__status--${status.toLowerCase()}`}
                >
                  {status}
                </span>
                {!failed ? (
                  <span
                    className={
                      selected
                        ? 'rerank-engineering__selection-state rerank-engineering__selection-state--selected'
                        : 'rerank-engineering__selection-state'
                    }
                  >
                    {selected ? 'Selected' : 'Not selected'}
                  </span>
                ) : null}
                {onRemove ? (
                  <button
                    type="button"
                    className="studio__button studio__button--ghost studio__button--small"
                    disabled={busy}
                    onClick={() => onRemove(document.id)}
                  >
                    Remove
                  </button>
                ) : null}
                {failed ? (
                  <small className="rerank-engineering__failed">
                    {document.error || 'Processing failed.'}
                  </small>
                ) : null}
              </label>
            )
          })}
        </div>
      ) : (
        <p className="rerank-engineering__no-documents">
          No documents uploaded in this session. Sample documents will be used.
        </p>
      )}
    </section>
  )
}
