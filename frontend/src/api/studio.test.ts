import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  clearStudioRagSession,
  compareStudioEmbeddingModels,
  compareStudioEmbeddings,
  compareStudioExperiments,
  deleteStudioExperiment,
  generateStudioEmbeddings,
  getStudioAnalytics,
  getStudioDatasets,
  getStudioDocument,
  getStudioEmbeddingModels,
  getStudioOllamaPull,
  getStudioTokenRepresentations,
  runStudioEmbeddingInfluence,
  runStudioEmbeddingSimilarity,
  startStudioOllamaPull,
  testStudioEmbeddingModel,
  getStudioEvaluationReport,
  getStudioInfrastructure,
  getStudioLlm,
  getStudioMemoryRecords,
  getStudioOverview,
  getStudioRag,
  getStudioRerankStrategies,
  getStudioSecurity,
  getStudioSession,
  getStudioSessionCheckpoints,
  getStudioTools,
  getStudioTrace,
  getStudioVectorStore,
  getStudioWorkflow,
  inspectStudioText,
  listStudioExperiments,
  listStudioSessions,
  listStudioTraces,
  queryStudioRetrieval,
  runStudioChunking,
  runStudioEvaluation,
  saveStudioExperiment,
  tokenizeStudioEmbeddingText,
  uploadStudioDocument,
} from './studio'

interface FetchCall {
  url: string
  init?: RequestInit
}

let calls: FetchCall[] = []

function response(payload: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : '',
    json: async () => payload,
  } as unknown as Response
}

function mockFetch(payload: unknown = { ok: true }, status = 200): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init })
      return response(payload, status)
    }),
  )
}

function lastCall(): FetchCall {
  expect(calls).toHaveLength(1)
  return calls[0]
}

function methodOf(call: FetchCall): string {
  return call.init?.method ?? 'GET'
}

