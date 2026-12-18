import { getStudioDocument } from '../../api/studio'
import type { StudioDocumentDetail } from '../../api/studio'
import { formatNumber, humanizeKey } from '../../lib/studio'
import { useStudioResource } from './useStudioResource'
import {
  EmptyState,
  InlineError,
  LoadingBlock,
  StudioPill,
} from './StudioUi'

export function DocumentDetail({ detail }: { detail: StudioDocumentDetail }) {
  const filename = detail.original.filename || 'Uploaded document'
  const blocks = detail.blocks ?? []
  return (
    <section className="learn-extraction" aria-label="Extracted text preview">
      <header className="learn-doc-head">
        <div>
          <p className="learn-kicker">Extracted text</p>
          <h3>{filename}</h3>
          <p className="studio__muted">
            {humanizeKey(detail.original.source_type || 'document')}
            {detail.structure.page_count
              ? ` · ${formatNumber(detail.structure.page_count)} page(s)`
              : ''}
            {` · ${formatNumber(detail.extracted.total_chars)} characters extracted`}
          </p>
        </div>
        <StudioPill tone="info">Extraction only</StudioPill>
      </header>

      {blocks.length ? (
        <div className="learn-extraction-blocks">
          {blocks.map((block) => (
            <article
              className="learn-extraction-block"
              key={`${block.index}-${block.section}-${block.page ?? 'none'}`}
            >
              <header className="learn-extraction-block__head">
                <strong>{block.section || 'Document'}</strong>
                <span className="studio__muted">
                  {block.page !== null ? `Page ${block.page} · ` : ''}
                  {formatNumber(block.char_count)} characters
                </span>
              </header>
              <pre>
                {block.text}
                {block.text_truncated ? '…' : ''}
              </pre>
            </article>
          ))}
        </div>
      ) : (
        <EmptyState title="No extracted text.">
          The loader produced no text blocks for this document.
        </EmptyState>
      )}

      {detail.blocks_truncated ? (
        <p className="studio__muted">
          Showing the first {formatNumber(blocks.length)} of{' '}
          {formatNumber(detail.block_count)} extracted blocks.
        </p>
      ) : null}
    </section>
  )
}

export default function RagDocumentInspector({
  documentId,
}: {
  documentId: string
}) {
  const resource = useStudioResource(() => getStudioDocument(documentId))
  return (
    <section
      className="learn-panel learn-preview-panel"
      aria-label="Document preview"
    >
      <header className="learn-panel__head">
        <div>
          <h3>Extracted text preview</h3>
          <p>A simple preview of the selected document&apos;s extracted text.</p>
        </div>
      </header>
      {resource.busy && !resource.data ? (
        <LoadingBlock label="Loading extracted text…" />
      ) : null}
      {resource.error ? (
        <InlineError message={resource.error} onRetry={resource.reload} />
      ) : null}
      {resource.data ? <DocumentDetail detail={resource.data} /> : null}
    </section>
  )
}
