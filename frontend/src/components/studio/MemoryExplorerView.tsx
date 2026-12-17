import { useState } from 'react'
import type { FormEvent } from 'react'

import {
  getStudioMemoryRecords,
  getStudioSession,
  getStudioSessionCheckpoints,
  listStudioSessions,
} from '../../api/studio'
import type {
  StudioCheckpointsResponse,
  StudioMemoryRecordsResponse,
  StudioSessionDetailResponse,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import { asRecord, formatDateTime, valueText } from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioCard,
  StudioPill,
  StudioStat,
  StudioViewHeader,
  TagList,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

function historyTurnText(turn: Record<string, unknown>): {
  user: string
  assistant: string
  verification: string
} {
  const assistant = asRecord(turn.assistant)
  return {
    user: truncate(valueText(turn.user, '(no user text)'), 220),
    assistant: truncate(valueText(assistant.content, '(no assistant text)'), 280),
    verification: valueText(assistant.verification, 'unknown'),
  }
}

export default function MemoryExplorerView() {
  const sessions = useStudioResource(() => listStudioSessions(50))
  const records = useStudioResource(() => getStudioMemoryRecords({ limit: 50 }))

  const [selectedSessionId, setSelectedSessionId] = useState('')
  const [detail, setDetail] = useState<StudioSessionDetailResponse | null>(null)
  const [checkpoints, setCheckpoints] = useState<StudioCheckpointsResponse | null>(null)
  const [detailBusy, setDetailBusy] = useState(false)
  const [detailError, setDetailError] = useState('')

  const [query, setQuery] = useState('')
  const [sessionFilter, setSessionFilter] = useState('')
  const [memoryResult, setMemoryResult] = useState<StudioMemoryRecordsResponse | null>(null)
  const [memoryBusy, setMemoryBusy] = useState(false)
  const [memoryError, setMemoryError] = useState('')

  async function openSession(sessionId: string): Promise<void> {
    setSelectedSessionId(sessionId)
    setDetailBusy(true)
    setDetailError('')
    try {
      const [nextDetail, nextCheckpoints] = await Promise.all([
        getStudioSession(sessionId),
        getStudioSessionCheckpoints(sessionId, 20),
      ])
      setDetail(nextDetail)
      setCheckpoints(nextCheckpoints)
    } catch (caught) {
      setDetail(null)
      setCheckpoints(null)
      setDetailError(
        caught instanceof Error ? caught.message : 'Unable to load session detail.',
      )
    } finally {
      setDetailBusy(false)
    }
  }

  function refreshAll(): void {
    sessions.reload()
    records.reload()
    if (selectedSessionId) void openSession(selectedSessionId)
  }

  async function searchMemory(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setMemoryBusy(true)
    setMemoryError('')
    try {
      const result = await getStudioMemoryRecords({
        query: query.trim() || undefined,
        sessionId: sessionFilter.trim() || undefined,
        limit: 50,
      })
      setMemoryResult(result)
    } catch (caught) {
      setMemoryError(
        caught instanceof Error ? caught.message : 'Unable to load memory records.',
      )
    } finally {
      setMemoryBusy(false)
    }
  }

  const sessionData = sessions.data
  const memoryData = memoryResult ?? records.data

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Module 05"
        title="Memory & State Explorer"
        description="Caller-owned sessions, public history projections, checkpoint metadata, and tenant/principal-scoped memory records."
        onRefresh={refreshAll}
        busy={sessions.busy || records.busy || detailBusy}
      />

      {sessions.error ? (
        <InlineError message={sessions.error} onRetry={sessions.reload} />
      ) : null}
      {sessions.busy && !sessionData ? (
        <div className="studio__loading"><span className="spinner" aria-hidden="true" />Loading caller sessions…</div>
      ) : null}

      {sessionData ? (
        <StudioCard
          title="Caller sessions"
          subtitle={
            sessionData.available
              ? `${sessionData.count} session(s) · ${sessionData.store_backend || 'store'}${sessionData.durable ? ' · durable' : ' · process-local'}`
              : undefined
          }
          wide
        >
          {!sessionData.available ? (
            <UnavailableNotice reason={sessionData.reason || 'Session store is not configured.'} />
          ) : sessionData.sessions.length ? (
            <>
              <div className="studio__stats">
                <StudioStat label="Sessions" value={sessionData.count} />
                <StudioStat
                  label="Storage"
                  value={
                    <StudioPill tone={sessionData.durable ? 'ok' : 'info'}>
                      {sessionData.durable ? 'Durable' : 'Process-local'}
                    </StudioPill>
                  }
                />
                <StudioStat label="Backend" value={sessionData.store_backend || '—'} />
              </div>
              <div className="studio__table">
                <div className="studio__row studio__row--head studio__row--sessions">
                  <span>Session</span>
                  <span>Updated</span>
                  <span>Turns</span>
                  <span>Flags</span>
                  <span />
                </div>
                {sessionData.sessions.map((item) => (
                  <div
                    className={classNames(
                      'studio__row studio__row--sessions',
                      selectedSessionId === item.session_id && 'studio__row--selected',
                    )}
                    key={item.session_id}
                  >
                    <div className="studio__cell-stack">
                      <code>{item.session_id}</code>
                      <span className="studio__muted">
                        created {formatDateTime(item.created_at)}
                      </span>
                    </div>
                    <span>{formatDateTime(item.updated_at)}</span>
                    <span>{item.turn_count}</span>
                    <span className="studio__checks">
                      {item.demo_mode ? <StudioPill tone="info">demo</StudioPill> : null}
                      {item.has_pending_approval ? <StudioPill tone="warn">pending approval</StudioPill> : null}
                      {!item.demo_mode && !item.has_pending_approval ? <span className="studio__muted">—</span> : null}
                    </span>
                    <span>
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => void openSession(item.session_id)}
                        disabled={detailBusy}
                      >
                        {selectedSessionId === item.session_id ? 'Reload' : 'Inspect'}
                      </button>
                    </span>
                  </div>
                ))}
              </div>
              <p className="studio__muted">{sessionData.note || ''}</p>
            </>
          ) : (
            <EmptyState title="No sessions for this access context yet.">
              Start a Chat conversation to create a caller-scoped session.
            </EmptyState>
          )}
        </StudioCard>
      ) : null}

      {detailError ? <InlineError message={detailError} /> : null}
      {detailBusy ? (
        <div className="studio__loading"><span className="spinner" aria-hidden="true" />Loading session detail and checkpoints…</div>
      ) : null}

      {detail ? (
        <div className="studio__grid studio__grid--two">
          <StudioCard
            title="Session state summary"
            subtitle={detail.note || 'State keys and counts only; internal values are not exposed.'}
          >
            {!detail.available ? (
              <UnavailableNotice reason={detail.reason || 'Session unavailable.'} />
            ) : (
              <>
                <div className="studio__stats">
                  <StudioStat label="Fields" value={detail.state_summary.field_count} />
                  <StudioStat label="Messages" value={detail.state_summary.message_count} />
                  <StudioStat
                    label="Pending approval"
                    value={
                      <StudioPill tone={detail.state_summary.has_pending_approval ? 'warn' : 'ok'}>
                        {detail.state_summary.has_pending_approval ? 'Yes' : 'No'}
                      </StudioPill>
                    }
                  />
                  <StudioStat label="History turns" value={detail.session.turn_count} />
                </div>
                <h4 className="studio__subhead">State keys</h4>
                <TagList values={detail.state_summary.keys} emptyLabel="No state keys." />
                {detail.state_summary.pending_approval_tools?.length ? (
                  <>
                    <h4 className="studio__subhead">Pending approval tools</h4>
                    <TagList values={detail.state_summary.pending_approval_tools} />
                  </>
                ) : null}
                <p className="studio__muted">
                  {detail.state_summary.note || ''}
                  {detail.projection ? ` Projection: ${detail.projection}.` : ''}
                </p>
              </>
            )}
          </StudioCard>

          <StudioCard
            title="Session detail"
            subtitle={`Session ${detail.session.session_id}`}
          >
            <dl className="studio__kv">
              <div className="studio__kv-row"><dt>Demo mode</dt><dd>{detail.session.demo_mode ? 'Yes' : 'No'}</dd></div>
              <div className="studio__kv-row"><dt>Created</dt><dd>{formatDateTime(detail.session.created_at)}</dd></div>
              <div className="studio__kv-row"><dt>Updated</dt><dd>{formatDateTime(detail.session.updated_at)}</dd></div>
            </dl>
            <h4 className="studio__subhead">Projected history</h4>
            {detail.session.history.length ? (
              <div className="studio__list">
                {detail.session.history.map((turn, index) => {
                  const text = historyTurnText(turn)
                  return (
                    <div className="studio__list-item" key={String(turn.id ?? index)}>
                      <div className="studio__row-between">
                        <strong>User</strong>
                        <span className="studio__muted">{formatDateTime(turn.created_at)}</span>
                      </div>
                      <span>{text.user}</span>
                      <div className="studio__row-between">
                        <strong>Assistant</strong>
                        <StudioPill tone={text.verification === 'verified' ? 'ok' : 'muted'}>
                          {text.verification}
                        </StudioPill>
                      </div>
                      <span className="studio__muted">{text.assistant}</span>
                    </div>
                  )
                })}
              </div>
            ) : (
              <p className="studio__muted">No completed history turns in this session.</p>
            )}
          </StudioCard>
        </div>
      ) : null}

      {checkpoints ? (
        <StudioCard
          title="Checkpoint metadata"
          subtitle={`Session ${checkpoints.session_id}`}
          wide
        >
          {!checkpoints.available ? (
            <UnavailableNotice reason={checkpoints.reason || 'No checkpointer configured.'} />
          ) : checkpoints.checkpoints.length ? (
            <div className="studio__list">
              {checkpoints.checkpoints.map((item) => (
                <div className="studio__list-item" key={item.checkpoint_id}>
                  <div className="studio__row-between">
                    <code>{item.checkpoint_id || '(no checkpoint id)'}</code>
                    <span className="studio__checks">
                      <StudioPill tone="info">step {item.step ?? '—'}</StudioPill>
                      {item.source ? <StudioPill tone="muted">{item.source}</StudioPill> : null}
                    </span>
                  </div>
                  <span className="studio__muted">
                    Parent: {item.parent_checkpoint_id || '—'} · {item.channel_count} channel(s) ·{' '}
                    {item.pending_write_count} pending write(s) · {formatDateTime(item.created_at)}
                  </span>
                  {item.pending_write_count > 0 ? (
                    <div className="studio__tags">
                      {Object.entries(item.pending_write_channels).map(([channel, count]) => (
                        <span className="studio__tag" key={channel}>{channel} ×{count}</span>
                      ))}
                    </div>
                  ) : null}
                  {item.channels.length ? (
                    <details className="studio__details">
                      <summary>Channel names ({item.channels.length})</summary>
                      <TagList values={item.channels} />
                    </details>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No checkpoints stored for this session yet." />
          )}
          <p className="studio__muted">{checkpoints.note || ''}</p>
        </StudioCard>
      ) : null}

      <StudioCard
        title="Scoped memory records"
        subtitle="Listed or searched only within your tenant and principal."
        wide
      >
        <form className="studio__form studio__form--row" onSubmit={(event) => void searchMemory(event)}>
          <label className="studio__field">
            <span>Search query (empty lists records)</span>
            <input
              type="text"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="e.g. VPN installation"
              maxLength={2000}
            />
          </label>
          <label className="studio__field">
            <span>Session filter (optional)</span>
            <input
              type="text"
              value={sessionFilter}
              onChange={(event) => setSessionFilter(event.target.value)}
              placeholder="session id"
            />
          </label>
          <div className="studio__form-actions">
            <button type="submit" className="studio__button" disabled={memoryBusy}>
              {memoryBusy ? 'Searching…' : 'Load records'}
            </button>
            <button
              type="button"
              className="studio__button studio__button--ghost"
              onClick={() => {
                setQuery('')
                setSessionFilter('')
                setMemoryResult(null)
                setMemoryError('')
                records.reload()
              }}
              disabled={memoryBusy}
            >
              Reset
            </button>
          </div>
        </form>
        {memoryError ? <InlineError message={memoryError} /> : null}
        {records.error && !memoryData ? (
          <InlineError message={records.error} onRetry={records.reload} />
        ) : null}
        {records.busy && !memoryData ? (
          <div className="studio__loading"><span className="spinner" aria-hidden="true" />Loading scoped memory…</div>
        ) : null}
        {memoryData ? (
          !memoryData.available ? (
            <UnavailableNotice reason={memoryData.reason || 'Platform memory store is not configured.'} />
          ) : memoryData.records.length ? (
            <>
              <div className="studio__stats">
                <StudioStat label="Records" value={memoryData.count} />
                <StudioStat label="Mode" value={memoryData.mode} />
                <StudioStat
                  label="Tenant scoped"
                  value={
                    <StudioPill tone={memoryData.tenant_scoped ? 'ok' : 'muted'}>
                      {memoryData.tenant_scoped ? 'Yes' : 'No'}
                    </StudioPill>
                  }
                />
              </div>
              <div className="studio__list">
                {memoryData.records.map((record) => (
                  <div className="studio__list-item" key={record.id}>
                    <div className="studio__row-between">
                      <strong>{record.role || 'record'} · {record.session_id}</strong>
                      <span className="studio__muted">{formatDateTime(record.created_at)}</span>
                    </div>
                    <span>{truncate(valueText(record.content, ''), 400)}</span>
                    <details className="studio__details">
                      <summary>Record metadata</summary>
                      <KeyValueList data={asRecord(record)} />
                    </details>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <EmptyState title={memoryData.query ? 'No matching memory records.' : 'No memory records for this access context.'} />
          )
        ) : null}
        {memoryData?.note ? <p className="studio__muted">{memoryData.note}</p> : null}
      </StudioCard>
    </div>
  )
}
