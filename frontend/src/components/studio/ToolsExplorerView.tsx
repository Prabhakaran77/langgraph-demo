import { getStudioTools } from '../../api/studio'
import type { Tone } from '../../lib/studio'
import { formatDateTime, formatMs } from '../../lib/studio'
import { EmptyState, StudioCard, StudioPill, StudioStat, StudioViewHeader, TagList, UnavailableNotice } from './StudioUi'
import { useStudioResource } from './useStudioResource'

function riskTone(risk: string): Tone {
  const value = risk.toLowerCase()
  if (value === 'read') return 'info'
  if (value === 'write') return 'warn'
  if (value === 'destructive' || value === 'admin' || value === 'high') return 'danger'
  return 'muted'
}

export default function ToolsExplorerView() {
  const tools = useStudioResource(() => getStudioTools())
  const data = tools.data

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Module 03"
        title="Tools Explorer"
        description="Live tool registry entries with ACL permissions for this caller and usage derived from access-scoped traces."
        onRefresh={tools.reload}
        busy={tools.busy}
      />

      {tools.error ? (
        <div className="studio__error" role="alert">{tools.error}</div>
      ) : null}
      {tools.busy && !data ? (
        <div className="studio__loading"><span className="spinner" aria-hidden="true" />Loading tool registry…</div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="Tool registry unavailable"
          reason={data.reason || 'Platform tool registry is not configured on this runtime.'}
        />
      ) : null}

      {data ? (
        <>
          <div className="studio__stats">
            <StudioStat label="Registered tools" value={data.tool_count} />
            <StudioStat label="Allowed for caller" value={data.caller.allowed_count} />
            <StudioStat
              label="Approval required"
              value={
                data.approval_required_count ??
                data.tools.filter((tool) => tool.requires_approval).length
              }
            />
            <StudioStat label="Trace tool calls" value={data.usage.total_calls} />
            <StudioStat label="Traces inspected" value={data.usage.trace_count} />
          </div>

          <StudioCard
            title="Caller scope"
            subtitle="Access context enforced by the registry for this request."
          >
            <dl className="studio__kv">
              <div className="studio__kv-row"><dt>Principal</dt><dd>{data.caller.principal_id}</dd></div>
              <div className="studio__kv-row"><dt>Tenant</dt><dd>{data.caller.tenant_id}</dd></div>
              <div className="studio__kv-row"><dt>Principal allowed</dt><dd>{data.caller.allowed_count} of {data.tool_count}</dd></div>
            </dl>
          </StudioCard>

          <StudioCard
            title="Tool registry"
            subtitle={data.note || 'Registry metadata with caller permission checks.'}
            wide
          >
            {data.tools.length ? (
              <div className="studio__table studio__table--tools">
                <div className="studio__row studio__row--head studio__row--tools">
                  <span>Tool</span>
                  <span>Risk</span>
                  <span>ACL tags</span>
                  <span>Approval</span>
                  <span>Caller</span>
                  <span>Trace usage</span>
                </div>
                {data.tools.map((tool) => (
                  <div className="studio__row studio__row--tools" key={tool.name}>
                    <div className="studio__cell-stack">
                      <strong>{tool.name}</strong>
                      <span className="studio__muted">{tool.description}</span>
                      {tool.input_schema && Object.keys(tool.input_schema).length ? (
                        <details className="studio__details">
                          <summary>Input schema</summary>
                          <pre className="studio__code-block">{JSON.stringify(tool.input_schema, null, 2)}</pre>
                        </details>
                      ) : null}
                    </div>
                    <span><StudioPill tone={riskTone(tool.risk)}>{tool.risk}</StudioPill></span>
                    <span><TagList values={tool.required_tags} emptyLabel="Any" /></span>
                    <span>
                      <StudioPill tone={tool.requires_approval ? 'warn' : 'muted'}>
                        {tool.requires_approval ? 'Required' : 'No'}
                      </StudioPill>
                    </span>
                    <span>
                      <StudioPill tone={tool.caller_allowed ? 'ok' : 'danger'}>
                        {tool.caller_allowed ? 'Allowed' : 'Denied'}
                      </StudioPill>
                    </span>
                    <div className="studio__cell-stack">
                      <span className="studio__mono">
                        {tool.usage.calls} calls · {tool.usage.success} ok · {tool.usage.failed} failed · {tool.usage.blocked} blocked
                      </span>
                      <span className="studio__muted">
                        avg {formatMs(tool.usage.avg_duration_ms)} · {tool.usage.last_seen ? formatDateTime(tool.usage.last_seen) : 'no trace usage yet'}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyState title="No tools are registered on this runtime.">
                Registry inspection is available but contains no tool specifications.
              </EmptyState>
            )}
          </StudioCard>

          <StudioCard
            title="Trace-derived usage"
            subtitle="Derived only from this process's access-scoped traces."
            wide
          >
            {Object.keys(data.usage.by_tool).length ? (
              <div className="studio__table">
                <div className="studio__row studio__row--head studio__row--usage">
                  <span>Tool</span>
                  <span>Calls</span>
                  <span>Success</span>
                  <span>Failed</span>
                  <span>Blocked</span>
                  <span>Avg duration</span>
                </div>
                {Object.entries(data.usage.by_tool).map(([name, usage]) => (
                  <div className="studio__row studio__row--usage" key={name}>
                    <code>{name}</code>
                    <span>{usage.calls}</span>
                    <span>{usage.success}</span>
                    <span>{usage.failed}</span>
                    <span>{usage.blocked}</span>
                    <span>{formatMs(usage.avg_duration_ms)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="studio__muted">No tool spans have been captured yet. Run a chat turn to populate usage.</p>
            )}
            <p className="studio__muted">
              {data.usage.process_local ? 'Process-local usage store. ' : ''}
              {data.usage.note || ''}
            </p>
          </StudioCard>
        </>
      ) : null}
    </div>
  )
}
