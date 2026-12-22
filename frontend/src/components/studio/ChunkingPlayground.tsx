import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import { getStudioDocument, runStudioChunking } from '../../api/studio'
import type {
  StudioChunkPreview,
  StudioChunkingRun,
  StudioChunkingStrategy,
  StudioChunkingStrategyResult,
  StudioUploadDocument,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import { VISUAL_LEARNING_ENABLED } from '../../lib/features'
import {
  chunkBoundaryGeometry,
  formatNumber,
  formatTokens,
  resolveChunkParameter,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  UnavailableNotice,
} from './StudioUi'
import SaveExperimentForm from './SaveExperimentForm'
import ChunkingConcept from './learning/ChunkingConcept'
import { restoredChunkingRun } from './ragStageRestore'

import {
  STRATEGY_META,
  strategyExplanation,
  strategyLabel,
  strategyTagline,
} from './chunkingExplanation'

export interface DocumentOption {
  id: string
  label: string
}

export interface ChunkingPlaygroundProps {
  strategies: StudioChunkingStrategy[]
  documentOptions: DocumentOption[]
  failClosed: string[]
  documentId: string
  onDocumentIdChange: (value: string) => void
  documentTitle?: string
  document?: StudioUploadDocument
  dirty?: boolean
  onChunkingDirtyChange?: (dirty: boolean) => void
  onChunkingPersisted?: (result: StudioChunkingRun) => void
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

function chunkCreationNote(
  strategy: string,
  chunk: StudioChunkPreview,
  boundaryPolicy: 'continuous' | 'page_aware',
): string {
  const meta = chunk.metadata
  const overlap = numberMeta(meta, 'overlap_with_previous') ?? 0
  const charStart = numberMeta(meta, 'char_start')
  const charEnd = numberMeta(meta, 'char_end')
  if (strategy === 'fixed') {
    const range =
      charStart !== null && charEnd !== null
        ? `characters ${formatNumber(charStart)}–${formatNumber(charEnd)} of the joined document`
        : 'a fixed character window'
    const mode =
      boundaryPolicy === 'page_aware' || meta.boundary_policy === 'page_aware'
        ? 'restarted at this page/section boundary'
        : 'cut continuously across the document without restarting at page or section boundaries'
    const overlapNote =
      overlap > 0
        ? `, repeating the last ${overlap} characters of the previous chunk`
        : ''
    return `This chunk is ${range}, ${mode}${overlapNote}.`
  }
  if (strategy === 'recursive') {
    return `The recursive splitter kept this piece under the size limit by preferring paragraph, line, sentence, then word boundaries${overlap > 0 ? `, repeating ${overlap} characters from the previous chunk as overlap` : ''}.`
  }
  if (strategy === 'sentence') {
    return 'This chunk groups consecutive sentences from one document block (3 sentences per group, sliding by 2 so neighbouring groups share one sentence).'
  }
  if (strategy === 'heading') {
    return `This chunk comes from the "${chunk.section || 'document'}" section. Same-section blocks were merged; oversized sections fall back to recursive splitting.`
  }
  if (strategy === 'structure') {
    return 'This chunk keeps one structural block (page or section) together, or was recursively split because the block exceeded the size limit.'
  }
  if (strategy === 'sliding_window') {
    return `This chunk is a character window snapped to a clean boundary when possible after 65% of the window${overlap > 0 ? `, with ${overlap} characters of configured overlap` : ', with no overlap'}.`
  }
  if (strategy === 'semantic_embedding') {
    return 'This chunk groups consecutive sentences whose offline hash vectors stayed at or above 0.12 cosine similarity and within the size limit. It is a hashing probe, not a semantic model.'
  }
  if (strategy === 'parent_child') {
    const parentOrdinal = numberMeta(chunk.metadata, 'parent_ordinal')
    const childOrdinal = numberMeta(chunk.metadata, 'child_ordinal')
    const childCount = numberMeta(chunk.metadata, 'child_count')
    const parentChars = numberMeta(chunk.metadata, 'parent_char_count')
    const childLabel =
      childOrdinal !== null && childCount !== null
        ? `child ${childOrdinal} of ${childCount}`
        : 'a child chunk'
    const parentLabel =
      parentOrdinal !== null ? ` of parent window ${parentOrdinal}` : ''
    const parentSize =
      parentChars !== null
        ? ` (${formatNumber(parentChars)} parent characters kept in metadata)`
        : ''
    return `This is ${childLabel}${parentLabel}${parentSize}. The larger parent context can be expanded from metadata.`
  }
  return 'This chunk was produced by the selected strategy.'
}

function ChunkBoundaryMap({ result }: { result: StudioChunkingStrategyResult }) {
  const located = result.chunks.filter(
    (chunk) =>
      numberMeta(chunk.metadata, 'char_start') !== null &&
      numberMeta(chunk.metadata, 'char_end') !== null,
  )
  if (!located.length) return null
  const scope = located[0].metadata.offset_scope
  if (scope === 'block') {
    return (
      <p className="studio__muted">
        Page-aware mode reports block-relative offsets, so a document-wide
        boundary map would be misleading. Switch to continuous mode to see the
        whole-document map.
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
        <strong>Where these chunks sit in the document</strong>
        <span>
          Each bar is a chunk&apos;s character range. The darker start marks
          characters repeated from the previous chunk.
        </span>
      </div>
      {located.slice(0, 16).map((chunk) => {
        const start = numberMeta(chunk.metadata, 'char_start') ?? 0
        const end = numberMeta(chunk.metadata, 'char_end') ?? start
        const overlap = numberMeta(chunk.metadata, 'overlap_with_previous') ?? 0
        const geometry = chunkBoundaryGeometry(start, end, overlap, maxEnd)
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
                  />
                ) : null}
              </div>
            </div>
            <span className="studio__chunk-map-value">
              {formatNumber(end - start)}
            </span>
          </div>
        )
      })}
    </div>
  )
}

