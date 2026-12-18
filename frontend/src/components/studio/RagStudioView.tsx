import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'

import {
  getStudioRag,
  getStudioVectorStore,
  uploadStudioDocument,
  uploadStudioDocuments,
} from '../../api/studio'
import type {
  StudioIngestionStage,
  StudioUploadBatchItem,
  StudioUploadBatchResponse,
  StudioUploadDocument,
  StudioUploadRequestItem,
  StudioUploadResponse,
} from '../../api/studio'
import { classNames } from '../../lib/format'
import {
  formatBytes,
  formatNumber,
  humanizeKey,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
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

type RagStageId =
  | 'upload'
  | 'chunking'
  | 'embedding'
  | 'vector'
  | 'retrieval'
  | 'experiments'

const RAG_STAGES: Array<{
  id: RagStageId
  label: string
  description: string
  hint: string
}> = [
  {
    id: 'upload',
    label: 'Upload',
    description: 'Add and look inside a document',
    hint: 'Upload a document for this session, then inspect how it was parsed and chunked.',
  },
  {
    id: 'chunking',
    label: 'Chunking',
    description: 'Split text and compare strategies',
    hint: 'Chunking turns one document into smaller pieces that retrieval can return.',
  },
  {
    id: 'embedding',
    label: 'Embeddings',
    description: 'Turn text into vectors',
    hint: 'Embeddings map text to lists of numbers; compare real values and similarity.',
  },
  {
    id: 'vector',
    label: 'Vector storage',
    description: 'Follow a record into the index',
    hint: 'A stored vector record combines chunk text, its embedding, and metadata.',
  },
  {
    id: 'retrieval',
    label: 'Retrieval',
    description: 'Search and inspect matches',
    hint: 'Retrieval scores candidates and returns the best chunks you are allowed to see.',
  },
  {
    id: 'experiments',
    label: 'Compare',
    description: 'Save runs and compare them',
    hint: 'Saved runs keep their settings so you can compare what changed.',
  },
]

const EMPTY_UPLOADS: StudioUploadDocument[] = []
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

function friendlyStageStatus(status: string): string {
  if (status === 'completed') return 'done'
  if (status === 'failed') return 'failed'
  if (status === 'running') return 'running'
  if (status === 'skipped') return 'not run'
  return status || 'pending'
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

function StagePanel({
  active,
  children,
}: {
  active: boolean
  children: ReactNode
}) {
  return (
    <div className="studio__stage-panel" hidden={!active}>
      {children}
    </div>
  )
}

function UploadLifecycleChips({
  stages,
}: {
  stages?: StudioIngestionStage[]
}) {
  if (!stages?.length) return null
  return (
    <div className="learn-chip-row">
      {stages.map((stage, index) => (
        <span
          className={classNames(
            'learn-chip',
            stage.status === 'completed' && 'learn-chip--ok',
            stage.status === 'failed' && 'learn-chip--warn',
          )}
          key={`${stage.stage}-${index}`}
          title={stage.error || stage.reason || stage.detail || ''}
        >
          {friendlyUploadStage(stage.stage)} · {friendlyStageStatus(stage.status)}
        </span>
      ))}
    </div>
  )
}

export default function RagStudioView() {
  const rag = useStudioResource(() => getStudioRag())
  const vector = useStudioResource(() => getStudioVectorStore())
  const overview = rag.data
  const [activeStage, setActiveStage] = useState<RagStageId>('upload')

  const [uploadFilename, setUploadFilename] = useState('')
  const [uploadContent, setUploadContent] = useState('')
  const [uploadQueue, setUploadQueue] = useState<File[]>([])
  const [uploadBusy, setUploadBusy] = useState(false)
  const [uploadError, setUploadError] = useState('')
  const [uploadResult, setUploadResult] = useState<StudioUploadResponse | null>(null)
  const [uploadBatch, setUploadBatch] = useState<StudioUploadBatchResponse | null>(
    null,
  )

  const [selectedDocumentId, setSelectedDocumentId] = useState('')

  const uploads = overview?.uploads.documents ?? EMPTY_UPLOADS
  const documentOptions = uploads.map((item) => ({
    id: item.document_id || item.id,
    label: item.filename || item.title || 'Uploaded document',
  }))
  const activeDocumentId = documentOptions.some(
    (item) => item.id === selectedDocumentId,
  )
    ? selectedDocumentId
    : documentOptions[0]?.id ?? ''
  const selectedDocumentTitle =
    documentOptions.find((item) => item.id === activeDocumentId)?.label ?? ''
  const stageIndex = RAG_STAGES.findIndex((stage) => stage.id === activeStage)
  const activeStageDefinition = RAG_STAGES[stageIndex]

  function refreshOverview(): void {
    rag.reload()
    vector.reload()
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
        const firstAccepted = batch.documents.find(
          (item) => item.uploaded && item.document_id,
        )
        if (firstAccepted?.document_id) {
          setSelectedDocumentId(firstAccepted.document_id)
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
        if (result.document_id) {
          setSelectedDocumentId(result.document_id)
        }
        setUploadFilename('')
        setUploadContent('')
      }
      rag.reload()
      vector.reload()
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
                {formatNumber(item.chunk_count ?? 0)} chunk(s) ·{' '}
                {formatBytes(item.size_bytes ?? null)}
              </span>
            ) : (
              <span className="studio__muted">
                Failed during {friendlyUploadStage(item.error?.stage || 'upload')}
              </span>
            )}
          </div>
          <StudioPill tone={item.uploaded ? 'ok' : 'warn'}>
            {item.uploaded ? 'Ready' : 'Failed'}
          </StudioPill>
        </div>
        <UploadLifecycleChips stages={item.lifecycle} />
        {item.uploaded ? (
          <p className="studio__muted">
            Searchable with keyword matching (BM25). Not embedded or written to
            the vector index.
          </p>
        ) : (
          <p className="learn-note learn-note--warn">
            {item.error?.message || 'This file could not be uploaded.'}
          </p>
        )}
      </div>
    )
  }

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Learn by experimenting"
        title="RAG Studio"
        description="Upload a document and follow it through chunking, embeddings, vector storage, and retrieval."
        onRefresh={refreshOverview}
        busy={rag.busy || vector.busy || uploadBusy}
      />

      {rag.error ? <InlineError message={rag.error} onRetry={rag.reload} /> : null}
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
        <>
          <nav
            className="studio__pipeline learn-stepper"
            aria-label="RAG learning stages"
          >
            {RAG_STAGES.map((stage, index) => (
              <button
                type="button"
                key={stage.id}
                className={classNames(
                  'studio__pipeline-step',
                  activeStage === stage.id && 'studio__pipeline-step--active',
                )}
                aria-current={activeStage === stage.id ? 'step' : undefined}
                onClick={() => setActiveStage(stage.id)}
              >
                <span className="studio__pipeline-index">{index + 1}</span>
                <span className="studio__pipeline-label">{stage.label}</span>
                <span className="studio__pipeline-description">
                  {stage.description}
                </span>
              </button>
            ))}
          </nav>

          <StagePanel active={activeStage === 'upload'}>
            <div className="learn-lab">
              <section className="learn-panel">
                <header className="learn-panel__head">
                  <span className="learn-step-badge">1</span>
                  <div>
                    <h3>Upload a document</h3>
                    <p>
                      Add Markdown, HTML, plain text, or PDF files. Up to 2 MB
                      per file and 20 files / 10 MB per folder. Files stay in
                      this session and only you can see them.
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
                {uploadResult ? (
                  <div className="learn-upload-card learn-upload-card--active">
                    <div className="learn-upload-card__top">
                      <div>
                        <strong>{uploadResult.filename}</strong>
                        <span className="studio__muted">
                          {formatNumber(uploadResult.chunk_count)} chunk(s) ready
                          {uploadResult.page_count
                            ? ` · ${formatNumber(uploadResult.page_count)} page(s)`
                            : ''}
                        </span>
                      </div>
                      <StudioPill tone="ok">Ready</StudioPill>
                    </div>
                    <UploadLifecycleChips stages={uploadResult.lifecycle} />
                    <p className="studio__muted">
                      Searchable with keyword matching (BM25). Not embedded or
                      written to the vector index.
                    </p>
                    <div className="learn-form-actions">
                      <button
                        type="button"
                        className="studio__button studio__button--small"
                        onClick={() => setActiveStage('chunking')}
                      >
                        Explore chunking →
                      </button>
                    </div>
                  </div>
                ) : null}
                {uploadBatch ? (
                  <div className="learn-stack">
                    <p className="studio__muted">
                      {uploadBatch.folder.succeeded} of{' '}
                      {uploadBatch.folder.received} file(s) ready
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
                    <details className="studio__details">
                      <summary>Technical batch details</summary>
                      <KeyValueList data={uploadBatch.folder} />
                    </details>
                  </div>
                ) : null}
              </section>

              <section className="learn-panel">
                <header className="learn-panel__head">
                  <span className="learn-step-badge">2</span>
                  <div>
                    <h3>Your documents this session</h3>
                    <p>
                      Only files you upload here appear. Pick one to inspect how
                      it was parsed and chunked.
                    </p>
                  </div>
                </header>
                <div className="learn-note learn-note--warn">
                  Uploads are parsed, chunked, and searchable with BM25 keyword
                  matching. No embedding model is called during upload and the
                  chunks are not written to FAISS or pgvector.
                </div>
                {uploads.length ? (
                  <div className="learn-upload-list">
                    {uploads.map((item) => {
                      const id = item.document_id || item.id
                      const selected = id === activeDocumentId
                      return (
                        <article
                          className={classNames(
                            'learn-upload-card',
                            selected && 'learn-upload-card--active',
                          )}
                          key={id}
                        >
                          <div className="learn-upload-card__top">
                            <div>
                              <strong>
                                {item.filename || item.title || 'Uploaded document'}
                              </strong>
                              <span className="studio__muted">
                                {humanizeKey(item.source_type || 'document')} ·{' '}
                                {formatNumber(item.chunk_count)} chunk(s)
                                {item.page_count
                                  ? ` · ${formatNumber(item.page_count)} page(s)`
                                  : ''}
                              </span>
                            </div>
                            <div className="learn-upload-card__actions">
                              <StudioPill tone="info">Keyword search</StudioPill>
                              <button
                                type="button"
                                className="studio__button studio__button--ghost studio__button--small"
                                onClick={() => setSelectedDocumentId(id)}
                              >
                                {selected ? 'Inspecting' : 'Inspect'}
                              </button>
                            </div>
                          </div>
                          <UploadLifecycleChips stages={item.lifecycle} />
                          {selected ? (
                            <p className="studio__muted">
                              Not embedded yet — searchable by keywords only.
                            </p>
                          ) : null}
                          <details className="studio__details">
                            <summary>Technical upload details</summary>
                            <KeyValueList
                              data={{
                                document_id: item.document_id,
                                uploaded_at: item.uploaded_at,
                                version: item.version,
                                checksum: item.checksum,
                                tenant_id: item.tenant_id,
                                acl_tags: item.acl_tags,
                                embedding: item.embedding ?? null,
                                indexing: item.indexing ?? null,
                                durations: item.durations ?? null,
                              }}
                            />
                          </details>
                        </article>
                      )
                    })}
                  </div>
                ) : (
                  <EmptyState title="No documents uploaded yet.">
                    Upload a document above to start exploring chunking,
                    embeddings, vector storage, and retrieval.
                  </EmptyState>
                )}
              </section>
            </div>

            {activeDocumentId ? (
              <RagDocumentInspector
                key={activeDocumentId}
                documentId={activeDocumentId}
              />
            ) : null}
          </StagePanel>

          <StagePanel active={activeStage === 'chunking'}>
            <div className="learn-lab">
              <ChunkingPlayground
                strategies={overview.chunking.strategies}
                documentOptions={documentOptions}
                failClosed={overview.chunking.fail_closed}
                documentId={activeDocumentId}
                onDocumentIdChange={setSelectedDocumentId}
                documentTitle={selectedDocumentTitle}
              />
            </div>
          </StagePanel>

          <StagePanel active={activeStage === 'embedding'}>
            <EmbeddingLab
              offline={overview.embeddings.offline}
              live={overview.embeddings.live}
              ollama={overview.embeddings.ollama}
              uploads={uploads}
              defaultDocumentId={activeDocumentId}
            />
          </StagePanel>

          <StagePanel active={activeStage === 'vector'}>
            <VectorStoreLab
              store={vector.data}
              uploads={uploads}
              busy={vector.busy}
              error={vector.error}
              onRefresh={vector.reload}
            />
          </StagePanel>

          <StagePanel active={activeStage === 'retrieval'}>
            <RetrievalLab
              uploads={uploads}
              configuredAvailable={overview.retrieval.configured}
              documentId={activeDocumentId}
              documentTitle={selectedDocumentTitle}
            />
          </StagePanel>

          <StagePanel active={activeStage === 'experiments'}>
            <RagExperimentsStage />
          </StagePanel>

          <div className="studio__stage-footer">
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              disabled={stageIndex === 0}
              onClick={() => setActiveStage(RAG_STAGES[stageIndex - 1].id)}
            >
              ← Previous stage
            </button>
            <span className="studio__muted">
              {stageIndex + 1} of {RAG_STAGES.length} ·{' '}
              {activeStageDefinition.hint}
            </span>
            <button
              type="button"
              className="studio__button studio__button--small"
              disabled={stageIndex === RAG_STAGES.length - 1}
              onClick={() => setActiveStage(RAG_STAGES[stageIndex + 1].id)}
            >
              Next stage →
            </button>
          </div>
        </>
      ) : null}
    </div>
  )
}
