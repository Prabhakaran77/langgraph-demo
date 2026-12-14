import type { ReactNode } from 'react'

import { classNames } from '../lib/format'
import Icon from './Icon'

export type BadgeTone = 'neutral' | 'info' | 'success' | 'warning' | 'danger'

interface StatusBadgeProps {
  tone?: BadgeTone
  children: ReactNode
  icon?:
    | 'check'
    | 'clock'
    | 'alert'
    | 'shield'
    | 'spark'
    | 'stop'
    | 'info'
    | 'refresh'
  dot?: boolean
  pulse?: boolean
  title?: string
  className?: string
}

function toneForVerification(verification: string): BadgeTone {
  switch (verification) {
    case 'verified':
      return 'success'
    case 'failed':
      return 'danger'
    case 'unverified':
      return 'warning'
    case 'pending':
      return 'info'
    default:
      return 'neutral'
  }
}

export default function StatusBadge({
  tone = 'neutral',
  children,
  icon,
  dot,
  pulse,
  title,
  className,
}: StatusBadgeProps) {
  return (
    <span
      className={classNames(
        'status-badge',
        `status-badge--${tone}`,
        className,
      )}
      title={title}
    >
      {dot ? (
        <span
          className={classNames('status-dot', pulse && 'status-dot--pulse')}
          aria-hidden="true"
        />
      ) : null}
      {icon ? <Icon name={icon} size={13} /> : null}
      <span>{children}</span>
    </span>
  )
}

interface VerificationBadgeProps {
  verification: string
  label: string
  score?: number
  threshold?: number
  pending?: boolean
}

export function VerificationBadge({
  verification,
  label,
  score,
  threshold,
  pending,
}: VerificationBadgeProps) {
  const tone = toneForVerification(verification)
  const showScore =
    !pending &&
    typeof score === 'number' &&
    score > 0 &&
    (verification === 'verified' || verification === 'failed')
  const icon =
    verification === 'verified'
      ? 'check'
      : verification === 'failed'
        ? 'alert'
        : verification === 'unverified'
          ? 'shield'
          : verification === 'pending'
            ? 'clock'
            : 'info'

  return (
    <StatusBadge
      tone={tone}
      icon={icon}
      title={
        typeof threshold === 'number'
          ? `Verification: ${label}. Score ${score ?? 0} of 100; pass threshold ${threshold}.`
          : `Verification: ${label}`
      }
    >
      {label}
      {showScore ? (
        <span className="status-badge__detail">
          {score}
          <span className="status-badge__muted">/100</span>
        </span>
      ) : null}
    </StatusBadge>
  )
}
