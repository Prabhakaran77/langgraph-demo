import { Fragment } from 'react'

import type {
  PlaygroundTraceStep,
  QueryTransformationStage,
  QueryTransformationSubquery,
  QueryTransformationResult,
} from '../../api/playground'
import {
  asArray,
  asNumber,
  asRecord,
  asText,
  formatMetricValue,
} from '../../lib/playground'
import { formatMs, humanizeKey, valueText } from '../../lib/studio'
import type { Tone } from '../../lib/studio'
import { JsonBlock } from './PlaygroundUi'
import { StudioPill } from './StudioUi'

function statusTone(status: string): Tone {
  const normalized = String(status || '').toLowerCase()
  if (
    normalized === 'completed' ||
    normalized === 'succeeded' ||
    normalized === 'ok'
  ) {
    return 'ok'
  }
  if (
    normalized === 'fallback' ||
    normalized === 'warn' ||
    normalized === 'warning'
  ) {
    return 'warn'
  }
  if (normalized === 'error' || normalized === 'failed') return 'danger'
  if (normalized === 'pending') return 'muted'
  return 'info'
}

function StatusPill({ status }: { status: string }) {
  return <StudioPill tone={statusTone(status)}>{status || 'pending'}</StudioPill>
}

const STAGE_GUIDE: Record<string, { what: string; why: string }> = {
  user_query: {
    what: 'Your question enters the playground exactly as typed.',
    why: 'It is the source for every transformation and retrieval step that follows.',
  },
  query_analysis: {
    what: 'The query is checked for content words, known domain terms, and clause boundaries.',
    why: 'The pipeline needs this to decide how to rewrite and split the query.',
  },
  query_rewriting: {
    what: 'The query is normalized into search-friendly terms with related synonyms.',
    why: 'Search can match related terminology while keeping the original intent.',
  },
  query_decomposition: {
    what: 'The query is split into focused subqueries.',
    why: 'Each part can be retrieved independently instead of mixing different needs in one search.',
  },
  llm_agent_processing: {
    what: 'A local routing policy decides how the transformed query will be handled.',
    why: 'The pipeline records whether an AI model is called; this pipeline uses deterministic local code.',
  },
  retrieval_for_each_subquery: {
    what: 'Each subquery searches the documents you are allowed to access.',
    why: 'Every subquery needs its own supporting evidence before results can be combined.',
  },
  result_aggregation: {
    what: 'Retrieved passages are deduplicated, scored, shortened, and limited to the final result count.',
    why: 'The final context should contain the strongest unique evidence without duplicates.',
  },
  final_output: {
    what: 'The consolidated retrieval context is assembled as the final result.',
    why: 'This is the evidence passed to the next stage; no natural-language answer is generated here.',
  },
}

