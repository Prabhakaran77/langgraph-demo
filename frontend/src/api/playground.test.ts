import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  cancelPlaygroundRun,
  comparePlayground,
  createPlaygroundExperiment,
  deletePlaygroundExperiment,
  duplicatePlaygroundExperiment,
  executePlaygroundExperiment,
  executePlaygroundLab,
  getPlaygroundDashboard,
  getPlaygroundExperiment,
  getPlaygroundLab,
  getPlaygroundLabs,
  getPlaygroundProgress,
  getPlaygroundRun,
  getRagEngineeringRerankStrategies,
  createPlaygroundDataset,
  deletePlaygroundDataset,
  deletePlaygroundDocument,
  listPlaygroundDatasets,
  listPlaygroundDocuments,
  listPlaygroundExperiments,
  listPlaygroundRuns,
  queryPlaygroundDocument,
  recordPlaygroundProgress,
  runRagEvaluation,
  deleteRagEngineeringRetrieval,
  rerankRagEngineeringCandidates,
  retrieveRagEngineeringCandidates,
  reprocessPlaygroundDocument,
  updatePlaygroundExperiment,
  uploadPlaygroundDocument,
} from './playground'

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

describe('playground client: reads and lab execution', () => {
  it('loads the dashboard, lab catalog, and encoded lab detail with GET', async () => {
    mockFetch({ totals: { runs: 0 } })
    await getPlaygroundDashboard()
    expect(lastCall().url).toBe('/api/playground/dashboard')
    expect(methodOf(lastCall())).toBe('GET')

    mockFetch({ labs: [], count: 0 })
    await getPlaygroundLabs()
    expect(lastCall().url).toBe('/api/playground/labs')
    expect(methodOf(lastCall())).toBe('GET')

    mockFetch({ lab: { id: 'rag/engineering' } })
    await getPlaygroundLab('rag/engineering')
    expect(lastCall().url).toBe('/api/playground/labs/rag%2Fengineering')
    expect(methodOf(lastCall())).toBe('GET')
  })

  it('executes a lab with a JSON config and async flag', async () => {
    mockFetch({ run: { id: 'run_1' }, async: true, job: {}, fallback_reason: '' })
    const input = {
      config: { top_k: 5, strategy: 'hybrid' },
      async: true,
      name: 'Smoke run',
    }
    await executePlaygroundLab('rag-engineering', input)
    const call = lastCall()
    expect(call.url).toBe('/api/playground/labs/rag-engineering/execute')
    expect(methodOf(call)).toBe('POST')
    expect(call.init?.headers).toMatchObject({
      'Content-Type': 'application/json',
      'X-Studio-Session-Id': expect.any(String),
    })
    expect(bodyOf(call)).toEqual(input)
  })
})

