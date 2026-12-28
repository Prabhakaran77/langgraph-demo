import { useState } from 'react'
import type { ReactNode } from 'react'

import type {
  StudioRerankSummary,
  StudioTraceDebug,
  StudioTraceDebugAttempt,
  StudioTraceDebugChunk,
  StudioTraceDebugContextRun,
  StudioTraceDebugLlmCall,
  StudioTraceDebugRetrievalRun,
} from '../api/studio'
import { classNames } from '../lib/format'
import { formatMs, formatNumber, formatTokens } from '../lib/studio'
import RerankComparisonPanel from './studio/RerankComparisonPanel'
import { EmptyState, StudioPill } from './studio/StudioUi'

function NotCaptured({ label = 'Not captured' }: { label?: string }) {
  return <span className="execution__not-captured">{label}</span>
}

function text(value: unknown): string {
  if (value === null || value === undefined || value === '') return ''
  return String(value)
}

function scoreText(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toFixed(4)
    : ''
}

function CopyButton({ text: value, label = 'Copy' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  function copy(): void {
    if (!value || typeof navigator === 'undefined' || !navigator.clipboard) {
      return
    }
    navigator.clipboard
      .writeText(value)
      .then(() => {
        setCopied(true)
        window.setTimeout(() => setCopied(false), 1600)
      })
      .catch(() => undefined)
  }
  return (
    <button
      type="button"
      className="execution__copy"
      onClick={copy}
      disabled={!value}
      title={value ? 'Copy to clipboard' : 'Nothing captured to copy'}
    >
      {copied ? 'Copied' : label}
    </button>
  )
}

function CaptureLimitList({ items }: { items: string[] }) {
  if (!items.length) return null
  return (
    <ul className="execution__limits">
      {items.map((item) => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  )
}

function Stage({
  id,
  title,
  summary,
  defaultOpen = false,
  children,
}: {
  id: string
  title: string
  summary?: string
  defaultOpen?: boolean
  children: ReactNode
}) {
  return (
    <details
      className="execution-stage"
      id={`execution-stage-${id}`}
      open={defaultOpen}
    >
      <summary>
        <span>{title}</span>
        {summary ? (
          <span className="execution-stage__summary">{summary}</span>
        ) : null}
      </summary>
      <div className="execution-stage__body">{children}</div>
    </details>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <span>{label}</span>
      <strong>{children}</strong>
    </div>
  )
}

function ChunkCard({ chunk }: { chunk: StudioTraceDebugChunk }) {
  return (
    <article className="execution-chunk">
      <header className="execution-chunk__head">
        <div>
          <strong>
            #{chunk.rank} · {chunk.title || 'Untitled document'}
          </strong>
          <span className="execution-chunk__meta">
            {chunk.section || 'Whole document'}
            {chunk.page !== null && chunk.page !== undefined
              ? ` · page ${chunk.page}`
              : ''}
            {chunk.version ? ` · v${chunk.version}` : ''}
          </span>
        </div>
        <div className="execution-chunk__pills">
          {chunk.marker ? (
            <StudioPill tone="info">{chunk.marker}</StudioPill>
          ) : null}
          {typeof chunk.score === 'number' ? (
            <StudioPill tone="muted">score {scoreText(chunk.score)}</StudioPill>
          ) : null}
        </div>
      </header>
      <dl className="execution__meta execution__meta--compact">
        <Fact label="Document ID">
          {chunk.document_id || <NotCaptured />}
        </Fact>
        <Fact label="Chunk ID">{chunk.chunk_id || <NotCaptured />}</Fact>
        <Fact label="Retrieval method">
          {chunk.backend || <NotCaptured />}
        </Fact>
        <Fact label="Rerank score">
          {chunk.rerank_score !== null &&
          chunk.rerank_score !== undefined ? (
            scoreText(chunk.rerank_score)
          ) : (
            <NotCaptured />
          )}
        </Fact>
        <Fact label="Rank before → after">
          {chunk.rank_before !== null && chunk.rank_before !== undefined ? (
            <>
              #{chunk.rank_before} → #{chunk.rank_after ?? chunk.rank}
            </>
          ) : (
            <NotCaptured />
          )}
        </Fact>
        <Fact label="Why selected">{chunk.selection || <NotCaptured />}</Fact>
      </dl>
      <details className="execution__details">
        <summary>
          Full chunk content
          {chunk.content_truncated ? ' (captured text truncated)' : ''}
        </summary>
        <div className="execution__code-head">
          <CopyButton text={chunk.content} label="Copy chunk" />
        </div>
        <pre className="execution__code">{chunk.content || 'Not captured'}</pre>
      </details>
    </article>
  )
}

function RetrievalRun({ run }: { run: StudioTraceDebugRetrievalRun }) {
  return (
    <article className="execution-run">
      <header className="execution-run__head">
        <div>
          <p className="execution-run__kicker">Retrieval run · attempt {run.attempt + 1}</p>
          <strong>{run.query || 'Query not captured'}</strong>
        </div>
        <div className="execution-chunk__pills">
          {run.backend ? <StudioPill tone="info">{run.backend}</StudioPill> : null}
          {typeof run.latency_ms === 'number' ? (
            <StudioPill tone="muted">{formatMs(run.latency_ms)}</StudioPill>
          ) : null}
        </div>
      </header>
      <dl className="execution__meta execution__meta--compact">
        <Fact label="Hits">{run.hit_count ?? <NotCaptured />}</Fact>
        <Fact label="Candidates">{run.candidate_count ?? <NotCaptured />}</Fact>
        <Fact label="Denied / filtered">{run.denied_count ?? <NotCaptured />}</Fact>
        <Fact label="Top score">
          {typeof run.top_score === 'number' ? scoreText(run.top_score) : <NotCaptured />}
        </Fact>
        <Fact label="Policy version">{run.policy_version || <NotCaptured />}</Fact>
        <Fact label="Fallback used">
          {run.fallback_used === null || run.fallback_used === undefined
            ? <NotCaptured />
            : run.fallback_used
              ? 'Yes'
              : 'No'}
        </Fact>
      </dl>
      {run.filtered ? (
        <p className="execution__note">
          Filtering: {text(run.filtered.note) || 'Not captured'}
          {run.filtered.denied_count !== undefined
            ? ` · ${formatNumber(run.filtered.denied_count ?? 0)} denied`
            : ''}
        </p>
      ) : null}
      {run.chunks.length ? (
        <div className="execution-chunk-list">
          {run.chunks.map((chunk) => (
            <ChunkCard chunk={chunk} key={`${run.id}-${chunk.rank}-${chunk.chunk_id}`} />
          ))}
        </div>
      ) : (
        <EmptyState title="No per-chunk records captured for this run.">
          The retriever returned aggregate counts only.
        </EmptyState>
      )}
      {run.chunks_truncated ? (
        <p className="execution__note">
          Chunk capture is capped; more chunks were returned by the retriever.
        </p>
      ) : null}
      {run.citations?.length ? (
        <details className="execution__details">
          <summary>Citation metadata ({run.citations.length})</summary>
          <ul className="execution__list">
            {run.citations.map((citation, index) => (
              <li key={index}>
                <strong>{text(citation.title) || 'Untitled'}</strong>{' '}
                <span className="studio__muted">
                  {text(citation.document_id) || 'No document id'}
                  {citation.page !== undefined && citation.page !== null
                    ? ` · page ${text(citation.page)}`
                    : ''}
                  {citation.chunk_id
                    ? ` · ${text(citation.chunk_id)}`
                    : ''}
                </span>
                {citation.snippet ? (
                  <p className="execution__note">{text(citation.snippet)}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </article>
  )
}

function ContextRun({ run }: { run: StudioTraceDebugContextRun }) {
  return (
    <article className="execution-run">
      <header className="execution-run__head">
        <div>
          <p className="execution-run__kicker">Context · attempt {run.attempt + 1}</p>
          <strong>
            {formatNumber(run.chars)} characters ·{' '}
            {run.retrieval_run_ids.length
              ? run.retrieval_run_ids.join(', ')
              : 'no linked retrieval run'}
          </strong>
        </div>
        <CopyButton text={run.combined} label="Copy context" />
      </header>
      <dl className="execution__meta execution__meta--compact">
        <Fact label="Input tokens (provider)">
          {run.input_tokens !== null && run.input_tokens !== undefined ? (
            formatTokens(run.input_tokens)
          ) : (
            <NotCaptured />
          )}
        </Fact>
        <Fact label="Context window">{run.context_window || <NotCaptured />}</Fact>
        <Fact label="Truncation">{run.truncation || <NotCaptured />}</Fact>
        <Fact label="Deduplication">
          {run.deduplication || <NotCaptured />}
        </Fact>
      </dl>
      <details className="execution__details">
        <summary>Combined context sent to the model</summary>
        <pre className="execution__code">{run.combined || 'Not captured'}</pre>
      </details>
    </article>
  )
}

function LlmCallCard({ call }: { call: StudioTraceDebugLlmCall }) {
  return (
    <article className="execution-run">
      <header className="execution-run__head">
        <div>
          <p className="execution-run__kicker">
            {call.node} · attempt {call.attempt + 1}
          </p>
          <strong>{call.model || 'Model not captured'}</strong>
          <span className="studio__muted">
            {' '}
            · {call.provider || 'Provider not captured'}
          </span>
        </div>
        <div className="execution-chunk__pills">
          <StudioPill
            tone={
              call.status === 'success'
                ? 'ok'
                : call.status === 'failed'
                  ? 'danger'
                  : 'muted'
            }
          >
            {call.status}
          </StudioPill>
          {call.latency_ms !== null ? (
            <StudioPill tone="muted">{formatMs(call.latency_ms)}</StudioPill>
          ) : null}
        </div>
      </header>
      <dl className="execution__meta execution__meta--compact">
        <Fact label="Input tokens">{formatTokens(call.usage.input_tokens)}</Fact>
        <Fact label="Output tokens">{formatTokens(call.usage.output_tokens)}</Fact>
        <Fact label="Total tokens">{formatTokens(call.usage.total_tokens)}</Fact>
        <Fact label="Generation parameters">
          {Object.keys(call.parameters).length ? (
            <code>{JSON.stringify(call.parameters)}</code>
          ) : (
            <NotCaptured />
          )}
        </Fact>
        {call.error_type ? (
          <Fact label="Error">{call.error_type}</Fact>
        ) : null}
      </dl>
      <div className="execution-prompt">
        <div className="execution__code-head">
          <strong>Messages sent</strong>
          <CopyButton
            text={call.messages
              .map((message) => `[${message.role}]\n${message.content}`)
              .join('\n\n')}
            label="Copy prompt"
          />
        </div>
        {call.messages.length ? (
          call.messages.map((message, index) => (
            <details className="execution__details" key={index}>
              <summary>
                {message.role} · {formatNumber(message.content.length)} chars
              </summary>
              <pre className="execution__code">{message.content || '(empty)'}</pre>
              {message.tool_calls?.length ? (
                <ul className="execution__list">
                  {message.tool_calls.map((toolCall) => (
                    <li key={`${toolCall.id}-${toolCall.name}`}>
                      <strong>{toolCall.name}</strong>
                      <pre className="execution__code">{toolCall.args}</pre>
                    </li>
                  ))}
                </ul>
              ) : null}
            </details>
          ))
        ) : (
          <p className="execution__note">
            <NotCaptured label="Prompt messages were not exposed by the callback." />
          </p>
        )}
      </div>
      <div className="execution-prompt">
        <div className="execution__code-head">
          <strong>Model response (before evaluation)</strong>
          <CopyButton text={call.response} label="Copy response" />
        </div>
        {call.response ? (
          <pre className="execution__code">{call.response}</pre>
        ) : (
          <p className="execution__note">
            <NotCaptured label="No response text was returned by the callback." />
          </p>
        )}
        {call.tool_calls.length ? (
          <ul className="execution__list">
            {call.tool_calls.map((toolCall) => (
              <li key={`${toolCall.id}-${toolCall.name}`}>
                <strong>{toolCall.name}</strong>
                <pre className="execution__code">{toolCall.args}</pre>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </article>
  )
}

function AttemptCard({ attempt }: { attempt: StudioTraceDebugAttempt }) {
  const rejected = attempt.status !== 'accepted'
  const evaluation = attempt.evaluation
  return (
    <article
      className={classNames(
        'execution-attempt',
        rejected
          ? 'execution-attempt--rejected'
          : 'execution-attempt--accepted',
      )}
    >
      <header className="execution-attempt__head">
        <div>
          <p className="execution-run__kicker">{attempt.label}</p>
          <strong>
            {attempt.status === 'accepted' ? 'Accepted' : 'Rejected'} · score{' '}
            {evaluation.score}
          </strong>
        </div>
        <StudioPill tone={rejected ? 'danger' : 'ok'}>
          {evaluation.passed ? 'passed' : 'failed'}
        </StudioPill>
      </header>
      <div className="execution__code-head">
        <strong>Response evaluated</strong>
        <CopyButton text={attempt.response_evaluated} label="Copy response" />
      </div>
      <pre className="execution__code">
        {attempt.response_evaluated || 'Not captured'}
      </pre>
      <dl className="execution__meta execution__meta--compact">
        <Fact label="Model">{attempt.model || <NotCaptured />}</Fact>
        <Fact label="Model ID">{attempt.model_id || <NotCaptured />}</Fact>
        <Fact label="Dimensions">
          {attempt.dimensions ? formatNumber(attempt.dimensions) : <NotCaptured />}
        </Fact>
        <Fact label="Verification">
          {evaluation.verification_status || <NotCaptured />}
        </Fact>
        <Fact label="Threshold">{evaluation.threshold ?? <NotCaptured />}</Fact>
        <Fact label="Judge fallback">
          {evaluation.judge_fallback ? 'Yes' : 'No'}
        </Fact>
        <Fact label="Retry triggered">
          {attempt.retry_triggered ? 'Yes' : 'No'}
        </Fact>
        <Fact label="Retrieval repeated">
          {attempt.retrieval_repeated ? 'Yes' : 'No'}
        </Fact>
      </dl>
      {Object.keys(evaluation.dimensions).length ? (
        <div className="execution-attempt__dimensions">
          {Object.entries(evaluation.dimensions).map(([name, value]) => (
            <span key={name} className="execution-attempt__dimension">
              <em>{name}</em>
              <strong>{value}</strong>
            </span>
          ))}
        </div>
      ) : (
        <p className="execution__note">
          <NotCaptured label="No individual evaluation dimension scores." />
        </p>
      )}
      {evaluation.failed_criteria.length ? (
        <div className="execution-attempt__block execution-attempt__block--failed">
          <strong>Failed checks</strong>
          <ul className="execution__list">
            {evaluation.failed_criteria.map((item, index) => (
              <li key={`${item.criterion}-${index}`}>
                <strong>{item.criterion}</strong>: {item.reason}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {evaluation.issues.length ? (
        <div className="execution-attempt__block">
          <strong>Issues</strong>
          <ul className="execution__list">
            {evaluation.issues.map((issue, index) => (
              <li key={index}>{issue}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="execution-attempt__block">
        <strong>Evaluator feedback</strong>
        <p>{evaluation.feedback || 'Not captured'}</p>
        {evaluation.evaluation_reason ? (
          <p className="studio__muted">{evaluation.evaluation_reason}</p>
        ) : null}
        {evaluation.suggested_correction ? (
          <p className="studio__muted">
            Suggested correction: {evaluation.suggested_correction}
          </p>
        ) : null}
      </div>
      {attempt.executor_error ? (
        <p className="execution__note execution__note--warn">
          Executor error: {attempt.executor_error}
        </p>
      ) : null}
    </article>
  )
}

function AttemptComparison({ attempts }: { attempts: StudioTraceDebugAttempt[] }) {
  const [leftIndex, setLeftIndex] = useState('')
  const [rightIndex, setRightIndex] = useState('')
  if (!attempts.length) {
    return (
      <EmptyState title="No evaluation attempts captured.">
        Evaluation data appears after the evaluator node runs.
      </EmptyState>
    )
  }
  const rejected =
    attempts.find((attempt) => attempt.status !== 'accepted') ?? attempts[0]
  const accepted =
    [...attempts].reverse().find((attempt) => attempt.status === 'accepted') ??
    attempts[attempts.length - 1]
  const left =
    leftIndex === ''
      ? rejected
      : (attempts[Number(leftIndex)] ?? rejected)
  const right =
    rightIndex === ''
      ? accepted
      : (attempts[Number(rightIndex)] ?? accepted)
  return (
    <div className="execution-attempts">
      <div className="execution-attempts__controls">
        <label className="execution-attempts__select">
          <span>Response A</span>
          <select
            value={String(left.index)}
            onChange={(event) => setLeftIndex(event.target.value)}
          >
            {attempts.map((attempt) => (
              <option value={String(attempt.index)} key={attempt.index}>
                {attempt.label} · {attempt.status} · score{' '}
                {attempt.evaluation.score}
              </option>
            ))}
          </select>
        </label>
        <label className="execution-attempts__select">
          <span>Response B</span>
          <select
            value={String(right.index)}
            onChange={(event) => setRightIndex(event.target.value)}
          >
            {attempts.map((attempt) => (
              <option value={String(attempt.index)} key={attempt.index}>
                {attempt.label} · {attempt.status} · score{' '}
                {attempt.evaluation.score}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="execution-attempts__grid">
        <AttemptCard attempt={left} />
        <AttemptCard attempt={right} />
      </div>
    </div>
  )
}

export default function ExecutionStages({ debug }: { debug?: StudioTraceDebug }) {
  if (!debug) {
    return (
      <p className="execution__note">
        <NotCaptured label="No structured debug data is available for this trace yet." />
      </p>
    )
  }
  const query = debug.query
  const retrievalRuns = debug.retrieval?.runs ?? []
  const contextRuns = debug.context?.runs ?? []
  const llmCalls = debug.llm?.calls ?? []
  const attempts = debug.attempts ?? []
  const corrections = debug.corrections ?? []
  const final = debug.final
  const rerankRecords = debug.reranking?.records ?? []
  return (
    <section className="execution__section execution-stages" aria-label="Execution stages">
      <h3>Execution stages</h3>

      <Stage
        id="query"
        title="Query"
        summary={query.original || 'Not captured'}
        defaultOpen
      >
        <dl className="execution__meta execution__meta--compact">
          <Fact label="Original query">
            {query.original || <NotCaptured />}
          </Fact>
          <Fact label="Retrieval queries">
            {query.retrieval_queries.length ? (
              query.retrieval_queries.join(' · ')
            ) : (
              <NotCaptured />
            )}
          </Fact>
        </dl>
        {query.plan ? (
          <details className="execution__details">
            <summary>Plan context</summary>
            <pre className="execution__code">
              {JSON.stringify(query.plan, null, 2)}
            </pre>
          </details>
        ) : null}
        <div className="execution__code-head">
          <strong>Query transformations</strong>
        </div>
        {query.transformations.length ? (
          <ul className="execution__list">
            {query.transformations.map((item, index) => (
              <li key={index}>
                <strong>{text(item.query) || 'Query not captured'}</strong>
                <span className="studio__muted">
                  {' '}
                  · {text(item.backend) || 'backend not captured'}
                </span>
                <p className="execution__note">
                  Rewritten query:{' '}
                  {item.rewritten_query ? text(item.rewritten_query) : <NotCaptured />}
                  {' · '}Sub-queries:{' '}
                  {Array.isArray(item.subqueries) && item.subqueries.length
                    ? item.subqueries.join(' · ')
                    : <NotCaptured />}
                </p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="execution__note">
            <NotCaptured label="No query transformation details were returned." />
          </p>
        )}
        <CaptureLimitList items={query.not_captured ?? []} />
      </Stage>

      <Stage
        id="retrieval"
        title="Retrieval & chunk matching"
        summary={
          retrievalRuns.length
            ? `${retrievalRuns.length} run(s) · ${retrievalRuns.reduce((total, run) => total + run.chunks.length, 0)} chunk(s)`
            : 'Not captured'
        }
      >
        {retrievalRuns.length ? (
          <div className="execution-run-list">
            {retrievalRuns.map((run) => (
              <RetrievalRun run={run} key={run.id} />
            ))}
          </div>
        ) : (
          <EmptyState title="No retrieval runs captured.">
            The knowledge-base tool did not run in this turn.
          </EmptyState>
        )}
        <CaptureLimitList items={debug.retrieval?.not_captured ?? []} />
      </Stage>

      <Stage
        id="reranking"
        title="Reranking"
        summary={rerankRecords.length ? `${rerankRecords.length} record(s)` : 'Not captured'}
      >
        {rerankRecords.length ? (
          <>
            {rerankRecords.map((record, index) => (
              <RerankComparisonPanel
                key={String(record.id ?? `rerank-${index}`)}
                rerank={record as Partial<StudioRerankSummary>}
              />
            ))}
            <ul className="execution__list">
              {rerankRecords.map((record, index) => (
                <li key={index}>
                  <pre className="execution__code">
                    {JSON.stringify(record, null, 2)}
                  </pre>
                </li>
              ))}
            </ul>
          </>
        ) : (
          <p className="execution__note">
            <NotCaptured label="Before/after rerank scores were not exposed by the retriever." />
          </p>
        )}
        <CaptureLimitList items={debug.reranking?.not_captured ?? []} />
      </Stage>

      <Stage
        id="context"
        title="Context assembly"
        summary={contextRuns.length ? `${contextRuns.length} context(s)` : 'Not captured'}
      >
        {contextRuns.length ? (
          <div className="execution-run-list">
            {contextRuns.map((run) => (
              <ContextRun run={run} key={run.id} />
            ))}
          </div>
        ) : (
          <EmptyState title="No assembled context captured.">
            Context is captured when the knowledge-base tool returns.
          </EmptyState>
        )}
      </Stage>

      <Stage
        id="llm"
        title="LLM generation"
        summary={llmCalls.length ? `${llmCalls.length} call(s)` : 'Not captured'}
      >
        {llmCalls.length ? (
          <div className="execution-run-list">
            {llmCalls.map((call) => (
              <LlmCallCard call={call} key={call.id} />
            ))}
          </div>
        ) : (
          <p className="execution__note">
            <NotCaptured label="No LLM callback data was captured for this runtime." />
          </p>
        )}
      </Stage>

      <Stage
        id="evaluation"
        title="Evaluation & rejection"
        summary={
          attempts.length
            ? `${attempts.length} attempt(s) · ${attempts.filter((attempt) => attempt.status === 'accepted').length} accepted`
            : 'Not captured'
        }
      >
        <AttemptComparison attempts={attempts} />
      </Stage>

      <Stage
        id="correction"
        title="Self-correction / retry"
        summary={corrections.length ? `${corrections.length} correction(s)` : 'Not triggered'}
      >
        {corrections.length ? (
          <div className="execution-run-list">
            {corrections.map((correction, index) => (
              <article className="execution-run" key={index}>
                <header className="execution-run__head">
                  <div>
                    <p className="execution-run__kicker">
                      Correction {correction.attempt} · target {correction.target || 'Not captured'}
                    </p>
                    <strong>
                      Previous score: {correction.previous_score ?? 'Not captured'}
                    </strong>
                  </div>
                  <StudioPill tone="warn">
                    {correction.retrieval_repeated ? 'Retrieval repeated' : 'No retrieval repeated'}
                  </StudioPill>
                </header>
                <div className="execution-attempts__grid">
                  <div>
                    <strong>Rejected response</strong>
                    <pre className="execution__code">
                      {correction.previous_response || 'Not captured'}
                    </pre>
                  </div>
                  <div>
                    <strong>Next response</strong>
                    <pre className="execution__code">
                      {correction.next_response || 'Not captured'}
                    </pre>
                  </div>
                </div>
                <details className="execution__details">
                  <summary>Feedback and instructions passed back</summary>
                  <pre className="execution__code">
                    {correction.feedback || 'Feedback not captured'}
                  </pre>
                  <pre className="execution__code">
                    {correction.instructions || 'Instructions not captured'}
                  </pre>
                </details>
                {correction.previous_issues.length ? (
                  <ul className="execution__list">
                    {correction.previous_issues.map((issue, issueIndex) => (
                      <li key={issueIndex}>{issue}</li>
                    ))}
                  </ul>
                ) : null}
                <p className="execution__note">
                  New chunks retrieved:{' '}
                  {correction.new_chunk_ids.length
                    ? correction.new_chunk_ids.join(', ')
                    : 'None captured'}
                </p>
              </article>
            ))}
          </div>
        ) : (
          <p className="execution__note">
            No correction was triggered for this turn.
          </p>
        )}
      </Stage>

      <Stage
        id="final"
        title="Final response"
        summary={
          final?.verification
            ? `${final.verification} · score ${final.score ?? 'Not captured'}`
            : 'Not captured'
        }
        defaultOpen
      >
        <div className="execution__code-head">
          <strong>Final accepted response</strong>
          <CopyButton text={final?.response ?? ''} label="Copy final" />
        </div>
        <pre className="execution__code">
          {final?.response || 'Not captured'}
        </pre>
        <dl className="execution__meta execution__meta--compact">
          <Fact label="Verification">{final?.verification || <NotCaptured />}</Fact>
          <Fact label="Score">{final?.score ?? <NotCaptured />}</Fact>
          <Fact label="Best score">{final?.best_score ?? <NotCaptured />}</Fact>
          <Fact label="Threshold">{final?.threshold ?? <NotCaptured />}</Fact>
          <Fact label="Execution status">
            {final?.execution_status || <NotCaptured />}
          </Fact>
          <Fact label="Duration">
            {typeof final?.duration_ms === 'number' ? (
              formatMs(final.duration_ms)
            ) : (
              <NotCaptured />
            )}
          </Fact>
        </dl>
        {final?.citations?.length ? (
          <details className="execution__details">
            <summary>Source chunks ({final.citations.length})</summary>
            <ul className="execution__list">
              {final.citations.map((citation, index) => (
                <li key={index}>
                  <strong>{text(citation.title) || 'Untitled'}</strong>{' '}
                  <span className="studio__muted">
                    {text(citation.document_id) || 'No document id'}
                    {citation.page !== undefined && citation.page !== null
                      ? ` · page ${text(citation.page)}`
                      : ''}
                    {citation.section ? ` · ${text(citation.section)}` : ''}
                    {citation.chunk_id ? ` · ${text(citation.chunk_id)}` : ''}
                  </span>
                  {citation.snippet ? (
                    <p className="execution__note">{text(citation.snippet)}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
        {final?.claim_map?.length ? (
          <details className="execution__details">
            <summary>Citation markers in the answer</summary>
            <ul className="execution__list">
              {final.claim_map.map((entry, index) => (
                <li key={index}>
                  <strong>{text(entry.marker)}</strong> ·{' '}
                  {entry.resolved ? (
                    <>
                      {text(entry.title) || 'Source'}
                      {entry.document_id ? ` · ${text(entry.document_id)}` : ''}
                      {entry.chunk_id ? ` · ${text(entry.chunk_id)}` : ''}
                      {` · ${formatNumber(entry.occurrences)} occurrence(s)`}
                    </>
                  ) : (
                    <NotCaptured label="Marker has no matching citation." />
                  )}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </Stage>

      {debug.not_captured?.length ? (
        <details className="execution__details">
          <summary>Known capture limits</summary>
          <CaptureLimitList items={debug.not_captured} />
        </details>
      ) : null}
    </section>
  )
}
