import { useState } from 'react'

import type { StudioTraceDetail, StudioTraceSpan } from '../api/studio'
import { classNames } from '../lib/format'
import {
  executionStatusLabel,
  executionTone,
  formatClock,
} from '../lib/execution'
import type { ExecutionEvent, ExecutionStatus } from '../lib/execution'
import {
  formatMs,
  formatNumber,
  formatTokens,
  toneForStatus,
} from '../lib/studio'
import { EmptyState, KeyValueList, StudioPill } from './studio/StudioUi'
import ExecutionStages from './ExecutionStages'

function EventRow({
  event,
  active,
  onSelect,
}: {
  event: ExecutionEvent
  active: boolean
  onSelect: () => void
}) {
  return (
    <button
      type="button"
      className={classNames(
        'execution__event',
        active && 'execution__event--active',
      )}
      onClick={onSelect}
      aria-pressed={active}
    >
      <span className="execution__event-seq">{event.sequence}</span>
      <span
        className={classNames('execution__dot', `execution__dot--${event.status}`)}
        aria-hidden="true"
      />
      <span className="execution__event-body">
        <span className="execution__event-label">{event.label}</span>
        <span className="execution__event-summary">{event.summary}</span>
      </span>
      <span className="execution__event-time">{formatClock(event.at)}</span>
    </button>
  )
}

function SpanRow({
  span,
  active,
  onSelect,
}: {
  span: StudioTraceSpan
  active: boolean
  onSelect: () => void
}) {
  return (
    <button
      type="button"
      className={classNames(
        'execution__span',
        active && 'execution__span--active',
      )}
      onClick={onSelect}
      aria-pressed={active}
    >
      <span className="execution__span-kind">{span.kind}</span>
      <span className="execution__span-name">{span.name}</span>
      <span className="execution__span-duration">
        {formatMs(span.duration_ms)}
      </span>
      <StudioPill tone={toneForStatus(span.status)}>{span.status}</StudioPill>
    </button>
  )
}

