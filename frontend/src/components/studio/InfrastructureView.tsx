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
  StudioCard,
  StudioPill,
  StudioStat,
  StudioViewHeader,
  TagList,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

export default function InfrastructureView() {
  const infra = useStudioResource(() => getStudioInfrastructure())
  const data = infra.data

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Module 09"
        title="Infrastructure & Deployment"
        description="Runtime health, deployment topology, checkpoint and telemetry status, MCP federation, and local deployment artifact inventory."
        onRefresh={infra.reload}
        busy={infra.busy}
      />

      {infra.error ? <InlineError message={infra.error} onRetry={infra.reload} /> : null}
      {infra.busy && !data ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Inspecting runtime infrastructure…
        </div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="Infrastructure inspection unavailable"
          reason={data.reason || 'Runtime inspection is not available.'}
        />
      ) : null}

      {data ? (
        <>
          <div className="studio__stats">
            <StudioStat label="Environment" value={data.runtime.environment || '—'} />
            <StudioStat label="Model" value={data.runtime.model || '—'} />
            <StudioStat
              label="Platform services"
              value={
                <StudioPill tone={data.runtime.platform_available ? 'ok' : 'warn'}>
                  {data.runtime.platform_available ? 'Available' : 'Unavailable'}
                </StudioPill>
              }
            />
            <StudioStat
              label="Self-correction demo"
              value={
                <StudioPill tone={data.runtime.demo_available ? 'ok' : 'muted'}>
                  {data.runtime.demo_available ? 'Available' : 'Unavailable'}
                </StudioPill>
              }
            />
            <StudioStat
              label="Tracing enabled"
              value={
                <StudioPill tone={data.runtime.tracing_enabled ? 'ok' : 'muted'}>
                  {data.runtime.tracing_enabled ? 'Yes' : 'No'}
                </StudioPill>
              }
            />
            <StudioStat
              label="Max corrections"
              value={data.runtime.max_correction_attempts}
            />
            <StudioStat
              label="Access"
              value={data.is_admin ? 'Administrator' : 'Authenticated caller'}
            />
          </div>

          <div className="studio__grid studio__grid--two">
            <StudioCard title="Runtime" subtitle="Process facts scanned at request time.">
              <KeyValueList data={data.runtime as unknown as Record<string, unknown>} />
            </StudioCard>
            <StudioCard title="Topology" subtitle="Configured stores and agent wiring.">
              <KeyValueList data={data.topology} />
            </StudioCard>
            <StudioCard title="Checkpoint backend" subtitle="LangGraph checkpointer health.">
              {data.checkpoint?.enabled ? (
                <KeyValueList data={data.checkpoint} />
              ) : (
                <>
                  <KeyValueList data={data.checkpoint} />
                  <UnavailableNotice reason="No durable checkpointer is configured on this runtime." />
                </>
              )}
            </StudioCard>
            <StudioCard title="Telemetry" subtitle="OpenTelemetry / Prometheus status from this process.">
              <KeyValueList data={data.telemetry} />
            </StudioCard>
            <StudioCard title="LangSmith tracing" subtitle="Optional export status; no network calls are made here.">
              <KeyValueList data={data.langsmith} />
              {!data.langsmith.enabled ? (
                <UnavailableNotice reason="LangSmith tracing is disabled or missing credentials." />
              ) : null}
            </StudioCard>
            <StudioCard title="Studio trace store" subtitle="Process-local bounded execution trace storage.">
              <KeyValueList data={data.traces} />
            </StudioCard>
          </div>

          <div className="studio__grid studio__grid--two">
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

          <StudioCard
            title="Deployment artifacts"
            subtitle={`${data.artifacts.existing_count} of ${data.artifacts.total_count} expected repository artifacts present; metadata only.`}
            wide
          >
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
          </StudioCard>

          {data.note ? <p className="studio__muted">{data.note}</p> : null}
        </>
      ) : null}
    </div>
  )
}
