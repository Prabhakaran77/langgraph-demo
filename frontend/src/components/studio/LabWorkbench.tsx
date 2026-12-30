import { useCallback, useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'

import {
  cancelPlaygroundRun,
  comparePlayground,
  createPlaygroundExperiment,
  deletePlaygroundExperiment,
  duplicatePlaygroundExperiment,
  executePlaygroundExperiment,
  executePlaygroundLab,
  getPlaygroundLab,
  getPlaygroundRun,
  listPlaygroundDatasets,
  listPlaygroundDocuments,
  recordPlaygroundProgress,
  updatePlaygroundExperiment,
} from '../../api/playground'
import type {
  PlaygroundComparison,
  PlaygroundConfigField,
  PlaygroundDataset,
  PlaygroundDocument,
  PlaygroundExecuteResponse,
  PlaygroundExperiment,
  PlaygroundLabDetail,
  PlaygroundLabMeta,
  PlaygroundProgressLab,
  PlaygroundRun,
  PlaygroundStepId,
} from '../../api/playground'
import { asRecord, formatMetricValue, PLAYGROUND_STEPS } from '../../lib/playground'
import { humanizeKey } from '../../lib/studio'
import Icon from '../Icon'
import DocumentManager from './DocumentManager'
import LabVisualization, { VisualizationMeta } from './LabVisualization'
import RagEngineeringRerankDemo from './RagEngineeringRerankDemo'
import { ComparisonPanel } from './PlaygroundCompare'
import {
  EvidencePill,
  JsonBlock,
  PgEmpty,
  PgNotice,
  PrimaryMetricCard,
  RunStatusPill,
} from './PlaygroundUi'
import {
  InlineError,
  KeyValueList,
  LoadingBlock,
  StudioConfirmDialog,
  StudioPill,
  StudioViewHeader,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

const TERMINAL_STATUSES = new Set(['succeeded', 'failed', 'cancelled'])

function isActiveRun(run: PlaygroundRun | null): boolean {
  return Boolean(run && (run.status === 'queued' || run.status === 'running'))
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

function ConfigFieldInput({
  field,
  value,
  onChange,
  documents = [],
  datasets = [],
}: {
  field: PlaygroundConfigField
  value: unknown
  onChange: (value: unknown) => void
  documents?: PlaygroundDocument[]
  datasets?: PlaygroundDataset[]
}) {
  const fieldId = `pg-field-${field.key}`
  if (field.type === 'documents') {
    const selected = Array.isArray(value) ? value.map((item) => String(item)) : []
    return (
      <div className="studio__field pg-field" id={fieldId}>
        <span>{field.label}</span>
        {documents.length ? (
          <div className="pg-select-list">
            {documents.map((document) => {
              const checked = selected.includes(document.id)
              return (
                <label
                  key={document.id}
                  className={
                    checked
                      ? 'pg-select-item pg-select-item--selected'
                      : 'pg-select-item'
                  }
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => {
                      const next = checked
                        ? selected.filter((id) => id !== document.id)
                        : [...selected, document.id]
                      onChange(next)
                    }}
                  />
                  <span>
                    <strong>{document.title || document.filename}</strong>
                    <small>
                      {document.source_type} · {document.chunk_count} chunk(s) ·{' '}
                      {document.status}
                    </small>
                  </span>
                </label>
              )
            })}
          </div>
        ) : (
          <small className="pg-field__help">
            No uploaded documents yet. Upload one in the Documents panel below,
            or leave empty to use the labelled synthetic sample.
          </small>
        )}
        {field.help ? <small className="pg-field__help">{field.help}</small> : null}
      </div>
    )
  }
  if (field.type === 'dataset') {
    return (
      <label className="studio__field pg-field" htmlFor={fieldId}>
        <span>{field.label}</span>
        <select
          id={fieldId}
          value={String(value ?? '')}
          onChange={(event) => onChange(event.target.value)}
        >
          <option value="">None (paste cases or use sample)</option>
          {datasets.map((dataset) => (
            <option key={dataset.id} value={dataset.id}>
              {dataset.name} ({dataset.item_count ?? dataset.items?.length ?? 0} case(s))
            </option>
          ))}
        </select>
        {field.help ? <small className="pg-field__help">{field.help}</small> : null}
      </label>
    )
  }
  if (field.type === 'toggle') {
    return (
      <label className="pg-toggle" htmlFor={fieldId}>
        <input
          id={fieldId}
          type="checkbox"
          checked={Boolean(value)}
          onChange={(event) => onChange(event.target.checked)}
        />
        <span>
          <strong>{field.label}</strong>
          {field.help ? <small>{field.help}</small> : null}
        </span>
      </label>
    )
  }
  return (
    <label className="studio__field pg-field" htmlFor={fieldId}>
      <span>{field.label}</span>
      {field.type === 'select' ? (
        <select
          id={fieldId}
          value={String(value ?? '')}
          onChange={(event) => onChange(event.target.value)}
        >
          {(field.options ?? []).map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      ) : field.type === 'textarea' ? (
        <textarea
          id={fieldId}
          rows={3}
          value={String(value ?? '')}
          placeholder={field.placeholder}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : field.type === 'number' ? (
        <input
          id={fieldId}
          type="number"
          value={typeof value === 'number' ? value : String(value ?? '')}
          min={field.min}
          max={field.max}
          step={field.step}
          onChange={(event) => {
            const parsed = Number(event.target.value)
            onChange(Number.isFinite(parsed) ? parsed : event.target.value)
          }}
        />
      ) : (
        <input
          id={fieldId}
          type="text"
          value={String(value ?? '')}
          placeholder={field.placeholder}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
      {field.help ? <small className="pg-field__help">{field.help}</small> : null}
      {field.type === 'number' &&
      (field.min !== undefined || field.max !== undefined) ? (
        <small className="pg-field__help">
          Range: {field.min ?? '—'} to {field.max ?? '—'}
          {field.step ? ` · step ${field.step}` : ''}
        </small>
      ) : null}
    </label>
  )
}

function LearnPanel({ lab }: { lab: PlaygroundLabMeta }) {
  return (
    <div className="pg-learn">
      <div className="pg-two-col">
        <section className="pg-panel">
          <h3>Learning objectives</h3>
          <ul className="pg-list">
            {lab.learn.objectives.map((objective, index) => (
              <li key={index}>{objective}</li>
            ))}
          </ul>
        </section>
        <section className="pg-panel">
          <h3>Evidence guide</h3>
          <ul className="pg-list">
            {lab.learn.evidence_guide.map((line, index) => (
              <li key={index}>{line}</li>
            ))}
          </ul>
          <div className="pg-legend">
            <span>
              <EvidencePill kind="actual" /> measured locally
            </span>
            <span>
              <EvidencePill kind="estimated" /> calculated from assumptions
            </span>
            <span>
              <EvidencePill kind="simulated" /> deterministic simulation
            </span>
          </div>
        </section>
      </div>
      <section className="pg-panel">
        <h3>Core concepts</h3>
        <div className="pg-concept-grid">
          {lab.learn.concepts.map((concept, index) => (
            <article className="pg-concept" key={index}>
              <h4>{concept.title}</h4>
              <p>{concept.body}</p>
            </article>
          ))}
        </div>
      </section>
      <div className="pg-two-col">
        <section className="pg-panel">
          <h3>Capabilities</h3>
          <div className="pg-badge-row">
            {(lab.capabilities ?? []).map((capability) => (
              <StudioPill key={capability}>{capability}</StudioPill>
            ))}
          </div>
        </section>
        <section className="pg-panel">
          <h3>Evidence boundaries</h3>
          <ul className="pg-list pg-list--muted">
            {(lab.notes ?? []).map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  )
}

export default function LabWorkbench({ labId }: { labId: string }) {
  const resource = useStudioResource<PlaygroundLabDetail>(() =>
    getPlaygroundLab(labId),
  )
  const reload = resource.reload
  const data = resource.data
  const lab = data?.lab
  const fallbackTitle = humanizeKey(labId)

  const [step, setStep] = useState<PlaygroundStepId>('learn')
  const [configOverrides, setConfigOverrides] = useState<Record<string, unknown>>(
    {},
  )
  const [runState, setRunState] = useState<{
    source: PlaygroundLabDetail | null
    runs: PlaygroundRun[]
  } | null>(null)
  const [progressState, setProgressState] = useState<{
    source: PlaygroundLabDetail | null
    value: Partial<PlaygroundProgressLab>
  } | null>(null)
  const [selectedRun, setSelectedRun] = useState<PlaygroundRun | null>(null)
  const [pollingRunId, setPollingRunId] = useState('')
  const [executing, setExecuting] = useState(false)
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [fallbackReason, setFallbackReason] = useState('')
  const [documents, setDocuments] = useState<PlaygroundDocument[]>([])
  const [datasets, setDatasets] = useState<PlaygroundDataset[]>([])

  const [compareMode, setCompareMode] = useState<'runs' | 'experiments'>(
    'runs',
  )
  const [compareSelection, setCompareSelection] = useState<string[]>([])
  const [comparison, setComparison] = useState<PlaygroundComparison | null>(
    null,
  )
  const [compareError, setCompareError] = useState('')
  const [comparing, setComparing] = useState(false)

  const [expName, setExpName] = useState<string | null>(null)
  const [expDescription, setExpDescription] = useState('')
  const [expTags, setExpTags] = useState('')
  const [editingExperimentId, setEditingExperimentId] = useState('')
  const [saving, setSaving] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<PlaygroundExperiment | null>(
    null,
  )
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')

  const loadInputs = useCallback(() => {
    Promise.all([
      listPlaygroundDocuments(labId),
      listPlaygroundDatasets(labId),
    ])
      .then(([documentResponse, datasetResponse]) => {
        setDocuments(documentResponse.documents)
        setDatasets(datasetResponse.datasets)
      })
      .catch(() => {
        // Document management is optional; individual labs still work with
        // their clearly labelled synthetic samples or pasted inputs.
      })
  }, [labId])

  useEffect(() => {
    loadInputs()
  }, [loadInputs, labId])

  const supportsDocuments = useMemo(
    () =>
      (lab?.config_fields ?? []).some(
        (item) => item.type === 'documents' || item.type === 'dataset',
      ),
    [lab],
  )

  const defaultConfig = useMemo(
    () => ({ ...(lab?.default_config ?? {}) }),
    [lab],
  )
  const config = useMemo(
    () => ({ ...defaultConfig, ...configOverrides }),
    [defaultConfig, configOverrides],
  )
  // Local mutations override the latest server snapshot; a reload replaces the
  // snapshot and therefore naturally refreshes runs, experiments, and progress.
  const runs =
    runState && runState.source === data
      ? runState.runs
      : (data?.recent_runs ?? [])
  const experiments = data?.experiments ?? []
  const progress =
    progressState && progressState.source === data
      ? progressState.value
      : (data?.progress ?? {})
  const effectiveExpName =
    expName ?? (lab ? `${lab.label} experiment` : '')

  const updateRuns = useCallback(
    (updater: (previous: PlaygroundRun[]) => PlaygroundRun[]) => {
      setRunState((previous) => {
        const base =
          previous && previous.source === data
            ? previous.runs
            : (data?.recent_runs ?? [])
        return { source: data, runs: updater(base) }
      })
    },
    [data],
  )

  const replaceProgress = useCallback(
    (value: Partial<PlaygroundProgressLab>) => {
      setProgressState({ source: data, value })
    },
    [data],
  )

  const markSteps = useCallback(
    async (steps: PlaygroundStepId[]) => {
      try {
        const response = await recordPlaygroundProgress({
          lab_id: labId,
          steps,
        })
        replaceProgress(response.progress.labs[labId] ?? {})
      } catch {
        // Progress tracking is best-effort and must not block lab work.
      }
    },
    [labId, replaceProgress],
  )

  const selectStep = useCallback(
    (next: PlaygroundStepId) => {
      setStep(next)
      void markSteps([next])
    },
    [markSteps],
  )

  // Poll a queued/running async run until it reaches a terminal state.
  useEffect(() => {
    if (!pollingRunId) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const poll = async () => {
      try {
        const response = await getPlaygroundRun(pollingRunId)
        if (cancelled) return
        const run = response.run
        setSelectedRun(run)
        updateRuns((previous) => [
          run,
          ...previous.filter((item) => item.id !== run.id),
        ])
        if (!TERMINAL_STATUSES.has(run.status)) {
          timer = setTimeout(poll, 700)
          return
        }
        setPollingRunId('')
        if (run.status === 'succeeded') {
          setNotice('Run completed. Inspect it in Visualize, Compare, Evaluate, or Debug.')
          if (run.result) setStep('visualize')
          void markSteps(['execute', 'visualize'])
        } else if (run.status === 'failed') {
          setActionError(run.error || 'The run failed.')
        } else {
          setNotice('Run cancelled.')
        }
        reload()
      } catch (caught) {
        if (cancelled) return
        setPollingRunId('')
        setActionError(
          caught instanceof Error ? caught.message : 'Unable to poll the run.',
        )
      }
    }
    void poll()
    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
    }
  }, [pollingRunId, markSteps, reload, updateRuns])

  const buildPayload = useCallback((): Record<string, unknown> => {
    if (!lab) return { ...config }
    const payload: Record<string, unknown> = {}
    for (const field of lab.config_fields) {
      payload[field.key] = config[field.key] ?? field.default
    }
    return payload
  }, [lab, config])

  const applyExecuteResponse = useCallback(
    (response: PlaygroundExecuteResponse) => {
      setFallbackReason(response.fallback_reason || '')
      const run = response.run
      updateRuns((previous) => [
        run,
        ...previous.filter((item) => item.id !== run.id),
      ])
      setSelectedRun(run)
      if (response.async && response.job) {
        setNotice('Run queued. Waiting for the worker to finish…')
        setStep('execute')
        setPollingRunId(run.id)
        return
      }
      if (run.status === 'succeeded') {
        setNotice('Run completed synchronously.')
        if (run.result) setStep('visualize')
        void markSteps(['execute', 'visualize'])
      } else if (run.status === 'failed') {
        setActionError(run.error || 'The run failed.')
      } else {
        setNotice(`Run ${run.status}.`)
      }
      reload()
    },
    [markSteps, reload, updateRuns],
  )

  const handleExecute = async () => {
    if (executing) return
    setExecuting(true)
    setActionError('')
    setNotice('')
    setFallbackReason('')
    try {
      const response = await executePlaygroundLab(labId, {
        config: buildPayload(),
        async: true,
      })
      applyExecuteResponse(response)
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to execute the lab.',
      )
    } finally {
      setExecuting(false)
    }
  }

  const handleCancel = async (runId: string) => {
    setActionError('')
    try {
      const response = await cancelPlaygroundRun(runId)
      setSelectedRun(response.run)
      updateRuns((previous) => [
        response.run,
        ...previous.filter((item) => item.id !== response.run.id),
      ])
      setPollingRunId('')
      setNotice('Run cancelled.')
      reload()
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to cancel the run.',
      )
    }
  }

  const viewRun = async (
    runId: string,
    nextStep?: PlaygroundStepId,
  ): Promise<void> => {
    setActionError('')
    try {
      const response = await getPlaygroundRun(runId)
      setSelectedRun(response.run)
      updateRuns((previous) => [
        response.run,
        ...previous.filter((item) => item.id !== response.run.id),
      ])
      if (nextStep) setStep(nextStep)
      else if (response.run.status === 'succeeded' && response.run.result) {
        setStep('visualize')
      }
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to load the run.',
      )
    }
  }

  const handleCompare = async () => {
    if (compareSelection.length < 2 || compareSelection.length > 4) {
      setCompareError('Select between 2 and 4 items to compare.')
      return
    }
    setComparing(true)
    setCompareError('')
    try {
      const response = await comparePlayground(
        compareMode === 'runs'
          ? { run_ids: compareSelection }
          : { experiment_ids: compareSelection },
      )
      setComparison(response.comparison)
      void markSteps(['compare'])
    } catch (caught) {
      setCompareError(
        caught instanceof Error ? caught.message : 'Unable to compare items.',
      )
      setComparison(null)
    } finally {
      setComparing(false)
    }
  }

  const toggleCompareSelection = (id: string) => {
    setCompareSelection((previous) => {
      if (previous.includes(id)) {
        return previous.filter((item) => item !== id)
      }
      if (previous.length >= 4) return previous
      return [...previous, id]
    })
  }

  const changeCompareMode = (mode: 'runs' | 'experiments') => {
    setCompareMode(mode)
    setCompareSelection([])
    setComparison(null)
    setCompareError('')
  }

  const handleSaveExperiment = async (event: FormEvent) => {
    event.preventDefault()
    if (saving) return
    setActionError('')
    setNotice('')
    const trimmedName = effectiveExpName.trim()
    if (!trimmedName) {
      setActionError('Experiment name is required.')
      return
    }
    setSaving(true)
    try {
      const payload = {
        name: trimmedName,
        description: expDescription.trim(),
        config: buildPayload(),
        tags: parseTags(expTags),
      }
      if (editingExperimentId) {
        await updatePlaygroundExperiment(editingExperimentId, payload)
        setNotice('Saved experiment updated.')
      } else {
        const response = await createPlaygroundExperiment({
          lab_id: labId,
          ...payload,
        })
        setEditingExperimentId(response.experiment.id)
        setExpName(trimmedName)
        setNotice('Experiment saved. Reopen or execute it any time.')
      }
      void markSteps(['save'])
      reload()
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to save the experiment.',
      )
    } finally {
      setSaving(false)
    }
  }

  const loadExperiment = (experiment: PlaygroundExperiment) => {
    setConfigOverrides({ ...experiment.config })
    setExpName(experiment.name)
    setExpDescription(experiment.description)
    setExpTags(experiment.tags.join(', '))
    setEditingExperimentId(experiment.id)
    setActionError('')
    setNotice(`Loaded saved configuration “${experiment.name}”.`)
    setStep('configure')
  }

  const executeExperiment = async (experiment: PlaygroundExperiment) => {
    setActionError('')
    setNotice('')
    setFallbackReason('')
    try {
      const response = await executePlaygroundExperiment(experiment.id, {
        async: true,
      })
      applyExecuteResponse(response)
    } catch (caught) {
      setActionError(
        caught instanceof Error
          ? caught.message
          : 'Unable to execute the saved experiment.',
      )
    }
  }

  const duplicateExperiment = async (experiment: PlaygroundExperiment) => {
    setActionError('')
    try {
      const response = await duplicatePlaygroundExperiment(experiment.id)
      setNotice(`Duplicated as “${response.experiment.name}”.`)
      reload()
    } catch (caught) {
      setActionError(
        caught instanceof Error ? caught.message : 'Unable to duplicate.',
      )
    }
  }

  const confirmDeleteExperiment = async () => {
    if (!deleteTarget || deleting) return
    setDeleting(true)
    setDeleteError('')
    try {
      await deletePlaygroundExperiment(deleteTarget.id)
      if (editingExperimentId === deleteTarget.id) {
        setEditingExperimentId('')
      }
      setNotice(`Deleted saved experiment “${deleteTarget.name}”.`)
      setDeleteTarget(null)
      setCompareSelection((previous) =>
        previous.filter((id) => id !== deleteTarget.id),
      )
      reload()
    } catch (caught) {
      setDeleteError(
        caught instanceof Error ? caught.message : 'Unable to delete.',
      )
    } finally {
      setDeleting(false)
    }
  }

  const stepLabels = useMemo(() => {
    return PLAYGROUND_STEPS.map((item, index) => ({
      ...item,
      label: lab?.step_labels?.[index] ?? item.label,
    }))
  }, [lab])

  const completedSteps = progress.completed_steps ?? []
  const succeededRuns = runs.filter((run) => run.status === 'succeeded')
  const selectedResult = selectedRun?.result
  const activeSelected = isActiveRun(selectedRun)

  const header = (
    <StudioViewHeader
      eyebrow={lab?.category === 'studio_tool' ? 'NEXUS Studio Tool' : 'AI Engineering Lab'}
      title={lab?.label ?? fallbackTitle}
      description={
        lab?.tagline ??
        'Loading an interactive lab with labelled evidence and comparisons.'
      }
      onRefresh={reload}
      busy={resource.busy}
    />
  )

  if (resource.error && !resource.data) {
    return (
      <div className="studio__view pg-workbench">
        {header}
        <InlineError message={resource.error} onRetry={reload} />
      </div>
    )
  }
  if (!lab || !resource.data) {
    return (
      <div className="studio__view pg-workbench">
        {header}
        <LoadingBlock label="Loading lab configuration and recent runs…" />
      </div>
    )
  }

  return (
    <div className="studio__view pg-workbench">
      {header}
      {resource.error ? <InlineError message={resource.error} /> : null}
      {fallbackReason ? (
        <PgNotice tone="warn">
          <strong>Async execution unavailable.</strong> {fallbackReason}
        </PgNotice>
      ) : null}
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

      <nav className="pg-steps" aria-label="Experiment workflow">
        {stepLabels.map((item, index) => {
          const done = completedSteps.includes(item.id)
          return (
            <button
              key={item.id}
              type="button"
              className={
                step === item.id
                  ? 'pg-step pg-step--active'
                  : done
                    ? 'pg-step pg-step--done'
                    : 'pg-step'
              }
              aria-current={step === item.id ? 'step' : undefined}
              onClick={() => selectStep(item.id)}
            >
              <span className="pg-step__num">{done ? '✓' : index + 1}</span>
              {item.label}
            </button>
          )
        })}
      </nav>

      {step === 'learn' ? (
        <>
          <LearnPanel lab={lab} />
          <div className="pg-actions">
            <button
              type="button"
              className="studio__button"
              onClick={() => selectStep('configure')}
            >
              Configure this lab
              <Icon name="chevron-right" size={13} />
            </button>
          </div>
        </>
      ) : null}

      {step === 'configure' ? (
        <div className="pg-configure">
          <section className="pg-panel">
            <h3>Presets</h3>
            <div className="pg-preset-grid">
              {lab.presets.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className="pg-preset"
                  onClick={() => {
                    setConfigOverrides({ ...preset.config })
                    setNotice(`Applied preset “${preset.label}”.`)
                  }}
                >
                  <strong>{preset.label}</strong>
                  <small>{preset.description}</small>
                </button>
              ))}
            </div>
          </section>
          {supportsDocuments ? (
            <DocumentManager
              documents={documents}
              datasets={datasets}
              onReload={loadInputs}
              onNotice={(message, error) => {
                if (error) setActionError(message)
                else setNotice(message)
              }}
            />
          ) : null}
          <section className="pg-panel">
            <div className="pg-panel__head">
              <h3>Configuration</h3>
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                onClick={() => {
                  setConfigOverrides({})
                  setNotice('Reset configuration to lab defaults.')
                }}
              >
                Reset defaults
              </button>
            </div>
            <div className="pg-config-grid">
              {lab.config_fields.map((field) => (
                <ConfigFieldInput
                  key={field.key}
                  field={field}
                  value={config[field.key] ?? field.default}
                  documents={documents}
                  datasets={datasets}
                  onChange={(value) =>
                    setConfigOverrides((previous) => ({
                      ...previous,
                      [field.key]: value,
                    }))
                  }
                />
              ))}
            </div>
            <div className="pg-actions">
              <button
                type="button"
                className="studio__button studio__button--back"
                onClick={() => void handleExecute()}
                disabled={executing}
              >
                <Icon name="play" size={13} />
                {executing ? 'Starting run…' : 'Execute experiment'}
              </button>
              <button
                type="button"
                className="studio__button studio__button--ghost"
                onClick={() => selectStep('save')}
              >
                <Icon name="save" size={13} />
                Save configuration
              </button>
            </div>
            <p className="pg-muted">
              {lab.supports_async
                ? 'Runs execute asynchronously through the durable job queue when available and fall back to synchronous execution with a visible reason.'
                : 'This lab executes synchronously.'}
            </p>
          </section>
        </div>
      ) : null}

      {step === 'execute' ? (
        <div className="pg-execute">
          <section className="pg-panel">
            <div className="pg-panel__head">
              <h3>Run configuration</h3>
              <div className="pg-actions">
                <button
                  type="button"
                  className="studio__button studio__button--back"
                  onClick={() => void handleExecute()}
                  disabled={executing || Boolean(pollingRunId)}
                >
                  <Icon name="play" size={13} />
                  {executing
                    ? 'Starting…'
                    : pollingRunId
                      ? 'Run in progress…'
                      : 'Execute now'}
                </button>
                {activeSelected && selectedRun ? (
                  <button
                    type="button"
                    className="studio__button studio__button--ghost"
                    onClick={() => void handleCancel(selectedRun.id)}
                  >
                    <Icon name="stop" size={13} />
                    Cancel run
                  </button>
                ) : null}
              </div>
            </div>
            <JsonBlock value={buildPayload()} label="Effective configuration" />
            {pollingRunId ? (
              <div className="studio__loading studio__loading--compact" role="status">
                <span className="spinner" aria-hidden="true" />
                Run {pollingRunId} is queued or running. Polling for completion…
              </div>
            ) : null}
            {selectedRun ? (
              <div className="pg-run-banner">
                <div>
                  <span className="pg-muted">Selected run</span>
                  <strong>{selectedRun.id}</strong>
                </div>
                <RunStatusPill status={selectedRun.status} />
                {selectedRun.error ? (
                  <span className="pg-error-text">{selectedRun.error}</span>
                ) : null}
                {selectedRun.status === 'succeeded' ? (
                  <button
                    type="button"
                    className="studio__button studio__button--small"
                    onClick={() => selectStep('visualize')}
                  >
                    Visualize
                  </button>
                ) : null}
              </div>
            ) : null}
          </section>

          <section className="pg-panel">
            <div className="pg-panel__head">
              <h3>Execution history</h3>
              <span className="pg-muted">{runs.length} recent run(s)</span>
            </div>
            {runs.length ? (
              <div className="pg-run-list">
                {runs.map((run) => (
                  <article
                    key={run.id}
                    className={
                      selectedRun?.id === run.id
                        ? 'pg-run pg-run--selected'
                        : 'pg-run'
                    }
                  >
                    <div className="pg-run__main">
                      <div className="pg-badge-row">
                        <RunStatusPill status={run.status} />
                        <StudioPill>{run.trigger || 'manual'}</StudioPill>
                        {run.evaluation_passed !== null &&
                        run.evaluation_passed !== undefined ? (
                          <StudioPill
                            tone={run.evaluation_passed ? 'ok' : 'danger'}
                          >
                            {run.evaluation_passed ? 'Eval passed' : 'Eval failed'}
                          </StudioPill>
                        ) : null}
                      </div>
                      <strong>{run.name || run.id}</strong>
                      <small className="pg-muted">
                        {run.primary_metric?.label
                          ? `${run.primary_metric.label}: ${formatMetricValue(run.primary_metric.value, run.primary_metric.unit || '')}`
                          : 'No primary metric yet'}
                        {' · '}
                        {run.summary || run.error || 'No summary'}
                      </small>
                    </div>
                    <div className="pg-run__actions">
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => void viewRun(run.id)}
                      >
                        View
                      </button>
                      {run.status === 'queued' || run.status === 'running' ? (
                        <button
                          type="button"
                          className="studio__button studio__button--ghost studio__button--small"
                          onClick={() => void handleCancel(run.id)}
                        >
                          Cancel
                        </button>
                      ) : null}
                    </div>
                  </article>
                ))}
              </div>
            ) : (
              <PgEmpty title="No runs yet.">
                Execute the lab to create your first evidenced run.
              </PgEmpty>
            )}
          </section>
        </div>
      ) : null}

      {step === 'visualize' ? (
        <div className="pg-visualize">
          {succeededRuns.length ? (
            <div className="pg-run-picker">
              <label className="studio__field studio__field--narrow" htmlFor="pg-run-picker">
                <span>Inspect succeeded run</span>
                <select
                  id="pg-run-picker"
                  value={selectedRun?.id ?? ''}
                  onChange={(event) => {
                    if (event.target.value) {
                      void viewRun(event.target.value)
                    }
                  }}
                >
                  <option value="">Select a run…</option>
                  {succeededRuns.map((run) => (
                    <option key={run.id} value={run.id}>
                      {run.name || run.id} · {run.id}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          ) : null}
          {selectedRun && selectedResult ? (
            <section className="pg-panel">
              <div className="pg-result-head">
                <div>
                  <h3>{selectedRun.name || selectedRun.id}</h3>
                  <p className="pg-muted">{selectedResult.summary}</p>
                </div>
                <PrimaryMetricCard metric={selectedResult.primary_metric} />
              </div>
              <VisualizationMeta result={selectedResult} />
              <div className="pg-badge-row">
                <span className="pg-muted">Inputs used:</span>
                {(selectedRun.lineage?.documents ?? []).map((raw, index) => {
                  const document = asRecord(raw)
                  return (
                    <StudioPill key={`${String(document.id ?? index)}`}>
                      {String(
                        document.title ||
                          document.filename ||
                          document.id ||
                          'document',
                      )}
                      {document.version !== undefined
                        ? ` v${String(document.version)}`
                        : ''}
                    </StudioPill>
                  )
                })}
                {selectedRun.lineage?.dataset ? (
                  <StudioPill>
                    dataset{' '}
                    {String(
                      asRecord(selectedRun.lineage.dataset).name ??
                        asRecord(selectedRun.lineage.dataset).id ??
                        'selected',
                    )}
                  </StudioPill>
                ) : null}
                {!selectedRun.lineage?.documents?.length &&
                !selectedRun.lineage?.dataset ? (
                  <StudioPill>
                    {asRecord(selectedResult.result).synthetic === true
                      ? 'Labelled synthetic sample'
                      : 'Direct inputs / no documents'}
                  </StudioPill>
                ) : null}
              </div>
              <LabVisualization labId={labId} result={selectedResult} />
            </section>
          ) : selectedRun && activeSelected ? (
            <PgEmpty title="The selected run is still running.">
              Wait for completion, then visualize its results.
            </PgEmpty>
          ) : (
            <PgEmpty title="No result selected.">
              Execute a run or pick a succeeded run to visualize its evidence.
            </PgEmpty>
          )}
        </div>
      ) : null}

      {step === 'compare' ? (
        <div className="pg-compare-step">
          <section className="pg-panel">
            <div className="pg-panel__head">
              <h3>Compare experiments</h3>
              <div className="pg-segmented" role="group" aria-label="Compare source">
                <button
                  type="button"
                  className={compareMode === 'runs' ? 'pg-seg--active' : undefined}
                  onClick={() => changeCompareMode('runs')}
                >
                  Runs ({succeededRuns.length})
                </button>
                <button
                  type="button"
                  className={
                    compareMode === 'experiments' ? 'pg-seg--active' : undefined
                  }
                  onClick={() => changeCompareMode('experiments')}
                >
                  Saved configurations ({experiments.length})
                </button>
              </div>
            </div>
            <p className="pg-muted">
              Select 2–4 {compareMode === 'runs' ? 'succeeded runs' : 'saved configurations'} to compare metrics, configurations, and evaluation outcomes.
            </p>
            <div className="pg-select-list">
              {(compareMode === 'runs' ? succeededRuns : experiments).map(
                (item) => {
                  const selected = compareSelection.includes(item.id)
                  const disabled =
                    !selected && compareSelection.length >= 4
                  const label =
                    'name' in item && item.name ? item.name : item.id
                  return (
                    <label
                      key={item.id}
                      className={
                        selected
                          ? 'pg-select-item pg-select-item--selected'
                          : 'pg-select-item'
                      }
                    >
                      <input
                        type="checkbox"
                        checked={selected}
                        disabled={disabled}
                        onChange={() => toggleCompareSelection(item.id)}
                      />
                      <span>
                        <strong>{label}</strong>
                        <small>
                          {item.id}
                          {'status' in item ? ` · ${item.status}` : ''}
                        </small>
                      </span>
                    </label>
                  )
                },
              )}
            </div>
            {(compareMode === 'runs'
              ? succeededRuns.length
              : experiments.length) === 0 ? (
              <PgEmpty
                title={
                  compareMode === 'runs'
                    ? 'No succeeded runs to compare.'
                    : 'No saved configurations yet.'
                }
              />
            ) : null}
            {compareError ? (
              <div className="pg-notice pg-notice--danger" role="alert">
                {compareError}
              </div>
            ) : null}
            <div className="pg-actions">
              <button
                type="button"
                className="studio__button studio__button--back"
                onClick={() => void handleCompare()}
                disabled={comparing || compareSelection.length < 2 || compareSelection.length > 4}
              >
                {comparing
                  ? 'Comparing…'
                  : `Compare selected (${compareSelection.length})`}
              </button>
              <button
                type="button"
                className="studio__button studio__button--ghost"
                onClick={() => {
                  setCompareSelection([])
                  setComparison(null)
                  setCompareError('')
                }}
              >
                Clear selection
              </button>
            </div>
          </section>
          {comparison ? (
            <section className="pg-panel">
              <h3>Comparison result</h3>
              <ComparisonPanel comparison={comparison} />
            </section>
          ) : null}
        </div>
      ) : null}

      {step === 'evaluate' ? (
        <div className="pg-evaluate">
          {selectedRun && selectedResult ? (
            <>
              <div className="pg-tile-grid">
                <div className="pg-tile">
                  <span className="pg-tile__label">Evaluation result</span>
                  <strong>
                    <StudioPill
                      tone={
                        selectedResult.evaluation.passed ? 'ok' : 'danger'
                      }
                    >
                      {selectedResult.evaluation.passed ? 'Passed' : 'Failed'}
                    </StudioPill>
                  </strong>
                  <small>{selectedResult.evaluation.summary}</small>
                </div>
                <div className="pg-tile">
                  <span className="pg-tile__label">Weighted score</span>
                  <strong>{formatMetricValue(selectedResult.evaluation.score)}</strong>
                  <small>
                    {selectedResult.evaluation.checks.filter((c) => c.passed).length}{' '}
                    of {selectedResult.evaluation.checks.length} check(s) passed
                  </small>
                </div>
                <PrimaryMetricCard metric={selectedResult.primary_metric} />
              </div>
              <section className="pg-panel">
                <h3>Evaluation checks</h3>
                <div className="pg-checks">
                  {selectedResult.evaluation.checks.map((check, index) => (
                    <article
                      className="pg-check"
                      key={`${check.name}-${index}`}
                    >
                      <div className="pg-check__head">
                        <StudioPill tone={check.passed ? 'ok' : 'danger'}>
                          {check.passed ? 'Pass' : 'Fail'}
                        </StudioPill>
                        <strong>{humanizeKey(check.name)}</strong>
                        <span className="pg-muted">
                          weight {formatMetricValue(check.weight)}
                        </span>
                      </div>
                      <p>{check.detail}</p>
                    </article>
                  ))}
                </div>
              </section>
              <section className="pg-panel">
                <h3>Metric snapshot</h3>
                <div className="pg-kv-grid">
                  {Object.entries(selectedResult.metrics).map(([key, value]) => (
                    <div className="pg-kv-cell" key={key}>
                      <span>{humanizeKey(key)}</span>
                      <strong>{formatMetricValue(value)}</strong>
                    </div>
                  ))}
                </div>
              </section>
            </>
          ) : (
            <PgEmpty title="No run selected for evaluation.">
              Execute a run, then return here to inspect its quality checks.
            </PgEmpty>
          )}
        </div>
      ) : null}

      {step === 'debug' ? (
        <div className="pg-debug">
          {selectedRun && selectedResult ? (
            <>
              <div className="pg-two-col">
                <section className="pg-panel">
                  <h3>Warnings ({selectedResult.debug.warnings.length})</h3>
                  {selectedResult.debug.warnings.length ? (
                    <ul className="pg-list">
                      {selectedResult.debug.warnings.map((warning, index) => (
                        <li key={index}>{warning}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="pg-muted">No warnings recorded.</p>
                  )}
                  <h3>Errors ({selectedResult.debug.errors.length})</h3>
                  {selectedResult.debug.errors.length ? (
                    <ul className="pg-list">
                      {selectedResult.debug.errors.map((error, index) => (
                        <li key={index}>{error}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="pg-muted">No errors recorded.</p>
                  )}
                  <h3>Notes</h3>
                  {selectedResult.debug.notes.length ? (
                    <ul className="pg-list pg-list--muted">
                      {selectedResult.debug.notes.map((note, index) => (
                        <li key={index}>{note}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="pg-muted">No notes recorded.</p>
                  )}
                </section>
                <section className="pg-panel">
                  <h3>Evidence ledger</h3>
                  <div className="pg-evidence-list">
                    {selectedResult.evidence.map((item, index) => (
                      <div className="pg-evidence" key={index}>
                        <EvidencePill kind={item.kind} />
                        <div>
                          <strong>{item.label}</strong>
                          <p>{item.detail}</p>
                          <small className="pg-muted">{item.source}</small>
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              </div>
              <section className="pg-panel">
                <h3>Execution trace</h3>
                <div className="pg-table-scroll">
                  <table className="pg-table pg-table--compact">
                    <thead>
                      <tr>
                        <th>Step</th>
                        <th>Status</th>
                        <th>Evidence</th>
                        <th>Duration</th>
                        <th>Summary</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedResult.trace.map((item, index) => (
                        <tr key={`${item.name}-${index}`}>
                          <td>{item.name}</td>
                          <td>{item.status}</td>
                          <td>
                            {item.evidence_kind ? (
                              <EvidencePill kind={item.evidence_kind} />
                            ) : (
                              '—'
                            )}
                          </td>
                          <td>
                            {typeof item.duration_ms === 'number'
                              ? formatMetricValue(item.duration_ms, 'ms')
                              : '—'}
                          </td>
                          <td>{item.summary}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
              <section className="pg-panel">
                <h3>Debug details</h3>
                <KeyValueList data={asRecord(selectedResult.debug.details)} />
                <JsonBlock value={selectedResult} label="Raw result envelope" />
              </section>
            </>
          ) : (
            <PgEmpty title="No run selected for debugging.">
              Execute a run, then inspect its trace, warnings, and evidence ledger.
            </PgEmpty>
          )}
        </div>
      ) : null}

      {step === 'save' ? (
        <div className="pg-save">
          <section className="pg-panel">
            <h3>
              {editingExperimentId
                ? 'Update saved configuration'
                : 'Save this configuration'}
            </h3>
            <form className="studio__form" onSubmit={(event) => void handleSaveExperiment(event)}>
              <div className="pg-config-grid">
                <label className="studio__field" htmlFor="pg-exp-name">
                  <span>Name</span>
                  <input
                    id="pg-exp-name"
                    type="text"
                    value={effectiveExpName}
                    maxLength={120}
                    onChange={(event) => setExpName(event.target.value)}
                    required
                  />
                </label>
                <label className="studio__field" htmlFor="pg-exp-description">
                  <span>Description</span>
                  <input
                    id="pg-exp-description"
                    type="text"
                    value={expDescription}
                    maxLength={500}
                    onChange={(event) => setExpDescription(event.target.value)}
                  />
                </label>
                <label className="studio__field" htmlFor="pg-exp-tags">
                  <span>Tags (comma separated)</span>
                  <input
                    id="pg-exp-tags"
                    type="text"
                    value={expTags}
                    placeholder="baseline, prompt-v2"
                    onChange={(event) => setExpTags(event.target.value)}
                  />
                </label>
              </div>
              <div className="pg-actions">
                <button
                  type="submit"
                  className="studio__button studio__button--back"
                  disabled={saving}
                >
                  <Icon name="save" size={13} />
                  {saving
                    ? 'Saving…'
                    : editingExperimentId
                      ? 'Update saved experiment'
                      : 'Save as experiment'}
                </button>
                {editingExperimentId ? (
                  <button
                    type="button"
                    className="studio__button studio__button--ghost"
                    onClick={() => {
                      setEditingExperimentId('')
                      setExpName(null)
                      setExpDescription('')
                      setExpTags('')
                    }}
                  >
                    Save as new instead
                  </button>
                ) : null}
                <button
                  type="button"
                  className="studio__button studio__button--ghost"
                  onClick={() => selectStep('configure')}
                >
                  Back to configuration
                </button>
              </div>
            </form>
            <JsonBlock value={buildPayload()} label="Configuration to save" />
          </section>

          <section className="pg-panel">
            <div className="pg-panel__head">
              <h3>Saved experiments ({experiments.length})</h3>
              <span className="pg-muted">Reopen, execute, duplicate, or delete</span>
            </div>
            {experiments.length ? (
              <div className="pg-exp-list">
                {experiments.map((experiment) => (
                  <article
                    key={experiment.id}
                    className={
                      editingExperimentId === experiment.id
                        ? 'pg-exp pg-exp--selected'
                        : 'pg-exp'
                    }
                  >
                    <div className="pg-exp__main">
                      <strong>{experiment.name}</strong>
                      <p className="pg-muted">
                        {experiment.description || 'No description'}
                      </p>
                      <div className="pg-badge-row">
                        {experiment.tags.map((tag) => (
                          <StudioPill key={tag}>{tag}</StudioPill>
                        ))}
                        <span className="pg-muted">{experiment.id}</span>
                      </div>
                    </div>
                    <div className="pg-exp__actions">
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => loadExperiment(experiment)}
                      >
                        Load
                      </button>
                      <button
                        type="button"
                        className="studio__button studio__button--small"
                        onClick={() => void executeExperiment(experiment)}
                        disabled={Boolean(pollingRunId)}
                      >
                        <Icon name="play" size={12} />
                        Run
                      </button>
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => void duplicateExperiment(experiment)}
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
                      >
                        <Icon name="trash" size={12} />
                        Delete
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            ) : (
              <PgEmpty title="No saved experiments yet.">
                Save the current configuration to reopen, duplicate, or compare it later.
              </PgEmpty>
            )}
          </section>
        </div>
      ) : null}

      <StudioConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete saved experiment?"
        description={
          deleteTarget
            ? `“${deleteTarget.name}” will be removed. Existing run history remains available.`
            : ''
        }
        confirmLabel="Delete experiment"
        busyLabel="Deleting…"
        busy={deleting}
        error={deleteError}
        onCancel={() => {
          if (!deleting) setDeleteTarget(null)
        }}
        onConfirm={() => void confirmDeleteExperiment()}
      />
    </div>
  )
}

export function LlmInternalsLabView() {
  return <LabWorkbench labId="llm-internals" />
}

export function RagEngineeringLabView() {
  return <RagEngineeringRerankDemo />
}

/**
 * Full eight-step RAG Engineering workspace, retained for future general RAG
 * demonstrations while the active Studio navigation uses the focused
 * two-step Reranking Demo.
 */
export function RagEngineeringFullLabView() {
  return <LabWorkbench labId="rag-engineering" />
}

export function AgentEngineeringLabView() {
  return <LabWorkbench labId="agent-engineering" />
}

export function EvaluationOptimizationLabView() {
  return <LabWorkbench labId="evaluation-optimization" />
}

export function MemoryKnowledgeLabView() {
  return <LabWorkbench labId="memory-knowledge" />
}

export function InfrastructurePerformanceLabView() {
  return <LabWorkbench labId="infrastructure-performance" />
}

export function RagStudioModuleView() {
  return <LabWorkbench labId="rag" />
}

export function AgentWorkflowModuleView() {
  return <LabWorkbench labId="workflow" />
}

export function ToolsExplorerModuleView() {
  return <LabWorkbench labId="tools" />
}

export function LlmExplorerModuleView() {
  return <LabWorkbench labId="llm" />
}

export function MemoryStateModuleView() {
  return <LabWorkbench labId="memory" />
}

export function SecurityGuardrailsModuleView() {
  return <LabWorkbench labId="security" />
}

export function EvaluationLabModuleView() {
  return <LabWorkbench labId="evaluation" />
}

export function ExecutionTracingModuleView() {
  return <LabWorkbench labId="tracing" />
}

export function InfrastructureModuleView() {
  return <LabWorkbench labId="infrastructure" />
}

export function CostPerformanceModuleView() {
  return <LabWorkbench labId="analytics" />
}
