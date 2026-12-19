import { getStudioInfrastructure } from '../../api/studio'
import {
  asRecord,
  formatBytes,
  formatDateTime,
  valueText,
} from '../../lib/studio'
import {
  AdminBoxCard,
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  StudioViewHeader,
  TagList,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

export default function InfrastructureView() {
  const infra = useStudioResource(() => getStudioInfrastructure())
  const data = infra.data
  const checkpointEnabled = Boolean(data?.checkpoint?.enabled)
  const langsmithEnabled = Boolean(data?.langsmith?.enabled)

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="What keeps it running"
        title="Infrastructure & Deployment"
        description="A plain-language check of what is switched on in this runtime. Open the technical details when you want configuration facts."
        onRefresh={infra.reload}
        busy={infra.busy}
      />

      {infra.error ? (
        <InlineError message={infra.error} onRetry={infra.reload} />
      ) : null}
      {infra.busy && !data ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Checking the runtime…
        </div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="Infrastructure inspection unavailable"
          reason={data.reason || 'Runtime inspection is not available.'}
        />
      ) : null}

      {data && data.available ? (
        <div className="learn-lab">
          <div className="learn-status-grid">
            <article
              className={
                data.runtime.platform_available
                  ? 'learn-status-card learn-status-card--ok'
                  : 'learn-status-card learn-status-card--warn'
              }
            >
              <header className="learn-status-card__head">
                <strong>Platform services</strong>
                <StudioPill
                  tone={data.runtime.platform_available ? 'ok' : 'warn'}
                >
                  {data.runtime.platform_available ? 'Running' : 'Unavailable'}
                </StudioPill>
              </header>
              <p>
                {data.runtime.platform_available
                  ? 'The shared platform services are available for this runtime.'
                  : 'The shared platform services are not available on this runtime.'}
              </p>
            </article>

            <article
              className={
                data.runtime.demo_available
                  ? 'learn-status-card learn-status-card--info'
                  : 'learn-status-card learn-status-card--muted'
              }
            >
              <header className="learn-status-card__head">
                <strong>Self-correction demo</strong>
                <StudioPill tone={data.runtime.demo_available ? 'info' : 'muted'}>
                  {data.runtime.demo_available ? 'Available' : 'Unavailable'}
                </StudioPill>
              </header>
              <p>
                {data.runtime.demo_available
                  ? 'The guided self-correction demo can run on this runtime.'
                  : 'The guided self-correction demo is not enabled here.'}
              </p>
            </article>

            <article
              className={
                data.runtime.tracing_enabled
                  ? 'learn-status-card learn-status-card--ok'
                  : 'learn-status-card learn-status-card--muted'
              }
            >
              <header className="learn-status-card__head">
                <strong>Execution tracing</strong>
                <StudioPill tone={data.runtime.tracing_enabled ? 'ok' : 'muted'}>
                  {data.runtime.tracing_enabled ? 'On' : 'Off'}
                </StudioPill>
              </header>
              <p>
                {data.runtime.tracing_enabled
                  ? 'Chat runs are recorded so you can inspect their steps in Execution Tracing.'
                  : 'Execution traces are switched off on this runtime.'}
              </p>
            </article>

            <article
              className={
                checkpointEnabled
                  ? 'learn-status-card learn-status-card--ok'
                  : 'learn-status-card learn-status-card--warn'
              }
            >
              <header className="learn-status-card__head">
                <strong>Saved progress</strong>
                <StudioPill tone={checkpointEnabled ? 'ok' : 'warn'}>
                  {checkpointEnabled ? 'On' : 'Not configured'}
                </StudioPill>
              </header>
              <p>
                {checkpointEnabled
                  ? 'Conversations can save checkpoints and resume later.'
                  : 'No durable checkpointer is configured. Conversations may not survive a restart.'}
              </p>
            </article>

            <article
              className={
                langsmithEnabled
                  ? 'learn-status-card learn-status-card--info'
                  : 'learn-status-card learn-status-card--muted'
              }
            >
              <header className="learn-status-card__head">
                <strong>External trace export</strong>
                <StudioPill tone={langsmithEnabled ? 'info' : 'muted'}>
                  {langsmithEnabled ? 'On' : 'Off'}
                </StudioPill>
              </header>
              <p>
                {langsmithEnabled
                  ? 'Run traces can also be exported to LangSmith.'
                  : 'Traces stay local; LangSmith export is disabled or missing credentials.'}
              </p>
            </article>
          </div>

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">1</span>
              <div>
                <h3>Technical configuration</h3>
                <p>
                  Environment, model names, topology, exporter settings, and
                  trace storage details all live here so the main view stays
                  readable.
                </p>
              </div>
            </header>

            <details className="studio__details">
              <summary>Technical details: runtime and topology</summary>
              <div className="learn-stack">
                <KeyValueList data={data.runtime as unknown as Record<string, unknown>} />
                <KeyValueList data={data.topology} />
              </div>
            </details>

            <details className="studio__details">
              <summary>
                Technical details: checkpoints, telemetry, tracing, and export
              </summary>
              <div className="learn-stack">
                <h4 className="studio__subhead">Checkpoint backend</h4>
                <KeyValueList data={data.checkpoint} />
                {!checkpointEnabled ? (
                  <UnavailableNotice reason="No durable checkpointer is configured on this runtime." />
                ) : null}
                <h4 className="studio__subhead">Telemetry</h4>
                <KeyValueList data={data.telemetry} />
                <h4 className="studio__subhead">LangSmith tracing</h4>
                <KeyValueList data={data.langsmith} />
                <h4 className="studio__subhead">Studio trace store</h4>
                <KeyValueList data={data.traces} />
              </div>
            </details>

            <details className="studio__details">
              <summary>Technical details: deployment files</summary>
              <p className="studio__muted">
                {data.artifacts.existing_count} of {data.artifacts.total_count}{' '}
                expected repository files are present. Metadata only.
              </p>
              {data.artifacts.items.length ? (
                <div className="studio__table">
                  <div className="studio__row studio__row--head studio__row--artifacts">
                    <span>Path</span>
                    <span>Present</span>
                    <span>Kind</span>
                    <span>Size</span>
                    <span>Modified</span>
                  </div>
                  {data.artifacts.items.map((item) => (
                    <div className="studio__row studio__row--artifacts" key={item.path}>
                      <code>{item.path}</code>
                      <span>
                        <StudioPill tone={item.exists ? 'ok' : 'warn'}>
                          {item.exists ? 'Present' : 'Missing'}
                        </StudioPill>
                      </span>
                      <span>{valueText(item.kind)}</span>
                      <span>{formatBytes(item.size_bytes)}</span>
                      <span>{formatDateTime(item.modified_at)}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <EmptyState title="No deployment artifact paths configured." />
              )}
              {data.artifacts.note ? (
                <p className="studio__muted">{data.artifacts.note}</p>
              ) : null}
            </details>

            <details className="studio__details">
              <summary>
                Technical details: background jobs and MCP federation
              </summary>
              <div className="learn-stack">
                <AdminBoxCard
                  title="Background jobs and worker"
                  box={data.jobs}
                  note="Job kinds, worker state, and tenant summary; administrator-only."
                >
                  {Array.isArray(data.jobs.kinds) ? (
                    <>
                      <h4 className="studio__subhead">Job kinds</h4>
                      <TagList values={data.jobs.kinds as string[]} />
                    </>
                  ) : null}
                  {data.jobs.worker && typeof data.jobs.worker === 'object' ? (
                    <>
                      <h4 className="studio__subhead">Worker status</h4>
                      <KeyValueList data={asRecord(data.jobs.worker)} />
                    </>
                  ) : null}
                  {data.jobs.summary && typeof data.jobs.summary === 'object' ? (
                    <>
                      <h4 className="studio__subhead">Job summary</h4>
                      <KeyValueList data={asRecord(data.jobs.summary)} />
                    </>
                  ) : null}
                </AdminBoxCard>

                <AdminBoxCard
                  title="MCP federation"
                  box={data.mcp}
                  note="Model Context Protocol federation status."
                >
                  {data.mcp.status ? (
                    <KeyValueList data={asRecord(data.mcp.status)} />
                  ) : (
                    <p className="studio__muted">No MCP status returned.</p>
                  )}
                </AdminBoxCard>
              </div>
            </details>

            <details className="studio__details">
              <summary>Technical details: inspection notes</summary>
              <KeyValueList
                data={{
                  is_admin: data.is_admin,
                  note: data.note || '',
                }}
              />
            </details>
          </section>
        </div>
      ) : null}
    </div>
  )
}
