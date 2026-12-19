import { useState } from 'react'

import { getStudioTrace, listStudioTraces } from '../../api/studio'
import type { StudioTraceDetailResponse } from '../../api/studio'
import {
  asRecord,
  formatNumber,
  humanizeKey,
  toneForStatus,
} from '../../lib/studio'
import type { Tone } from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  StudioViewHeader,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

function errorText(caught: unknown, fallback: string): string {
  return caught instanceof Error ? caught.message : fallback
}

function traceStatusLabel(status: string): string {
  switch (status.toLowerCase()) {
    case 'success':
    case 'completed':
    case 'ok':
      return 'Completed'
    case 'failed':
    case 'error':
      return 'Failed'
    case 'pending':
    case 'awaiting_approval':
      return 'Waiting for approval'
    default:
      return humanizeKey(status || 'Unknown')
  }
}

function verificationLabel(verification: string | null): {
  label: string
  tone: Tone
} {
  if (!verification || verification === 'none') {
    return { label: 'Not checked', tone: 'muted' }
  }
  const value = verification.toLowerCase()
  if (value === 'verified' || value === 'passed' || value === 'pass') {
    return { label: 'Checked', tone: 'ok' }
  }
  if (value === 'failed' || value === 'unverified') {
    return { label: 'Needs review', tone: 'warn' }
  }
  return { label: humanizeKey(verification), tone: 'muted' }
}

