import { useMemo, useState } from 'react'

import { getStudioDocument } from '../../api/studio'
import type {
  StudioDocumentDetail,
  StudioIngestionStage,
  StudioPdfPageDiagnostic,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import {
  formatBytes,
  formatNumber,
  formatTokens,
  humanizeKey,
} from '../../lib/studio'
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

function stageLabel(stage: string): string {
  const labels: Record<string, string> = {
    received: 'Received file',
    parsed: 'Parsed & normalized',
    chunked: 'Split into chunks',
    stored: 'Saved for this session',
    embedded: 'Generated embeddings',
    indexed: 'Added to an index',
  }
  return labels[stage] ?? humanizeKey(stage)
}

function stageStatus(stage: StudioIngestionStage): {
  label: string
  tone: 'ok' | 'warn' | 'danger' | 'info' | 'muted'
} {
  if (stage.status === 'completed') return { label: 'Done', tone: 'ok' }
  if (stage.status === 'failed') return { label: 'Failed', tone: 'danger' }
  if (stage.status === 'running') return { label: 'Running', tone: 'info' }
  if (stage.status === 'skipped') return { label: 'Not run', tone: 'muted' }
  return { label: humanizeKey(stage.status), tone: 'muted' }
}

function stageDescription(
  stage: StudioIngestionStage,
  detail: StudioDocumentDetail,
): string {
  if (stage.status === 'failed') {
    return stage.error || 'This step failed.'
  }
  if (stage.status === 'skipped') {
    return stage.reason || 'This step was not run.'
  }
  switch (stage.stage) {
    case 'received':
      return 'The file type, size, and encoding were checked.'
    case 'parsed':
      return `${formatNumber(detail.extracted.block_count)} structured block(s) were read and the text was normalized.`
    case 'chunked':
      return `${formatNumber(detail.chunk_count ?? 0)} chunk(s) were created with the default recursive splitter.`
    case 'stored':
      return 'Saved for this session and ready for keyword search.'
    default:
      return stage.reason || 'This real ingestion step ran.'
  }
}

function numberMeta(metadata: Record<string, unknown>, key: string): number | null {
  const value = metadata[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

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

function StoredChunks({
  detail,
  filename,
}: {
  detail: StudioDocumentDetail
  filename: string
}) {
  const chunks = useMemo(() => detail.chunks ?? [], [detail.chunks])
  const [selectedKey, setSelectedKey] = useState('')
  const selectedChunk = useMemo(() => {
    if (!chunks.length) return null
    return chunks.find((chunk) => chunk.chunk_id === selectedKey) ?? chunks[0]
  }, [chunks, selectedKey])
  if (!chunks.length) return null

  const overlap = selectedChunk
    ? numberMeta(selectedChunk.metadata, 'overlap_with_previous') ?? 0
    : 0
  const charStart = selectedChunk
    ? numberMeta(selectedChunk.metadata, 'char_start')
    : null

  return (
    <div className="learn-stack">
      <div className="learn-result-head">
        <div>
          <p className="learn-kicker">Saved during upload</p>
          <h4>
            {formatNumber(detail.chunk_count ?? chunks.length)} stored chunk(s)
          </h4>
        </div>
        <p className="studio__muted">
          Click any chunk box to read its actual text, source position, size,
          and overlap.
        </p>
      </div>
      <div className="learn-chunk-layout">
        <div className="learn-chunk-grid" role="list">
          {chunks.map((chunk) => {
            const active = selectedChunk?.chunk_id === chunk.chunk_id
            const chunkOverlap =
              numberMeta(chunk.metadata, 'overlap_with_previous') ?? 0
            return (
              <button
                type="button"
                role="listitem"
                key={chunk.chunk_id}
                className={classNames(
                  'learn-chunk-box',
                  active && 'learn-chunk-box--active',
                )}
                aria-pressed={active}
                onClick={() => setSelectedKey(chunk.chunk_id)}
              >
                <span className="learn-chunk-box__number">
                  Chunk {chunk.ordinal}
                </span>
                <span className="learn-chunk-box__meta">
                  {formatNumber(chunk.char_count)} chars
                  {chunk.page !== null ? ` · p.${chunk.page}` : ''}
                </span>
                <span className="learn-chunk-box__preview">
                  {truncate(chunk.content, 90)}
                  {chunk.content_truncated ? '…' : ''}
                </span>
                {chunkOverlap > 0 ? (
                  <span className="learn-chunk-box__overlap">
                    ↺ {chunkOverlap} overlap
                  </span>
                ) : null}
              </button>
            )
          })}
        </div>
        {selectedChunk ? (
          <article className="learn-chunk-detail" aria-live="polite">
            <header className="learn-chunk-detail__head">
              <div>
                <p className="learn-kicker">
                  Chunk {selectedChunk.ordinal} · Stored on upload
                </p>
                <h4>{selectedChunk.section || 'Whole document'}</h4>
              </div>
              <div className="studio__tags">
                {selectedChunk.page !== null ? (
                  <StudioPill tone="info">Page {selectedChunk.page}</StudioPill>
                ) : null}
                <StudioPill tone="muted">
                  {formatNumber(selectedChunk.char_count)} characters
                </StudioPill>
              </div>
            </header>
            <p className="learn-chunk-detail__note">
              Created during upload by the default recursive splitter (tries
              paragraph, line, sentence, then word boundaries)
              {overlap > 0
                ? `, repeating the last ${overlap} characters of the previous chunk as overlap`
                : ''}
              {charStart !== null
                ? `. It starts at character ${formatNumber(charStart)}.`
                : '.'}
            </p>
            <div className="learn-chunk-detail__text">
              <pre>
                {selectedChunk.content}
                {selectedChunk.content_truncated ? '…' : ''}
              </pre>
            </div>
            {selectedChunk.content_truncated ? (
              <p className="studio__muted">
                The Studio returns up to 2,000 characters per stored chunk; this
                chunk is {formatNumber(selectedChunk.char_count)} characters
                long.
              </p>
            ) : null}
            {overlap > 0 ? (
              <div className="learn-overlap">
                <strong>Overlap with the previous chunk</strong>
                <p>
                  The first {overlap} characters are repeated from the end of the
                  previous chunk:
                </p>
                <pre>{selectedChunk.content.slice(0, overlap)}</pre>
              </div>
            ) : null}
            <dl className="learn-facts">
              <div>
                <dt>Source</dt>
                <dd>{filename || 'Uploaded document'}</dd>
              </div>
              <div>
                <dt>Section</dt>
                <dd>{selectedChunk.section || 'Whole document'}</dd>
              </div>
              <div>
                <dt>Size</dt>
                <dd>
                  {formatNumber(selectedChunk.char_count)} chars ·{' '}
                  {formatNumber(selectedChunk.token_estimate)} estimated tokens
                </dd>
              </div>
              <div>
                <dt>Overlap</dt>
                <dd>{overlap > 0 ? `${overlap} characters` : 'None'}</dd>
              </div>
            </dl>
            {Object.keys(selectedChunk.metadata).length ? (
              <details className="studio__details">
                <summary>Technical metadata for this chunk</summary>
                <KeyValueList data={selectedChunk.metadata} />
              </details>
            ) : null}
          </article>
        ) : null}
      </div>
      {detail.chunks_truncated ? (
        <p className="studio__muted">
          Showing the first {chunks.length} of{' '}
          {formatNumber(detail.chunk_count ?? 0)} stored chunks.
        </p>
      ) : null}
    </div>
  )
}

export function DocumentDetail({ detail }: { detail: StudioDocumentDetail }) {
  const filename = detail.original.filename || 'Uploaded document'
  const normalization: Record<string, unknown> = {
    applied: detail.normalization.applied,
    original_bytes: detail.normalization.original_bytes,
    structured_chars: detail.normalization.structured_chars,
    removed_pdf_lines: detail.normalization.removed_pdf_lines ?? 'not a PDF',
    page_diagnostics: detail.normalization.page_diagnostics,
    original_sample: detail.normalization.original_sample || 'not stored',
  }
  const embeddingStatus = detail.embedding?.status ?? ''
  const keywordOnly =
    embeddingStatus === 'not_run' || detail.indexing?.vector_store === 'none'
  const technical: Record<string, unknown> = {
    document_id:
      detail.document.document_id ?? detail.document.id ?? '',
    filename: detail.original.filename,
    source_type: detail.original.source_type,
    version: detail.original.version,
    checksum: detail.original.checksum,
    size_bytes: detail.original.size_bytes,
    tenant_id: detail.original.tenant_id,
    acl_tags: detail.original.acl_tags,
    path_available: detail.original.path_available,
    text_limit: detail.text_limit ?? null,
    process_local: detail.process_local,
    embedding: detail.embedding,
    indexing: detail.indexing,
    durations: detail.durations,
    lifecycle: detail.lifecycle ?? [],
    note: detail.note,
  }

  return (
    <>
      <div className="learn-doc-head">
        <div>
          <p className="learn-kicker">Uploaded document</p>
          <h3>{filename}</h3>
          <p className="studio__muted">
            {humanizeKey(detail.original.source_type || 'document')} ·{' '}
            {formatBytes(detail.original.size_bytes)}
          </p>
        </div>
        <div className="studio__tags">
          <StudioPill tone="info">
            {detail.original.source_type || 'document'}
          </StudioPill>
          {keywordOnly ? (
            <StudioPill tone="warn">Keyword search only</StudioPill>
          ) : null}
          {detail.embedding ? (
            <StudioPill
              tone={embeddingStatus === 'not_run' ? 'muted' : 'ok'}
            >
              {embeddingStatus === 'not_run'
                ? 'Not embedded'
                : `Embedding ${humanizeKey(embeddingStatus).toLowerCase()}`}
            </StudioPill>
          ) : null}
        </div>
      </div>

      <div className="studio__stats studio__stats--compact">
        <StudioStat
          label="Structured blocks"
          value={formatNumber(detail.extracted.block_count)}
        />
        <StudioStat
          label="Pages"
          value={formatNumber(detail.structure.page_count)}
        />
        <StudioStat
          label="Sections"
          value={formatNumber(detail.structure.section_count)}
        />
        <StudioStat
          label="Extracted characters"
          value={formatNumber(detail.extracted.total_chars)}
        />
        <StudioStat
          label="Token estimate"
          value={formatTokens(detail.extracted.token_estimate)}
          hint="about 4 characters per token"
        />
      </div>

      {detail.lifecycle?.length ? (
        <div className="learn-stack">
          <div>
            <p className="learn-kicker">What happened during upload</p>
            <h4>Ingestion steps</h4>
          </div>
          <ol className="learn-lifecycle">
            {detail.lifecycle.map((stage, index) => {
              const status = stageStatus(stage)
              return (
                <li
                  className={classNames(
                    'learn-lifecycle__step',
                    `learn-lifecycle__step--${status.tone}`,
                  )}
                  key={`${stage.stage}-${index}`}
                >
                  <span className="learn-lifecycle__dot" aria-hidden="true" />
                  <div className="learn-lifecycle__body">
                    <div className="learn-lifecycle__head">
                      <strong>{stageLabel(stage.stage)}</strong>
                      <StudioPill tone={status.tone}>{status.label}</StudioPill>
                    </div>
                    <p className="studio__muted">
                      {stageDescription(stage, detail)}
                    </p>
                    {stage.warnings.length ? (
                      <ul className="studio__notes">
                        {stage.warnings.map((warning, position) => (
                          <li key={`${warning}-${position}`}>{warning}</li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                </li>
              )
            })}
          </ol>
        </div>
      ) : null}

      <div className={classNames('learn-note', 'learn-note--warn')}>
        <strong>
          {keywordOnly
            ? 'Searchable by keywords, not embedded'
            : 'Embedding status'}
        </strong>
        <p>
          {detail.embedding?.reason ||
            'No embedding was generated during upload. Uploaded chunks are searched with BM25 keyword matching only and were not written to FAISS or pgvector.'}
        </p>
      </div>

      <StoredChunks detail={detail} filename={filename} />

      <details className="studio__details">
        <summary>How parsing normalized this document</summary>
        <p className="studio__muted">{detail.normalization.note}</p>
        <KeyValueList data={normalization} />
      </details>

      <details className="studio__details">
        <summary>Document structure and sections</summary>
        <div className="learn-stack">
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
            Pages represented in blocks:{' '}
            {detail.structure.pages.join(', ') || 'none'}
          </p>
        </div>
      </details>

      {detail.pdf_error ? <InlineError message={detail.pdf_error} /> : null}
      {detail.pdf_pages.length ? (
        <details className="studio__details learn-pdf-details">
          <summary>
            PDF page diagnostics ({detail.pdf_pages.length} page
            {detail.pdf_pages.length === 1 ? '' : 's'})
          </summary>
          <p className="studio__muted">
            Per-page extracted text plus running headers, footers, and page
            numbers removed by the loader.
          </p>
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
        </details>
      ) : null}

      <div className="learn-stack">
        <div className="learn-result-head">
          <div>
            <p className="learn-kicker">Read by the parser</p>
            <h4>
              Extracted text blocks ({formatNumber(detail.block_count)})
            </h4>
          </div>
          <p className="studio__muted">
            Click a block to read the normalized text kept by the loader.
          </p>
        </div>
        {detail.blocks.length ? (
          <div className="studio__block-list">
            {detail.blocks.map((block) => (
              <details
                className="studio__block"
                key={`${block.index}-${block.section}`}
              >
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
            Showing the first {detail.blocks.length} of{' '}
            {formatNumber(detail.block_count)} blocks. Counts cover the whole
            document.
          </p>
        ) : null}
      </div>

      <details className="studio__details">
        <summary>Technical document details</summary>
        <KeyValueList data={technical} />
      </details>
    </>
  )
}

export default function RagDocumentInspector({
  documentId,
}: {
  documentId: string
}) {
  const [textLimit, setTextLimit] = useState(1200)
  const resource = useStudioResource(() =>
    getStudioDocument(documentId, textLimit),
  )

  function toggleFullText(): void {
    setTextLimit((current) => (current >= 20000 ? 1200 : 20000))
    resource.reload()
  }

  return (
    <StudioCard
      title="Document inspector"
      subtitle="Look inside the uploaded document: ingestion steps, stored chunks, extracted blocks, and parsing diagnostics."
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
