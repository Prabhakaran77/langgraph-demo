import type {
  PlaygroundTraceStep,
  RagEvaluationBenchmark,
  RagEvaluationCaseResult,
  RagEvaluationResult,
  RagEvaluationRetrievedDocument,
  RagEvaluationStage,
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

const STAGE_GUIDE: Record<string, { what: string; why: string }> = {
  user_query: {
    what: 'Your query and the expected relevant documents enter the evaluation.',
    why: 'Evaluation needs a question and a Gold Set of documents that should be relevant.',
  },
  knowledge_base_retrieval: {
    what: 'The retrieval system searches the knowledge base for your query.',
    why: 'We need the actual ranked documents returned by retrieval before measuring quality.',
  },
  ranked_documents: {
    what: 'Retrieved documents are listed in their exact retrieval order.',
    why: 'Every metric depends on which relevant documents appear and at which rank.',
  },
  gold_set_comparison: {
    what: 'Retrieved documents are compared against the expected relevant documents.',
    why: 'This shows what was found, what was missed, and where relevant documents appeared.',
  },
  metric_calculation: {
    what: 'Recall@K, MRR, and nDCG@K are calculated from the ranking and Gold Set.',
    why: 'Together they answer whether relevant documents were found, how high the first one ranked, and how good the overall ordering is.',
  },
  evaluation_results: {
    what: 'The metrics and evidence are presented for the single query or benchmark.',
    why: 'This is the final quality summary for the executed retrieval run.',
  },
}

function metricText(value: unknown): string {
  const number = asNumber(value)
  return number === null ? '—' : number.toFixed(4)
}

function stageSummary(
  stage: RagEvaluationStage,
  result: RagEvaluationResult,
): string {
  const output = asRecord(stage.output)
  switch (stage.id) {
    case 'user_query':
      return result.mode === 'benchmark'
        ? `${formatMetricValue(asNumber(output.query_count))} benchmark queries · Top-${result.top_k}`
        : `1 query · Top-${result.top_k}`
    case 'knowledge_base_retrieval':
      return `${formatMetricValue(asNumber(output.total_retrieved))} document result(s) retrieved`
    case 'ranked_documents':
      return `${formatMetricValue(asArray(output.cases).length)} ranked list(s) ready`
    case 'gold_set_comparison': {
      const cases = asArray(output.cases).map((item) => asRecord(item))
      const found = cases.reduce(
        (sum, item) => sum + Number(item.found_count || 0),
        0,
      )
      const expected = cases.reduce(
        (sum, item) => sum + Number(item.expected_count || 0),
        0,
      )
      const unmatched = cases.reduce(
        (sum, item) => sum + Number(item.unmatched_count || 0),
        0,
      )
      return `${found} of ${expected} expected document(s) found${unmatched ?
` · ${unmatched} unmatched` : ''}`
    }
    case 'metric_calculation': {
      const aggregate = asRecord(output.aggregate)
      return `Recall@K ${metricText(aggregate.average_recall_at_k)} · MRR ${metricText(aggregate.average_mrr)} · nDCG@K ${metricText(aggregate.average_ndcg_at_k)}`
    }
    case 'evaluation_results':
      return result.mode === 'benchmark'
        ? 'Benchmark summary ready'
        : 'Metric results ready'
    default:
      return stage.purpose
  }
}

function MetricCard({
  name,
  value,
  summary,
  calculation,
}: {
  name: string
  value: number
  summary: string
  calculation: Record<string, unknown>
}) {
  return (
    <article className="rag-eval__metric" aria-label={name}>
      <header className="rag-eval__metric-head">
        <span>{name}</span>
        <strong>{value.toFixed(4)}</strong>
      </header>
      <div className="rag-eval__metric-bar" aria-hidden="true">
        <span style={{ width: `${Math.max(0, Math.min(100, value * 100))}%` }} />
      </div>
      <p className="rag-eval__metric-summary">{summary}</p>
      <details className="studio__details">
        <summary>How this was calculated</summary>
        <dl className="rag-eval__kv">
          {Object.entries(calculation).map(([key, item]) => (
            <div key={key}>
              <dt>{humanizeKey(key)}</dt>
              <dd>{valueText(item)}</dd>
            </div>
          ))}
        </dl>
      </details>
    </article>
  )
}

function GoldSetComparison({
  caseResult,
}: {
  caseResult: RagEvaluationCaseResult
}) {
  return (
    <div className="rag-eval__gold-list">
      {caseResult.gold_set.rows.map((row, index) => {
        const status =
          row.status ||
          (row.found
            ? 'found'
            : row.matched_to_corpus === false
              ? 'unmatched'
              : 'not_retrieved')
        const statusLabel =
          row.status_label ||
          (status === 'found'
            ? `Found at rank #${row.retrieved_rank}`
            : status === 'ambiguous'
              ? 'Ambiguous Gold Set reference'
              : status === 'unmatched'
                ? 'Unmatched Gold Set entry'
                : 'Not retrieved in Top-K')
        const tone =
          status === 'found'
            ? 'ok'
            : status === 'ambiguous'
              ? 'danger'
              : 'warn'
        const explanation = row.missing_reason || row.match_explanation || ''
        return (
          <div
            className={
              status === 'found'
                ? 'rag-eval__gold-row rag-eval__gold-row--found'
                : 'rag-eval__gold-row rag-eval__gold-row--missing'
            }
            key={`${row.document_id}-${index}`}
          >
            <div className="rag-eval__gold-main">
              <span className="rag-eval__gold-name">
                {row.title || row.label}
              </span>
              {row.filename ? (
                <small className="rag-eval__muted">{row.filename}</small>
              ) : null}
              {row.label && row.label !== row.title ? (
                <small className="rag-eval__muted">
                  Gold Set reference: {row.label}
                </small>
              ) : null}
              {explanation ? (
                <small className="rag-eval__gold-reason">{explanation}</small>
              ) : null}
            </div>
            <StudioPill tone={tone}>{statusLabel}</StudioPill>
          </div>
        )
      })}
    </div>
  )
}

function RetrievedRanking({
  documents,
}: {
  documents: RagEvaluationRetrievedDocument[]
}) {
  if (!documents.length) {
    return (
      <p className="rag-eval__muted">
        No documents were retrieved for this query.
      </p>
    )
  }
  return (
    <ol className="rag-eval__ranking" aria-label="Retrieved and ranked documents">
      {documents.map((document) => (
        <li
          className={
            document.relevant
              ? 'rag-eval__doc rag-eval__doc--relevant'
              : 'rag-eval__doc'
          }
          key={`${document.rank}-${document.chunk_id}`}
        >
          <div className="rag-eval__doc-head">
            <span className="rag-eval__rank">#{document.rank}</span>
            <strong>{document.title || 'Untitled document'}</strong>
            <StudioPill tone={document.relevant ? 'ok' : 'muted'}>
              {document.relevant ? 'Relevant' : 'Not relevant'}
            </StudioPill>
            <span className="rag-eval__score">
              score {document.score === null ? '—' : document.score}
            </span>
          </div>
          <p className="rag-eval__doc-meta">
            {document.filename || document.document_id}
            {document.section ? ` · ${document.section}` : ''}
          </p>
          <p className="rag-eval__snippet">{document.snippet}</p>
          <p className="rag-eval__relevance-reason">
            <strong>Why:</strong>{' '}
            {document.relevance_reason ||
              (document.relevant
                ? 'Listed in the Gold Set.'
                : 'Not listed in the Gold Set.')}
          </p>
        </li>
      ))}
    </ol>
  )
}

function SingleResults({
  caseResult,
  topK,
}: {
  caseResult: RagEvaluationCaseResult
  topK: number
}) {
  const metrics = caseResult.metrics
  const calculations = caseResult.calculations
  return (
    <div className="rag-eval__single">
      <section className="learn-panel rag-eval__panel" aria-label="Metric results">
        <header className="learn-panel__head">
          <div>
            <h3>Evaluation Results</h3>
            <p>
              Query: “{caseResult.query}” · Top-K = {topK}
            </p>
          </div>
        </header>
        <div className="rag-eval__metric-grid">
          <MetricCard
            name="Recall@K"
            value={metrics.recall_at_k}
            summary={caseResult.summaries.recall_at_k}
            calculation={asRecord(calculations.recall_at_k)}
          />
          <MetricCard
            name="MRR"
            value={metrics.mrr}
            summary={caseResult.summaries.mrr}
            calculation={asRecord(calculations.mrr)}
          />
          <MetricCard
            name="nDCG@K"
            value={metrics.ndcg_at_k}
            summary={caseResult.summaries.ndcg_at_k}
            calculation={asRecord(calculations.ndcg_at_k)}
          />
        </div>
        {caseResult.zero_score_explanation ? (
          <div className="rag-eval__zero-note" role="note">
            <strong>Why the score is 0:</strong>{' '}
            {caseResult.zero_score_explanation}
          </div>
        ) : null}
      </section>

      <section className="learn-panel rag-eval__panel" aria-label="Retrieved documents">
        <header className="learn-panel__head">
          <div>
            <h3>Retrieved &amp; Ranked Documents</h3>
            <p>
              {caseResult.retrieved_count} document(s) returned by BM25 retrieval.
            </p>
            <p className="rag-eval__muted">
              Relevance is compared at document level using explicit Gold Set
              document ids.
Retrieval ranks chunks; the best-ranked chunk per document is
              shown.
</p>
          </div>
        </header>
        <RetrievedRanking documents={caseResult.retrieved} />
      </section>

      <section className="learn-panel rag-eval__panel" aria-label="Gold set comparison">
        <header className="learn-panel__head">
          <div>
            <h3>Gold Set Comparison</h3>
            <p>
              {caseResult.gold_set.found_count} found ·{' '}
              {caseResult.gold_set.missing_count ?? 0} matched but not retrieved ·{' '}
              {caseResult.gold_set.unmatched_count ?? 0} unmatched Gold Set
              reference(s) ·{' '}
              {caseResult.gold_set.expected_count} expected reference(s).
            </p>
            {caseResult.gold_set.note ?
(
              <p className="rag-eval__muted">{caseResult.gold_set.note}</p>
            ) : null}
          </div>
        </header>
        <GoldSetComparison caseResult={caseResult} />
      </section>
    </div>
  )
}

function BenchmarkResults({
  benchmark,
  previous,
}: {
  benchmark: RagEvaluationBenchmark
  previous: RagEvaluationBenchmark | null
}) {
  const averages = benchmark.average_metrics
  const previousAverages = previous?.average_metrics
  const compareRow = (label: string, key: keyof typeof averages) => {
    if (!previousAverages) return null
    const delta = Number(averages[key] || 0) - Number(previousAverages[key] || 0)
    return (
      <li key={key}>
        <strong>{label}:</strong> {Number(averages[key] || 0).toFixed(4)} (
        {delta >= 0 ? '+' : ''}
        {delta.toFixed(4)} vs previous run)
      </li>
    )
  }
  return (
    <div className="rag-eval__benchmark">
      <section className="learn-panel rag-eval__panel" aria-label="Benchmark summary">
        <header className="learn-panel__head">
          <div>
            <h3>Retrieval Benchmark</h3>
            <p>
              A benchmark evaluates multiple test queries against their expected
              relevant documents and averages the results.
            </p>
            <p>
              {benchmark.test_query_count} test query/queries · Top-{benchmark.k} ·
              {' '}
              {benchmark.dataset_source.replace(/_/g, ' ')}
            </p>
          </div>
        </header>
        <div className="rag-eval__metric-grid rag-eval__metric-grid--benchmark">
          <div className="rag-eval__metric rag-eval__metric--stat">
            <span>Test queries</span>
            <strong>{benchmark.test_query_count}</strong>
          </div>
          <div className="rag-eval__metric rag-eval__metric--stat">
            <span>Successful evaluations</span>
            <strong>{benchmark.successful_evaluations}</strong>
          </div>
          <div className="rag-eval__metric rag-eval__metric--stat">
            <span>Average Recall@K</span>
            <strong>{averages.average_recall_at_k.toFixed(4)}</strong>
          </div>
          <div className="rag-eval__metric rag-eval__metric--stat">
            <span>Average MRR</span>
            <strong>{averages.average_mrr.toFixed(4)}</strong>
          </div>
          <div className="rag-eval__metric rag-eval__metric--stat">
            <span>Average nDCG@K</span>
            <strong>{averages.average_ndcg_at_k.toFixed(4)}</strong>
          </div>
        </div>
        {previous ? (
          <div className="rag-eval__comparison" role="status">
            <strong>Comparison with previous benchmark run</strong>
            <ul>
              {compareRow('Recall@K', 'average_recall_at_k')}
              {compareRow('MRR', 'average_mrr')}
              {compareRow('nDCG@K', 'average_ndcg_at_k')}
            </ul>
          </div>
        ) : null}
      </section>

      <section className="learn-panel rag-eval__panel" aria-label="Benchmark cases">
        <header className="learn-panel__head">
          <div>
            <h3>Test Queries</h3>
            <p>
              {benchmark.queries_with_relevant_hits} of{' '}
              {benchmark.test_query_count} query/queries retrieved at least one
              expected document.
            </p>
          </div>
        </header>
        <div className="rag-eval__cases">
          {benchmark.cases.map((item, index) => (
            <article className="rag-eval__case" key={index}>
              <header className="rag-eval__case-head">
                <span className="rag-eval__case-index">#{index + 1}</span>
                <strong>{item.query}</strong>
              </header>
              <div className="rag-eval__case-metrics">
                <StudioPill>Recall@K {item.metrics.recall_at_k.toFixed(4)}</StudioPill>
                <StudioPill>MRR {item.metrics.mrr.toFixed(4)}</StudioPill>
                <StudioPill>nDCG@K {item.metrics.ndcg_at_k.toFixed(4)}</StudioPill>
              </div>
              <p className="rag-eval__case-line">
                <strong>Retrieved:</strong>{' '}
                {item.retrieved.length
                  ? item.retrieved
                      .map(
                        (doc) =>
                          `#${doc.rank} ${doc.title}${doc.relevant ? ' (relevant)' : ''}`,
                      )
                      .join(' → ')
                  : 'No documents retrieved.'}
              </p>
              <p className="rag-eval__case-line">
                <strong>Gold Set:</strong>{' '}
                {item.gold_set.found_count} found ·{' '}
                {item.gold_set.missing_count ?? 0} matched but not retrieved ·{' '}
                {item.gold_set.unmatched_count ?? 0} unmatched
</p>
              {item.gold_set.missing.length ?
(
                <p className="rag-eval__case-line">
                  <strong>Missing expected:</strong>{' '}
                  {item.gold_set.missing.map((row) => row.title).join(', ')}
                </p>
              ) : null}
              {item.zero_score_explanation ?
(
                <p className="rag-eval__case-line rag-eval__zero-inline">
                  <strong>Why 0:</strong> {item.zero_score_explanation}
                </p>
              ) : null}
              <details className="studio__details">
                <summary>View calculations and technical details</summary>
                <div className="rag-eval__case-detail">
                  <dl className="rag-eval__kv">
                    <div>
                      <dt>Recall@K</dt>
                      <dd>{valueText(asRecord(item.calculations.recall_at_k).substitution)}</dd>
                    </div>
                    <div>
                      <dt>MRR</dt>
                      <dd>{valueText(asRecord(item.calculations.mrr).substitution)}</dd>
                    </div>
                    <div>
                      <dt>nDCG@K</dt>
                      <dd>{valueText(asRecord(item.calculations.ndcg_at_k).substitution)}</dd>
                    </div>
                  </dl>
                  <RetrievedRanking documents={item.retrieved} />
                  <GoldSetComparison caseResult={item} />
                  <JsonBlock value={item.calculations} label="Metric calculations" />
                </div>
              </details>
            </article>
          ))}
        </div>
      </section>
    </div>
  )
}

function StageKeyOutput({
  stage,
  result,
}: {
  stage: RagEvaluationStage
  result: RagEvaluationResult
}) {
  if (stage.id === 'user_query') {
    return (
      <p>
        {result.mode === 'benchmark'
          ? `${asNumber(asRecord(stage.output).query_count) ?? 0} benchmark queries · Top-${result.top_k}`
          : `Query: “${asText(asRecord(stage.output).query, result.query)}”`}
      </p>
    )
  }
  if (stage.id === 'knowledge_base_retrieval') {
    const output = asRecord(stage.output)
    return (
      <p>
        {formatMetricValue(asNumber(output.total_retrieved))} ranked document
        result(s) from {asText(result.knowledge_base.source)}
        {result.knowledge_base.synthetic ? ' (synthetic sample)' : ''}.
      </p>
    )
  }
  if (stage.id === 'ranked_documents') {
    const cases = asArray(asRecord(stage.output).cases).map((item) =>
      asRecord(item),
    )
    return (
      <ul className="rag-eval__compact-list">
        {cases.slice(0, 5).map((item, index) => {
          const retrieved = asArray(item.retrieved).map((doc) =>
            asRecord(doc),
          )
          return (
            <li key={index}>
              <strong>{asText(item.query)}</strong>
              {': '}
              {retrieved.length
                ? retrieved
                    .map(
                      (doc) =>
                        `#${valueText(doc.rank)} ${asText(doc.title)}`,
                    )
                    .join(' → ')
                : 'No documents retrieved.'}
            </li>
          )
        })}
      </ul>
    )
  }
  if (stage.id === 'gold_set_comparison') {
    const cases = asArray(asRecord(stage.output).cases).map((item) =>
      asRecord(item),
    )
    return (
      <ul className="rag-eval__compact-list">
        {cases.slice(0, 5).map((item, index) => (
          <li key={index}>
            <strong>{asText(item.query)}</strong>: {valueText(item.found_count)}{' '}
            of {valueText(item.expected_count)} expected document(s) found,{' '}
            {valueText(item.missing_count)} missing.
          </li>
        ))}
      </ul>
    )
  }
  if (stage.id === 'metric_calculation') {
    const aggregate = asRecord(asRecord(stage.output).aggregate)
    return (
      <div className="rag-eval__inline-metrics">
        <span>Recall@K {metricText(aggregate.average_recall_at_k)}</span>
        <span>MRR {metricText(aggregate.average_mrr)}</span>
        <span>nDCG@K {metricText(aggregate.average_ndcg_at_k)}</span>
      </div>
    )
  }
  if (stage.id === 'evaluation_results') {
    return (
      <p>
        {result.mode === 'benchmark'
          ? `${result.benchmark?.test_query_count ?? 0} test query/queries evaluated.`
          : 'Single-query evaluation complete: Recall@K, MRR, and nDCG@K are ready below.'}
      </p>
    )
  }
  return <p className="rag-eval__muted">{stage.purpose}</p>
}

function StageDetail({
  stage,
  index,
  total,
  result,
}: {
  stage: RagEvaluationStage
  index: number
  total: number
  result: RagEvaluationResult
}) {
  const guide = STAGE_GUIDE[stage.id] ?? {
    what: stage.purpose,
    why: stage.purpose,
  }
  return (
    <div className="rag-eval__stage-explain">
      <div className="rag-eval__stage-answers">
        <div>
          <span>What is happening</span>
          <p>{guide.what}</p>
        </div>
        <div>
          <span>Why</span>
          <p>{guide.why}</p>
        </div>
        <div className="rag-eval__stage-answers--output">
          <span>Output</span>
          <StageKeyOutput stage={stage} result={result} />
        </div>
      </div>
      <details className="studio__details rag-eval__technical">
        <summary>View Technical Details</summary>
        <div className="rag-eval__technical-body">
          <dl className="rag-eval__kv">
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
          <JsonBlock
            value={{
              input: stage.input,
              processing: stage.processing,
              output: stage.output,
            }}
            label={`Stage ${index + 1} technical payload`}
          />
        </div>
      </details>
    </div>
  )
}

export default function RagEvaluationResultView({
  result,
  trace,
  warnings,
  revealedCount,
  activeStageId,
  onSelectStage,
  onRevealNext,
  autoRun,
  previousBenchmark,
}: {
  result: RagEvaluationResult
  trace: PlaygroundTraceStep[]
  warnings: string[]
  revealedCount: number
  activeStageId: string
  onSelectStage: (stageId: string) => void
  onRevealNext: () => void
  autoRun: boolean
  previousBenchmark: RagEvaluationBenchmark | null
}) {
  const stages = result.pipeline?.stages ?? []
  const total = stages.length
  const activeIndex = Math.max(
    0,
    stages.findIndex((stage) => stage.id === activeStageId),
  )
  const activeStage = stages[activeIndex] ?? stages[0]
  if (!activeStage) return null
  return (
    <div className="rag-eval__results">
      <section className="learn-panel rag-eval__panel" aria-label="Execution pipeline">
        <header className="learn-panel__head">
          <div>
            <h3>Execution Pipeline</h3>
            <p>
              {revealedCount} of {total} stages revealed.
              {!autoRun && revealedCount < total
                ? ' Use Next Stage to continue.'
                : ''}
            </p>
          </div>
          <div className="rag-eval__badges">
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
        <ol className="rag-eval__flow" aria-label="Evaluation pipeline stages">
          {stages.map((stage, index) => {
            const revealed = index < revealedCount
            const active = stage.id === activeStage.id
            return (
              <li
                className={[
                  'rag-eval__flow-item',
                  active ? 'rag-eval__flow-item--active' : '',
                  !revealed ? 'rag-eval__flow-item--pending' : '',
                ]
                  .filter(Boolean)
                  .join(' ')}
                key={stage.id}
              >
                <button
                  type="button"
                  className="rag-eval__flow-head"
                  disabled={!revealed}
                  aria-expanded={active}
                  aria-current={active ? 'step' : undefined}
                  onClick={() => onSelectStage(stage.id)}
                >
                  <span className="rag-eval__flow-num">{index + 1}</span>
                  <span className="rag-eval__flow-main">
                    <span className="rag-eval__flow-title">
                      <strong>{stage.name}</strong>
                      <StatusPill status={revealed ? stage.status : 'pending'} />
                    </span>
                    <span className="rag-eval__flow-summary">
                      {revealed
                        ? stageSummary(stage, result)
                        : 'Waiting to run…'}
                    </span>
                  </span>
                  <span className="rag-eval__chevron" aria-hidden="true">
                    {active ? '▴' : '▾'}
                  </span>
                </button>
                {active && revealed ? (
                  <StageDetail stage={stage} index={index} total={total} result={result} />
                ) : null}
                {index < stages.length - 1 ? (
                  <span className="rag-eval__flow-arrow" aria-hidden="true">
                    ↓
                  </span>
                ) : null}
              </li>
            )
          })}
        </ol>
      </section>

      {revealedCount >= total ? (
        result.mode === 'benchmark' && result.benchmark ? (
          <BenchmarkResults
            benchmark={result.benchmark}
            previous={previousBenchmark}
          />
        ) : result.single ? (
          <SingleResults caseResult={result.single} topK={result.top_k} />
        ) : null
      ) : null}

      {warnings.length ? (
        <section className="learn-panel rag-eval__panel" aria-label="Warnings">
          <header className="learn-panel__head">
            <div>
              <h3>Warnings</h3>
            </div>
          </header>
          <ul className="rag-eval__warnings">
            {warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </section>
      ) : null}

      {trace.length ? (
        <details className="studio__details rag-eval__global-details">
          <summary>View Execution Trace</summary>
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
                    <td>{step.status}</td>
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
        </details>
      ) : null}
    </div>
  )
}
