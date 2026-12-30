import { useEffect, useState } from 'react'
import type { ChangeEvent } from 'react'

import { runQueryTransformation } from '../../api/playground'
import type {
  PlaygroundTraceStep,
  QueryTransformationResult,
} from '../../api/playground'
import { QUERY_TRANSFORMATION_SAMPLES } from '../../lib/queryTransformationSamples'
import { InlineError } from './StudioUi'
import QueryTransformationResultView from './QueryTransformationResultView'
import SessionDocumentUpload from './SessionDocumentUpload'

const REVEAL_INTERVAL_MS = 550
const DEFAULT_SAMPLE = QUERY_TRANSFORMATION_SAMPLES[0]

export default function QueryTransformationPlayground() {
  const [query, setQuery] = useState(DEFAULT_SAMPLE.query)
  const [sampleId, setSampleId] = useState(DEFAULT_SAMPLE.id)
  const [autoRun, setAutoRun] = useState(true)
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState('')
  const [result, setResult] = useState<QueryTransformationResult | null>(null)
  const [runTrace, setRunTrace] = useState<PlaygroundTraceStep[]>([])
  const [runWarnings, setRunWarnings] = useState<string[]>([])
  const [revealedCount, setRevealedCount] = useState(0)
  const [activeStageId, setActiveStageId] = useState('')
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<string[]>([])

  function clearResult(): void {
    setResult(null)
    setRunTrace([])
    setRunWarnings([])
    setRevealedCount(0)
    setActiveStageId('')
    setRunError('')
  }

  useEffect(() => {
    if (!result || !autoRun) return
    const stages = result.pipeline?.stages ?? []
    if (revealedCount >= stages.length) return
    const timer = window.setTimeout(() => {
      const next = Math.min(stages.length, revealedCount + 1)
      setRevealedCount(next)
      setActiveStageId(stages[next - 1]?.id ?? '')
    }, REVEAL_INTERVAL_MS)
    return () => window.clearTimeout(timer)
  }, [result, autoRun, revealedCount])

  function handleSampleChange(event: ChangeEvent<HTMLSelectElement>): void {
    const nextId = event.target.value
    setSampleId(nextId)
    const sample = QUERY_TRANSFORMATION_SAMPLES.find(
      (item) => item.id === nextId,
    )
    if (sample) {
      setQuery(sample.query)
      clearResult()
    }
  }

  function handleQueryChange(event: ChangeEvent<HTMLTextAreaElement>): void {
    setQuery(event.target.value)
    setSampleId('')
    clearResult()
  }

  function revealNextStage(): void {
    if (!result) return
    const stages = result.pipeline?.stages ?? []
    const next = Math.min(stages.length, revealedCount + 1)
    setRevealedCount(next)
    setActiveStageId(stages[next - 1]?.id ?? '')
  }

  async function handleRun(): Promise<void> {
    if (running) return
    const cleaned = query.trim()
    if (!cleaned) {
      setRunError('Enter a query to run the transformation pipeline.')
      return
    }
    setRunning(true)
    clearResult()
    try {
      const response = await runQueryTransformation({
        query: cleaned,
        document_ids: selectedDocumentIds,
      })
      const run = response.run
      if (run.status !== 'succeeded' || !run.result) {
        setRunError(run.error || 'Query transformation failed.')
        return
      }
      const payload = run.result.result as unknown as QueryTransformationResult
      if (!payload?.pipeline?.stages?.length) {
        setRunError('The backend did not return transformation stages.')
        return
      }
      setResult(payload)
      setRunTrace(run.result.trace ?? [])
      setRunWarnings(run.result.debug?.warnings ?? [])
      setRevealedCount(1)
      setActiveStageId(payload.pipeline.stages[0].id)
    } catch (caught) {
      setRunError(
        caught instanceof Error
          ? caught.message
          : 'Query transformation failed.',
      )
    } finally {
      setRunning(false)
    }
  }

  function handleReset(): void {
    setQuery(DEFAULT_SAMPLE.query)
    setSampleId(DEFAULT_SAMPLE.id)
    setAutoRun(true)
    setRunning(false)
    clearResult()
  }

  return (
    <div className="qt-playground">
      <header className="qt-playground__header">
        <p className="learn-kicker">NEXUS Studio</p>
        <h2>Query Transformation Playground</h2>
        <p className="qt-playground__subtitle">
          Watch a real query move through analysis, rewriting, decomposition,
          agent planning, per-subquery retrieval, aggregation, and final output.
        </p>
      </header>

      <section
        className="learn-panel qt-input-panel"
        aria-label="Query input"
      >
        <label className="studio__field" htmlFor="qt-query">
          <span>User query</span>
          <textarea
            id="qt-query"
            rows={3}
            value={query}
            maxLength={4000}
            disabled={running}
            placeholder="Type a natural-language query…"
            onChange={handleQueryChange}
          />
        </label>
        <div className="qt-input-panel__row">
          <label
            className="studio__field qt-sample-field"
            htmlFor="qt-sample-query"
          >
            <span>Sample queries</span>
            <select
              id="qt-sample-query"
              value={sampleId}
              disabled={running}
              onChange={handleSampleChange}
            >
              <option value="">Custom query</option>
              {QUERY_TRANSFORMATION_SAMPLES.map((sample) => (
                <option key={sample.id} value={sample.id}>
                  {sample.label}
                </option>
              ))}
            </select>
          </label>
          <label className="qt-auto-toggle" htmlFor="qt-auto-run">
            <input
              id="qt-auto-run"
              type="checkbox"
              checked={autoRun}
              disabled={running}
              onChange={(event) => setAutoRun(event.target.checked)}
            />
            <span>Auto-run stages</span>
          </label>
        </div>
        <SessionDocumentUpload
          moduleId="query-transformation"
          title="Query Transformation documents"
          onChange={(_documents, selectedIds) => {
            setSelectedDocumentIds(selectedIds)
            clearResult()
          }}
        />
        <div className="qt-input-panel__actions">
          <button
            type="button"
            className="studio__button qt-run-button"
            disabled={running}
            onClick={() => void handleRun()}
          >
            {running ? 'Running…' : 'Run Query Transformation'}
          </button>
          <button
            type="button"
            className="studio__button studio__button--ghost"
            disabled={running}
            onClick={handleReset}
          >
            Reset
          </button>
        </div>
        {running ? (
          <div className="studio__loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Executing query transformation pipeline…
          </div>
        ) : null}
        {runError ? <InlineError message={runError} /> : null}
        {!result && !running && !runError ? (
          <p className="qt-muted">
            Enter a query or choose a sample, then run to inspect every stage.
          </p>
        ) : null}
      </section>

      {result ? (
        <QueryTransformationResultView
          result={result}
          trace={runTrace}
          warnings={runWarnings}
          revealedCount={revealedCount}
          activeStageId={activeStageId}
          autoRun={autoRun}
          onSelectStage={setActiveStageId}
          onRevealNext={revealNextStage}
        />
      ) : null}
    </div>
  )
}