export default function ExecutionPanel({
  events,
  trace,
  status,
  traceError,
  streaming,
  expanded,
  onToggleExpanded,
  onClose,
}: {
  events: ExecutionEvent[]
  trace: StudioTraceDetail | null
  status: ExecutionStatus
  traceError: string
  streaming: boolean
  expanded: boolean
  onToggleExpanded: () => void
  onClose: () => void
}) {
  const [selectedEventId, setSelectedEventId] = useState('')
  const [selectedSpanId, setSelectedSpanId] = useState('')
  const selectedEvent =
    events.find((event) => event.id === selectedEventId) ?? null
  const selectedSpan =
    trace?.spans.find((span) => span.id === selectedSpanId) ?? null

  return (
    <aside
      className={classNames('execution', expanded && 'execution--expanded')}
      aria-label="Execution inspector"
    >
      <header className="execution__head">
        <div>
          <p className="execution__eyebrow">Trace &amp; debug</p>
          <h2>Agent run</h2>
        </div>
        <div className="execution__head-actions">
          <StudioPill tone={executionTone(status)}>
            {executionStatusLabel(status)}
            {streaming ? '…' : ''}
          </StudioPill>
          <button
            type="button"
            className="execution__icon-button"
            onClick={onToggleExpanded}
            aria-label={
              expanded
                ? 'Collapse execution inspector'
                : 'Expand execution inspector'
            }
            title={expanded ? 'Collapse' : 'Expand'}
          >
            {expanded ? 'Collapse' : 'Expand'}
          </button>
          <button
            type="button"
            className="execution__icon-button"
            onClick={onClose}
            aria-label="Close execution inspector"
            title="Close"
          >
            ×
          </button>
        </div>
      </header>

      <div className="execution__summary">
        <div>
          <span>Duration</span>
          <strong>
            {trace && trace.duration_ms !== null
              ? formatMs(trace.duration_ms)
              : streaming
                ? 'live'
                : '—'}
          </strong>
        </div>
        <div>
          <span>Nodes</span>
          <strong>{formatNumber(trace?.node_count ?? 0)}</strong>
        </div>
        <div>
          <span>LLM calls</span>
          <strong>{formatNumber(trace?.llm_calls ?? 0)}</strong>
        </div>
        <div>
          <span>Tools</span>
          <strong>{formatNumber(trace?.tool_calls ?? 0)}</strong>
        </div>
        <div>
          <span>Tokens</span>
          <strong>{formatTokens(trace?.token_totals.total_tokens ?? 0)}</strong>
        </div>
        <div>
          <span>Citations</span>
          <strong>{formatNumber(trace?.citations ?? 0)}</strong>
        </div>
      </div>

      {trace ? <ExecutionStages debug={trace.debug} /> : null}

      <section className="execution__section">
        <h3>
          Live events <span>{events.length}</span>
        </h3>
        {events.length ? (
          <ol className="execution__events">
            {events.map((event) => (
              <li key={event.id}>
                <EventRow
                  event={event}
                  active={selectedEventId === event.id}
                  onSelect={() => {
                    setSelectedEventId(event.id)
                    setSelectedSpanId('')
                  }}
                />
              </li>
            ))}
          </ol>
        ) : (
          <EmptyState title="No live events yet.">
            Send a message to watch the agent&apos;s real events arrive.
          </EmptyState>
        )}
      </section>

      {trace ? (
        <section className="execution__section">
          <h3>
            Captured spans <span>{trace.spans.length}</span>
          </h3>
          <p className="execution__note">
            Server-side spans from the same LangGraph run. Names, timings,
            statuses, and allowlisted facts; prompt/response/chunk text is
            bounded and redacted in the Execution stages above.
          </p>
          <ul className="execution__spans">
            {trace.spans.map((span) => (
              <li key={span.id}>
                <SpanRow
                  span={span}
                  active={selectedSpanId === span.id}
                  onSelect={() => {
                    setSelectedSpanId(span.id)
                    setSelectedEventId('')
                  }}
                />
              </li>
            ))}
          </ul>
          <div className="execution__meta">
            <div>
              <span>Status</span>
              <strong>{trace.status}</strong>
            </div>
            <div>
              <span>Verification</span>
              <strong>{trace.verification ?? '—'}</strong>
            </div>
            <div>
              <span>Score</span>
              <strong>{trace.score ?? '—'}</strong>
            </div>
            <div>
              <span>Request</span>
              <strong>
                <code>{trace.request_id || '—'}</code>
              </strong>
            </div>
          </div>
        </section>
      ) : null}

      {traceError ? (
        <p className="execution__note execution__note--warn">{traceError}</p>
      ) : null}

      {selectedEvent ? (
        <section className="execution__inspector">
          <header className="execution__inspector-head">
            <h3>{selectedEvent.label}</h3>
            <StudioPill tone={executionTone(selectedEvent.status)}>
              {selectedEvent.status}
            </StudioPill>
          </header>
          <p className="execution__summary-text">{selectedEvent.summary}</p>
          <dl className="execution__meta">
            <div>
              <span>Sequence</span>
              <strong>{selectedEvent.sequence}</strong>
            </div>
            <div>
              <span>Type</span>
              <strong>{selectedEvent.event}</strong>
            </div>
            <div>
              <span>Time</span>
              <strong>{formatClock(selectedEvent.at)}</strong>
            </div>
            <div>
              <span>Request</span>
              <strong>
                <code>{selectedEvent.requestId || '—'}</code>
              </strong>
            </div>
            <div>
              <span>Turn</span>
              <strong>
                <code>{selectedEvent.turnId || '—'}</code>
              </strong>
            </div>
          </dl>
          <details className="execution__details" open>
            <summary>Structured payload</summary>
            <KeyValueList data={selectedEvent.payload} />
          </details>
        </section>
      ) : null}

      {selectedSpan ? (
        <section className="execution__inspector">
          <header className="execution__inspector-head">
            <h3>
              {selectedSpan.kind} · {selectedSpan.name}
            </h3>
            <StudioPill tone={toneForStatus(selectedSpan.status)}>
              {selectedSpan.status}
            </StudioPill>
          </header>
          <dl className="execution__meta">
            <div>
              <span>Source</span>
              <strong>{selectedSpan.source || '—'}</strong>
            </div>
            <div>
              <span>Duration</span>
              <strong>{formatMs(selectedSpan.duration_ms)}</strong>
            </div>
            <div>
              <span>Started</span>
              <strong>{formatClock(selectedSpan.started_at)}</strong>
            </div>
            <div>
              <span>Ended</span>
              <strong>
                {selectedSpan.ended_at
                  ? formatClock(selectedSpan.ended_at)
                  : 'running'}
              </strong>
            </div>
            <div>
              <span>Error</span>
              <strong>{selectedSpan.error_type ?? 'none'}</strong>
            </div>
          </dl>
          <details className="execution__details" open>
            <summary>
              Allowlisted attributes ({Object.keys(selectedSpan.attributes).length})
            </summary>
            {Object.keys(selectedSpan.attributes).length ? (
              <KeyValueList data={selectedSpan.attributes} />
            ) : (
              <p className="execution__note">No attributes recorded.</p>
            )}
          </details>
        </section>
      ) : null}

      {!selectedEvent && !selectedSpan ? (
        <p className="execution__note">
          Select a live event or captured span to inspect its structured
          payload. Span state changes describe keys and sizes, never their
          values; the Execution stages above show the bounded, redacted content
          capture.
        </p>
      ) : null}
    </aside>
  )
}
