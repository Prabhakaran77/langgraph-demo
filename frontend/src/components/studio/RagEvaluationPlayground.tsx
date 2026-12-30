import { useEffect, useState } from 'react'

import {
  listPlaygroundDatasets,
  runRagEvaluation,
} from '../../api/playground'
import type {
  PlaygroundDataset,
  PlaygroundDocument,
  PlaygroundTraceStep,
  RagEvaluationBenchmark,
  RagEvaluationResult,
} from '../../api/playground'
import {
  DEFAULT_RAG_EVALUATION_SAMPLE,
  RAG_EVALUATION_SAMPLES,
} from '../../lib/ragEvaluationSamples'
import RagEvaluationResultView from './RagEvaluationResultView'
import SessionDocumentUpload from './SessionDocumentUpload'
import { InlineError } from './StudioUi'
import { useStudioResource } from './useStudioResource'

const REVEAL_INTERVAL_MS = 500

const DEFAULT_SAMPLE = DEFAULT_RAG_EVALUATION_SAMPLE

export default function RagEvaluationPlayground() {
  const datasetsResource = useStudioResource<{
    datasets: PlaygroundDataset[]
  }>(() => listPlaygroundDatasets('rag-evaluation'))
  const savedDatasets = datasetsResource.data?.datasets ?? []
  const [uploadedDocuments, setUploadedDocuments] = useState<PlaygroundDocument[]>(
    [],
  )

  const [mode, setMode] = useState<'single' | 'benchmark'>('single')
  const [sampleId, setSampleId] = useState(DEFAULT_SAMPLE.id)
  const [query, setQuery] = useState(DEFAULT_SAMPLE.query)
  const [expectedDocuments, setExpectedDocuments] = useState(
    DEFAULT_SAMPLE.expectedDocuments.join('\n'),
  )
  const [expectedDocumentIds, setExpectedDocumentIds] = useState<string[]>([])
  const [topK, setTopK] = useState('3')
  const [knowledgeSource, setKnowledgeSource] = useState<'sample' | 'uploaded'>(
    'sample',
  )
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<string[]>([])
  const [benchmarkSource, setBenchmarkSource] = useState<'sample' | 'saved'>(
    'sample',
  )
  const [selectedDatasetId, setSelectedDatasetId] = useState('')
  const [autoRun, setAutoRun] = useState(true)

  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState('')
  const [result, setResult] = useState<RagEvaluationResult | null>(null)
  const [trace, setTrace] = useState<PlaygroundTraceStep[]>([])
  const [warnings, setWarnings] = useState<string[]>([])
  const [revealedCount, setRevealedCount] = useState(0)
  const [activeStageId, setActiveStageId] = useState('')
  const [lastBenchmark, setLastBenchmark] =
    useState<RagEvaluationBenchmark | null>(null)
  const [previousBenchmark, setPreviousBenchmark] =
    useState<RagEvaluationBenchmark | null>(null)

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

  function clearResult(): void {
    setResult(null)
    setTrace([])
    setWarnings([])
    setRevealedCount(0)
    setActiveStageId('')
    setRunError('')
  }

  function handleSampleChange(sampleIdValue: string): void {
    setSampleId(sampleIdValue)
    const sample = RAG_EVALUATION_SAMPLES.find(
      (item) => item.id === sampleIdValue,
    )
    if (sample) {
      setQuery(sample.query)
      setExpectedDocuments(sample.expectedDocuments.join('\n'))
      setExpectedDocumentIds([])
      clearResult()
    }
  }

  function handleModeChange(nextMode: 'single' | 'benchmark'): void {
    setMode(nextMode)
    clearResult()
  }

  function revealNextStage(): void {
    if (!result) return
    const stages = result.pipeline?.stages ?? []
    const next = Math.min(stages.length, revealedCount + 1)
    setRevealedCount(next)
    setActiveStageId(stages[next - 1]?.id ?? '')
  }

  function handleKnowledgeSourceChange(next: 'sample' | 'uploaded'): void {
    setKnowledgeSource(next)
    if (next === 'uploaded') {
      setExpectedDocuments('')
      setExpectedDocumentIds([])
      if (!selectedDocumentIds.length && uploadedDocuments.length) {
        setSelectedDocumentIds(
          uploadedDocuments.map((document) => document.id),
        )
      }
    } else {
      setExpectedDocumentIds([])
      const sample = RAG_EVALUATION_SAMPLES.find(
        (item) => item.id === sampleId,
      )
      setExpectedDocuments(
        (sample ?? DEFAULT_SAMPLE).expectedDocuments.join('\n'),
      )
    }
    clearResult()
  }

  async function handleRun(): Promise<void> {
    if (running) return
    const parsedTopK = Math.max(1, Math.min(10, Number(topK) || 3))
    if (mode === 'single' && !query.trim()) {
      setRunError('Enter a query to evaluate.')
      return
    }
    if (knowledgeSource === 'uploaded' && selectedDocumentIds.length === 0) {
      setRunError(
        'Select at least one uploaded document, or use the built-in sample knowledge base.',
      )
      return
    }
    if (
      mode === 'benchmark' &&
      benchmarkSource === 'saved' &&
      !selectedDatasetId
    ) {
      setRunError('Select a saved benchmark dataset.')
      return
    }
    setRunning(true)
    clearResult()
    try {
      const response = await runRagEvaluation({
        mode,
        top_k: parsedTopK,
        document_ids:
          knowledgeSource === 'uploaded' ? selectedDocumentIds : [],
        dataset_id:
          mode === 'benchmark' && benchmarkSource === 'saved'
            ? selectedDatasetId
            : '',
        query: mode === 'single' ? query.trim() : undefined,
        expected_documents:
          mode === 'single' ? expectedDocuments.trim() : undefined,
        expected_document_ids:
          mode === 'single' && knowledgeSource === 'uploaded'
            ? expectedDocumentIds
            : [],
      })
      const run = response.run
      if (run.status !== 'succeeded' || !run.result) {
        setRunError(run.error || 'RAG evaluation failed.')
        return
      }
      const payload = run.result.result as unknown as RagEvaluationResult
      if (!payload?.pipeline?.stages?.length) {
        setRunError('The backend did not return evaluation stages.')
        return
      }
      if (payload.mode === 'benchmark' && payload.benchmark) {
        setPreviousBenchmark(lastBenchmark)
        setLastBenchmark(payload.benchmark)
      }
      setResult(payload)
      setTrace(run.result.trace ?? [])
      setWarnings(run.result.debug?.warnings ?? [])
      setRevealedCount(1)
      setActiveStageId(payload.pipeline.stages[0].id)
    } catch (caught) {
      setRunError(
        caught instanceof Error ? caught.message : 'RAG evaluation failed.',
      )
    } finally {
      setRunning(false)
    }
  }

  function handleReset(): void {
    setMode('single')
    setSampleId(DEFAULT_SAMPLE.id)
    setQuery(DEFAULT_SAMPLE.query)
    setExpectedDocuments(DEFAULT_SAMPLE.expectedDocuments.join('\n'))
    setExpectedDocumentIds([])
    setTopK('3')
    setKnowledgeSource('sample')
    setSelectedDocumentIds([])
    setBenchmarkSource('sample')
    setSelectedDatasetId('')
    setAutoRun(true)
    setRunning(false)
    setLastBenchmark(null)
    setPreviousBenchmark(null)
    clearResult()
  }

  return (
    <div className="rag-eval">
      <header className="rag-eval__header">
        <p className="learn-kicker">NEXUS Studio</p>
        <h2>RAG Evaluation Playground</h2>
        <p className="rag-eval__subtitle">
          Measure whether retrieval finds the right documents with Recall@K,
          MRR, and nDCG.
        </p>
      </header>

      <section className="learn-panel rag-eval__input-panel" aria-label="Evaluation input">
        <div
          className="rag-eval__mode-tabs"
          role="tablist"
          aria-label="Evaluation mode"
        >
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'single'}
            className={
              mode === 'single'
                ? 'rag-eval__mode-tab rag-eval__mode-tab--active'
                : 'rag-eval__mode-tab'
            }
            disabled={running}
            onClick={() => handleModeChange('single')}
          >
            Single Query
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'benchmark'}
            className={
              mode === 'benchmark'
                ? 'rag-eval__mode-tab rag-eval__mode-tab--active'
                : 'rag-eval__mode-tab'
            }
            disabled={running}
            onClick={() => handleModeChange('benchmark')}
          >
            Benchmark
          </button>
        </div>

        {mode === 'single' ? (
          <>
            <label className="studio__field" htmlFor="rag-eval-query">
              <span>Query</span>
              <textarea
                id="rag-eval-query"
                rows={2}
                value={query}
                maxLength={4000}
                disabled={running}
                onChange={(event) => {
                  setSampleId('')
                  setQuery(event.target.value)
                  clearResult()
                }}
              />
            </label>
            <div className="rag-eval__row">
              <label className="studio__field" htmlFor="rag-eval-sample">
                <span>Sample queries</span>
                <select
                  id="rag-eval-sample"
                  value={sampleId}
                  disabled={running}
                  onChange={(event) => handleSampleChange(event.target.value)}
                >
                  <option value="">Custom query</option>
                  {RAG_EVALUATION_SAMPLES.map((sample) => (
                    <option key={sample.id} value={sample.id}>
                      {sample.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="studio__field" htmlFor="rag-eval-expected">
                <span>
                  {knowledgeSource === 'uploaded'
                    ? 'Additional expected names (optional)'
                    : 'Expected relevant documents (Gold Set)'}
                </span>
                <textarea
                  id="rag-eval-expected"
                  rows={3}
                  value={expectedDocuments}
                  maxLength={4000}
                  disabled={running}
                  onChange={(event) => {
                    setExpectedDocuments(event.target.value)
                    clearResult()
                  }}
                  placeholder="One document title per line"
                />
              </label>
            </div>
          </>
        ) : (
          <div className="rag-eval__row">
            <label className="studio__field" htmlFor="rag-eval-benchmark-source">
              <span>Evaluation dataset</span>
              <select
                id="rag-eval-benchmark-source"
                value={benchmarkSource}
                disabled={running}
                onChange={(event) => {
                  setBenchmarkSource(
                    event.target.value as 'sample' | 'saved',
                  )
                  clearResult()
                }}
              >
                <option value="sample">
                  Built-in benchmark dataset (4 queries)
                </option>
                <option value="saved">My saved dataset</option>
              </select>
            </label>
            {benchmarkSource === 'saved' ? (
              <label className="studio__field" htmlFor="rag-eval-dataset">
                <span>Saved dataset</span>
                <select
                  id="rag-eval-dataset"
                  value={selectedDatasetId}
                  disabled={running}
                  onChange={(event) => {
                    setSelectedDatasetId(event.target.value)
                    clearResult()
                  }}
                >
                  <option value="">Select a dataset…</option>
                  {savedDatasets.map((dataset) => (
                    <option key={dataset.id} value={dataset.id}>
                      {dataset.name} ({dataset.item_count ?? dataset.items?.length ?? 0} case(s))
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <p className="rag-eval__muted rag-eval__dataset-note">
                The built-in benchmark evaluates four generic retrieval
                questions and averages their metrics.
              </p>
            )}
          </div>
        )}

        <div className="rag-eval__row">
          <label className="studio__field" htmlFor="rag-eval-kb">
            <span>Knowledge base</span>
            <select
              id="rag-eval-kb"
              value={knowledgeSource}
              disabled={running}
              onChange={(event) =>
                handleKnowledgeSourceChange(
                  event.target.value as 'sample' | 'uploaded',
                )
              }
            >
              <option value="sample">
                Built-in sample knowledge base (5 documents)
              </option>
              <option value="uploaded">
                My uploaded documents ({uploadedDocuments.length})
              </option>
            </select>
          </label>
          <label className="studio__field studio__field--narrow" htmlFor="rag-eval-top-k">
            <span>Top-K results</span>
            <input
              id="rag-eval-top-k"
              type="number"
              min={1}
              max={10}
              value={topK}
              disabled={running}
              onChange={(event) => {
                setTopK(event.target.value)
                clearResult()
              }}
            />
          </label>
        </div>

        <SessionDocumentUpload
          moduleId="rag-evaluation"
          title="RAG Evaluation documents"
          onChange={(nextDocuments, nextSelectedIds) => {
            setUploadedDocuments(nextDocuments)
            setSelectedDocumentIds(nextSelectedIds)
            setExpectedDocumentIds((previous) =>
              previous.filter((id) =>
                nextDocuments.some((document) => document.id === id),
              ),
            )
            clearResult()
          }}
        />
        {knowledgeSource === 'uploaded' ? (
          <div
            className="rag-eval__gold-picker"
            role="group"
            aria-label="Expected relevant uploaded documents"
          >
            <div className="rag-eval__gold-picker-head">
              <strong>Expected relevant documents (Gold Set)</strong>
              <span className="rag-eval__muted">
                {expectedDocumentIds.length} selected
              </span>
            </div>
            {uploadedDocuments.length ? (
              <div className="rag-eval__gold-options">
                {uploadedDocuments.map((document) => {
                  const checked = expectedDocumentIds.includes(document.id)
                  return (
                    <label
                      key={document.id}
                      className={
                        checked
                          ? 'rag-eval__gold-option rag-eval__gold-option--selected'
                          : 'rag-eval__gold-option'
                      }
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={running}
                        onChange={() => {
                          setExpectedDocumentIds((previous) =>
                            checked
                              ? previous.filter((id) => id !== document.id)
                              : [...previous, document.id],
                          )
                          clearResult()
                        }}
                      />
                      <span>
                        <strong>
                          {document.filename || document.title || 'Unnamed document'}
                        </strong>
                        {document.title &&
                        document.title !== document.filename ? (
                          <small>{document.title}</small>
                        ) : null}
                      </span>
                    </label>
                  )
                })}
              </div>
            ) : (
              <p className="rag-eval__muted">
                Upload a document above, then select it here as an expected
                relevant document.
</p>
            )}
          </div>
        ) : null}
        {knowledgeSource === 'sample' ? (
          <p className="rag-eval__muted">
            Using the independent sample knowledge base.
Switch to “My
            uploaded documents” to evaluate your uploaded documents.
</p>
        ) : null}

        <div className="rag-eval__controls-row">
          <label className="rag-eval__auto-toggle" htmlFor="rag-eval-auto-run">
            <input
              id="rag-eval-auto-run"
              type="checkbox"
              checked={autoRun}
              disabled={running}
              onChange={(event) => setAutoRun(event.target.checked)}
            />
            <span>Auto-run stages</span>
          </label>
          <div className="rag-eval__actions">
            <button
              type="button"
              className="studio__button rag-eval__run-button"
              disabled={running}
              onClick={() => void handleRun()}
            >
              {running
                ? 'Running…'
                : mode === 'benchmark'
                  ? 'Run Benchmark'
                  : 'Run Evaluation'}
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
        </div>

        {running ? (
          <div className="studio__loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Running retrieval evaluation…
          </div>
        ) : null}
        {runError ? <InlineError message={runError} /> : null}
      </section>

      {result ? (
        <RagEvaluationResultView
          result={result}
          trace={trace}
          warnings={warnings}
          revealedCount={revealedCount}
          activeStageId={activeStageId}
          autoRun={autoRun}
          previousBenchmark={previousBenchmark}
          onSelectStage={setActiveStageId}
          onRevealNext={revealNextStage}
        />
      ) : null}
    </div>
  )
}
