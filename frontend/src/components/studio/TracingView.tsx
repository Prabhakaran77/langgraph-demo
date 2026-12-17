import { useState } from 'react'

import { getStudioTrace, listStudioTraces } from '../../api/studio'
import type { StudioTraceDetailResponse } from '../../api/studio'
import {
  asRecord,
  formatDateTime,
  formatMs,
  formatNumber,
  formatTokens,
  toneForStatus,
  valueText,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioCard,
  StudioPill,
  StudioStat,
  StudioViewHeader,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

function errorText(caught: unknown, fallback: string): string {
  return caught instanceof Error ? caught.message : fallback
}

export default function TracingView() {
  const traces = useStudioResource(() => listStudioTraces(50))
  const list = traces.data

  const [selectedId, setSelectedId] = useState('')
  const [detail, setDetail] = useState<StudioTraceDetailResponse | null>(null)
  const [detailBusy, setDetailBusy] = useState(false)
  const [detailError, setDetailError] = useState('')

  async function openTrace(traceId: string): Promise<void> {
    setSelectedId(traceId)
    setDetailBusy(true)
    setDetailError('')
    try {
      const response = await getStudioTrace(traceId)
      setDetail(response)
    } catch (caught) {
      setDetail(null)
      setDetailError(errorText(caught, 'Unable to load trace detail.'))
    } finally {
      setDetailBusy(false)
    }
  }

  function refresh(): void {
    traces.reload()
    if (selectedId) void openTrace(selectedId)
  }

  const store = asRecord(list?.store)
  const active = detail?.trace
  const traceRows = list?.traces ?? []

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Module 08"
        title="Execution Tracing & Debugging"
        description="Caller-scoped chat turn traces with allowlisted span names, timings, statuses, counts, and sanitized error types only."
        onRefresh={refresh}
        busy={traces.busy || detailBusy}
      />

      {traces.error ? <InlineError message={traces.error} onRetry={traces.reload} /> : null}
      {traces.busy && !list ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading caller traces…
        </div>
      ) : null}

      {list && !list.available ? (
        <UnavailableNotice
          title="Trace store unavailable"
          reason="The process-local trace store is not available on this runtime."
        />
      ) : null}

      {list ? (
        <>
          <div className="studio__stats">
            <StudioStat label="Traces returned" value={list.count} />
            <StudioStat label="Store capacity" value={valueText(store.capacity)} />
            <StudioStat label="Process-stored" value={valueText(store.stored)} />
            <StudioStat label="Backend" value={valueText(store.backend)} />
            <StudioStat label="Scope" value={list.scope} />
            <StudioStat
              label="Storage"
              value={
                <StudioPill tone={list.process_local ? 'info' : 'muted'}>
                  {list.process_local ? 'Process-local' : 'Durable'}
                </StudioPill>
              }
            />
          </div>

          <StudioCard
            title="Recent traces"
            subtitle="Latest chat turns for this access fingerprint. Traces never include prompts, messages, or tool arguments."
            wide
          >
            {traceRows.length ? (
              <div className="studio__table">
                <div className="studio__row studio__row--head studio__row--traces">
                  <span>Trace</span>
                  <span>Status</span>
                  <span>Surface / session</span>
                  <span>Duration</span>
                  <span>Calls</span>
                  <span>Tokens</span>
                  <span>Quality</span>
                  <span />
                </div>
                {traceRows.map((trace) => (
                  <div
                    className={
                      selectedId === trace.trace_id
                        ? 'studio__row studio__row--traces studio__row--selected'
                        : 'studio__row studio__row--traces'
                    }
                    key={trace.trace_id}
                  >
                    <div className="studio__cell-stack">
                      <code>{trace.trace_id}</code>
                      <span className="studio__muted">
                        {formatDateTime(trace.started_at)} · {trace.model || '—'}
                      </span>
                    </div>
                    <span className="studio__cell-stack">
                      <StudioPill tone={toneForStatus(trace.status)}>
                        {trace.status}
                      </StudioPill>
                      {trace.error_type ? (
                        <span className="studio__muted">{trace.error_type}</span>
                      ) : null}
                    </span>
                    <div className="studio__cell-stack">
                      <span>{trace.surface}</span>
                      <span className="studio__muted">
                        {trace.session_id || 'no session'}
                      </span>
                    </div>
                    <span>{formatMs(trace.duration_ms)}</span>
                    <div className="studio__cell-stack">
                      <span>
                        {trace.node_count} nodes · {trace.llm_calls} llm
                      </span>
                      <span className="studio__muted">
                        {trace.tool_calls} tools · {trace.span_count} spans
                      </span>
                    </div>
                    <span>{formatTokens(trace.token_totals?.total_tokens ?? 0)}</span>
                    <div className="studio__cell-stack">
                      <span>
                        {trace.verification ? `verify: ${trace.verification}` : 'unverified'}
                      </span>
                      <span className="studio__muted">
                        {trace.correction_attempts} corrections
                        {trace.approval_required ? ' · approval' : ''}
                      </span>
                    </div>
                    <span>
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => void openTrace(trace.trace_id)}
                        disabled={detailBusy}
                      >
                        {selectedId === trace.trace_id ? 'Reload' : 'Inspect'}
                      </button>
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyState title="No traces recorded for this access context.">
                Send a Chat message to capture a real execution trace, then refresh.
              </EmptyState>
            )}
            <p className="studio__muted">{list.note}</p>
          </StudioCard>
        </>
      ) : null}

      {detailError ? <InlineError message={detailError} /> : null}
      {detailBusy ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading trace spans…
        </div>
      ) : null}

      {active ? (
        <>
          <div className="studio__stats">
            <StudioStat label="Trace" value={active.trace_id} />
            <StudioStat label="Request" value={active.request_id || '—'} />
            <StudioStat label="Turn" value={active.turn_id || '—'} />
            <StudioStat label="Model" value={active.model || '—'} />
            <StudioStat
              label="Verification"
              value={
                <StudioPill tone={toneForStatus(active.verification)}>
                  {active.verification || 'none'}
                </StudioPill>
              }
            />
            <StudioStat label="Score" value={valueText(active.score)} />
            <StudioStat label="Best score" value={valueText(active.best_score)} />
            <StudioStat label="Threshold" value={valueText(active.threshold)} />
            <StudioStat label="Execution" value={valueText(active.execution_status)} />
            <StudioStat label="Citations" value={formatNumber(active.citations)} />
            <StudioStat label="Corrections" value={active.correction_attempts} />
            <StudioStat
              label="Approval required"
              value={
                <StudioPill tone={active.approval_required ? 'warn' : 'muted'}>
                  {active.approval_required ? 'Yes' : 'No'}
                </StudioPill>
              }
            />
          </div>

          <StudioCard
            title="Trace summary"
            subtitle={`${active.span_count} span(s) · ${formatMs(active.duration_ms)} · started ${formatDateTime(active.started_at)}`}
          >
            <dl className="studio__kv">
              <div className="studio__kv-row">
                <dt>Session</dt>
                <dd>{active.session_id || '—'}</dd>
              </div>
              <div className="studio__kv-row">
                <dt>Status</dt>
                <dd>
                  <StudioPill tone={toneForStatus(active.status)}>{active.status}</StudioPill>
                </dd>
              </div>
              <div className="studio__kv-row">
                <dt>Tokens</dt>
                <dd>
                  input {formatTokens(active.token_totals.input_tokens)} · output{' '}
                  {formatTokens(active.token_totals.output_tokens)} · total{' '}
                  {formatTokens(active.token_totals.total_tokens)}
                </dd>
              </div>
              <div className="studio__kv-row">
                <dt>Error type</dt>
                <dd>{active.error_type || '—'}</dd>
              </div>
              <div className="studio__kv-row">
                <dt>Finished</dt>
                <dd>{formatDateTime(active.finished_at)}</dd>
              </div>
            </dl>
            <p className="studio__muted">{detail?.scope ? `Scope: ${detail.scope}.` : ''}</p>
          </StudioCard>

          <StudioCard
            title="Spans"
            subtitle="Node, LLM, and tool spans captured by callbacks or node updates."
            wide
          >
            {active.spans.length ? (
              <div className="studio__table">
                <div className="studio__row studio__row--head studio__row--spans">
                  <span>Kind / name</span>
                  <span>Source / status</span>
                  <span>Duration</span>
                  <span>Timing</span>
                  <span>Attributes</span>
                </div>
                {active.spans.map((span) => (
                  <div className="studio__row studio__row--spans" key={span.id}>
                    <div className="studio__cell-stack">
                      <span className="studio__mono">
                        {span.kind} · {span.name}
                      </span>
                      <code>{span.id}</code>
                      {span.error_type ? (
                        <span className="studio__muted">error: {span.error_type}</span>
                      ) : null}
                    </div>
                    <div className="studio__cell-stack">
                      <span>{span.source}</span>
                      <StudioPill tone={toneForStatus(span.status)}>{span.status}</StudioPill>
                    </div>
                    <span>{formatMs(span.duration_ms)}</span>
                    <div className="studio__cell-stack">
                      <span>{formatDateTime(span.started_at)}</span>
                      <span className="studio__muted">ended {formatDateTime(span.ended_at)}</span>
                    </div>
                    <span className="studio__muted">
                      {Object.keys(span.attributes).length
                        ? Object.entries(span.attributes)
                            .map(([key, value]) => `${key}=${valueText(value)}`)
                            .join(' · ')
                        : '—'}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyState title="This trace has no spans recorded." />
            )}
          </StudioCard>
        </>
      ) : null}

      {!active && !detailBusy && list && traceRows.length ? (
        <StudioCard title="Trace detail">
          <EmptyState title="Select a trace to inspect spans." />
        </StudioCard>
      ) : null}
      {detail?.trace && Object.keys(asRecord(detail.trace)).length ? (
        <details className="studio__details">
          <summary>Raw trace snapshot (allowlisted fields)</summary>
          <KeyValueList data={asRecord(detail.trace)} />
        </details>
      ) : null}
    </div>
  )
}