describe('playground client: experiments CRUD', () => {
  it('builds filtered experiment queries and skips empty values', async () => {
    mockFetch({ experiments: [], count: 0 })
    await listPlaygroundExperiments()
    expect(lastCall().url).toBe('/api/playground/experiments')

    mockFetch({ experiments: [], count: 0 })
    await listPlaygroundExperiments({
      lab_id: 'memory-knowledge',
      tag: 'baseline v1',
      limit: 10,
    })
    const url = new URL(lastCall().url, 'https://example.test')
    expect(url.pathname).toBe('/api/playground/experiments')
    expect(url.searchParams.get('lab_id')).toBe('memory-knowledge')
    expect(url.searchParams.get('tag')).toBe('baseline v1')
    expect(url.searchParams.get('limit')).toBe('10')
  })

  it('creates, reads, updates, deletes, duplicates, and executes experiments', async () => {
    const createInput = {
      lab_id: 'llm-internals',
      name: 'Baseline decoding',
      description: 'Greedy',
      config: { temperature: 0 },
      tags: ['baseline'],
    }
    mockFetch({ experiment: { id: 'exp_1' } })
    await createPlaygroundExperiment(createInput)
    expect(lastCall().url).toBe('/api/playground/experiments')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual(createInput)

    mockFetch({ experiment: { id: 'exp_1' } })
    await getPlaygroundExperiment('exp/1')
    expect(lastCall().url).toBe('/api/playground/experiments/exp%2F1')
    expect(methodOf(lastCall())).toBe('GET')

    mockFetch({ experiment: { id: 'exp_1' } })
    await updatePlaygroundExperiment('exp_1', {
      name: 'Updated',
      tags: [],
      config: { top_k: 10 },
    })
    expect(lastCall().url).toBe('/api/playground/experiments/exp_1')
    expect(methodOf(lastCall())).toBe('PATCH')
    expect(bodyOf(lastCall())).toEqual({
      name: 'Updated',
      tags: [],
      config: { top_k: 10 },
    })

    mockFetch({ deleted: true, id: 'exp_1' })
    await deletePlaygroundExperiment('exp_1')
    expect(lastCall().url).toBe('/api/playground/experiments/exp_1')
    expect(methodOf(lastCall())).toBe('DELETE')

    mockFetch({ experiment: { id: 'exp_2' } })
    await duplicatePlaygroundExperiment('exp_1')
    expect(lastCall().url).toBe('/api/playground/experiments/exp_1/duplicate')
    expect(methodOf(lastCall())).toBe('POST')

    mockFetch({ run: { id: 'run_1' }, async: true, job: {}, fallback_reason: '' })
    await executePlaygroundExperiment('exp_1', { async: true })
    expect(lastCall().url).toBe('/api/playground/experiments/exp_1/execute')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({ async: true })

    mockFetch({ run: { id: 'run_2' }, async: false, job: null, fallback_reason: '' })
    await executePlaygroundExperiment('exp_1')
    expect(bodyOf(lastCall())).toEqual({})
  })
})

describe('playground client: runs, compare, and progress', () => {
  it('filters runs and controls include_result on run detail', async () => {
    mockFetch({ runs: [], count: 0 })
    await listPlaygroundRuns()
    expect(lastCall().url).toBe('/api/playground/runs')

    mockFetch({ runs: [], count: 0 })
    await listPlaygroundRuns({
      lab_id: 'agent-engineering',
      status: 'succeeded',
      experiment_id: 'exp 1',
      limit: 5,
    })
    const url = new URL(lastCall().url, 'https://example.test')
    expect(url.searchParams.get('lab_id')).toBe('agent-engineering')
    expect(url.searchParams.get('status')).toBe('succeeded')
    expect(url.searchParams.get('experiment_id')).toBe('exp 1')
    expect(url.searchParams.get('limit')).toBe('5')

    mockFetch({ run: { id: 'run_1' } })
    await getPlaygroundRun('run/1')
    expect(lastCall().url).toBe('/api/playground/runs/run%2F1')

    mockFetch({ run: { id: 'run_1' } })
    await getPlaygroundRun('run_1', false)
    expect(lastCall().url).toBe('/api/playground/runs/run_1?include_result=false')

    mockFetch({ run: { id: 'run_1', status: 'cancelled' } })
    await cancelPlaygroundRun('run_1')
    expect(lastCall().url).toBe('/api/playground/runs/run_1/cancel')
    expect(methodOf(lastCall())).toBe('POST')
  })

  it('posts comparisons with both list fields and records progress', async () => {
    mockFetch({ comparison: { items: [], summary: '' } })
    await comparePlayground({ run_ids: ['run_1', 'run_2'] })
    expect(lastCall().url).toBe('/api/playground/compare')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({
      run_ids: ['run_1', 'run_2'],
      experiment_ids: [],
    })

    mockFetch({ comparison: { items: [], summary: '' } })
    await comparePlayground({ experiment_ids: ['exp_1', 'exp_2'] })
    expect(bodyOf(lastCall())).toEqual({
      run_ids: [],
      experiment_ids: ['exp_1', 'exp_2'],
    })

    mockFetch({ steps: [], labs: {}, overall: {} })
    await getPlaygroundProgress()
    expect(lastCall().url).toBe('/api/playground/progress')
    expect(methodOf(lastCall())).toBe('GET')

    mockFetch({ recorded: true, lab_id: 'memory-knowledge', steps: ['learn'], progress: {} })
    await recordPlaygroundProgress({
      lab_id: 'memory-knowledge',
      steps: ['learn', 'configure'],
      merge: true,
    })
    expect(lastCall().url).toBe('/api/playground/progress')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({
      lab_id: 'memory-knowledge',
      steps: ['learn', 'configure'],
      merge: true,
    })
  })
})

