import { useCallback, useEffect, useState } from 'react'

import {
  getInspectorPerformance,
  getStudioMemoryRecords,
  getStudioSession,
  getStudioSessionCheckpoints,
  getStudioTools,
  getStudioWorkflow,
  listStudioSessions,
} from '../../api/studio'
import type {
  StudioCheckpointItem,
  StudioInspectorPerformance,
  StudioMemoryRecord,
  StudioRerankSummary,
  StudioSessionDetailResponse,
  StudioSessionsResponse,
  StudioTraceDetail,
  StudioToolsResponse,
  StudioWorkflowResponse,
} from '../../api/studio'
import type { UiMessage } from '../../api/types'
import { classNames, errorText } from '../../lib/format'
import {
  formatCostUsd,
  formatDateTime,
  formatMs,
  formatNumber,
  formatTokens,
  toneForStatus,
} from '../../lib/studio'
import type { ExecutionEvent, ExecutionStatus } from '../../lib/execution'
import {
  EmptyState,
  InlineError,
  StudioPill,
} from '../studio/StudioUi'
import RerankComparisonPanel from '../studio/RerankComparisonPanel'
import {
  CopyButton,
  InspectorSection,
  JsonBlock,
  StatusPill,
  UnavailableLine,
} from './InspectorShared'

// ---------------------------------------------------------------------------
// Chat tab: pick any message and load its actual trace
// ---------------------------------------------------------------------------

