import { useState } from 'react'
import type { ReactNode } from 'react'

import { classNames } from '../../lib/format'
import Icon from '../Icon'
import { StudioPill } from '../studio/StudioUi'
import type { Tone } from '../../lib/studio'

export function CopyButton({
  text,
  label = 'Copy',
}: {
  text: string
  label?: string
}) {
  const [copied, setCopied] = useState(false)
  async function copy(): Promise<void> {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text)
      } else {
        const area = document.createElement('textarea')
        area.value = text
        area.style.position = 'fixed'
        area.style.opacity = '0'
        document.body.appendChild(area)
        area.select()
        document.execCommand('copy')
        document.body.removeChild(area)
      }
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1400)
    } catch {
      setCopied(false)
    }
  }
  return (
    <button
      type="button"
      className="studio__button studio__button--ghost studio__button--small"
      onClick={() => void copy()}
    >
      {copied ? 'Copied' : label}
    </button>
  )
}

export function InspectorSection({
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
    <section className={classNames('inspector__section', className)}>
      <header className="inspector__section-head">
        <div>
          <h3>{title}</h3>
          {subtitle ? <p>{subtitle}</p> : null}
        </div>
        {actions ? <div className="inspector__section-actions">{actions}</div> : null}
      </header>
      {children}
    </section>
  )
}

export function JsonBlock({
  value,
  label = 'JSON',
  maxHeight = 260,
}: {
  value: unknown
  label?: string
  maxHeight?: number
}) {
  const text =
    typeof value === 'string' ? value : JSON.stringify(value, null, 2)
  return (
    <div className="inspector__json">
      <div className="inspector__json-head">
        <span>{label}</span>
        <CopyButton text={text} />
      </div>
      <pre style={{ maxHeight }}>{text}</pre>
    </div>
  )
}

function statusTone(status: string): Tone {
  const value = String(status || '').toLowerCase()
  if (
    ['success', 'completed', 'ok', 'active', 'stored', 'persisted', 'verified'].includes(
      value,
    )
  ) {
    return 'ok'
  }
  if (['failed', 'error', 'blocked', 'deleted'].includes(value)) {
    return 'danger'
  }
  if (
    ['running', 'pending', 'waiting', 'awaiting_approval', 'skipped', 'superseded'].includes(
      value,
    )
  ) {
    return 'warn'
  }
  return 'muted'
}

export function StatusPill({ status }: { status: string }) {
  return (
    <StudioPill tone={statusTone(status)}>{status || 'unknown'}</StudioPill>
  )
}

export function UnavailableLine({ children }: { children: ReactNode }) {
  return (
    <p className="inspector__unavailable">
      <Icon name="info" size={12} />
      <span>{children}</span>
    </p>
  )
}