function spanKindLabel(kind: string): string {
  switch (kind.toLowerCase()) {
    case 'llm':
      return 'Model call'
    case 'tool':
      return 'Tool call'
    case 'node':
      return 'Agent step'
    default:
      return humanizeKey(kind || 'Step')
  }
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
  const activeVerification = active
    ? verificationLabel(active.verification)
    : null

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Look behind a run"
        title="Execution Tracing & Debugging"
        description="Open a past chat turn to see the steps that actually ran. Traces show step names, status, and timing — never your prompts or messages."
        onRefresh={refresh}
        busy={traces.busy || detailBusy}
      />

      {traces.error ? (
        <InlineError message={traces.error} onRetry={traces.reload} />
      ) : null}
      {traces.busy && !list ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading your recent runs…
        </div>
      ) : null}

      {list && !list.available ? (
        <UnavailableNotice
          title="Trace history unavailable"
          reason="Execution traces are not available on this runtime."
        />
      ) : null}

      {list && list.available ? (
        <div className="learn-lab">
          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">1</span>
              <div>
                <h3>Recent chat runs</h3>
                <p>
                  Each card is one chat turn from your account. Pick one to
                  follow the real steps it took.
                </p>
              </div>
            </header>
            {traceRows.length ? (
              <div className="learn-stack">
                {traceRows.map((trace, index) => {
                  const verification = verificationLabel(trace.verification)
                  const isActive = selectedId === trace.trace_id
                  return (
                    <article
                      className={
                        isActive
                          ? 'learn-upload-card learn-upload-card--active'
                          : 'learn-upload-card'
                      }
                      key={trace.trace_id}
                    >
                      <div className="learn-upload-card__top">
                        <div>
                          <strong>Chat turn {index + 1}</strong>
                          <span className="studio__muted">
                            {trace.error_type
                              ? `Stopped with ${humanizeKey(trace.error_type)}`
                              : trace.approval_required
                                ? 'Asked for approval before continuing'
                                : 'Ran to completion'}
                          </span>
                        </div>
                        <div className="learn-upload-card__actions">
                          <StudioPill tone={toneForStatus(trace.status)}>
                            {traceStatusLabel(trace.status)}
                          </StudioPill>
                          <StudioPill tone={verification.tone}>
                            {verification.label}
                          </StudioPill>
                          {trace.approval_required ? (
                            <StudioPill tone="warn">Approval</StudioPill>
                          ) : null}
                          <button
                            type="button"
                            className="studio__button studio__button--ghost studio__button--small"
                            onClick={() => void openTrace(trace.trace_id)}
                            disabled={detailBusy}
                          >
                            {isActive ? 'Reload' : 'Open'}
                          </button>
                        </div>
                      </div>
                      <details className="studio__details">
                        <summary>Technical details for this run</summary>
                        <KeyValueList
                          data={{
                            trace_id: trace.trace_id,
                            request_id: trace.request_id,
                            turn_id: trace.turn_id,
                            session_id: trace.session_id || '',
                            surface: trace.surface,
                            model: trace.model || '',
                            status: trace.status,
                            started_at: trace.started_at,
                            finished_at: trace.finished_at || '',
                            duration_ms: trace.duration_ms,
                            node_count: trace.node_count,
                            llm_calls: trace.llm_calls,
                            tool_calls: trace.tool_calls,
                            span_count: trace.span_count,
                            tokens: trace.token_totals,
                            verification: trace.verification || '',
                            score: trace.score,
                            best_score: trace.best_score,
                            threshold: trace.threshold,
                            execution_status: trace.execution_status || '',
                            correction_attempts: trace.correction_attempts,
                            citations: trace.citations,
                            approval_required: trace.approval_required,
                            error_type: trace.error_type || '',
                            process_local: trace.process_local ?? list.process_local,
                          }}
                        />
                      </details>
                    </article>
                  )
                })}
              </div>
            ) : (
              <EmptyState title="No runs recorded for your account yet.">
                Send a chat message, then refresh this page to see its trace.
              </EmptyState>
            )}
            <details className="studio__details">
              <summary>Technical details: trace store and scope</summary>
              <KeyValueList
                data={{
                  store,
                  count: list.count,
                  limit: list.limit,
                  process_local: list.process_local,
                  scope: list.scope,
                  note: list.note,
                }}
              />
            </details>
          </section>

          {detailError ? <InlineError message={detailError} /> : null}
          {detailBusy ? (
            <div className="studio__loading">
              <span className="spinner" aria-hidden="true" />
              Loading the steps of this run…
            </div>
          ) : null}

          {active && activeVerification ? (
            <>
              <section className="learn-panel">
                <header className="learn-panel__head">
                  <span className="learn-step-badge">2</span>
                  <div>
                    <h3>What happened in this run</h3>
                    <p>
                      A summary of the run and the steps it took, in order. Open
                      any step to see its technical fields.
                    </p>
                  </div>
                </header>
                <dl className="learn-facts">
                  <div>
                    <dt>Status</dt>
                    <dd>
                      <StudioPill tone={toneForStatus(active.status)}>
                        {traceStatusLabel(active.status)}
                      </StudioPill>
                    </dd>
                  </div>
                  <div>
                    <dt>Answer check</dt>
                    <dd>
                      <StudioPill tone={activeVerification.tone}>
                        {activeVerification.label}
                      </StudioPill>
                    </dd>
                  </div>
                  <div>
                    <dt>Approval needed</dt>
                    <dd>
                      <StudioPill
                        tone={active.approval_required ? 'warn' : 'muted'}
                      >
                        {active.approval_required ? 'Yes' : 'No'}
                      </StudioPill>
                    </dd>
                  </div>
                  <div>
                    <dt>Corrections</dt>
                    <dd>{active.correction_attempts}</dd>
                  </div>
                  <div>
                    <dt>Citations</dt>
                    <dd>{formatNumber(active.citations)}</dd>
                  </div>
                  <div>
                    <dt>Steps recorded</dt>
                    <dd>{active.span_count}</dd>
                  </div>
                </dl>
                {active.error_type ? (
                  <div className="learn-note learn-note--warn">
                    <strong>This run reported a problem</strong>
                    <p>{humanizeKey(active.error_type)}</p>
                  </div>
                ) : null}
                <details className="studio__details">
                  <summary>Technical details for this run</summary>
                  <KeyValueList
                    data={{
                      trace_id: active.trace_id,
                      request_id: active.request_id,
                      turn_id: active.turn_id,
                      session_id: active.session_id || '',
                      surface: active.surface,
                      model: active.model || '',
                      status: active.status,
                      verification: active.verification || '',
                      score: active.score,
                      best_score: active.best_score,
                      threshold: active.threshold,
                      execution_status: active.execution_status || '',
                      duration_ms: active.duration_ms,
                      started_at: active.started_at,
                      finished_at: active.finished_at || '',
                      tokens: active.token_totals,
                      error_type: active.error_type || '',
                      scope: detail?.scope || '',
                      process_local: detail?.process_local ?? false,
                    }}
                  />
                </details>
              </section>

              <section className="learn-panel">
                <header className="learn-panel__head">
                  <span className="learn-step-badge">3</span>
                  <div>
                    <h3>Steps in order</h3>
                    <p>
                      Every box is a real step captured while the agent ran. The
                      order matches when each step ran.
                    </p>
                  </div>
                </header>
                {active.spans.length ? (
                  <div className="learn-stack">
                    {active.spans.map((span, index) => (
                      <article className="learn-upload-card" key={span.id}>
                        <div className="learn-upload-card__top">
                          <div>
                            <strong>
                              {index + 1}. {spanKindLabel(span.kind)} ·{' '}
                              {humanizeKey(span.name)}
                            </strong>
                            <span className="studio__muted">
                              {span.error_type
                                ? `Reported ${humanizeKey(span.error_type)}`
                                : 'Finished without reporting an error'}
                            </span>
                          </div>
                          <div className="learn-upload-card__actions">
                            <StudioPill tone={toneForStatus(span.status)}>
                              {traceStatusLabel(span.status)}
                            </StudioPill>
                          </div>
                        </div>
                        <details className="studio__details">
                          <summary>Technical details for this step</summary>
                          <KeyValueList
                            data={{
                              id: span.id,
                              kind: span.kind,
                              name: span.name,
                              source: span.source,
                              status: span.status,
                              started_at: span.started_at,
                              ended_at: span.ended_at || '',
                              duration_ms: span.duration_ms,
                              error_type: span.error_type || '',
                              attributes: span.attributes,
                            }}
                          />
                        </details>
                      </article>
                    ))}
                  </div>
                ) : (
                  <EmptyState title="This run has no steps recorded." />
                )}
              </section>

              <details className="studio__details">
                <summary>Raw trace snapshot (allowlisted fields)</summary>
                <KeyValueList data={asRecord(active)} />
              </details>
            </>
          ) : null}

          {!active && !detailBusy && list && traceRows.length ? (
            <section className="learn-panel">
              <EmptyState title="Select a run to inspect its steps." />
            </section>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