export function InspectorChatTab({
  messages,
  inspectedMessageId,
  onInspectMessage,
  trace,
  traceError,
}: {
  messages: UiMessage[]
  inspectedMessageId: string
  onInspectMessage: (id: string) => void
  trace: StudioTraceDetail | null
  traceError: string
}) {
  const assistantMessages = messages.filter((item) => item.role === 'assistant')
  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Messages in this conversation"
        subtitle="Select a prior assistant message to load its actual request trace."
      >
        {assistantMessages.length ? (
          <div className="inspector__message-list">
            {assistantMessages.map((message, index) => {
              const assistant = message.assistant
              const hasTrace = Boolean(assistant?.trace_id || assistant?.request_id || assistant?.turn_id)
              return (
                <button
                  key={message.id}
                  type="button"
                  className={classNames(
                    'inspector__message-row',
                    inspectedMessageId === message.id && 'is-active',
                  )}
                  onClick={() => onInspectMessage(message.id)}
                  disabled={!assistant || message.pending}
                >
                  <span className="inspector__message-index">#{index + 1}</span>
                  <span className="inspector__message-body">
                    <strong>{message.content.slice(0, 120) || 'Assistant response'}{message.content.length > 120 ? '…' : ''}</strong>
                    <span>
                      {assistant?.trace_id
                        ? `trace ${assistant.trace_id}`
                        : hasTrace
                          ? `turn ${assistant?.turn_id || assistant?.request_id}`
                          : 'no trace id recorded'}{' '}
                      · {formatDateTime(assistant?.completed_at || message.createdAt)}
                    </span>
                  </span>
                  {inspectedMessageId === message.id ? (
                    <StudioPill tone="info">selected</StudioPill>
                  ) : null}
                </button>
              )
            })}
          </div>
        ) : (
          <EmptyState title="No assistant messages yet.">
            Send a message, then select it to inspect its real execution.
          </EmptyState>
        )}
        {traceError ? <InlineError message={traceError} /> : null}
        {trace ? (
          <p className="studio__muted">
            Loaded trace <code>{trace.trace_id}</code> with {trace.stage_count ?? trace.stages?.length ?? 0} lifecycle stage(s) and {trace.span_count} span(s).
          </p>
        ) : null}
      </InspectorSection>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Execution trace tab
// ---------------------------------------------------------------------------

export function InspectorTraceTab({
  trace,
  traceError,
  events,
  status,
  streaming,
}: {
  trace: StudioTraceDetail | null
  traceError: string
  events: ExecutionEvent[]
  status: ExecutionStatus
  streaming: boolean
}) {
  if (!trace) {
    return (
      <div className="inspector__stack">
        {traceError ? <InlineError message={traceError} /> : null}
        <InspectorSection
          title="Live execution"
          subtitle={
            streaming
              ? 'The turn is still running; the stored trace appears after completion.'
              : 'No stored trace selected for this turn yet.'
          }
        >
          <div className="inspector__stats">
            <div><span>Status</span><strong>{status}</strong></div>
            <div><span>Live events</span><strong>{events.length}</strong></div>
          </div>
          {events.length ? (
            <div className="inspector__step-list">
              {events.map((event) => (
                <div className="inspector__step" key={event.id}>
                  <div>
                    <span className="inspector__event-seq">{event.sequence}</span>
                    <StatusPill status={event.status} />
                    <strong>{event.label}</strong>
                    <span className="studio__muted">{event.at}</span>
                  </div>
                  <span>{event.summary}</span>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No execution events captured yet.">
              Send a chat message or select a prior assistant message.
            </EmptyState>
          )}
        </InspectorSection>
      </div>
    )
  }

  const stages = trace.stages ?? []
  const routing = trace.routing
  const spans = trace.spans ?? []

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Execution summary"
        subtitle={`Trace ${trace.trace_id}`}
        actions={<CopyButton text={trace.trace_id} label="Copy trace ID" />}
      >
        <div className="inspector__stats">
          <div><span>Status</span><strong><StatusPill status={trace.status} /></strong></div>
          <div><span>Duration</span><strong>{formatMs(trace.duration_ms)}</strong></div>
          <div><span>Model</span><strong>{trace.model || '—'}</strong></div>
          <div><span>Session</span><strong>{trace.session_id || '—'}</strong></div>
          <div><span>Request</span><strong>{trace.request_id || '—'}</strong></div>
          <div><span>Turn</span><strong>{trace.turn_id || '—'}</strong></div>
          <div><span>LLM calls</span><strong>{trace.llm_calls}</strong></div>
          <div><span>Tool calls</span><strong>{trace.tool_calls}</strong></div>
          <div><span>Nodes</span><strong>{trace.node_count}</strong></div>
          <div><span>Corrections</span><strong>{trace.correction_attempts}</strong></div>
          <div><span>Tokens</span><strong>{formatTokens(trace.token_totals?.total_tokens)}</strong></div>
          <div><span>Verification</span><strong>{trace.verification || 'not checked'}</strong></div>
        </div>
        <p className="studio__muted">
          Started {formatDateTime(trace.started_at)} · finished {formatDateTime(trace.finished_at)}
          {trace.error_type ? ` · error ${trace.error_type}` : ''}
        </p>
      </InspectorSection>

      <InspectorSection
        title="Lifecycle stages"
        subtitle="Only stages that actually ran (success, failed, or explicitly skipped by the runtime)."
      >
        {stages.length ? (
          <div className="inspector__step-list">
            {stages.map((stage) => (
              <details className="inspector__stage" key={stage.id}>
                <summary>
                  <StatusPill status={stage.status} />
                  <strong>{stage.label || stage.stage}</strong>
                  <span className="studio__muted">{formatMs(stage.duration_ms)}</span>
                  {stage.retries > 0 ? (
                    <StudioPill tone="warn">{stage.retries} retry</StudioPill>
                  ) : null}
                </summary>
                <div className="inspector__stage-body">
                  <p><strong>Stage key:</strong> <code>{stage.stage}</code></p>
                  {stage.input_summary ? <p><strong>Input:</strong> {stage.input_summary}</p> : null}
                  {stage.output_summary ? <p><strong>Output:</strong> {stage.output_summary}</p> : null}
                  {stage.errors?.length ? (
                    <p className="inspector__error-line"><strong>Errors:</strong> {stage.errors.join('; ')}</p>
                  ) : null}
                  <p className="studio__muted">
                    {formatDateTime(stage.started_at)} → {stage.ended_at ? formatDateTime(stage.ended_at) : 'running'}
                  </p>
                  {stage.metadata && Object.keys(stage.metadata).length ? (
                    <JsonBlock label="Stage metadata" value={stage.metadata} maxHeight={180} />
                  ) : null}
                </div>
              </details>
            ))}
          </div>
        ) : (
          <UnavailableLine>
            This trace has no recorded lifecycle stages; inspect the spans below.
          </UnavailableLine>
        )}
      </InspectorSection>

      <InspectorSection
        title="Routing decisions"
        subtitle="Rule, LLM, tool, and LangGraph conditional decisions with explicit reason availability."
      >
        {routing?.decisions?.length ? (
          <div className="inspector__stack inspector__stack--tight">
            {routing.decisions.map((decision, index) => (
              <div className="inspector__decision" key={`${decision.id || decision.source}-${index}`}>
                <div className="inspector__decision-head">
                  <StudioPill tone="info">{decision.source}</StudioPill>
                  <strong>{decision.decision}</strong>
                  <StudioPill tone={decision.reason_available ? 'ok' : 'muted'}>
                    {decision.reason_available ? 'reason captured' : 'reason unavailable'}
                  </StudioPill>
                </div>
                {decision.selected?.length ? (
                  <p><strong>Selected:</strong> {decision.selected.join(', ')}</p>
                ) : null}
                <p>
                  <strong>Reason:</strong>{' '}
                  {decision.reason || 'No explicit reason was returned by the runtime.'}
                </p>
                {decision.metadata && Object.keys(decision.metadata).length ? (
                  <JsonBlock label="Decision metadata" value={decision.metadata} maxHeight={160} />
                ) : null}
              </div>
            ))}
          </div>
        ) : (
          <UnavailableLine>
            No routing decisions were captured for this trace.
          </UnavailableLine>
        )}
        {routing?.not_captured?.length ? (
          <UnavailableLine>{routing.not_captured.join(' ')}</UnavailableLine>
        ) : null}
      </InspectorSection>

      <InspectorSection
        title="Spans"
        subtitle="Real callback, node-update, retrieval, tool, and LLM spans."
      >
        {spans.length ? (
          <div className="inspector__table-wrap">
            <table className="inspector__table">
              <thead>
                <tr>
                  <th>Kind</th>
                  <th>Name</th>
                  <th>Status</th>
                  <th>Duration</th>
                  <th>Source</th>
                  <th>Started</th>
                </tr>
              </thead>
              <tbody>
                {spans.map((span) => (
                  <tr key={span.id}>
                    <td>{span.kind}</td>
                    <td>{span.name}</td>
                    <td><StudioPill tone={toneForStatus(span.status)}>{span.status}</StudioPill></td>
                    <td>{formatMs(span.duration_ms)}</td>
                    <td>{span.source}</td>
                    <td>{formatDateTime(span.started_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="No spans captured for this trace." />
        )}
      </InspectorSection>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Prompt inspector
// ---------------------------------------------------------------------------

export function InspectorPromptTab({ trace }: { trace: StudioTraceDetail | null }) {
  if (!trace) {
    return (
      <EmptyState title="Select an assistant message or send a chat message.">
        The prompt inspector shows the exact provider-visible messages captured
        from the LLM callback for the selected trace.
      </EmptyState>
    )
  }
  const prompt = trace.prompt
  if (!prompt) {
    return (
      <UnavailableLine>
        Prompt capture is not available for this trace.
      </UnavailableLine>
    )
  }
  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Prompt Inspector"
        subtitle="Actual assembled request sections captured from the provider callback; never reconstructed."
      >
        {!prompt.available ? (
          <UnavailableLine>{prompt.reason}</UnavailableLine>
        ) : null}
        <UnavailableLine>
          Source: {prompt.tool_definitions_note} {prompt.calls[0]?.reconstructed === false ? 'Sections below are actual captured provider messages.' : ''}
        </UnavailableLine>
        {prompt.calls.map((call, callIndex) => (
          <details className="studio__details" key={`${call.id}-${callIndex}`} open={callIndex === 0}>
            <summary>
              <strong>{call.node}</strong> · {call.provider}/{call.model} ·{' '}
              {call.message_count} message(s) · {call.total_chars} chars ·{' '}
              <StatusPill status={call.status} />
              {call.reconstructed ? (
                <StudioPill tone="warn">reconstructed</StudioPill>
              ) : (
                <StudioPill tone="ok">actual request capture</StudioPill>
              )}
            </summary>
            <div className="inspector__stack inspector__stack--tight">
              <div className="inspector__stats">
                <div><span>Node</span><strong>{call.node}</strong></div>
                <div><span>Attempt</span><strong>{call.attempt}</strong></div>
                <div><span>Latency</span><strong>{formatMs(call.latency_ms)}</strong></div>
                <div><span>Usage</span><strong>{formatTokens(Number((call.usage as Record<string, unknown>)?.total_tokens ?? 0))} tokens</strong></div>
              </div>
              {call.parameters && Object.keys(call.parameters).length ? (
                <JsonBlock label="Generation parameters" value={call.parameters} maxHeight={140} />
              ) : null}
              {call.sections.map((section) => (
                <div className="inspector__prompt-section" key={`${call.id}-${section.index}`}>
                  <header>
                    <div>
                      <StudioPill tone={section.role === 'system' || section.role === 'developer' ? 'warn' : 'info'}>
                        {section.role}
                      </StudioPill>
                      <strong>{section.label}</strong>
                      <span className="studio__muted">
                        {section.chars} chars · tokens {section.tokens ?? 'not reported'}
                      </span>
                      <StudioPill tone={section.reconstructed ? 'warn' : 'ok'}>
                        {section.source}
                      </StudioPill>
                    </div>
                    <CopyButton text={section.content} />
                  </header>
                  <pre>{section.content}</pre>
                  {section.tool_calls?.length ? (
                    <JsonBlock label="Tool calls in message" value={section.tool_calls} maxHeight={160} />
                  ) : null}
                </div>
              ))}
              {call.response ? (
                <div className="inspector__prompt-section">
                  <header>
                    <div>
                      <StudioPill tone="info">response</StudioPill>
                      <strong>Model response</strong>
                    </div>
                    <CopyButton text={call.response} />
                  </header>
                  <pre>{call.response}</pre>
                </div>
              ) : null}
              {call.tool_calls?.length ? (
                <JsonBlock label="Returned tool calls" value={call.tool_calls} maxHeight={180} />
              ) : null}
              {call.error_type ? <InlineError message={call.error_type} /> : null}
            </div>
          </details>
        ))}
        {prompt.context_sections.length ? (
          <details className="studio__details">
            <summary>Retrieved / tool context assembly ({prompt.context_sections.length})</summary>
            {prompt.context_sections.map((item, index) => (
              <div className="inspector__prompt-section" key={index}>
                <header>
                  <div>
                    <StudioPill tone="info">assembled context</StudioPill>
                    <strong>{String(item.label || `Run ${index + 1}`)}</strong>
                  </div>
                  <CopyButton text={String(item.content || '')} />
                </header>
                <pre>{String(item.content || '')}</pre>
              </div>
            ))}
          </details>
        ) : null}
        <div className="inspector__result">
          <strong>Explicitly not captured</strong>
          <ul>
            {prompt.not_captured.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      </InspectorSection>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Retrieval inspector
// ---------------------------------------------------------------------------

export function InspectorRetrievalTab({ trace }: { trace: StudioTraceDetail | null }) {
  if (!trace) {
    return (
      <EmptyState title="Select an assistant message or send a chat message.">
        Retrieval details for the selected trace will appear here.
      </EmptyState>
    )
  }
  const debug = trace.debug
  if (!debug) {
    return (
      <UnavailableLine>
        No retrieval debug payload was captured for this trace.
      </UnavailableLine>
    )
  }
  const query = debug.query
  const runs = debug.retrieval?.runs ?? []
  const reranking = debug.reranking
  return (
    <div className="inspector__stack">
      <InspectorSection title="Query & transformations">
        <div className="inspector__stats">
          <div><span>Original query</span><strong>{query.original || '—'}</strong></div>
          <div><span>Retrieval queries</span><strong>{query.retrieval_queries?.length ?? 0}</strong></div>
          <div><span>Plan</span><strong>{query.plan ? 'captured' : 'not captured'}</strong></div>
        </div>
        {query.retrieval_queries?.length ? (
          <>
            {query.retrieval_queries.map((item, index) => (
              <p key={index} className="inspector__query-line">
                <code>{item}</code> <CopyButton text={item} />
              </p>
            ))}
          </>
        ) : (
          <UnavailableLine>No rewritten or transformed retrieval queries were recorded.</UnavailableLine>
        )}
        {query.transformations?.length ? (
          <JsonBlock label="Query transformations" value={query.transformations} maxHeight={200} />
        ) : null}
        {query.plan ? (
          <JsonBlock label="Execution plan" value={query.plan} maxHeight={240} />
        ) : null}
        {query.not_captured?.length ? (
          <UnavailableLine>{query.not_captured.join(' ')}</UnavailableLine>
        ) : null}
      </InspectorSection>

      <InspectorSection
        title="Retrieval runs"
        subtitle="Backend, strategy, filters, top-K, chunk scores, rerank and included/excluded context."
      >
        {runs.length ? (
          runs.map((run) => (
            <details className="studio__details" key={run.id} open>
              <summary>
                <strong>Run {run.attempt}</strong> · query “{run.query}” · {run.backend} ·{' '}
                {run.chunks?.length ?? 0} chunk(s) · {formatMs(run.latency_ms)}
              </summary>
              <div className="inspector__stack inspector__stack--tight">
                <div className="inspector__stats">
                  <div><span>Hits</span><strong>{run.hit_count ?? '—'}</strong></div>
                  <div><span>Candidates</span><strong>{run.candidate_count ?? '—'}</strong></div>
                  <div><span>Denied</span><strong>{run.denied_count ?? '—'}</strong></div>
                  <div><span>Top score</span><strong>{run.top_score ?? '—'}</strong></div>
                  <div><span>Policy</span><strong>{run.policy_version || '—'}</strong></div>
                  <div><span>Fallback</span><strong>{run.fallback_used == null ? '—' : run.fallback_used ? 'yes' : 'no'}</strong></div>
                </div>
                {run.filtered || run.citations?.length ? (
                  <JsonBlock
                    label="Filters / citations"
                    value={{ filtered: run.filtered, citations: run.citations }}
                    maxHeight={180}
                  />
                ) : null}
                {run.chunks?.length ? (
                  <div className="inspector__table-wrap">
                    <table className="inspector__table">
                      <thead>
                        <tr>
                          <th>Rank</th>
                          <th>Selection</th>
                          <th>Document / chunk</th>
                          <th>Page</th>
                          <th>Score</th>
                          <th>Rerank</th>
                          <th>Rank before → after</th>
                          <th>Backend</th>
                        </tr>
                      </thead>
                      <tbody>
                        {run.chunks.map((chunk) => (
                          <tr key={`${run.id}-${chunk.marker}-${chunk.chunk_id}`}>
                            <td>{chunk.rank}</td>
                            <td>
                              <StudioPill
                                tone={
                                  chunk.selection === 'included'
                                    ? 'ok'
                                    : chunk.selection === 'excluded'
                                      ? 'warn'
                                      : 'muted'
                                }
                              >
                                {chunk.selection || 'unknown'}
                              </StudioPill>
                            </td>
                            <td>
                              {chunk.title || chunk.document_id}
                              <br />
                              <code>{chunk.chunk_id}</code>
                            </td>
                            <td>{chunk.page ?? '—'}</td>
                            <td>{chunk.score ?? '—'}</td>
                            <td>{chunk.rerank_score ?? '—'}</td>
                            <td>
                              {chunk.rank_before ?? '—'} → {chunk.rank_after ?? '—'}
                            </td>
                            <td>{chunk.backend}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="studio__muted">No chunks returned for this run.</p>
                )}
                {run.chunks?.length ? (
                  <details className="studio__details">
                    <summary>Chunk contents</summary>
                    {run.chunks.map((chunk) => (
                      <div className="inspector__chunk" key={`${run.id}-${chunk.marker}-${chunk.chunk_id}`}>
                        <header>
                          <strong>{chunk.marker} · {chunk.title}</strong>
                          <CopyButton text={chunk.content} />
                        </header>
                        <p>
                          {chunk.content}
                          {chunk.content_truncated ? '…' : ''}
                        </p>
                      </div>
                    ))}
                  </details>
                ) : null}
              </div>
            </details>
          ))
        ) : (
          <EmptyState title="No retrieval ran for this trace." />
        )}
        {debug.retrieval?.not_captured?.length ? (
          <UnavailableLine>{debug.retrieval.not_captured.join(' ')}</UnavailableLine>
        ) : null}
      </InspectorSection>

      <InspectorSection title="Reranking & context assembly">
        {reranking?.records?.length ? (
          <>
            {reranking.records.map((record, index) => (
              <RerankComparisonPanel
                key={String(record.id ?? `rerank-${index}`)}
                rerank={record as Partial<StudioRerankSummary>}
              />
            ))}
            <JsonBlock label="Rerank records" value={reranking.records} maxHeight={260} />
          </>
        ) : (
          <UnavailableLine>No reranking records were captured for this trace.</UnavailableLine>
        )}
        {debug.context?.runs?.length ? (
          debug.context.runs.map((run) => (
            <details className="studio__details" key={run.id}>
              <summary>
                Context run attempt {run.attempt} · {run.chars} chars ·{' '}
                {run.input_tokens ?? 'unknown'} input tokens · truncation {run.truncation}
              </summary>
              <p className="studio__muted">
                Retrieval runs: {run.retrieval_run_ids.join(', ') || 'none'} · deduplication {run.deduplication} · context window {run.context_window}
              </p>
              <div className="inspector__prompt-section">
                <header>
                  <strong>Assembled context</strong>
                  <CopyButton text={run.combined} />
                </header>
                <pre>{run.combined}</pre>
              </div>
            </details>
          ))
        ) : (
          <UnavailableLine>No context assembly run was captured.</UnavailableLine>
        )}
      </InspectorSection>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Workflow, LangGraph visualizer & tool calls
// ---------------------------------------------------------------------------

export function InspectorWorkflowTab({ trace }: { trace: StudioTraceDetail | null }) {
  const [workflow, setWorkflow] = useState<StudioWorkflowResponse | null>(null)
  const [tools, setTools] = useState<StudioToolsResponse | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [wf, tl] = await Promise.all([getStudioWorkflow(), getStudioTools()])
      setWorkflow(wf)
      setTools(tl)
      setError('')
    } catch (caught) {
      setError(errorText(caught, 'Unable to load workflow graph.'))
    }
  }, [])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const executed = new Set(trace?.graph_path?.executed_node_names ?? [])
  const transitions = trace?.graph_path?.transitions ?? []
  const toolCalls = trace?.tools ?? []

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="LangGraph workflow"
        subtitle="Real compiled graph topology with the executed path for the selected trace highlighted."
        actions={
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={() => void load()}
          >
            Refresh
          </button>
        }
      >
        {error ? <InlineError message={error} onRetry={() => void load()} /> : null}
        {workflow ? (
          workflow.available ? (
            <>
              <div className="inspector__stats">
                <div><span>Nodes</span><strong>{workflow.node_count ?? workflow.nodes.length}</strong></div>
                <div><span>Edges</span><strong>{workflow.edge_count ?? workflow.edges.length}</strong></div>
                <div><span>Conditional routes</span><strong>{workflow.conditional_routes?.length ?? 0}</strong></div>
                <div><span>Executed in trace</span><strong>{executed.size}</strong></div>
                <div><span>Checkpointed</span><strong>{workflow.runtime?.checkpointed ? 'yes' : 'no'}</strong></div>
                <div><span>Model</span><strong>{workflow.runtime?.model || '—'}</strong></div>
              </div>
              <div className="inspector__graph" aria-label="LangGraph nodes">
                {workflow.nodes.map((node) => {
                  const ran = executed.has(node.id) || executed.has(node.name)
                  return (
                    <div
                      key={node.id}
                      className={classNames(
                        'inspector__graph-node',
                        ran && 'inspector__graph-node--executed',
                        node.is_entry && 'inspector__graph-node--entry',
                        node.is_exit && 'inspector__graph-node--exit',
                      )}
                    >
                      <strong>{node.name || node.id}</strong>
                      <span>{node.type}{node.is_entry ? ' · entry' : ''}{node.is_exit ? ' · exit' : ''}</span>
                      {ran ? <StudioPill tone="ok">executed</StudioPill> : null}
                    </div>
                  )
                })}
              </div>
              <details className="studio__details" open>
                <summary>Edges &amp; conditional routes</summary>
                <div className="inspector__table-wrap">
                  <table className="inspector__table">
                    <thead>
                      <tr><th>From</th><th>To</th><th>Conditional</th><th>Label</th></tr>
                    </thead>
                    <tbody>
                      {workflow.edges.map((edge, index) => (
                        <tr key={`${edge.source}-${edge.target}-${index}`}>
                          <td>{edge.source}</td>
                          <td>{edge.target}</td>
                          <td>{edge.conditional ? 'yes' : 'no'}</td>
                          <td>{edge.label || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {workflow.conditional_routes?.length ? (
                  <JsonBlock label="Conditional routes" value={workflow.conditional_routes} maxHeight={180} />
                ) : null}
              </details>
              <details className="studio__details" open>
                <summary>Executed path for this trace</summary>
                {trace?.graph_path?.available ? (
                  <>
                    <div className="inspector__step-list">
                      {trace.graph_path.executed_nodes.map((node, index) => (
                        <div className="inspector__step" key={`${node.node}-${index}`}>
                          <div>
                            <StatusPill status={node.status} />
                            <strong>{node.node}</strong>
                            <span className="studio__muted">
                              from {node.route_from || 'start'} · {formatMs(node.duration_ms)}
                            </span>
                            {node.conditional ? <StudioPill tone="warn">conditional</StudioPill> : null}
                          </div>
                          {Object.keys(node.state_changes || {}).length ? (
                            <JsonBlock label="State changes" value={node.state_changes} maxHeight={140} />
                          ) : null}
                        </div>
                      ))}
                    </div>
                    {transitions.length ? (
                      <p className="studio__muted">
                        Transitions:{' '}
                        {transitions
                          .map((item) => `${item.source} → ${item.target}`)
                          .join(', ')}
                      </p>
                    ) : null}
                    {trace.graph_path.failed_nodes.length ? (
                      <InlineError message={`Failed nodes: ${trace.graph_path.failed_nodes.join(', ')}`} />
                    ) : null}
                  </>
                ) : (
                  <UnavailableLine>
                    {trace
                      ? 'No executed node path was captured for this trace.'
                      : 'Select a trace to highlight its executed path.'}
                  </UnavailableLine>
                )}
              </details>
            </>
          ) : (
            <UnavailableLine>{workflow.reason || 'Workflow graph unavailable.'}</UnavailableLine>
          )
        ) : !error ? (
          <div className="studio__loading">Loading workflow graph…</div>
        ) : null}
      </InspectorSection>

      <InspectorSection
        title="Tool Calling Inspector"
        subtitle="Registered tools plus actual tool calls from the selected trace with redacted sensitive args."
      >
        {trace ? (
          toolCalls.length ? (
            toolCalls.map((tool) => (
              <details className="studio__details" key={tool.id} open>
                <summary>
                  <strong>{tool.name}</strong> · <StatusPill status={tool.status} /> ·{' '}
                  {formatMs(tool.duration_ms)} · attempts {tool.attempts} · retries {tool.retries}
                </summary>
                <div className="inspector__stack inspector__stack--tight">
                  <p className="studio__muted">
                    {tool.description || 'No description captured for this tool.'} · source {tool.source}
                  </p>
                  <div className="inspector__stats">
                    <div><span>Started</span><strong>{formatDateTime(tool.started_at)}</strong></div>
                    <div><span>Ended</span><strong>{formatDateTime(tool.ended_at)}</strong></div>
                    <div><span>Success</span><strong>{tool.success ? 'yes' : 'no'}</strong></div>
                    <div><span>Blocked</span><strong>{tool.blocked ? 'yes' : 'no'}</strong></div>
                    <div><span>Output chars</span><strong>{tool.output_chars}</strong></div>
                    <div><span>Args redacted</span><strong>{tool.args_redacted ? 'yes' : 'no'}</strong></div>
                  </div>
                  {tool.errors?.length ? <InlineError message={tool.errors.join('; ')} /> : null}
                  <JsonBlock label="Arguments (redacted where sensitive)" value={tool.args} maxHeight={180} />
                  <div className="inspector__prompt-section">
                    <header>
                      <strong>Output{tool.output_truncated ? ' (truncated)' : ''}</strong>
                      <CopyButton text={tool.output} />
                    </header>
                    <pre>{tool.output || '(no output captured)'}</pre>
                  </div>
                  {Object.keys(tool.retrieval || {}).length || tool.citations?.length ? (
                    <JsonBlock
                      label="Retrieval metadata & citations"
                      value={{ retrieval: tool.retrieval, citations: tool.citations }}
                      maxHeight={180}
                    />
                  ) : null}
                </div>
              </details>
            ))
          ) : (
            <EmptyState title="No tool calls ran for this trace." />
          )
        ) : (
          <UnavailableLine>Select a trace to inspect its tool calls.</UnavailableLine>
        )}
        {tools?.available ? (
          <details className="studio__details">
            <summary>
              Registered tools ({tools.tool_count}) · caller allowed {tools.caller?.allowed_count ?? '—'}
            </summary>
            <div className="inspector__table-wrap">
              <table className="inspector__table">
                <thead>
                  <tr><th>Tool</th><th>Description</th><th>Risk</th><th>Approval</th><th>Allowed</th><th>Calls</th></tr>
                </thead>
                <tbody>
                  {tools.tools.map((tool) => (
                    <tr key={tool.name}>
                      <td><code>{tool.name}</code></td>
                      <td>{tool.description}</td>
                      <td>{tool.risk}</td>
                      <td>{tool.requires_approval ? 'required' : 'no'}</td>
                      <td>{tool.caller_allowed ? 'yes' : 'no'}</td>
                      <td>{tool.usage?.calls ?? 0}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        ) : null}
      </InspectorSection>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Memory inspector
// ---------------------------------------------------------------------------

export function InspectorMemoryTab({
  sessionId,
  trace,
}: {
  sessionId: string | null
  trace: StudioTraceDetail | null
}) {
  const [sessions, setSessions] = useState<StudioSessionsResponse | null>(null)
  const [selectedSession, setSelectedSession] = useState(sessionId || '')
  const [detail, setDetail] = useState<StudioSessionDetailResponse | null>(null)
  const [checkpoints, setCheckpoints] = useState<StudioCheckpointItem[]>([])
  const [records, setRecords] = useState<StudioMemoryRecord[]>([])
  const [recordsInfo, setRecordsInfo] = useState('')
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    void Promise.resolve().then(() => {
      if (sessionId && !selectedSession) setSelectedSession(sessionId)
    })
  }, [sessionId, selectedSession])

  const loadSessions = useCallback(async () => {
    try {
      const body = await listStudioSessions(50)
      setSessions(body)
      if (!selectedSession && body.sessions[0]?.session_id) {
        setSelectedSession(body.sessions[0].session_id)
      }
    } catch (caught) {
      setError(errorText(caught, 'Unable to load sessions.'))
    }
  }, [selectedSession])

  useEffect(() => {
    void Promise.resolve().then(loadSessions)
  }, [loadSessions])

  const loadDetail = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      const [sessionDetail, cps, mem] = await Promise.all([
        selectedSession
          ? getStudioSession(selectedSession).catch(() => null)
          : Promise.resolve(null),
        selectedSession
          ? getStudioSessionCheckpoints(selectedSession, 20).catch(() => null)
          : Promise.resolve(null),
        getStudioMemoryRecords({
          query: query.trim() || undefined,
          sessionId: selectedSession || undefined,
          limit: 50,
        }).catch(() => null),
      ])
      setDetail(sessionDetail)
      setCheckpoints(cps?.checkpoints ?? [])
      setRecords(mem?.records ?? [])
      setRecordsInfo(
        mem
          ? `${mem.note || ''} mode=${mem.mode} tenant_scoped=${String(mem.tenant_scoped)}`
          : '',
      )
    } catch (caught) {
      setError(errorText(caught, 'Unable to load memory.'))
    } finally {
      setBusy(false)
    }
  }, [selectedSession, query])

  useEffect(() => {
    void Promise.resolve().then(loadDetail)
  }, [loadDetail])

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Memory Inspector"
        subtitle="Authorized session history, checkpoints, and application memory records for this caller only."
      >
        {error ? <InlineError message={error} onRetry={() => void loadDetail()} /> : null}
        <div className="inspector__filters">
          <select
            value={selectedSession}
            onChange={(e) => setSelectedSession(e.target.value)}
            aria-label="Select session"
          >
            <option value="">No session</option>
            {(sessions?.sessions ?? []).map((item) => (
              <option key={item.session_id} value={item.session_id}>
                {item.session_id} · {item.turn_count} turn(s)
              </option>
            ))}
          </select>
          <input
            placeholder="Search application memory…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={() => void loadDetail()}
            disabled={busy}
          >
            Reload
          </button>
        </div>
        {sessions ? (
          <p className="studio__muted">
            {sessions.note || sessions.reason || `${sessions.count} session(s) in this scope.`}
          </p>
        ) : null}
        {trace?.session_id ? (
          <p className="studio__muted">
            Selected trace session: <code>{trace.session_id}</code>
          </p>
        ) : null}
      </InspectorSection>

      {detail ? (
        <InspectorSection
          title="Conversation history"
          subtitle={`Session ${detail.session?.session_id || selectedSession}`}
        >
          <div className="inspector__stats">
            <div><span>Turns</span><strong>{detail.session?.turn_count ?? 0}</strong></div>
            <div><span>Pending approval</span><strong>{detail.session?.has_pending_approval ? 'yes' : 'no'}</strong></div>
            <div><span>State keys</span><strong>{detail.state_summary?.field_count ?? 0}</strong></div>
            <div><span>Messages</span><strong>{detail.state_summary?.message_count ?? 0}</strong></div>
          </div>
          {detail.session?.history?.length ? (
            detail.session.history.map((turn, index) => (
              <details className="studio__details" key={index}>
                <summary>Turn {index + 1} · {String(turn.id || turn.created_at || '')}</summary>
                <JsonBlock label="Stored history turn" value={turn} maxHeight={240} />
              </details>
            ))
          ) : (
            <EmptyState title="No conversation history for this session." />
          )}
          {checkpoints.length ? (
            <details className="studio__details">
              <summary>Checkpoints ({checkpoints.length})</summary>
              <div className="inspector__table-wrap">
                <table className="inspector__table">
                  <thead>
                    <tr><th>Checkpoint ID</th><th>Step</th><th>Source</th><th>Created</th><th>Channels</th></tr>
                  </thead>
                  <tbody>
                    {checkpoints.map((checkpoint) => (
                      <tr key={`${checkpoint.checkpoint_id}-${checkpoint.checkpoint_ns}`}>
                        <td><code>{checkpoint.checkpoint_id}</code></td>
                        <td>{checkpoint.step ?? '—'}</td>
                        <td>{checkpoint.source}</td>
                        <td>{formatDateTime(checkpoint.created_at)}</td>
                        <td>{checkpoint.channel_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          ) : null}
        </InspectorSection>
      ) : null}

      <InspectorSection
        title="Application memory records"
        subtitle="Records returned by the scoped memory endpoint; distinct from conversation history and KB documents."
      >
        {recordsInfo ? <p className="studio__muted">{recordsInfo}</p> : null}
        {records.length ? (
          records.map((record) => (
            <div className="inspector__prompt-section" key={record.id}>
              <header>
                <div>
                  <StudioPill tone="info">{record.role}</StudioPill>
                  <strong>{record.session_id}</strong>
                  <span className="studio__muted">
                    {record.tenant_id}/{record.principal_id} · {formatDateTime(record.created_at)}
                  </span>
                </div>
                <CopyButton text={record.content} />
              </header>
              <pre>{record.content}</pre>
              {record.metadata && Object.keys(record.metadata).length ? (
                <JsonBlock label="Memory metadata" value={record.metadata} maxHeight={140} />
              ) : null}
            </div>
          ))
        ) : (
          <EmptyState title="No application memory records matched." />
        )}
      </InspectorSection>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Performance & cost
// ---------------------------------------------------------------------------

export function InspectorCostTab({
  sessionId,
  trace,
}: {
  sessionId: string | null
  trace: StudioTraceDetail | null
}) {
  const [data, setData] = useState<StudioInspectorPerformance | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      const body = await getInspectorPerformance(sessionId || '', 100)
      setData(body)
    } catch (caught) {
      setError(errorText(caught, 'Unable to load performance data.'))
    } finally {
      setBusy(false)
    }
  }, [sessionId])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const tokens = trace?.tokens
  const cost = trace?.cost

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Conversation performance & cost"
        subtitle="Aggregated from real traces owned by this caller. Cost is estimated only when pricing metadata exists."
        actions={
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={() => void load()}
            disabled={busy}
          >
            Refresh
          </button>
        }
      >
        {error ? <InlineError message={error} onRetry={() => void load()} /> : null}
        {data ? (
          <>
            <div className="inspector__stats">
              <div><span>Traces</span><strong>{data.summary.traces}</strong></div>
              <div><span>Total duration</span><strong>{formatMs(data.summary.total_duration_ms)}</strong></div>
              <div><span>Avg duration</span><strong>{formatMs(data.summary.avg_duration_ms)}</strong></div>
              <div><span>Input tokens</span><strong>{formatNumber(data.summary.token_totals.input_tokens)}</strong></div>
              <div><span>Output tokens</span><strong>{formatNumber(data.summary.token_totals.output_tokens)}</strong></div>
              <div><span>Total tokens</span><strong>{formatNumber(data.summary.token_totals.total_tokens)}</strong></div>
              <div><span>LLM calls</span><strong>{data.summary.llm_calls}</strong></div>
              <div><span>Tool calls</span><strong>{data.summary.tool_calls}</strong></div>
              <div><span>Retries / corrections</span><strong>{data.summary.retry_count}</strong></div>
              <div><span>Estimated cost</span><strong>{data.summary.estimated_cost_usd == null ? 'unavailable' : `${formatCostUsd(data.summary.estimated_cost_usd)} (estimated)`}</strong></div>
            </div>
            <p className="studio__muted">{data.summary.cost_note}</p>
            {Object.keys(data.summary.providers_models || {}).length ? (
              <JsonBlock label="Models invoked" value={data.summary.providers_models} maxHeight={140} />
            ) : null}
            {data.history.length ? (
              <div className="inspector__table-wrap">
                <table className="inspector__table">
                  <thead>
                    <tr>
                      <th>Trace</th>
                      <th>Status</th>
                      <th>Model</th>
                      <th>Duration</th>
                      <th>Tokens</th>
                      <th>LLM / tools</th>
                      <th>Corrections</th>
                      <th>Cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.history.map((item) => (
                      <tr key={item.trace_id}>
                        <td><code>{item.trace_id}</code><br /><span className="studio__muted">{formatDateTime(item.started_at)}</span></td>
                        <td><StatusPill status={item.status} /></td>
                        <td>{item.model || '—'}</td>
                        <td>{formatMs(item.duration_ms)}</td>
                        <td>{formatNumber(item.token_totals.total_tokens)}</td>
                        <td>{item.llm_calls} / {item.tool_calls}</td>
                        <td>{item.correction_attempts}</td>
                        <td>
                          {item.cost?.available && item.cost.amount_usd != null
                            ? `${formatCostUsd(item.cost.amount_usd)} (est.)`
                            : 'unavailable'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="No traces in this conversation scope yet." />
            )}
            <p className="studio__muted">{data.note}</p>
          </>
        ) : !error ? (
          <div className="studio__loading">Loading performance summary…</div>
        ) : null}
      </InspectorSection>

      {trace ? (
        <>
          <InspectorSection
            title="Tokenization & context usage (selected trace)"
            subtitle="Real provider-reported token totals; per-section splits and tokenizer IDs are reported only if available."
          >
            {tokens ? (
              <>
                <div className="inspector__stats">
                  <div><span>Input tokens</span><strong>{formatTokens(tokens.totals?.input_tokens)}</strong></div>
                  <div><span>Output tokens</span><strong>{formatTokens(tokens.totals?.output_tokens)}</strong></div>
                  <div><span>Total tokens</span><strong>{formatTokens(tokens.totals?.total_tokens)}</strong></div>
                  <div><span>Context limit</span><strong>{tokens.context_limit ?? 'unavailable'}</strong></div>
                  <div><span>Remaining context</span><strong>{tokens.remaining_context_tokens ?? 'unavailable'}</strong></div>
                  <div><span>Usage reported</span><strong>{tokens.usage_available ? 'yes' : 'no'}</strong></div>
                </div>
                {!tokens.usage_available ? (
                  <UnavailableLine>
                    The provider did not report token usage for this trace; values are not estimated.
                  </UnavailableLine>
                ) : null}
                <p className="studio__muted">
                  Context window source: {tokens.context_window_source}. Tokenizer:
                  exact token ids {tokens.tokenizer?.exact_token_ids ? 'available' : 'unavailable'} — {tokens.tokenizer?.reason}
                </p>
                <p className="studio__muted">
                  Truncation captured: {tokens.truncation?.captured ? 'yes' : 'no'} — {tokens.truncation?.reason}
                </p>
                {tokens.calls?.length ? (
                  <JsonBlock label="Per-call token usage" value={tokens.calls} maxHeight={220} />
                ) : null}
                {tokens.context_runs?.length ? (
                  <JsonBlock label="Context assembly runs" value={tokens.context_runs} maxHeight={220} />
                ) : null}
              </>
            ) : (
              <UnavailableLine>No token insight payload for this trace.</UnavailableLine>
            )}
          </InspectorSection>

          <InspectorSection
            title="Selected trace cost"
            subtitle="Estimated only from actual reported tokens and configured model prices when available."
          >
            {cost ? (
              <div className="inspector__stats">
                <div><span>Cost</span><strong>{cost.available && cost.amount_usd != null ? `${formatCostUsd(cost.amount_usd)} (estimated)` : 'unavailable'}</strong></div>
                <div><span>Input $/1k</span><strong>{cost.input_cost_per_1k ?? '—'}</strong></div>
                <div><span>Output $/1k</span><strong>{cost.output_cost_per_1k ?? '—'}</strong></div>
                <div><span>Pricing source</span><strong>{cost.pricing_source || '—'}</strong></div>
                <div><span>Estimated</span><strong>{cost.estimated ? 'yes' : 'no'}</strong></div>
                <div><span>Provider model</span><strong>{trace.model || '—'}</strong></div>
              </div>
            ) : null}
            {cost ? <p className="studio__muted">{cost.reason}</p> : (
              <UnavailableLine>No cost metadata was captured for this trace.</UnavailableLine>
            )}
          </InspectorSection>
        </>
      ) : null}
    </div>
  )
}