function stageSummary(
  stage: QueryTransformationStage,
  result: QueryTransformationResult,
): string {
  const output = asRecord(stage.output)
  switch (stage.id) {
    case 'user_query': {
      const query = asText(output.query, result.query)
      return `${query.length} character(s) received`
    }
    case 'query_analysis':
      return `${formatMetricValue(asNumber(output.token_count))} content term(s) · ${formatMetricValue(asNumber(output.clause_markers ? asArray(output.clause_markers).length : 0))} clause marker(s)`
    case 'query_rewriting': {
      const added = asArray(output.added_terms).length
      return added
        ? `${added} related search term(s) added`
        : 'Query normalized into search terms'
    }
    case 'query_decomposition':
      return `${formatMetricValue(asNumber(output.subquery_count))} focused subquery/subqueries`
    case 'llm_agent_processing':
      return output.llm_call_made
        ? 'LLM call made'
        : 'No LLM call · local routing plan'
    case 'retrieval_for_each_subquery':
      return `${formatMetricValue(asNumber(output.total_hits))} hit(s) across ${formatMetricValue(asArray(output.per_subquery).length)} subquery/subqueries`
    case 'result_aggregation':
      return `${formatMetricValue(asNumber(output.total_hits_collected))} hit(s) → ${formatMetricValue(asNumber(output.unique_hits_before_ranking))} unique → ${formatMetricValue(asArray(output.final_results).length)} final`
    case 'final_output':
      return `${formatMetricValue(asNumber(output.final_result_count))} final result(s)`
    default:
      return stage.purpose
  }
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
    if (value.every((item) => item === null || typeof item !== 'object')) {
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

function StageKeyOutput({
  stage,
  result,
}: {
  stage: QueryTransformationStage
  result: QueryTransformationResult
}) {
  const output = asRecord(stage.output)
  switch (stage.id) {
    case 'user_query':
      return (
        <p className="qt-stage-output-text">
          {asText(output.query, result.query)}
        </p>
      )
    case 'query_analysis': {
      const tokens = asArray(output.content_tokens).map((item) =>
        asText(item),
      )
      return (
        <div className="qt-chips">
          {tokens.slice(0, 12).map((token, index) => (
            <span className="qt-chip" key={`${token}-${index}`}>
              {token}
            </span>
          ))}
          {tokens.length > 12 ? (
            <span className="qt-muted">+{tokens.length - 12} more</span>
          ) : null}
        </div>
      )
    }
    case 'query_rewriting': {
      const added = asArray(output.added_terms).map((item) =>
        asText(item),
      )
      return added.length ? (
        <div className="qt-chips">
          {added.slice(0, 12).map((term, index) => (
            <span className="qt-chip qt-chip--added" key={`${term}-${index}`}>
              {term}
            </span>
          ))}
        </div>
      ) : (
        <p className="qt-muted">
          No synonym expansion was available; content terms were preserved.
        </p>
      )
    }
    case 'query_decomposition':
      return (
        <p className="qt-stage-output-text">
          {formatMetricValue(asNumber(output.subquery_count))} focused
          subquery/subqueries were created for individual retrieval.
        </p>
      )
    case 'llm_agent_processing':
      return (
        <div className="qt-stage-output-stack">
          <p>
            <strong>LLM call made:</strong>{' '}
            {output.llm_call_made ? 'Yes' : 'No'}
          </p>
          <p className="qt-muted">{asText(output.decision)}</p>
        </div>
      )
    case 'retrieval_for_each_subquery': {
      const perSubquery = asArray(output.per_subquery)
      return (
        <ul className="qt-compact-list">
          {perSubquery.slice(0, 8).map((raw, index) => {
            const item = asRecord(raw)
            return (
              <li key={index}>
                <strong>{asText(item.subquery)}</strong> —{' '}
                {formatMetricValue(asNumber(item.hit_count))} hit(s)
              </li>
            )
          })}
        </ul>
      )
    }
    case 'result_aggregation':
      return (
        <p className="qt-stage-output-text">
          {formatMetricValue(asNumber(output.total_hits_collected))} hit(s)
          collected →{' '}
          {formatMetricValue(asNumber(output.unique_hits_before_ranking))}{' '}
          unique → {formatMetricValue(asArray(output.final_results).length)}{' '}
          selected for the final result.
        </p>
      )
    case 'final_output': {
      const finalResults = asArray(
        asRecord(result.aggregation).final_results,
      )
      return (
        <div className="qt-stage-output-stack">
          <p>
            <strong>
              {formatMetricValue(asNumber(output.final_result_count))}
            </strong>{' '}
            final result(s) · Answer generated:{' '}
            <strong>{output.answer_generated ? 'Yes' : 'No'}</strong>
          </p>
          {finalResults.length ? (
            <p className="qt-muted">
              {asText(asRecord(finalResults[0]).title, 'Untitled document')}
              {asText(asRecord(finalResults[0]).snippet)
                ? `: ${asText(asRecord(finalResults[0]).snippet)}`
                : ''}
            </p>
          ) : (
            <p className="qt-muted">No context was selected.</p>
          )}
        </div>
      )
    }
    default:
      return <p className="qt-stage-output-text">{stage.purpose}</p>
  }
}

// ---------------------------------------------------------------------------
// Technical detail sections (rendered only inside collapsed details)
// ---------------------------------------------------------------------------

function RewritingTechnical({ result }: { result: QueryTransformationResult }) {
  const rewriting = asRecord(result.rewriting)
  const improvements = asArray(rewriting.terminology_improvements)
  return (
    <section className="qt-technical-section" aria-label="Query Rewriting details">
      <h4>Query Rewriting</h4>
      <dl className="qt-kv">
        <div>
          <dt>Original query</dt>
          <dd>{asText(rewriting.before)}</dd>
        </div>
        <div>
          <dt>Rewritten query</dt>
          <dd>{asText(rewriting.after)}</dd>
        </div>
        <div>
          <dt>Why rewritten</dt>
          <dd>{asText(rewriting.why_rewritten)}</dd>
        </div>
        <div>
          <dt>Intent preserved</dt>
          <dd>{asText(rewriting.intent_preserved)}</dd>
        </div>
        <div>
          <dt>Method</dt>
          <dd>
            {asText(rewriting.method)} · LLM used:{' '}
            {rewriting.llm_used ? 'yes' : 'no'}
          </dd>
        </div>
      </dl>
      {improvements.length ? (
        <div className="qt-improvements">
          <h5>Terminology improvements</h5>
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

function DecompositionTechnical({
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
      className="qt-technical-section"
      aria-label="Query Decomposition details"
    >
      <h4>Query Decomposition</h4>
      <p className="qt-muted">
        Method: {asText(decomposition.method, 'decompose_query')} ·{' '}
        {formatMetricValue(asNumber(decomposition.subquery_count))}{' '}
        subquery/subqueries
      </p>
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

function LlmAgentTechnical({ result }: { result: QueryTransformationResult }) {
  const agent = asRecord(result.llm_agent)
  const llmConfig = asRecord(agent.llm_configuration)
  const promptSent = agent.prompt_sent
  const modelResponse = agent.model_response
  return (
    <section className="qt-technical-section" aria-label="LLM and Agent details">
      <h4>LLM / Agent Processing</h4>
      <dl className="qt-kv">
        <div>
          <dt>Component</dt>
          <dd>{asText(agent.component)}</dd>
        </div>
        <div>
          <dt>Component role</dt>
          <dd>{asText(agent.component_role)}</dd>
        </div>
        <div>
          <dt>LLM call made</dt>
          <dd>{agent.llm_call_made ? 'Yes' : 'No'}</dd>
        </div>
        <div>
          <dt>LLM availability reason</dt>
          <dd>{asText(llmConfig.reason)}</dd>
        </div>
        <div>
          <dt>Agent decision</dt>
          <dd>{asText(agent.decision)}</dd>
        </div>
        <div>
          <dt>Tools invoked</dt>
          <dd>
            {asArray(agent.tools_invoked)
              .map((item) => asText(item))
              .join(', ') || 'None'}
          </dd>
        </div>
        <div>
          <dt>Tools planned next</dt>
          <dd>
            {asArray(agent.tools_planned_next)
              .map((item) => asText(item))
              .join(', ') || 'None'}
          </dd>
        </div>
      </dl>
      <details className="studio__details">
        <summary>Structured input sent to AgenticRagRouter</summary>
        <JsonBlock value={agent.structured_input} />
      </details>
      <details className="studio__details">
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

function RetrievalTechnical({
  result,
}: {
  result: QueryTransformationResult
}) {
  const retrieval = asRecord(result.retrieval)
  const perSubquery = asArray(retrieval.per_subquery)
  return (
    <section className="qt-technical-section" aria-label="Retrieval details">
      <h4>Retrieval for Each Subquery</h4>
      <p className="qt-muted">
        {perSubquery.length} retrieval execution(s) · method:{' '}
        {asText(retrieval.retrieval_method)} · {asText(retrieval.knowledge_source)}{' '}
        knowledge source
      </p>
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
              <p className="qt-muted">0 results retrieved for this subquery.</p>
            )}
          </article>
        )
      })}
      {!perSubquery.length ? (
        <p className="qt-muted">No retrieval executions were returned.</p>
      ) : null}
    </section>
  )
}

function AggregationTechnical({
  result,
}: {
  result: QueryTransformationResult
}) {
  const aggregation = asRecord(result.aggregation)
  const finalResults = asArray(aggregation.final_results)
  const duplicates = asArray(aggregation.duplicates)
  const operations = asArray(aggregation.operations_performed)
  const documentsSelected = asArray(
    aggregation.documents_selected_for_next_stage,
  )
  return (
    <section className="qt-technical-section" aria-label="Aggregation details">
      <h4>Result Aggregation</h4>
      <dl className="qt-kv">
        <div>
          <dt>Total hits collected</dt>
          <dd>{formatMetricValue(asNumber(aggregation.total_hits_collected))}</dd>
        </div>
        <div>
          <dt>Unique hits before ranking</dt>
          <dd>
            {formatMetricValue(asNumber(aggregation.unique_hits_before_ranking))}
          </dd>
        </div>
        <div>
          <dt>Duplicates removed</dt>
          <dd>{formatMetricValue(asNumber(aggregation.duplicates_removed))}</dd>
        </div>
        <div>
          <dt>Final results selected</dt>
          <dd>{formatMetricValue(finalResults.length)}</dd>
        </div>
        <div>
          <dt>Rerank function</dt>
          <dd>
            {asText(aggregation.reranking_function)} —{' '}
            {asText(aggregation.reranking_nature)}
          </dd>
        </div>
        <div>
          <dt>Compression function</dt>
          <dd>{asText(aggregation.compression_function)}</dd>
        </div>
      </dl>
      <h5>Operations actually performed</h5>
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
      <h5>Final consolidated results</h5>
      {finalResults.length ? (
        <ol className="qt-hit-list">
          {finalResults.map((raw, index) => {
            const hit = asRecord(raw)
            return (
              <li className="qt-hit qt-hit--final" key={index}>
                <header>
                  <span className="qt-rank">
                    #{asText(hit.rank, String(index + 1))}
                  </span>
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
          <h5>Documents selected for the next stage</h5>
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
      <h5>Final context text</h5>
      <pre className="qt-context">
        {asText(aggregation.final_context_text, 'No context selected.')}
      </pre>
    </section>
  )
}

function SpecializedTechnical({
  stageId,
  result,
  retrievalRevealed,
}: {
  stageId: string
  result: QueryTransformationResult
  retrievalRevealed: boolean
}) {
  if (stageId === 'query_rewriting') {
    return <RewritingTechnical result={result} />
  }
  if (stageId === 'query_decomposition') {
    return (
      <DecompositionTechnical
        result={result}
        retrievalRevealed={retrievalRevealed}
      />
    )
  }
  if (stageId === 'llm_agent_processing') {
    return <LlmAgentTechnical result={result} />
  }
  if (stageId === 'retrieval_for_each_subquery') {
    return <RetrievalTechnical result={result} />
  }
  if (stageId === 'result_aggregation') {
    return <AggregationTechnical result={result} />
  }
  return null
}

function StageDetail({
  stage,
  index,
  total,
  result,
  retrievalRevealed,
}: {
  stage: QueryTransformationStage
  index: number
  total: number
  result: QueryTransformationResult
  retrievalRevealed: boolean
}) {
  const guide = STAGE_GUIDE[stage.id] ?? {
    what: stage.purpose,
    why: stage.purpose,
  }
  return (
    <div
      className="qt-stage-explain"
      aria-label={`Stage ${index + 1} details: ${stage.name}`}
    >
      <div className="qt-stage-explain__grid">
        <div className="qt-stage-answer">
          <span>What is happening</span>
          <p>{guide.what}</p>
        </div>
        <div className="qt-stage-answer">
          <span>Why</span>
          <p>{guide.why}</p>
        </div>
        <div className="qt-stage-answer qt-stage-answer--output">
          <span>Output</span>
          <StageKeyOutput stage={stage} result={result} />
        </div>
      </div>
      <details className="studio__details qt-technical-details">
        <summary>View Technical Details</summary>
        <div className="qt-technical-body">
          <dl className="qt-kv">
            <div>
              <dt>Stage</dt>
              <dd>
                {index + 1} of {total} · {stage.id}
              </dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>{stage.status}</dd>
            </div>
            <div>
              <dt>Execution time</dt>
              <dd>{formatMs(stage.duration_ms)}</dd>
            </div>
            <div>
              <dt>Stage purpose</dt>
              <dd>{stage.purpose}</dd>
            </div>
          </dl>
          <div className="qt-technical-grid">
            <section>
              <h4>Input received</h4>
              <StructuredValue value={stage.input} />
            </section>
            <section>
              <h4>Processing performed</h4>
              <StructuredValue value={stage.processing} />
            </section>
            <section>
              <h4>Output generated</h4>
              <StructuredValue value={stage.output} />
            </section>
          </div>
          <SpecializedTechnical
            stageId={stage.id}
            result={result}
            retrievalRevealed={retrievalRevealed}
          />
          <details className="studio__details">
            <summary>Raw stage JSON</summary>
            <JsonBlock value={stage} label={`Stage ${index + 1} raw payload`} />
          </details>
        </div>
      </details>
    </div>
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
    <section className="qt-technical-section" aria-label="Architecture diagram">
      <h4>Architecture</h4>
      <p className="qt-muted">
        Actual data flow and component boundaries.
Inactive components are marked.
      </p>
      <div className="qt-architecture__flow" role="list">
        {nodes.map((node, index) => (
          <Fragment key={node.id}>
            <article
              role="listitem"
              className={
                node.active
                  ?
'qt-arch-node'
                  : 'qt-arch-node qt-arch-node--inactive'
              }
            >
              <header>
                <strong>{node.label}</strong>
                <span
                  className={
                    node.active
                      ?
'qt-arch-state qt-arch-state--active'
                      : 'qt-arch-state'
                  }
                >
                  {node.active ?
'Active' : 'Not invoked'}
                </span>
              </header>
              <p>{node.detail}</p>
            </article>
            {index < nodes.length - 1 ?
(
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
              {edge.label ?
` (${edge.label})` : ''}
            </li>
          ))}
        </ul>
        <JsonBlock value={architecture?.mermaid ??
''} label="Mermaid source" />
      </details>
    </section>
  )
}

function ExecutionTrace({ trace }: { trace: PlaygroundTraceStep[] }) {
  if (!trace.length) return null
  return (
    <section className="qt-technical-section" aria-label="Execution trace">
      <h4>Execution Trace</h4>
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
                <td>{step.evidence_kind ??
'—'}</td>
                <td>
                  {typeof step.duration_ms === 'number'
                    ?
formatMs(step.duration_ms)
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
  const rewriting = asRecord(result.rewriting)
  const rewritingRevealed = isRevealed('query_rewriting')
  const decompositionRevealed = isRevealed('query_decomposition')
  const retrievalRevealed = isRevealed('retrieval_for_each_subquery')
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
        <ol className="qt-flow" aria-label="Eight-stage query transformation pipeline">
          {stages.map((stage, index) => {
            const revealed = index < revealedCount
            const active = stage.id === activeStage.id
            const itemClassName = [
              'qt-flow__item',
              active ? 'qt-flow__item--active' : '',
              !revealed ? 'qt-flow__item--pending' : '',
              revealed ? `qt-flow__item--${statusTone(stage.status)}` : '',
            ]
              .filter(Boolean)
              .join(' ')
            return (
              <li className={itemClassName} key={stage.id}>
                <button
                  type="button"
                  className="qt-flow__head"
                  disabled={!revealed}
                  aria-expanded={active}
                  aria-current={active ? 'step' : undefined}
                  onClick={() => onSelectStage(stage.id)}
                >
                  <span className="qt-flow__num">{index + 1}</span>
                  <span className="qt-flow__main">
                    <span className="qt-flow__title">
                      <strong>{stage.name}</strong>
                      <StatusPill status={revealed ? stage.status : 'pending'} />
                    </span>
                    <span className="qt-flow__summary">
                      {revealed
                        ? stageSummary(stage, result)
                        : 'Waiting to run…'}
                    </span>
                  </span>
                  <span className="qt-flow__chevron" aria-hidden="true">
                    {active ? '▴' : '▾'}
                  </span>
                </button>
                {active && revealed ? (
                  <StageDetail
                    stage={stage}
                    index={index}
                    total={total}
                    result={result}
                    retrievalRevealed={retrievalRevealed}
                  />
                ) : null}
                {index < stages.length - 1 ? (
                  <span className="qt-flow__arrow" aria-hidden="true">
                    ↓
                  </span>
                ) : null}
              </li>
            )
          })}
        </ol>
      </section>

      <section
        className="learn-panel qt-query-focus"
        aria-label="Query transformation overview"
      >
        <header className="learn-panel__head">
          <div>
            <h3>Query Transformation</h3>
            <p>Original query → searchable rewrite → focused subqueries.</p>
          </div>
        </header>
        {rewritingRevealed ? (
          <div className="qt-before-after">
            <article className="qt-query-box">
              <h4>Original Query</h4>
              <p>{asText(rewriting.before, result.query)}</p>
            </article>
            <span className="qt-before-after__arrow" aria-hidden="true">
              →
            </span>
            <article className="qt-query-box qt-query-box--after">
              <h4>Rewritten Query</h4>
              <p>{asText(rewriting.after)}</p>
            </article>
          </div>
        ) : (
          <p className="qt-muted">
            The rewritten query will appear after the Query Rewriting stage.
          </p>
        )}
        <div className="qt-query-focus__subqueries">
          <h4>Decomposed Subqueries</h4>
          {decompositionRevealed ? (
            subqueries.length ? (
              <ol className="qt-subquery-summary-list">
                {subqueries.map((raw, index) => {
                  const item = raw as QueryTransformationSubquery
                  return (
                    <li key={index}>
                      <span className="qt-rank">#{item.index}</span>
                      <span>{item.subquery}</span>
                    </li>
                  )
                })}
              </ol>
            ) : (
              <p className="qt-muted">No subqueries were produced.</p>
            )
          ) : (
            <p className="qt-muted">
              Subqueries will appear after the Query Decomposition stage.
            </p>
          )}
        </div>
      </section>

      {warnings.length ? (
        <section className="learn-panel qt-section" aria-label="Warnings">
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

      <details className="studio__details qt-global-details">
        <summary>View Architecture &amp; Execution Trace</summary>
        <div className="qt-global-details__body">
          <ArchitectureDiagram architecture={result.architecture} />
          {trace.length ? <ExecutionTrace trace={trace} /> : null}
        </div>
      </details>
    </div>
  )
}
