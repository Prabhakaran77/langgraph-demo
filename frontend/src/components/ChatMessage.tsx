import { emptyAssistant } from '../api/normalize'
import type { UiMessage } from '../api/types'
import { classNames, formatTime } from '../lib/format'
import ActivityTimeline from './ActivityTimeline'
import CitationList from './CitationList'
import Icon from './Icon'
import Markdown from './Markdown'
import PlanView from './PlanView'
import StatusBadge, { VerificationBadge } from './StatusBadge'
import ToolActivity from './ToolActivity'

function friendlyExecutionStatus(status: string): string {
  switch (status) {
    case 'completed':
      return 'Completed'
    case 'escalated':
      return 'Escalated'
    case 'unverified':
      return 'Needs review'
    case 'error':
      return 'Failed'
    case 'stopped':
      return 'Stopped'
    default:
      return ''
  }
}

interface ChatMessageProps {
  message: UiMessage
  currentStatus: string
  onInspect?: (messageId: string) => void
  inspected?: boolean
}

export default function ChatMessage({
  message,
  currentStatus,
  onInspect,
  inspected = false,
}: ChatMessageProps) {
  if (message.role === 'user') {
    return (
      <article className="message message--user">
        <div className="message__user-bubble">{message.content}</div>
        {message.createdAt ? (
          <time
            className="message__time"
            dateTime={message.createdAt}
            title={new Date(message.createdAt).toLocaleString()}
          >
            {formatTime(message.createdAt)}
          </time>
        ) : null}
      </article>
    )
  }

  const assistant =
    message.assistant ?? emptyAssistant({ pending: Boolean(message.pending) })
  const pending = Boolean(message.pending || assistant.pending)
  const failed = message.error || assistant.verification === 'failed'
  const issues = assistant.issues ?? []
  const citations = assistant.citations ?? []
  const hasPlan = Boolean(assistant.plan?.tasks?.length)
  const execution = friendlyExecutionStatus(assistant.execution_status)
  const timestamp = assistant.completed_at || message.createdAt

  return (
    <article
      className={classNames(
        'message',
        'message--assistant',
        failed && 'message--error',
        pending && 'message--pending',
      )}
    >
      <div className="message__avatar" aria-hidden="true">
        <Icon name="logo" size={17} />
      </div>

      <div className="assistant-card">
        <header className="assistant-card__head">
          <div className="assistant-card__identity">
            <span className="assistant-card__name">NEXUS</span>
            <span className="assistant-card__role">Support agent</span>
          </div>
          <div className="assistant-card__badges">
            {assistant.demo_mode ? (
              <StatusBadge tone="info" icon="spark">
                Demo
              </StatusBadge>
            ) : null}
            {assistant.correction_attempts > 0 ? (
              <StatusBadge tone="warning" icon="refresh">
                Revised {assistant.correction_attempts}×
              </StatusBadge>
            ) : null}
            <VerificationBadge
              verification={pending ? 'pending' : assistant.verification}
              label={pending ? 'In progress' : assistant.verification_label}
              score={assistant.score}
              threshold={assistant.threshold}
              pending={pending}
            />
          </div>
        </header>

        {pending ? (
          <ActivityTimeline
            timeline={assistant.timeline}
            pending
            currentStatus={currentStatus}
          />
        ) : null}

        {pending && assistant.tools.length ? (
          <ToolActivity tools={assistant.tools} />
        ) : null}

        {pending && hasPlan ? <PlanView plan={assistant.plan} /> : null}

        {pending ? (
          <div className="answer-skeleton" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
        ) : null}

        {!pending && message.content ? (
          <div
            className={classNames(
              'assistant-card__content',
              failed && 'assistant-card__content--error',
            )}
          >
            {failed ? (
              <span className="assistant-card__error-icon" aria-hidden="true">
                <Icon name="alert" size={16} />
              </span>
            ) : null}
            <div className="markdown">
              <Markdown text={message.content} />
            </div>
          </div>
        ) : null}

        {!pending && citations.length ? (
          <CitationList citations={citations} />
        ) : null}

        {!pending && issues.length ? (
          <details className="review-notes">
            <summary>
              <span className="review-notes__icon" aria-hidden="true">
                <Icon name="info" size={14} />
              </span>
              {failed ? 'What went wrong' : 'Review notes'}
              <span className="review-notes__count">{issues.length}</span>
            </summary>
            <ul>
              {issues.map((issue, index) => (
                <li key={`${index}-${issue}`}>{issue}</li>
              ))}
            </ul>
          </details>
        ) : null}

        {!pending && hasPlan ? <PlanView plan={assistant.plan} /> : null}

        {!pending && assistant.tools.length ? (
          <ToolActivity tools={assistant.tools} />
        ) : null}

        {!pending && assistant.timeline.length ? (
          <ActivityTimeline
            timeline={assistant.timeline}
            pending={false}
            currentStatus=""
          />
        ) : null}

        {!pending ? (
          <footer className="assistant-card__footer">
            {onInspect ? (
              <button
                type="button"
                className={classNames(
                  'assistant-card__inspect',
                  inspected && 'is-active',
                )}
                onClick={() => onInspect(message.id)}
                aria-pressed={inspected}
              >
                <Icon name="search" size={12} />
                Inspect
              </button>
            ) : null}
            {execution ? (
              <span
                className={classNames(
                  'assistant-card__status',
                  failed && 'assistant-card__status--error',
                )}
              >
                {execution}
              </span>
            ) : (
              <span />
            )}
            {timestamp ? (
              <time
                dateTime={timestamp}
                title={new Date(timestamp).toLocaleString()}
              >
                {formatTime(timestamp)}
              </time>
            ) : null}
          </footer>
        ) : null}
      </div>
    </article>
  )
}
