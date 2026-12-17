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
  formatDateTime,
  formatMs,
  valueText,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  MetricGrid,
  StudioCard,
  StudioPill,
  StudioStat,
  StudioViewHeader,
  TagList,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

function DatasetCard({
  title,
  dataset,
  note,
}: {
  title: string
  dataset: StudioDatasetSummary
  note: string
}) {
  return (
    <StudioCard title={title} subtitle={dataset.path} wide>
      {!dataset.available ? (
        <UnavailableNotice
          title="Dataset unavailable"
          reason={dataset.reason || 'Dataset file is missing or unreadable.'}
        />
      ) : (
        <>
          <div className="studio__stats">
            <StudioStat label="Cases" value={dataset.case_count} />
            <StudioStat label="Version" value={dataset.version || '—'} />
            <StudioStat label="Dataset id" value={dataset.dataset_id || '—'} />
            <StudioStat
              label="Status"
              value={
                <StudioPill tone={dataset.status === 'final' ? 'ok' : 'info'}>
                  {dataset.status || '—'}
                </StudioPill>
              }
            />
            <StudioStat
              label="Labels reviewed"
              value={
                <StudioPill tone={dataset.labels_reviewed ? 'ok' : 'warn'}>
                  {dataset.labels_reviewed ? 'Yes' : 'No'}
                </StudioPill>
              }
            />
            {dataset.created ? (
              <StudioStat label="Created" value={formatDateTime(dataset.created)} />
            ) : null}
          </div>
          {dataset.notes ? <p className="studio__muted">{dataset.notes}</p> : null}
          {dataset.coverage && Object.keys(dataset.coverage).length ? (
            <>
              <h4 className="studio__subhead">Coverage</h4>
              <KeyValueList data={asRecord(dataset.coverage)} />
            </>
          ) : null}
          {dataset.manifest ? (
            <p className="studio__muted">Manifest: {dataset.manifest}</p>
          ) : null}
          {dataset.cases.length ? (
            <details className="studio__details" open>
              <summary>Cases ({dataset.case_count})</summary>
              <div className="studio__list">
                {dataset.cases.map((item, index) => (
                  <div className="studio__list-item" key={item.id ?? index}>
                    <div className="studio__row-between">
                      <strong>
                        {item.id ? `${item.id} · ` : ''}
                        {item.question || '(no question)'}
                      </strong>
                      {item.expected_terms?.length ? (
                        <span className="studio__muted">
                          {item.expected_terms.length} expected term(s)
                        </span>
                      ) : null}
                    </div>
                    {item.answer_preview ? (
                      <span className="studio__muted">
                        answer preview: {item.answer_preview}
                      </span>
                    ) : null}
                    {item.context_preview ? (
                      <span className="studio__muted">
                        context preview: {item.context_preview}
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
                        forbidden docs: {item.forbidden_document_ids.join(', ')}
                      </span>
                    ) : null}
                  </div>
                ))}
              </div>
            </details>
          ) : (
            <EmptyState title="No cases in dataset." />
          )}
          <p className="studio__muted">{note}</p>
        </>
      )}
    </StudioCard>
  )
}

