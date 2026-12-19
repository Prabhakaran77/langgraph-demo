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
import {
  asRecord,
  humanizeKey,
  valueText,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  StudioViewHeader,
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

function roleLabel(role: string): string {
  const value = role.toLowerCase()
  if (value === 'user') return 'You'
  if (value === 'assistant') return 'Assistant'
  if (value === 'system') return 'System'
  return humanizeKey(role || 'Memory')
}

function verificationLabel(verification: string): {
  label: string
  tone: 'ok' | 'warn' | 'muted'
} {
  if (verification === 'verified') return { label: 'Checked', tone: 'ok' }
  if (verification === 'failed') return { label: 'Needs review', tone: 'warn' }
  return { label: humanizeKey(verification || 'Unknown'), tone: 'muted' }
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
        caught instanceof Error ? caught.message : 'Unable to open this conversation.',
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
        caught instanceof Error ? caught.message : 'Unable to load saved memories.',
      )
    } finally {
      setMemoryBusy(false)
    }
  }

  const sessionData = sessions.data
  const memoryData = memoryResult ?? records.data
  const selectedSession =
    sessionData?.sessions.find((item) => item.session_id === selectedSessionId) ??
    null

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Remember and resume"
        title="Memory & State"
        description="See how the agent remembers conversations and saved state. Open a conversation to look inside, or search your saved memories."
        onRefresh={refreshAll}
        busy={sessions.busy || records.busy || detailBusy}
      />

      {sessions.error ? (
        <InlineError message={sessions.error} onRetry={sessions.reload} />
      ) : null}
      {sessions.busy && !sessionData ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading your conversations…
        </div>
      ) : null}

      {sessionData ? (
        <div className="learn-lab">
          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">1</span>
              <div>
                <h3>Your conversations</h3>
                <p>
                  Open a conversation to see what the agent remembered and where
                  it can resume. Only your own conversations appear here.
                </p>
              </div>
            </header>
            {!sessionData.available ? (
              <UnavailableNotice
                title="Conversation storage unavailable"
                reason="Conversation history is not available on this runtime."
              />
            ) : sessionData.sessions.length ? (
              <div className="learn-upload-list">
                {sessionData.sessions.map((item, index) => {
                  const active = selectedSessionId === item.session_id
                  return (
                    <article
                      className={classNames(
                        'learn-upload-card',
                        active && 'learn-upload-card--active',
                      )}
                      key={item.session_id}
                    >
                      <div className="learn-upload-card__top">
                        <div>
                          <strong>Conversation {index + 1}</strong>
                          <span className="studio__muted">
                            {item.demo_mode
                              ? 'Self-correction demo conversation'
                              : 'Standard conversation'}
                          </span>
                        </div>
                        <div className="learn-upload-card__actions">
                          {item.has_pending_approval ? (
                            <StudioPill tone="warn">Waiting for approval</StudioPill>
                          ) : null}
                          <button
                            type="button"
                            className="studio__button studio__button--ghost studio__button--small"
                            onClick={() => void openSession(item.session_id)}
                            disabled={detailBusy}
                          >
                            {active ? 'Reload' : 'Open'}
                          </button>
                        </div>
                      </div>
                      <details className="studio__details">
                        <summary>Technical details for this conversation</summary>
                        <KeyValueList
                          data={{
                            session_id: item.session_id,
                            created_at: item.created_at,
                            updated_at: item.updated_at,
                            turn_count: item.turn_count,
                            demo_mode: item.demo_mode,
                            has_history: item.has_history,
                            has_pending_approval: item.has_pending_approval,
                            store_backend: sessionData.store_backend || '',
                            durable: sessionData.durable ?? false,
                            note: sessionData.note || '',
                          }}
                        />
                      </details>
                    </article>
                  )
                })}
              </div>
            ) : (
              <EmptyState title="No conversations yet.">
                Start a chat to create your first conversation. It will appear
                here so you can look inside it.
              </EmptyState>
            )}
          </section>

          {detailError ? <InlineError message={detailError} /> : null}
          {detailBusy ? (
            <div className="studio__loading">
              <span className="spinner" aria-hidden="true" />
              Loading conversation details…
            </div>
          ) : null}

          {detail ? (
            <div className="learn-grid learn-grid--two">
              <section className="learn-panel">
                <header className="learn-panel__head">
                  <span className="learn-step-badge">2</span>
                  <div>
                    <h3>What the agent remembers</h3>
                    <p>
                      A summary of the conversation state. Internal values are
                      never exposed.
                    </p>
                  </div>
                </header>
                {!detail.available ? (
                  <UnavailableNotice
                    title="Conversation unavailable"
                    reason="This conversation could not be loaded."
                  />
                ) : (
                  <>
                    <dl className="learn-facts">
                      <div>
                        <dt>Waiting for approval</dt>
                        <dd>
                          <StudioPill
                            tone={
                              detail.state_summary.has_pending_approval
                                ? 'warn'
                                : 'ok'
                            }
                          >
                            {detail.state_summary.has_pending_approval
                              ? 'Yes'
                              : 'No'}
                          </StudioPill>
                        </dd>
                      </div>
                      <div>
                        <dt>Messages remembered</dt>
                        <dd>{detail.state_summary.message_count}</dd>
                      </div>
                      <div>
                        <dt>Conversation turns</dt>
                        <dd>{detail.session.turn_count}</dd>
                      </div>
                    </dl>
                    {detail.state_summary.pending_approval_tools?.length ? (
                      <div className="learn-note learn-note--warn">
                        <strong>Approval needed before continuing</strong>
                        <p>
                          {detail.state_summary.pending_approval_tools
                            .map((tool) => humanizeKey(tool))
                            .join(', ')}
                        </p>
                      </div>
                    ) : null}
                    <p className="studio__muted">
                      {detail.state_summary.note ||
                        'Only the shape of the saved state is shown here.'}
                    </p>
                    <details className="studio__details">
                      <summary>
                        Technical details: state keys and conversation record
                      </summary>
                      <KeyValueList
                        data={{
                          session_id: detail.session.session_id,
                          demo_mode: detail.session.demo_mode,
                          created_at: detail.session.created_at,
                          updated_at: detail.session.updated_at,
                          state_keys: detail.state_summary.keys,
                          projection: detail.projection || '',
                          note: detail.note || '',
                        }}
                      />
                    </details>
                  </>
                )}
              </section>

              <section className="learn-panel">
                <header className="learn-panel__head">
                  <span className="learn-step-badge">3</span>
                  <div>
                    <h3>Conversation history</h3>
                    <p>
                      The messages the agent keeps in this conversation, in
                      order.
                    </p>
                  </div>
                </header>
                {detail.session.history.length ? (
                  <div className="studio__list">
                    {detail.session.history.map((turn, index) => {
                      const text = historyTurnText(turn)
                      const check = verificationLabel(text.verification)
                      return (
                        <div
                          className="studio__list-item"
                          key={String(turn.id ?? index)}
                        >
                          <div className="studio__row-between">
                            <strong>You</strong>
                          </div>
                          <span>{text.user}</span>
                          <div className="studio__row-between">
                            <strong>Assistant</strong>
                            <StudioPill tone={check.tone}>{check.label}</StudioPill>
                          </div>
                          <span className="studio__muted">{text.assistant}</span>
                          <details className="studio__details">
                            <summary>Technical details for this turn</summary>
                            <KeyValueList data={asRecord(turn)} />
                          </details>
                        </div>
                      )
                    })}
                  </div>
                ) : (
                  <EmptyState title="No completed messages yet.">
                    Finish a chat turn to see it recorded here.
                  </EmptyState>
                )}
              </section>
            </div>
          ) : null}

          {checkpoints ? (
            <section className="learn-panel">
              <header className="learn-panel__head">
                <span className="learn-step-badge">4</span>
                <div>
                  <h3>Saved checkpoints</h3>
                  <p>
                    A checkpoint is a snapshot the agent can resume from if a
                    conversation pauses or needs approval.
                  </p>
                </div>
              </header>
              {!checkpoints.available ? (
                <UnavailableNotice
                  title="Checkpoints unavailable"
                  reason="No checkpoint storage is configured on this runtime."
                />
              ) : checkpoints.checkpoints.length ? (
                <div className="learn-stack">
                  {checkpoints.checkpoints.map((item, index) => (
                    <article
                      className="learn-upload-card"
                      key={item.checkpoint_id}
                    >
                      <div className="learn-upload-card__top">
                        <div>
                          <strong>Checkpoint {index + 1}</strong>
                          <span className="studio__muted">
                            {item.pending_write_count > 0
                              ? 'Waiting for something to be saved'
                              : 'Saved snapshot of the conversation'}
                          </span>
                        </div>
                        <StudioPill tone="info">
                          {selectedSession ? 'From this conversation' : 'Snapshot'}
                        </StudioPill>
                      </div>
                      <details className="studio__details">
                        <summary>Technical details for this checkpoint</summary>
                        <KeyValueList
                          data={{
                            checkpoint_id:
                              item.checkpoint_id || '(no checkpoint id)',
                            parent_checkpoint_id:
                              item.parent_checkpoint_id || '',
                            checkpoint_ns: item.checkpoint_ns,
                            source: item.source,
                            step: item.step,
                            created_at: item.created_at,
                            channel_count: item.channel_count,
                            channels: item.channels,
                            pending_write_count: item.pending_write_count,
                            pending_write_channels:
                              item.pending_write_channels,
                            note: checkpoints.note || '',
                          }}
                        />
                      </details>
                    </article>
                  ))}
                </div>
              ) : (
                <EmptyState title="No saved checkpoints yet.">
                  Checkpoints appear after a conversation saves state.
                </EmptyState>
              )}
            </section>
          ) : null}

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">5</span>
              <div>
                <h3>Search your saved memories</h3>
                <p>
                  Search what the agent stored from your conversations. Nothing
                  outside your own account is searched.
                </p>
              </div>
            </header>
            <form
              className="studio__form"
              onSubmit={(event) => void searchMemory(event)}
            >
              <label className="studio__field">
                <span>Search words (leave empty to list recent memories)</span>
                <input
                  type="text"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="e.g. VPN installation"
                  maxLength={2000}
                />
              </label>
              <details className="studio__details">
                <summary>Advanced filter: limit to one conversation</summary>
                <label className="studio__field">
                  <span>Conversation ID</span>
                  <input
                    type="text"
                    value={sessionFilter}
                    onChange={(event) => setSessionFilter(event.target.value)}
                    placeholder="Optional conversation ID"
                  />
                </label>
              </details>
              <div className="studio__form-actions">
                <button
                  type="submit"
                  className="studio__button"
                  disabled={memoryBusy}
                >
                  {memoryBusy ? 'Searching…' : 'Search memories'}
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
              <div className="studio__loading">
                <span className="spinner" aria-hidden="true" />
                Loading saved memories…
              </div>
            ) : null}
            {memoryData ? (
              !memoryData.available ? (
                <UnavailableNotice
                  title="Saved memories unavailable"
                  reason="The memory store is not configured on this runtime."
                />
              ) : memoryData.records.length ? (
                <>
                  <div className="learn-result-head">
                    <div>
                      <p className="learn-kicker">Saved memories</p>
                      <h4>
                        {memoryData.query
                          ? `Matches for “${memoryData.query}”`
                          : 'Recent memories'}
                      </h4>
                    </div>
                  </div>
                  <div className="learn-stack">
                    {memoryData.records.map((record) => (
                      <article className="learn-upload-card" key={record.id}>
                        <div className="learn-upload-card__top">
                          <div>
                            <strong>{roleLabel(record.role)}</strong>
                            <span className="studio__muted">
                              Saved memory from a conversation
                            </span>
                          </div>
                        </div>
                        <p>{truncate(valueText(record.content, ''), 400)}</p>
                        <details className="studio__details">
                          <summary>Technical details for this memory</summary>
                          <KeyValueList data={asRecord(record)} />
                        </details>
                      </article>
                    ))}
                  </div>
                  <details className="studio__details">
                    <summary>Technical details: search mode and scope</summary>
                    <KeyValueList
                      data={{
                        count: memoryData.count,
                        mode: memoryData.mode,
                        query: memoryData.query,
                        session_id: memoryData.session_id ?? null,
                        tenant_scoped: memoryData.tenant_scoped ?? false,
                        note: memoryData.note || '',
                      }}
                    />
                  </details>
                </>
              ) : (
                <EmptyState
                  title={
                    memoryData.query
                      ? 'No matching memories.'
                      : 'No saved memories yet.'
                  }
                >
                  {memoryData.query
                    ? 'Try different words or clear the search.'
                    : 'Memories appear after the agent saves something from a conversation.'}
                </EmptyState>
              )
            ) : null}
          </section>
        </div>
      ) : null}
    </div>
  )
}
