import { useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'

import {
  compareStudioEmbeddings,
  getStudioRag,
  getStudioVectorStore,
  queryStudioRetrieval,
  runStudioChunking,
  uploadStudioDocument,
} from '../../api/studio'
import type {
  StudioChunkingRun,
  StudioEmbeddingCompare,
  StudioEmbeddingRequest,
  StudioRetrievalResponse,
  StudioUploadResponse,
} from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import {
  asRecord,
  formatBytes,
  formatMs,
  formatNumber,
  formatTokens,
  valueText,
} from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioCard,
  StudioPill,
  StudioStat,
  StudioViewHeader,
  TagList,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

const RETRIEVAL_TECHNIQUES = [
  { value: 'basic', label: 'Basic search' },
  { value: 'rewrite', label: 'Query rewrite' },
  { value: 'decompose', label: 'Query decomposition' },
  { value: 'hybrid', label: 'BM25 hybrid fusion' },
  { value: 'rerank', label: 'Lexical rerank' },
  { value: 'advanced', label: 'Advanced RAG pipeline' },
] as const

const DEFAULT_DIMENSIONS = [128, 384, 1536]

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

export default function RagStudioView() {
  const rag = useStudioResource(() => getStudioRag())
  const vector = useStudioResource(() => getStudioVectorStore())
  const overview = rag.data

  const [uploadFilename, setUploadFilename] = useState('')
  const [uploadContent, setUploadContent] = useState('')
  const [uploadBase64, setUploadBase64] = useState('')
  const [uploadBusy, setUploadBusy] = useState(false)
  const [uploadError, setUploadError] = useState('')
  const [uploadResult, setUploadResult] = useState<StudioUploadResponse | null>(null)

  const [chunkDocumentId, setChunkDocumentId] = useState('')
  const [chunkStrategies, setChunkStrategies] = useState<string[]>([
    'recursive',
    'structure',
    'sliding_window',
    'semantic_embedding',
    'parent_child',
  ])
  const [chunkSize, setChunkSize] = useState('')
  const [chunkOverlap, setChunkOverlap] = useState('')
  const [chunkBusy, setChunkBusy] = useState(false)
  const [chunkError, setChunkError] = useState('')
  const [chunkRun, setChunkRun] = useState<StudioChunkingRun | null>(null)

  const [embedMode, setEmbedMode] = useState<'texts' | 'document'>('texts')
  const [embedText, setEmbedText] = useState(
    'How do I install the VPN client?\nReset my VPN password\nConfigure split tunneling on macOS',
  )
  const [embedDocumentId, setEmbedDocumentId] = useState('')
  const [embedQuery, setEmbedQuery] = useState('vpn client installation')
  const [embedDimensions, setEmbedDimensions] = useState<number[]>(DEFAULT_DIMENSIONS)
  const [embedBusy, setEmbedBusy] = useState(false)
  const [embedError, setEmbedError] = useState('')
  const [embedResult, setEmbedResult] = useState<StudioEmbeddingCompare | null>(null)

  const [retrievalQuery, setRetrievalQuery] = useState('How do I install the VPN client?')
  const [retrievalK, setRetrievalK] = useState('4')
  const [retrievalSource, setRetrievalSource] = useState<'configured' | 'uploads' | 'both'>('configured')
  const [retrievalTechnique, setRetrievalTechnique] = useState('basic')
  const [retrievalBusy, setRetrievalBusy] = useState(false)
  const [retrievalError, setRetrievalError] = useState('')
  const [retrievalResult, setRetrievalResult] = useState<StudioRetrievalResponse | null>(null)

  const corpusDocuments = overview?.corpus.documents ?? []
  const uploads = overview?.uploads.documents ?? []
  const documentOptions = [
    ...corpusDocuments.map((item) => ({
      id: item.document_id || item.id,
      label: `${item.title || item.id} · corpus`,
    })),
    ...uploads.map((item) => ({
      id: item.document_id || item.id,
      label: `${item.filename || item.title} · upload`,
    })),
  ]
  const availableDimensions =
    overview?.embeddings.offline.dimensions?.length
      ? overview.embeddings.offline.dimensions
      : DEFAULT_DIMENSIONS
  const uploadsMeta = overview?.uploads

  function refreshOverview(): void {
    rag.reload()
    vector.reload()
  }

  async function handleUpload(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setUploadBusy(true)
    setUploadError('')
    setUploadResult(null)
    try {
      const filename = uploadFilename.trim()
      if (!filename) throw new Error('Filename is required.')
      const payload = uploadBase64
        ? { filename, content_base64: uploadBase64 }
        : { filename, content: uploadContent }
      const result = await uploadStudioDocument(payload)
      setUploadResult(result)
      if (result.document_id) {
        setChunkDocumentId(result.document_id)
        setEmbedDocumentId(result.document_id)
      }
      setUploadFilename('')
      setUploadContent('')
      setUploadBase64('')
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

  async function handleFileSelected(event: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = event.target.files?.[0]
    if (!file) return
    setUploadFilename(file.name)
    setUploadError('')
    try {
      if (file.name.toLowerCase().endsWith('.pdf')) {
        setUploadBase64(await readFileBase64(file))
        setUploadContent('')
      } else {
        setUploadContent(await file.text())
        setUploadBase64('')
      }
    } catch (caught) {
      setUploadError(
        caught instanceof Error ? caught.message : 'Unable to read selected file.',
      )
    }
    event.target.value = ''
  }

  function toggleStrategy(strategy: string): void {
    setChunkStrategies((current) =>
      current.includes(strategy)
        ? current.filter((item) => item !== strategy)
        : [...current, strategy],
    )
  }

  async function handleChunking(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setChunkBusy(true)
    setChunkError('')
    setChunkRun(null)
    try {
      if (!chunkDocumentId) throw new Error('Select a document to chunk.')
      if (!chunkStrategies.length) throw new Error('Select at least one strategy.')
      const run = await runStudioChunking({
        document_id: chunkDocumentId,
        strategies: chunkStrategies,
        chunk_size: chunkSize.trim() ? Number(chunkSize) : undefined,
        chunk_overlap: chunkOverlap.trim() ? Number(chunkOverlap) : undefined,
      })
      setChunkRun(run)
    } catch (caught) {
      setChunkError(
        caught instanceof Error ? caught.message : 'Chunking run failed.',
      )
    } finally {
      setChunkBusy(false)
    }
  }

  function toggleDimension(value: number): void {
    setEmbedDimensions((current) =>
      current.includes(value)
        ? current.filter((dim) => dim !== value)
        : [...current, value],
    )
  }

  async function handleEmbedding(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setEmbedBusy(true)
    setEmbedError('')
    setEmbedResult(null)
    try {
      if (!embedDimensions.length) throw new Error('Select at least one dimension.')
      const samples = embedText
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
      const payload: StudioEmbeddingRequest = {
        query: embedQuery.trim() || undefined,
        dimensions: embedDimensions,
      }
      if (embedMode === 'document') {
        if (!embedDocumentId) throw new Error('Select a document to embed.')
        payload.document_id = embedDocumentId
      } else {
        if (!samples.length) throw new Error('Provide at least one sample line.')
        payload.texts = samples
      }
      const result = await compareStudioEmbeddings(payload)
      setEmbedResult(result)
    } catch (caught) {
      setEmbedError(
        caught instanceof Error ? caught.message : 'Embedding comparison failed.',
      )
    } finally {
      setEmbedBusy(false)
    }
  }

  async function handleRetrieval(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setRetrievalBusy(true)
    setRetrievalError('')
    setRetrievalResult(null)
    try {
      const query = retrievalQuery.trim()
      if (!query) throw new Error('Query is required.')
      const k = Math.max(1, Math.min(20, Number(retrievalK) || 4))
      const result = await queryStudioRetrieval({
        query,
        k,
        source: retrievalSource,
        technique: retrievalTechnique,
      })
      setRetrievalResult(result)
    } catch (caught) {
      setRetrievalError(
        caught instanceof Error ? caught.message : 'Retrieval query failed.',
      )
    } finally {
      setRetrievalBusy(false)
    }
  }

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Module 01"
        title="RAG Studio"
        description="Corpus and caller uploads, real chunking-strategy runs, measured embedding probes, vector-store inspection, and a retrieval playground."
        onRefresh={refreshOverview}
        busy={rag.busy || vector.busy || uploadBusy}
      />

      {rag.error ? <InlineError message={rag.error} onRetry={rag.reload} /> : null}
      {rag.busy && !overview ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading RAG configuration and corpus…
        </div>
      ) : null}

      {overview && !overview.available ? (
        <UnavailableNotice
          title="RAG inspection unavailable"
          reason="RAG configuration and corpus inspection are not available on this runtime."
        />
      ) : null}

      {overview ? (
        <>
          <div className="studio__stats">
            <StudioStat
              label="Corpus documents"
              value={overview.corpus.document_count}
              hint={
                overview.corpus.available
                  ? `manifest ${overview.corpus.manifest_version || '—'}`
                  : 'manifest unavailable'
              }
            />
            <StudioStat
              label="Caller uploads"
              value={overview.uploads.count}
              hint={overview.uploads.note || 'process-local'}
            />
            <StudioStat
              label="Retriever"
              value={
                <StudioPill tone={overview.retrieval.configured ? 'ok' : 'warn'}>
                  {overview.retrieval.configured ? 'Configured' : 'Unavailable'}
                </StudioPill>
              }
              hint={overview.retrieval.backend || ''}
            />
            <StudioStat
              label="Offline embeddings"
              value={
                <StudioPill tone={overview.embeddings.offline.available ? 'info' : 'muted'}>
                  {overview.embeddings.offline.available
                    ? overview.embeddings.offline.model
                    : 'Unavailable'}
                </StudioPill>
              }
              hint={`${overview.embeddings.offline.dimensions.join(', ')} dims`}
            />
            <StudioStat
              label="Live embeddings"
              value={
                <StudioPill tone={overview.embeddings.live.available ? 'ok' : 'warn'}>
                  {overview.embeddings.live.available ? 'Allowed' : 'Blocked'}
                </StudioPill>
              }
              hint={overview.embeddings.live.provider || ''}
            />
            <StudioStat
              label="Policy version"
              value={overview.corpus.policy_version || '—'}
            />
          </div>

          <div className="studio__grid studio__grid--two">
            <StudioCard
              title="Corpus documents"
              subtitle="Filtered per document with authorize_document for this caller."
              wide
            >
              {overview.corpus.available ? (
                overview.corpus.documents.length ? (
                  <div className="studio__table">
                    <div className="studio__row studio__row--head studio__row--corpus">
                      <span>Document</span>
                      <span>Type / version</span>
                      <span>Tenant / ACL</span>
                      <span>Size</span>
                    </div>
                    {overview.corpus.documents.map((item) => (
                      <div className="studio__row studio__row--corpus" key={item.id}>
                        <div className="studio__cell-stack">
                          <strong>{item.title || item.id}</strong>
                          <code>{item.id}</code>
                        </div>
                        <div className="studio__cell-stack">
                          <span>{item.source_type}</span>
                          <span className="studio__muted">v{item.version}</span>
                        </div>
                        <div className="studio__cell-stack">
                          <span>{item.tenant_id}</span>
                          <TagList values={item.acl_tags} />
                        </div>
                        <span>{formatBytes(item.size_bytes)}</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <EmptyState title="No accessible corpus documents.">
                    The manifest yielded no documents allowed for this caller.
                  </EmptyState>
                )
              ) : (
                <UnavailableNotice
                  title="Corpus manifest unavailable"
                  reason={overview.corpus.reason || 'Corpus manifest could not be loaded.'}
                />
              )}
              {overview.corpus.note ? (
                <p className="studio__muted">{overview.corpus.note}</p>
              ) : null}
            </StudioCard>

            <StudioCard
              title="Settings"
              subtitle="Live RAG settings resolved by the runtime (no secrets)."
            >
              <KeyValueList data={overview.settings} />
            </StudioCard>
          </div>

          <div className="studio__grid studio__grid--two">
            <StudioCard
              title="Upload document"
              subtitle="Markdown, HTML, plain text, or base64 PDF up to 2 MB. Stored in this process only."
            >
              <form className="studio__form" onSubmit={(event) => void handleUpload(event)}>
                <label className="studio__field">
                  <span>Filename</span>
                  <input
                    type="text"
                    value={uploadFilename}
                    onChange={(event) => setUploadFilename(event.target.value)}
                    placeholder="vpn-guide.md"
                    maxLength={160}
                    required
                  />
                </label>
                <label className="studio__field">
                  <span>Choose file (.md, .html, .txt, .pdf)</span>
                  <input
                    type="file"
                    accept=".md,.markdown,.html,.htm,.txt,.pdf"
                    onChange={(event) => void handleFileSelected(event)}
                  />
                </label>
                {uploadBase64 ? (
                  <p className="studio__muted">
                    Selected binary file is staged as base64 ({formatBytes(Math.round((uploadBase64.length * 3) / 4))}).
                  </p>
                ) : (
                  <label className="studio__field">
                    <span>Or paste document text</span>
                    <textarea
                      rows={5}
                      value={uploadContent}
                      onChange={(event) => setUploadContent(event.target.value)}
                      placeholder={'# VPN Guide\n\nConnect through the corporate gateway...'}
                    />
                  </label>
                )}
                <div className="studio__form-actions">
                  <button
                    type="submit"
                    className="studio__button"
                    disabled={uploadBusy || (!uploadContent.trim() && !uploadBase64)}
                  >
                    {uploadBusy ? 'Uploading…' : 'Upload document'}
                  </button>
                  {uploadBase64 ? (
                    <button
                      type="button"
                      className="studio__button studio__button--ghost"
                      onClick={() => setUploadBase64('')}
                    >
                      Clear file
                    </button>
                  ) : null}
                </div>
              </form>
              {uploadError ? <InlineError message={uploadError} /> : null}
              {uploadResult ? (
                <div className="studio__list-item">
                  <div className="studio__row-between">
                    <strong>{uploadResult.filename}</strong>
                    <StudioPill tone="ok">Uploaded</StudioPill>
                  </div>
                  <span className="studio__muted">
                    {uploadResult.document_id} · {uploadResult.chunk_count} chunks ·{' '}
                    {formatTokens(uploadResult.token_estimate)} tokens ·{' '}
                    {formatBytes(uploadResult.size_bytes)}
                  </span>
                </div>
              ) : null}
            </StudioCard>

            <StudioCard
              title="Caller uploads"
              subtitle={`${overview.uploads.count} document(s) accessible to this caller only.`}
            >
              {uploads.length ? (
                <div className="studio__list">
                  {uploads.map((item) => (
                    <div className="studio__list-item" key={item.document_id}>
                      <div className="studio__row-between">
                        <strong>{item.filename || item.title}</strong>
                        <StudioPill tone="info">{item.source_type}</StudioPill>
                      </div>
                      <code>{item.document_id}</code>
                      <span className="studio__muted">
                        {item.chunk_count} chunks · {formatTokens(item.token_estimate)} tokens ·{' '}
                        {formatBytes(item.size_bytes)} · {valueText(item.uploaded_at)}
                      </span>
                      <div className="studio__tags">
                        <span className="studio__tag">tenant {item.tenant_id}</span>
                        {item.acl_tags.map((tag) => (
                          <span className="studio__tag" key={tag}>
                            {tag}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <EmptyState title="No uploads for this access context.">
                  Upload a document above to run chunking, embedding, and retrieval
                  experiments on it.
                </EmptyState>
              )}
              {uploadsMeta?.note ? (
                <p className="studio__muted">{uploadsMeta.note}</p>
              ) : null}
            </StudioCard>
          </div>

          <StudioCard
            title="Chunking strategy comparison"
            subtitle={`${overview.chunking.strategies.length} strategies available; semantic stays fail-closed until implemented.`}
            wide
          >
            <form className="studio__form" onSubmit={(event) => void handleChunking(event)}>
              <div className="studio__form-row">
                <label className="studio__field">
                  <span>Document</span>
                  <select
                    value={chunkDocumentId}
                    onChange={(event) => setChunkDocumentId(event.target.value)}
                  >
                    <option value="">Select a document…</option>
                    {documentOptions.map((item) => (
                      <option value={item.id} key={item.id}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="studio__field studio__field--narrow">
                  <span>Chunk size (optional)</span>
                  <input
                    type="number"
                    min={1}
                    max={20000}
                    value={chunkSize}
                    onChange={(event) => setChunkSize(event.target.value)}
                    placeholder="default"
                  />
                </label>
                <label className="studio__field studio__field--narrow">
                  <span>Overlap (optional)</span>
                  <input
                    type="number"
                    min={0}
                    max={20000}
                    value={chunkOverlap}
                    onChange={(event) => setChunkOverlap(event.target.value)}
                    placeholder="default"
                  />
                </label>
              </div>
              <div className="studio__checks">
                {overview.chunking.strategies.map((strategy) => (
                  <label
                    className={classNames(
                      'studio__check',
                      !strategy.available && 'studio__check--disabled',
                    )}
                    key={strategy.strategy}
                    title={strategy.reason || 'Available'}
                  >
                    <input
                      type="checkbox"
                      checked={chunkStrategies.includes(strategy.strategy)}
                      onChange={() => toggleStrategy(strategy.strategy)}
                    />
                    <span>{strategy.strategy}</span>
                    <StudioPill tone={strategy.available ? 'ok' : 'danger'}>
                      {strategy.available ? 'available' : 'fail-closed'}
                    </StudioPill>
                  </label>
                ))}
              </div>
              <p className="studio__muted">
                Fail-closed: {overview.chunking.fail_closed.join(', ') || 'none'}.
                Each run executes the real chunker with the supplied overrides.
              </p>
              <div className="studio__form-actions">
                <button type="submit" className="studio__button" disabled={chunkBusy}>
                  {chunkBusy ? 'Running chunkers…' : 'Run chunking comparison'}
                </button>
              </div>
            </form>
            {chunkError ? <InlineError message={chunkError} /> : null}
            {chunkRun ? (
              <>
                <div className="studio__stats">
                  <StudioStat label="Strategies run" value={chunkRun.strategies.length} />
                  <StudioStat label="Total latency" value={formatMs(chunkRun.latency_ms)} />
                  <StudioStat label="Source" value={chunkRun.measurement.source} />
                  <StudioStat
                    label="Process local"
                    value={chunkRun.measurement.process_local ? 'Yes' : 'No'}
                  />
                </div>
                <div className="studio__list">
                  {chunkRun.strategies.map((strategy) => (
                    <div className="studio__list-item" key={strategy.strategy}>
                      <div className="studio__row-between">
                        <strong>{strategy.strategy}</strong>
                        <StudioPill tone={strategy.available ? 'ok' : 'danger'}>
                          {strategy.available ? 'Executed' : 'Fail-closed'}
                        </StudioPill>
                      </div>
                      {strategy.available ? (
                        <div className="studio__checks">
                          <span className="studio__tag">{strategy.chunk_count} chunks</span>
                          <span className="studio__tag">{strategy.total_chars} chars</span>
                          <span className="studio__tag">
                            {formatTokens(strategy.total_tokens)} tokens
                          </span>
                          <span className="studio__tag">{formatMs(strategy.latency_ms)}</span>
                          {typeof strategy.avg_chars === 'number' ? (
                            <span className="studio__tag">avg {strategy.avg_chars} chars</span>
                          ) : null}
                        </div>
                      ) : (
                        <p className="studio__muted">{strategy.reason}</p>
                      )}
                      {strategy.chunks.length ? (
                        <div className="studio__table">
                          <div className="studio__row studio__row--head studio__row--chunks">
                            <span>#</span>
                            <span>Section / page</span>
                            <span>Chars / tokens</span>
                            <span>Preview</span>
                          </div>
                          {strategy.chunks.map((chunk) => (
                            <div className="studio__row studio__row--chunks" key={chunk.chunk_id}>
                              <span>{chunk.ordinal}</span>
                              <div className="studio__cell-stack">
                                <span>{chunk.section || '—'}</span>
                                <span className="studio__muted">
                                  {chunk.page !== null ? `page ${chunk.page}` : 'no page'}
                                </span>
                              </div>
                              <div className="studio__cell-stack">
                                <span>{chunk.char_count} chars</span>
                                <span className="studio__muted">
                                  {formatTokens(chunk.token_estimate)} tokens
                                </span>
                              </div>
                              <div className="studio__cell-stack">
                                <span className="studio__mono">
                                  {truncate(chunk.preview, 150)}
                                  {chunk.preview_truncated ? '…' : ''}
                                </span>
                                {chunk.parent_context_available ? (
                                  <span className="studio__muted">parent context available</span>
                                ) : null}
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : null}
                      {strategy.available && strategy.chunk_count > strategy.chunks.length ? (
                        <p className="studio__muted">
                          Showing first {strategy.chunks.length} of {strategy.chunk_count} chunks.
                        </p>
                      ) : null}
                    </div>
                  ))}
                </div>
              </>
            ) : null}
          </StudioCard>

          <StudioCard
            title="Embedding comparison"
            subtitle="Offline fake-hash probes are measured locally; live Gemini stays blocked unless enabled and credentialed."
            wide
          >
            <form className="studio__form" onSubmit={(event) => void handleEmbedding(event)}>
              <div className="studio__checks">
                <label className="studio__check">
                  <input
                    type="radio"
                    name="embed-mode"
                    checked={embedMode === 'texts'}
                    onChange={() => setEmbedMode('texts')}
                  />
                  <span>Sample texts</span>
                </label>
                <label className="studio__check">
                  <input
                    type="radio"
                    name="embed-mode"
                    checked={embedMode === 'document'}
                    onChange={() => setEmbedMode('document')}
                  />
                  <span>Document samples</span>
                </label>
              </div>
              {embedMode === 'texts' ? (
                <label className="studio__field">
                  <span>Sample texts (one per line, max 8)</span>
                  <textarea
                    rows={4}
                    value={embedText}
                    onChange={(event) => setEmbedText(event.target.value)}
                  />
                </label>
              ) : (
                <label className="studio__field">
                  <span>Document</span>
                  <select
                    value={embedDocumentId}
                    onChange={(event) => setEmbedDocumentId(event.target.value)}
                  >
                    <option value="">Select a document…</option>
                    {documentOptions.map((item) => (
                      <option value={item.id} key={item.id}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <div className="studio__form-row">
                <label className="studio__field">
                  <span>Query</span>
                  <input
                    type="text"
                    value={embedQuery}
                    onChange={(event) => setEmbedQuery(event.target.value)}
                    maxLength={8000}
                  />
                </label>
                <div className="studio__field studio__field--narrow">
                  <span>Dimensions</span>
                  <div className="studio__checks">
                    {availableDimensions.map((dim) => (
                      <label className="studio__check" key={dim}>
                        <input
                          type="checkbox"
                          checked={embedDimensions.includes(dim)}
                          onChange={() => toggleDimension(dim)}
                        />
                        <span>{dim}</span>
                      </label>
                    ))}
                  </div>
                </div>
              </div>
              <div className="studio__form-actions">
                <button type="submit" className="studio__button" disabled={embedBusy}>
                  {embedBusy ? 'Measuring embeddings…' : 'Compare embeddings'}
                </button>
              </div>
            </form>
            {embedError ? <InlineError message={embedError} /> : null}
            <div className="studio__grid studio__grid--two">
              <div className="studio__notice">
                <div>
                  <strong>Offline candidates</strong>
                  <p>
                    {overview.embeddings.offline.available
                      ? `${overview.embeddings.offline.model} · ${overview.embeddings.offline.note || ''}`
                      : 'No offline embedding provider is available.'}
                  </p>
                </div>
              </div>
              <UnavailableNotice
                title="Live embedding probe"
                reason={
                  overview.embeddings.live.available
                    ? `Live ${overview.embeddings.live.provider} calls are permitted and credentialed.`
                    : overview.embeddings.live.reason ||
                      'Live provider calls are disabled in this runtime.'
                }
              />
            </div>
            {embedResult ? (
              <>
                <p className="studio__muted">
                  Source: {embedResult.source} · {embedResult.sample_count} sample(s) · query “{embedResult.query}”
                </p>
                <div className="studio__table">
                  <div className="studio__row studio__row--head studio__row--embeddings">
                    <span>Provider / model</span>
                    <span>Status</span>
                    <span>Latency</span>
                    <span>Similarity</span>
                    <span>Storage</span>
                  </div>
                  {embedResult.candidates.map((candidate, index) => (
                    <div
                      className="studio__row studio__row--embeddings"
                      key={`${candidate.provider}-${candidate.model}-${candidate.dimensions}-${index}`}
                    >
                      <div className="studio__cell-stack">
                        <strong>{candidate.provider} · {candidate.model}</strong>
                        <span className="studio__muted">
                          {candidate.dimensions} dims
                          {candidate.live ? ' · live' : ' · offline'}
                        </span>
                      </div>
                      <div className="studio__cell-stack">
                        <StudioPill tone={candidate.available ? 'ok' : 'warn'}>
                          {candidate.available ? 'Measured' : 'Unavailable'}
                        </StudioPill>
                        {candidate.reason ? (
                          <span className="studio__muted">{candidate.reason}</span>
                        ) : candidate.note ? (
                          <span className="studio__muted">{candidate.note}</span>
                        ) : null}
                      </div>
                      <div className="studio__cell-stack">
                        {candidate.available ? (
                          <>
                            <span>total {formatMs(candidate.latency_ms)}</span>
                            <span className="studio__muted">
                              doc {formatMs(candidate.document_latency_ms)} · query{' '}
                              {formatMs(candidate.query_latency_ms)}
                            </span>
                          </>
                        ) : (
                          <span className="studio__muted">—</span>
                        )}
                      </div>
                      <div className="studio__cell-stack">
                        {candidate.available ? (
                          <>
                            <span>avg {candidate.avg_similarity ?? '—'}</span>
                            <span className="studio__muted">
                              top {candidate.top_match ? `#${candidate.top_match.index} (${candidate.top_match.similarity})` : '—'}
                            </span>
                          </>
                        ) : (
                          <span className="studio__muted">—</span>
                        )}
                      </div>
                      <div className="studio__cell-stack">
                        {candidate.available ? (
                          <>
                            <span>{formatBytes(candidate.storage_bytes_estimate)} est.</span>
                            <span className="studio__muted">
                              {formatBytes(candidate.vector_bytes_estimate)} / vector · norm{' '}
                              {candidate.vector_norm ?? '—'}
                            </span>
                          </>
                        ) : (
                          <span className="studio__muted">—</span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
                <p className="studio__muted">{embedResult.note}</p>
              </>
            ) : null}
          </StudioCard>

          <StudioCard
            title="Vector store inspection"
            subtitle="Read-only index metadata and ACL-filtered documents, never raw embeddings."
            wide
            actions={
              <button
                type="button"
                className="studio__button studio__button--ghost studio__button--small"
                onClick={vector.reload}
                disabled={vector.busy}
              >
                Refresh store
              </button>
            }
          >
            {vector.error ? <InlineError message={vector.error} onRetry={vector.reload} /> : null}
            {vector.busy && !vector.data ? (
              <div className="studio__loading">
                <span className="spinner" aria-hidden="true" />
                Inspecting vector stores…
              </div>
            ) : null}
            {vector.data ? (
              <>
                <div className="studio__grid studio__grid--two">
                  <div className="studio__list-item">
                    <div className="studio__row-between">
                      <strong>FAISS</strong>
                      <StudioPill tone={vector.data.faiss.available ? 'ok' : 'warn'}>
                        {vector.data.faiss.available ? 'Available' : 'Unavailable'}
                      </StudioPill>
                    </div>
                    {vector.data.faiss.available ? (
                      <>
                        <div className="studio__checks">
                          <span className="studio__tag">
                            {formatNumber(vector.data.faiss.index?.total_vectors ?? 0)} vectors
                          </span>
                          <span className="studio__tag">
                            {formatNumber(vector.data.faiss.index?.dimension ?? 0)} dims
                          </span>
                          <span className="studio__tag">
                            {vector.data.faiss.accessible_document_count ?? 0} accessible docs
                          </span>
                          <span className="studio__tag">
                            {vector.data.faiss.accessible_chunk_count ?? 0} authorized chunks
                          </span>
                          <span className="studio__tag">
                            {vector.data.faiss.denied_chunk_count ?? 0} denied chunks
                          </span>
                        </div>
                        {vector.data.faiss.documents?.length ? (
                          <div className="studio__table">
                            <div className="studio__row studio__row--head studio__row--vectors">
                              <span>Document</span>
                              <span>Tenant</span>
                              <span>ACL</span>
                              <span>Chunks</span>
                            </div>
                            {vector.data.faiss.documents.map((doc) => (
                              <div className="studio__row studio__row--vectors" key={doc.document_id}>
                                <div className="studio__cell-stack">
                                  <strong>{doc.title || doc.document_id}</strong>
                                  <code>{doc.document_id}</code>
                                </div>
                                <span>{doc.tenant_id}</span>
                                <TagList values={doc.acl_tags} />
                                <span>{doc.chunk_count}</span>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <p className="studio__muted">No authorized documents in this index.</p>
                        )}
                        {vector.data.faiss.note ? (
                          <p className="studio__muted">{vector.data.faiss.note}</p>
                        ) : null}
                      </>
                    ) : (
                      <p className="studio__muted">
                        {vector.data.faiss.reason || 'No FAISS vector store attached.'}
                      </p>
                    )}
                  </div>

                  <div className="studio__list-item">
                    <div className="studio__row-between">
                      <strong>pgvector</strong>
                      <StudioPill tone={vector.data.pgvector.available ? 'ok' : 'warn'}>
                        {vector.data.pgvector.available ? 'Available' : 'Unavailable'}
                      </StudioPill>
                    </div>
                    <dl className="studio__kv">
                      <div className="studio__kv-row">
                        <dt>Backend</dt>
                        <dd>{vector.data.pgvector.backend}</dd>
                      </div>
                      <div className="studio__kv-row">
                        <dt>Configured</dt>
                        <dd>{vector.data.pgvector.configured ? 'Yes' : 'No'}</dd>
                      </div>
                      <div className="studio__kv-row">
                        <dt>Schema</dt>
                        <dd>{vector.data.pgvector.schema}</dd>
                      </div>
                    </dl>
                    {vector.data.pgvector.reason ? (
                      <p className="studio__muted">{vector.data.pgvector.reason}</p>
                    ) : null}
                    {vector.data.pgvector.status ? (
                      <details className="studio__details">
                        <summary>Status detail</summary>
                        <KeyValueList data={asRecord(vector.data.pgvector.status)} />
                      </details>
                    ) : null}
                  </div>
                </div>

                <div className="studio__list-item">
                  <div className="studio__row-between">
                    <strong>Caller upload chunk index</strong>
                    <StudioPill tone="info">
                      {vector.data.uploads.count} doc(s) · {vector.data.uploads.chunk_count} chunks
                    </StudioPill>
                  </div>
                  <p className="studio__muted">
                    {formatTokens(vector.data.uploads.token_estimate)} tokens across uploads for this
                    caller only (process-local). Policy {vector.data.policy_version}.
                  </p>
                </div>
              </>
            ) : null}
          </StudioCard>

          <StudioCard
            title="Retrieval playground"
            subtitle="Execute real retrieval against the configured retriever, your uploads, or both."
            wide
          >
            <form className="studio__form" onSubmit={(event) => void handleRetrieval(event)}>
              <label className="studio__field">
                <span>Query</span>
                <input
                  type="text"
                  value={retrievalQuery}
                  onChange={(event) => setRetrievalQuery(event.target.value)}
                  maxLength={2000}
                  required
                />
              </label>
              <div className="studio__form-row">
                <label className="studio__field studio__field--narrow">
                  <span>Top k</span>
                  <input
                    type="number"
                    min={1}
                    max={20}
                    value={retrievalK}
                    onChange={(event) => setRetrievalK(event.target.value)}
                  />
                </label>
                <label className="studio__field">
                  <span>Source</span>
                  <select
                    value={retrievalSource}
                    onChange={(event) =>
                      setRetrievalSource(event.target.value as 'configured' | 'uploads' | 'both')
                    }
                  >
                    <option value="configured">Configured retriever</option>
                    <option value="uploads">Caller uploads</option>
                    <option value="both">Both</option>
                  </select>
                </label>
                <label className="studio__field">
                  <span>Technique</span>
                  <select
                    value={retrievalTechnique}
                    onChange={(event) => setRetrievalTechnique(event.target.value)}
                  >
                    {RETRIEVAL_TECHNIQUES.map((item) => (
                      <option value={item.value} key={item.value}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <div className="studio__form-actions">
                <button type="submit" className="studio__button" disabled={retrievalBusy}>
                  {retrievalBusy ? 'Querying…' : 'Run retrieval'}
                </button>
              </div>
            </form>
            {retrievalError ? <InlineError message={retrievalError} /> : null}
            {retrievalResult ? (
              <>
                {!retrievalResult.available ? (
                  <UnavailableNotice
                    title="Retrieval unavailable"
                    reason={retrievalResult.reason || 'No retriever is available for this query.'}
                  />
                ) : (
                  <>
                    <div className="studio__stats">
                      <StudioStat label="Hits" value={retrievalResult.hit_count ?? retrievalResult.hits.length} />
                      <StudioStat label="Latency" value={formatMs(retrievalResult.latency_ms)} />
                      <StudioStat label="Backend" value={retrievalResult.backend || '—'} />
                      <StudioStat
                        label="Top score"
                        value={
                          retrievalResult.top_score === null || retrievalResult.top_score === undefined
                            ? '—'
                            : valueText(retrievalResult.top_score)
                        }
                      />
                      <StudioStat label="Candidates" value={retrievalResult.candidate_count ?? 0} />
                      <StudioStat label="Denied chunks" value={retrievalResult.denied_count ?? 0} />
                      <StudioStat
                        label="Fallback"
                        value={
                          <StudioPill tone={retrievalResult.fallback_used ? 'warn' : 'ok'}>
                            {retrievalResult.fallback_used ? 'Used' : 'No'}
                          </StudioPill>
                        }
                      />
                      <StudioStat
                        label="Technique"
                        value={retrievalResult.technique}
                      />
                    </div>
                    <div className="studio__checks">
                      <TagList values={retrievalResult.sources_used ?? []} emptyLabel="No sources" />
                      {retrievalResult.rewritten_query ? (
                        <span className="studio__tag">
                          rewritten: {retrievalResult.rewritten_query}
                        </span>
                      ) : null}
                      {(retrievalResult.subqueries ?? []).map((subquery) => (
                        <span className="studio__tag" key={subquery}>
                          subquery: {subquery}
                        </span>
                      ))}
                      {retrievalResult.primary_error_category ? (
                        <span className="studio__tag">
                          fallback error: {retrievalResult.primary_error_category}
                        </span>
                      ) : null}
                    </div>
                    {retrievalResult.hits.length ? (
                      <div className="studio__list">
                        {retrievalResult.hits.map((hit, index) => (
                          <div className="studio__list-item" key={hit.chunk_id || `${hit.document_id}-${index}`}>
                            <div className="studio__row-between">
                              <strong>
                                #{hit.rank ?? index + 1} · {hit.title || hit.document_id}
                              </strong>
                              <span className="studio__checks">
                                {hit.score !== undefined && hit.score !== null ? (
                                  <StudioPill tone="info">score {hit.score}</StudioPill>
                                ) : null}
                                {hit.backend ? <StudioPill tone="muted">{hit.backend}</StudioPill> : null}
                              </span>
                            </div>
                            <span className="studio__muted">
                              {hit.document_id} · v{hit.version}
                              {hit.section ? ` · ${hit.section}` : ''}
                              {hit.page !== undefined ? ` · page ${hit.page}` : ''}
                            </span>
                            <span>{truncate(hit.snippet || '', 400)}</span>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <EmptyState title="No hits returned.">
                        The retriever completed with zero hits for this query.
                      </EmptyState>
                    )}
                    {retrievalResult.notes?.length ? (
                      <ul className="studio__notes">
                        {retrievalResult.notes.map((note) => (
                          <li key={note}>{note}</li>
                        ))}
                      </ul>
                    ) : null}
                    <p className="studio__muted">
                      Policy {retrievalResult.policy_version} · corpus size{' '}
                      {retrievalResult.corpus?.size ?? 0} · configured backend{' '}
                      {retrievalResult.corpus?.configured_backend || '—'}
                      {retrievalResult.process_local ? ' · process-local execution' : ''}
                    </p>
                  </>
                )}
              </>
            ) : null}
          </StudioCard>
        </>
      ) : null}
    </div>
  )
}
