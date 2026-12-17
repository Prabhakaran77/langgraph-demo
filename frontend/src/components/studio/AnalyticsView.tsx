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
  StudioCard,
  StudioPill,
  StudioStat,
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
    <StudioCard title={title} wide>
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
    </StudioCard>
  )
}

function CallerPanels({ caller }: { caller: StudioAnalyticsResponse['caller'] }) {
  const durations = caller.duration
  const toolRows = Object.entries(caller.tool_usage).sort(([left], [right]) =>
    left.localeCompare(right),
  )
  const errorRows = Object.entries(caller.errors_by_type).sort(
    (left, right) => right[1] - left[1],
  )
  return (
    <>
      <div className="studio__stats">
        <StudioStat label="Traces" value={caller.trace_count} />
        <StudioStat
          label="Errors"
          value={caller.error_count}
          hint={`error rate ${formatPercent(caller.error_rate, 1)}`}
        />
        <StudioStat
          label="Duration avg"
          value={formatMs(durations.avg_ms)}
          hint={`${durations.samples} sample(s)`}
        />
        <StudioStat label="p50" value={formatMs(durations.p50_ms)} />
        <StudioStat label="p95" value={formatMs(durations.p95_ms)} />
        <StudioStat
          label="Min / max"
          value={`${formatMs(durations.min_ms)} / ${formatMs(durations.max_ms)}`}
        />
        <StudioStat
          label="Tokens"
          value={formatTokens(caller.token_totals.total_tokens)}
          hint={`in ${formatTokens(caller.token_totals.input_tokens)} · out ${formatTokens(caller.token_totals.output_tokens)}`}
        />
        <StudioStat label="Nodes" value={caller.node_count} />
        <StudioStat label="LLM calls" value={caller.llm_calls} />
        <StudioStat label="Tool calls" value={caller.tool_calls} />
        <StudioStat
          label="Verified"
          value={caller.evaluations.verified}
          hint={`failed ${caller.evaluations.failed} · approvals ${caller.evaluations.awaiting_approval}`}
        />
        <StudioStat label="Corrections" value={caller.corrections} />
      </div>

      <div className="studio__grid studio__grid--two">
        <StudioCard title="Trace statuses" subtitle="Distribution of terminal trace statuses.">
          {Object.keys(caller.statuses).length ? (
            <div className="studio__list">
              {Object.entries(caller.statuses)
                .sort((left, right) => right[1] - left[1])
                .map(([status, count]) => (
                  <div className="studio__list-item studio__row-between" key={status}>
                    <StudioPill tone={toneForStatus(status)}>{status}</StudioPill>
                    <strong>{count}</strong>
                  </div>
                ))}
            </div>
          ) : (
            <EmptyState title="No trace statuses recorded yet." />
          )}
        </StudioCard>

        <StudioCard title="Errors by type" subtitle="Sanitized error types only.">
          {errorRows.length ? (
            <div className="studio__list">
              {errorRows.map(([name, count]) => (
                <div className="studio__list-item studio__row-between" key={name}>
                  <span>{humanizeKey(name)}</span>
                  <StudioPill tone="danger">{count}</StudioPill>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No trace errors recorded." />
          )}
        </StudioCard>
      </div>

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

      <StudioCard
        title="Tool usage"
        subtitle="Derived from tool spans in this caller's traces."
        wide
      >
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
          <EmptyState title="No tool spans captured yet.">
            Run a chat turn that invokes a tool to populate this table.
          </EmptyState>
        )}
      </StudioCard>
    </>
  )
}

export default function AnalyticsView() {
  const analytics = useStudioResource(() => getStudioAnalytics())
  const data = analytics.data

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Module 10"
        title="Cost & Performance Analytics"
        description="Caller trace latency, errors, tokens, and tool usage plus administrator-only process-wide platform usage, cost, cache, budget, and Prometheus snapshot data."
        onRefresh={analytics.reload}
        busy={analytics.busy}
      />

      {analytics.error ? (
        <InlineError message={analytics.error} onRetry={analytics.reload} />
      ) : null}
      {analytics.busy && !data ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Computing analytics from caller traces…
        </div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="Analytics unavailable"
          reason={data.reason || 'Analytics could not be computed on this runtime.'}
        />
      ) : null}

      {data ? (
        <>
          <StudioCard
            title="Analytics scope"
            subtitle={data.note}
          >
            <div className="studio__checks">
              <StudioPill tone="info">scope: {data.scope}</StudioPill>
              <StudioPill tone={data.is_admin ? 'ok' : 'muted'}>
                {data.is_admin ? 'Administrator' : 'Authenticated caller'}
              </StudioPill>
              <StudioPill tone={data.process_local ? 'warn' : 'ok'}>
                {data.process_local ? 'Process-local traces' : 'Durable traces'}
              </StudioPill>
            </div>
            <KeyValueList data={data.trace_store} />
          </StudioCard>

          <CallerPanels caller={data.caller} />

          <div className="studio__grid studio__grid--two">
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

          <StudioCard
            title="Telemetry status"
            subtitle="Prometheus/OpenTelemetry exporter configuration on this process."
          >
            <KeyValueList data={data.telemetry} />
          </StudioCard>
        </>
      ) : null}
    </div>
  )
}
