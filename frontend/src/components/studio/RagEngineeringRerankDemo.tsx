import { useRef, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'

import {
  deletePlaygroundDocument,
  deleteRagEngineeringRetrieval,
  getRagEngineeringRerankStrategies,
  readFileForUpload,
  rerankRagEngineeringCandidates,
  retrieveRagEngineeringCandidates,
  uploadPlaygroundDocument,
} from '../../api/playground'
import type {
  PlaygroundDocument,
  PlaygroundRerankResultPayload,
  PlaygroundRerankRetrievalPayload,
  PlaygroundRerankStrategiesResponse,
} from '../../api/playground'
import {
  documentDisplayFilename,
  documentStatusLabel,
  fileSizeLabel,
  fileTypeLabel,
  validateSelectedFiles,
} from '../../lib/rerankDocuments'
import type { SelectedUploadFile } from '../../lib/rerankDocuments'
import {
  DEFAULT_RERANK_STRATEGIES,
  findRerankStrategy,
} from '../../lib/rerankStrategies'
import { RerankComparison } from './RerankDemo'
import type { RerankComparisonInput, RerankStrategy } from './RerankDemo'
import RerankStrategyExplainer from './RerankStrategyExplainer'
import SelectedFilesList from './SelectedFilesList'
import { InlineError, StudioConfirmDialog } from './StudioUi'
import UploadedDocumentsList from './UploadedDocumentsList'
import { useStudioResource } from './useStudioResource'

const MODULE_ID = 'rag-engineering'
const DEFAULT_QUERY = 'If sync stops what should I do?'
const UPLOAD_ACCEPT = '.pdf,.docx,.txt,.md,.markdown,.html,.htm'
const DEMO_CHUNK_SIZE = 200
const DEMO_CHUNK_OVERLAP = 40

const STRATEGY_OPTIONS: Array<{ value: RerankStrategy; label: string }> = [
  { value: 'lexical', label: 'Lexical Reranking' },
  { value: 'cross_encoder', label: 'Cross-Encoder Reranking' },
  { value: 'llm', label: 'LLM Reranking' },
]

interface PendingFile extends SelectedUploadFile {
  file: File
}

function strategyLabel(value: string): string {
  return (
    STRATEGY_OPTIONS.find((item) => item.value === value)?.label ?? value
  )
}

function comparisonInput(
  retrieval: PlaygroundRerankRetrievalPayload,
  reranked: PlaygroundRerankResultPayload | null,
): RerankComparisonInput {
  return {
    available: true,
    rerank: {
      strategy: reranked?.strategy ?? 'lexical',
      fallback_used: reranked?.fallback_used ?? false,
      proxy: reranked?.proxy ?? false,
      initial_order_simulated: retrieval.initial_order_simulated,
      original_retrieval_order: retrieval.original_retrieval_order,
      before: retrieval.initial_results,
      after: reranked?.after ?? [],
    },
  }
}

export default function RagEngineeringRerankDemo() {
  const strategyResource = useStudioResource<PlaygroundRerankStrategiesResponse>(
    () => getRagEngineeringRerankStrategies(),
  )
  const strategyInfos =
    strategyResource.data?.strategies ?? DEFAULT_RERANK_STRATEGIES

  const [query, setQuery] = useState(DEFAULT_QUERY)
  const [strategy, setStrategy] = useState<RerankStrategy>('lexical')
  const [simulatePoorInitialRanking, setSimulatePoorInitialRanking] =
    useState(false)
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([])
  const [pendingErrors, setPendingErrors] = useState<Record<string, string>>({})
  const [documents, setDocuments] = useState<PlaygroundDocument[]>([])
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<string[]>([])
  const [uploading, setUploading] = useState(false)
  const [uploadingName, setUploadingName] = useState('')
  const [uploadError, setUploadError] = useState('')
  const [uploadNotice, setUploadNotice] = useState('')
  const [retrieving, setRetrieving] = useState(false)
  const [retrieval, setRetrieval] =
    useState<PlaygroundRerankRetrievalPayload | null>(null)
  const [retrievalError, setRetrievalError] = useState('')
  const [reranking, setReranking] = useState(false)
  const [reranked, setReranked] =
    useState<PlaygroundRerankResultPayload | null>(null)
  const [rerankError, setRerankError] = useState('')
  const [confirmAction, setConfirmAction] = useState<'' | 'clear' | 'reset'>('')
  const [clearing, setClearing] = useState(false)
  const [clearError, setClearError] = useState('')
  const requestRef = useRef(0)
  const pendingCounterRef = useRef(0)

  const selectedStrategy = findRerankStrategy(strategyInfos, strategy)

  function discardRetrieval(
    options: { keepRetrieval?: boolean } = {},
  ): void {
    requestRef.current += 1
    setReranked(null)
    setRerankError('')
    if (options.keepRetrieval) return
    const retrievalId = retrieval?.retrieval_id
    setRetrieval(null)
    setRetrievalError('')
    if (retrievalId) {
      void deleteRagEngineeringRetrieval(retrievalId).catch(() => {
        // The server also expires retrieval sessions automatically.
      })
    }
  }

  function selectionSummary(): string {
    if (!documents.length) return 'Using sample documents.'
    if (!selectedDocumentIds.length) return 'No uploaded documents selected.'
    return `Using ${selectedDocumentIds.length} of ${documents.length} uploaded document${documents.length === 1 ? '' : 's'} selected.`
  }

  function handleSelectFiles(event: ChangeEvent<HTMLInputElement>): void {
    const files = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!files.length) return
    setUploadError('')
    setUploadNotice('')
    const { accepted, errors } = validateSelectedFiles(
      files,
      pendingFiles.map((item) => item.name),
      documents,
    )
    const next = [...pendingFiles]
    for (const file of accepted) {
      pendingCounterRef.current += 1
      next.push({
        id: `pending-${pendingCounterRef.current}`,
        file,
        name: file.name,
        size: file.size,
        typeLabel: fileTypeLabel(file),
        sizeLabel: fileSizeLabel(file.size),
      })
    }
    setPendingFiles(next)
    setPendingErrors({})
    if (errors.length) {
      setUploadError(errors.join(' '))
    }
  }

  async function handleUploadFiles(): Promise<void> {
    if (uploading || retrieving || reranking || clearing) return
    if (!pendingFiles.length) {
      setUploadError('Select at least one file first.')
      return
    }
    setUploading(true)
    setUploadError('')
    setUploadNotice('')
    const nextDocuments = [...documents]
    const nextSelected = [...selectedDocumentIds]
    const failedFiles: PendingFile[] = []
    const failedErrors: Record<string, string> = {}
    const errors: string[] = []
    let uploadedCount = 0

    for (const pending of pendingFiles) {
      setUploadingName(pending.name)
      try {
        const content_base64 = await readFileForUpload(pending.file)
        const response = await uploadPlaygroundDocument(
          {
            filename: pending.name,
            content_base64,
            chunk_strategy: 'recursive',
            chunk_size: DEMO_CHUNK_SIZE,
            chunk_overlap: DEMO_CHUNK_OVERLAP,
          },
          MODULE_ID,
        )
        const uploaded = response.document
        const status = documentStatusLabel(uploaded)
        if (status === 'Failed' || (uploaded.chunk_count ?? 0) < 1) {
          const message =
            uploaded.error || 'Document could not be processed.'
          failedFiles.push(pending)
          failedErrors[pending.id] = message
          errors.push(`${pending.name}: ${message}`)
          continue
        }
        nextDocuments.unshift(uploaded)
        if (!nextSelected.includes(uploaded.id)) {
          nextSelected.push(uploaded.id)
        }
        uploadedCount += 1
      } catch (caught) {
        const message =
          caught instanceof Error
            ? caught.message
            : 'Unable to upload document.'
        failedFiles.push(pending)
        failedErrors[pending.id] = message
        errors.push(`${pending.name}: ${message}`)
      } finally {
        setUploadingName('')
      }
    }

    setDocuments(nextDocuments)
    setSelectedDocumentIds(Array.from(new Set(nextSelected)))
    setPendingFiles(failedFiles)
    setPendingErrors(failedErrors)
    if (uploadedCount > 0) {
      discardRetrieval()
      setUploadNotice(
        `${uploadedCount} document${uploadedCount === 1 ? '' : 's'} uploaded and ready.`,
      )
    }
    if (errors.length) {
      setUploadError(errors.join(' '))
    }
    setUploading(false)
  }

  function toggleDocument(documentId: string): void {
    discardRetrieval()
    setSelectedDocumentIds((previous) =>
      previous.includes(documentId)
        ? previous.filter((id) => id !== documentId)
        : [...previous, documentId],
    )
  }

  async function removeDocument(documentId: string): Promise<void> {
    setUploadError('')
    try {
      await deletePlaygroundDocument(documentId, MODULE_ID)
      setDocuments((previous) =>
        previous.filter((item) => item.id !== documentId),
      )
      setSelectedDocumentIds((previous) =>
        previous.filter((id) => id !== documentId),
      )
      setPendingErrors({})
      discardRetrieval()
    } catch (caught) {
      setUploadError(
        caught instanceof Error ? caught.message : 'Unable to remove document.',
      )
    }
  }

  async function cleanupUploadedDocuments(): Promise<string[]> {
    const snapshot = [...documents]
    const outcomes = await Promise.all(
      snapshot.map(async (document) => {
        try {
          await deletePlaygroundDocument(document.id, MODULE_ID)
          return { document, error: '' }
        } catch (caught) {
          return {
            document,
            error:
              caught instanceof Error
                ? caught.message
                : 'Unable to remove document.',
          }
        }
      }),
    )
    const remaining = outcomes
      .filter((item) => item.error)
      .map((item) => item.document)
    const errors = outcomes
      .filter((item) => item.error)
      .map(
        (item) => `${documentDisplayFilename(item.document)}: ${item.error}`,
      )
    setDocuments(remaining)
    setSelectedDocumentIds([])
    return errors
  }

  async function handleClearDocuments(): Promise<void> {
    setClearing(true)
    setClearError('')
    discardRetrieval()
    const errors = await cleanupUploadedDocuments()
    setPendingFiles([])
    setPendingErrors({})
    setUploadNotice('')
    setUploadError('')
    setUploading(false)
    setUploadingName('')
    setClearing(false)
    if (errors.length) {
      setClearError(errors.join(' '))
      return
    }
    setConfirmAction('')
  }

  async function handleResetDemo(): Promise<void> {
    setClearing(true)
    setClearError('')
    discardRetrieval()
    const errors = await cleanupUploadedDocuments()
    if (errors.length) {
      setClearError(errors.join(' '))
      setUploadError(errors.join(' '))
      setClearing(false)
      return
    }
    setQuery(DEFAULT_QUERY)
    setStrategy('lexical')
    setSimulatePoorInitialRanking(false)
    setPendingFiles([])
    setPendingErrors({})
    setSelectedDocumentIds([])
    setRetrieval(null)
    setReranked(null)
    setRetrievalError('')
    setRerankError('')
    setUploadError('')
    setUploadNotice('')
    setUploading(false)
    setUploadingName('')
    setRetrieving(false)
    setReranking(false)
    setClearing(false)
    setConfirmAction('')
  }

  async function handleRetrieve(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (retrieving || reranking || uploading || clearing) return
    const cleaned = query.trim()
    if (!cleaned) {
      setRetrievalError('Enter a search query.')
      return
    }
    if (documents.length > 0 && selectedDocumentIds.length === 0) {
      setRetrievalError(
        'Select at least one uploaded document, or clear documents to use the sample documents.',
      )
      return
    }
    const previousRetrievalId = retrieval?.retrieval_id
    if (previousRetrievalId) {
      void deleteRagEngineeringRetrieval(previousRetrievalId).catch(() => {
        // The server also expires retrieval sessions automatically.
      })
    }
    const requestId = requestRef.current + 1
    requestRef.current = requestId
    setRetrieving(true)
    setRetrievalError('')
    setRerankError('')
    setRetrieval(null)
    setReranked(null)
    try {
      const response = await retrieveRagEngineeringCandidates({
        config: {
          query: cleaned,
          document_ids: selectedDocumentIds,
          rerank_strategy: strategy,
          simulate_poor_initial_ranking: simulatePoorInitialRanking,
          strategy: 'dense_baseline',
          top_k: 5,
          chunk_strategy: 'recursive',
          chunk_size: DEMO_CHUNK_SIZE,
          chunk_overlap: DEMO_CHUNK_OVERLAP,
          compare_chunking: false,
          evaluate_gold: false,
          compare_strategy: 'none',
          dataset_id: '',
        },
      })
      if (requestRef.current !== requestId) return
      setRetrieval(response.retrieval)
    } catch (caught) {
      if (requestRef.current !== requestId) return
      setRetrievalError(
        caught instanceof Error ? caught.message : 'Search failed.',
      )
    } finally {
      if (requestRef.current === requestId) setRetrieving(false)
    }
  }

  async function handleRunReranking(): Promise<void> {
    if (!retrieval || retrieving || reranking) return
    if (!selectedStrategy.available) {
      const details = [
        ...selectedStrategy.missing,
        ...selectedStrategy.setup_instructions,
      ].join(' ')
      setRerankError(
        `${selectedStrategy.label} is not configured.${details ? ` ${details}` : ''}`,
      )
      return
    }
    const requestId = requestRef.current + 1
    requestRef.current = requestId
    setReranking(true)
    setRerankError('')
    setReranked(null)
    try {
      const response = await rerankRagEngineeringCandidates({
        retrieval_id: retrieval.retrieval_id,
        rerank_strategy: strategy,
      })
      if (requestRef.current !== requestId) return
      setReranked(response.rerank)
    } catch (caught) {
      if (requestRef.current !== requestId) return
      setRerankError(
        caught instanceof Error ? caught.message : 'Reranking failed.',
      )
    } finally {
      if (requestRef.current === requestId) setReranking(false)
    }
  }

  const busy = uploading || retrieving || reranking || clearing
  const confirmOpen = confirmAction !== ''
  const showResults = retrieving || Boolean(retrieval)

  return (
    <div className="rerank-engineering">
      <header className="rerank-engineering__header">
        <p className="learn-kicker">Reranking</p>
        <h2>Reranking Demo</h2>
        <p className="rerank-engineering__explanation">
          Reranking reorders retrieved documents based on their relevance to your
          query.
        </p>
      </header>

      <section
        className="learn-panel rerank-engineering__panel"
        aria-labelledby="rerank-engineering-configure-title"
      >
        <header className="learn-panel__head">
          <span className="learn-step-badge">1</span>
          <div>
            <h3 id="rerank-engineering-configure-title">Configure</h3>
          </div>
        </header>
        <form
          className="studio__form rerank-engineering__form"
          onSubmit={(event) => void handleRetrieve(event)}
        >
          <div className="rerank-engineering__fields">
            <label
              className="studio__field rerank-engineering__query"
              htmlFor="rerank-engineering-query"
            >
              <span>Search query</span>
              <input
                id="rerank-engineering-query"
                type="text"
                value={query}
                maxLength={2000}
                disabled={busy}
                onChange={(event) => {
                  discardRetrieval()
                  setQuery(event.target.value)
                }}
                placeholder="What do you want to find?"
              />
            </label>

            <label
              className="studio__field rerank-engineering__strategy"
              htmlFor="rerank-engineering-strategy"
            >
              <span>Reranking strategy</span>
              <select
                id="rerank-engineering-strategy"
                value={strategy}
                disabled={busy}
                onChange={(event) => {
                  setStrategy(event.target.value as RerankStrategy)
                  setReranked(null)
                  setRerankError('')
                }}
              >
                {strategyInfos.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <RerankStrategyExplainer
            strategy={selectedStrategy}
            loading={strategyResource.busy}
          />
          {strategyResource.error ? (
            <InlineError message={strategyResource.error} />
          ) : null}

          <label
            className="rerank-engineering__simulate"
            htmlFor="rerank-engineering-simulate"
          >
            <input
              id="rerank-engineering-simulate"
              type="checkbox"
              checked={simulatePoorInitialRanking}
              disabled={busy}
              onChange={(event) => {
                discardRetrieval()
                setSimulatePoorInitialRanking(event.target.checked)
              }}
            />
            <span>
              <strong>Simulate Poor Initial Ranking</strong>
              <small>
                Intentionally disrupt the initial result order to demonstrate how
                reranking improves relevance.
              </small>
            </span>
          </label>

          <div className="rerank-engineering__upload">
            <div className="rerank-engineering__upload-row">
              <label
                className="studio__field rerank-engineering__upload-field"
                htmlFor="rerank-engineering-upload"
              >
                <span>Select documents (optional)</span>
                <input
                  id="rerank-engineering-upload"
                  type="file"
                  accept={UPLOAD_ACCEPT}
                  multiple
                  disabled={busy}
                  onChange={handleSelectFiles}
                />
              </label>
              <button
                type="button"
                className="studio__button rerank-engineering__upload-button"
                disabled={!pendingFiles.length || busy}
                onClick={() => void handleUploadFiles()}
              >
                {uploading ? 'Uploading…' : 'Upload Files'}
              </button>
            </div>
            <p className="rerank-engineering__source">{selectionSummary()}</p>
          </div>

          <SelectedFilesList
            files={pendingFiles}
            uploadingName={uploadingName}
            errors={pendingErrors}
          />

          {uploadNotice ? (
            <p className="rerank-engineering__notice" role="status">
              <strong>Uploaded:</strong> {uploadNotice}
            </p>
          ) : null}
          {uploadError ? (
            <div className="rerank-engineering__upload-error" role="alert">
              <strong>Failed:</strong> {uploadError}
            </div>
          ) : null}

          <UploadedDocumentsList
            documents={documents}
            selectedIds={selectedDocumentIds}
            busy={busy}
            canClear={documents.length > 0 || pendingFiles.length > 0}
            onToggle={toggleDocument}
            onRemove={(documentId) => void removeDocument(documentId)}
            onClear={() => {
              setClearError('')
              setConfirmAction('clear')
            }}
            onReset={() => {
              setClearError('')
              setConfirmAction('reset')
            }}
          />

          {retrievalError ? <InlineError message={retrievalError} /> : null}

          <div className="rerank-engineering__actions">
            <button
              type="submit"
              className="studio__button rerank-engineering__run"
              disabled={busy}
            >
              {retrieving ? 'Searching…' : 'Search'}
            </button>
          </div>
        </form>
      </section>

      {showResults ? (
        <section
          className="learn-panel rerank-engineering__panel"
          aria-labelledby="rerank-engineering-results-title"
        >
          <header className="learn-panel__head">
            <span className="learn-step-badge">2</span>
            <div>
              <h3 id="rerank-engineering-results-title">Results</h3>
            </div>
          </header>

          {retrieving ? (
            <div className="studio__loading" role="status">
              <span className="spinner" aria-hidden="true" />
              Searching…
            </div>
          ) : retrieval ? (
            <>
              <RerankComparison
                result={comparisonInput(retrieval, reranked)}
                beforeTitle="Initial Retrieval Results"
                afterTitle="After Reranking"
                showAfter={Boolean(reranked)}
                heading={reranked ? 'Results Comparison' : ''}
              />
              <div className="rerank-engineering__rerank-action">
                <button
                  type="button"
                  className="studio__button rerank-engineering__run"
                  disabled={
                    retrieving ||
                    reranking ||
                    !selectedStrategy.available
                  }
                  onClick={() => void handleRunReranking()}
                >
                  {reranking ? 'Running…' : 'Run Reranking'}
                </button>
                {reranked ? (
                  <span className="rerank-engineering__strategy-run">
                    Strategy: {strategyLabel(reranked.strategy)}
                  </span>
                ) : null}
              </div>
              {reranking ? (
                <div className="studio__loading" role="status">
                  <span className="spinner" aria-hidden="true" />
                  Running reranking…
                </div>
              ) : null}
              {rerankError ? <InlineError message={rerankError} /> : null}
            </>
          ) : null}
        </section>
      ) : null}

      <StudioConfirmDialog
        open={confirmOpen}
        title={
          confirmAction === 'reset'
            ? 'Reset the reranking demo?'
            : 'Clear uploaded documents?'
        }
        description={
          confirmAction === 'reset'
            ? 'This clears the current query, selected files, uploaded documents, selections, and results, and restores the default settings. Only documents uploaded in this demo session are removed.'
            : 'This removes the selected files and documents uploaded in this demo session and clears the current selection and results. Documents in other Studio modules or belonging to other callers are not affected.'
        }
        confirmLabel={
          confirmAction === 'reset' ? 'Reset Demo' : 'Clear Documents'
        }
        busyLabel={confirmAction === 'reset' ? 'Resetting…' : 'Clearing…'}
        busy={clearing}
        error={clearError}
        onCancel={() => {
          if (!clearing) {
            setClearError('')
            setConfirmAction('')
          }
        }}
        onConfirm={() =>
          void (confirmAction === 'reset'
            ? handleResetDemo()
            : handleClearDocuments())
        }
      />
    </div>
  )
}