export function ChunkBox({
  chunk,
  active,
  onSelect,
}: {
  chunk: StudioChunkPreview
  active: boolean
  onSelect: () => void
}) {
  const overlapChars = numberMeta(chunk.metadata, 'overlap_with_previous') ?? 0
  return (
    <button
      type="button"
      role="listitem"
      className={classNames('learn-chunk-box', active && 'learn-chunk-box--active')}
      onClick={onSelect}
      aria-pressed={active}
    >
      <span className="learn-chunk-box__number">Chunk {chunk.ordinal}</span>
      <span className="learn-chunk-box__meta">
        {formatNumber(chunk.char_count)} chars
        {chunk.page !== null ? ` · p.${chunk.page}` : ''}
      </span>
      <span className="learn-chunk-box__preview">
        {truncate(chunk.preview, 90)}
        {chunk.preview_truncated ? '…' : ''}
      </span>
      {overlapChars ? (
        <span className="learn-chunk-box__overlap">↺ {overlapChars} overlap</span>
      ) : null}
    </button>
  )
}

export function ChunkDetail({
  chunk,
  strategy,
  documentTitle,
  boundaryPolicy,
}: {
  chunk: StudioChunkPreview
  strategy: string
  documentTitle: string
  boundaryPolicy: 'continuous' | 'page_aware'
}) {
  const overlap = numberMeta(chunk.metadata, 'overlap_with_previous') ?? 0
  const pages = pagesMeta(chunk.metadata)
  const text = chunk.content ?? chunk.preview
  return (
    <article className="learn-chunk-detail" aria-live="polite">
      <header className="learn-chunk-detail__head">
        <div>
          <p className="learn-kicker">
            Chunk {chunk.ordinal} · {strategyLabel(strategy)}
          </p>
          <h4>{chunk.section || 'Whole document'}</h4>
        </div>
        <div className="studio__tags">
          {chunk.page !== null ? (
            <StudioPill tone="info">Page {chunk.page}</StudioPill>
          ) : null}
          <StudioPill tone="muted">
            {formatNumber(chunk.char_count)} characters
          </StudioPill>
        </div>
      </header>

      <p className="learn-chunk-detail__note">
        {chunkCreationNote(strategy, chunk, boundaryPolicy)}
      </p>

      <div className="learn-chunk-detail__text">
        <pre>
          {text}
          {chunk.content_truncated ? '…' : ''}
        </pre>
      </div>
      {chunk.content_truncated ? (
        <p className="studio__muted">
          Text is clipped at 2,000 characters for transport; this chunk is{' '}
          {formatNumber(chunk.char_count)} characters long.
        </p>
      ) : null}

      {overlap > 0 ? (
        <div className="learn-overlap">
          <strong>Overlap with the previous chunk</strong>
          <p>
            The first {overlap} characters are repeated from the end of the
            previous chunk:
          </p>
          <pre>{text.slice(0, overlap)}</pre>
        </div>
      ) : null}

      <dl className="learn-facts">
        <div>
          <dt>Source</dt>
          <dd>
            {documentTitle || chunk.metadata.source?.toString() || 'Uploaded document'}
          </dd>
        </div>
        {pages.length ? (
          <div>
            <dt>Pages</dt>
            <dd>{pages.join(', ')}</dd>
          </div>
        ) : null}
        <div>
          <dt>Size</dt>
          <dd>
            {formatNumber(chunk.char_count)} chars ·{' '}
            {formatNumber(chunk.token_estimate)} estimated tokens
          </dd>
        </div>
        <div>
          <dt>Overlap</dt>
          <dd>{overlap > 0 ? `${overlap} characters` : 'None'}</dd>
        </div>
      </dl>

      {Object.keys(chunk.metadata).length ? (
        <details className="studio__details">
          <summary>Technical metadata for this chunk</summary>
          <KeyValueList data={chunk.metadata} />
        </details>
      ) : null}
    </article>
  )
}