describe('playground client: errors', () => {
  it('uses a backend string detail when present', async () => {
    mockFetch({ detail: 'Run not found.' }, 404)
    await expect(getPlaygroundRun('missing')).rejects.toThrow('Run not found.')
  })

  it('joins validation detail entries', async () => {
    mockFetch(
      {
        detail: [
          { msg: 'Field required' },
          { msg: 'Input should be a valid integer' },
          'Plain problem',
        ],
      },
      422,
    )
    await expect(getPlaygroundLabs()).rejects.toThrow(
      'Field required; Input should be a valid integer; Plain problem',
    )
  })

  it('falls back to status-aware playground messages without a detail', async () => {
    const cases: Array<[number, string]> = [
      [401, 'Sign in to use the AI Engineering Playground.'],
      [403, 'You do not have access to this Playground resource.'],
      [404, 'Playground resource not found.'],
      [409, 'This Playground action conflicts with the current state.'],
      [503, 'This Playground capability is unavailable right now.'],
    ]
    for (const [status, message] of cases) {
      mockFetch({}, status)
      await expect(getPlaygroundDashboard()).rejects.toThrow(message)
    }
  })

  it('surfaces status text when the error body is not JSON', async () => {
    calls = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url, init })
        return {
          ok: false,
          status: 500,
          statusText: 'Internal Server Error',
          json: async () => {
            throw new Error('not json')
          },
        } as unknown as Response
      }),
    )
    await expect(getPlaygroundProgress()).rejects.toThrow('Internal Server Error')
  })
})


describe('playground client: documents and datasets', () => {
  it('lists, uploads, inspects, reprocesses, queries, and deletes documents', async () => {
    mockFetch({ documents: [], count: 0 })
    await listPlaygroundDocuments('rag-engineering')
    expect(lastCall().url).toBe('/api/playground/documents')
    expect(methodOf(lastCall())).toBe('GET')
    expect(lastCall().init?.headers).toMatchObject({
      'X-Studio-Module-Id': 'rag-engineering',
      'X-Studio-Session-Id': expect.any(String),
    })

    mockFetch({ document: { id: 'doc_1' } })
    await uploadPlaygroundDocument({
      filename: 'hr-policy.md',
      content: '# HR Policy',
      chunk_strategy: 'heading',
    })
    expect(lastCall().url).toBe('/api/playground/documents')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({
      filename: 'hr-policy.md',
      content: '# HR Policy',
      chunk_strategy: 'heading',
    })

    mockFetch({ document: { id: 'doc_1' } })
    await reprocessPlaygroundDocument('doc/1', {
      chunk_strategy: 'fixed',
      chunk_size: 400,
    })
    expect(lastCall().url).toBe('/api/playground/documents/doc%2F1/reprocess')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({
      chunk_strategy: 'fixed',
      chunk_size: 400,
    })

    mockFetch({ hits: [], hit_count: 0 })
    await queryPlaygroundDocument('doc_1', {
      query: 'annual leave',
      strategy: 'hybrid',
      top_k: 3,
    })
    expect(lastCall().url).toBe('/api/playground/documents/doc_1/query')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({
      query: 'annual leave',
      strategy: 'hybrid',
      top_k: 3,
    })

    mockFetch({ deleted: true, id: 'doc_1' })
    await deletePlaygroundDocument('doc_1')
    expect(lastCall().url).toBe('/api/playground/documents/doc_1')
    expect(methodOf(lastCall())).toBe('DELETE')
  })

  it('creates, lists, and deletes datasets', async () => {
    mockFetch({ datasets: [], count: 0 })
    await listPlaygroundDatasets()
    expect(lastCall().url).toBe('/api/playground/datasets')
    expect(methodOf(lastCall())).toBe('GET')

    const input = {
      name: 'HR questions',
      description: 'Leave policy',
      items: [{ input: 'How many leave days?', expected: '20 days' }],
      document_ids: ['doc_1'],
    }
    mockFetch({ dataset: { id: 'ds_1' } })
    await createPlaygroundDataset(input)
    expect(lastCall().url).toBe('/api/playground/datasets')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual(input)

    mockFetch({ deleted: true, id: 'ds_1' })
    await deletePlaygroundDataset('ds_1')
    expect(lastCall().url).toBe('/api/playground/datasets/ds_1')
    expect(methodOf(lastCall())).toBe('DELETE')
  })
})


