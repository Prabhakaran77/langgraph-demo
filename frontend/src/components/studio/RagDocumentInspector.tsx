import { useState } from 'react'

import { getStudioDocument } from '../../api/studio'
import type { StudioDocumentDetail, StudioPdfPageDiagnostic } from '../../api/studio'
import { formatBytes, formatMs, formatNumber, formatTokens } from '../../lib/studio'
import { useStudioResource } from './useStudioResource'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  LoadingBlock,
  StudioCard,
  StudioPill,
  StudioStat,
  TagList,
} from './StudioUi'

function PdfPageRow({ page }: { page: StudioPdfPageDiagnostic }) {
  return (
    <details className="studio__page">
      <summary>
        <span className="studio__page-number">Page {page.page}</span>
        <span className="studio__page-section">{page.section}</span>
        <span className="studio__page-metric">
          {formatNumber(page.cleaned_chars)} chars
        </span>
        {page.removed_line_count ? (
          <span className="studio__tag studio__tag--warn">
            {page.removed_line_count} line(s) removed
          </span>
        ) : null}
      </summary>
      <div className="studio__page-body">
        {page.text ? (
          <pre className="studio__chunk-text">
            {page.text}
            {page.text_truncated ? '…' : ''}
          </pre>
        ) : (
          <p className="studio__muted">No extractable text on this page.</p>
        )}
        <p className="studio__muted">
          Raw {formatNumber(page.raw_chars)} chars · cleaned{' '}
          {formatNumber(page.cleaned_chars)} chars · {page.raw_line_count} raw
          line(s) → {page.kept_line_count} kept
        </p>
        {page.removed_lines.length ? (
          <details className="studio__details">
            <summary>
              Removed during cleaning ({page.removed_line_count})
            </summary>
            <ul className="studio__notes">
              {page.removed_lines.map((line, index) => (
                <li key={`${index}-${line}`}>
                  <code>{line}</code>
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </div>
    </details>
  )
}

function DocumentDetail({ detail }: { detail: StudioDocumentDetail }) {
  const normalization: Record<string, unknown> = {
    original_bytes: detail.normalization.original_bytes,
    structured_chars: detail.normalization.structured_chars,
    removed_pdf_lines: detail.normalization.removed_pdf_lines ?? 'not a PDF',
    page_diagnostics: detail.normalization.page_diagnostics,
    original_sample: detail.normalization.original_sample || 'not stored',
  }
  return (
    <>
      <div className="studio__doc-head">
        <div>
          <h3>{detail.original.filename || 'Document'}</h3>
          <p className="studio__muted">
            {detail.original.source_type} · v{detail.original.version || '1'} ·{' '}
            {formatBytes(detail.original.size_bytes)} · tenant{' '}
            {detail.original.tenant_id}
          </p>
        </div>
        <div className="studio__tags">
          <StudioPill tone="info">{detail.original.source_type || 'document'}</StudioPill>
          <StudioPill tone={detail.original.path_available ? 'ok' : 'warn'}>
            {detail.original.path_available ? 'source readable' : 'source unavailable'}
          </StudioPill>
          {detail.embedding ? (
            <StudioPill tone={detail.embedding.status === 'not_run' ? 'muted' : 'info'}>
              embedding {detail.embedding.status}
            </StudioPill>
          ) : null}
          {detail.indexing ? (
            <StudioPill tone="info">index {detail.indexing.backend}</StudioPill>
          ) : null}
          <TagList values={detail.original.acl_tags} emptyLabel="no ACL tags" />
        </div>
      </div>

      <div className="studio__stats studio__stats--compact">
        <StudioStat label="Structured blocks" value={formatNumber(detail.extracted.block_count)} />
        <StudioStat label="Pages" value={formatNumber(detail.structure.page_count)} />
        <StudioStat label="Sections" value={formatNumber(detail.structure.section_count)} />
        <StudioStat label="Extracted characters" value={formatNumber(detail.extracted.total_chars)} />
        <StudioStat
          label="Token estimate"
          value={formatTokens(detail.extracted.token_estimate)}
          hint="about 4 characters per token"
        />
      </div>

      {detail.lifecycle?.length ? (
        <StudioCard
          title="Ingestion lifecycle"
          subtitle="Measured stages from the real upload pipeline; nothing is marked successful unless it ran."
        >
          <div className="studio__lifecycle">
            {detail.lifecycle.map((stage, index) => (
              <div className="studio__list-item" key={`${stage.stage}-${index}`}>
                <div className="studio__row-between">
                  <strong>{stage.stage}</strong>
                  <StudioPill
                    tone={
                      stage.status === 'completed'
                        ? 'ok'
                        : stage.status === 'failed'
                          ? 'danger'
                          : stage.status === 'running'
                            ? 'info'
                            : 'muted'
                    }
                  >
                    {stage.status}
                  </StudioPill>
                </div>
                <span className="studio__muted">
                  {stage.duration_ms !== null
                    ? formatMs(stage.duration_ms)
                    : 'not measured'}
                  {stage.started_at ? ` · started ${stage.started_at}` : ''}
                </span>
                {stage.detail ? (
                  <p className="studio__muted">{stage.detail}</p>
                ) : null}
                {stage.reason ? (
                  <p className="studio__muted">{stage.reason}</p>
                ) : null}
                {stage.error ? <InlineError message={stage.error} /> : null}
                {stage.warnings.length ? (
                  <ul className="studio__notes">
                    {stage.warnings.map((warning, position) => (
                      <li key={`${warning}-${position}`}>{warning}</li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ))}
          </div>
          {detail.embedding ? (
            <p className="studio__muted">
              Embedding: {detail.embedding.status} · {detail.embedding.reason}
            </p>
          ) : null}
          {detail.indexing ? (
            <p className="studio__muted">
              Indexing: {detail.indexing.status} ({detail.indexing.backend}) ·{' '}
              {detail.indexing.reason}
            </p>
          ) : null}
        </StudioCard>
      ) : null}

      <div className="studio__grid studio__grid--two">
        <StudioCard
          title="Original → extracted → normalized"
          subtitle="What the pipeline kept, and what normalization changed."
        >
          <KeyValueList data={normalization} />
          <p className="studio__muted">{detail.normalization.note}</p>
        </StudioCard>
        <StudioCard
          title="Structured sections"
          subtitle="Heading paths produced by the loader."
        >
          <TagList
            values={detail.structure.sections.slice(0, 24)}
            emptyLabel="No sections reported."
          />
          {detail.structure.sections.length > 24 ? (
            <p className="studio__muted">
              Showing 24 of {detail.structure.section_count} sections.
            </p>
          ) : null}
          <p className="studio__muted">
            Pages represented in blocks: {detail.structure.pages.join(', ') || 'none'}
          </p>
        </StudioCard>
      </div>

      {detail.pdf_error ? <InlineError message={detail.pdf_error} /> : null}
      {detail.pdf_pages.length ? (
        <StudioCard
          title={`PDF page diagnostics (${detail.pdf_pages.length})`}
          subtitle="Per-page extracted text plus the running headers, footers, and page numbers removed by the loader."
        >
          <div className="studio__page-list">
            {detail.pdf_pages.map((page) => (
              <PdfPageRow page={page} key={page.page} />
            ))}
          </div>
          {detail.pdf_pages_truncated ? (
            <p className="studio__muted">
              Showing the first {detail.pdf_pages.length} pages.
            </p>
          ) : null}
        </StudioCard>
      ) : null}

      <StudioCard
        title={`Extracted text blocks (${detail.block_count})`}
        subtitle="Page, section, size, and full text as produced by the real loader."
      >
        {detail.blocks.length ? (
          <div className="studio__block-list">
            {detail.blocks.map((block) => (
              <details className="studio__block" key={`${block.index}-${block.section}`}>
                <summary>
                  <span className="studio__block-index">#{block.index}</span>
                  {block.page !== null ? (
                    <span className="studio__tag">page {block.page}</span>
                  ) : null}
                  <span className="studio__block-section">
                    {block.section || 'Document'}
                  </span>
                  <span className="studio__muted">
                    {formatNumber(block.char_count)} chars ·{' '}
                    {formatTokens(block.token_estimate)} tok
                  </span>
                </summary>
                <pre className="studio__chunk-text">
                  {block.text}
                  {block.text_truncated ? '…' : ''}
                </pre>
              </details>
            ))}
          </div>
        ) : (
          <EmptyState title="No text blocks.">
            The loader produced no structured text for this document.
          </EmptyState>
        )}
        {detail.blocks_truncated ? (
          <p className="studio__muted">
            Showing the first {detail.blocks.length} of {detail.block_count}{' '}
            blocks. Counts cover the whole document.
          </p>
        ) : null}
      </StudioCard>

      {detail.chunks?.length ? (
        <StudioCard
          title={`Generated chunks (${detail.chunk_count ?? detail.chunks.length})`}
          subtitle="Stored chunks for this upload, with the text that will actually be retrieved."
        >
          <div className="studio__block-list">
            {detail.chunks.map((chunk) => (
              <details className="studio__block" key={chunk.chunk_id}>
                <summary>
                  <span className="studio__block-index">#{chunk.ordinal + 1}</span>
                  {chunk.page !== null ? (
                    <span className="studio__tag">page {chunk.page}</span>
                  ) : null}
                  <span className="studio__block-section">
                    {chunk.section || 'Document'}
                  </span>
                  <span className="studio__muted">
                    {formatNumber(chunk.char_count)} chars ·{' '}
                    {formatTokens(chunk.token_estimate)} tok
                  </span>
                </summary>
                <code>{chunk.chunk_id}</code>
                <pre className="studio__chunk-text">
                  {chunk.content}
                  {chunk.content_truncated ? '…' : ''}
                </pre>
                {Object.keys(chunk.metadata).length ? (
                  <KeyValueList data={chunk.metadata} />
                ) : null}
              </details>
            ))}
          </div>
          {detail.chunks_truncated ? (
            <p className="studio__muted">
              Showing the first {detail.chunks.length} of {detail.chunk_count ?? 0}{' '}
              chunks.
            </p>
          ) : null}
        </StudioCard>
      ) : null}
    </>
  )
}

export default function RagDocumentInspector({
  documentId,
}: {
  documentId: string
}) {
  const [textLimit, setTextLimit] = useState(1200)
  const resource = useStudioResource(() => getStudioDocument(documentId, textLimit))

  function toggleFullText(): void {
    setTextLimit((current) => (current >= 20000 ? 1200 : 20000))
    resource.reload()
  }

  return (
    <StudioCard
      title="Document inspector"
      subtitle="Parsing, normalization, structured blocks, ingestion lifecycle, generated chunks, and PDF page diagnostics for the selected document."
      wide
      actions={
        <>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={toggleFullText}
            disabled={resource.busy}
          >
            {textLimit >= 20000 ? 'Collapse text' : 'Load full text'}
          </button>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={resource.reload}
            disabled={resource.busy}
          >
            Refresh
          </button>
        </>
      }
    >
      {resource.busy && !resource.data ? (
        <LoadingBlock label="Loading and parsing the document…" />
      ) : null}
      {resource.error ? (
        <InlineError message={resource.error} onRetry={resource.reload} />
      ) : null}
      {resource.data ? <DocumentDetail detail={resource.data} /> : null}
    </StudioCard>
  )
}
