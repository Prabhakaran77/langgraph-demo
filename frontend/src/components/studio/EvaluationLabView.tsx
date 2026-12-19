import { useState } from 'react'
import type { FormEvent } from 'react'

import {
  getStudioDatasets,
  getStudioEvaluationReport,
  runStudioEvaluation,
} from '../../api/studio'
import type {
  StudioDatasetSummary,
  StudioDatasetsResponse,
  StudioEvaluationReport,
} from '../../api/studio'
import {
  asRecord,
  humanizeKey,
  valueText,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  MetricGrid,
  StudioPill,
  StudioViewHeader,
  TagList,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

function DatasetPanel({
  title,
  dataset,
  note,
}: {
  title: string
  dataset: StudioDatasetSummary
  note: string
}) {
  return (
    <section className="learn-panel">
      <div className="learn-doc-head">
        <div>
          <p className="learn-kicker">Evaluation dataset</p>
          <h3>{title}</h3>
          <p className="studio__muted">{note}</p>
        </div>
        <div className="learn-upload-card__actions">
          {dataset.available ? (
            <StudioPill tone="ok">
              {dataset.case_count} {dataset.case_count === 1 ? 'case' : 'cases'}
            </StudioPill>
          ) : (
            <StudioPill tone="warn">Unavailable</StudioPill>
          )}
        </div>
      </div>

      {!dataset.available ? (
        <UnavailableNotice
          title="Dataset unavailable"
          reason={dataset.reason || 'Dataset file is missing or unreadable.'}
        />
      ) : (
        <>
          {dataset.notes ? <p className="studio__muted">{dataset.notes}</p> : null}
          {dataset.cases.length ? (
            <details className="studio__details">
              <summary>Look at the {dataset.case_count} evaluation cases</summary>
              <div className="studio__list">
                {dataset.cases.map((item, index) => (
                  <div className="studio__list-item" key={item.id ?? index}>
                    <div className="studio__row-between">
                      <strong>{item.question || '(no question)'}</strong>
                      {item.expected_terms?.length ? (
                        <span className="studio__muted">
                          expects {item.expected_terms.length} term(s)
                        </span>
                      ) : null}
                    </div>
                    {item.answer_preview ? (
                      <span className="studio__muted">
                        expected answer: {item.answer_preview}
                      </span>
                    ) : null}
                    {item.context_preview ? (
                      <span className="studio__muted">
                        context: {item.context_preview}
                      </span>
                    ) : null}
                    {item.expected?.length ? (
                      <span className="studio__checks">
                        {item.expected.map((expected) => (
                          <span
                            className="studio__tag"
                            key={`${expected.document_id}-${expected.section}-${expected.page ?? ''}`}
                          >
                            {expected.document_id} · {expected.section}
                            {expected.page !== undefined ? ` · p${expected.page}` : ''}
                          </span>
                        ))}
                      </span>
                    ) : null}
                    {item.tags?.length ? <TagList values={item.tags} /> : null}
                    {item.forbidden_document_ids?.length ? (
                      <span className="studio__muted">
                        must not cite: {item.forbidden_document_ids.join(', ')}
                      </span>
                    ) : null}
                  </div>
                ))}
              </div>
            </details>
          ) : (
            <EmptyState title="No cases in this dataset." />
          )}
          <details className="studio__details">
            <summary>Technical details for this dataset</summary>
            <KeyValueList
              data={{
                path: dataset.path,
                version: dataset.version || '',
                dataset_id: dataset.dataset_id || '',
                status: dataset.status || '',
                labels_reviewed: dataset.labels_reviewed ?? false,
                created: dataset.created || '',
                manifest: dataset.manifest || '',
                notes: dataset.notes || '',
                coverage: asRecord(dataset.coverage),
                case_count: dataset.case_count,
                note,
              }}
            />
          </details>
        </>
      )}
    </section>
  )
}

export function ReportView({ report }: { report: StudioEvaluationReport }) {
  if (!report.available) {
    return (
      <UnavailableNotice
        title="Evaluation report unavailable"
        reason={report.reason || 'Platform evaluation services are not configured.'}
      />
    )
  }
  const retrieval = report.retrieval
  const answers = report.answers
  const gate = report.release_gate
  const contamination = report.contamination
  return (
    <div className="learn-stack">
      <div className="learn-status-grid">
        <article
          className={
            gate
              ? gate.passed
                ? 'learn-status-card learn-status-card--ok'
                : 'learn-status-card learn-status-card--warn'
              : 'learn-status-card learn-status-card--muted'
          }
        >
          <header className="learn-status-card__head">
            <strong>Release gate</strong>
            <StudioPill tone={gate ? (gate.passed ? 'ok' : 'danger') : 'muted'}>
              {gate ? (gate.passed ? 'Passed' : 'Failed') : 'Not reported'}
            </StudioPill>
          </header>
          <p>
            {gate
              ? gate.passed
                ? 'All required quality checks passed for this evaluation.'
                : 'One or more quality checks did not pass yet.'
              : 'No release gate result was returned.'}
          </p>
        </article>

        <article
          className={
            contamination
              ? contamination.contaminated
                ? 'learn-status-card learn-status-card--warn'
                : 'learn-status-card learn-status-card--ok'
              : 'learn-status-card learn-status-card--muted'
          }
        >
          <header className="learn-status-card__head">
            <strong>Dataset overlap</strong>
            <StudioPill
              tone={
                contamination
                  ? contamination.contaminated
                    ? 'danger'
                    : 'ok'
                  : 'muted'
              }
            >
              {contamination
                ? contamination.contaminated
                  ? 'Overlap found'
                  : 'No overlap'
                : 'Not reported'}
            </StudioPill>
          </header>
          <p>
            {contamination
              ? contamination.contaminated
                ? 'Some evaluation questions also appear in the local corpus, which can inflate scores.'
                : 'Evaluation questions are separate from the local corpus, so scores are not inflated by memorized text.'
              : 'No dataset contamination report was returned.'}
          </p>
        </article>
      </div>

      <div className="learn-grid learn-grid--two">
        <section className="learn-panel">
          <p className="learn-kicker">Retrieval quality</p>
          <h3>Did we find the right passages?</h3>
          {retrieval ? (
            <>
              <p className="studio__muted">
                Measured across {retrieval.cases} case(s) looking at the top{' '}
                {retrieval.k} result(s) per question.
              </p>
              <MetricGrid metrics={retrieval.metrics} />
            </>
          ) : (
            <p className="studio__muted">No retrieval metrics were returned.</p>
          )}
        </section>

        <section className="learn-panel">
          <p className="learn-kicker">Answer quality</p>
          <h3>Did the answer match what was expected?</h3>
          {answers ? (
            <>
              <p className="studio__muted">
                Measured across {answers.cases} answer case(s).
              </p>
              <MetricGrid metrics={answers.metrics} />
            </>
          ) : (
            <p className="studio__muted">No answer metrics were returned.</p>
          )}
        </section>
      </div>

      <details className="studio__details">
        <summary>Technical details: report settings and measured run</summary>
        <KeyValueList
          data={{
            k: report.k ?? retrieval?.k ?? null,
            gold_version: report.gold_version || '',
            evidence: report.evidence || 'offline-local',
            live: report.live ?? false,
            measured_duration_ms: report.measured?.duration_ms ?? null,
            measured_timestamp: report.measured?.timestamp || '',
            measured_source: report.measured?.source || '',
            measured_k: report.measured?.k ?? null,
            note: report.note || '',
          }}
        />
      </details>

      {answers?.hallucination_risk ? (
        <details className="studio__details">
          <summary>Technical details: hallucination risk breakdown</summary>
          <MetricGrid metrics={answers.hallucination_risk} />
        </details>
      ) : null}

      {gate ? (
        <details className="studio__details">
          <summary>Technical details: release gate checks</summary>
          <div className="studio__list">
            {Object.entries(gate.checks).map(([name, passed]) => (
              <div className="studio__list-item studio__row-between" key={name}>
                <span>{humanizeKey(name)}</span>
                <StudioPill tone={passed ? 'ok' : 'danger'}>
                  {passed ? 'Passed' : 'Failed'}
                </StudioPill>
              </div>
            ))}
          </div>
        </details>
      ) : null}

      {contamination ? (
        <details className="studio__details">
          <summary>Technical details: dataset overlap report</summary>
          <KeyValueList
            data={{
              dataset_items: contamination.dataset_items ?? null,
              corpus_items: contamination.corpus_items ?? null,
              contaminated: contamination.contaminated,
              overlap_ratio: contamination.overlap_ratio,
              overlap: contamination.overlap,
            }}
          />
        </details>
      ) : null}

      {retrieval?.per_case?.length ? (
        <details className="studio__details">
          <summary>Per-case retrieval results</summary>
          <div className="studio__list">
            {retrieval.per_case.map((item, index) => (
              <div className="studio__list-item" key={String(item.id ?? index)}>
                <strong>
                  {valueText(item.id ?? item.question, `case ${index + 1}`)}
                </strong>
                <KeyValueList data={asRecord(item)} />
              </div>
            ))}
          </div>
        </details>
      ) : null}

      {answers?.per_case?.length ? (
        <details className="studio__details">
          <summary>Per-case answer results</summary>
          <div className="studio__list">
            {answers.per_case.map((item, index) => (
              <div className="studio__list-item" key={String(item.id ?? index)}>
                <strong>
                  {valueText(item.id ?? item.question, `case ${index + 1}`)}
                </strong>
                <KeyValueList data={asRecord(item)} />
              </div>
            ))}
          </div>
        </details>
      ) : null}
    </div>
  )
}

export default function EvaluationLabView() {
  const datasets = useStudioResource(() => getStudioDatasets())
  const [k, setK] = useState('4')
  const [report, setReport] = useState<StudioEvaluationReport | null>(null)
  const [reportBusy, setReportBusy] = useState(false)
  const [reportError, setReportError] = useState('')
  const [runBusy, setRunBusy] = useState(false)
  const [runError, setRunError] = useState('')
  const [runReport, setRunReport] = useState<StudioEvaluationReport | null>(null)

  const datasetData: StudioDatasetsResponse | null = datasets.data
  const activeReport = runReport ?? report

  function parsedK(): number {
    const value = Number(k)
    if (!Number.isFinite(value)) return 4
    return Math.max(1, Math.min(20, Math.round(value)))
  }

  async function loadReport(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setReportBusy(true)
    setReportError('')
    setRunReport(null)
    try {
      const next = await getStudioEvaluationReport(parsedK())
      setReport(next)
    } catch (caught) {
      setReportError(
        caught instanceof Error ? caught.message : 'Unable to load evaluation report.',
      )
    } finally {
      setReportBusy(false)
    }
  }

  async function executeRun(): Promise<void> {
    setRunBusy(true)
    setRunError('')
    try {
      const next = await runStudioEvaluation(parsedK())
      setRunReport(next)
    } catch (caught) {
      setRunError(
        caught instanceof Error ? caught.message : 'Evaluation run failed.',
      )
    } finally {
      setRunBusy(false)
    }
  }

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Measure quality"
        title="Evaluation Lab"
        description="Check how well retrieval finds the right passages and how well answers match expectations. Load a saved report or run a fresh evaluation."
        onRefresh={() => {
          datasets.reload()
          setRunReport(null)
          if (report) {
            void getStudioEvaluationReport(parsedK())
              .then(setReport)
              .catch(() => undefined)
          }
        }}
        busy={datasets.busy || reportBusy || runBusy}
      />

      {datasets.error ? (
        <InlineError message={datasets.error} onRetry={datasets.reload} />
      ) : null}
      {datasets.busy && !datasetData ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading evaluation datasets…
        </div>
      ) : null}

      <div className="learn-lab">
        <section className="learn-panel">
          <header className="learn-panel__head">
            <span className="learn-step-badge">1</span>
            <div>
              <h3>Run or load an evaluation</h3>
              <p>
                Pick how many results to check for each question. Loading the
                report shows the latest saved result; running evaluates the
                current system again.
              </p>
            </div>
          </header>
          <form
            className="studio__form studio__form--row"
            onSubmit={(event) => void loadReport(event)}
          >
            <label className="studio__field studio__field--narrow">
              <span>Results to check per question (1–20)</span>
              <input
                type="number"
                min={1}
                max={20}
                value={k}
                onChange={(event) => setK(event.target.value)}
              />
            </label>
            <div className="learn-form-actions">
              <button
                type="submit"
                className="studio__button"
                disabled={reportBusy || runBusy}
              >
                {reportBusy ? 'Loading report…' : 'Load report'}
              </button>
              <button
                type="button"
                className="studio__button studio__button--ghost"
                onClick={() => void executeRun()}
                disabled={runBusy || reportBusy}
              >
                {runBusy ? 'Running evaluation…' : 'Run evaluation'}
              </button>
            </div>
          </form>
          {reportError ? <InlineError message={reportError} /> : null}
          {runError ? <InlineError message={runError} /> : null}
          {!activeReport && !reportBusy && !runBusy ? (
            <EmptyState title="No evaluation report loaded yet.">
              Load the saved report or run a fresh evaluation to see scores.
            </EmptyState>
          ) : null}
        </section>

        {activeReport ? (
          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">2</span>
              <div>
                <h3>Evaluation results</h3>
                <p>
                  Scores come from the real evaluation run. Open the technical
                  details to inspect per-case results and measured timings.
                </p>
              </div>
            </header>
            <ReportView report={activeReport} />
          </section>
        ) : null}

        {datasetData ? (
          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">3</span>
              <div>
                <h3>Datasets behind the evaluation</h3>
                <p>
                  These repository datasets define the expected documents and
                  answers. Open them to see the exact test cases.
                </p>
              </div>
            </header>
            {!datasetData.available ? (
              <UnavailableNotice
                title="Evaluation datasets unavailable"
                reason={
                  datasetData.reason ||
                  'No dataset files were found in the repository.'
                }
              />
            ) : null}
            <DatasetPanel
              title="Gold retrieval dataset"
              dataset={datasetData.gold_set}
              note="Expected document and section labels from the local repository."
            />
            <DatasetPanel
              title="Answer cases dataset"
              dataset={datasetData.answer_cases}
              note="Answer and context previews are clipped by the backend."
            />
            <details className="studio__details">
              <summary>Technical details: dataset source note</summary>
              <p className="studio__muted">{datasetData.note}</p>
            </details>
          </section>
        ) : null}
      </div>
    </div>
  )
}