describe('playground client: two-action reranking demo', () => {
  it('posts Search and Run Reranking separately and deletes retrieval sessions', async () => {
    mockFetch({ available: true, action: 'retrieve', retrieval: { retrieval_id: 'pg_ret_1' } })
    await retrieveRagEngineeringCandidates({
      config: { query: 'billing settings', document_ids: ['pg_doc_1'] },
    })
    expect(lastCall().url).toBe('/api/playground/labs/rag-engineering/retrieve')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({
      config: { query: 'billing settings', document_ids: ['pg_doc_1'] },
    })

    mockFetch({ available: true, action: 'rerank', rerank: { after: [] } })
    await rerankRagEngineeringCandidates({
      retrieval_id: 'pg_ret_1',
      rerank_strategy: 'cross_encoder',
    })
    expect(lastCall().url).toBe('/api/playground/labs/rag-engineering/rerank')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({
      retrieval_id: 'pg_ret_1',
      rerank_strategy: 'cross_encoder',
    })

    mockFetch({ deleted: true, retrieval_id: 'pg_ret_1' })
    await deleteRagEngineeringRetrieval('pg_ret_1')
    expect(lastCall().url).toBe(
      '/api/playground/labs/rag-engineering/retrievals/pg_ret_1',
    )
    expect(methodOf(lastCall())).toBe('DELETE')
  })
})


describe('playground client: reranking strategy availability', () => {
  it('loads strategy availability and educational metadata', async () => {
    mockFetch({ strategies: [{ id: 'lexical', available: true }] })
    const response = await getRagEngineeringRerankStrategies()
    expect(response.strategies).toHaveLength(1)
    expect(lastCall().url).toBe(
      '/api/playground/labs/rag-engineering/rerank-strategies',
    )
    expect(methodOf(lastCall())).toBe('GET')
  })
})


describe('playground client: RAG Evaluation Playground', () => {
  it('posts evaluation config to the rag-evaluation lab', async () => {
    mockFetch({ run: { id: 'run_eval' }, async: false, job: null, fallback_reason: '' })
    const config = {
      mode: 'single' as const,
      query: 'What are the benefits of hybrid search?',
      expected_documents: 'Hybrid Search Overview',
      expected_document_ids: ['pg_doc_1'],
      top_k: 3,
      document_ids: [],
      dataset_id: '',
    }
    await runRagEvaluation(config)
    expect(lastCall().url).toBe('/api/playground/labs/rag-evaluation/execute')
    expect(methodOf(lastCall())).toBe('POST')
    expect(bodyOf(lastCall())).toEqual({ config, async: false })
  })
})
