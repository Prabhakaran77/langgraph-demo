import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import {
  clearStudioRagSession,
  getStudioRag,
  getStudioVectorStore,
  uploadStudioDocument,
  uploadStudioDocuments,
} from '../../api/studio'
import type {
  StudioChunkingRun,
  StudioEmbeddingCompare,
  StudioEmbeddingGenerateResponse,
  StudioRagOverview,
  StudioUploadBatchItem,
  StudioUploadBatchResponse,
  StudioUploadDocument,
  StudioUploadRequestItem,
  StudioUploadResponse,
  StudioVectorStore,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import { VISUAL_LEARNING_ENABLED } from '../../lib/features'
import { asRecord, formatBytes, formatNumber, humanizeKey } from '../../lib/studio'
import { readStageState, writeStageState } from '../../lib/stageState'
import {
  EmptyState,
  InlineError,
  StudioConfirmDialog,
  StudioPill,
  StudioViewHeader,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'
import ChunkingPlayground from './ChunkingPlayground'
import EmbeddingLab from './EmbeddingLab'
import RagDocumentInspector from './RagDocumentInspector'
import RagExperimentsStage from './RagExperimentsStage'
import RetrievalLab from './RetrievalLab'
import VectorStoreLab from './VectorStoreLab'
import RagPipelineConcept from './learning/RagPipelineConcept'
import { fallbackRagStage, resolveRagStages } from './ragStages'
import type { RagStageId, RagStageStatus } from './ragStages'

const MAX_FOLDER_FILES = 20

const UPLOAD_STAGE_LABELS: Record<string, string> = {
  received: 'Received',
  parsed: 'Parsed',
  chunked: 'Chunked',
  stored: 'Saved',
  embedded: 'Embedded',
  indexed: 'Indexed',
}

function friendlyUploadStage(stage: string): string {
  return UPLOAD_STAGE_LABELS[stage] ?? humanizeKey(stage || 'Upload')
}

function readFileBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('Unable to read the selected file.'))
    reader.onload = () => {
      const result = String(reader.result || '')
      const comma = result.indexOf(',')
      resolve(comma >= 0 ? result.slice(comma + 1) : result)
    }
    reader.readAsDataURL(file)
  })
}

function documentKey(document: StudioUploadDocument): string {
  return document.document_id || document.id
}

function batchItemToDocument(
  item: StudioUploadBatchItem,
): StudioUploadDocument | null {
  const id = item.document_id
  if (!id) return null
  return {
    id,
    document_id: id,
    filename: item.filename,
    title: item.title || item.filename,
    source_type: '',
    version: '',
    tenant_id: '',
    acl_tags: [],
    tags: [],
    synthetic: true,
    language: '',
    checksum: '',
    size_bytes: item.size_bytes ?? null,
    uploaded_at: '',
    block_count: 0,
    extracted_chars: item.extracted_chars,
    extracted_token_estimate: item.extracted_token_estimate,
    chunk_count: item.chunk_count ?? 0,
    token_estimate: 0,
    page_count: item.page_count,
    lifecycle: item.lifecycle,
    embedding: item.embedding,
    indexing: item.indexing,
    durations: item.durations,
    process_local: true,
  }
}

function stageStatusLabel(status: RagStageStatus): string {
  if (status === 'current') return 'Current'
  if (status === 'completed') return 'Completed'
  if (status === 'available') return 'Available'
  return 'Waiting'
}

interface RagWorkspaceProps {
  overview: StudioRagOverview
  vectorStore: StudioVectorStore | null
  vectorBusy: boolean
  vectorError: string
  onRefreshVector: () => void
  initialStage?: RagStageId
}