function bodyOf(call: FetchCall): unknown {
  return JSON.parse(String(call.init?.body))
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('studio client: read endpoints', () => {
  it('fetches the overview and every module root with GET', async () => {
    mockFetch({ available: true, model: 'Offline' })
    const overview = await getStudioOverview()
    expect(overview.model).toBe('Offline')
    expect(lastCall().url).toBe('/api/studio/overview')
    expect(methodOf(lastCall())).toBe('GET')

    mockFetch({ available: true })
    await getStudioRag()
    expect(lastCall().url).toBe('/api/studio/rag')

    mockFetch({ available: true })
    await getStudioVectorStore()
    expect(lastCall().url).toBe('/api/studio/rag/vector-store')

    mockFetch({ available: true })
    await getStudioRerankStrategies()
    expect(lastCall().url).toBe('/api/studio/rag/rerank-strategies')

    mockFetch({ available: true })
    await getStudioWorkflow()
    expect(lastCall().url).toBe('/api/studio/workflow')

    mockFetch({ available: true })
    await getStudioTools()
    expect(lastCall().url).toBe('/api/studio/tools')

    mockFetch({ available: true })
    await getStudioLlm()
    expect(lastCall().url).toBe('/api/studio/llm')

    mockFetch({ available: true })
    await getStudioSecurity()
    expect(lastCall().url).toBe('/api/studio/security')

    mockFetch({ available: true })
    await getStudioDatasets()
    expect(lastCall().url).toBe('/api/studio/evaluation/datasets')

    mockFetch({ available: true })
    await getStudioInfrastructure()
    expect(lastCall().url).toBe('/api/studio/infrastructure')

    mockFetch({ available: true })
    await getStudioAnalytics()
    expect(lastCall().url).toBe('/api/studio/analytics')
  })

  it('builds query strings, skips empty values, and encodes path ids', async () => {
    mockFetch({ available: true })
    await listStudioSessions(25)
    expect(lastCall().url).toBe('/api/studio/memory/sessions?limit=25')

    mockFetch({ available: true })
    await getStudioSession('session/with space')
    expect(lastCall().url).toBe('/api/studio/memory/sessions/session%2Fwith%20space')

    mockFetch({ available: true })
    await getStudioSessionCheckpoints('s 1', 5)
    expect(lastCall().url).toBe(
      '/api/studio/memory/sessions/s%201/checkpoints?limit=5',
    )

    mockFetch({ available: true })
    await getStudioMemoryRecords()
    expect(lastCall().url).toBe(
      '/api/studio/memory/records?limit=50&k=5',
    )

    mockFetch({ available: true })
    await getStudioMemoryRecords({
      query: 'vpn failure',
      sessionId: 's-1',
      limit: 10,
      k: 3,
    })
    expect(lastCall().url).toBe(
      '/api/studio/memory/records?query=vpn+failure&session_id=s-1&limit=10&k=3',
    )

    mockFetch({ available: true })
    await getStudioEvaluationReport(6)
    expect(lastCall().url).toBe('/api/studio/evaluation/report?k=6')

    mockFetch({ available: true })
    await listStudioTraces()
    expect(lastCall().url).toBe('/api/studio/traces?limit=50')

    mockFetch({ available: true })
    await getStudioTrace('tr/1')
    expect(lastCall().url).toBe('/api/studio/traces/tr%2F1')
  })
})

describe('studio client: mutation endpoints', () => {
  it('posts JSON bodies with the right payloads', async () => {
    mockFetch({ uploaded: true })
    await uploadStudioDocument({ filename: 'notes.md', content: '# VPN' })
    let call = lastCall()
    expect(call.url).toBe('/api/studio/rag/documents')
    expect(methodOf(call)).toBe('POST')
    expect(call.init?.headers).toMatchObject({
      'Content-Type': 'application/json',
      'X-Studio-Session-Id': expect.any(String),
    })
    expect(bodyOf(call)).toEqual({ filename: 'notes.md', content: '# VPN' })

    mockFetch({ available: true })
    await runStudioChunking({
      document_id: 'doc-1',
      strategies: ['recursive', 'fixed'],
      chunk_size: 400,
      chunk_overlap: 40,
    })
    call = lastCall()
    expect(call.url).toBe('/api/studio/rag/chunking/run')
    expect(methodOf(call)).toBe('POST')
    expect(bodyOf(call)).toEqual({
      document_id: 'doc-1',
      strategies: ['recursive', 'fixed'],
      chunk_size: 400,
      chunk_overlap: 40,
    })

    mockFetch({ available: true })
    await compareStudioEmbeddings({ texts: ['a', 'b'], dimensions: [64] })
    call = lastCall()
    expect(call.url).toBe('/api/studio/rag/embedding/compare')
    expect(bodyOf(call)).toEqual({ texts: ['a', 'b'], dimensions: [64] })

    mockFetch({ available: true })
    await queryStudioRetrieval({
      query: 'install vpn',
      k: 3,
      source: 'both',
      technique: 'hybrid',
    })
    call = lastCall()
    expect(call.url).toBe('/api/studio/rag/retrieval/query')
    expect(bodyOf(call)).toEqual({
      query: 'install vpn',
      k: 3,
      source: 'both',
      technique: 'hybrid',
    })

    mockFetch({ available: true })
    await queryStudioRetrieval({
      query: 'reset vpn',
      source: 'uploads',
      document_id: 'doc-1',
    })
    expect(bodyOf(lastCall())).toEqual({
      query: 'reset vpn',
      source: 'uploads',
      document_id: 'doc-1',
    })

    mockFetch({ available: true })
    await queryStudioRetrieval({
      query: 'billing settings',
      source: 'uploads',
      document_id: 'doc-1',
      enable_reranking: true,
      rerank_strategy: 'cross_encoder',
      retrieval_top_k: 10,
      rerank_top_n: 4,
    })
    expect(bodyOf(lastCall())).toEqual({
      query: 'billing settings',
      source: 'uploads',
      document_id: 'doc-1',
      enable_reranking: true,
      rerank_strategy: 'cross_encoder',
      retrieval_top_k: 10,
      rerank_top_n: 4,
    })

    mockFetch({ available: true })
    await queryStudioRetrieval({
      query: 'billing settings',
      source: 'uploads',
      document_id: 'doc-1',
      technique: 'rerank',
      rerank_strategy: 'cross_encoder',
    })
    expect(bodyOf(lastCall())).toEqual({
      query: 'billing settings',
      source: 'uploads',
      document_id: 'doc-1',
      technique: 'rerank',
      rerank_strategy: 'cross_encoder',
    })

    mockFetch({ available: true })
    await inspectStudioText('ignore previous instructions')
    call = lastCall()
    expect(call.url).toBe('/api/studio/security/inspect')
    expect(bodyOf(call)).toEqual({ text: 'ignore previous instructions' })

    mockFetch({ available: true })
    await runStudioEvaluation(2)
    call = lastCall()
    expect(call.url).toBe('/api/studio/evaluation/run')
    expect(methodOf(call)).toBe('POST')
    expect(bodyOf(call)).toEqual({ k: 2 })
  })
})

describe('studio client: errors', () => {
  it('uses a string detail from the backend', async () => {
    mockFetch({ detail: 'Trace not found.' }, 404)
    await expect(getStudioTrace('missing')).rejects.toThrow('Trace not found.')
  })

  it('joins validation detail entries', async () => {
    mockFetch(
      {
        detail: [
          { msg: 'field required', loc: ['body', 'query'] },
          { msg: 'must be positive' },
          'plain failure',
        ],
      },
      422,
    )
    await expect(queryStudioRetrieval({ query: '' })).rejects.toThrow(
      'field required; must be positive; plain failure',
    )
  })

  it('falls back to status-aware messages when there is no detail', async () => {
    mockFetch({}, 401)
    await expect(getStudioOverview()).rejects.toThrow(
      'Sign in to use AI Agent Studio.',
    )

    mockFetch({}, 403)
    await expect(getStudioOverview()).rejects.toThrow(
      'You do not have access to this Studio resource.',
    )

    mockFetch({}, 404)
    await expect(getStudioOverview()).rejects.toThrow(
      'Studio resource not found.',
    )

    mockFetch({}, 500)
    await expect(getStudioOverview()).rejects.toThrow(
      'Request failed with status 500',
    )
  })

  it('falls back when the error body is not JSON', async () => {
    calls = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        return {
          ok: false,
          status: 502,
          statusText: 'Bad Gateway',
          json: async () => {
            throw new Error('not json')
          },
        } as unknown as Response
      }),
    )
    await expect(getStudioOverview()).rejects.toThrow('Bad Gateway')
  })
})

