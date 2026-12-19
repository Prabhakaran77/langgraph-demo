import { getStudioLlm } from '../../api/studio'
import { classNames } from '../../lib/format'
import { formatCostUsd, formatNumber, humanizeKey } from '../../lib/studio'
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
  const decisions = data?.router.decisions ?? []
  const liveReady = Boolean(data?.live_execution.available)
  const vllmConfigured = Boolean(data?.vllm.configured)
  const vllmLive = Boolean(data?.vllm.live)
  const routeReady = decisions.some((decision) => decision.available)

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Explore generation"
        title="LLM Explorer"
        description="Learn how the agent chooses a model and generates an answer. Live provider calls run only when they are configured."
        onRefresh={llm.reload}
        busy={llm.busy}
      />

      {llm.error ? (
        <InlineError message={llm.error} onRetry={llm.reload} />
      ) : null}
      {llm.busy && !data ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading LLM information…
        </div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="LLM information unavailable"
          reason="Provider services are not configured on this runtime."
        />
      ) : null}

      {data && data.available ? (
        <div className="learn-lab">
          <div className="learn-status-grid">
            <article
              className={classNames(
                'learn-status-card',
                liveReady ? 'learn-status-card--ok' : 'learn-status-card--warn',
              )}
            >
              <header className="learn-status-card__head">
                <strong>Live model calls</strong>
                <StudioPill tone={liveReady ? 'ok' : 'warn'}>
                  {liveReady ? 'Available' : 'Offline only'}
                </StudioPill>
              </header>
              <p>
                {liveReady
                  ? 'A real, credentialed model provider is ready to answer requests.'
                  : 'No live provider is ready on this runtime. The playground can still show routing and configuration, but it will not pretend a live model answered.'}
              </p>
              {data.live_execution.note ? (
                <span className="studio__muted">
                  {data.live_execution.note}
                </span>
              ) : null}
            </article>

            <article
              className={classNames(
                'learn-status-card',
                vllmConfigured ? 'learn-status-card--info' : 'learn-status-card--muted',
              )}
            >
              <header className="learn-status-card__head">
                <strong>Local model serving</strong>
                <StudioPill tone={vllmConfigured ? 'info' : 'muted'}>
                  {vllmConfigured ? 'Configured' : 'Not configured'}
                </StudioPill>
              </header>
              <p>
                {vllmConfigured
                  ? vllmLive
                    ? 'A local model server is configured and live serving was verified.'
                    : 'A local model server is configured, but live serving has not been verified by this page.'
                  : 'No local model server is configured. Studio only reports configuration and does not claim GPU throughput.'}
              </p>
              <span className="studio__muted">
                {data.vllm.allow_live
                  ? 'Live local requests are allowed.'
                  : 'Live local requests are disabled.'}
              </span>
            </article>

            <article
              className={classNames(
                'learn-status-card',
                routeReady ? 'learn-status-card--ok' : 'learn-status-card--warn',
              )}
            >
              <header className="learn-status-card__head">
                <strong>Task routing</strong>
                <StudioPill tone={routeReady ? 'ok' : 'warn'}>
                  {routeReady ? 'Ready' : 'No route ready'}
                </StudioPill>
              </header>
              <p>
                {decisions.length
                  ? 'The router picks a model for each kind of task, checking availability and budget first.'
                  : 'No routing policy is configured on this runtime.'}
              </p>
              <span className="studio__muted">
                Decisions below come from the live router.
              </span>
            </article>
          </div>

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">1</span>
              <div>
                <h3>Which tasks have a route</h3>
                <p>
                  Different tasks can use different models. A route is ready
                  only when a suitable model is available within budget.
                </p>
              </div>
            </header>
            {decisions.length ? (
              <div className="learn-stack">
                {decisions.map((decision) => (
                  <article className="learn-upload-card" key={decision.task}>
                    <div className="learn-upload-card__top">
                      <div>
                        <strong>{humanizeKey(decision.task)}</strong>
                        <span className="studio__muted">
                          {decision.available
                            ? 'A suitable model is available within budget.'
                            : 'No model is available within budget right now.'}
                        </span>
                      </div>
                      <StudioPill tone={decision.available ? 'ok' : 'warn'}>
                        {decision.available ? 'Route ready' : 'No route'}
                      </StudioPill>
                    </div>
                    <details className="studio__details">
                      <summary>Technical details for this route</summary>
                      <KeyValueList
                        data={{
                          task: decision.task,
                          available: decision.available,
                          model: decision.model || null,
                          candidates: decision.candidates,
                          reason: decision.reason,
                          estimated_max_cost: decision.estimated_max_cost,
                        }}
                      />
                    </details>
                  </article>
                ))}
              </div>
            ) : (
              <EmptyState title="No routing decisions were reported.">
                The router did not return any task decisions on this runtime.
              </EmptyState>
            )}
          </section>

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">2</span>
              <div>
                <h3>How a model is chosen</h3>
                <p>
                  The agent stores a short list of candidate models per task. It
                  skips models that are not available, then picks one within the
                  configured cost ceiling.
                </p>
              </div>
            </header>
            <div className="learn-note learn-note--info">
              <strong>Try this next</strong>
              <p>
                Open the technical details below to see the actual model names,
                provider catalog, context sizes, prices, and routing policy used
                by this runtime.
              </p>
            </div>
            <details className="studio__details">
              <summary>
                Technical details: provider catalog, routing policy, and local
                serving
              </summary>
              <div className="learn-stack">
                <KeyValueList
                  data={{
                    active_model: data.active_model || '',
                    live_execution_available: data.live_execution.available,
                    live_execution_reason: data.live_execution.reason || '',
                    live_execution_note: data.live_execution.note || '',
                    max_cost_usd: data.router.max_cost_usd,
                    note: data.note || '',
                  }}
                />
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
                      <div
                        className="studio__row studio__row--models"
                        key={`${model.provider}-${model.name}`}
                      >
                        <div className="studio__cell-stack">
                          <strong>{model.name}</strong>
                          <span className="studio__tags">
                            {model.capabilities.map((capability) => (
                              <span className="studio__tag" key={capability}>
                                {capability}
                              </span>
                            ))}
                          </span>
                        </div>
                        <span>{model.provider}</span>
                        <span>{formatNumber(model.context_window)}</span>
                        <span>
                          <StudioPill
                            tone={
                              model.available
                                ? model.local
                                  ? 'info'
                                  : 'ok'
                                : 'muted'
                            }
                          >
                            {model.available
                              ? model.local
                                ? 'Local'
                                : 'Ready'
                              : 'Unavailable'}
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
                <KeyValueList
                  data={{
                    routing_policy: data.router.policy,
                    routing_note: data.router.note || '',
                    vllm: boxRecord(data.vllm),
                  }}
                />
              </div>
            </details>
          </section>

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">3</span>
              <div>
                <h3>Usage, cost, and background jobs</h3>
                <p>
                  These platform-level records are only shown when your account
                  is allowed to inspect them.
                </p>
              </div>
            </header>
            <details className="studio__details">
              <summary>
                Technical details: usage, costs, cache, and background jobs
              </summary>
              <div className="learn-grid learn-grid--two">
                <AdminBoxCard
                  title="Platform usage"
                  box={data.usage}
                  note="Process-wide usage ledger."
                >
                  {typeof data.usage.summary === 'object' && data.usage.summary ? (
                    <KeyValueList
                      data={data.usage.summary as Record<string, unknown>}
                    />
                  ) : (
                    <p className="studio__muted">No usage summary returned.</p>
                  )}
                </AdminBoxCard>

                <AdminBoxCard
                  title="Platform costs"
                  box={data.costs}
                  note="Process-wide cost tracker."
                >
                  {typeof data.costs.summary === 'object' && data.costs.summary ? (
                    <KeyValueList
                      data={data.costs.summary as Record<string, unknown>}
                    />
                  ) : (
                    <p className="studio__muted">No cost summary returned.</p>
                  )}
                </AdminBoxCard>

                <AdminBoxCard
                  title="LLM cache, budget and optimization"
                  box={data.llm}
                  note="Executor cache and budget state."
                >
                  {typeof data.llm.state === 'object' && data.llm.state ? (
                    <KeyValueList
                      data={data.llm.state as Record<string, unknown>}
                    />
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
                  note="Job summary and kinds."
                >
                  {Array.isArray(data.jobs.kinds) ? (
                    <span className="studio__tags">
                      {(data.jobs.kinds as string[]).map((kind) => (
                        <span className="studio__tag" key={kind}>
                          {kind}
                        </span>
                      ))}
                    </span>
                  ) : null}
                  {typeof data.jobs.summary === 'object' && data.jobs.summary ? (
                    <KeyValueList
                      data={data.jobs.summary as Record<string, unknown>}
                    />
                  ) : null}
                </AdminBoxCard>
              </div>
            </details>
          </section>
        </div>
      ) : null}
    </div>
  )
}