function ResultSummary({ result }: { result: StudioChunkingStrategyResult }) {
  const parts = [
    `${formatNumber(result.chunk_count)} chunks`,
    result.avg_chars !== undefined
      ? `average ${formatNumber(result.avg_chars, 0)} characters`
      : null,
    result.min_chars !== undefined && result.max_chars !== undefined
      ? `smallest ${formatNumber(result.min_chars)} · largest ${formatNumber(result.max_chars)}`
      : null,
    result.overlap?.measured && result.overlap.chunks_with_overlap
      ? `overlap on ${result.overlap.chunks_with_overlap} chunk(s)`
      : null,
  ].filter(Boolean)
  return <p className="learn-result-summary">{parts.join(' · ')}</p>
}

function initialStrategyFor(
  strategies: StudioChunkingStrategy[],
  document?: StudioUploadDocument,
): string {
  const available = strategies.filter((item) => item.available)
  const persisted = document?.chunking?.active_strategy
  if (persisted && available.some((item) => item.strategy === persisted)) {
    return persisted
  }
  return available.some((item) => item.strategy === 'recursive')
    ? 'recursive'
    : (available[0]?.strategy ?? 'recursive')
}

function parameterText(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? String(value) : ''
}

export default function ChunkingPlayground({
  strategies,
  documentOptions,
  failClosed,
  documentId,
  onDocumentIdChange,
  documentTitle = '',
  document,
  dirty = false,
  onChunkingDirtyChange,
  onChunkingPersisted,
}: ChunkingPlaygroundProps) {
  const availableStrategies = useMemo(
    () => strategies.filter((item) => item.available),
    [strategies],
  )
  const [focusedStrategy, setFocusedStrategy] = useState(() =>
    initialStrategyFor(strategies, document),
  )
  const [runStrategies, setRunStrategies] = useState<string[]>([
    initialStrategyFor(strategies, document),
  ])
  const [chunkSize, setChunkSize] = useState(() =>
    parameterText(document?.chunking?.chunk_size),
  )
  const [chunkOverlap, setChunkOverlap] = useState(() =>
    parameterText(document?.chunking?.chunk_overlap),
  )
  const [boundaryPolicy, setBoundaryPolicy] = useState<'continuous' | 'page_aware'>(
    document?.chunking?.boundary_policy === 'page_aware'
      ? 'page_aware'
      : 'continuous',
  )
  const [chunkQuery, setChunkQuery] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [run, setRun] = useState<StudioChunkingRun | null>(null)
  const [selectedChunkKey, setSelectedChunkKey] = useState('')
  const requestRef = useRef(0)

  const focusedDefinition = useMemo(
    () =>
      strategies.find((item) => item.strategy === focusedStrategy) ??
      strategies[0] ??
      null,
    [strategies, focusedStrategy],
  )
  const sizeDefault = focusedDefinition?.default_chunk_size ?? null
  const overlapDefault = focusedDefinition?.default_chunk_overlap ?? null
  const size = resolveChunkParameter(chunkSize, sizeDefault)
  const overlapResolved = resolveChunkParameter(chunkOverlap, overlapDefault ?? 0)
  const usesOverlap = Boolean(focusedDefinition?.supports_overlap)
  const overlapValue = usesOverlap ? overlapResolved.value : 0
  const includesFixed = focusedStrategy === 'fixed'
  const documentLabel =
    documentOptions.find((item) => item.id === documentId)?.label ??
    (document?.filename || document?.title || documentTitle)

  const explanation = strategyExplanation(
    focusedStrategy,
    size.value,
    overlapValue ?? 0,
    boundaryPolicy,
  )

  const activeResult = useMemo(() => {
    if (!run) return null
    return (
      run.strategies.find((item) => item.strategy === focusedStrategy) ??
      run.strategies[0] ??
      null
    )
  }, [run, focusedStrategy])

  const activeChunks = useMemo(() => {
    if (!activeResult) return []
    const query = chunkQuery.trim().toLowerCase()
    if (!query) return activeResult.chunks
    return activeResult.chunks.filter((chunk) =>
      `${chunk.chunk_id} ${chunk.preview} ${chunk.content ?? ''} ${chunk.section}`
        .toLowerCase()
        .includes(query),
    )
  }, [activeResult, chunkQuery])

  const selectedChunk = useMemo(() => {
    if (!activeResult) return null
    return (
      activeResult.chunks.find(
        (chunk) =>
          `${activeResult.strategy}:${chunk.chunk_id}` === selectedChunkKey,
      ) ??
      activeChunks[0] ??
      null
    )
  }, [activeResult, activeChunks, selectedChunkKey])

  function markConfigChanged(): void {
    const hadPersistedChunks =
      Boolean(run?.persisted?.active_strategy) ||
      Boolean(document && (document.chunk_count ?? 0) > 0)
    if (run) {
      setRun(null)
      setSelectedChunkKey('')
      setChunkQuery('')
    }
    setError('')
    if (hadPersistedChunks) {
      onChunkingDirtyChange?.(true)
    }
  }

  // Restore the persisted active chunks when this stage mounts again (stage
  // navigation or browser refresh). This only reads backend state; it never
  // re-runs chunking and never overwrites a run produced in this mount.
  useEffect(() => {
    if (dirty) return
    if (!documentId || !document || (document.chunk_count ?? 0) <= 0) return
    let active = true
    getStudioDocument(documentId)
      .then((detail) => {
        if (!active) return
        const strategy =
          document.chunking?.active_strategy || focusedStrategy || 'recursive'
        const restored = restoredChunkingRun(document, detail, strategy)
        if (!restored) return
        setRun((current) => current ?? restored)
        setSelectedChunkKey(
          (current) =>
            current || `${strategy}:${restored.strategies[0].chunks[0].chunk_id}`,
        )
      })
      .catch(() => {
        // The persisted summary stays visible; a detail read failure must not
        // clear anything or trigger processing.
      })
    return () => {
      active = false
    }
  }, [dirty, documentId, document, focusedStrategy])

  function chooseStrategy(strategy: string): void {
    if (strategy === focusedStrategy) return
    markConfigChanged()
    setFocusedStrategy(strategy)
    setRunStrategies([strategy])
  }

  function changeChunkSize(value: string): void {
    markConfigChanged()
    setChunkSize(value)
  }

  function changeChunkOverlap(value: string): void {
    markConfigChanged()
    setChunkOverlap(value)
  }

  function changeBoundaryPolicy(value: 'continuous' | 'page_aware'): void {
    markConfigChanged()
    setBoundaryPolicy(value)
  }

  async function execute(strategyList: string[]): Promise<void> {
    if (!documentId) {
      setError('Choose a document first.')
      return
    }
    if (!strategyList.length) {
      setError('Choose a chunking strategy first.')
      return
    }
    const effectiveSize = resolveChunkParameter(
      chunkSize,
      focusedDefinition?.default_chunk_size ?? null,
    )
    if (effectiveSize.source === 'none' && chunkSize.trim()) {
      setError('Chunk size must be a number.')
      return
    }
    if (effectiveSize.value === null) {
      setError('Chunk size is required for this strategy.')
      return
    }
    if (effectiveSize.value <= 0) {
      setError('Chunk size must be greater than 0.')
      return
    }
    if (effectiveSize.value > 20000) {
      setError('Chunk size must be at most 20,000 characters.')
      return
    }
    const effectiveOverlap = usesOverlap
      ? resolveChunkParameter(
          chunkOverlap,
          focusedDefinition?.default_chunk_overlap ?? 0,
        )
      : { value: 0, source: 'default' as const }
    if (usesOverlap && effectiveOverlap.source === 'none' && chunkOverlap.trim()) {
      setError('Overlap must be a number.')
      return
    }
    if (effectiveOverlap.value === null) {
      setError('Overlap must be a number.')
      return
    }
    if (effectiveOverlap.value < 0) {
      setError('Overlap must be 0 or greater.')
      return
    }
    if (effectiveOverlap.value > 20000) {
      setError('Overlap must be at most 20,000 characters.')
      return
    }
    if (effectiveOverlap.value >= effectiveSize.value) {
      setError('Overlap must be smaller than chunk size.')
      return
    }

    const requestId = requestRef.current + 1
    requestRef.current = requestId
    setBusy(true)
    setError('')
    try {
      const result = await runStudioChunking({
        document_id: documentId,
        strategies: strategyList,
        chunk_size: effectiveSize.value,
        chunk_overlap: effectiveOverlap.value,
        boundary_policy: strategyList.includes('fixed')
          ? boundaryPolicy
          : undefined,
      })
      if (requestRef.current !== requestId) return
      setRun(result)
      setSelectedChunkKey('')
      setChunkQuery('')
      if (
        !result.strategies.some((item) => item.strategy === focusedStrategy)
      ) {
        const firstResult = result.strategies[0]
        if (firstResult) setFocusedStrategy(firstResult.strategy)
      }
      if (result.persisted?.active_strategy) {
        onChunkingDirtyChange?.(false)
        onChunkingPersisted?.(result)
      }
    } catch (caught) {
      if (requestRef.current !== requestId) return
      setError(
        caught instanceof Error ? caught.message : 'Chunking run failed.',
      )
    } finally {
      if (requestRef.current === requestId) setBusy(false)
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    void execute(runStrategies)
  }

  function handleCompareAll(): void {
    const all = availableStrategies.map((item) => item.strategy)
    if (!all.length) return
    setRunStrategies(all)
    void execute(all)
  }

  function selectChunk(key: string): void {
    setSelectedChunkKey(key)
  }

  if (!documentOptions.length) {
    return (
      <div className="learn-lab">
        <section className="learn-panel">
          <EmptyState title="No uploaded documents yet.">
            Upload a document in Stage 1 first. Chunking runs only on documents
            uploaded in this session.
          </EmptyState>
        </section>
        {VISUAL_LEARNING_ENABLED ? <ChunkingConcept document={document} /> : null}
      </div>
    )
  }

  return (
    <div className="studio__chunker learn-chunker">
      {VISUAL_LEARNING_ENABLED ? <ChunkingConcept document={document} /> : null}
      {dirty ? (
        <div className="learn-note learn-note--warn" role="status">
          <strong>Chunk settings changed</strong>
          <p>
            Run chunking again to save the updated active chunks for this
            document. Later stages wait for the updated chunks.
          </p>
        </div>
      ) : null}

      {document?.chunking?.active_strategy && !run ? (
        <div className="learn-note learn-note--info">
          <strong>Active chunks saved for this document</strong>
          <p>
            {strategyLabel(document.chunking.active_strategy)} ·{' '}
            {formatNumber(
              document.chunking.chunk_count ?? document.chunk_count,
            )}{' '}
            chunk(s) from Stage 2. Running chunking again replaces them and
            clears downstream embeddings and session vectors.
          </p>
        </div>
      ) : null}

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3>Select document</h3>
            <p>
              Pick a document uploaded in this session. Only this
              document&apos;s chunks will be shown and saved.
            </p>
          </div>
        </header>
        <label className="studio__field">
          <span>Uploaded document</span>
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
          <p className="studio__muted">
            Current document: <strong>{documentLabel || documentId}</strong>
          </p>
        ) : (
          <p className="studio__muted">
            Choose one of your uploaded documents to continue.
          </p>
        )}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">2</span>
          <div>
            <h3>Select chunking strategy</h3>
            <p>
              Choose one strategy to understand it, or compare all available
              ones.
            </p>
          </div>
        </header>
        <div
          className="learn-strategy-grid"
          role="group"
          aria-label="Chunking strategies"
        >
          {strategies.map((strategy) => {
            const active = strategy.strategy === focusedStrategy
            return (
              <button
                type="button"
                key={strategy.strategy}
                className={classNames(
                  'learn-strategy',
                  `learn-strategy--${STRATEGY_META[strategy.strategy]?.colour ?? 'other'}`,
                  active && 'learn-strategy--active',
                  !strategy.available && 'learn-strategy--blocked',
                )}
                onClick={() => strategy.available && chooseStrategy(strategy.strategy)}
                aria-pressed={active}
                disabled={!strategy.available || busy}
                title={strategy.reason || strategyTagline(strategy.strategy)}
              >
                <span className="learn-strategy__title">
                  {strategyLabel(strategy.strategy)}
                </span>
                <span className="learn-strategy__tagline">
                  {strategy.available
                    ? strategyTagline(strategy.strategy)
                    : 'Not available in this build'}
                </span>
                {!strategy.available ? (
                  <span className="learn-strategy__state">fail-closed</span>
                ) : null}
              </button>
            )
          })}
        </div>
        {failClosed.length ? (
          <p className="studio__muted">
            Fail-closed strategies: {failClosed.join(', ')}. They are shown so
            the limitation is visible, not because they succeeded.
          </p>
        ) : null}
      </section>

      <section className="learn-panel learn-panel--split">
        <div>
          <header className="learn-panel__head">
            <span className="learn-step-badge">3</span>
            <div>
              <h3>Configure parameters</h3>
              <p>Leave a field empty to use the strategy&apos;s default.</p>
            </div>
          </header>
          <div className="studio__form-row">
            <label className="studio__field">
              <span>Chunk size (characters)</span>
              <input
                type="number"
                min={1}
                max={20000}
                value={chunkSize}
                onChange={(event) => changeChunkSize(event.target.value)}
                placeholder={sizeDefault !== null ? String(sizeDefault) : 'per strategy'}
              />
            </label>
            {usesOverlap ? (
              <label className="studio__field">
                <span>Overlap (characters)</span>
                <input
                  type="number"
                  min={0}
                  max={20000}
                  value={chunkOverlap}
                  onChange={(event) => changeChunkOverlap(event.target.value)}
                  placeholder={
                    overlapDefault !== null ? String(overlapDefault) : '0'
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
                <strong>{overlapResolved.value ?? 0} characters</strong>{' '}
                {overlapResolved.source === 'default' ? '(resolved default)' : null}
              </span>
            ) : null}
          </div>
          {includesFixed ? (
            <label className="studio__field studio__field--narrow">
              <span>Page boundary policy</span>
              <select
                value={boundaryPolicy}
                onChange={(event) =>
                  changeBoundaryPolicy(
                    event.target.value as 'continuous' | 'page_aware',
                  )
                }
              >
                <option value="continuous">Continuous across pages</option>
                <option value="page_aware">Page-aware (restart per page)</option>
              </select>
            </label>
          ) : null}
          <p className="studio__muted">
            All splitters are character-based. Token counts are estimates (about
            four characters per token) computed after chunking; token-based
            chunking is not supported.
          </p>
        </div>

        <aside className="learn-explainer" aria-live="polite">
          <p className="learn-kicker">How it works</p>
          <h3>{explanation.title}</h3>
          {explanation.paragraphs.map((paragraph) => (
            <p key={paragraph}>{paragraph}</p>
          ))}
          <p className="learn-explainer__example">{explanation.example}</p>
          <p className="learn-explainer__note">
            This explanation is illustrative. The chunks shown below are the
            actual output from running this strategy.
          </p>
        </aside>
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">4</span>
          <div>
            <h3>Preview and execute</h3>
            <p>
              Run the real chunker for {documentLabel || 'this document'} with
              the settings above. Results are saved only when you run them.
            </p>
          </div>
        </header>
        <form onSubmit={handleSubmit}>
          <div className="learn-run-summary">
            <span>{documentLabel || 'No document selected'}</span>
            <span>{strategyLabel(focusedStrategy)}</span>
            <span>{size.value ?? 'default'} chars</span>
            {usesOverlap ? <span>{overlapResolved.value ?? 0} overlap</span> : null}
            {includesFixed ? (
              <span>
                {boundaryPolicy === 'continuous' ? 'continuous' : 'page-aware'}
              </span>
            ) : null}
          </div>
          <div className="studio__form-actions">
            <button
              type="submit"
              className="studio__button"
              disabled={busy || !documentId}
            >
              {busy ? 'Chunking…' : 'Run chunking'}
            </button>
            <button
              type="button"
              className="studio__button studio__button--ghost"
              onClick={handleCompareAll}
              disabled={busy || !documentId || availableStrategies.length < 2}
            >
              Compare all strategies
            </button>
          </div>
        </form>
        {error ? <InlineError message={error} /> : null}
      </section>

      <section className="learn-panel">
        <header className="learn-panel__head">
          <span className="learn-step-badge">5</span>
          <div>
            <h3>Inspect generated chunks</h3>
            <p>
              Click any chunk box to see its actual text and provenance for the
              current document.
            </p>
          </div>
        </header>
        {run?.persisted ? (
          run.persisted.active_strategy ? (
            <div className="learn-note learn-note--info" role="status">
              <strong>Active chunks saved for this document</strong>
              <p>
                {strategyLabel(run.persisted.active_strategy)} persisted{' '}
                {formatNumber(run.persisted.chunk_count)} chunk(s) for{' '}
                {documentLabel || 'this document'}.
                {run.persisted.downstream_invalidated
                  ? ' Embeddings and session vectors from the previous chunks were cleared. Generate new embeddings in Stage 3.'
                  : ' Continue to Stage 3 to generate embeddings from these chunks.'}
              </p>
            </div>
          ) : (
            <div className="learn-note learn-note--warn" role="status">
              <strong>No chunks were persisted</strong>
              <p>
                No requested strategy succeeded, so this document&apos;s active
                chunks were left unchanged.
              </p>
            </div>
          )
        ) : null}
        {run ? (
          <>
            {run.strategies.length > 1 ? (
              <div
                className="learn-tabs"
                role="tablist"
                aria-label="Chunking results"
              >
                {run.strategies.map((result) => (
                  <button
                    type="button"
                    role="tab"
                    key={result.strategy}
                    aria-selected={focusedStrategy === result.strategy}
                    className={classNames(
                      'learn-tab',
                      focusedStrategy === result.strategy && 'learn-tab--active',
                    )}
                    onClick={() => {
                      setFocusedStrategy(result.strategy)
                      setSelectedChunkKey('')
                    }}
                  >
                    {strategyLabel(result.strategy)}
                    {result.available ? (
                      <span>{result.chunk_count}</span>
                    ) : (
                      <span>unavailable</span>
                    )}
                  </button>
                ))}
              </div>
            ) : null}
            {activeResult ? (
              !activeResult.available ? (
                <UnavailableNotice
                  title={`${strategyLabel(activeResult.strategy)} is unavailable`}
                  reason={activeResult.reason}
                />
              ) : (
                <>
                  <div className="learn-result-head">
                    <div>
                      <p className="learn-kicker">Actual result</p>
                      <h4>
                        {strategyLabel(activeResult.strategy)} ·{' '}
                        {formatNumber(activeResult.chunk_count)} chunks
                      </h4>
                    </div>
                    <ResultSummary result={activeResult} />
                  </div>
                  {activeResult.chunks.length ? (
                    <>
                      <label className="studio__field learn-search">
                        <span>Filter chunks</span>
                        <input
                          type="search"
                          value={chunkQuery}
                          onChange={(event) => setChunkQuery(event.target.value)}
                          placeholder="Search inside this document’s chunks…"
                        />
                      </label>
                      {activeChunks.length ? (
                        <div className="learn-chunk-layout">
                          <div className="learn-chunk-grid" role="list">
                            {activeChunks.map((chunk) => {
                              const key = `${activeResult.strategy}:${chunk.chunk_id}`
                              const active = selectedChunk
                                ? key ===
                                  `${activeResult.strategy}:${selectedChunk.chunk_id}`
                                : false
                              return (
                                <ChunkBox
                                  key={key}
                                  chunk={chunk}
                                  active={active}
                                  onSelect={() => selectChunk(key)}
                                />
                              )
                            })}
                          </div>
                          {selectedChunk ? (
                            <ChunkDetail
                              chunk={selectedChunk}
                              strategy={activeResult.strategy}
                              documentTitle={documentTitle || documentLabel}
                              boundaryPolicy={
                                activeResult.strategy === 'fixed'
                                  ? boundaryPolicy
                                  : 'continuous'
                              }
                            />
                          ) : null}
                        </div>
                      ) : (
                        <EmptyState title="No chunks match that search.">
                          Clear the filter to see all chunks.
                        </EmptyState>
                      )}
                      {activeResult.chunks_truncated ? (
                        <p className="studio__muted">
                          Showing the first {activeResult.chunks.length} of{' '}
                          {formatNumber(activeResult.chunk_count)} chunks.
                        </p>
                      ) : null}
                      <details className="studio__details">
                        <summary>Show chunk boundaries on the document</summary>
                        <ChunkBoundaryMap result={activeResult} />
                      </details>
                    </>
                  ) : (
                    <EmptyState title="No chunks were produced.">
                      Try a larger chunk size or a different document.
                    </EmptyState>
                  )}
                  <p className="studio__muted">
                    Measured from the real run in{' '}
                    {activeResult.latency_ms.toFixed(1)} ms
                    {activeResult.total_tokens
                      ? ` · about ${formatTokens(activeResult.total_tokens)} tokens`
                      : ''}
                    .
                  </p>
                </>
              )
            ) : null}
            {documentId ? (
              <details className="studio__details">
                <summary>Save this chunking experiment</summary>
                <SaveExperimentForm
                  kind="chunking"
                  documentId={documentId}
                  documentTitle={documentTitle || documentLabel}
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
              </details>
            ) : null}
          </>
        ) : (
          <EmptyState title="No chunks yet.">
            Choose a strategy, set the parameters, and select “Run chunking” to
            see the actual split for the current document.
          </EmptyState>
        )}
      </section>
    </div>
  )
}
