import { getStudioAnalytics } from '../../api/studio'
import type { StudioAnalyticsResponse } from '../../api/studio'
import {
  formatMs,
  formatPercent,
  formatTokens,
  humanizeKey,
  toneForStatus,
  valueText,
} from '../../lib/studio'
import {
  AdminBoxCard,
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  StudioViewHeader,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

function latencyRows(
  groups: Record<string, Record<string, unknown>>,
): Array<[string, Record<string, unknown>]> {
  return Object.entries(groups).sort(([left], [right]) =>
    left.localeCompare(right),
  )
}

function LatencyTable({
  title,
  groups,
  emptyLabel,
}: {
  title: string
  groups: Record<string, Record<string, unknown>>
  emptyLabel: string
}) {
  const rows = latencyRows(groups)
  return (
    <div className="learn-stack">
      <h4 className="studio__subhead">{title}</h4>
      {rows.length ? (
        <div className="studio__table">
          <div className="studio__row studio__row--head studio__row--latency">
            <span>Name</span>
            <span>Calls</span>
            <span>Avg</span>
            <span>p50</span>
            <span>p95</span>
            <span>Min / max</span>
          </div>
          {rows.map(([name, stats]) => (
            <div className="studio__row studio__row--latency" key={name}>
              <code>{name}</code>
              <span>{valueText(stats.calls)}</span>
              <span>{formatMs(stats.avg_ms)}</span>
              <span>{formatMs(stats.p50_ms)}</span>
              <span>{formatMs(stats.p95_ms)}</span>
              <span>
                {formatMs(stats.min_ms)} / {formatMs(stats.max_ms)}
              </span>
            </div>
          ))}
        </div>
      ) : (
        <p className="studio__muted">{emptyLabel}</p>
      )}
    </div>
  )
}

function CallerDetails({ caller }: { caller: StudioAnalyticsResponse['caller'] }) {
  const durations = caller.duration
  const toolRows = Object.entries(caller.tool_usage).sort(([left], [right]) =>
    left.localeCompare(right),
  )

  return (
    <>
      <details className="studio__details">
        <summary>Technical details: latency and timing</summary>
        <div className="learn-stack">
          <KeyValueList
            data={{
              samples: durations.samples,
              avg_ms: durations.avg_ms,
              p50_ms: durations.p50_ms,
              p95_ms: durations.p95_ms,
              min_ms: durations.min_ms,
              max_ms: durations.max_ms,
            }}
          />
          <LatencyTable
            title="Latency by graph node"
            groups={caller.latency_by_node}
            emptyLabel="No node span timings have been captured yet."
          />
          <LatencyTable
            title="Latency by LLM model"
            groups={caller.latency_by_model}
            emptyLabel="No LLM span timings have been captured yet."
          />
        </div>
      </details>

      <details className="studio__details">
        <summary>Technical details: tokens, calls, and tool usage</summary>
        <div className="learn-stack">
          <KeyValueList
            data={{
              input_tokens: caller.token_totals.input_tokens,
              output_tokens: caller.token_totals.output_tokens,
              total_tokens: caller.token_totals.total_tokens,
              node_count: caller.node_count,
              llm_calls: caller.llm_calls,
              tool_calls: caller.tool_calls,
            }}
          />
          {toolRows.length ? (
            <div className="studio__table">
              <div className="studio__row studio__row--head studio__row--tool-usage">
                <span>Tool</span>
                <span>Calls</span>
                <span>Success</span>
                <span>Failed</span>
                <span>Blocked</span>
                <span>Avg duration</span>
              </div>
              {toolRows.map(([name, stats]) => (
                <div className="studio__row studio__row--tool-usage" key={name}>
                  <code>{name}</code>
                  <span>{valueText(stats.calls)}</span>
                  <span>{valueText(stats.success)}</span>
                  <span>{valueText(stats.failed)}</span>
                  <span>{valueText(stats.blocked)}</span>
                  <span>{formatMs(stats.avg_duration_ms)}</span>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No tool activity captured yet.">
              Run a chat turn that invokes a tool to populate this table.
            </EmptyState>
          )}
        </div>
      </details>
    </>
  )
}

export default function AnalyticsView() {
  const analytics = useStudioResource(() => getStudioAnalytics())
  const data = analytics.data

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="See how it performs"
        title="Cost & Performance Analytics"
        description="Understand how runs are behaving for your account: completion, quality checks, and self-corrections. Detailed latency, tokens, costs, and platform metrics are under technical details."
        onRefresh={analytics.reload}
        busy={analytics.busy}
      />

      {analytics.error ? (
        <InlineError message={analytics.error} onRetry={analytics.reload} />
      ) : null}
      {analytics.busy && !data ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Looking at your recent runs…
        </div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="Analytics unavailable"
          reason={data.reason || 'Analytics could not be computed on this runtime.'}
        />
      ) : null}

      {data && data.available ? (
        <div className="learn-lab">
          <div className="learn-status-grid">
            <article className="learn-status-card learn-status-card--info">
              <header className="learn-status-card__head">
                <strong>Runs observed</strong>
                <StudioPill tone="info">{data.caller.trace_count}</StudioPill>
              </header>
              <p>
                Chat turns traced for your account. Only your own runs are
                included in these numbers.
              </p>
            </article>

            <article
              className={
                data.caller.error_count === 0
                  ? 'learn-status-card learn-status-card--ok'
                  : 'learn-status-card learn-status-card--warn'
              }
            >
              <header className="learn-status-card__head">
                <strong>Completed without errors</strong>
                <StudioPill tone={data.caller.error_count === 0 ? 'ok' : 'warn'}>
                  {formatPercent(1 - data.caller.error_rate, 1)}
                </StudioPill>
              </header>
              <p>
                {data.caller.error_count === 0
                  ? 'No errors were recorded in your runs.'
                  : `${data.caller.error_count} error(s) were recorded in your runs.`}
              </p>
            </article>

            <article className="learn-status-card learn-status-card--ok">
              <header className="learn-status-card__head">
                <strong>Answers checked</strong>
                <StudioPill tone="ok">{data.caller.evaluations.verified}</StudioPill>
              </header>
              <p>
                {data.caller.evaluations.verified} checked,{' '}
                {data.caller.evaluations.failed} needing review,{' '}
                {data.caller.evaluations.awaiting_approval} awaiting approval.
              </p>
            </article>

            <article className="learn-status-card learn-status-card--muted">
              <header className="learn-status-card__head">
                <strong>Self-corrections</strong>
                <StudioPill tone="muted">{data.caller.corrections}</StudioPill>
              </header>
              <p>
                Times the agent tried again to improve or fix an answer before
                finishing.
              </p>
            </article>
          </div>

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">1</span>
              <div>
                <h3>Quality signals</h3>
                <p>
                  How your runs ended and what problems, if any, were reported.
                </p>
              </div>
            </header>
            <div className="learn-grid learn-grid--two">
              <div className="learn-stack">
                <p className="learn-kicker">Run outcomes</p>
                {Object.keys(data.caller.statuses).length ? (
                  <div className="studio__list">
                    {Object.entries(data.caller.statuses)
                      .sort((left, right) => right[1] - left[1])
                      .map(([status, count]) => (
                        <div
                          className="studio__list-item studio__row-between"
                          key={status}
                        >
                          <StudioPill tone={toneForStatus(status)}>
                            {humanizeKey(status)}
                          </StudioPill>
                          <strong>{count}</strong>
                        </div>
                      ))}
                  </div>
                ) : (
                  <EmptyState title="No run outcomes recorded yet." />
                )}
              </div>
              <div className="learn-stack">
                <p className="learn-kicker">Problems reported</p>
                {Object.keys(data.caller.errors_by_type).length ? (
                  <div className="studio__list">
                    {Object.entries(data.caller.errors_by_type)
                      .sort((left, right) => right[1] - left[1])
                      .map(([name, count]) => (
                        <div
                          className="studio__list-item studio__row-between"
                          key={name}
                        >
                          <span>{humanizeKey(name)}</span>
                          <StudioPill tone="danger">{count}</StudioPill>
                        </div>
                      ))}
                  </div>
                ) : (
                  <EmptyState title="No problems recorded.">
                    None of your traced runs reported an error.
                  </EmptyState>
                )}
              </div>
            </div>
          </section>

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">2</span>
              <div>
                <h3>Usage, latency, cost, and platform metrics</h3>
                <p>
                  Detailed timings, token counts, tool usage, trace storage,
                  cost ledgers, and platform metrics are technical records.
                  Open them when you want to dig in.
                </p>
              </div>
            </header>

            <CallerDetails caller={data.caller} />

            <details className="studio__details">
              <summary>Technical details: scope, trace store, and telemetry</summary>
              <div className="learn-stack">
                <KeyValueList
                  data={{
                    note: data.note,
                    scope: data.scope,
                    is_admin: data.is_admin,
                    process_local: data.process_local,
                    token_total: formatTokens(data.caller.token_totals.total_tokens),
                  }}
                />
                <KeyValueList data={data.trace_store} />
                <KeyValueList data={data.telemetry} />
              </div>
            </details>

            <details className="studio__details">
              <summary>
                Technical details: platform usage, costs, cache, budget, and
                metrics
              </summary>
              <div className="learn-grid learn-grid--two">
                <AdminBoxCard
                  title="Platform usage"
                  box={data.platform_usage}
                  note="Process-wide model usage ledger; administrator-only."
                />
                <AdminBoxCard
                  title="Platform costs"
                  box={data.platform_costs}
                  note="Process-wide cost tracker summary; administrator-only."
                />
                <AdminBoxCard
                  title="LLM cache and budget"
                  box={data.platform_llm}
                  note="Executor cache, budget, routing, and safe optimization state; administrator-only."
                />
                <AdminBoxCard
                  title="Platform metrics and jobs"
                  box={data.platform_metrics}
                  note="Prometheus metrics snapshot and tenant job summary; administrator-only."
                />
              </div>
            </details>
          </section>
        </div>
      ) : null}
    </div>
  )
}
