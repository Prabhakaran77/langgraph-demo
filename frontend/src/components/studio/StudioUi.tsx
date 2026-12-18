import { useEffect, useId, useRef } from 'react'
import type { ReactNode } from 'react'

import type { StudioAdminBox } from '../../api/studio'
import { classNames } from '../../lib/format'
import { formatPercent, humanizeKey, valueText, type Tone } from '../../lib/studio'
import Icon from '../Icon'

export function StudioViewHeader({
  eyebrow,
  title,
  description,
  onRefresh,
  busy = false,
  children,
}: {
  eyebrow?: string
  title: string
  description: string
  onRefresh: () => void
  busy?: boolean
  children?: ReactNode
}) {
  return (
    <header className="studio__view-head">
      <div>
        {eyebrow ? <p className="studio__eyebrow">{eyebrow}</p> : null}
        <h2>{title}</h2>
        <p className="studio__description">{description}</p>
      </div>
      <div className="studio__view-actions">
        {children}
        <button
          type="button"
          className="studio__button studio__button--ghost"
          onClick={onRefresh}
          disabled={busy}
          aria-label={`Refresh ${title}`}
        >
          <span className={classNames('studio__refresh-icon', busy && 'studio__spin')}>
            <Icon name="refresh" size={14} />
          </span>
          Refresh
        </button>
      </div>
    </header>
  )
}

export function StudioCard({
  title,
  subtitle,
  actions,
  wide = false,
  className,
  children,
}: {
  title?: string
  subtitle?: string
  actions?: ReactNode
  wide?: boolean
  className?: string
  children: ReactNode
}) {
  return (
    <section
      className={classNames(
        'studio__card',
        wide && 'studio__card--wide',
        className,
      )}
    >
      {title || actions ? (
        <div className="studio__card-head">
          <div>
            {title ? <h3>{title}</h3> : null}
            {subtitle ? <p className="studio__card-subtitle">{subtitle}</p> : null}
          </div>
          {actions ? <div className="studio__card-actions">{actions}</div> : null}
        </div>
      ) : null}
      {children}
    </section>
  )
}

export function StudioStat({
  label,
  value,
  hint,
}: {
  label: string
  value: ReactNode
  hint?: string
}) {
  return (
    <div className="studio__stat">
      <span>{label}</span>
      <strong>{value}</strong>
      {hint ? <small>{hint}</small> : null}
    </div>
  )
}

export function StudioPill({
  tone = 'muted',
  title,
  children,
}: {
  tone?: Tone
  title?: string
  children: ReactNode
}) {
  return (
    <span
      className={classNames(
        'studio__pill',
        tone === 'ok' && 'studio__pill--ok',
        tone === 'warn' && 'studio__pill--warn',
        tone === 'danger' && 'studio__pill--danger',
        tone === 'info' && 'studio__pill--info',
      )}
      title={title}
    >
      {children}
    </span>
  )
}

export function UnavailableNotice({
  title = 'Unavailable on this runtime',
  reason,
  children,
}: {
  title?: string
  reason?: string
  children?: ReactNode
}) {
  return (
    <div className="studio__notice" role="status">
      <span className="studio__notice-icon" aria-hidden="true">
        <Icon name="info" size={15} />
      </span>
      <div>
        <strong>{title}</strong>
        {reason ? <p>{reason}</p> : null}
        {children}
      </div>
    </div>
  )
}

export function AdminLockNotice({
  reason = 'Administrator role required.',
  title = 'Administrator only',
}: {
  reason?: string
  title?: string
}) {
  return (
    <div className="studio__notice studio__notice--locked" role="status">
      <span className="studio__notice-icon" aria-hidden="true">
        <Icon name="lock" size={15} />
      </span>
      <div>
        <strong>{title}</strong>
        <p>{reason}</p>
      </div>
    </div>
  )
}

export function EmptyState({
  title,
  children,
}: {
  title: string
  children?: ReactNode
}) {
  return (
    <div className="studio__empty">
      <Icon name="info" size={16} />
      <div>
        <strong>{title}</strong>
        {children ? <p>{children}</p> : null}
      </div>
    </div>
  )
}

export function InlineError({
  message,
  onRetry,
}: {
  message: string
  onRetry?: () => void
}) {
  return (
    <div className="studio__error" role="alert">
      <Icon name="alert" size={15} />
      <span>{message}</span>
      {onRetry ? (
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          onClick={onRetry}
        >
          Retry
        </button>
      ) : null}
    </div>
  )
}

