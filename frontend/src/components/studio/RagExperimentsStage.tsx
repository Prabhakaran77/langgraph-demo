import { useEffect, useRef, useState } from 'react'

import {
  compareStudioExperiments,
  deleteStudioExperiment,
  listStudioExperiments,
} from '../../api/studio'
import type {
  StudioExperimentCompare,
  StudioExperimentList,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import { formatNumber, humanizeKey } from '../../lib/studio'
import { readStageState, writeStageState } from '../../lib/stageState'
import { useStudioResource } from './useStudioResource'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  LoadingBlock,
  StudioCard,
  StudioPill,
} from './StudioUi'

const KIND_LABELS: Record<string, string> = {
  chunking: 'Chunking',
  embedding: 'Embedding',
  retrieval: 'Retrieval',
  pipeline: 'Pipeline',
}

const STAGE_LABELS: Record<string, string> = {
  chunking: 'Chunking',
  embedding: 'Embedding',
  vector_store: 'Vector store',
  index: 'Vector index',
  retrieval: 'Retrieval',
}

const EMPTY_EXPERIMENTS: StudioExperimentList = {
  available: true,
  experiments: [],
  count: 0,
  scope: 'access_fingerprint',
  durable: true,
  backend: 'sqlite',
  note: 'No document selected.',
}

interface RagExperimentsStageProps {
  documentId: string
  documentTitle: string
  onExperimentCountChange?: (count: number) => void
}

function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? humanizeKey(kind || 'Experiment')
}

function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] ?? humanizeKey(stage)
}

function statusLabel(status: string): {
  label: string
  tone: 'ok' | 'warn' | 'danger' | 'muted'
} {
  if (status === 'completed') return { label: 'Ready', tone: 'ok' }
  if (status === 'partial') return { label: 'Partial', tone: 'warn' }
  if (status === 'failed') return { label: 'Failed', tone: 'danger' }
  return { label: humanizeKey(status || 'Saved'), tone: 'muted' }
}

function friendlyMetrics(metrics: Record<string, unknown>): string[] {
  const parts: string[] = []
  const count = (key: string, label: string) => {
    const value = metrics[key]
    if (typeof value === 'number' && Number.isFinite(value)) {
      parts.push(`${formatNumber(value)} ${label}`)
    }
  }
  const score = (key: string, label: string) => {
    const value = metrics[key]
    if (typeof value === 'number' && Number.isFinite(value)) {
      parts.push(`${label} ${value.toFixed(3)}`)
    }
  }
  count('chunks', 'chunks')
  count('strategies', 'strategies')
  count('hits', 'matches')
  count('samples', 'samples')
  count('candidates', 'models')
  score('top_score', 'Top score')
  score('top_similarity', 'Top similarity')
  return parts
}

function MetricList({
  metrics,
}: {
  metrics: Record<string, unknown>
}) {
  const parts = friendlyMetrics(metrics)
  if (!parts.length) {
    return <span className="studio__muted">No summary metrics recorded.</span>
  }
  return (
    <span className="studio__tags">
      {parts.map((part) => (
        <span className="studio__tag" key={part}>
          {part}
        </span>
      ))}
    </span>
  )
}

