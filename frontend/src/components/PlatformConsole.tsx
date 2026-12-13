import { useCallback, useEffect, useState } from 'react'

import {
  decideApproval,
  getPlatformCatalog,
  getPlatformEvaluation,
  listApprovals,
  listAudit,
} from '../api/platform'
import type {
  ApprovalItem,
  AuditItem,
  PlatformCatalog,
  PlatformEvaluation,
} from '../api/types'
import { classNames, relativeTime } from '../lib/format'
import Icon from './Icon'

interface PlatformConsoleProps {
  open: boolean
  onClose: () => void
}

type LoadState = 'idle' | 'loading' | 'ready' | 'error'

function formatCost(value: number): string {
  if (!value) return '$0.00'
  return `$${value.toFixed(value < 0.01 ? 4 : 2)}`
}

export default function PlatformConsole({ open, onClose }: PlatformConsoleProps) {
  const [catalog, setCatalog] = useState<PlatformCatalog | null>(null)
  const [evaluation, setEvaluation] = useState<PlatformEvaluation | null>(null)
  const [approvals, setApprovals] = useState<ApprovalItem[]>([])
  const [audit, setAudit] = useState<AuditItem[]>([])
  const [state, setState] = useState<LoadState>('idle')
  const [error, setError] = useState('')
  const [deciding, setDeciding] = useState('')

  const load = useCallback(async () => {
    setState('loading')
    setError('')
    try {
      const nextCatalog = await getPlatformCatalog()
      setCatalog(nextCatalog)
      const nextEvaluation = await getPlatformEvaluation().catch(() => null)
      setEvaluation(nextEvaluation)
      if (nextCatalog.access.is_admin) {
        const [queue, events] = await Promise.all([
          listApprovals().catch(() => ({ items: [], summary: { total: 0, pending: 0, approved: 0, rejected: 0 } })),
          listAudit().catch(() => ({ items: [], summary: { total: 0, outcomes: {} } })),
        ])
        setApprovals(queue.items)
        setAudit(events.items)
      } else {
        setApprovals([])
        setAudit([])
      }
      setState('ready')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Unable to load platform data.')
      setState('error')
    }
  }, [])

  useEffect(() => {
    if (open) void Promise.resolve().then(() => load())
  }, [open, load])

  useEffect(() => {
    if (!open) return
    function onKey(event: KeyboardEvent): void {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  async function handleDecision(id: string, decision: 'approve' | 'reject'): Promise<void> {
    setDeciding(id)
    setError('')
    try {
      await decideApproval(id, decision, decision === 'approve' ? 'Approved in console' : 'Rejected in console')
      await load()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Unable to update approval.')
    } finally {
      setDeciding('')
    }
  }

  if (!open) return null

  return (
    <div className="platform" role="dialog" aria-modal="true" aria-label="Platform console">
      <button type="button" className="platform__backdrop" onClick={onClose} aria-label="Close platform console" />
      <section className="platform__sheet">
        <header className="platform__head">
          <div>
            <p className="platform__eyebrow">Operations</p>
            <h2>Platform console</h2>
            <p className="platform__subtitle">
              Live catalog, evaluation metrics, approval queue, and audit trail.
            </p>
          </div>
          <div className="platform__head-actions">
            <button type="button" className="icon-button" onClick={() => void load()} aria-label="Refresh platform data">
              <Icon name="refresh" size={16} />
            </button>
            <button type="button" className="icon-button" onClick={onClose} aria-label="Close platform console">
              <Icon name="close" size={18} />
            </button>
          </div>
        </header>

        {state === 'loading' ? (
          <div className="platform__state">
            <span className="spinner" aria-hidden="true" />
            Loading platform services…
          </div>
        ) : null}

        {error ? (
          <div className="platform__error" role="alert">
            <Icon name="alert" size={16} />
            {error}
          </div>
        ) : null}

        {catalog && state !== 'loading' ? (
          <div className="platform__grid">
            <div className="platform__stats">
              <Stat label="Models ready" value={`${catalog.models.filter((model) => model.available).length}/${catalog.models.length}`} />
              <Stat label="Tools" value={String(catalog.tools.length)} />
              <Stat label="Agents" value={String(catalog.agents.length)} />
              <Stat label="Pending approvals" value={String(catalog.approvals.pending)} />
              <Stat label="Spend" value={formatCost(catalog.costs.cost_usd)} />
              <Stat label="Audit events" value={String(catalog.audit.total)} />
            </div>

            <section className="platform__card">
              <h3>Model routing</h3>
              <div className="platform__table" role="table" aria-label="Models">
                <div className="platform__row platform__row--head" role="row">
                  <span role="columnheader">Model</span>
                  <span role="columnheader">Provider</span>
                  <span role="columnheader">Context</span>
                  <span role="columnheader">Status</span>
                </div>
                {catalog.models.map((model) => (
                  <div className="platform__row" role="row" key={model.name}>
                    <span role="cell">{model.name}</span>
                    <span role="cell">{model.provider}</span>
                    <span role="cell">{Math.round(model.context_window / 1000)}k</span>
                    <span role="cell">
                      <span className={classNames('platform__pill', model.available ? 'platform__pill--ok' : 'platform__pill--muted')}>
                        {model.available ? (model.local ? 'Local' : 'Ready') : 'Offline'}
                      </span>
                    </span>
                  </div>
                ))}
              </div>
            </section>

            <section className="platform__card">
              <h3>Evaluation</h3>
              {evaluation ? (
                <>
                  <div className="platform__metrics">
                    {Object.entries(evaluation.retrieval.metrics).map(([key, value]) => (
                      <Metric key={`r-${key}`} label={`Retrieval ${key}`} value={`${Math.round(value * 100)}%`} />
                    ))}
                    {Object.entries(evaluation.answers.metrics).map(([key, value]) => (
                      <Metric key={`a-${key}`} label={`Answer ${key}`} value={`${Math.round(value * 100)}%`} />
                    ))}
                  </div>
                  <div className="platform__checks">
                    <span className={classNames('platform__pill', evaluation.release_gate.passed ? 'platform__pill--ok' : 'platform__pill--warn')}>
                      {evaluation.release_gate.passed ? 'Release gate passed' : 'Release gate blocked'}
                    </span>
                    <span className={classNames('platform__pill', evaluation.contamination.contaminated ? 'platform__pill--warn' : 'platform__pill--ok')}>
                      {evaluation.contamination.contaminated ? 'Dataset overlap detected' : 'No dataset overlap'}
                    </span>
                    <span className="platform__pill platform__pill--muted">Gold {evaluation.gold_version}</span>
                  </div>
                </>
              ) : (
                <p className="platform__muted">Evaluation dataset is unavailable on this server.</p>
              )}
            </section>

            <section className="platform__card">
              <h3>Tools and agents</h3>
              <div className="platform__chips">
                {catalog.tools.map((tool) => (
                  <span className="platform__chip" key={tool.name} title={tool.description}>
                    <Icon name={tool.risk === 'read' ? 'search' : 'wrench'} size={12} />
                    {tool.name}
                    {tool.requires_approval ? <em>approval</em> : null}
                  </span>
                ))}
                {!catalog.tools.length ? <span className="platform__muted">No registry tools configured.</span> : null}
              </div>
              <div className="platform__agents">
                {catalog.agents.map((agent) => (
                  <div className="platform__agent" key={agent.name}>
                    <strong>{agent.name}</strong>
                    <span>{agent.description}</span>
                  </div>
                ))}
              </div>
            </section>

            <section className="platform__card">
              <h3>Guardrails</h3>
              <div className="platform__chips">
                {catalog.guardrails.pii_types.map((type) => (
                  <span className="platform__chip platform__chip--safe" key={`pii-${type}`}>
                    <Icon name="shield" size={12} />
                    {type}
                  </span>
                ))}
                {catalog.guardrails.prompt_injection_patterns.map((name) => (
                  <span className="platform__chip" key={`inj-${name}`}>
                    <Icon name="lock" size={12} />
                    {name.replaceAll('_', ' ')}
                  </span>
                ))}
              </div>
              <p className="platform__muted">
                MCP {catalog.mcp.protocol_version} · {catalog.mcp.server} · PII redaction{' '}
                {catalog.guardrails.pii_redaction ? 'on' : 'off'}
              </p>
            </section>

            {catalog.access.is_admin ? (
              <section className="platform__card platform__card--wide">
                <h3>Pending approvals</h3>
                {approvals.length ? (
                  <ul className="platform__approvals">
                    {approvals.map((item) => (
                      <li key={item.id}>
                        <div>
                          <strong>{item.tool}</strong>
                          <span>{item.reason}</span>
                          <code>{JSON.stringify(item.args)}</code>
                          <small>
                            {item.requester} · {relativeTime(item.created_at)}
                          </small>
                        </div>
                        <div className="platform__approval-actions">
                          <button
                            type="button"
                            className="platform__approve"
                            disabled={deciding === item.id}
                            onClick={() => void handleDecision(item.id, 'approve')}
                          >
                            Approve
                          </button>
                          <button
                            type="button"
                            className="platform__reject"
                            disabled={deciding === item.id}
                            onClick={() => void handleDecision(item.id, 'reject')}
                          >
                            Reject
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="platform__muted">No approvals are waiting.</p>
                )}
              </section>
            ) : null}

            {catalog.access.is_admin ? (
              <section className="platform__card platform__card--wide">
                <h3>Recent audit events</h3>
                {audit.length ? (
                  <div className="platform__audit">
                    {audit.map((event) => (
                      <div className="platform__audit-row" key={event.id}>
                        <span className="platform__pill platform__pill--muted">{event.outcome}</span>
                        <strong>{event.action}</strong>
                        <span>{event.resource}</span>
                        <small>
                          {event.actor} · {relativeTime(event.created_at)}
                        </small>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="platform__muted">No audit events yet.</p>
                )}
              </section>
            ) : (
              <section className="platform__card platform__card--wide">
                <p className="platform__muted">
                  Administrator access is required to review approvals and audit events.
                </p>
              </section>
            )}
          </div>
        ) : null}
      </section>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="platform__stat">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="platform__metric">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}
