import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { StudioTraceDetail } from '../../api/studio'
import { normalizeAssistant } from '../../api/normalize'
import InspectorPanel from './InspectorPanel'
import {
  InspectorChatTab,
  InspectorCostTab,
  InspectorPromptTab,
  InspectorRetrievalTab,
  InspectorTraceTab,
  InspectorWorkflowTab,
} from './InspectorTrace'

const trace = {
  trace_id: 'trace-inspector-1',
  session_id: 'session-1',
  request_id: 'request-1',
  turn_id: 'turn-1',
  surface: 'chat',
  model: 'google:gemini-test',
  status: 'success',
  started_at: '2026-01-01T00:00:00Z',
  finished_at: '2026-01-01T00:00:01Z',
  duration_ms: 1000,
  node_count: 3,
  llm_calls: 1,
  tool_calls: 1,
  span_count: 1,
  token_totals: { input_tokens: 120, output_tokens: 30, total_tokens: 150 },
  verification: 'verified',
  score: 95,
  best_score: 95,
  threshold: 80,
  execution_status: 'completed',
  correction_attempts: 0,
  citations: 1,
  approval_required: false,
  error_type: null,
  stages: [
    {
      id: 'stage-1',
      stage: 'retrieval',
      label: 'Retrieval',
      status: 'success',
      started_at: '2026-01-01T00:00:00Z',
      ended_at: '2026-01-01T00:00:00.500Z',
      duration_ms: 500,
      input_summary: 'query=vpn setup',
      output_summary: '2 chunks included',
      metadata: { strategy: 'hybrid' },
      errors: [],
      retries: 0,
    },
  ],
  stage_count: 1,
  routing: {
    decisions: [
      {
        id: 'route-1',
        source: 'langgraph_conditional',
        decision: 'retrieve_then_respond',
        selected: ['retrieve', 'respond'],
        reason: 'policy requires retrieval',
        reason_available: true,
        metadata: { confidence: 0.9 },
      },
    ],
    not_captured: ['Hidden model reasoning is not exposed.'],
  },
  tools: [
    {
      id: 'tool-1',
      name: 'search_vpn_knowledge_base',
      description: 'Search the VPN knowledge base.',
      status: 'success',
      success: true,
      blocked: false,
      started_at: '2026-01-01T00:00:00Z',
      ended_at: '2026-01-01T00:00:00.300Z',
      duration_ms: 300,
      args: { query: 'vpn setup' },
      args_redacted: false,
      output: 'Found 2 chunks',
      output_chars: 14,
      output_truncated: false,
      errors: [],
      error_category: null,
      attempts: 1,
      retries: 0,
      retrieval: { strategy: 'hybrid' },
      citations: [],
      source: 'callback',
    },
  ],
  prompt: {
    available: true,
    reason: '',
    calls: [
      {
        id: 'llm-1',
        node: 'respond',
        attempt: 1,
        model: 'gemini-test',
        provider: 'google',
        status: 'success',
        latency_ms: 420,
        parameters: { temperature: 0.1 },
        sections: [
          {
            index: 0,
            role: 'system',
            label: 'System prompt',
            content: 'You are the VPN support agent.',
            chars: 31,
            tokens: 8,
            source: 'captured',
            reconstructed: false,
          },
          {
            index: 1,
            role: 'user',
            label: 'User message',
            content: 'How do I set up VPN?',
            chars: 21,
            tokens: 6,
            source: 'captured',
            reconstructed: false,
          },
        ],
        message_count: 2,
        total_chars: 52,
        response: 'Open the VPN client and connect.',
        tool_calls: [],
        usage: { input_tokens: 120, output_tokens: 30, total_tokens: 150 },
        error_type: null,
        source: 'callback',
        reconstructed: false,
      },
    ],
    context_sections: [
      { label: 'Retrieval context', content: '[1] VPN setup steps' },
    ],
    tool_definitions_captured: false,
    tool_definitions_note: 'Tool schemas are not included in callback messages.',
    not_captured: ['Hidden model reasoning'],
  },
  tokens: {
    usage_available: true,
    totals: { input_tokens: 120, output_tokens: 30, total_tokens: 150 },
    calls: [{ id: 'llm-1', total_tokens: 150 }],
    context_runs: [],
    context_limit: 8192,
    context_window_source: 'provider configuration',
    remaining_context_tokens: 8042,
    tokenizer: { exact_token_ids: false, reason: 'Provider does not expose token ids.' },
    truncation: { decisions: [], captured: false, reason: 'No truncation decision was recorded.' },
    not_captured: ['Exact token ids'],
  },
  graph_path: {
    available: true,
    executed_nodes: [
      {
        node: 'retrieve',
        status: 'success',
        route_from: null,
        started_at: '2026-01-01T00:00:00Z',
        ended_at: '2026-01-01T00:00:00.500Z',
        duration_ms: 500,
        source: 'node_update',
        conditional: false,
        state_changes: { retrieval_queries: ['vpn setup'] },
      },
    ],
    transitions: [
      {
        source: 'retrieve',
        target: 'respond',
        conditional: true,
        status: 'success',
        occurred_at: '2026-01-01T00:00:00.500Z',
      },
    ],
    executed_node_names: ['retrieve'],
    failed_nodes: [],
    note: 'Derived from node updates.',
  },
  cost: {
    available: true,
    estimated: true,
    amount_usd: 0.0012,
    input_cost_per_1k: 0.001,
    output_cost_per_1k: 0.002,
    pricing_source: 'configured pricing',
    reason: 'Estimated from reported token usage and configured model pricing.',
  },
  spans: [
    {
      id: 'span-1',
      kind: 'chain',
      name: 'retrieve',
      source: 'callback',
      status: 'success',
      started_at: '2026-01-01T00:00:00Z',
      ended_at: '2026-01-01T00:00:00.500Z',
      duration_ms: 500,
      error_type: null,
      attributes: {},
    },
  ],
  debug: {
    query: {
      original: 'How do I set up VPN?',
      retrieval_queries: ['vpn setup steps'],
      transformations: [{ type: 'rewrite', value: 'vpn setup steps' }],
      plan: { route: 'retrieval' },
      not_captured: [],
    },
    retrieval: {
      runs: [
        {
          id: 'run-1',
          attempt: 1,
          query: 'vpn setup steps',
          backend: 'hybrid',
          latency_ms: 120,
          hit_count: 2,
          candidate_count: 5,
          denied_count: 0,
          top_score: 0.91,
          policy_version: 'v1',
          fallback_used: false,
          chunks: [
            {
              marker: '[1]',
              rank: 1,
              document_id: 'doc-1',
              title: 'VPN Setup Guide',
              version: '1',
              page: 2,
              section: 'Setup',
              chunk_id: 'doc-1:chunk-1',
              score: 0.91,
              backend: 'hybrid',
              rerank_score: 0.95,
              rank_before: 2,
              rank_after: 1,
              content: 'Install the VPN client.',
              content_truncated: false,
              selection: 'included',
            },
            {
              marker: '[2]',
              rank: 2,
              document_id: 'doc-2',
              title: 'Old FAQ',
              version: '1',
              page: null,
              section: '',
              chunk_id: 'doc-2:chunk-1',
              score: 0.5,
              backend: 'bm25',
              rerank_score: null,
              rank_before: 1,
              rank_after: 2,
              content: 'Legacy instructions.',
              content_truncated: true,
              selection: 'excluded',
            },
          ],
          citations: [],
          filtered: { reason: 'budget' },
        },
      ],
      not_captured: [],
    },
    reranking: { records: [{ reranker: 'cross-encoder' }], not_captured: [] },
    context: {
      runs: [
        {
          id: 'ctx-1',
          attempt: 1,
          retrieval_run_ids: ['run-1'],
          combined: '[1] VPN Setup Guide: Install the VPN client.',
          chars: 48,
          input_tokens: 12,
          llm_call_id: 'llm-1',
          context_window: '8192',
          truncation: 'none',
          deduplication: 'chunk_id',
        },
      ],
    },
    llm: { calls: [] },
    attempts: [],
    corrections: [],
    final: {
      response: 'Open the VPN client and connect.',
      citations: [],
      claim_map: [],
      score: 95,
      best_score: 95,
      threshold: 80,
      verification: 'verified',
      execution_status: 'completed',
      duration_ms: 1000,
    },
    not_captured: [],
  },
} as unknown as StudioTraceDetail