export default function RagExperimentsStage({
  documentId,
  documentTitle,
  onExperimentCountChange,
}: RagExperimentsStageProps) {
  const experiments = useStudioResource(() =>
    documentId
      ? listStudioExperiments(undefined, documentId)
      : Promise.resolve(EMPTY_EXPERIMENTS),
  )
  const [selected, setSelected] = useState<string[]>(() => {
    const saved = readStageState<{ selected?: string[] }>(
      `experiments:${documentId}`,
    )
    return saved?.selected ?? []
  })
  const [comparison, setComparison] = useState<StudioExperimentCompare | null>(
    () => {
      const saved = readStageState<{ comparison?: StudioExperimentCompare }>(
        `experiments:${documentId}`,
      )
      return saved?.comparison ?? null
    },
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const onCountRef = useRef(onExperimentCountChange)

  useEffect(() => {
    if (!documentId) return
    writeStageState(`experiments:${documentId}`, { selected, comparison })
  }, [documentId, selected, comparison])

  useEffect(() => {
    onCountRef.current = onExperimentCountChange
  }, [onExperimentCountChange])

  const items = experiments.data?.experiments ?? []
  const count = experiments.data?.count ?? items.length
  const itemIds = new Set(items.map((item) => item.id))
  const visibleSelected = selected.filter((id) => itemIds.has(id))
  const visibleComparison =
    comparison &&
    itemIds.has(comparison.left.id) &&
    itemIds.has(comparison.right.id)
      ? comparison
      : null

  useEffect(() => {
    onCountRef.current?.(documentId ? count : 0)
  }, [count, documentId])

  if (!documentId) {
    return (
      <StudioCard
        title="Compare experiments"
        subtitle="Saved runs for the current document appear here."
        wide
      >
        <EmptyState title="No document selected.">
          Upload a document in Stage 1 to see and compare its saved
          experiments. Experiments from other documents stay hidden.
        </EmptyState>
      </StudioCard>
    )
  }

  function toggle(id: string): void {
    setComparison(null)
    setSelected((current) => {
      const pruned = current.filter((value) => itemIds.has(value))
      if (pruned.includes(id)) return pruned.filter((value) => value !== id)
      if (pruned.length >= 2) return [pruned[1], id]
      return [...pruned, id]
    })
  }

  async function handleCompare(): Promise<void> {
    if (visibleSelected.length !== 2) return
    setBusy(true)
    setError('')
    setComparison(null)
    try {
      setComparison(
        await compareStudioExperiments(visibleSelected[0], visibleSelected[1]),
      )
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'Unable to compare experiments.',
      )
    } finally {
      setBusy(false)
    }
  }

  async function handleDelete(id: string): Promise<void> {
    setBusy(true)
    setError('')
    try {
      await deleteStudioExperiment(id)
      setSelected((current) => current.filter((value) => value !== id))
      setComparison(null)
      experiments.reload()
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'Unable to delete experiment.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <StudioCard
      title="Compare experiments"
      subtitle={`Saved runs for ${documentTitle || 'the current document'} only. Pick two to see what changed and which later results may be stale.`}
      wide
      actions={
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          onClick={experiments.reload}
          disabled={experiments.busy}
        >
          Refresh
        </button>
      }
    >
      {experiments.busy && !experiments.data ? (
        <LoadingBlock label="Loading experiments…" />
      ) : null}
      {experiments.error ? (
        <InlineError message={experiments.error} onRetry={experiments.reload} />
      ) : null}
      {experiments.data ? (
        <>
          <div className="learn-note learn-note--info">
            <strong>Filtered to this document</strong>
            <p>
              Only experiments saved for{' '}
              {documentTitle || 'the current document'} are listed. Runs from
              other documents and earlier sessions stay hidden.
            </p>
          </div>
          {!items.length ? (
            <EmptyState title="No saved experiments for this document yet.">
              Run chunking, embeddings, or retrieval for this document and use
              “Save this experiment” to keep the configuration and measured
              results.
            </EmptyState>
          ) : (
            <>
              <p className="studio__muted">
                Select two runs to compare. Changing an earlier stage can make
                later saved results stale.
              </p>
              <div className="studio__experiment-list">
                {items.map((item) => {
                  const active = visibleSelected.includes(item.id)
                  const status = statusLabel(item.status)
                  return (
                    <article
                      className={classNames(
                        'learn-experiment',
                        active && 'learn-experiment--active',
                      )}
                      key={item.id}
                    >
                      <div className="learn-experiment__row">
                        <button
                          type="button"
                          className="studio__experiment-main"
                          aria-pressed={active}
                          onClick={() => toggle(item.id)}
                        >
                          <span className="studio__experiment-name">{item.name}</span>
                          <span className="studio__experiment-meta">
                            {kindLabel(item.kind)} ·{' '}
                            {item.document_title || 'No document'} · select to
                            compare
                          </span>
                          <MetricList metrics={item.metrics} />
                        </button>
                        <div className="studio__experiment-side">
                          <StudioPill tone={status.tone}>{status.label}</StudioPill>
                          <button
                            type="button"
                            className="studio__button studio__button--ghost studio__button--small"
                            disabled={busy}
                            onClick={() => void handleDelete(item.id)}
                          >
                            Delete
                          </button>
                        </div>
                      </div>
                      <details className="studio__details">
                        <summary>Technical details for this run</summary>
                        <KeyValueList
                          data={{
                            id: item.id,
                            kind: item.kind,
                            document_id: item.document_id,
                            created_at: item.created_at,
                            status: item.status,
                            durable: item.durable,
                            error: item.error,
                            config: item.config,
                            metrics: item.metrics,
                          }}
                        />
                      </details>
                    </article>
                  )
                })}
              </div>
              <div className="studio__form-actions">
                <button
                  type="button"
                  className="studio__button"
                  disabled={busy || visibleSelected.length !== 2}
                  onClick={() => void handleCompare()}
                >
                  {busy
                    ? 'Comparing…'
                    : `Compare selected (${visibleSelected.length}/2)`}
                </button>
              </div>
            </>
          )}
          {error ? <InlineError message={error} /> : null}
          {visibleComparison ? (
            <ComparisonPanel comparison={visibleComparison} />
          ) : null}
        </>
      ) : null}
    </StudioCard>
  )
}

function ComparisonPanel({
  comparison,
}: {
  comparison: StudioExperimentCompare
}) {
  const changedStages = Object.entries(comparison.changed)
    .filter(([, changed]) => changed)
    .map(([stage]) => stageLabel(stage))
  const staleStages = comparison.stale_downstream.map(stageLabel)
  return (
    <section className="learn-comparison">
      <header className="studio__row-between">
        <div>
          <p className="learn-kicker">Comparison</p>
          <h3>What changed between these runs</h3>
        </div>
        <StudioPill tone={comparison.requires_reprocessing ? 'warn' : 'ok'}>
          {comparison.requires_reprocessing
            ? 'Later results may be stale'
            : 'Configurations match'}
        </StudioPill>
      </header>
      {changedStages.length ? (
        <p className="studio__muted">
          Changed configuration: {changedStages.join(', ')}.
          {staleStages.length
            ? ` Because an earlier stage changed, these later results may not describe the same setup: ${staleStages.join(', ')}.`
            : ''}
        </p>
      ) : (
        <p className="studio__muted">
          Both runs used the same configuration; only the recorded results
          differ.
        </p>
      )}
      {!comparison.same_document ? (
        <p className="learn-note learn-note--warn">
          These runs used different documents, so differences in the recorded
          results may also come from the source document.
        </p>
      ) : null}
      <div className="learn-chip-row">
        {Object.entries(comparison.changed).map(([stage, changed]) => (
          <span
            className={classNames(
              'learn-chip',
              changed && 'learn-chip--warn',
            )}
            key={stage}
          >
            {stageLabel(stage)}: {changed ? 'changed' : 'same'}
          </span>
        ))}
      </div>
      {staleStages.length ? (
        <div className="learn-chip-row">
          <span className="studio__muted">May be stale:</span>
          {staleStages.map((stage) => (
            <span className="learn-chip learn-chip--warn" key={stage}>
              {stage}
            </span>
          ))}
        </div>
      ) : null}
      <div className="learn-grid learn-grid--two">
        {[comparison.left, comparison.right].map((item, index) => (
          <article className="learn-compare-card" key={item.id}>
            <p className="learn-kicker">{index === 0 ? 'Run A' : 'Run B'}</p>
            <strong>{item.name}</strong>
            <span className="studio__muted">
              {kindLabel(item.kind)} · {item.document_title || 'No document'}
            </span>
            <MetricList metrics={item.metrics} />
            <details className="studio__details">
              <summary>Technical details for {index === 0 ? 'Run A' : 'Run B'}</summary>
              <KeyValueList
                data={{
                  id: item.id,
                  kind: item.kind,
                  document_id: item.document_id,
                  created_at: item.created_at,
                  status: item.status,
                  durable: item.durable,
                  error: item.error,
                  config: item.config,
                  metrics: item.metrics,
                }}
              />
            </details>
          </article>
        ))}
      </div>
    </section>
  )
}
