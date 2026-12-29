import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'

import {
  cancelPlaygroundRun,
  comparePlayground,
  createPlaygroundExperiment,
  deletePlaygroundExperiment,
  duplicatePlaygroundExperiment,
  executePlaygroundExperiment,
  getPlaygroundDashboard,
  getPlaygroundExperiment,
  getPlaygroundLabs,
  updatePlaygroundExperiment,
} from '../../api/playground'
import type {
  PlaygroundBenchmarkReport,
  PlaygroundComparison,
  PlaygroundDashboard,
  PlaygroundExperiment,
  PlaygroundLabMeta,
  PlaygroundRun,
} from '../../api/playground'
import {
  asNumber,
  asRecord,
  asText,
  formatDelta,
  formatMetricValue,
  isEvidenceKind,
} from '../../lib/playground'
import {
  formatDateTime,
  formatMs,
  formatPercent,
  humanizeKey,
} from '../../lib/studio'
import Icon from '../Icon'
import { ComparisonPanel } from './PlaygroundCompare'
import {
  EvidencePill,
  PgEmpty,
  PgNotice,
  RunStatusPill,
} from './PlaygroundUi'
import {
  InlineError,
  LoadingBlock,
  StudioConfirmDialog,
  StudioPill,
  StudioViewHeader,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

interface DashboardBundle {
  dashboard: PlaygroundDashboard
  labs: PlaygroundLabMeta[]
}

function parseTags(value: string): string[] {
  return Array.from(
    new Set(
      value
        .split(',')
        .map((tag) => tag.trim())
        .filter(Boolean),
    ),
  )
}

function toggleId(
  list: string[],
  id: string,
  setList: (next: string[]) => void,
): void {
  if (list.includes(id)) {
    setList(list.filter((item) => item !== id))
    return
  }
  if (list.length >= 4) return
  setList([...list, id])
}

function BenchmarkCard({ report }: { report: PlaygroundBenchmarkReport }) {
  const retrieval = asRecord(report.retrieval)
  const dataset = asRecord(retrieval.dataset)
  const rows: Array<{
    name: string
    chunks: number | null
    recall: number | null
    mrr: number | null
  }> = []
  for (const [strategy, raw] of Object.entries(asRecord(retrieval.results))) {
    const entry = asRecord(raw)
    const retrievers = asRecord(entry.retrievers)
    const first = asRecord(retrievers.bm25 ?? Object.values(retrievers)[0])
    rows.push({
      name: strategy,
      chunks: asNumber(entry.chunk_count),
      recall: asNumber(first.recall_at_5),
      mrr: asNumber(first.mrr),
    })
  }
  if (!rows.length) {
    for (const [strategy, raw] of Object.entries(asRecord(report.strategies))) {
      const entry = asRecord(raw)
      const bm25 = asRecord(entry.bm25)
      rows.push({
        name: strategy,
        chunks: asNumber(entry.chunk_count),
        recall: asNumber(bm25.recall_at_5),
        mrr: asNumber(bm25.mrr),
      })
    }
  }
  rows.sort((left, right) => (right.recall ?? -1) - (left.recall ?? -1))
  const reportLabs = report.labs ?? []
  const environment = asRecord(report.environment_details)
  const environmentBits: string[] = []
  if (typeof environment.platform === 'string' && environment.platform) {
    environmentBits.push(environment.platform)
  }
  if (
    typeof environment.python_version === 'string' &&
    environment.python_version
  ) {
    environmentBits.push(`Python ${environment.python_version}`)
  }
  const cores = asNumber(environment.cpu_count)
  if (cores !== null) {
    environmentBits.push(`${cores} CPU core${cores === 1 ? '' : 's'}`)
  }
  if (typeof environment.tokenizer === 'string' && environment.tokenizer) {
    environmentBits.push(environment.tokenizer)
  }
  if (environment.live_provider_calls === false) {
    environmentBits.push('no live provider calls')
  }
  return (
    <article className="pg-benchmark">
      <header className="pg-benchmark__head">
        <div>
          <h4>{report.title}</h4>
          <p className="pg-muted pg-mono">{report.path}</p>
        </div>
        <div className="pg-badge-row">
          <StudioPill tone={report.available ? 'ok' : 'warn'}>
            {report.available ? 'Available' : 'Missing'}
          </StudioPill>
          <StudioPill tone="info">{report.kind}</StudioPill>
        </div>
      </header>
      {!report.available ? (
        <PgNotice tone="warn">{report.reason || 'Report artifact is missing.'}</PgNotice>
      ) : (
        <>
          <div className="pg-badge-row">
            {report.source_label ? (
              <StudioPill tone="warn">{report.source_label}</StudioPill>
            ) : null}
            {report.environment ? (
              <StudioPill>{report.environment}</StudioPill>
            ) : null}
            {report.live_evidence === false ? (
              <StudioPill tone="warn">Offline deterministic · not live evidence</StudioPill>
            ) : null}
            {report.not_quality_evidence ? (
              <StudioPill tone="info">Not model quality evidence</StudioPill>
            ) : null}
            {dataset.status ? (
              <StudioPill tone={dataset.labels_reviewed ? 'ok' : 'warn'}>
                {asText(dataset.version, 'dataset')} · {asText(dataset.status)} ·{' '}
                {dataset.labels_reviewed ? 'labels reviewed' : 'provisional labels'}
              </StudioPill>
            ) : null}
          </div>
          {report.note ? <p className="pg-muted">{report.note}</p> : null}
          {environmentBits.length ? (
            <p className="pg-muted">{environmentBits.join(' · ')}</p>
          ) : null}
          {rows.length ? (
            <div className="pg-table-scroll">
              <table className="pg-table pg-table--compact">
                <thead>
                  <tr>
                    <th>Strategy</th>
                    <th>Chunks</th>
                    <th>BM25 Recall@5</th>
                    <th>BM25 MRR</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(0, 5).map((row) => (
                    <tr key={row.name}>
                      <td>{row.name}</td>
                      <td>{formatMetricValue(row.chunks)}</td>
                      <td>{formatMetricValue(row.recall)}</td>
                      <td>{formatMetricValue(row.mrr)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          {reportLabs.length ? (
            <div className="pg-table-scroll">
              <table className="pg-table pg-table--compact">
                <thead>
                  <tr>
                    <th>Lab</th>
                    <th>Primary metric</th>
                    <th>Evidence</th>
                    <th>Evaluation</th>
                    <th>Duration</th>
                  </tr>
                </thead>
                <tbody>
                  {reportLabs.map((lab) => {
                    const metric = asRecord(lab.primary_metric)
                    const evaluation = asRecord(lab.evaluation)
                    const evidence = asText(metric.evidence)
                    const passed = evaluation.passed
                    const score = asNumber(evaluation.score)
                    const metricLabel = asText(
                      metric.label,
                      humanizeKey(asText(metric.key, 'primary metric')),
                    )
                    return (
                      <tr key={lab.lab_id}>
                        <td>{lab.label || humanizeKey(lab.lab_id)}</td>
                        <td>
                          {metricLabel}:{' '}
                          {formatMetricValue(
                            metric.value,
                            asText(metric.unit),
                          )}
                        </td>
                        <td>
                          {isEvidenceKind(evidence) ? (
                            <EvidencePill kind={evidence} />
                          ) : (
                            '—'
                          )}
                        </td>
                        <td>
                          {typeof passed === 'boolean'
                            ? passed
                              ? 'Passed'
                              : 'Failed'
                            : '—'}
                          {score !== null
                            ? ` · score ${formatMetricValue(score)}`
                            : ''}
                        </td>
                        <td>{formatMs(lab.duration_ms)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
          {typeof report.generated_at === 'string' ? (
            <p className="pg-muted">
              Artifact generated {formatDateTime(report.generated_at)}
            </p>
          ) : null}
        </>
      )}
    </article>
  )
}

export default function DashboardView() {
  const resource = useStudioResource<DashboardBundle>(() =>
    Promise.all([getPlaygroundDashboard(), getPlaygroundLabs()]).then(
      ([dashboard, labs]) => ({ dashboard, labs: labs.labs }),
    ),
  )
  const reload = resource.reload
  const dashboard = resource.data?.dashboard ?? null
  const labs = resource.data?.labs ?? []

  const [createLabId, setCreateLabId] = useState('')
  const [createName, setCreateName] = useState('')
  const [createDescription, setCreateDescription] = useState('')
  const [createTags, setCreateTags] = useState('')
  const [creating, setCreating] = useState(false)
  const [actionBusy, setActionBusy] = useState('')
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')

  const [selectedExperiments, setSelectedExperiments] = useState<string[]>([])
  const [selectedRuns, setSelectedRuns] = useState<string[]>([])
  const [comparison, setComparison] = useState<PlaygroundComparison | null>(
    null,
  )
  const [comparing, setComparing] = useState(false)
  const [compareError, setCompareError] = useState('')

  const [openedExperiment, setOpenedExperiment] =
    useState<PlaygroundExperiment | null>(null)
  const [openName, setOpenName] = useState('')
  const [openDescription, setOpenDescription] = useState('')
  const [openTags, setOpenTags] = useState('')
  const [openConfigText, setOpenConfigText] = useState('')
  const [savingOpen, setSavingOpen] = useState(false)
  const [openError, setOpenError] = useState('')

  const [deleteTarget, setDeleteTarget] = useState<PlaygroundExperiment | null>(
    null,
  )
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')

  const activeRuns = dashboard?.totals.active_runs ?? 0
  useEffect(() => {
    if (!activeRuns) return
    const timer = setInterval(() => reload(), 1800)
    return () => clearInterval(timer)
  }, [activeRuns, reload])

  const labLabel = (labId: string): string =>
    labs.find((lab) => lab.id === labId)?.label || humanizeKey(labId)

  const selectedLab =
    labs.find((lab) => lab.id === createLabId) ?? labs[0] ?? null
  const createLabValue = selectedLab?.id ?? ''

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault()
    if (creating) return
    setActionError('')
    setNotice('')
    if (!selectedLab) {
      setActionError('Select a lab before creating an experiment.')
      return
    }
    if (!createName.trim()) {
      setActionError('Experiment name is required.')
      return
    }
    setCreating(true)
    try {
      const response = await createPlaygroundExperiment({
        lab_id: selectedLab.id,
        name: createName.trim(),
        description: createDescription.trim(),
        config: { ...(selectedLab.default_config ?? {}) },
        tags: parseTags(createTags),
      })
      setNotice(
        `Created saved experiment “${response.experiment.name}”. Open it to edit, run, or compare.`,
      )
      setCreateName('')
      setCreateDescription('')
      setCreateTags('')
      reload()
    } catch (caught) {
      setActionError(
        caught instanceof Error
          ? caught.message
          : 'Unable to create the experiment.',
      )
    } finally {
      setCreating(false)
    }
  }

  const handleExecute = async (experiment: PlaygroundExperiment) => {
    if (actionBusy) return
    setActionBusy(`run:${experiment.id}`)
    setActionError('')
    setNotice('')
    try {
      const response = await executePlaygroundExperiment(experiment.id, {
        async: true,
      })
      if (response.async && response.job) {
        setNotice(
          `Queued run ${response.run.id} for “${experiment.name}”. Dashboard refreshes automatically while it is active.`,
        )
      } else {
        setNotice(
          `Executed “${experiment.name}” synchronously (${response.run.status}).${response.fallback_reason ? ` ${response.fallback_reason}` : ''}`,
        )
      }
      reload()
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to run the experiment.',
      )
    } finally {
      setActionBusy('')
    }
  }

  const handleDuplicate = async (experiment: PlaygroundExperiment) => {
    if (actionBusy) return
    setActionBusy(`duplicate:${experiment.id}`)
    setActionError('')
    try {
      const response = await duplicatePlaygroundExperiment(experiment.id)
      setNotice(`Duplicated “${experiment.name}” as “${response.experiment.name}”.`)
      reload()
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to duplicate.',
      )
    } finally {
      setActionBusy('')
    }
  }

  const handleOpen = async (experiment: PlaygroundExperiment) => {
    if (actionBusy) return
    setActionBusy(`open:${experiment.id}`)
    setActionError('')
    setOpenError('')
    try {
      const response = await getPlaygroundExperiment(experiment.id)
      const detail = response.experiment
      setOpenedExperiment(detail)
      setOpenName(detail.name)
      setOpenDescription(detail.description)
      setOpenTags(detail.tags.join(', '))
      setOpenConfigText(JSON.stringify(detail.config, null, 2))
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to open.',
      )
    } finally {
      setActionBusy('')
    }
  }

  const handleSaveOpen = async (event: FormEvent) => {
    event.preventDefault()
    if (!openedExperiment || savingOpen) return
    setOpenError('')
    let parsedConfig: unknown
    try {
      parsedConfig = JSON.parse(openConfigText)
    } catch {
      setOpenError('Configuration must be valid JSON.')
      return
    }
    if (
      parsedConfig === null ||
      typeof parsedConfig !== 'object' ||
      Array.isArray(parsedConfig)
    ) {
      setOpenError('Configuration must be a JSON object.')
      return
    }
    if (!openName.trim()) {
      setOpenError('Experiment name is required.')
      return
    }
    setSavingOpen(true)
    try {
      const response = await updatePlaygroundExperiment(openedExperiment.id, {
        name: openName.trim(),
        description: openDescription.trim(),
        tags: parseTags(openTags),
        config: parsedConfig as Record<string, unknown>,
      })
      setOpenedExperiment(response.experiment)
      setNotice(`Updated “${response.experiment.name}”.`)
      reload()
    } catch (caught) {
      setOpenError(
        caught instanceof Error ? caught.message : 'Unable to save changes.',
      )
    } finally {
      setSavingOpen(false)
    }
  }

  const confirmDelete = async () => {
    if (!deleteTarget || deleting) return
    setDeleting(true)
    setDeleteError('')
    try {
      await deletePlaygroundExperiment(deleteTarget.id)
      if (openedExperiment?.id === deleteTarget.id) setOpenedExperiment(null)
      setSelectedExperiments((previous) =>
        previous.filter((id) => id !== deleteTarget.id),
      )
      setNotice(`Deleted “${deleteTarget.name}”. Run history was preserved.`)
      setDeleteTarget(null)
      reload()
    } catch (caught) {
      setDeleteError(
        caught instanceof Error ? caught.message : 'Unable to delete.',
      )
    } finally {
      setDeleting(false)
    }
  }

  const handleCancelRun = async (run: PlaygroundRun) => {
    if (actionBusy) return
    setActionBusy(`cancel:${run.id}`)
    setActionError('')
    try {
      const response = await cancelPlaygroundRun(run.id)
      setNotice(`Run ${response.run.id} is ${response.run.status}.`)
      reload()
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to cancel the run.',
      )
    } finally {
      setActionBusy('')
    }
  }

  const handleCompare = async (mode: 'runs' | 'experiments') => {
    const ids = mode === 'runs' ? selectedRuns : selectedExperiments
    if (ids.length < 2 || ids.length > 4) {
      setCompareError('Select between 2 and 4 items to compare.')
      return
    }
    setComparing(true)
    setCompareError('')
    try {
      const response = await comparePlayground(
        mode === 'runs' ? { run_ids: ids } : { experiment_ids: ids },
      )
      setComparison(response.comparison)
    } catch (caught) {
      setComparison(null)
      setCompareError(
        caught instanceof Error ? caught.message : 'Unable to compare items.',
      )
    } finally {
      setComparing(false)
    }
  }

  const header = (
    <StudioViewHeader
      eyebrow="AI Engineering Playground"
      title="AI Engineering Dashboard"
      description="Track experiments, saved configurations, execution history, learning progress, and benchmark reports across six interactive labs."
      onRefresh={reload}
      busy={resource.busy}
    />
  )

  if (resource.error && !dashboard) {
    return (
      <div className="studio__view pg-dashboard">
        {header}
        <InlineError message={resource.error} onRetry={reload} />
      </div>
    )
  }
  if (!dashboard) {
    return (
      <div className="studio__view pg-dashboard">
        {header}
        <LoadingBlock label="Loading playground dashboard…" />
      </div>
    )
  }

  const totals = dashboard.totals
  const performanceRows = dashboard.performance.latest_by_lab
  const maxPerformanceValue = Math.max(
    1,
    ...performanceRows.map((row) => {
      const value = row.primary_metric?.value
      return typeof value === 'number' && Number.isFinite(value) ? Math.abs(value) : 0
    }),
  )
  const learning = dashboard.learning_progress
  const progressRows = Object.values(learning.labs ?? {})

  return (
    <div className="studio__view pg-dashboard">
      {header}
      {resource.error ? <InlineError message={resource.error} /> : null}
      {actionError ? (
        <div className="pg-notice pg-notice--danger" role="alert">
          <span>{actionError}</span>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            onClick={() => setActionError('')}
          >
            Dismiss
          </button>
        </div>
      ) : null}
      {notice ? <PgNotice tone="ok">{notice}</PgNotice> : null}

      <div className="pg-stat-grid">
        <div className="pg-stat">
          <span>Total experiments</span>
          <strong>{totals.experiments}</strong>
          <small>{dashboard.recent_experiments.length} recent</small>
        </div>
        <div className="pg-stat">
          <span>Saved configurations</span>
          <strong>{totals.saved_configurations}</strong>
          <small>Reopen, duplicate, run, compare</small>
        </div>
        <div className="pg-stat">
          <span>Total runs</span>
          <strong>{totals.runs}</strong>
          <small>{totals.recent_runs_7d} in the last 7 days</small>
        </div>
        <div className="pg-stat">
          <span>Succeeded runs</span>
          <strong>{totals.succeeded_runs}</strong>
          <small>
            success rate {formatPercent(totals.success_rate, 0)} ·{' '}
            {totals.failed_runs} failed · {totals.cancelled_runs} cancelled
          </small>
        </div>
        <div className="pg-stat">
          <span>Active runs</span>
          <strong>{totals.active_runs}</strong>
          <small>
            {dashboard.execution.mode}
            {dashboard.execution.worker.running ? ' · worker running' : ' · worker idle'}
          </small>
        </div>
        <div className="pg-stat">
          <span>Learning progress</span>
          <strong>{formatPercent(learning.overall_ratio, 1)}</strong>
          <small>
            {learning.overall_completed} / {learning.overall_total} lab steps
          </small>
        </div>
      </div>

      <div className="pg-two-col">
        <section className="pg-panel">
          <div className="pg-panel__head">
            <h3>Create experiment</h3>
            <StudioPill tone="info">caller-scoped</StudioPill>
          </div>
          <form className="studio__form" onSubmit={(event) => void handleCreate(event)}>
            <div className="pg-config-grid">
              <label className="studio__field" htmlFor="pg-create-lab">
                <span>Lab</span>
                <select
                  id="pg-create-lab"
                  value={createLabValue}
                  onChange={(event) => setCreateLabId(event.target.value)}
                >
                  {labs.map((lab) => (
                    <option key={lab.id} value={lab.id}>
                      {lab.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="studio__field" htmlFor="pg-create-name">
                <span>Name</span>
                <input
                  id="pg-create-name"
                  type="text"
                  value={createName}
                  maxLength={120}
                  placeholder="Baseline hybrid retrieval"
                  onChange={(event) => setCreateName(event.target.value)}
                  required
                />
              </label>
              <label className="studio__field" htmlFor="pg-create-description">
                <span>Description</span>
                <input
                  id="pg-create-description"
                  type="text"
                  value={createDescription}
                  maxLength={500}
                  placeholder="What question should this experiment answer?"
                  onChange={(event) => setCreateDescription(event.target.value)}
                />
              </label>
              <label className="studio__field" htmlFor="pg-create-tags">
                <span>Tags (comma separated)</span>
                <input
                  id="pg-create-tags"
                  type="text"
                  value={createTags}
                  placeholder="baseline, retrieval"
                  onChange={(event) => setCreateTags(event.target.value)}
                />
              </label>
            </div>
            {selectedLab ? (
              <p className="pg-muted">
                {selectedLab.tagline} — starts from the lab&apos;s default
                configuration; open the experiment to edit it.
              </p>
            ) : null}
            <div className="pg-actions">
              <button
                type="submit"
                className="studio__button studio__button--back"
                disabled={creating || !selectedLab}
              >
                <Icon name="plus" size={13} />
                {creating ? 'Creating…' : 'Create experiment'}
              </button>
            </div>
          </form>
        </section>

        <section className="pg-panel">
          <div className="pg-panel__head">
            <h3>Execution runtime</h3>
            <StudioPill tone={dashboard.execution.async_jobs_available ? 'ok' : 'warn'}>
              {dashboard.execution.async_jobs_available
                ? 'Async job queue available'
                : 'Synchronous fallback'}
            </StudioPill>
          </div>
          <p className="pg-muted">{dashboard.execution.note}</p>
          <div className="pg-kv-grid">
            <div className="pg-kv-cell">
              <span>Execution mode</span>
              <strong>{dashboard.execution.mode}</strong>
            </div>
            <div className="pg-kv-cell">
              <span>Worker</span>
              <strong>
                {dashboard.execution.worker.running ? 'Running' : 'Idle'}
              </strong>
            </div>
            <div className="pg-kv-cell">
              <span>Data scope</span>
              <strong>{dashboard.scope}</strong>
            </div>
            <div className="pg-kv-cell">
              <span>Labs available</span>
              <strong>{dashboard.capabilities.labs}</strong>
            </div>
          </div>
          <div className="pg-badge-row">
            {dashboard.capabilities.evidence_kinds.map((kind) => (
              <StudioPill key={kind}>{kind}</StudioPill>
            ))}
            <StudioPill tone={dashboard.capabilities.comparison ? 'ok' : 'muted'}>
              comparison
            </StudioPill>
            <StudioPill tone={dashboard.capabilities.experiments_crud ? 'ok' : 'muted'}>
              experiments CRUD
            </StudioPill>
            <StudioPill tone={dashboard.capabilities.benchmark_reports ? 'ok' : 'muted'}>
              benchmark reports
            </StudioPill>
          </div>
          <p className="pg-muted">
            Total status counts: queued {dashboard.status_counts.queued ?? 0} ·
            running {dashboard.status_counts.running ?? 0} · succeeded{' '}
            {dashboard.status_counts.succeeded ?? 0} · failed{' '}
            {dashboard.status_counts.failed ?? 0} · cancelled{' '}
            {dashboard.status_counts.cancelled ?? 0}
          </p>
        </section>
      </div>

      <div className="pg-two-col">
        <section className="pg-panel">
          <div className="pg-panel__head">
            <h3>Recent experiments</h3>
            <span className="pg-muted">
              {dashboard.recent_experiments.length} recent
            </span>
          </div>
          {dashboard.recent_experiments.length ? (
            <div className="pg-recent-list">
              {dashboard.recent_experiments.map((experiment) => (
                <button
                  key={experiment.id}
                  type="button"
                  className="pg-recent-card"
                  onClick={() => void handleOpen(experiment)}
                >
                  <strong>{experiment.name}</strong>
                  <small>
                    {labLabel(experiment.lab_id)} · updated{' '}
                    {formatDateTime(experiment.updated_at)}
                  </small>
                  <span>
                    {experiment.tags.map((tag) => (
                      <StudioPill key={tag}>{tag}</StudioPill>
                    ))}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <PgEmpty title="No experiments yet.">
              Create your first saved configuration above or from a lab&apos;s
              Save step.
            </PgEmpty>
          )}
        </section>

        <section className="pg-panel">
          <div className="pg-panel__head">
            <h3>Frequent labs</h3>
            <span className="pg-muted">By executed runs</span>
          </div>
          {dashboard.frequent_labs.length ? (
            <div className="pg-frequent-list">
              {dashboard.frequent_labs.map((item) => (
                <div className="pg-frequent" key={item.lab_id}>
                  <div>
                    <strong>{item.label}</strong>
                    <small className="pg-muted">
                      {item.run_count} run(s) · {formatPercent(item.share, 0)}{' '}
                      share
                    </small>
                  </div>
                  <div className="pg-bar-track" aria-hidden="true">
                    <div
                      className="pg-bar-fill"
                      style={{
                        width: `${Math.max(0, Math.min(100, item.share * 100))}%`,
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <PgEmpty title="No lab usage yet.">Run an experiment to see activity.</PgEmpty>
          )}
          <div className="pg-lab-progress-list">
            {dashboard.labs.map((lab) => (
              <div className="pg-lab-progress" key={lab.id}>
                <div className="pg-lab-progress__head">
                  <strong>{lab.label}</strong>
                  <small className="pg-muted">
                    {lab.run_count} run(s) · {lab.completed_steps}/
                    {lab.total_steps} steps
                  </small>
                </div>
                <div className="pg-bar-track" aria-hidden="true">
                  <div
                    className="pg-bar-fill"
                    style={{
                      width: `${Math.max(0, Math.min(100, lab.progress_ratio * 100))}%`,
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>

      <section className="pg-panel">
        <div className="pg-panel__head">
          <h3>Saved configurations</h3>
          <div className="pg-actions">
            <span className="pg-muted">
              {selectedExperiments.length} selected for comparison
            </span>
            <button
              type="button"
              className="studio__button studio__button--small"
              disabled={
                comparing ||
                selectedExperiments.length < 2 ||
                selectedExperiments.length > 4
              }
              onClick={() => void handleCompare('experiments')}
            >
              Compare saved experiments ({selectedExperiments.length})
            </button>
          </div>
        </div>
        {dashboard.saved_configurations.length ? (
          <div className="pg-table-scroll">
            <table className="pg-table">
              <thead>
                <tr>
                  <th>Compare</th>
                  <th>Name</th>
                  <th>Lab</th>
                  <th>Tags</th>
                  <th>Updated</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {dashboard.saved_configurations.map((experiment) => (
                  <tr key={experiment.id}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Select ${experiment.name} for comparison`}
                        checked={selectedExperiments.includes(experiment.id)}
                        disabled={
                          !selectedExperiments.includes(experiment.id) &&
                          selectedExperiments.length >= 4
                        }
                        onChange={() =>
                          toggleId(
                            selectedExperiments,
                            experiment.id,
                            setSelectedExperiments,
                          )
                        }
                      />
                    </td>
                    <td>
                      <strong>{experiment.name}</strong>
                      <small className="pg-cell-sub">
                        {experiment.description || experiment.id}
                      </small>
                    </td>
                    <td>{labLabel(experiment.lab_id)}</td>
                    <td>
                      <div className="pg-badge-row">
                        {experiment.tags.length ? (
                          experiment.tags.map((tag) => (
                            <StudioPill key={tag}>{tag}</StudioPill>
                          ))
                        ) : (
                          <span className="pg-muted">—</span>
                        )}
                      </div>
                    </td>
                    <td>{formatDateTime(experiment.updated_at)}</td>
                    <td>
                      <div className="pg-row-actions">
                        <button
                          type="button"
                          className="studio__button studio__button--ghost studio__button--small"
                          onClick={() => void handleOpen(experiment)}
                          disabled={Boolean(actionBusy)}
                        >
                          Open
                        </button>
                        <button
                          type="button"
                          className="studio__button studio__button--small"
                          onClick={() => void handleExecute(experiment)}
                          disabled={Boolean(actionBusy)}
                        >
                          <Icon name="play" size={12} />
                          Run
                        </button>
                        <button
                          type="button"
                          className="studio__button studio__button--ghost studio__button--small"
                          onClick={() => void handleDuplicate(experiment)}
                          disabled={Boolean(actionBusy)}
                        >
                          <Icon name="copy" size={12} />
                          Duplicate
                        </button>
                        <button
                          type="button"
                          className="studio__button studio__button--ghost studio__button--small"
                          onClick={() => {
                            setDeleteError('')
                            setDeleteTarget(experiment)
                          }}
                          disabled={Boolean(actionBusy)}
                        >
                          <Icon name="trash" size={12} />
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <PgEmpty title="No saved configurations.">
            Create an experiment above or save one from a lab&apos;s Save step.
          </PgEmpty>
        )}

        {openedExperiment ? (
          <form
            className="pg-open-editor"
            onSubmit={(event) => void handleSaveOpen(event)}
          >
            <div className="pg-panel__head">
              <div>
                <h4>Reopen: {openedExperiment.name}</h4>
                <p className="pg-muted pg-mono">{openedExperiment.id}</p>
              </div>
              <div className="pg-row-actions">
                <button
                  type="button"
                  className="studio__button studio__button--small"
                  onClick={() => void handleExecute(openedExperiment)}
                  disabled={Boolean(actionBusy)}
                >
                  <Icon name="play" size={12} />
                  Run
                </button>
                <button
                  type="button"
                  className="studio__button studio__button--ghost studio__button--small"
                  onClick={() => void handleDuplicate(openedExperiment)}
                  disabled={Boolean(actionBusy)}
                >
                  <Icon name="copy" size={12} />
                  Duplicate
                </button>
                <button
                  type="button"
                  className="studio__button studio__button--ghost studio__button--small"
                  onClick={() => {
                    setOpenedExperiment(null)
                    setOpenError('')
                  }}
                >
                  Close
                </button>
              </div>
            </div>
            {openError ? (
              <div className="pg-notice pg-notice--danger" role="alert">
                {openError}
              </div>
            ) : null}
            <div className="pg-config-grid">
              <label className="studio__field" htmlFor="pg-open-name">
                <span>Name</span>
                <input
                  id="pg-open-name"
                  type="text"
                  value={openName}
                  onChange={(event) => setOpenName(event.target.value)}
                  maxLength={120}
                />
              </label>
              <label className="studio__field" htmlFor="pg-open-description">
                <span>Description</span>
                <input
                  id="pg-open-description"
                  type="text"
                  value={openDescription}
                  onChange={(event) => setOpenDescription(event.target.value)}
                  maxLength={500}
                />
              </label>
              <label className="studio__field" htmlFor="pg-open-tags">
                <span>Tags (comma separated)</span>
                <input
                  id="pg-open-tags"
                  type="text"
                  value={openTags}
                  onChange={(event) => setOpenTags(event.target.value)}
                />
              </label>
            </div>
            <label className="studio__field" htmlFor="pg-open-config">
              <span>Configuration JSON</span>
              <textarea
                id="pg-open-config"
                className="pg-json-editor"
                rows={8}
                value={openConfigText}
                spellCheck={false}
                onChange={(event) => setOpenConfigText(event.target.value)}
              />
            </label>
            <div className="pg-actions">
              <button
                type="submit"
                className="studio__button studio__button--back"
                disabled={savingOpen}
              >
                <Icon name="save" size={13} />
                {savingOpen ? 'Saving…' : 'Save changes'}
              </button>
            </div>
          </form>
        ) : null}
      </section>

      {compareError || comparison ? (
        <section className="pg-panel">
          <div className="pg-panel__head">
            <h3>Performance comparison</h3>
            {comparison ? (
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                onClick={() => {
                  setComparison(null)
                  setCompareError('')
                }}
              >
                Clear comparison
              </button>
            ) : null}
          </div>
          {compareError ? (
            <div className="pg-notice pg-notice--danger" role="alert">
              {compareError}
            </div>
          ) : null}
          {comparison ? <ComparisonPanel comparison={comparison} /> : null}
        </section>
      ) : null}

      <section className="pg-panel">
        <div className="pg-panel__head">
          <h3>Execution history</h3>
          <div className="pg-actions">
            <span className="pg-muted">
              {selectedRuns.length} selected for comparison
            </span>
            <button
              type="button"
              className="studio__button studio__button--small"
              disabled={
                comparing ||
                selectedRuns.length < 2 ||
                selectedRuns.length > 4
              }
              onClick={() => void handleCompare('runs')}
            >
              Compare selected runs ({selectedRuns.length})
            </button>
          </div>
        </div>
        {dashboard.execution_history.length ? (
          <div className="pg-table-scroll">
            <table className="pg-table">
              <thead>
                <tr>
                  <th>Compare</th>
                  <th>Run</th>
                  <th>Lab</th>
                  <th>Status</th>
                  <th>Primary metric</th>
                  <th>Eval</th>
                  <th>Duration</th>
                  <th>Created</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {dashboard.execution_history.map((run) => {
                  const canCompare = run.status === 'succeeded'
                  return (
                    <tr key={run.id}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Select run ${run.id} for comparison`}
                          checked={selectedRuns.includes(run.id)}
                          disabled={
                            !canCompare ||
                            (!selectedRuns.includes(run.id) &&
                              selectedRuns.length >= 4)
                          }
                          title={
                            canCompare
                              ? 'Select for comparison'
                              : 'Only succeeded runs can be compared'
                          }
                          onChange={() =>
                            toggleId(selectedRuns, run.id, setSelectedRuns)
                          }
                        />
                      </td>
                      <td>
                        <strong>{run.name || run.id}</strong>
                        <small className="pg-cell-sub">
                          {run.id} · {run.trigger || 'manual'}
                        </small>
                      </td>
                      <td>{labLabel(run.lab_id)}</td>
                      <td>
                        <RunStatusPill status={run.status} />
                      </td>
                      <td>
                        {run.primary_metric && run.primary_metric.value !== undefined
                          ? `${run.primary_metric.label || humanizeKey(run.primary_metric.key || '')}: ${formatMetricValue(run.primary_metric.value, run.primary_metric.unit || '')}`
                          : '—'}
                      </td>
                      <td>
                        {run.evaluation_passed === null ||
                        run.evaluation_passed === undefined ? (
                          '—'
                        ) : (
                          <StudioPill
                            tone={run.evaluation_passed ? 'ok' : 'danger'}
                          >
                            {run.evaluation_passed ? 'Passed' : 'Failed'}
                            {typeof run.evaluation_score === 'number'
                              ? ` · ${run.evaluation_score.toFixed(2)}`
                              : ''}
                          </StudioPill>
                        )}
                      </td>
                      <td>{formatMs(run.duration_ms)}</td>
                      <td>{formatDateTime(run.created_at)}</td>
                      <td>
                        {run.status === 'queued' || run.status === 'running' ? (
                          <button
                            type="button"
                            className="studio__button studio__button--ghost studio__button--small"
                            onClick={() => void handleCancelRun(run)}
                            disabled={Boolean(actionBusy)}
                          >
                            Cancel
                          </button>
                        ) : (
                          <span className="pg-muted">—</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <PgEmpty title="No execution history yet.">
            Run an experiment to populate runs, metrics, and comparison.
          </PgEmpty>
        )}
      </section>

      <div className="pg-two-col">
        <section className="pg-panel">
          <div className="pg-panel__head">
            <h3>Performance by lab</h3>
            <span className="pg-muted">Latest run vs previous run</span>
          </div>
          {performanceRows.length ? (
            <div className="pg-perf-list">
              {performanceRows.map((row) => {
                const value = row.primary_metric?.value
                const numeric =
                  typeof value === 'number' && Number.isFinite(value)
                    ? Math.abs(value)
                    : 0
                return (
                  <article className="pg-perf" key={row.lab_id}>
                    <div className="pg-perf__head">
                      <div>
                        <strong>{row.lab_label}</strong>
                        <small className="pg-muted">
                          {row.name || row.run_id} · {formatDateTime(row.created_at)}
                        </small>
                      </div>
                      <div className="pg-badge-row">
                        <StudioPill
                          tone={
                            row.evaluation_passed === null ||
                            row.evaluation_passed === undefined
                              ? 'muted'
                              : row.evaluation_passed
                                ? 'ok'
                                : 'danger'
                          }
                        >
                          {row.primary_metric?.label ||
                            humanizeKey(row.primary_metric?.key || 'metric')}
                          :{' '}
                          {formatMetricValue(
                            row.primary_metric?.value,
                            row.primary_metric?.unit || '',
                          )}
                        </StudioPill>
                        {typeof row.delta === 'number' ? (
                          <StudioPill tone={row.delta < 0 ? 'warn' : 'info'}>
                            Δ {formatDelta(row.delta)}
                          </StudioPill>
                        ) : null}
                      </div>
                    </div>
                    <div className="pg-bar-track" aria-hidden="true">
                      <div
                        className="pg-bar-fill"
                        style={{
                          width: `${Math.max(0, Math.min(100, (numeric / maxPerformanceValue) * 100))}%`,
                        }}
                      />
                    </div>
                    <small className="pg-muted">
                      Previous: {formatMetricValue(row.previous_value)} · Duration{' '}
                      {formatMs(row.duration_ms)}
                    </small>
                  </article>
                )
              })}
            </div>
          ) : (
            <PgEmpty title="No succeeded runs yet.">
              Run an experiment in any lab to build performance comparisons.
            </PgEmpty>
          )}
          {dashboard.performance.recent_succeeded.length ? (
            <div className="pg-succeeded-list">
              {dashboard.performance.recent_succeeded
                .slice(0, 6)
                .map((item) => (
                  <div className="pg-succeeded" key={item.id}>
                    <strong>{item.name || item.id}</strong>
                    <small>
                      {labLabel(item.lab_id)} ·{' '}
                      {item.primary_metric?.label || 'metric'}:{' '}
                      {formatMetricValue(
                        item.primary_metric?.value,
                        item.primary_metric?.unit || '',
                      )}{' '}
                      · {formatMs(item.duration_ms)}
                    </small>
                  </div>
                ))}
            </div>
          ) : null}
        </section>

        <section className="pg-panel">
          <div className="pg-panel__head">
            <h3>Recent failures and cancellations</h3>
            <span className="pg-muted">
              {dashboard.recent_failures.length} item(s)
            </span>
          </div>
          {dashboard.recent_failures.length ? (
            <div className="pg-failure-list">
              {dashboard.recent_failures.map((run) => (
                <article className="pg-failure" key={run.id}>
                  <RunStatusPill status={run.status} />
                  <div>
                    <strong>{run.name || run.id}</strong>
                    <small className="pg-muted">
                      {labLabel(run.lab_id)} · {formatDateTime(run.created_at)}
                    </small>
                    <p>{run.error || run.summary || 'No failure detail recorded.'}</p>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <PgEmpty title="No recent failures.">
              Failed and cancelled runs appear here with sanitized error text.
            </PgEmpty>
          )}
        </section>
      </div>

      <section className="pg-panel">
        <div className="pg-panel__head">
          <h3>Learning progress</h3>
          <div className="pg-badge-row">
            <StudioPill tone="info">
              {learning.overall_completed}/{learning.overall_total} steps
            </StudioPill>
            <StudioPill tone={learning.overall_ratio >= 1 ? 'ok' : 'muted'}>
              {formatPercent(learning.overall_ratio, 1)} complete
            </StudioPill>
          </div>
        </div>
        <div className="pg-bar-track" aria-hidden="true">
          <div
            className="pg-bar-fill"
            style={{
              width: `${Math.max(0, Math.min(100, learning.overall_ratio * 100))}%`,
            }}
          />
        </div>
        <div className="pg-progress-grid">
          {progressRows.map((lab) => (
            <div className="pg-progress-card" key={lab.lab_id}>
              <div className="pg-lab-progress__head">
                <strong>{lab.label}</strong>
                <small className="pg-muted">
                  {lab.completed_count}/{lab.total_steps} ·{' '}
                  {formatPercent(lab.ratio, 0)}
                </small>
              </div>
              <div className="pg-chip-row">
                {learning.steps.map((step) => (
                  <span
                    key={step}
                    className={
                      lab.completed_steps.includes(step)
                        ? 'pg-mini-chip pg-mini-chip--done'
                        : 'pg-mini-chip'
                    }
                  >
                    {humanizeKey(step)}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="pg-panel">
        <div className="pg-panel__head">
          <h3>Benchmark reports</h3>
          <span className="pg-muted">
            Existing offline deterministic artifacts · no fabricated metrics
          </span>
        </div>
        <div className="pg-benchmark-grid">
          {dashboard.benchmarks.map((report) => (
            <BenchmarkCard key={report.id} report={report} />
          ))}
        </div>
      </section>

      <StudioConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete saved experiment?"
        description={
          deleteTarget
            ? `“${deleteTarget.name}” will be removed. Existing run history stays readable and comparable.`
            : ''
        }
        confirmLabel="Delete experiment"
        busyLabel="Deleting…"
        busy={deleting}
        error={deleteError}
        onCancel={() => {
          if (!deleting) setDeleteTarget(null)
        }}
        onConfirm={() => void confirmDelete()}
      />
    </div>
  )
}