function ReportView({ report }: { report: StudioEvaluationReport }) {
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
    <>
      <div className="studio__stats">
        <StudioStat label="k" value={report.k ?? retrieval?.k ?? '—'} />
        <StudioStat label="Gold version" value={report.gold_version || '—'} />
        <StudioStat
          label="Evidence"
          value={
            <StudioPill tone={report.live ? 'ok' : 'info'}>
              {report.evidence || 'offline-local'}
            </StudioPill>
          }
        />
        <StudioStat
          label="Release gate"
          value={
            <StudioPill tone={gate ? (gate.passed ? 'ok' : 'danger') : 'muted'}>
              {gate ? (gate.passed ? 'Passed' : 'Failed') : '—'}
            </StudioPill>
          }
        />
        {report.measured ? (
          <StudioStat
            label="Measured duration"
            value={formatMs(report.measured.duration_ms)}
            hint={`${report.measured.source} · ${formatDateTime(report.measured.timestamp)}`}
          />
        ) : null}
      </div>

      <div className="studio__grid studio__grid--two">
        <StudioCard title="Retrieval metrics" subtitle={`${retrieval?.cases ?? 0} case(s) · k=${retrieval?.k ?? report.k ?? '—'}`}>
          {retrieval ? (
            <>
              <MetricGrid metrics={retrieval.metrics} />
              {retrieval.per_case?.length ? (
                <details className="studio__details">
                  <summary>Per-case retrieval results</summary>
                  <div className="studio__list">
                    {retrieval.per_case.map((item, index) => (
                      <div className="studio__list-item" key={String(item.id ?? index)}>
                        <strong>{valueText(item.id ?? item.question, `case ${index + 1}`)}</strong>
                        <KeyValueList data={asRecord(item)} />
                      </div>
                    ))}
                  </div>
                </details>
              ) : null}
            </>
          ) : (
            <p className="studio__muted">No retrieval metrics returned.</p>
          )}
        </StudioCard>

        <StudioCard title="Answer metrics" subtitle={`${answers?.cases ?? 0} case(s)`}>
          {answers ? (
            <>
              <MetricGrid metrics={answers.metrics} />
              {answers.hallucination_risk ? (
                <>
                  <h4 className="studio__subhead">Hallucination risk</h4>
                  <MetricGrid metrics={answers.hallucination_risk} />
                </>
              ) : null}
              {answers.per_case?.length ? (
                <details className="studio__details">
                  <summary>Per-case answer results</summary>
                  <div className="studio__list">
                    {answers.per_case.map((item, index) => (
                      <div className="studio__list-item" key={String(item.id ?? index)}>
                        <strong>{valueText(item.id ?? item.question, `case ${index + 1}`)}</strong>
                        <KeyValueList data={asRecord(item)} />
                      </div>
                    ))}
                  </div>
                </details>
              ) : null}
            </>
          ) : (
            <p className="studio__muted">No answer metrics returned.</p>
          )}
        </StudioCard>
      </div>

      <div className="studio__grid studio__grid--two">
        <StudioCard title="Release gate" subtitle="Boolean checks computed by the platform evaluator.">
          {gate ? (
            <div className="studio__list">
              {Object.entries(gate.checks).map(([name, passed]) => (
                <div className="studio__list-item studio__row-between" key={name}>
                  <span>{name}</span>
                  <StudioPill tone={passed ? 'ok' : 'danger'}>
                    {passed ? 'Passed' : 'Failed'}
                  </StudioPill>
                </div>
              ))}
            </div>
          ) : (
            <p className="studio__muted">No release gate checks returned.</p>
          )}
        </StudioCard>

        <StudioCard
          title="Dataset contamination"
          subtitle="Overlap between evaluation cases and local corpus."
        >
          {contamination ? (
            <>
              <div className="studio__stats">
                <StudioStat label="Dataset items" value={contamination.dataset_items ?? '—'} />
                <StudioStat label="Corpus items" value={contamination.corpus_items ?? '—'} />
                <StudioStat
                  label="Contaminated"
                  value={
                    <StudioPill tone={contamination.contaminated ? 'danger' : 'ok'}>
                      {contamination.contaminated ? 'Yes' : 'No'}
                    </StudioPill>
                  }
                />
                <StudioStat
                  label="Overlap ratio"
                  value={`${(contamination.overlap_ratio * 100).toFixed(1)}%`}
                />
              </div>
              {contamination.overlap.length ? (
                <div className="studio__checks">
                  {contamination.overlap.map((item) => (
                    <span className="studio__tag" key={item}>
                      {item}
                    </span>
                  ))}
                </div>
              ) : (
                <p className="studio__muted">No overlapping items reported.</p>
              )}
            </>
          ) : (
            <p className="studio__muted">No contamination report returned.</p>
          )}
        </StudioCard>
      </div>
      {report.note ? <p className="studio__muted">{report.note}</p> : null}
    </>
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
        eyebrow="Module 07"
        title="Evaluation Lab"
        description="Actual repository evaluation datasets, offline retrieval and answer metrics, contamination checks, and measured evaluation runs."
        onRefresh={() => {
          datasets.reload()
          setRunReport(null)
          if (report) void getStudioEvaluationReport(parsedK()).then(setReport).catch(() => undefined)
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

      <StudioCard
        title="Evaluation execution"
        subtitle="Load the platform report at k or execute a measured evaluation run."
        wide
      >
        <form className="studio__form studio__form--row" onSubmit={(event) => void loadReport(event)}>
          <label className="studio__field studio__field--narrow">
            <span>Retrieval k (1–20)</span>
            <input
              type="number"
              min={1}
              max={20}
              value={k}
              onChange={(event) => setK(event.target.value)}
            />
          </label>
          <div className="studio__form-actions">
            <button type="submit" className="studio__button" disabled={reportBusy || runBusy}>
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
            Load the report at the requested k or run an offline-local evaluation.
          </EmptyState>
        ) : null}
        {activeReport ? <ReportView report={activeReport} /> : null}
      </StudioCard>

      {datasetData ? (
        <>
          {!datasetData.available ? (
            <UnavailableNotice
              title="Evaluation datasets unavailable"
              reason={datasetData.reason || 'No dataset files were found in the repository.'}
            />
          ) : null}
          <DatasetCard
            title="Gold retrieval dataset"
            dataset={datasetData.gold_set}
            note="Expected document/section labels from the local repository."
          />
          <DatasetCard
            title="Answer cases dataset"
            dataset={datasetData.answer_cases}
            note="Answer and context previews are clipped by the backend."
          />
          <p className="studio__muted">{datasetData.note}</p>
        </>
      ) : null}
    </div>
  )
}