describe('Agent Inspector UI', () => {
  it('renders inspector tabs and the selected trace lifecycle', () => {
    const html = renderToStaticMarkup(
      createElement(InspectorPanel, {
        activeTab: 'trace',
        onTabChange: () => undefined,
        events: [],
        trace,
        traceError: '',
        status: 'completed',
        streaming: false,
        expanded: false,
        onToggleExpanded: () => undefined,
        onClose: () => undefined,
        sessionId: 'session-1',
        messages: [],
        inspectedMessageId: 'msg-1',
        onInspectMessage: () => undefined,
      }),
    )
    expect(html).toContain('Agent Inspector')
    expect(html).toContain('Knowledge Base')
    expect(html).toContain('Execution Trace')
    expect(html).toContain('Prompt')
    expect(html).toContain('Retrieval')
    expect(html).toContain('Agent Workflow')
    expect(html).toContain('Memory')
    expect(html).toContain('Performance &amp; Cost')
    expect(html).toContain('trace-inspector-1')
    expect(html).toContain('Retrieval')
    expect(html).toContain('query=vpn setup')
    expect(html).toContain('langgraph_conditional')
    expect(html).toContain('policy requires retrieval')
    expect(html).toContain('Hidden model reasoning is not exposed.')
  })

  it('renders live events when no stored trace is selected yet', () => {
    const html = renderToStaticMarkup(
      createElement(InspectorTraceTab, {
        trace: null,
        traceError: 'No stored execution trace matched this turn yet.',
        events: [
          {
            id: 'e1',
            sequence: 1,
            event: 'stage',
            at: '10:00:00',
            label: 'Message received',
            summary: 'How do I set up VPN?',
            status: 'completed',
            requestId: 'request-1',
            turnId: 'turn-1',
            payload: {},
          },
        ],
        status: 'running',
        streaming: true,
      }),
    )
    expect(html).toContain('The turn is still running')
    expect(html).toContain('No stored execution trace matched this turn yet.')
    expect(html).toContain('Message received')
  })

  it('renders actual captured prompt sections with copy controls and explicit gaps', () => {
    const html = renderToStaticMarkup(
      createElement(InspectorPromptTab, { trace }),
    )
    expect(html).toContain('You are the VPN support agent.')
    expect(html).toContain('How do I set up VPN?')
    expect(html).toContain('actual request capture')
    expect(html).toContain('Open the VPN client and connect.')
    expect(html).toContain('Tool schemas are not included in callback messages.')
    expect(html).toContain('Hidden model reasoning')
    expect(html).toContain('Copy')
  })

  it('renders retrieval query rewrites, ranking, inclusion, and assembled context', () => {
    const html = renderToStaticMarkup(
      createElement(InspectorRetrievalTab, { trace }),
    )
    expect(html).toContain('How do I set up VPN?')
    expect(html).toContain('vpn setup steps')
    expect(html).toContain('VPN Setup Guide')
    expect(html).toContain('doc-1:chunk-1')
    expect(html).toContain('included')
    expect(html).toContain('excluded')
    expect(html).toContain('Install the VPN client.')
    expect(html).toContain('[1] VPN Setup Guide: Install the VPN client.')
    expect(html).toContain('cross-encoder')
  })

  it('renders tool calls, workflow loading state, and executed path', () => {
    const html = renderToStaticMarkup(
      createElement(InspectorWorkflowTab, { trace }),
    )
    expect(html).toContain('search_vpn_knowledge_base')
    expect(html).toContain('Search the VPN knowledge base.')
    expect(html).toContain('Found 2 chunks')
    expect(html).toContain('Arguments (redacted where sensitive)')
    expect(html).toContain('Loading workflow graph')
  })

  it('renders token usage, unavailable exact token ids, and estimated cost', () => {
    const html = renderToStaticMarkup(
      createElement(InspectorCostTab, { sessionId: 'session-1', trace }),
    )
    expect(html).toContain('Tokenization &amp; context usage')
    expect(html).toContain('8192')
    expect(html).toContain('Provider does not expose token ids.')
    expect(html).toContain('No truncation decision was recorded.')
    expect(html).toContain('estimated')
    expect(html).toContain('configured pricing')
    expect(html).toContain('$0.0012')
  })

  it('renders message picker rows with trace ids and selection', () => {
    const html = renderToStaticMarkup(
      createElement(InspectorChatTab, {
        messages: [
          {
            id: 'user-1',
            role: 'user',
            content: 'How do I set up VPN?',
            createdAt: '2026-01-01T00:00:00Z',
          },
          {
            id: 'msg-1',
            role: 'assistant',
            content: 'Open the VPN client and connect.',
            createdAt: '2026-01-01T00:00:01Z',
            assistant: {
              id: 'msg-1',
              role: 'assistant',
              trace_id: 'trace-inspector-1',
              request_id: 'request-1',
              turn_id: 'turn-1',
              content: 'Open the VPN client and connect.',
              pending: false,
              verification: 'verified',
              verification_label: 'Verified',
              score: 95,
              best_score: 95,
              threshold: 80,
              execution_status: 'completed',
              issues: [],
              feedback: '',
              timeline: [],
              tools: [],
              plan: {},
              evaluations: [],
              corrections: [],
              correction_attempts: 0,
              demo_mode: false,
              created_at: '2026-01-01T00:00:00Z',
              completed_at: '2026-01-01T00:00:01Z',
            },
          },
        ],
        inspectedMessageId: 'msg-1',
        onInspectMessage: () => undefined,
        trace,
        traceError: '',
      }),
    )
    expect(html).toContain('Open the VPN client and connect.')
    expect(html).toContain('trace trace-inspector-1')
    expect(html).toContain('selected')
  })

  it('normalizes assistant trace_id from public payloads', () => {
    const assistant = normalizeAssistant({
      content: 'Hello',
      trace_id: 'trace-123',
      request_id: 'req-1',
    })
    expect(assistant.trace_id).toBe('trace-123')
    expect(assistant.request_id).toBe('req-1')
  })
})
