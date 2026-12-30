import type { ReactNode } from 'react'

import type {
  PlaygroundEvidenceKind,
  PlaygroundMetric,
  PlaygroundRunStatus,
} from '../../api/playground'
import { classNames } from '../../lib/format'
import {
  formatMetricValue,
  isEvidenceKind,
} from '../../lib/playground'
import { humanizeKey, type Tone } from '../../lib/studio'
import { StudioPill } from './StudioUi'

const EVIDENCE_TONE: Record<PlaygroundEvidenceKind, Tone> = {
  actual: 'ok',
  estimated: 'warn',
  simulated: 'info',
}

const EVIDENCE_TITLE: Record<PlaygroundEvidenceKind, string> = {
  actual: 'Measured or executed locally by the backend.',
  estimated:
    'Calculated from reference assumptions or formulas, not directly measured.',
  simulated: 'Deterministic simulation; not real model execution.',
}

function evidenceTone(kind: PlaygroundEvidenceKind): Tone {
  return EVIDENCE_TONE[kind] ?? 'muted'
}

export function EvidencePill({
  kind,
  label,
}: {
  kind: PlaygroundEvidenceKind
  label?: string
}) {
  return (
    <StudioPill tone={evidenceTone(kind)} title={EVIDENCE_TITLE[kind]}>
      {label ?? `${kind[0].toUpperCase()}${kind.slice(1)}`}
    </StudioPill>
  )
}

const RUN_STATUS_TONE: Record<PlaygroundRunStatus, Tone> = {
  queued: 'info',
  running: 'warn',
  succeeded: 'ok',
  failed: 'danger',
  cancelled: 'warn',
}

function runStatusTone(status: string): Tone {
  return RUN_STATUS_TONE[status as PlaygroundRunStatus] ?? 'muted'
}

export function RunStatusPill({ status }: { status: string }) {
  return (
    <StudioPill tone={runStatusTone(status)}>
      {humanizeKey(status || 'unknown')}
    </StudioPill>
  )
}

export function MetricValue({
  value,
  unit,
}: {
  value: unknown
  unit?: string
}) {
  return <span className="pg-metric-value">{formatMetricValue(value, unit)}</span>
}

export function JsonBlock({
  value,
  label,
  className,
}: {
  value: unknown
  label?: string
  className?: string
}) {
  let text = ''
  try {
    text = JSON.stringify(value, null, 2) ?? 'null'
  } catch {
    text = String(value)
  }
  return (
    <div className={classNames('pg-json-wrap', className)}>
      {label ? <span className="pg-json-label">{label}</span> : null}
      <pre className="pg-json">{text}</pre>
    </div>
  )
}

export function PrimaryMetricCard({
  metric,
}: {
  metric: Partial<PlaygroundMetric>
}) {
  const kind = isEvidenceKind(metric.evidence) ? metric.evidence : 'actual'
  return (
    <div className="pg-primary-metric">
      <div className="pg-primary-metric__head">
        <span>{metric.label || humanizeKey(metric.key || 'Primary metric')}</span>
        <EvidencePill kind={kind} />
      </div>
      <strong>{formatMetricValue(metric.value, metric.unit || '')}</strong>
    </div>
  )
}

export function PgSection({
  title,
  subtitle,
  actions,
  children,
  className,
}: {
  title: string
  subtitle?: string
  actions?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={classNames('pg-section', className)}>
      <header className="pg-section__head">
        <div>
          <h3>{title}</h3>
          {subtitle ? <p>{subtitle}</p> : null}
        </div>
        {actions ? <div className="pg-section__actions">{actions}</div> : null}
      </header>
      {children}
    </section>
  )
}

export function PgEmpty({
  title,
  children,
}: {
  title: string
  children?: ReactNode
}) {
  return (
    <div className="pg-empty">
      <strong>{title}</strong>
      {children ? <p>{children}</p> : null}
    </div>
  )
}

export function PgNotice({
  tone = 'info',
  children,
}: {
  tone?: 'info' | 'warn' | 'danger' | 'ok'
  children: ReactNode
}) {
  return (
    <div className={classNames('pg-notice', `pg-notice--${tone}`)} role="status">
      {children}
    </div>
  )
}
