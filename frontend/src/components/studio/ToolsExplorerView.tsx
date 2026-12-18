import { getStudioTools } from '../../api/studio'
import type { Tone } from '../../lib/studio'
import { formatDateTime, formatMs, humanizeKey } from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  StudioViewHeader,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

function riskTone(risk: string): Tone {
  const value = risk.toLowerCase()
  if (value === 'read') return 'info'
  if (value === 'write') return 'warn'
  if (value === 'destructive' || value === 'admin' || value === 'high') return 'danger'
  return 'muted'
}

function riskLabel(risk: string): string {
  const value = risk.toLowerCase()
  if (value === 'read') return 'Read-only'
  if (value === 'write') return 'Can change data'
  if (value === 'destructive') return 'Destructive'
  if (value === 'admin') return 'Admin-level'
  if (value === 'high') return 'High risk'
  return humanizeKey(risk || 'Unknown')
}

export default function ToolsExplorerView() {
  const tools = useStudioResource(() => getStudioTools())
  const data = tools.data

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Explore capabilities"
        title="Tools Explorer"
        description="See what the agent can call and what each tool does. Availability reflects the permissions of your account."
        onRefresh={tools.reload}
        busy={tools.busy}
      />

      {tools.error ? (
        <InlineError message={tools.error} onRetry={tools.reload} />
      ) : null}
      {tools.busy && !data ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading the tool catalog…
        </div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="Tool catalog unavailable"
          reason="The platform tool registry is not configured on this runtime."
        />
      ) : null}

      {data && data.available ? (
        <div className="learn-lab">
          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">1</span>
              <div>
                <h3>What the agent can call</h3>
                <p>
                  A tool is a small function the agent can run, such as looking
                  up a document or checking a record. Each card shows what the
                  tool does, how risky it is, and whether you can use it.
                </p>
              </div>
            </header>
            {data.tools.length ? (
              <div className="learn-stack">
                {data.tools.map((tool) => (
                  <article className="learn-upload-card" key={tool.name}>
                    <div className="learn-upload-card__top">
                      <div>
                        <strong>{humanizeKey(tool.name)}</strong>
                        <span className="studio__muted">{tool.description}</span>
                      </div>
                      <div className="learn-upload-card__actions">
                        <StudioPill tone={riskTone(tool.risk)}>
                          {riskLabel(tool.risk)}
                        </StudioPill>
                        <StudioPill tone={tool.requires_approval ? 'warn' : 'muted'}>
                          {tool.requires_approval
                            ? 'Needs your approval'
                            : 'Runs without approval'}
                        </StudioPill>
                        <StudioPill tone={tool.caller_allowed ? 'ok' : 'danger'}>
                          {tool.caller_allowed
                            ? 'Available to you'
                            : 'Not allowed for you'}
                        </StudioPill>
                      </div>
                    </div>
                    <p className="studio__muted">
                      {tool.requires_approval
                        ? 'The agent must ask for approval before running this tool.'
                        : 'The agent can run this tool directly.'}{' '}
                      {tool.caller_allowed
                        ? 'Your permissions allow it.'
                        : 'Your permissions currently block it.'}
                    </p>
                    <details className="studio__details">
                      <summary>Technical details for this tool</summary>
                      <KeyValueList
                        data={{
                          name: tool.name,
                          risk: tool.risk,
                          required_tags: tool.required_tags,
                          requires_approval: tool.requires_approval,
                          caller_allowed: tool.caller_allowed,
                          input_schema: tool.input_schema ?? {},
                        }}
                      />
                    </details>
                  </article>
                ))}
              </div>
            ) : (
              <EmptyState title="No tools are registered on this runtime.">
                The tool catalog is available but contains no tool
                specifications.
              </EmptyState>
            )}
          </section>

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">2</span>
              <div>
                <h3>How access and usage work</h3>
                <p>
                  A tool is shown as available only when your account has the
                  required access. Usage is counted from real agent runs.
                </p>
              </div>
            </header>
            <div className="learn-note learn-note--info">
              <strong>Why some tools may be blocked</strong>
              <p>
                Each tool can declare required access tags and whether it needs
                approval. The catalog checks your account against those rules
                before showing whether you can use a tool.
              </p>
            </div>
            <details className="studio__details">
              <summary>Technical details: access scope and trace usage</summary>
              <div className="learn-stack">
                <KeyValueList
                  data={{
                    principal: data.caller.principal_id,
                    tenant: data.caller.tenant_id,
                    allowed_count: data.caller.allowed_count,
                    tool_count: data.tool_count,
                    approval_required_count:
                      data.approval_required_count ?? null,
                    trace_calls: data.usage.total_calls,
                    traces_inspected: data.usage.trace_count,
                    process_local: data.usage.process_local ?? false,
                    note: data.usage.note || data.note || '',
                  }}
                />
                {Object.keys(data.usage.by_tool).length ? (
                  <div className="studio__table">
                    <div className="studio__row studio__row--head studio__row--tool-usage">
                      <span>Tool</span>
                      <span>Calls</span>
                      <span>Success</span>
                      <span>Failed</span>
                      <span>Blocked</span>
                      <span>Avg duration</span>
                    </div>
                    {Object.entries(data.usage.by_tool).map(([name, usage]) => (
                      <div className="studio__row studio__row--tool-usage" key={name}>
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
                  <p className="studio__muted">
                    No tool activity has been captured yet. Run a chat turn that
                    uses a tool to see usage here.
                  </p>
                )}
                {Object.values(data.usage.by_tool).some(
                  (usage) => usage.last_seen,
                ) ? (
                  <p className="studio__muted">
                    Last activity:{' '}
                    {formatDateTime(
                      Object.values(data.usage.by_tool)
                        .map((usage) => usage.last_seen)
                        .filter(Boolean)
                        .sort()
                        .slice(-1)[0],
                    )}
                  </p>
                ) : null}
              </div>
            </details>
          </section>
        </div>
      ) : null}
    </div>
  )
}