function RagWorkspace({
  overview,
  vectorStore,
  vectorBusy,
  vectorError,
  onRefreshVector,
  initialStage,
}: RagWorkspaceProps) {
  const [activeStage, setActiveStage] = useState<RagStageId>(() => {
    const saved = readStageState<{ stage?: RagStageId }>('rag-studio:nav')
    return saved?.stage ?? initialStage ?? 'upload'
  })
  const [selectedDocumentId, setSelectedDocumentId] = useState(() => {
    const saved = readStageState<{ documentId?: string }>('rag-studio:nav')
    return saved?.documentId ?? ''
  })
  const [uploadFilename, setUploadFilename] = useState('')
  const [uploadContent, setUploadContent] = useState('')
  const [uploadQueue, setUploadQueue] = useState<File[]>([])
  const [uploadBusy, setUploadBusy] = useState(false)
  const [uploadError, setUploadError] = useState('')
  const [uploadResult, setUploadResult] = useState<StudioUploadResponse | null>(
    null,
  )
  const [uploadBatch, setUploadBatch] = useState<StudioUploadBatchResponse | null>(
    null,
  )
  const [sessionUploads, setSessionUploads] = useState<StudioUploadDocument[]>([])
  const [uploadPatches, setUploadPatches] = useState<
    Record<string, Partial<StudioUploadDocument>>
  >({})
  const [chunkingDirty, setChunkingDirty] = useState(false)
  const [embeddingDirty, setEmbeddingDirty] = useState(false)
  const [chunkRevision, setChunkRevision] = useState(0)
  const [retrievalHasResult, setRetrievalHasResult] = useState(false)
  const [experimentCount, setExperimentCount] = useState(0)

  useEffect(() => {
    writeStageState('rag-studio:nav', {
      stage: activeStage,
      documentId: selectedDocumentId,
    })
  }, [activeStage, selectedDocumentId])

  const uploads = useMemo(() => {
    // The backend overview is authoritative; immediate upload responses are
    // only a fallback until the overview catches up. Patches from completed
    // stage runs are overlaid last and are never dropped by a refresh.
    const byId = new Map<string, StudioUploadDocument>()
    for (const item of overview.uploads.documents) {
      byId.set(documentKey(item), item)
    }
    for (const item of sessionUploads) {
      const id = documentKey(item)
      if (!byId.has(id)) byId.set(id, item)
    }
    return [...byId.entries()].map(([id, item]) => {
      const patch = uploadPatches[id]
      return patch ? { ...item, ...patch } : item
    })
  }, [sessionUploads, overview.uploads.documents, uploadPatches])

  const documentOptions = uploads.map((item) => ({
    id: documentKey(item),
    label: item.filename || item.title || 'Uploaded document',
  }))
  const activeDocumentId = documentOptions.some(
    (item) => item.id === selectedDocumentId,
  )
    ? selectedDocumentId
    : (documentOptions[0]?.id ?? '')
  const activeDocument = uploads.find(
    (item) => documentKey(item) === activeDocumentId,
  )
  const activeDocumentTitle =
    activeDocument?.filename || activeDocument?.title || ''
  const hasDocument = Boolean(activeDocumentId)
  const hasChunks = Boolean(activeDocument && (activeDocument.chunk_count ?? 0) > 0)
  const hasVectors = Boolean(activeDocument && (activeDocument.vector_count ?? 0) > 0)

  const previousDocumentRef = useRef(activeDocumentId)
  useEffect(() => {
    if (previousDocumentRef.current === activeDocumentId) return
    previousDocumentRef.current = activeDocumentId
    setChunkingDirty(false)
    setEmbeddingDirty(false)
    setRetrievalHasResult(false)
    setExperimentCount(0)
  }, [activeDocumentId])

  const inputs = {
    hasDocument,
    hasChunks,
    hasVectors,
    hasRetrieval: retrievalHasResult,
    experimentCount,
    chunkingDirty,
    embeddingDirty,
  }
  const requestedStages = resolveRagStages({ ...inputs, activeStage })
  const requested = requestedStages.find((stage) => stage.id === activeStage)
  const effectiveStage: RagStageId =
    requested && !requested.blocked
      ? activeStage
      : fallbackRagStage(requestedStages, activeStage)
  const stages =
    effectiveStage === activeStage
      ? requestedStages
      : resolveRagStages({ ...inputs, activeStage: effectiveStage })
  const currentStage =
    stages.find((stage) => stage.id === effectiveStage) ?? stages[0]
  const currentIndex = stages.findIndex((stage) => stage.id === effectiveStage)
  const previousStage = [...stages]
    .slice(0, currentIndex)
    .reverse()
    .find((stage) => !stage.blocked)
  const nextStage = stages
    .slice(currentIndex + 1)
    .find((stage) => !stage.blocked)

  function patchDocument(
    id: string,
    patch: Partial<StudioUploadDocument>,
  ): void {
    setUploadPatches((current) => ({
      ...current,
      [id]: { ...current[id], ...patch },
    }))
  }

  function resetDownstream(): void {
    setChunkingDirty(false)
    setEmbeddingDirty(false)
    setRetrievalHasResult(false)
  }

  async function handleUpload(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setUploadBusy(true)
    setUploadError('')
    setUploadResult(null)
    setUploadBatch(null)
    try {
      if (uploadQueue.length) {
        const payloads: StudioUploadRequestItem[] = []
        for (const file of uploadQueue) {
          payloads.push(await uploadPayloadForFile(file))
        }
        const batch = await uploadStudioDocuments(payloads)
        setUploadBatch(batch)
        const accepted = batch.documents
          .filter((item) => item.uploaded && item.document_id)
          .map(batchItemToDocument)
          .filter((item): item is StudioUploadDocument => item !== null)
        if (accepted.length) {
          setSessionUploads((current) => [
            ...accepted,
            ...current.filter(
              (item) => !accepted.some((next) => documentKey(next) === documentKey(item)),
            ),
          ])
          setSelectedDocumentId(documentKey(accepted[0]))
        }
        setUploadQueue([])
      } else {
        const filename = uploadFilename.trim()
        if (!filename) throw new Error('Filename is required.')
        const result = await uploadStudioDocument({
          filename,
          content: uploadContent,
        })
        setUploadResult(result)
        setSessionUploads((current) => [
          result,
          ...current.filter(
            (item) => documentKey(item) !== documentKey(result),
          ),
        ])
        if (result.document_id) setSelectedDocumentId(result.document_id)
        setUploadFilename('')
        setUploadContent('')
      }
      resetDownstream()
      setExperimentCount(0)
    } catch (caught) {
      setUploadError(
        caught instanceof Error ? caught.message : 'Unable to upload document.',
      )
    } finally {
      setUploadBusy(false)
    }
  }

  function stageFiles(files: FileList | null): void {
    if (!files || !files.length) return
    setUploadError('')
    setUploadQueue((current) => {
      const combined = [...current, ...Array.from(files)]
      if (combined.length > MAX_FOLDER_FILES) {
        setUploadError(
          `A folder upload is limited to ${MAX_FOLDER_FILES} files; extra files were ignored.`,
        )
      }
      return combined.slice(0, MAX_FOLDER_FILES)
    })
  }

  async function uploadPayloadForFile(
    file: File,
  ): Promise<StudioUploadRequestItem> {
    if (file.name.toLowerCase().endsWith('.pdf')) {
      return { filename: file.name, content_base64: await readFileBase64(file) }
    }
    return { filename: file.name, content: await file.text() }
  }

  function handleChunkingDirtyChange(dirty: boolean): void {
    setChunkingDirty(dirty)
    if (dirty) setRetrievalHasResult(false)
  }

  function handleChunkingPersisted(result: StudioChunkingRun): void {
    const persisted = result.persisted
    if (!persisted?.active_strategy) return
    const config = asRecord(persisted.chunk_config)
    patchDocument(persisted.document_id, {
      chunk_count: persisted.chunk_count,
      token_estimate: Number(config.total_tokens ?? 0),
      chunking: {
        ...config,
        status: 'completed',
        active_strategy: persisted.active_strategy,
        chunk_count: persisted.chunk_count,
        updated_at: persisted.chunks_updated_at,
      },
      vector_count: 0,
      embedding: {
        status: 'not_run',
        provider: null,
        model: null,
        dimensions: null,
        reason:
          'Stage 2 chunking changed the active chunks; regenerate Stage 3 embeddings.',
      },
      indexing: {
        status: 'not_indexed',
        backend: 'none',
        vector_store: 'none',
        indexed_at: '',
        reason:
          'Stage 2 chunking changed the active chunks; regenerate Stage 3 embeddings before session vectors exist.',
      },
    })
    setChunkingDirty(false)
    setEmbeddingDirty(false)
    setRetrievalHasResult(false)
    writeStageState(`retrieval:${activeDocumentId}`, null)
    setChunkRevision((value) => value + 1)
    onRefreshVector()
  }

  function handleEmbeddingDirtyChange(dirty: boolean): void {
    setEmbeddingDirty(dirty)
  }

  function handleEmbeddingsPersisted(
    result: StudioEmbeddingCompare | StudioEmbeddingGenerateResponse,
  ): void {
    const persisted = result.persisted
    if (!persisted) return
    const workflow = asRecord(persisted.workflow_embedding)
    const storage = persisted.storage ?? {}
    const persistent = Boolean(storage.persistent ?? workflow.persistent)
    const backend = String(
      storage.backend ||
        workflow.storage_backend ||
        (persistent ? 'pgvector' : 'session-vector-store'),
    )
    patchDocument(persisted.document_id, {
      vector_count: persisted.vector_count,
      embedding: {
        status: 'completed',
        provider: String(workflow.provider || ''),
        model: String(workflow.model || ''),
        dimensions: Number(workflow.dimensions || 0),
        reason: '',
      },
      indexing: {
        status: persistent ? 'persisted' : 'temporary',
        backend,
        vector_store: persistent ? 'pgvector' : 'session',
        indexed_at: String(workflow.created_at || ''),
        reason: persistent
          ? 'Stored in PostgreSQL + pgvector for this access scope; the shared FAISS corpus index is separate.'
          : 'Vectors are held in temporary process memory; persistent storage is unavailable.',
      },
    })
    setEmbeddingDirty(false)
    setRetrievalHasResult(false)
    writeStageState(`retrieval:${activeDocumentId}`, null)
    onRefreshVector()
  }

  function renderUploadResult() {
    if (!uploadResult) return null
    return (
      <div className="learn-upload-card learn-upload-card--active">
        <div className="learn-upload-card__top">
          <div>
            <strong>{uploadResult.filename}</strong>
            <span className="studio__muted">
              Text extracted
              {uploadResult.page_count
                ? ` · ${formatNumber(uploadResult.page_count)} page(s)`
                : ''}
              {typeof uploadResult.extracted_chars === 'number'
                ? ` · ${formatNumber(uploadResult.extracted_chars)} characters`
                : ''}
            </span>
          </div>
          <StudioPill tone="ok">Extracted</StudioPill>
        </div>
        <p className="studio__muted">
          The document is ready for Stage 2. Chunking has not run yet.
        </p>
        <div className="learn-form-actions">
          <button
            type="button"
            className="studio__button studio__button--small"
            onClick={() => setActiveStage('chunking')}
          >
            Continue to chunking →
          </button>
        </div>
      </div>
    )
  }

  function renderBatchItem(item: StudioUploadBatchItem, index: number) {
    return (
      <div
        className={classNames(
          'learn-upload-card',
          item.uploaded && 'learn-upload-card--active',
        )}
        key={`${item.filename}-${index}`}
      >
        <div className="learn-upload-card__top">
          <div>
            <strong>{item.filename || 'Uploaded file'}</strong>
            {item.uploaded ? (
              <span className="studio__muted">
                Text extracted
                {item.page_count
                  ? ` · ${formatNumber(item.page_count)} page(s)`
                  : ''}
                {typeof item.extracted_chars === 'number'
                  ? ` · ${formatNumber(item.extracted_chars)} characters`
                  : ''}
              </span>
            ) : (
              <span className="studio__muted">
                Failed during {friendlyUploadStage(item.error?.stage || 'upload')}
              </span>
            )}
          </div>
          <StudioPill tone={item.uploaded ? 'ok' : 'warn'}>
            {item.uploaded ? 'Extracted' : 'Failed'}
          </StudioPill>
        </div>
        {!item.uploaded ? (
          <p className="learn-note learn-note--warn">
            {item.error?.message || 'This file could not be uploaded.'}
          </p>
        ) : null}
      </div>
    )
  }

  return (
    <>
      <nav className="studio__pipeline learn-stepper" aria-label="RAG learning stages">
        {stages.map((stage) => (
          <button
            type="button"
            key={stage.id}
            className={classNames(
              'studio__pipeline-step',
              stage.status === 'current' && 'studio__pipeline-step--active',
              `studio__pipeline-step--${stage.status}`,
            )}
            aria-current={stage.status === 'current' ? 'step' : undefined}
            aria-disabled={stage.blocked || undefined}
            disabled={stage.blocked}
            title={stage.blocked ? stage.prerequisite : stage.hint}
            onClick={() => {
              if (!stage.blocked) setActiveStage(stage.id)
            }}
          >
            <span className="studio__pipeline-index">{stage.index + 1}</span>
            <span className="studio__pipeline-label">{stage.label}</span>
            <span className="studio__pipeline-description">
              {stage.blocked ? stage.prerequisite : stage.description}
            </span>
            <span className={`studio__pipeline-state studio__pipeline-state--${stage.status}`}>
              {stageStatusLabel(stage.status)}
            </span>
          </button>
        ))}
      </nav>

      {chunkingDirty && effectiveStage !== 'chunking' ? (
        <div className="learn-note learn-note--warn" role="status">
          <strong>Chunk settings changed</strong>
          <p>
            Re-run Stage 2 chunking before using later stages. Embeddings and
            vector storage for this document will be regenerated from the new
            chunks; the previously saved chunks stay unchanged until the new
            run succeeds.
          </p>
        </div>
      ) : null}

      <div className="studio__stage-panel">
        {effectiveStage === 'upload' ? (
          <div className="learn-lab">
            <section className="learn-panel">
              <header className="learn-panel__head">
                <span className="learn-step-badge">1</span>
                <div>
                  <h3>Upload a document</h3>
                  <p>
                    Add Markdown, HTML, plain text, or PDF files. Up to 2 MB per
                    file and 20 files / 10 MB per folder. Files stay in this
                    session and only you can see them.
                  </p>
                </div>
              </header>
              <form
                className="studio__form"
                onSubmit={(event) => void handleUpload(event)}
              >
                <div className="studio__form-row">
                  <label className="studio__field">
                    <span>Choose files</span>
                    <input
                      type="file"
                      multiple
                      accept=".md,.markdown,.html,.htm,.txt,.pdf"
                      onChange={(event) => {
                        stageFiles(event.target.files)
                        event.target.value = ''
                      }}
                    />
                  </label>
                  <label className="studio__field">
                    <span>Choose a folder</span>
                    <input
                      type="file"
                      multiple
                      {...({
                        webkitdirectory: '',
                        directory: '',
                      } as Record<string, string>)}
                      onChange={(event) => {
                        stageFiles(event.target.files)
                        event.target.value = ''
                      }}
                    />
                  </label>
                </div>
                {uploadQueue.length ? (
                  <div className="learn-upload-list">
                    <div className="studio__row-between">
                      <strong>{uploadQueue.length} file(s) ready to upload</strong>
                      <button
                        type="button"
                        className="studio__button studio__button--ghost studio__button--small"
                        onClick={() => setUploadQueue([])}
                      >
                        Clear all
                      </button>
                    </div>
                    {uploadQueue.map((file, index) => (
                      <div
                        className="learn-upload-queue-item"
                        key={`${file.name}-${index}`}
                      >
                        <span>{file.name}</span>
                        <span className="studio__muted">
                          {formatBytes(file.size)}
                        </span>
                        <button
                          type="button"
                          className="studio__button studio__button--ghost studio__button--small"
                          onClick={() =>
                            setUploadQueue((current) =>
                              current.filter(
                                (_, position) => position !== index,
                              ),
                            )
                          }
                        >
                          Remove
                        </button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="learn-stack">
                    <label className="studio__field">
                      <span>Filename</span>
                      <input
                        type="text"
                        value={uploadFilename}
                        onChange={(event) => setUploadFilename(event.target.value)}
                        placeholder="vpn-guide.md"
                        maxLength={160}
                      />
                    </label>
                    <label className="studio__field">
                      <span>Or paste document text</span>
                      <textarea
                        rows={6}
                        value={uploadContent}
                        onChange={(event) => setUploadContent(event.target.value)}
                        placeholder={
                          '# VPN Guide\n\nConnect through the corporate gateway...'
                        }
                      />
                    </label>
                  </div>
                )}
                <div className="studio__form-actions">
                  <button
                    type="submit"
                    className="studio__button"
                    disabled={
                      uploadBusy ||
                      (!uploadQueue.length &&
                        (!uploadFilename.trim() || !uploadContent.trim()))
                    }
                  >
                    {uploadBusy
                      ? 'Reading document…'
                      : uploadQueue.length
                        ? `Upload ${uploadQueue.length} file(s)`
                        : 'Upload document'}
                  </button>
                </div>
              </form>
              {uploadError ? <InlineError message={uploadError} /> : null}
              {activeDocumentId ? (
                <p className="studio__muted">
                  Selected document: <strong>{activeDocumentTitle || activeDocumentId}</strong>
                </p>
              ) : null}
              {renderUploadResult()}
              {uploadBatch ? (
                <div className="learn-stack">
                  <p className="studio__muted">
                    {uploadBatch.folder.succeeded} of{' '}
                    {uploadBatch.folder.received} file(s) extracted
                    {uploadBatch.folder.failed
                      ? ` · ${uploadBatch.folder.failed} failed`
                      : ''}
                    . Each file is processed independently.
                  </p>
                  <div className="learn-upload-list">
                    {uploadBatch.documents.map((item, index) =>
                      renderBatchItem(item, index),
                    )}
                  </div>
                </div>
              ) : null}
            </section>

            {VISUAL_LEARNING_ENABLED ? (
              <RagPipelineConcept
                documentTitle={activeDocumentTitle}
                stages={stages.map((stage) => ({
                  label: stage.label,
                  status: stageStatusLabel(stage.status),
                }))}
                chunkCount={activeDocument?.chunk_count ?? 0}
                vectorCount={activeDocument?.vector_count ?? 0}
                retrievalAvailable={retrievalHasResult}
              />
            ) : null}

            {activeDocumentId ? (
              <RagDocumentInspector
                key={`preview-${activeDocumentId}`}
                documentId={activeDocumentId}
              />
            ) : (
              <section className="learn-panel">
                <EmptyState title="No document uploaded yet.">
                  Upload a document above to extract its text and continue to
                  chunking.
                </EmptyState>
              </section>
            )}
          </div>
        ) : null}

        {effectiveStage === 'chunking' ? (
          <div className="learn-lab">
            <ChunkingPlayground
              key={`chunking-${activeDocumentId}`}
              strategies={overview.chunking.strategies}
              documentOptions={documentOptions}
              failClosed={overview.chunking.fail_closed}
              documentId={activeDocumentId}
              onDocumentIdChange={setSelectedDocumentId}
              documentTitle={activeDocumentTitle}
              document={activeDocument}
              dirty={chunkingDirty}
              onChunkingDirtyChange={handleChunkingDirtyChange}
              onChunkingPersisted={handleChunkingPersisted}
            />
          </div>
        ) : null}

        {effectiveStage === 'embedding' ? (
          <EmbeddingLab
            key={`embedding-${activeDocumentId}-${chunkRevision}`}
            offline={overview.embeddings.offline}
            live={overview.embeddings.live}
            ollama={overview.embeddings.ollama}
            document={activeDocument}
            documentTitle={activeDocumentTitle}
            storageDimensions={
              Number(overview.settings.embedding_dim) || undefined
            }
            dirty={embeddingDirty}
            onEmbeddingsPersisted={handleEmbeddingsPersisted}
            onEmbeddingDirtyChange={handleEmbeddingDirtyChange}
          />
        ) : null}

        {effectiveStage === 'vector' ? (
          <VectorStoreLab
            store={vectorStore}
            document={activeDocument}
            busy={vectorBusy}
            error={vectorError}
            onRefresh={onRefreshVector}
          />
        ) : null}

        {effectiveStage === 'retrieval' ? (
          <RetrievalLab
            key={`retrieval-${activeDocumentId}-${chunkRevision}`}
            document={activeDocument}
            configuredAvailable={overview.retrieval.configured}
            onResultChange={setRetrievalHasResult}
            defaultRetrievalTopK={
              Number(overview.settings.retrieval_top_k) || undefined
            }
            defaultRerankTopN={
              Number(overview.settings.rerank_top_n) || undefined
            }
            defaultRerankStrategy={
              typeof overview.settings.rerank_strategy === 'string'
                ? overview.settings.rerank_strategy
                : undefined
            }
          />
        ) : null}

        {effectiveStage === 'experiments' ? (
          <RagExperimentsStage
            key={`experiments-${activeDocumentId}`}
            documentId={activeDocumentId}
            documentTitle={activeDocumentTitle}
            onExperimentCountChange={setExperimentCount}
          />
        ) : null}
      </div>

      <div className="studio__stage-footer">
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          disabled={!previousStage}
          onClick={() => previousStage && setActiveStage(previousStage.id)}
        >
          ← Previous stage
        </button>
        <span className="studio__muted">
          {currentIndex + 1} of {stages.length} · {currentStage.hint}
        </span>
        <button
          type="button"
          className="studio__button studio__button--small"
          disabled={!nextStage}
          onClick={() => nextStage && setActiveStage(nextStage.id)}
        >
          Next stage →
        </button>
      </div>
    </>
  )
}

export default function RagStudioView({
  initialStage,
}: {
  initialStage?: RagStageId
}) {
  const rag = useStudioResource(() => getStudioRag(), {
    clearOnReload: false,
  })
  const vector = useStudioResource(() => getStudioVectorStore(), {
    clearOnReload: true,
  })
  const overview = rag.data
  const [epoch, setEpoch] = useState(0)
  const [dialogOpen, setDialogOpen] = useState(false)
  const [clearing, setClearing] = useState(false)
  const [clearError, setClearError] = useState('')
  const [clearNotice, setClearNotice] = useState('')

  function refreshOverview(): void {
    rag.reload()
    vector.reload()
  }

  async function confirmClear(): Promise<void> {
    setClearing(true)
    setClearError('')
    try {
      const report = await clearStudioRagSession()
      setDialogOpen(false)
      setClearNotice(
        `Cleared this session: ${formatNumber(report.removed.uploaded_documents)} document(s), ${formatNumber(report.removed.chunks)} chunk(s), ${formatNumber(report.removed.vectors)} vector(s), ${formatNumber(report.removed.experiments ?? 0)} experiment(s). Shared corpus documents and other callers' data were preserved.`,
      )
      setEpoch((value) => value + 1)
      writeStageState('rag-studio:nav', null)
      rag.reload()
      vector.reload()
    } catch (caught) {
      setClearError(
        caught instanceof Error
          ? caught.message
          : 'The learning session could not be cleared.',
      )
    } finally {
      setClearing(false)
    }
  }

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Learn by experimenting"
        title="RAG Studio"
        description="Upload a document and follow it through chunking, embeddings, vector storage, retrieval, and saved experiments."
        onRefresh={refreshOverview}
        busy={rag.busy || vector.busy || clearing}
      >
        <button
          type="button"
          className="studio__button studio__button--ghost"
          onClick={() => {
            setClearError('')
            setDialogOpen(true)
          }}
          disabled={clearing}
        >
          Start fresh
        </button>
      </StudioViewHeader>

      {clearNotice ? (
        <div className="learn-note learn-note--info" role="status">
          <div className="studio__row-between">
            <strong>Session cleared</strong>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={() => setClearNotice('')}
            >
              Dismiss
            </button>
          </div>
          <p>{clearNotice}</p>
        </div>
      ) : null}

      {rag.error ? (
        <InlineError message={rag.error} onRetry={rag.reload} />
      ) : null}
      {rag.busy && !overview ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading RAG configuration…
        </div>
      ) : null}

      {overview && !overview.available ? (
        <UnavailableNotice
          title="RAG Studio unavailable"
          reason="RAG inspection is not available on this runtime."
        />
      ) : null}

      {overview && overview.available ? (
        <RagWorkspace
          key={epoch}
          overview={overview}
          vectorStore={vector.data}
          vectorBusy={vector.busy}
          vectorError={vector.error}
          onRefreshVector={vector.reload}
          initialStage={initialStage}
        />
      ) : null}

      <StudioConfirmDialog
        open={dialogOpen}
        title="Start fresh?"
        description="This clears your RAG learning session for this caller only. It cannot be undone."
        confirmLabel="Start fresh"
        busyLabel="Clearing…"
        busy={clearing}
        error={clearError}
        onCancel={() => {
          if (clearing) return
          setDialogOpen(false)
          setClearError('')
        }}
        onConfirm={() => void confirmClear()}
      >
        <ul className="studio__dialog-list">
          <li>
            <strong>Removed:</strong> your uploaded documents and extracted
            content, chunks, embeddings, session vector records, retrieval
            results, chunking and embedding experiments, and other generated
            learning data from this session.
          </li>
          <li>
            <strong>Preserved:</strong> shared/system corpus documents
            (including seeded demo documents) and every other caller&apos;s
            uploads, vectors, and experiments.
          </li>
        </ul>
      </StudioConfirmDialog>
    </div>
  )
}
