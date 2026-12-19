import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  StudioAnalyticsResponse,
  StudioDatasetsResponse,
  StudioInfrastructureResponse,
  StudioLlmResponse,
  StudioMemoryRecordsResponse,
  StudioSecurityResponse,
  StudioSessionsResponse,
  StudioToolsResponse,
  StudioTraceListResponse,
  StudioWorkflowResponse,
} from '../../api/studio'
import AnalyticsView from './AnalyticsView'
import EvaluationLabView from './EvaluationLabView'
import InfrastructureView from './InfrastructureView'
import LlmExplorerView from './LlmExplorerView'
import MemoryExplorerView from './MemoryExplorerView'
import SecurityView from './SecurityView'
import ToolsExplorerView from './ToolsExplorerView'
import TracingView from './TracingView'
import WorkflowExplorerView from './WorkflowExplorerView'

const resourceState = vi.hoisted(() => ({
  queue: [] as Array<{
    data: unknown
    error: string
    busy: boolean
    reload: () => void
  }>,
}))

vi.mock('./useStudioResource', () => ({
  useStudioResource: () =>
    resourceState.queue.shift() ?? {
      data: null,
      error: '',
      busy: true,
      reload: () => undefined,
    },
}))

function queueData(...items: unknown[]): void {
  for (const data of items) {
    resourceState.queue.push({
      data,
      error: '',
      busy: false,
      reload: () => undefined,
    })
  }
}

function stripDetails(html: string): string {
  let output = ''
  let depth = 0
  const tokens = html.split(/(<\/?details\b[^>]*>)/i)
  for (const token of tokens) {
    if (/^<details\b/i.test(token)) {
      depth += 1
      continue
    }
    if (/^<\/details>/i.test(token)) {
      depth = Math.max(0, depth - 1)
      continue
    }
    if (depth === 0) output += token
  }
  return output
}

