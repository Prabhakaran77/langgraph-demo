import { useEffect, useRef, useState } from 'react'

import type { IconName } from './Icon'
import Icon from './Icon'
import { classNames } from '../lib/format'
import type { TimelineEntry } from '../api/types'

function iconForEntry(entry: TimelineEntry): IconName {
  if (entry.kind === 'evaluation') return 'shield'
  if (entry.kind === 'correction') return 'refresh'
  if (entry.kind === 'verification') return 'check'
  if (entry.kind === 'tool') return 'wrench'
  if (entry.phase.includes('plan')) return 'spark'
  if (entry.phase.includes('tool')) return 'wrench'
  if (entry.phase.includes('knowledge') || entry.phase.includes('retriev')) {
    return 'book'
  }
  if (entry.phase.includes('ticket')) return 'ticket'
  return 'chat'
}

function StepIcon({ entry }: { entry: TimelineEntry }) {
  const status = entry.status
  if (status === 'running') {
    return <span className="step-spinner" aria-label="In progress" />
  }
  if (status === 'failed' || status === 'blocked') {
    return (
      <span className="step-icon step-icon--danger" aria-hidden="true">
        <Icon name="alert" size={12} />
      </span>
    )
  }
  if (status === 'unverified') {
    return (
      <span className="step-icon step-icon--warning" aria-hidden="true">
        <Icon name="shield" size={12} />
      </span>
    )
  }
  return (
    <span className="step-icon step-icon--success" aria-hidden="true">
      <Icon name="check" size={12} />
    </span>
  )
}

interface ActivityTimelineProps {
  timeline: TimelineEntry[]
  pending: boolean
  currentStatus: string
}

export default function ActivityTimeline({
  timeline,
  pending,
  currentStatus,
}: ActivityTimelineProps) {
  const [expanded, setExpanded] = useState(pending)
  const previousPending = useRef(pending)

  useEffect(() => {
    if (pending && !previousPending.current) setExpanded(true)
    if (!pending && previousPending.current) setExpanded(false)
    previousPending.current = pending
  }, [pending])

  if (!timeline.length && !pending) return null

  const running = timeline.find((entry) => entry.status === 'running')
  const summary = pending
    ? currentStatus || running?.label || 'Working on your request'
    : `${timeline.length} ${timeline.length === 1 ? 'step' : 'steps'} completed`

  return (
    <section
      className={classNames('activity', pending && 'activity--live')}
      aria-label="Agent activity"
    >
      <button
        type="button"
        className="activity__toggle"
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        <span className="activity__glyph" aria-hidden="true">
          {pending ? (
            <span className="step-spinner step-spinner--large" />
          ) : (
            <Icon name="spark" size={15} />
          )}
        </span>
        <span className="activity__summary">
          <span className="activity__title">
            {pending ? 'Working' : 'Activity'}
          </span>
          <span className="activity__subtitle" aria-live="polite">
            {summary}
          </span>
        </span>
        {pending ? <span className="activity__pulse" aria-hidden="true" /> : null}
        <Icon
          name="chevron-down"
          size={16}
          className={classNames(
            'activity__chevron',
            expanded && 'activity__chevron--open',
          )}
        />
      </button>

      {expanded ? (
        <ol className="activity__list">
          {timeline.map((entry) => (
            <li
              key={entry.id}
              className={classNames(
                'activity__step',
                `activity__step--${entry.status}`,
              )}
            >
              <span className="activity__marker" aria-hidden="true">
                <StepIcon entry={entry} />
              </span>
              <span className="activity__step-body">
                <span className="activity__step-label">
                  <Icon name={iconForEntry(entry)} size={13} />
                  {entry.label}
                </span>
                {entry.detail ? (
                  <span className="activity__step-detail">{entry.detail}</span>
                ) : null}
              </span>
            </li>
          ))}
          {pending ? (
            <li className="activity__step activity__step--running">
              <span className="activity__marker" aria-hidden="true">
                <span className="step-spinner" />
              </span>
              <span className="activity__step-body">
                <span className="typing-line">
                  <span className="typing-dots" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </span>
                  <span className="activity__step-detail">
                    {currentStatus || 'Preparing the next step…'}
                  </span>
                </span>
              </span>
            </li>
          ) : null}
        </ol>
      ) : null}
    </section>
  )
}