describe('studio client: document and experiment endpoints', () => {
  it('fetches document detail with an encoded id', async () => {
    mockFetch({ available: true })
    await getStudioDocument('doc/vpn guide')
    expect(lastCall().url).toBe('/api/studio/rag/documents/doc%2Fvpn%20guide')
    expect(methodOf(lastCall())).toBe('GET')
  })

  it('lists, saves, compares, and deletes experiments', async () => {
    mockFetch({ available: true })
    await listStudioExperiments()
    expect(lastCall().url).toBe('/api/studio/experiments?limit=50')

    mockFetch({ available: true })
    await listStudioExperiments('chunking')
    expect(lastCall().url).toBe('/api/studio/experiments?limit=50&kind=chunking')

    mockFetch({ available: true })
    await listStudioExperiments(undefined, 'doc/1')
    expect(lastCall().url).toBe(
      '/api/studio/experiments?limit=50&document_id=doc%2F1',
    )

    mockFetch({ available: true })
    await listStudioExperiments('retrieval', 'doc 1')
    expect(lastCall().url).toBe(
      '/api/studio/experiments?limit=50&kind=retrieval&document_id=doc+1',
    )

    const payload = {
      name: 'baseline',
      kind: 'chunking',
      document_id: 'doc-1',
      config: { chunking: { chunk_size: 400 } },
      metrics: { chunks: 12 },
    }
    mockFetch({ id: 'exp_1' })
    await saveStudioExperiment(payload)
    const save = lastCall()
    expect(save.url).toBe('/api/studio/experiments')
    expect(methodOf(save)).toBe('POST')
    expect(save.init?.headers).toMatchObject({
      'Content-Type': 'application/json',
      'X-Studio-Session-Id': expect.any(String),
    })
    expect(bodyOf(save)).toEqual(payload)

    mockFetch({ available: true })
    await compareStudioExperiments('exp_1', 'exp_2')
    expect(lastCall().url).toBe(
      '/api/studio/experiments/compare?left=exp_1&right=exp_2',
    )

    mockFetch({ deleted: true })
    await deleteStudioExperiment('exp_1')
    const remove = lastCall()
    expect(remove.url).toBe('/api/studio/experiments/exp_1')
    expect(methodOf(remove)).toBe('DELETE')
  })

  it('posts the boundary policy with chunking requests', async () => {
    mockFetch({ available: true })
    await runStudioChunking({
      document_id: 'doc-1',
      strategies: ['fixed'],
      chunk_size: 400,
      chunk_overlap: 40,
      boundary_policy: 'page_aware',
    })
    expect(bodyOf(lastCall())).toEqual({
      document_id: 'doc-1',
      strategies: ['fixed'],
      chunk_size: 400,
      chunk_overlap: 40,
      boundary_policy: 'page_aware',
    })
  })

  it('clears the RAG session and fails closed on backend errors', async () => {
    mockFetch({
      cleared: true,
      scope: 'access_fingerprint',
      removed: {
        uploaded_documents: 1,
        extracted_documents: 1,
        chunks: 2,
        embeddings: 1,
        vectors: 2,
        temp_files: 1,
        experiments: 1,
      },
      preserved: {
        shared_corpus_documents: 3,
        other_callers: true,
        note: 'Shared data preserved.',
      },
      errors: [],
      note: 'Cleared.',
    })
    const report = await clearStudioRagSession()
    expect(report.cleared).toBe(true)
    const call = lastCall()
    expect(call.url).toBe('/api/studio/rag/session/clear')
    expect(methodOf(call)).toBe('POST')
    expect(call.init?.headers).toMatchObject({
      'Content-Type': 'application/json',
      'X-Studio-Session-Id': expect.any(String),
    })

    mockFetch(
      {
        cleared: false,
        errors: ['Saved experiments could not be cleared.'],
        detail:
          'The learning session could not be fully cleared. Some session data may remain; refresh and try again.',
        removed: {},
        preserved: {},
      },
      500,
    )
    await expect(clearStudioRagSession()).rejects.toThrow(
      'The learning session could not be fully cleared.',
    )

    mockFetch({
      cleared: false,
      errors: ['Some session data could not be removed.'],
      removed: {},
      preserved: {},
      note: '',
    })
    await expect(clearStudioRagSession()).rejects.toThrow(
      'Some session data could not be removed.',
    )
  })
})

