import { useState } from 'react'

import {
  compareStudioExperiments,
  deleteStudioExperiment,
  listStudioExperiments,
} from '../../api/studio'
import type { StudioExperimentCompare } from '../../api/studio'
import { formatDateTime, formatNumber, humanizeKey, valueText } from '../../lib/studio'
import { useStudioResource } from './useStudioResource'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  LoadingBlock,
  StudioCard,
  StudioPill,
  StudioStat,
} from './StudioUi'

function MetricsTags({ metrics }: { metrics: Record<string, unknown> }) {
  const entries = Object.entries(metrics).filter(
    ([, value]) =>
      value === null ||
      typeof value === 'string' ||
      typeof value === 'number' ||
      typeof value === 'boolean',
  )
  if (!entries.length) return <span className="studio__muted">No metrics.</span>
  return (
    <span className="studio__tags">
      {entries.slice(0, 5).map(([key, value]) => (
        <span className="studio__tag" key={key}>
          {humanizeKey(key)}: {valueText(value)}
        </span>
      ))}
      {entries.length > 5 ? (
        <span className="studio__tag">+{entries.length - 5} more</span>
      ) : null}
    </span>
  )
}

export default function RagExperimentsStage() {
  const experiments = useStudioResource(() => listStudioExperiments())
  const [selected, setSelected] = useState<string[]>([])
  const [comparison, setComparison] = useState<StudioExperimentCompare | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const items = experiments.data?.experiments ?? []

  function toggle(id: string): void {
    setComparison(null)
    setSelected((current) => {
      if (current.includes(id)) return current.filter((value) => value !== id)
      if (current.length >= 2) return [current[1], id]
      return [...current, id]
    })
  }

  async function handleCompare(): Promise<void> {
    if (selected.length !== 2) return
    setBusy(true)
    setError('')
    setComparison(null)
    try {
      setComparison(await compareStudioExperiments(selected[0], selected[1]))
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
      title="Experiments"
      subtitle="Saved chunking, embedding, and retrieval runs for this caller, durable in the existing SQLite database."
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
          {!items.length ? (
            <EmptyState title="No saved experiments yet.">
              Run chunking or retrieval above and use “Save experiment” to keep
              the configuration and measured metrics.
            </EmptyState>
          ) : (
            <>
              <p className="studio__muted">
                Select two experiments to compare. {formatNumber(items.length)}{' '}
                saved for this access context.
              </p>
              <div className="studio__experiment-list">
                {items.map((item) => {
                  const active = selected.includes(item.id)
                  return (
                    <div
                      className={`studio__experiment${active ? ' studio__experiment--active' : ''}`}
                      key={item.id}
                    >
                      <button
                        type="button"
                        className="studio__experiment-main"
                        aria-pressed={active}
                        onClick={() => toggle(item.id)}
                      >
                        <span className="studio__experiment-name">{item.name}</span>
                        <span className="studio__experiment-meta">
                          {item.kind} · {item.document_title || item.document_id || 'no document'} ·{' '}
                          {formatDateTime(item.created_at)}
                        </span>
                        <MetricsTags metrics={item.metrics} />
                      </button>
                      <div className="studio__experiment-side">
                        <StudioPill tone={item.status === 'completed' ? 'ok' : 'warn'}>
                          {item.status}
                        </StudioPill>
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
                  )
                })}
              </div>
              <div className="studio__form-actions">
                <button
                  type="button"
                  className="studio__button"
                  disabled={busy || selected.length !== 2}
                  onClick={() => void handleCompare()}
                >
                  {busy ? 'Working…' : `Compare selected (${selected.length}/2)`}
                </button>
              </div>
            </>
          )}
          {error ? <InlineError message={error} /> : null}
          {comparison ? (
            <section className="studio__comparison">
              <header className="studio__row-between">
                <h3>Comparison</h3>
                <StudioPill tone={comparison.requires_reprocessing ? 'warn' : 'ok'}>
                  {comparison.requires_reprocessing
                    ? 'Downstream artifacts stale'
                    : 'Configurations match'}
                </StudioPill>
              </header>
              <p className="studio__muted">{comparison.summary}</p>
              {!comparison.same_document ? (
                <p className="studio__muted">
                  These experiments were run on different documents; metric
                  differences also reflect the source document.
                </p>
              ) : null}
              <div className="studio__stats studio__stats--compact">
                {Object.entries(comparison.changed).map(([stage, changed]) => (
                  <StudioStat
                    key={stage}
                    label={humanizeKey(stage)}
                    value={
                      <StudioPill tone={changed ? 'warn' : 'ok'}>
                        {changed ? 'changed' : 'same'}
                      </StudioPill>
                    }
                  />
                ))}
              </div>
              {comparison.stale_downstream.length ? (
                <div className="studio__tags">
                  <span className="studio__muted">Stale downstream stages:</span>
                  {comparison.stale_downstream.map((stage) => (
                    <span className="studio__tag studio__tag--warn" key={stage}>
                      {stage}
                    </span>
                  ))}
                </div>
              ) : null}
              <div className="studio__grid studio__grid--two">
                <div className="studio__list-item">
                  <strong>{comparison.left.name}</strong>
                  <KeyValueList data={comparison.left.metrics} emptyLabel="No metrics recorded." />
                </div>
                <div className="studio__list-item">
                  <strong>{comparison.right.name}</strong>
                  <KeyValueList data={comparison.right.metrics} emptyLabel="No metrics recorded." />
                </div>
              </div>
              <details className="studio__details">
                <summary>Configuration details</summary>
                <div className="studio__grid studio__grid--two">
                  <KeyValueList data={comparison.left.config} />
                  <KeyValueList data={comparison.right.config} />
                </div>
              </details>
            </section>
          ) : null}
        </>
      ) : null}
    </StudioCard>
  )
}
