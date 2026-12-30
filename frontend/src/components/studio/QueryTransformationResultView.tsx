import { Fragment } from 'react'

import type {
  PlaygroundTraceStep,
  QueryTransformationStage,
  QueryTransformationSubquery,
  QueryTransformationResult,
} from '../../api/playground'
import { formatMs, humanizeKey, valueText } from '../../lib/studio'
import {
  asArray,
  asNumber,
  asRecord,
  asText,
  formatMetricValue,
} from '../../lib/playground'
import { JsonBlock } from './PlaygroundUi'
import { StudioPill } from './StudioUi'
import type { Tone } from '../../lib/studio'

function statusTone(status: string): Tone {
  const normalized = String(status || '').toLowerCase()
  if (normalized === 'completed' || normalized === 'succeeded' || normalized === 'ok') {
    return 'ok'
  }
  if (normalized === 'fallback' || normalized === 'warn' || normalized === 'warning') {
    return 'warn'
  }
  if (normalized === 'error' || normalized === 'failed') return 'danger'
  if (normalized === 'pending') return 'muted'
  return 'info'
}

function StatusPill({ status }: { status: string }) {
  return <StudioPill tone={statusTone(status)}>{status || 'pending'}</StudioPill>
}

function StructuredValue({ value }: { value: unknown }) {
  if (value === null || value === undefined || value === '') {
    return <span className="qt-muted">None</span>
  }
  if (
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean'
  ) {
    return <span className="qt-scalar">{String(value)}</span>
  }
  if (Array.isArray(value)) {
    if (!value.length) return <span className="qt-muted">No items.</span>
    if (
      value.every(
        (item) => item === null || typeof item !== 'object',
      )
    ) {
      return (
        <div className="qt-chips">
          {value.map((item, index) => (
            <span className="qt-chip" key={index}>
              {String(item)}
            </span>
          ))}
        </div>
      )
    }
    return <JsonBlock value={value} />
  }
  const record = asRecord(value)
  if (!Object.keys(record).length) {
    return <span className="qt-muted">No fields.</span>
  }
  const scalarEntries = Object.entries(record).filter(
    ([, item]) =>
      item === null ||
      typeof item === 'string' ||
      typeof item === 'number' ||
      typeof item === 'boolean',
  )
  const complexEntries = Object.entries(record).filter(
    ([, item]) =>
      !(
        item === null ||
        typeof item === 'string' ||
        typeof item === 'number' ||
        typeof item === 'boolean'
      ),
  )
  return (
    <div className="qt-structured">
      {scalarEntries.length ? (
        <dl className="qt-kv">
          {scalarEntries.map(([key, item]) => (
            <div key={key}>
              <dt>{humanizeKey(key)}</dt>
              <dd>{item === null ? 'None' : String(item)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {complexEntries.map(([key, item]) => (
        <details className="studio__details" key={key}>
          <summary>{humanizeKey(key)}</summary>
          <JsonBlock value={item} />
        </details>
      ))}
    </div>
  )
}

function StageDetail({
  stage,
  index,
  total,
}: {
  stage: QueryTransformationStage
  index: number
  total: number
}) {
  return (
    <section
      className="learn-panel qt-stage-detail"
      aria-label={`Stage details: ${stage.name}`}
    >
      <header className="qt-stage-detail__head">
        <div>
          <p className="learn-kicker">
            Stage {index + 1} of {total}
          </p>
          <h3>{stage.name}</h3>
          <p className="qt-purpose">{stage.purpose}</p>
        </div>
        <div className="qt-badge-row">
          <StatusPill status={stage.status} />
          <StudioPill tone="info">{formatMs(stage.duration_ms)}</StudioPill>
        </div>
      </header>
      <div className="qt-stage-grid">
        <section className="qt-stage-card" aria-label="Input received">
          <h4>Input received</h4>
          <StructuredValue value={stage.input} />
        </section>
        <section className="qt-stage-card" aria-label="Processing performed">
          <h4>Processing performed</h4>
          <StructuredValue value={stage.processing} />
        </section>
        <section className="qt-stage-card" aria-label="Output generated">
          <h4>Output generated</h4>
          <StructuredValue value={stage.output} />
        </section>
      </div>
      <details className="studio__details">
        <summary>Technical payload: input / processing / output</summary>
        <JsonBlock
          value={{
            input: stage.input,
            processing: stage.processing,
            output: stage.output,
          }}
          label={`Stage ${index + 1} technical payload`}
        />
      </details>
    </section>
  )
}

function ArchitectureDiagram({
  architecture,
}: {
  architecture: QueryTransformationResult['architecture']
}) {
  const nodes = architecture?.nodes ?? []
  const edges = architecture?.edges ?? []
  return (
    <section
      className="learn-panel qt-section"
      aria-label="Architecture diagram"
    >
      <header className="learn-panel__head">
        <div>
          <h3>Architecture</h3>
          <p>
            Actual data flow and component boundaries for this execution.
            Inactive components are explicitly marked.
          </p>
        </div>
      </header>
      <div className="qt-architecture__flow" role="list">
        {nodes.map((node, index) => (
          <Fragment key={node.id}>
            <article
              role="listitem"
              className={
                node.active
                  ? 'qt-arch-node'
                  : 'qt-arch-node qt-arch-node--inactive'
              }
            >
              <header>
                <strong>{node.label}</strong>
                <span
                  className={
                    node.active
                      ? 'qt-arch-state qt-arch-state--active'
                      : 'qt-arch-state'
                  }
                >
                  {node.active ? 'Active' : 'Not invoked'}
                </span>
              </header>
              <p>{node.detail}</p>
            </article>
            {index < nodes.length - 1 ? (
              <span className="qt-arch-arrow" aria-hidden="true">
                →
              </span>
            ) : null}
          </Fragment>
        ))}
      </div>
      <details className="studio__details">
        <summary>Architecture edges and Mermaid source</summary>
        <ul className="qt-edge-list">
          {edges.map((edge, index) => (
            <li key={index}>
              <code>{edge.source}</code> → <code>{edge.target}</code>
              {edge.label ? ` (${edge.label})` : ''}
            </li>
          ))}
        </ul>
        <JsonBlock value={architecture?.mermaid ?? ''} label="Mermaid source" />
      </details>
    </section>
  )
}

function RewritingDetails({ result }: { result: QueryTransformationResult }) {
  const rewriting = asRecord(result.rewriting)
  const improvements = asArray(rewriting.terminology_improvements)
  return (
    <section
      className="learn-panel qt-section"
      aria-label="Query Rewriting details"
    >
      <header className="learn-panel__head">
        <div>
          <h3>Query Rewriting</h3>
          <p>
            The deterministic rewriter keeps the original content terms and adds
            searchable synonyms from the existing catalog.
          </p>
        </div>
        <StudioPill tone="info">Deterministic code</StudioPill>
      </header>
      <div className="qt-before-after">
        <article className="qt-query-box">
          <h4>Original Query</h4>
          <p>{asText(rewriting.before)}</p>
        </article>
        <span className="qt-before-after__arrow" aria-hidden="true">
          →
        </span>
        <article className="qt-query-box qt-query-box--after">
          <h4>Rewritten Query</h4>
          <p>{asText(rewriting.after)}</p>
        </article>
      </div>
      <div className="qt-fact-grid">
        <div>
          <span>Why the query was rewritten</span>
          <p>{asText(rewriting.why_rewritten)}</p>
        </div>
        <div>
          <span>How intent was preserved</span>
          <p>{asText(rewriting.intent_preserved)}</p>
        </div>
        <div>
          <span>Transformation source</span>
          <p>
            {asText(rewriting.method)} — LLM used:{' '}
            {rewriting.llm_used ? 'yes' : 'no'}
          </p>
        </div>
      </div>
      {improvements.length ? (
        <div className="qt-improvements">
          <h4>Terminology improvements</h4>
          {improvements.map((raw, index) => {
            const item = asRecord(raw)
            return (
              <div className="qt-improvement" key={index}>
                <strong>{asText(item.term)}</strong>
                <span aria-hidden="true">→</span>
                <div className="qt-chips">
                  {asArray(item.added_terms).map((term, termIndex) => (
                    <span className="qt-chip qt-chip--added" key={termIndex}>
                      {asText(term)}
                    </span>
                  ))}
                </div>
              </div>
            )
          })}
        </div>
      ) : (
        <p className="qt-muted">
          No synonym expansion was applied to these terms.
        </p>
      )}
      {asArray(rewriting.removed_raw_tokens).length ? (
        <p className="qt-muted">
          Removed filler or punctuation tokens:{' '}
          {asArray(rewriting.removed_raw_tokens)
            .map((item) => asText(item))
            .join(', ')}
        </p>
      ) : null}
    </section>
  )
}

function DecompositionDetails({
  result,
  retrievalRevealed,
}: {
  result: QueryTransformationResult
  retrievalRevealed: boolean
}) {
  const decomposition = asRecord(result.decomposition)
  const subqueries = asArray(decomposition.subqueries)
  return (
    <section
      className="learn-panel qt-section"
      aria-label="Query Decomposition details"
    >
      <header className="learn-panel__head">
        <div>
          <h3>Query Decomposition</h3>
          <p>
            Method: {asText(decomposition.method, 'decompose_query')} ·{' '}
            {formatMetricValue(asNumber(decomposition.subquery_count))}{' '}
            subquery/subqueries
          </p>
        </div>
      </header>
      <div className="qt-subquery-grid">
        {subqueries.map((raw, index) => {
          const item = raw as QueryTransformationSubquery
          return (
            <article className="qt-subquery-card" key={index}>
              <header>
                <span className="qt-rank">#{item.index}</span>
                <strong>{item.subquery}</strong>
                <StatusPill
                  status={
                    retrievalRevealed
                      ? item.retrieval_status
                      : item.transformation_status
                  }
                />
              </header>
              <dl className="qt-kv">
                <div>
                  <dt>Why generated</dt>
                  <dd>{item.why_generated}</dd>
                </div>
                <div>
                  <dt>Information being retrieved</dt>
                  <dd>{item.information_goal}</dd>
                </div>
                {item.search_query ? (
                  <div>
                    <dt>Search query used</dt>
                    <dd>{item.search_query}</dd>
                  </div>
                ) : null}
                {retrievalRevealed ? (
                  <div>
                    <dt>Retrieval status</dt>
                    <dd>
                      {item.retrieval_status} ·{' '}
                      {formatMetricValue(item.hit_count)} result(s)
                      {typeof item.retrieval_duration_ms === 'number'
                        ? ` · ${formatMs(item.retrieval_duration_ms)}`
                        : ''}
                    </dd>
                  </div>
                ) : null}
              </dl>
            </article>
          )
        })}
      </div>
    </section>
  )
}

function LlmAgentDetails({ result }: { result: QueryTransformationResult }) {
  const agent = asRecord(result.llm_agent)
  const llmConfig = asRecord(agent.llm_configuration)
  const promptSent = agent.prompt_sent
  const modelResponse = agent.model_response
  return (
    <section
      className="learn-panel qt-section"
      aria-label="LLM and Agent Processing details"
    >
      <header className="learn-panel__head">
        <div>
          <h3>LLM / Agent Processing</h3>
          <p>
            This pipeline uses deterministic agent planning. It reports
            explicitly when no LLM call is made.
          </p>
        </div>
        <StudioPill tone={agent.llm_call_made ? 'ok' : 'info'}>
          {agent.llm_call_made ? 'LLM called' : 'No LLM call'}
        </StudioPill>
      </header>
      <div className="qt-fact-grid">
        <div>
          <span>Component receiving the query</span>
          <strong>{asText(agent.component)}</strong>
          <p>{asText(agent.component_role)}</p>
        </div>
        <div>
          <span>LLM call made</span>
          <strong>{agent.llm_call_made ? 'Yes' : 'No'}</strong>
          <p>{asText(llmConfig.reason)}</p>
        </div>
        <div>
          <span>Agent decision</span>
          <p>{asText(agent.decision)}</p>
        </div>
        <div>
          <span>Tools invoked</span>
          <strong>
            {asArray(agent.tools_invoked)
              .map((item) => asText(item))
              .join(', ') || 'None'}
          </strong>
          <p>
            Planned next:{' '}
            {asArray(agent.tools_planned_next)
              .map((item) => asText(item))
              .join(', ') || 'none'}
          </p>
        </div>
      </div>
      <details className="studio__details" open>
        <summary>Structured input sent to AgenticRagRouter</summary>
        <JsonBlock value={agent.structured_input} />
      </details>
      <details className="studio__details" open>
        <summary>AgenticRagRouter structured response</summary>
        <JsonBlock value={agent.structured_response} />
      </details>
      <details className="studio__details">
        <summary>LLM prompt and model response</summary>
        {promptSent === null || promptSent === undefined ? (
          <p className="qt-muted">
            No prompt was sent because no LLM call was made in this pipeline.
          </p>
        ) : (
          <JsonBlock value={promptSent} label="Prompt sent" />
        )}
        {modelResponse === null || modelResponse === undefined ? (
          <p className="qt-muted">
            No model response exists because no LLM call was made.
          </p>
        ) : (
          <JsonBlock value={modelResponse} label="Model response" />
        )}
      </details>
    </section>
  )
}

function RetrievalDetails({
  result,
  subqueries,
}: {
  result: QueryTransformationResult
  subqueries: QueryTransformationSubquery[]
}) {
  const retrieval = asRecord(result.retrieval)
  const perSubquery = asArray(retrieval.per_subquery)
  return (
    <section
      className="learn-panel qt-section"
      aria-label="Retrieval for each subquery"
    >
      <header className="learn-panel__head">
        <div>
          <h3>Retrieval for Each Subquery</h3>
          <p>
            {perSubquery.length} retrieval execution(s) · method:{' '}
            {asText(retrieval.retrieval_method)} · {asText(retrieval.knowledge_source)}{' '}
            knowledge source
          </p>
        </div>
      </header>
      {perSubquery.map((raw, index) => {
        const item = asRecord(raw)
        const hits = asArray(item.hits)
        return (
          <article className="qt-retrieval-block" key={index}>
            <header className="qt-retrieval-block__head">
              <div>
                <span className="qt-rank">Subquery #{asText(item.index)}</span>
                <strong>{asText(item.subquery)}</strong>
              </div>
              <StatusPill status={asText(item.status)} />
            </header>
            <dl className="qt-kv">
              <div>
                <dt>Search query</dt>
                <dd>{asText(item.search_query)}</dd>
              </div>
              <div>
                <dt>Retrieval method</dt>
                <dd>{asText(item.retrieval_method)}</dd>
              </div>
              <div>
                <dt>Results retrieved</dt>
                <dd>
                  {formatMetricValue(asNumber(item.hit_count))} ·{' '}
                  {formatMs(asNumber(item.duration_ms) ?? 0)}
                </dd>
              </div>
            </dl>
            {hits.length ? (
              <ol className="qt-hit-list">
                {hits.map((rawHit, hitIndex) => {
                  const hit = asRecord(rawHit)
                  return (
                    <li className="qt-hit" key={hitIndex}>
                      <header>
                        <span className="qt-rank">
                          #{valueText(hit.rank, String(hitIndex + 1))}
                        </span>
                        <strong>{asText(hit.title, 'Untitled document')}</strong>
                        <StudioPill tone="info">
                          score {formatMetricValue(asNumber(hit.score))}
                        </StudioPill>
                        <StudioPill>{asText(hit.backend, 'bm25')}</StudioPill>
                      </header>
                      <p className="qt-hit__meta">
                        {asText(hit.filename, asText(hit.document_id))}
                        {hit.section ? ` · ${asText(hit.section)}` : ''}
                        {hit.page !== null && hit.page !== undefined
                          ? ` · page ${valueText(hit.page)}`
                          : ''}
                        {` · ${formatMetricValue(asNumber(hit.content_length))} chars`}
                      </p>
                      <p className="qt-hit__snippet">{asText(hit.snippet)}</p>
                      <small className="pg-mono">
                        chunk {asText(hit.chunk_id)} · document{' '}
                        {asText(hit.document_id)}
                      </small>
                    </li>
                  )
                })}
              </ol>
            ) : (
              <p className="qt-muted">
                0 results retrieved for this subquery.
              </p>
            )}
          </article>
        )
      })}
      {!perSubquery.length && subqueries.length ? (
        <p className="qt-muted">No retrieval executions were returned.</p>
      ) : null}
    </section>
  )
}

function AggregationDetails({ result }: { result: QueryTransformationResult }) {
  const aggregation = asRecord(result.aggregation)
  const finalResults = asArray(aggregation.final_results)
  const duplicates = asArray(aggregation.duplicates)
  const operations = asArray(aggregation.operations_performed)
  const documentsSelected = asArray(
    aggregation.documents_selected_for_next_stage,
  )
  return (
    <section
      className="learn-panel qt-section"
      aria-label="Result Aggregation details"
    >
      <header className="learn-panel__head">
        <div>
          <h3>Result Aggregation</h3>
          <p>{asText(aggregation.label)}</p>
        </div>
      </header>
      <div className="qt-fact-grid">
        <div>
          <span>Total hits collected</span>
          <strong>
            {formatMetricValue(asNumber(aggregation.total_hits_collected))}
          </strong>
        </div>
        <div>
          <span>Unique hits before ranking</span>
          <strong>
            {formatMetricValue(asNumber(aggregation.unique_hits_before_ranking))}
          </strong>
        </div>
        <div>
          <span>Duplicates removed</span>
          <strong>
            {formatMetricValue(asNumber(aggregation.duplicates_removed))}
          </strong>
        </div>
        <div>
          <span>Final results selected</span>
          <strong>{formatMetricValue(finalResults.length)}</strong>
        </div>
      </div>
      <div className="qt-fact-grid">
        <div>
          <span>Rerank function used</span>
          <strong>{asText(aggregation.reranking_function)}</strong>
          <p>{asText(aggregation.reranking_nature)}</p>
        </div>
        <div>
          <span>Compression function used</span>
          <strong>{asText(aggregation.compression_function)}</strong>
        </div>
      </div>
      <h4>Operations actually performed</h4>
      <ol className="qt-operations">
        {operations.map((operation, index) => (
          <li key={index}>{asText(operation)}</li>
        ))}
      </ol>
      {duplicates.length ? (
        <details className="studio__details">
          <summary>Duplicates removed ({duplicates.length})</summary>
          <JsonBlock value={duplicates} />
        </details>
      ) : null}
      <h4>Final consolidated results</h4>
      {finalResults.length ? (
        <ol className="qt-hit-list">
          {finalResults.map((raw, index) => {
            const hit = asRecord(raw)
            return (
              <li className="qt-hit qt-hit--final" key={index}>
                <header>
                  <span className="qt-rank">#{asText(hit.rank, String(index + 1))}</span>
                  <strong>{asText(hit.title, 'Untitled document')}</strong>
                  <StudioPill tone="info">
                    score {formatMetricValue(asNumber(hit.score))}
                  </StudioPill>
                  <StudioPill>{asText(hit.backend, 'reranked')}</StudioPill>
                </header>
                <p className="qt-hit__meta">
                  {asText(hit.filename, asText(hit.document_id))}
                  {hit.section ? ` · ${asText(hit.section)}` : ''}
                  {hit.page !== null && hit.page !== undefined
                    ? ` · page ${valueText(hit.page)}`
                    : ''}
                </p>
                <p className="qt-hit__snippet">{asText(hit.snippet)}</p>
              </li>
            )
          })}
        </ol>
      ) : (
        <p className="qt-muted">No results were selected for the final context.</p>
      )}
      {documentsSelected.length ? (
        <>
          <h4>Documents selected for the next stage</h4>
          <div className="qt-chips">
            {documentsSelected.map((raw, index) => {
              const doc = asRecord(raw)
              return (
                <span className="qt-chip" key={index}>
                  {asText(doc.filename, asText(doc.title, 'Unnamed document'))}
                </span>
              )
            })}
          </div>
        </>
      ) : null}
      <h4>Final context text</h4>
      <pre className="qt-context">
        {asText(aggregation.final_context_text, 'No context selected.')}
      </pre>
    </section>
  )
}

function ExecutionTrace({ trace }: { trace: PlaygroundTraceStep[] }) {
  if (!trace.length) return null
  return (
    <section className="learn-panel qt-section" aria-label="Execution trace">
      <header className="learn-panel__head">
        <div>
          <h3>Execution Trace</h3>
          <p>Recorded stage steps from the actual backend run.</p>
        </div>
      </header>
      <div className="pg-table-scroll">
        <table className="pg-table pg-table--compact">
          <thead>
            <tr>
              <th>#</th>
              <th>Step</th>
              <th>Status</th>
              <th>Evidence</th>
              <th>Duration</th>
              <th>Summary</th>
            </tr>
          </thead>
          <tbody>
            {trace.map((step, index) => (
              <tr key={`${step.name}-${index}`}>
                <td>{index + 1}</td>
                <td>{step.name}</td>
                <td>
                  <StatusPill status={step.status} />
                </td>
                <td>{step.evidence_kind ?? '—'}</td>
                <td>
                  {typeof step.duration_ms === 'number'
                    ? formatMs(step.duration_ms)
                    : '—'}
                </td>
                <td>{step.summary}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export default function QueryTransformationResultView({
  result,
  trace,
  warnings,
  revealedCount,
  activeStageId,
  onSelectStage,
  onRevealNext,
  autoRun,
}: {
  result: QueryTransformationResult
  trace: PlaygroundTraceStep[]
  warnings: string[]
  revealedCount: number
  activeStageId: string
  onSelectStage: (stageId: string) => void
  onRevealNext: () => void
  autoRun: boolean
}) {
  const stages = result.pipeline?.stages ?? []
  const total = stages.length
  const activeIndex = Math.max(
    0,
    stages.findIndex((stage) => stage.id === activeStageId),
  )
  const activeStage = stages[activeIndex] ?? stages[0]
  const isRevealed = (stageId: string) =>
    stages.findIndex((stage) => stage.id === stageId) < revealedCount
  const subqueries = asArray(
    asRecord(result.decomposition).subqueries,
  ) as QueryTransformationSubquery[]
  const finalRevealed = isRevealed('final_output')
  if (!activeStage) return null
  return (
    <div className="qt-results">
      <section className="learn-panel qt-pipeline-panel" aria-label="Pipeline">
        <header className="learn-panel__head">
          <div>
            <h3>Execution Pipeline</h3>
            <p>
              {revealedCount} of {total} stages revealed.
              {!autoRun && revealedCount < total
                ? ' Use Next Stage to continue the walkthrough.'
                : ''}
            </p>
          </div>
          <div className="qt-badge-row">
            <StudioPill tone={revealedCount >= total ? 'ok' : 'info'}>
              {revealedCount >= total ? 'Complete' : 'In progress'}
            </StudioPill>
            {!autoRun && revealedCount < total ? (
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                onClick={onRevealNext}
              >
                Next Stage
              </button>
            ) : null}
          </div>
        </header>
        <div className="qt-stages" role="list">
          {stages.map((stage, index) => {
            const revealed = index < revealedCount
            const active = stage.id === activeStage.id
            const className = [
              'qt-stage',
              !revealed ? 'qt-stage--pending' : '',
              active ? 'qt-stage--active' : '',
              revealed ? `qt-stage--${statusTone(stage.status)}` : '',
            ]
              .filter(Boolean)
              .join(' ')
            return (
              <Fragment key={stage.id}>
                <button
                  type="button"
                  role="listitem"
                  className={className}
                  disabled={!revealed}
                  aria-current={active ? 'step' : undefined}
                  onClick={() => onSelectStage(stage.id)}
                >
                  <span className="qt-stage__num">{index + 1}</span>
                  <span className="qt-stage__body">
                    <strong>{stage.name}</strong>
                    <small>
                      {revealed
                        ? `${stage.status} · ${formatMs(stage.duration_ms)}`
                        : 'Pending'}
                    </small>
                  </span>
                </button>
                {index < stages.length - 1 ? (
                  <span className="qt-stage-arrow" aria-hidden="true">
                    ↓
                  </span>
                ) : null}
              </Fragment>
            )
          })}
        </div>
      </section>

      {activeStage ? (
        <StageDetail stage={activeStage} index={activeIndex} total={total} />
      ) : null}

      {result.rewriting && isRevealed('query_rewriting') ? (
        <RewritingDetails result={result} />
      ) : null}
      {result.decomposition && isRevealed('query_decomposition') ? (
        <DecompositionDetails
          result={result}
          retrievalRevealed={isRevealed('retrieval_for_each_subquery')}
        />
      ) : null}
      {result.llm_agent && isRevealed('llm_agent_processing') ? (
        <LlmAgentDetails result={result} />
      ) : null}
      {result.retrieval && isRevealed('retrieval_for_each_subquery') ? (
        <RetrievalDetails result={result} subqueries={subqueries} />
      ) : null}
      {result.aggregation && isRevealed('result_aggregation') ? (
        <AggregationDetails result={result} />
      ) : null}
      {result.architecture ? (
        <ArchitectureDiagram architecture={result.architecture} />
      ) : null}
      {trace.length ? <ExecutionTrace trace={trace} /> : null}
      {warnings.length ? (
        <section
          className="learn-panel qt-section"
          aria-label="Warnings"
        >
          <header className="learn-panel__head">
            <div>
              <h3>Warnings and fallbacks</h3>
            </div>
          </header>
          <ul className="qt-warning-list">
            {warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {finalRevealed ? (
        <section className="learn-panel qt-section" aria-label="Final Output">
          <header className="learn-panel__head">
            <div>
              <h3>Final Output</h3>
              <p>{asText(asRecord(result.final_output).note)}</p>
            </div>
            <StudioPill tone="info">
              Answer generated:{' '}
              {asRecord(result.final_output).answer_generated ? 'yes' : 'no'}
            </StudioPill>
          </header>
          <div className="qt-fact-grid">
            <div>
              <span>Final results</span>
              <strong>
                {formatMetricValue(
                  asNumber(asRecord(result.final_output).final_result_count),
                )}
              </strong>
            </div>
            <div>
              <span>LLM call made</span>
              <strong>
                {asRecord(result.final_output).llm_call_made ? 'Yes' : 'No'}
              </strong>
            </div>
          </div>
          <pre className="qt-context">
            {asText(
              asRecord(result.final_output).final_context_text,
              'No context selected.',
            )}
          </pre>
        </section>
      ) : null}
    </div>
  )
}