function visibleText(html: string): string {
  return stripDetails(html)
    .replace(/<[^>]+>/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/&nbsp;/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

beforeEach(() => {
  resourceState.queue.length = 0
})

const WORKFLOW: StudioWorkflowResponse = {
  available: true,
  reason: '',
  runtime: {
    model: 'secret-model-x',
    demo_available: false,
    checkpointed: true,
    checkpoint: { backend: 'secret-checkpoint-backend' },
  },
  nodes: [
    {
      id: 'node-entry',
      name: '__start__',
      type: 'start',
      is_entry: true,
      is_exit: false,
    },
    {
      id: 'node-classify',
      name: 'classify',
      type: 'agent',
      is_entry: false,
      is_exit: false,
    },
    {
      id: 'node-exit',
      name: '__end__',
      type: 'end',
      is_entry: false,
      is_exit: true,
    },
  ],
  edges: [
    { source: 'node-entry', target: 'node-classify', conditional: false },
    {
      source: 'node-classify',
      target: 'node-exit',
      conditional: true,
      label: 'normal',
    },
  ],
  node_count: 3,
  edge_count: 2,
  conditional_routes: [
    {
      source: 'node-classify',
      routes: [{ target: 'node-exit', label: 'normal' }],
    },
  ],
  state: {
    available: true,
    fields: [{ name: 'messages', title: 'Messages', type: 'list' }],
    field_count: 1,
    channels: ['messages', 'secret_channel'],
    channel_count: 2,
    internal_channel_count: 0,
    note: 'State note secret.',
  },
  process_local: true,
  note: 'Workflow process-local note.',
}

describe('WorkflowExplorerView', () => {
  it('shows a learner-friendly flow map and keeps runtime details disclosed', () => {
    queueData(WORKFLOW)
    const html = renderToStaticMarkup(createElement(WorkflowExplorerView))
    const visible = visibleText(html)

    expect(visible).toContain('Agent Workflow')
    expect(visible).toContain('How a question flows')
    expect(visible).toContain('Each box is a real step in the agent.')
    expect(html).toContain('aria-label="Agent workflow diagram"')
    expect(visible).toContain('Start')
    expect(visible).toContain('Classify')
    expect(visible).toContain('End')
    expect(visible).toContain('Selected step')
    expect(visible).toContain('No step selected yet.')
    expect(visible).toContain('Branching decisions')
    expect(visible).toContain('normal → End')
    expect(visible).toContain('What the agent remembers between steps')

    expect(visible).not.toContain('secret-model-x')
    expect(visible).not.toContain('secret-checkpoint-backend')
    expect(visible).not.toContain('secret_channel')
    expect(visible).not.toContain('Workflow process-local note.')
    expect(html).toContain('Technical details: routes and runtime')
    expect(html).toContain('Technical details: state schema and channels')
    expect(html).toContain('secret-model-x')
    expect(html).toContain('secret_channel')
  })
})

const TOOL_USAGE = {
  calls: 2,
  success: 2,
  failed: 0,
  blocked: 0,
  total_duration_ms: 100,
  avg_duration_ms: 50,
  success_rate: 1,
  last_seen: '2026-01-01T00:00:00Z',
}

const TOOLS: StudioToolsResponse = {
  available: true,
  reason: '',
  tool_count: 1,
  approval_required_count: 0,
  tools: [
    {
      name: 'lookup_docs',
      description: 'Search the documentation.',
      risk: 'read',
      required_tags: ['secret-tag'],
      requires_approval: false,
      input_schema: { query: 'string' },
      caller_allowed: true,
      usage: TOOL_USAGE,
    },
  ],
  caller: {
    principal_id: 'principal-secret',
    tenant_id: 'tenant-secret',
    allowed_count: 1,
  },
  usage: {
    available: true,
    by_tool: { lookup_docs: TOOL_USAGE },
    total_calls: 2,
    trace_count: 1,
    process_local: true,
    note: 'usage note secret',
  },
  note: 'tools note secret',
}

describe('ToolsExplorerView', () => {
  it('describes tools in plain language and hides IDs, tags, and usage tables', () => {
    queueData(TOOLS)
    const html = renderToStaticMarkup(createElement(ToolsExplorerView))
    const visible = visibleText(html)

    expect(visible).toContain('Tools Explorer')
    expect(visible).toContain('What the agent can call')
    expect(visible).toContain('Lookup Docs')
    expect(visible).toContain('Search the documentation.')
    expect(visible).toContain('Read-only')
    expect(visible).toContain('Runs without approval')
    expect(visible).toContain('Available to you')
    expect(visible).toContain('How access and usage work')
    expect(visible).toContain('Why some tools may be blocked')

    expect(visible).not.toContain('lookup_docs')
    expect(visible).not.toContain('secret-tag')
    expect(visible).not.toContain('principal-secret')
    expect(visible).not.toContain('tenant-secret')
    expect(visible).not.toContain('usage note secret')
    expect(visible).not.toContain('2026-01-01T00:00:00Z')
    expect(html).toContain('Technical details: access scope and trace usage')
    expect(html).toContain('principal-secret')
  })
})

const LLM: StudioLlmResponse = {
  available: true,
  reason: '',
  active_model: 'secret-model-x',
  is_admin: false,
  providers: [
    {
      name: 'secret-model-x',
      provider: 'secret-provider',
      context_window: 128000,
      capabilities: ['chat'],
      local: false,
      available: false,
      input_cost_per_1k: 0.001,
      output_cost_per_1k: 0.002,
    },
  ],
  router: {
    policy: { qa: ['secret-model-x'] },
    max_cost_usd: 0.05,
    decisions: [
      {
        task: 'qa',
        candidates: ['secret-model-x'],
        available: false,
        model: 'secret-model-x',
        reason: 'provider_secret_reason',
        estimated_max_cost: null,
      },
    ],
    note: 'router note secret',
  },
  vllm: {
    configured: false,
    model: 'secret-vllm-model',
    api_key_configured: false,
    allow_live: false,
    live: false,
    note: 'vllm note secret',
  },
  live_execution: {
    available: false,
    reason: 'live_reason_secret',
    note: 'Live provider calls are disabled here.',
  },
  usage: { available: false, admin_only: true, reason: 'admin only' },
  costs: { available: false, admin_only: true, reason: 'admin only' },
  llm: { available: false, admin_only: true, reason: 'admin only' },
  jobs: { available: false, admin_only: true, reason: 'admin only' },
  process_local: true,
  note: 'llm note secret',
}

describe('LlmExplorerView', () => {
  it('reports availability honestly and discloses model names and policy', () => {
    queueData(LLM)
    const html = renderToStaticMarkup(createElement(LlmExplorerView))
    const visible = visibleText(html)

    expect(visible).toContain('LLM Explorer')
    expect(visible).toContain('Live model calls')
    expect(visible).toContain('Offline only')
    expect(visible).toContain('No live provider is ready on this runtime.')
    expect(visible).toContain('Local model serving')
    expect(visible).toContain('Not configured')
    expect(visible).toContain('Live local requests are disabled.')
    expect(visible).toContain('Task routing')
    expect(visible).toContain('No route ready')
    expect(visible).toContain('Which tasks have a route')
    expect(visible).toContain('Qa')
    expect(visible).toContain('No model is available within budget right now.')
    expect(visible).toContain('No route')
    expect(visible).toContain('How a model is chosen')
    expect(visible).toContain('Usage, cost, and background jobs')

    expect(visible).not.toContain('secret-model-x')
    expect(visible).not.toContain('secret-provider')
    expect(visible).not.toContain('provider_secret_reason')
    expect(visible).not.toContain('secret-vllm-model')
    expect(visible).not.toContain('live_reason_secret')
    expect(visible).not.toContain('vllm note secret')
    expect(visible).not.toContain('router note secret')
    expect(visible).not.toContain('admin only')
    expect(html).toContain('Technical details: provider catalog, routing policy, and local')
    expect(html).toContain('secret-model-x')
  })
})

const SESSIONS: StudioSessionsResponse = {
  available: true,
  reason: '',
  count: 1,
  durable: true,
  store_backend: 'sqlite-secret',
  sessions: [
    {
      session_id: 'sess-secret-1',
      demo_mode: false,
      updated_at: '2026-01-01T00:00:00Z',
      created_at: '2026-01-01T00:00:00Z',
      turn_count: 3,
      has_history: true,
      has_pending_approval: false,
    },
  ],
  note: 'sessions note secret',
}

const MEMORIES: StudioMemoryRecordsResponse = {
  available: true,
  reason: '',
  count: 1,
  query: '',
  mode: 'secret_mode',
  records: [
    {
      id: 'rec-secret-1',
      session_id: 'sess-secret-1',
      tenant_id: 'tenant-secret',
      principal_id: 'principal-secret',
      role: 'user',
      content: 'Remember my VPN username is alice.',
      created_at: '2026-01-01T00:00:00Z',
      metadata: { secret: 'meta-secret' },
    },
  ],
  note: 'records note secret',
}

describe('MemoryExplorerView', () => {
  it('shows conversations and saved memories without raw IDs or storage details', () => {
    queueData(SESSIONS, MEMORIES)
    const html = renderToStaticMarkup(createElement(MemoryExplorerView))
    const visible = visibleText(html)

    expect(visible).toContain('Memory & State')
    expect(visible).toContain('Your conversations')
    expect(visible).toContain('Conversation 1')
    expect(visible).toContain('Standard conversation')
    expect(visible).toContain('Open')
    expect(visible).toContain('Search your saved memories')
    expect(visible).toContain('Search memories')
    expect(visible).toContain('Reset')
    expect(visible).toContain('Saved memories')
    expect(visible).toContain('Recent memories')
    expect(visible).toContain('You')
    expect(visible).toContain('Saved memory from a conversation')
    expect(visible).toContain('Remember my VPN username is alice.')

    expect(visible).not.toContain('sess-secret-1')
    expect(visible).not.toContain('rec-secret-1')
    expect(visible).not.toContain('tenant-secret')
    expect(visible).not.toContain('principal-secret')
    expect(visible).not.toContain('meta-secret')
    expect(visible).not.toContain('sqlite-secret')
    expect(visible).not.toContain('secret_mode')
    expect(visible).not.toContain('sessions note secret')
    expect(visible).not.toContain('records note secret')
    expect(visible).not.toContain('2026-01-01T00:00:00Z')
    expect(html).toContain('Technical details for this conversation')
    expect(html).toContain('Technical details for this memory')
    expect(html).toContain('sess-secret-1')
  })
})

const SECURITY: StudioSecurityResponse = {
  available: true,
  reason: '',
  is_admin: false,
  guardrails: {
    prompt_injection_patterns: ['ignore_previous_instructions_secret'],
    unsafe_patterns: ['secret_unsafe_pattern'],
    pii_types: ['email_secret_type'],
    pii_redaction: true,
  },
  permission_matrix: [
    {
      name: 'delete_user',
      risk: 'destructive',
      required_tags: ['secret_guard_tag'],
      requires_approval: true,
      caller_allowed: false,
    },
  ],
  approvals: {
    available: false,
    admin_only: true,
    reason: 'admin only approval reason',
    items: [],
    summary: null,
    count: 0,
  },
  audit: {
    available: false,
    admin_only: true,
    reason: 'admin only audit reason',
    items: [],
    summary: null,
    count: 0,
  },
  jobs: {
    available: false,
    admin_only: true,
    reason: 'admin only job reason',
    items: [],
    summary: null,
    count: 0,
    kinds: [],
  },
  note: 'security note secret',
}

describe('SecurityView', () => {
  it('keeps the live inspection form and permission cards, hiding rule patterns', () => {
    queueData(SECURITY)
    const html = renderToStaticMarkup(createElement(SecurityView))
    const visible = visibleText(html)

    expect(visible).toContain('Security & Guardrails')
    expect(visible).toContain('Guardrails are active')
    expect(visible).toContain('On')
    expect(visible).toContain('Personal information')
    expect(visible).toContain('Hidden automatically')
    expect(visible).toContain('What gets checked')
    expect(visible).toContain('3 layers')
    expect(visible).toContain('Prompt injection')
    expect(visible).toContain('Unsafe content')
    expect(visible).toContain('Try the guardrail check')
    expect(visible).toContain('Text to inspect')
    expect(visible).toContain('Inspect text')
    expect(visible).toContain('What your account can use')
    expect(visible).toContain('Delete User')
    expect(visible).toContain('Destructive')
    expect(visible).toContain('Needs approval')
    expect(visible).toContain('Denied')
    expect(visible).toContain('Guardrail rules and governance records')
    expect(visible).toContain('Why hide the rules?')

    expect(visible).not.toContain('ignore_previous_instructions_secret')
    expect(visible).not.toContain('secret_unsafe_pattern')
    expect(visible).not.toContain('email_secret_type')
    expect(visible).not.toContain('secret_guard_tag')
    expect(visible).not.toContain('delete_user')
    expect(visible).not.toContain('admin only approval reason')
    expect(visible).not.toContain('security note secret')
    expect(html).toContain('Technical details: guardrail rules')
    expect(html).toContain('Technical details: approvals, audit trail, and jobs')
    expect(html).toContain('ignore_previous_instructions_secret')
  })
})

const DATASETS: StudioDatasetsResponse = {
  available: true,
  reason: '',
  gold_set: {
    available: true,
    reason: '',
    path: 'data/secret-gold.jsonl',
    version: 'v9-secret',
    dataset_id: 'gold_secret_id',
    status: 'frozen',
    labels_reviewed: true,
    created: '2026-01-01',
    manifest: 'manifest-secret',
    notes: 'Curated gold cases.',
    coverage: { secret_coverage: 1 },
    case_count: 1,
    cases: [
      {
        id: 'case-secret',
        question: 'How to install VPN?',
        answer_preview: 'Install from the portal.',
        context_preview: 'Use the portal.',
        expected: [{ document_id: 'doc-secret', section: 'Install', page: 1 }],
        expected_terms: ['install'],
        tags: ['tag-secret'],
        forbidden_document_ids: ['doc-forbidden'],
      },
    ],
  },
  answer_cases: {
    available: true,
    reason: '',
    path: 'data/secret-answers.jsonl',
    version: 'v2-secret',
    dataset_id: 'answers_secret_id',
    notes: 'Answer cases are clipped.',
    case_count: 1,
    cases: [
      {
        question: 'Reset VPN?',
        answer_preview: 'Open settings.',
        context_preview: 'Reset instructions.',
      },
    ],
  },
  note: 'datasets note secret',
}

describe('EvaluationLabView', () => {
  it('shows evaluation controls and datasets while hiding paths, case IDs, and notes', () => {
    queueData(DATASETS)
    const html = renderToStaticMarkup(createElement(EvaluationLabView))
    const visible = visibleText(html)

    expect(visible).toContain('Evaluation Lab')
    expect(visible).toContain('Run or load an evaluation')
    expect(visible).toContain('Results to check per question (1–20)')
    expect(visible).toContain('Load report')
    expect(visible).toContain('Run evaluation')
    expect(visible).toContain('No evaluation report loaded yet.')
    expect(visible).toContain('Datasets behind the evaluation')
    expect(visible).toContain('Gold retrieval dataset')
    expect(visible).toContain('Curated gold cases.')
    expect(visible).toContain('Answer cases dataset')
    expect(visible).toContain('Answer cases are clipped.')
    expect(visible).toContain('1 case')

    expect(visible).not.toContain('data/secret-gold.jsonl')
    expect(visible).not.toContain('data/secret-answers.jsonl')
    expect(visible).not.toContain('v9-secret')
    expect(visible).not.toContain('gold_secret_id')
    expect(visible).not.toContain('manifest-secret')
    expect(visible).not.toContain('case-secret')
    expect(visible).not.toContain('tag-secret')
    expect(visible).not.toContain('doc-secret')
    expect(visible).not.toContain('doc-forbidden')
    expect(visible).not.toContain('datasets note secret')
    expect(html).toContain('Look at the 1 evaluation cases')
    expect(html).toContain('Technical details for this dataset')
    expect(html).toContain('data/secret-gold.jsonl')
  })
})

const TRACES: StudioTraceListResponse = {
  available: true,
  count: 1,
  limit: 50,
  process_local: true,
  scope: 'own_runs_secret',
  note: 'Trace store note secret.',
  store: { backend: 'memory_secret', max_entries: 50 },
  traces: [
    {
      trace_id: 'trace-secret-1',
      session_id: 'sess-secret',
      request_id: 'req-secret',
      turn_id: 'turn-secret',
      surface: 'chat_secret_surface',
      model: 'secret-model-x',
      status: 'success',
      started_at: '2026-01-01T00:00:00Z',
      finished_at: '2026-01-01T00:00:01Z',
      duration_ms: 1234,
      node_count: 3,
      llm_calls: 1,
      tool_calls: 1,
      span_count: 2,
      token_totals: { input_tokens: 10, output_tokens: 20, total_tokens: 30 },
      verification: 'verified',
      score: 0.9,
      best_score: 0.9,
      threshold: 0.7,
      execution_status: 'verified_secret',
      correction_attempts: 1,
      citations: 2,
      approval_required: false,
      error_type: null,
      process_local: true,
    },
  ],
}

describe('TracingView', () => {
  it('shows friendly run cards without IDs, model names, or timings', () => {
    queueData(TRACES)
    const html = renderToStaticMarkup(createElement(TracingView))
    const visible = visibleText(html)

    expect(visible).toContain('Execution Tracing & Debugging')
    expect(visible).toContain('Recent chat runs')
    expect(visible).toContain('Chat turn 1')
    expect(visible).toContain('Ran to completion')
    expect(visible).toContain('Completed')
    expect(visible).toContain('Checked')
    expect(visible).toContain('Open')
    expect(visible).toContain('Select a run to inspect its steps.')

    expect(visible).not.toContain('trace-secret-1')
    expect(visible).not.toContain('sess-secret')
    expect(visible).not.toContain('req-secret')
    expect(visible).not.toContain('turn-secret')
    expect(visible).not.toContain('chat_secret_surface')
    expect(visible).not.toContain('secret-model-x')
    expect(visible).not.toContain('verified_secret')
    expect(visible).not.toContain('memory_secret')
    expect(visible).not.toContain('own_runs_secret')
    expect(visible).not.toContain('Trace store note secret.')
    expect(visible).not.toContain('2026-01-01T00:00:00Z')

    expect(html).toContain('Technical details for this run')
    expect(html).toContain('Technical details: trace store and scope')
    expect(html).toContain('trace-secret-1')
    expect(html).toContain('secret-model-x')
  })
})

const INFRASTRUCTURE: StudioInfrastructureResponse = {
  available: true,
  reason: '',
  runtime: {
    model: 'secret-model-x',
    environment: 'prod-secret-env',
    tracing_enabled: true,
    platform_available: true,
    demo_available: false,
    max_correction_attempts: 2,
  },
  topology: { backend: 'secret_topology_backend' },
  checkpoint: { enabled: false, backend: 'secret_checkpoint' },
  telemetry: { exporter: 'secret_otel' },
  langsmith: { enabled: false, api_key_configured: false },
  jobs: {
    available: false,
    admin_only: true,
    reason: 'admin only job reason',
    kinds: ['secret_job_kind'],
    worker: { state: 'secret_worker' },
    summary: { secret: 'secret_job_summary' },
  },
  mcp: {
    available: false,
    admin_only: true,
    reason: 'admin only mcp reason',
    status: { secret: 'secret_mcp_status' },
  },
  traces: { backend: 'secret_trace_store' },
  artifacts: {
    available: true,
    existing_count: 1,
    total_count: 2,
    note: 'artifact note secret',
    items: [
      {
        path: 'deploy/secret.yaml',
        exists: true,
        kind: 'yaml',
        size_bytes: 100,
        modified_at: '2026-01-01T00:00:00Z',
      },
    ],
  },
  is_admin: false,
  note: 'infra note secret',
}

describe('InfrastructureView', () => {
  it('shows runtime status cards and hides environment and topology details', () => {
    queueData(INFRASTRUCTURE)
    const html = renderToStaticMarkup(createElement(InfrastructureView))
    const visible = visibleText(html)

    expect(visible).toContain('Infrastructure & Deployment')
    expect(visible).toContain('Platform services')
    expect(visible).toContain('Running')
    expect(visible).toContain('Self-correction demo')
    expect(visible).toContain('Unavailable')
    expect(visible).toContain('Execution tracing')
    expect(visible).toContain('On')
    expect(visible).toContain('Saved progress')
    expect(visible).toContain('Not configured')
    expect(visible).toContain('External trace export')
    expect(visible).toContain('Off')
    expect(visible).toContain('The shared platform services are available for this runtime.')
    expect(visible).toContain('The guided self-correction demo is not enabled here.')
    expect(visible).toContain('Chat runs are recorded so you can inspect their steps in Execution Tracing.')
    expect(visible).toContain('No durable checkpointer is configured. Conversations may not survive a restart.')
    expect(visible).toContain('Traces stay local; LangSmith export is disabled or missing credentials.')
    expect(visible).toContain('Technical configuration')

    expect(visible).not.toContain('secret-model-x')
    expect(visible).not.toContain('prod-secret-env')
    expect(visible).not.toContain('secret_topology_backend')
    expect(visible).not.toContain('secret_checkpoint')
    expect(visible).not.toContain('secret_otel')
    expect(visible).not.toContain('secret_job_kind')
    expect(visible).not.toContain('secret_worker')
    expect(visible).not.toContain('secret_job_summary')
    expect(visible).not.toContain('secret_mcp_status')
    expect(visible).not.toContain('secret_trace_store')
    expect(visible).not.toContain('deploy/secret.yaml')
    expect(visible).not.toContain('artifact note secret')
    expect(visible).not.toContain('infra note secret')
    expect(visible).not.toContain('admin only job reason')
    expect(visible).not.toContain('admin only mcp reason')

    expect(html).toContain('Technical details: runtime and topology')
    expect(html).toContain('Technical details: deployment files')
    expect(html).toContain('secret-model-x')
  })
})

const ANALYTICS: StudioAnalyticsResponse = {
  available: true,
  reason: '',
  scope: 'own_runs_secret',
  is_admin: false,
  process_local: true,
  note: 'analytics note secret',
  caller: {
    trace_count: 3,
    statuses: { success: 2, failed: 1 },
    error_count: 1,
    error_rate: 1 / 3,
    duration: {
      samples: 2,
      avg_ms: 123.4,
      p50_ms: 100,
      p95_ms: 150,
      min_ms: 50,
      max_ms: 200,
    },
    latency_by_node: {
      classify_secret_node: {
        calls: 2,
        avg_ms: 10,
        p50_ms: 10,
        p95_ms: 12,
        min_ms: 8,
        max_ms: 12,
      },
    },
    latency_by_model: {
      'secret-model-x': {
        calls: 1,
        avg_ms: 100,
        p50_ms: 100,
        p95_ms: 100,
        min_ms: 100,
        max_ms: 100,
      },
    },
    token_totals: { input_tokens: 100, output_tokens: 200, total_tokens: 300 },
    node_count: 5,
    llm_calls: 1,
    tool_calls: 2,
    tool_usage: {
      secret_tool_name: {
        calls: 1,
        success: 1,
        failed: 0,
        blocked: 0,
        avg_duration_ms: 12,
      },
    },
    errors_by_type: { secret_error_type: 1 },
    evaluations: { verified: 2, failed: 1, awaiting_approval: 0 },
    corrections: 1,
  },
  trace_store: { backend: 'secret_trace_store' },
  platform_usage: { available: false, admin_only: true, reason: 'admin secret reason' },
  platform_costs: { available: false, admin_only: true, reason: 'admin secret reason' },
  platform_llm: { available: false, admin_only: true, reason: 'admin secret reason' },
  platform_metrics: { available: false, admin_only: true, reason: 'admin secret reason' },
  telemetry: { exporter: 'secret_otel' },
}

describe('AnalyticsView', () => {
  it('shows outcome quality cards and hides latency, tokens, and platform admin data', () => {
    queueData(ANALYTICS)
    const html = renderToStaticMarkup(createElement(AnalyticsView))
    const visible = visibleText(html)

    expect(visible).toContain('Cost & Performance Analytics')
    expect(visible).toContain('Runs observed')
    expect(visible).toContain('Completed without errors')
    expect(visible).toContain('66.7%')
    expect(visible).toContain('1 error(s) were recorded in your runs.')
    expect(visible).toContain('Answers checked')
    expect(visible).toContain('2 checked, 1 needing review, 0 awaiting approval.')
    expect(visible).toContain('Self-corrections')
    expect(visible).toContain('Quality signals')
    expect(visible).toContain('Run outcomes')
    expect(visible).toContain('Problems reported')
    expect(visible).toContain('Usage, latency, cost, and platform metrics')

    expect(visible).not.toContain('classify_secret_node')
    expect(visible).not.toContain('secret-model-x')
    expect(visible).not.toContain('secret_tool_name')
    expect(visible).not.toContain('secret_error_type')
    expect(visible).not.toContain('secret_trace_store')
    expect(visible).not.toContain('secret_otel')
    expect(visible).not.toContain('own_runs_secret')
    expect(visible).not.toContain('analytics note secret')
    expect(visible).not.toContain('admin secret reason')

    expect(html).toContain('Technical details: latency and timing')
    expect(html).toContain('Technical details: tokens, calls, and tool usage')
    expect(html).toContain('Technical details: scope, trace store, and telemetry')
    expect(html).toContain('secret_tool_name')
  })
})
