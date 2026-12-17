import { getStudioLlm } from '../../api/studio'
import { formatCostUsd, formatNumber } from '../../lib/studio'
import { AdminBoxCard, EmptyState, KeyValueList, StudioCard, StudioPill, StudioStat, StudioViewHeader, TagList, UnavailableNotice } from './StudioUi'
import { useStudioResource } from './useStudioResource'

function boxRecord(box: Record<string, unknown>): Record<string, unknown> {
  const result: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(box)) {
    if (key === 'available' || key === 'admin_only' || key === 'reason') continue
    result[key] = value
  }
  return result
}

export default function LlmExplorerView() {
  const llm = useStudioResource(() => getStudioLlm())
  const data = llm.data

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Module 04"
        title="LLM Explorer"
        description="Active model, provider catalog, live routing decisions, vLLM configuration status, and admin-gated usage/cost boxes."
        onRefresh={llm.reload}
        busy={llm.busy}
      />

      {llm.error ? (
        <div className="studio__error" role="alert">{llm.error}</div>
      ) : null}
      {llm.busy && !data ? (
        <div className="studio__loading"><span className="spinner" aria-hidden="true" />Loading LLM configuration…</div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="LLM provider services unavailable"
          reason={data.reason || 'Platform provider services are not configured on this runtime.'}
        />
      ) : null}

      {data ? (
        <>
          <div className="studio__stats">
            <StudioStat label="Active model" value={data.active_model || '—'} />
            <StudioStat label="Providers registered" value={data.providers.length} />
            <StudioStat
              label="Live execution"
              value={
                <StudioPill tone={data.live_execution.available ? 'ok' : 'warn'}>
                  {data.live_execution.available ? 'Available' : 'Blocked'}
                </StudioPill>
              }
            />
            <StudioStat
              label="Router max cost"
              value={data.router.max_cost_usd === null ? '—' : formatCostUsd(data.router.max_cost_usd)}
            />
            <StudioStat label="Access" value={data.is_admin ? 'Administrator' : 'Authenticated caller'} />
          </div>

          <StudioCard
            title="Live execution"
            subtitle="Offline mode never claims synthetic completion benchmarks."
          >
            {data.live_execution.available ? (
              <p className="studio__muted">
                At least one credentialed live provider is registered.
                {data.live_execution.note ? ` ${data.live_execution.note}` : ''}
              </p>
            ) : (
              <UnavailableNotice
                title="Live provider calls unavailable"
                reason={data.live_execution.reason}
              />
            )}
          </StudioCard>

          <StudioCard
            title="Provider catalog"
            subtitle="Registered models and their configured availability."
            wide
          >
            {data.providers.length ? (
              <div className="studio__table">
                <div className="studio__row studio__row--head studio__row--models">
                  <span>Model</span>
                  <span>Provider</span>
                  <span>Context</span>
                  <span>Availability</span>
                  <span>Input / 1k</span>
                  <span>Output / 1k</span>
                </div>
                {data.providers.map((model) => (
                  <div className="studio__row studio__row--models" key={`${model.provider}-${model.name}`}>
                    <div className="studio__cell-stack">
                      <strong>{model.name}</strong>
                      <span className="studio__tags">
                        {model.capabilities.map((capability) => (
                          <span className="studio__tag" key={capability}>{capability}</span>
                        ))}
                      </span>
                    </div>
                    <span>{model.provider}</span>
                    <span>{formatNumber(model.context_window)}</span>
                    <span>
                      <StudioPill tone={model.available ? (model.local ? 'info' : 'ok') : 'muted'}>
                        {model.available ? (model.local ? 'Local' : 'Ready') : 'Unavailable'}
                      </StudioPill>
                    </span>
                    <span>{formatCostUsd(model.input_cost_per_1k)}</span>
                    <span>{formatCostUsd(model.output_cost_per_1k)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyState title="No providers registered." />
            )}
          </StudioCard>

          <StudioCard
            title="Model routing"
            subtitle={data.router.note || 'Live decisions produced by the router.'}
            wide
          >
            {Object.keys(data.router.policy).length ? (
              <div className="studio__grid studio__grid--two">
                <div>
                  <h4 className="studio__subhead">Task policy</h4>
                  <dl className="studio__kv">
                    {Object.entries(data.router.policy).map(([task, models]) => (
                      <div className="studio__kv-row" key={task}>
                        <dt>{task}</dt>
                        <dd><TagList values={models} /></dd>
                      </div>
                    ))}
                  </dl>
                </div>
                <div>
                  <h4 className="studio__subhead">Decisions</h4>
                  {data.router.decisions.length ? (
                    <div className="studio__list">
                      {data.router.decisions.map((decision) => (
                        <div className="studio__list-item" key={decision.task}>
                          <div className="studio__row-between">
                            <strong>{decision.task}</strong>
                            <StudioPill tone={decision.available ? 'ok' : 'warn'}>
                              {decision.available ? decision.model : 'No model'}
                            </StudioPill>
                          </div>
                          <span className="studio__muted">
                            {decision.available
                              ? `${decision.reason} · est. max ${formatCostUsd(decision.estimated_max_cost)}`
                              : decision.reason}
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="studio__muted">No routing decisions reported.</p>
                  )}
                </div>
              </div>
            ) : (
              <p className="studio__muted">No routing policy configured.</p>
            )}
          </StudioCard>

          <StudioCard
            title="vLLM / local serving"
            subtitle="Configuration status only; no GPU or throughput claim is made."
          >
            <div className="studio__checks">
              <StudioPill tone={data.vllm.configured ? 'ok' : 'muted'}>
                {data.vllm.configured ? 'Configured' : 'Not configured'}
              </StudioPill>
              <StudioPill tone={data.vllm.allow_live ? 'warn' : 'muted'}>
                {data.vllm.allow_live ? 'Live allowed' : 'Live blocked'}
              </StudioPill>
              <StudioPill tone={data.vllm.live ? 'ok' : 'muted'}>
                {data.vllm.live ? 'Live verified' : 'Not verified live'}
              </StudioPill>
              <StudioPill tone={data.vllm.api_key_configured ? 'ok' : 'muted'}>
                {data.vllm.api_key_configured ? 'API key env configured' : 'API key env missing'}
              </StudioPill>
            </div>
            <KeyValueList data={boxRecord(data.vllm)} />
          </StudioCard>

          <div className="studio__grid studio__grid--two">
            <AdminBoxCard
              title="Platform usage"
              box={data.usage}
              note="Process-wide usage ledger; administrator-only."
            >
              {typeof data.usage.summary === 'object' && data.usage.summary ? (
                <KeyValueList data={data.usage.summary as Record<string, unknown>} />
              ) : (
                <p className="studio__muted">No usage summary returned.</p>
              )}
            </AdminBoxCard>

            <AdminBoxCard
              title="Platform costs"
              box={data.costs}
              note="Process-wide cost tracker; administrator-only."
            >
              {typeof data.costs.summary === 'object' && data.costs.summary ? (
                <KeyValueList data={data.costs.summary as Record<string, unknown>} />
              ) : (
                <p className="studio__muted">No cost summary returned.</p>
              )}
            </AdminBoxCard>

            <AdminBoxCard
              title="LLM cache, budget and optimization"
              box={data.llm}
              note="Executor cache and budget state; administrator-only."
            >
              {typeof data.llm.state === 'object' && data.llm.state ? (
                <KeyValueList data={data.llm.state as Record<string, unknown>} />
              ) : (
                <p className="studio__muted">
                  {typeof data.llm.reason === 'string' && data.llm.reason
                    ? data.llm.reason
                    : 'No executor state returned.'}
                </p>
              )}
            </AdminBoxCard>

            <AdminBoxCard
              title="Background jobs"
              box={data.jobs}
              note="Job summary and kinds; administrator-only."
            >
              {Array.isArray(data.jobs.kinds) ? (
                <TagList values={data.jobs.kinds as string[]} />
              ) : null}
              {typeof data.jobs.summary === 'object' && data.jobs.summary ? (
                <KeyValueList data={data.jobs.summary as Record<string, unknown>} />
              ) : null}
            </AdminBoxCard>
          </div>

          {data.note ? <p className="studio__muted">{data.note}</p> : null}
        </>
      ) : null}
    </div>
  )
}
