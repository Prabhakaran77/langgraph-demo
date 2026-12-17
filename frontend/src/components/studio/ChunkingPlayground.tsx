import { useMemo, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'

import { runStudioChunking } from '../../api/studio'
import type {
  StudioChunkPreview,
  StudioChunkingRun,
  StudioChunkingStrategy,
  StudioChunkingStrategyResult,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import {
  chunkBoundaryGeometry,
  formatMs,
  formatNumber,
  formatTokens,
  resolveChunkParameter,
  sharedChunkDefault,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  StudioStat,
  UnavailableNotice,
} from './StudioUi'
import SaveExperimentForm from './SaveExperimentForm'

interface DocumentOption {
  id: string
  label: string
}

interface ChunkingPlaygroundProps {
  strategies: StudioChunkingStrategy[]
  documentOptions: DocumentOption[]
  failClosed: string[]
  documentId: string
  onDocumentIdChange: (value: string) => void
  documentTitle?: string
}

function numberMeta(metadata: Record<string, unknown>, key: string): number | null {
  const value = metadata[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function pagesMeta(metadata: Record<string, unknown>): number[] {
  const value = metadata.pages
  return Array.isArray(value)
    ? value.filter((item): item is number => typeof item === 'number')
    : []
}

function Step({
  number,
  title,
  hint,
  children,
}: {
  number: number
  title: string
  hint: string
  children: ReactNode
}) {
  return (
    <section className="studio__step">
      <header className="studio__step-head">
        <span className="studio__step-number" aria-hidden="true">
          {number}
        </span>
        <div>
          <h3>{title}</h3>
          <p>{hint}</p>
        </div>
      </header>
      <div className="studio__step-body">{children}</div>
    </section>
  )
}

function ChunkBoundaryMap({ result }: { result: StudioChunkingStrategyResult }) {
  const located = result.chunks.filter(
    (chunk) =>
      numberMeta(chunk.metadata, 'char_start') !== null &&
      numberMeta(chunk.metadata, 'char_end') !== null,
  )
  if (!located.length) {
    return (
      <p className="studio__muted">
        Boundary tracking is available for strategies that report character
        offsets (fixed-size runs). This strategy does not expose offsets.
      </p>
    )
  }
  const scope = located[0].metadata.offset_scope
  if (scope === 'block') {
    return (
      <p className="studio__muted">
        Page-aware mode reports block-relative offsets, so a single document-wide
        boundary map would be misleading. Switch the boundary policy to
        continuous to visualize overlap across the document.
      </p>
    )
  }
  const maxEnd = Math.max(
    ...located.map((chunk) => numberMeta(chunk.metadata, 'char_end') ?? 0),
    1,
  )
  return (
    <div className="studio__chunk-map">
      <div className="studio__chunk-map-caption">
        <strong>Chunk boundaries</strong>
        <span>
          Bar position is the chunk&apos;s character range in the document.
          The darker leading segment marks the overlap with the previous chunk.
        </span>
      </div>
      {located.slice(0, 12).map((chunk) => {
        const start = numberMeta(chunk.metadata, 'char_start') ?? 0
        const end = numberMeta(chunk.metadata, 'char_end') ?? start
        const overlap = numberMeta(chunk.metadata, 'overlap_with_previous') ?? 0
        const geometry = chunkBoundaryGeometry(start, end, overlap, maxEnd)
        const span = Math.max(1, end - start)
        return (
          <div className="studio__chunk-map-row" key={chunk.chunk_id}>
            <span className="studio__chunk-map-label">#{chunk.ordinal}</span>
            <div className="studio__chunk-map-track">
              <div
                className="studio__chunk-map-bar"
                style={{
                  left: `${geometry.left}%`,
                  width: `${geometry.width}%`,
                }}
                title={`characters ${start}–${end}`}
              >
                {overlap ? (
                  <span
                    className="studio__chunk-map-overlap"
                    style={{ width: `${geometry.overlapWidth}%` }}
                    title={`${overlap} characters overlap with the previous chunk`}
                  />
                ) : null}
              </div>
            </div>
            <span className="studio__chunk-map-value">{formatNumber(span)}</span>
          </div>
        )
      })}
      {located.length > 12 ? (
        <p className="studio__muted">
          Showing first 12 of {located.length} located chunks.
        </p>
      ) : null}
    </div>
  )
}

function ChunkRow({
  chunk,
  expanded,
  onToggle,
}: {
  chunk: StudioChunkPreview
  expanded: boolean
  onToggle: () => void
}) {
  const overlap = numberMeta(chunk.metadata, 'overlap_with_previous') ?? 0
  const pages = pagesMeta(chunk.metadata)
  const charStart = numberMeta(chunk.metadata, 'char_start')
  const charEnd = numberMeta(chunk.metadata, 'char_end')
  return (
    <div className={classNames('studio__chunk', expanded && 'studio__chunk--open')}>
      <button
        type="button"
        className="studio__chunk-head"
        onClick={onToggle}
        aria-expanded={expanded}
      >
        <span className="studio__chunk-ordinal">#{chunk.ordinal}</span>
        <span className="studio__chunk-facts">
          <span>{formatNumber(chunk.char_count)} chars</span>
          <span>{formatTokens(chunk.token_estimate)} tok</span>
          <span>{chunk.page !== null ? `page ${chunk.page}` : 'no page'}</span>
          {overlap ? (
            <span className="studio__chunk-overlap">↺ {formatNumber(overlap)}</span>
          ) : null}
        </span>
        <span className="studio__chunk-preview">
          {truncate(chunk.preview, 140)}
          {chunk.preview_truncated ? '…' : ''}
        </span>
        <span className="studio__chunk-toggle" aria-hidden="true">
          {expanded ? '−' : '+'}
        </span>
      </button>
      {expanded ? (
        <div className="studio__chunk-body">
          <pre className="studio__chunk-text">
            {chunk.content ?? chunk.preview}
            {chunk.content_truncated ? '…' : ''}
          </pre>
          {chunk.content_truncated ? (
            <p className="studio__muted">
              Text clipped at 2,000 characters by the API; this chunk is{' '}
              {formatNumber(chunk.char_count)} characters long.
            </p>
          ) : null}
          {overlap ? (
            <div className="studio__overlap">
              <strong>Overlap with the previous chunk ({overlap} chars)</strong>
              <pre className="studio__chunk-text studio__chunk-text--overlap">
                {(chunk.content ?? chunk.preview).slice(0, overlap)}
              </pre>
              <p className="studio__muted">
                These leading characters are shared with the end of the previous
                chunk.
              </p>
            </div>
          ) : null}
          <div className="studio__chunk-meta">
            <span className="studio__tag">{chunk.section || 'no section'}</span>
            {pages.length ? (
              <span className="studio__tag">pages {pages.join(', ')}</span>
            ) : null}
            {charStart !== null && charEnd !== null ? (
              <span className="studio__tag">
                chars {formatNumber(charStart)}–{formatNumber(charEnd)}
              </span>
            ) : null}
            {chunk.parent_context_available ? (
              <span className="studio__tag">parent context kept server-side</span>
            ) : null}
          </div>
          {Object.keys(chunk.metadata).length ? (
            <details className="studio__details">
              <summary>Chunk metadata</summary>
              <KeyValueList data={chunk.metadata} />
            </details>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

function StrategyResult({
  result,
  expanded,
  onToggle,
  query,
  page,
}: {
  result: StudioChunkingStrategyResult
  expanded: string
  onToggle: (key: string) => void
  query: string
  page: string
}) {
  const normalizedQuery = query.trim().toLowerCase()
  const pageNumber = page.trim() ? Number(page) : null
  const filtered = result.chunks.filter((chunk) => {
    if (pageNumber !== null && Number.isFinite(pageNumber) && chunk.page !== pageNumber) {
      return false
    }
    if (!normalizedQuery) return true
    const haystack = `${chunk.chunk_id} ${chunk.preview} ${chunk.content ?? ''}`.toLowerCase()
    return haystack.includes(normalizedQuery)
  })
  return (
    <section className="studio__chunk-result">
      <header className="studio__chunk-result-head">
        <h3>{result.strategy}</h3>
        {result.available ? (
          <StudioPill tone="ok">executed</StudioPill>
        ) : (
          <StudioPill tone="danger">fail-closed</StudioPill>
        )}
      </header>
      {!result.available ? (
        <UnavailableNotice title="Strategy unavailable" reason={result.reason} />
      ) : (
        <>
          <div className="studio__stats studio__stats--compact">
            <StudioStat label="Total chunks" value={formatNumber(result.chunk_count)} />
            <StudioStat
              label="Average size"
              value={`${formatNumber(result.avg_chars ?? 0, 1)} chars`}
            />
            <StudioStat
              label="Min / max"
              value={`${formatNumber(result.min_chars ?? 0)} / ${formatNumber(result.max_chars ?? 0)}`}
            />
            <StudioStat label="Total characters" value={formatNumber(result.total_chars)} />
            <StudioStat
              label="Total tokens (est.)"
              value={formatTokens(result.total_tokens)}
            />
            <StudioStat label="Processing time" value={formatMs(result.latency_ms)} />
            {result.overlap?.measured ? (
              <StudioStat
                label="Overlap"
                value={`${formatNumber(result.overlap.avg ?? 0, 1)} avg`}
                hint={`${result.overlap.chunks_with_overlap ?? 0} chunk(s) with overlap`}
              />
            ) : null}
          </div>
          <ChunkBoundaryMap result={result} />
          {filtered.length ? (
            <div className="studio__chunk-list">
              {filtered.map((chunk) => {
                const key = `${result.strategy}:${chunk.chunk_id}`
                return (
                  <ChunkRow
                    chunk={chunk}
                    expanded={expanded === key}
                    onToggle={() => onToggle(key)}
                    key={key}
                  />
                )
              })}
            </div>
          ) : (
            <EmptyState title="No loaded chunks match the filter.">
              Filtering applies to the chunks loaded in this preview.
            </EmptyState>
          )}
          {normalizedQuery || pageNumber !== null ? (
            <p className="studio__muted">
              Matching {filtered.length} of {result.chunks.length} loaded chunks.
            </p>
          ) : null}
          {result.chunks_truncated ? (
            <p className="studio__muted">
              Showing first {result.preview_count ?? result.chunks.length} of{' '}
              {formatNumber(result.chunk_count)} chunks. Summary metrics cover
              every chunk.
            </p>
          ) : null}
        </>
      )}
    </section>
  )
}

export default function ChunkingPlayground({
  strategies,
  documentOptions,
  failClosed,
  documentId,
  onDocumentIdChange,
  documentTitle = '',
}: ChunkingPlaygroundProps) {
  const [selected, setSelected] = useState<string[]>(['recursive'])
  const [chunkSize, setChunkSize] = useState('')
  const [chunkOverlap, setChunkOverlap] = useState('')
  const [boundaryPolicy, setBoundaryPolicy] = useState<'continuous' | 'page_aware'>(
    'continuous',
  )
  const [chunkQuery, setChunkQuery] = useState('')
  const [pageFilter, setPageFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [run, setRun] = useState<StudioChunkingRun | null>(null)
  const [expanded, setExpanded] = useState('')

  const selectedDefinitions = useMemo(
    () => strategies.filter((item) => selected.includes(item.strategy)),
    [strategies, selected],
  )
  const sizeDefault = sharedChunkDefault(
    selectedDefinitions.map((item) => item.default_chunk_size),
  )
  const overlapDefault = sharedChunkDefault(
    selectedDefinitions.map((item) => item.default_chunk_overlap),
  )
  const size = resolveChunkParameter(chunkSize, sizeDefault)
  const overlap = resolveChunkParameter(chunkOverlap, overlapDefault)
  const usesOverlap = selectedDefinitions.some((item) => item.supports_overlap)
  const includesFixed = selected.includes('fixed')
  const documentLabel =
    documentOptions.find((item) => item.id === documentId)?.label ?? ''

  function toggleStrategy(strategy: string): void {
    setSelected((current) =>
      current.includes(strategy)
        ? current.filter((item) => item !== strategy)
        : [...current, strategy],
    )
  }

  function toggleExpanded(key: string): void {
    setExpanded((current) => (current === key ? '' : key))
  }

  async function handleRun(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setBusy(true)
    setError('')
    setRun(null)
    setExpanded('')
    try {
      if (!documentId) throw new Error('Select a document first.')
      if (!selected.length) throw new Error('Select at least one strategy.')
      if (size.source === 'none' && chunkSize.trim()) {
        throw new Error('Chunk size must be a number.')
      }
      if (overlap.source === 'none' && chunkOverlap.trim()) {
        throw new Error('Overlap must be a number.')
      }
      const result = await runStudioChunking({
        document_id: documentId,
        strategies: selected,
        chunk_size: size.value ?? undefined,
        chunk_overlap: usesOverlap ? overlap.value ?? undefined : undefined,
        boundary_policy: includesFixed ? boundaryPolicy : undefined,
      })
      setRun(result)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Chunking run failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="studio__chunker">
      <Step
        number={1}
        title="Select document"
        hint="Corpus documents are ACL-filtered; uploads belong to this caller only."
      >
        <label className="studio__field">
          <span>Document</span>
          <select
            value={documentId}
            onChange={(event) => onDocumentIdChange(event.target.value)}
          >
            <option value="">Select a document…</option>
            {documentOptions.map((item) => (
              <option value={item.id} key={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        {documentId ? (
          <p className="studio__muted">Selected: {documentLabel || documentId}</p>
        ) : (
          <p className="studio__muted">
            Upload a document above if the one you want is not listed.
          </p>
        )}
      </Step>

      <Step
        number={2}
        title="Select chunking strategy"
        hint="Pick one or more strategies to compare on the same document."
      >
        <div className="studio__strategy-grid">
          {strategies.map((strategy) => {
            const active = selected.includes(strategy.strategy)
            return (
              <button
                type="button"
                key={strategy.strategy}
                className={classNames(
                  'studio__strategy',
                  active && 'studio__strategy--active',
                  !strategy.available && 'studio__strategy--blocked',
                )}
                onClick={() => toggleStrategy(strategy.strategy)}
                aria-pressed={active}
                title={strategy.reason || 'Available'}
              >
                <span className="studio__strategy-name">{strategy.strategy}</span>
                <span className="studio__strategy-meta">
                  {strategy.default_chunk_size ?? '—'} chars ·{' '}
                  {strategy.default_chunk_overlap ?? 0} overlap
                </span>
                <span className="studio__strategy-state">
                  {strategy.available ? 'available' : 'fail-closed'}
                </span>
              </button>
            )
          })}
        </div>
        <p className="studio__muted">
          Fail-closed strategies: {failClosed.join(', ') || 'none'}. Selecting one
          still runs it so you can see the recorded limitation.
        </p>
      </Step>

      <Step
        number={3}
        title="Configure parameters"
        hint="Leave a field empty to use that strategy's resolved default."
      >
        <div className="studio__form-row">
          <label className="studio__field">
            <span title="Maximum characters per chunk window.">
              Chunk size (characters)
            </span>
            <input
              type="number"
              min={1}
              max={20000}
              value={chunkSize}
              onChange={(event) => setChunkSize(event.target.value)}
              placeholder={sizeDefault !== null ? String(sizeDefault) : 'per strategy'}
            />
          </label>
          {usesOverlap ? (
            <label className="studio__field">
              <span title="Characters repeated at the start of the next chunk.">
                Overlap (characters)
              </span>
              <input
                type="number"
                min={0}
                max={20000}
                value={chunkOverlap}
                onChange={(event) => setChunkOverlap(event.target.value)}
                placeholder={
                  overlapDefault !== null ? String(overlapDefault) : 'per strategy'
                }
              />
            </label>
          ) : null}
        </div>
        <div className="studio__resolved">
          <span>
            Effective size:{' '}
            <strong>
              {size.value !== null
                ? `${size.value} characters`
                : 'strategy default'}
            </strong>{' '}
            {size.source === 'default' ? '(resolved default)' : null}
          </span>
          {usesOverlap ? (
            <span>
              Effective overlap:{' '}
              <strong>{overlap.value ?? 0} characters</strong>{' '}
              {overlap.source === 'default' ? '(resolved default)' : null}
            </span>
          ) : null}
        </div>
        {selectedDefinitions.length > 1 ? (
          <div className="studio__checks">
            {selectedDefinitions.map((item) => (
              <span className="studio__tag" key={item.strategy}>
                {item.strategy}: {item.default_chunk_size ?? '—'} /{' '}
                {item.default_chunk_overlap ?? 0}
              </span>
            ))}
          </div>
        ) : null}
        <p className="studio__muted">
          All splitters are character-based. Token counts are estimates (about
          four characters per token) computed after chunking; token-based
          chunking is not supported.
        </p>
        {includesFixed ? (
          <label className="studio__field studio__field--narrow">
            <span title="Whether fixed-size windows may continue across page and section boundaries.">
              Page boundary policy
            </span>
            <select
              value={boundaryPolicy}
              onChange={(event) =>
                setBoundaryPolicy(event.target.value as 'continuous' | 'page_aware')
              }
            >
              <option value="continuous">Continuous across pages</option>
              <option value="page_aware">Page-aware (restart per page)</option>
            </select>
          </label>
        ) : null}
        {includesFixed ? (
          <div className="studio__notice">
            <div>
              <strong>How fixed-size chunking behaves</strong>
              {boundaryPolicy === 'continuous' ? (
                <p>
                  The whole document is sliced into windows of the configured
                  size. Page and section boundaries do not reset the window, and
                  each chunk records its start/end page. The final chunk contains
                  the remainder, so it is expected to be shorter than the
                  configured size.
                </p>
              ) : (
                <p>
                  Windows restart at every page/section block, so a short page
                  yields a short chunk by design. This preserves page
                  provenance exactly; the final chunk of each page may also be
                  shorter than the configured size.
                </p>
              )}
            </div>
          </div>
        ) : null}
      </Step>

      <Step
        number={4}
        title="Preview and execute"
        hint="The summary shows exactly what will be sent to the real chunker."
      >
        <div className="studio__run-summary">
          <span>{documentLabel || 'No document selected'}</span>
          <span>
            {selected.length} strateg{selected.length === 1 ? 'y' : 'ies'}
          </span>
          <span>{size.value ?? 'default'} chars</span>
          {usesOverlap ? <span>{overlap.value ?? 0} overlap</span> : null}
          {includesFixed ? (
            <span>
              {boundaryPolicy === 'continuous' ? 'continuous' : 'page-aware'}
            </span>
          ) : null}
        </div>
        <form onSubmit={(event) => void handleRun(event)}>
          <div className="studio__form-actions">
            <button type="submit" className="studio__button" disabled={busy}>
              {busy ? 'Running chunkers…' : 'Run chunking'}
            </button>
          </div>
        </form>
        {error ? <InlineError message={error} /> : null}
      </Step>

      <Step
        number={5}
        title="Inspect generated chunks"
        hint="Expand any chunk for its full text and metadata."
      >
        {run ? (
          <>
            <p className="studio__muted">
              Measured by {run.measurement.source} in{' '}
              {formatMs(run.latency_ms)} total
              {run.measurement.process_local ? ' · process-local' : ''}.
            </p>
            <div className="studio__chunk-filters">
              <label className="studio__field">
                <span>Search loaded chunks</span>
                <input
                  type="search"
                  value={chunkQuery}
                  onChange={(event) => setChunkQuery(event.target.value)}
                  placeholder="Text, chunk ID…"
                />
              </label>
              <label className="studio__field studio__field--narrow">
                <span>Page</span>
                <input
                  type="number"
                  min={1}
                  value={pageFilter}
                  onChange={(event) => setPageFilter(event.target.value)}
                  placeholder="Any"
                />
              </label>
            </div>
            <div className="studio__chunk-results">
              {run.strategies.map((result) => (
                <StrategyResult
                  result={result}
                  expanded={expanded}
                  onToggle={toggleExpanded}
                  query={chunkQuery}
                  page={pageFilter}
                  key={result.strategy}
                />
              ))}
            </div>
            {documentId ? (
              <SaveExperimentForm
                kind="chunking"
                documentId={documentId}
                documentTitle={documentTitle}
                defaultName={`Chunking · ${run.requested.strategies.join(', ')}`}
                config={{
                  chunking: {
                    strategies: run.requested.strategies,
                    chunk_size: run.requested.chunk_size,
                    chunk_overlap: run.requested.chunk_overlap,
                    boundary_policy:
                      run.requested.boundary_policy ?? 'continuous',
                  },
                }}
                metrics={{
                  strategies: run.strategies.length,
                  chunks: run.strategies.reduce(
                    (total, item) => total + item.chunk_count,
                    0,
                  ),
                  total_chars: run.strategies.reduce(
                    (total, item) => total + item.total_chars,
                    0,
                  ),
                  total_tokens: run.strategies.reduce(
                    (total, item) => total + item.total_tokens,
                    0,
                  ),
                  latency_ms: run.latency_ms,
                }}
              />
            ) : null}
          </>
        ) : (
          <EmptyState title="No chunks yet.">
            Run a chunking comparison above to inspect chunk sizes, overlap,
            page provenance, and full chunk text.
          </EmptyState>
        )}
      </Step>
    </div>
  )
}