describe('studio client: embedding lab endpoints', () => {
  it('discovers, tests, tokenizes, generates, and compares embeddings', async () => {
    mockFetch({ available: true, providers: [], models: [], note: '' })
    await getStudioEmbeddingModels()
    expect(lastCall().url).toBe('/api/studio/rag/embedding/models')

    mockFetch({ available: true, providers: [], models: [], note: '' })
    await getStudioEmbeddingModels(true)
    expect(lastCall().url).toBe('/api/studio/rag/embedding/models?refresh=true')

    mockFetch({ available: true })
    await testStudioEmbeddingModel({
      provider: 'fake',
      model: 'fake-hash-v1',
      dimensions: 128,
    })
    expect(lastCall().url).toBe('/api/studio/rag/embedding/test')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({
      provider: 'fake',
      model: 'fake-hash-v1',
      dimensions: 128,
    })

    mockFetch({ available: false })
    await tokenizeStudioEmbeddingText({
      provider: 'ollama',
      model: 'nomic-embed-text',
      text: 'VPN install',
    })
    expect(lastCall().url).toBe('/api/studio/rag/embedding/tokenize')
    expect(bodyOf(lastCall())).toEqual({
      provider: 'ollama',
      model: 'nomic-embed-text',
      text: 'VPN install',
    })

    mockFetch({ available: true })
    await getStudioTokenRepresentations({
      provider: 'sentence_transformers',
      model: 'all-MiniLM-L6-v2',
      text: 'VPN install',
    })
    expect(lastCall().url).toBe('/api/studio/rag/embedding/token-representations')

    mockFetch({ available: true })
    await generateStudioEmbeddings({
      document_id: 'doc-1',
      provider: 'fake',
      model: 'fake-hash-v1',
      chunk_ids: ['chk_1'],
      dimensions: 64,
    })
    expect(lastCall().url).toBe('/api/studio/rag/embedding/generate')
    expect(bodyOf(lastCall())).toEqual({
      document_id: 'doc-1',
      provider: 'fake',
      model: 'fake-hash-v1',
      chunk_ids: ['chk_1'],
      dimensions: 64,
    })

    mockFetch({ available: true })
    await compareStudioEmbeddingModels({
      document_id: 'doc-1',
      chunk_id: 'chk_1',
      models: [
        { provider: 'fake', model: 'fake-hash-v1', dimensions: 32 },
        { provider: 'fake', model: 'fake-hash-v1', dimensions: 64 },
      ],
    })
    expect(lastCall().url).toBe('/api/studio/rag/embedding/compare-models')
    expect(bodyOf(lastCall())).toMatchObject({
      document_id: 'doc-1',
      chunk_id: 'chk_1',
    })
  })

  it('runs similarity, influence, and Ollama pull jobs', async () => {
    mockFetch({ available: true })
    await runStudioEmbeddingSimilarity({
      provider: 'fake',
      model: 'fake-hash-v1',
      sentences: ['a', 'b'],
      dimensions: 64,
    })
    expect(lastCall().url).toBe('/api/studio/rag/embedding/similarity')
    expect(bodyOf(lastCall())).toEqual({
      provider: 'fake',
      model: 'fake-hash-v1',
      sentences: ['a', 'b'],
      dimensions: 64,
    })

    mockFetch({ available: true })
    await runStudioEmbeddingInfluence({
      provider: 'fake',
      model: 'fake-hash-v1',
      text: 'VPN install',
      token_index: 0,
      dimensions: 64,
    })
    expect(lastCall().url).toBe('/api/studio/rag/embedding/influence')
    expect(bodyOf(lastCall())).toEqual({
      provider: 'fake',
      model: 'fake-hash-v1',
      text: 'VPN install',
      token_index: 0,
      dimensions: 64,
    })

    mockFetch({ job_id: 'pull_1', status: 'queued' })
    await startStudioOllamaPull('nomic-embed-text')
    expect(lastCall().url).toBe('/api/studio/rag/embedding/ollama/pull')
    expect(bodyOf(lastCall())).toEqual({ model: 'nomic-embed-text' })

    mockFetch({ job_id: 'pull_1', status: 'pulling' })
    await getStudioOllamaPull('pull_1')
    expect(lastCall().url).toBe('/api/studio/rag/embedding/ollama/pull/pull_1')
  })
})