export function LoadingBlock({ label = 'Loading Studio data…' }: { label?: string }) {
  return (
    <div className="studio__loading" role="status">
      <span className="spinner" aria-hidden="true" />
      {label}
    </div>
  )
}

export function KeyValueList({
  data,
  emptyLabel = 'No fields returned.',
}: {
  data: Record<string, unknown>
  emptyLabel?: string
}) {
  const entries = Object.entries(data)
  if (!entries.length) {
    return <p className="studio__muted">{emptyLabel}</p>
  }
  return (
    <dl className="studio__kv">
      {entries.map(([key, value]) => {
        const isPrimitive =
          value === null ||
          value === undefined ||
          typeof value === 'string' ||
          typeof value === 'number' ||
          typeof value === 'boolean'
        return (
          <div className="studio__kv-row" key={key}>
            <dt>{humanizeKey(key)}</dt>
            <dd>
              {isPrimitive ? (
                valueText(value)
              ) : (
                <code className="studio__code-block">
                  {JSON.stringify(value, null, 2)}
                </code>
              )}
            </dd>
          </div>
        )
      })}
    </dl>
  )
}

export function MetricGrid({
  metrics,
  percent = false,
}: {
  metrics: Record<string, number>
  percent?: boolean
}) {
  const entries = Object.entries(metrics)
  if (!entries.length) return <p className="studio__muted">No metrics reported.</p>
  return (
    <div className="studio__metrics">
      {entries.map(([key, value]) => (
        <div className="studio__metric" key={key}>
          <span>{humanizeKey(key)}</span>
          <strong>{percent ? formatPercent(value, 1) : valueText(value)}</strong>
        </div>
      ))}
    </div>
  )
}

export function AdminBoxCard({
  title,
  box,
  note,
  children,
}: {
  title: string
  box: StudioAdminBox
  note?: string
  children?: ReactNode
}) {
  const body: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(box)) {
    if (key === 'available' || key === 'admin_only' || key === 'reason') continue
    body[key] = value
  }
  return (
    <StudioCard title={title} subtitle={note}>
      {!box.available ? (
        box.admin_only ? (
          <AdminLockNotice reason={box.reason || 'Administrator role required.'} />
        ) : (
          <UnavailableNotice reason={box.reason || 'Not available on this runtime.'} />
        )
      ) : children ? (
        children
      ) : (
        <KeyValueList data={body} />
      )}
    </StudioCard>
  )
}

export function StudioConfirmDialog({
  open,
  title,
  description,
  children,
  confirmLabel,
  busyLabel = 'Clearing…',
  cancelLabel = 'Cancel',
  busy = false,
  error = '',
  onCancel,
  onConfirm,
}: {
  open: boolean
  title: string
  description: string
  children?: ReactNode
  confirmLabel: string
  busyLabel?: string
  cancelLabel?: string
  busy?: boolean
  error?: string
  onCancel: () => void
  onConfirm: () => void
}) {
  const titleId = useId()
  const descriptionId = useId()
  const cancelRef = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    if (!open) return
    cancelRef.current?.focus()
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) {
        event.preventDefault()
        onCancel()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [open, busy, onCancel])

  if (!open) return null

  return (
    <div
      className="studio__dialog-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel()
      }}
    >
      <div
        className="studio__dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
      >
        <h3 id={titleId}>{title}</h3>
        <p id={descriptionId}>{description}</p>
        {children ? <div className="studio__dialog-body">{children}</div> : null}
        {error ? <InlineError message={error} /> : null}
        <div className="studio__dialog-actions">
          <button
            type="button"
            ref={cancelRef}
            className="studio__button studio__button--ghost"
            onClick={onCancel}
            disabled={busy}
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            className="studio__button studio__button--danger"
            onClick={onConfirm}
            disabled={busy}
          >
            {busy ? busyLabel : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}

export function TagList({
  values,
  emptyLabel = 'None',
}: {
  values: readonly string[]
  emptyLabel?: string
}) {
  if (!values.length) return <span className="studio__muted">{emptyLabel}</span>
  return (
    <span className="studio__tags">
      {values.map((value) => (
        <span className="studio__tag" key={value}>
          {value}
        </span>
      ))}
    </span>
  )
}
