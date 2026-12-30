import type { SelectedUploadFile } from '../../lib/rerankDocuments'

export default function SelectedFilesList({
  files,
  uploadingName = '',
  errors = {},
}: {
  files: SelectedUploadFile[]
  uploadingName?: string
  errors?: Record<string, string>
}) {
  return (
    <section
      className="rerank-engineering__pending"
      aria-label="Selected files"
    >
      <div className="rerank-engineering__pending-head">
        <h4>Selected files</h4>
        <span className="rerank-engineering__count">{files.length} selected</span>
      </div>
      {files.length ? (
        <ul className="rerank-engineering__pending-list">
          {files.map((file) => {
            const uploading = uploadingName === file.name
            const error = errors[file.id] || ''
            return (
              <li
                key={file.id}
                className={
                  error
                    ? 'rerank-engineering__pending-item rerank-engineering__pending-item--failed'
                    : 'rerank-engineering__pending-item'
                }
              >
                <span className="rerank-engineering__file-info">
                  <span className="rerank-engineering__filename">{file.name}</span>
                  <span className="rerank-engineering__file-meta">
                    {file.typeLabel}
                    {file.sizeLabel ? ` · ${file.sizeLabel}` : ''}
                  </span>
                </span>
                {uploading ? (
                  <span className="rerank-engineering__status rerank-engineering__status--uploading">
                    Uploading
                  </span>
                ) : error ? (
                  <span className="rerank-engineering__status rerank-engineering__status--failed">
                    Failed
                  </span>
                ) : (
                  <span className="rerank-engineering__status rerank-engineering__status--pending">
                    Pending
                  </span>
                )}
                {error ? (
                  <small className="rerank-engineering__failed">{error}</small>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : (
        <p className="rerank-engineering__no-documents">No files selected.</p>
      )}
    </section>
  )
}
