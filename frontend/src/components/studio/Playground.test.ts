import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  PlaygroundBenchmarkReport,
  PlaygroundComparison,
  PlaygroundDashboard,
  PlaygroundLabDetail,
  PlaygroundLabMeta,
  PlaygroundResult,
  PlaygroundRun,
} from '../../api/playground'
import { formatDelta, formatMetricValue } from '../../lib/playground'
import { humanizeKey } from '../../lib/studio'
import DashboardView from './DashboardView'
import LabVisualization from './LabVisualization'
import {
  AgentEngineeringLabView,
  EvaluationOptimizationLabView,
  InfrastructurePerformanceLabView,
  LlmInternalsLabView,
  MemoryKnowledgeLabView,
  RagEngineeringFullLabView,
} from './LabWorkbench'
import { ComparisonPanel } from './PlaygroundCompare'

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

function queueResource(
  data: unknown,
  error = '',
  busy = false,
): void {
  resourceState.queue.push({
    data,
    error,
    busy,
    reload: () => undefined,
  })
}

function visibleText(html: string): string {
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;|&apos;/g, "'")
    .replace(/&nbsp;/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

const GENERATED_AT = '2026-12-29T12:00:00Z'

function envelope(
  labId: string,
  payload: Record<string, unknown>,
  overrides: Partial<PlaygroundResult> = {},
): PlaygroundResult {
  return {
    schema_version: 'playground-result-v1',
    lab_id: labId,
    summary: `${labId} summary`,
    metrics: { primary: 1 },
    primary_metric: {
      key: 'primary',
      label: 'Primary metric',
      value: 1,
      unit: '',
      evidence: 'actual',
    },
    result: payload,
    evaluation: {
      score: 1,
      passed: true,
      checks: [
        {
          name: 'non_empty_output',
          passed: true,
          detail: 'Produced an evidenced result.',
          weight: 1,
        },
      ],
      summary: 'All checks passed.',
    },
    evidence: [
      {
        kind: 'actual',
        label: 'Local execution',
        detail: 'Executed in-process.',
        source: 'test',
      },
    ],
    evidence_kinds: ['actual'],
    trace: [
      {
        name: 'run',
        status: 'ok',
        duration_ms: 1.5,
        summary: 'Completed.',
        evidence_kind: 'actual',
      },
    ],
    debug: {
      warnings: [],
      errors: [],
      notes: [],
      details: {},
    },
    duration_ms: 12.5,
    generated_at: GENERATED_AT,
    note: 'Fixture result.',
    ...overrides,
  }
}

beforeEach(() => {
  resourceState.queue.length = 0
})

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

describe('playground formatting helpers', () => {
  it('formats metric values, units, and signed deltas consistently', () => {
    expect(formatMetricValue(17, 'tokens')).toBe('17 tokens')
    expect(formatMetricValue(12.5, 'ms')).toBe('13 ms')
    expect(formatMetricValue(1536, 'bytes')).toBe('1.5 KB')
    expect(formatMetricValue(0.7407)).toBe('0.7407')
    expect(formatMetricValue(null)).toBe('—')
    expect(formatMetricValue(true)).toBe('Yes')
    expect(formatDelta(0.24)).toBe('+0.24')
    expect(formatDelta(-0.0463)).toBe('-0.0463')
    expect(formatDelta(0)).toBe('0')
    expect(formatDelta(undefined)).toBe('—')
  })

  it('keeps humanized ids readable', () => {
    expect(humanizeKey('llm-internals')).toBe('Llm Internals')
    expect(humanizeKey('recall_at_5')).toBe('Recall At 5')
  })
})

// ---------------------------------------------------------------------------
// Comparison panel
// ---------------------------------------------------------------------------

const COMPARISON: PlaygroundComparison = {
  items: [
    {
      kind: 'run',
      id: 'run_hybrid',
      run_id: 'run_hybrid',
      experiment_id: 'exp_hybrid',
      lab_id: 'rag-engineering',
      lab_label: 'RAG Engineering',
      name: 'Hybrid heading',
      status: 'succeeded',
      summary: 'Hybrid retrieval returned 5 hits.',
      metrics: { recall_at_5: 0.7407, leakage_cases: 0 },
      primary_metric: {
        key: 'recall_at_5',
        label: 'Recall@5',
        value: 0.7407,
        unit: '',
        evidence: 'actual',
      },
      evaluation: { score: 0.92, passed: true, summary: 'Passed.' },
      evidence_kinds: ['actual'],
      duration_ms: 12.5,
      config: { strategy: 'hybrid', top_k: 5 },
      created_at: GENERATED_AT,
      finished_at: GENERATED_AT,
      result_available: true,
    },
    {
      kind: 'run',
      id: 'run_bm25',
      run_id: 'run_bm25',
      experiment_id: '',
      lab_id: 'rag-engineering',
      lab_label: 'RAG Engineering',
      name: 'BM25 baseline',
      status: 'succeeded',
      summary: 'BM25 returned 5 hits.',
      metrics: { recall_at_5: 0.5, leakage_cases: 0 },
      primary_metric: {
        key: 'recall_at_5',
        label: 'Recall@5',
        value: 0.5,
        unit: '',
        evidence: 'actual',
      },
      evaluation: { score: 0.7, passed: false, summary: 'One check failed.' },
      evidence_kinds: ['actual', 'estimated'],
      duration_ms: 8.2,
      config: { strategy: 'bm25_baseline', top_k: 5 },
      created_at: GENERATED_AT,
      finished_at: GENERATED_AT,
      result_available: true,
    },
  ],
  same_lab: true,
  labs: ['rag-engineering'],
  comparable: true,
  metrics: [
    {
      key: 'recall_at_5',
      values: { run_hybrid: 0.7407, run_bm25: 0.5 },
      delta: 0.2407,
      changed: true,
    },
    {
      key: 'leakage_cases',
      values: { run_hybrid: 0, run_bm25: 0 },
      delta: 0,
      changed: false,
    },
  ],
  config: {
    configs: {
      run_hybrid: { strategy: 'hybrid', top_k: 5 },
      run_bm25: { strategy: 'bm25_baseline', top_k: 5 },
    },
    differences: [
      {
        key: 'strategy',
        values: { run_hybrid: 'hybrid', run_bm25: 'bm25_baseline' },
        changed: true,
      },
    ],
    rows: [
      {
        key: 'strategy',
        values: { run_hybrid: 'hybrid', run_bm25: 'bm25_baseline' },
        changed: true,
      },
      {
        key: 'top_k',
        values: { run_hybrid: 5, run_bm25: 5 },
        changed: false,
      },
    ],
  },
  summary: 'Comparing 2 runs in RAG Engineering; higher Recall@5 wins.',
  note: 'Gold labels are provisional.',
  generated_at: GENERATED_AT,
}

describe('ComparisonPanel', () => {
  it('shows items, metric deltas, config differences, and evidence badges', () => {
    const html = renderToStaticMarkup(
      createElement(ComparisonPanel, { comparison: COMPARISON }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Same lab')
    expect(visible).toContain('Comparable')
    expect(visible).toContain('RAG Engineering')
    expect(visible).toContain('Comparing 2 runs in RAG Engineering')
    expect(visible).toContain('Gold labels are provisional.')
    expect(visible).toContain('Hybrid heading')
    expect(visible).toContain('BM25 baseline')
    expect(visible).toContain('experiment exp_hybrid')
    expect(visible).toContain('0.7407')
    expect(visible).toContain('0.92')
    expect(visible).toContain('Passed')
    expect(visible).toContain('Failed')
    expect(visible).toContain('Actual')
    expect(visible).toContain('Estimated')
    expect(visible).toContain('Recall At 5')
    expect(visible).toContain('+0.2407')
    expect(visible).toContain('Configuration differences')
    expect(visible).toContain('bm25_baseline')
    expect(html).toContain('pg-row--changed')
    expect(html).toContain('title="Measured or executed locally by the backend."')
    expect(html).toContain(
      'title="Calculated from reference assumptions or formulas, not directly measured."',
    )
  })
})

// ---------------------------------------------------------------------------
// Six lab visualizers
// ---------------------------------------------------------------------------

describe('LabVisualization', () => {
  it('renders LLM internals tokens, simulated sampling, generation, and estimates', () => {
    const result = envelope('llm-internals', {
      tokenization: {
        encoding: 'tiktoken:cl100k_base',
        actual: true,
        count: 2,
        tokens: [
          { index: 1, id: 849, text: 'Hello' },
          { index: 2, id: 123, text: ' world' },
        ],
        truncated: false,
      },
      sampling: {
        label: 'Simulated toy n-gram sampling',
        temperature: 0.7,
        top_k: 20,
        top_p: 0.9,
        first_step: {
          top_candidates: [
            { token: 'hello', probability: 0.6 },
            { token: 'world', probability: 0.25 },
          ],
        },
        steps: [{ chosen: 'vpn', probability: 0.625 }],
        simulated_text: 'simulated vpn guidance',
      },
      generation: {
        source: 'simulated_toy_ngram',
        provider: '',
        label: 'Simulated local n-gram generation (not a real LLM)',
        text: 'VPN guidance from a simulated model.',
        output_tokens: 48,
        fallback_reason: 'provider not configured',
      },
      kv_cache: {
        profile: 'chat-7b',
        profile_label: '7B GQA reference profile',
        precision: 'fp16',
        tokens: 65,
        batch_size: 1,
        bytes_per_token: 131072,
        total_bytes: 8519680,
        total_mb: 8.125,
        estimated_flops_billions: 936,
        formula:
          '2 tensors * layers * kv_heads * head_dim * tokens * batch * bytes_per_element',
        flops_formula: '2 * params * (prompt_tokens + output_tokens) * batch (estimated lower bound)',
      },
      context: { window: 4096, tokens_used: 65, utilization: 0.0159 },
    })
    const html = renderToStaticMarkup(
      createElement(LabVisualization, { labId: 'llm-internals', result }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Actual tokenization')
    expect(visible).toContain('tiktoken:cl100k_base')
    expect(visible).toContain('Hello')
    expect(visible).toContain('world')
    expect(visible).toContain('Simulated sampling')
    expect(visible).toContain('Simulated local n-gram generation')
    expect(visible).toContain('simulated vpn guidance')
    expect(visible).toContain('provider not configured')
    expect(visible).toContain('Estimated inference cost')
    expect(visible).toContain('7B GQA reference profile')
    expect(visible).toContain('8.125 MB')
    expect(visible).toContain('936 B')
    expect(visible).toContain('1.59%')
    expect(html).toContain(
      'title="Deterministic simulation; not real model execution."',
    )
  })

  it('renders RAG engineering hits, provisional gold labels, and comparison deltas', () => {
    const result = envelope('rag-engineering', {
      query: 'How do I install the VPN client?',
      strategy: 'hybrid',
      backend: 'hybrid',
      top_k: 5,
      chunk_strategy: 'recursive',
      hits: [
        {
          rank: 1,
          chunk_id: 'c1',
          document_id: 'd1',
          title: 'VPN Setup Guide',
          section: 'Install',
          score: 0.88,
          backend: 'hybrid',
          snippet: 'Install the VPN client from the Company Portal.',
        },
      ],
      hit_count: 1,
      denied_count: 1,
      candidate_count: 10,
      query_latency_ms: 2.4,
      corpus: {
        chunk_count: 65,
        document_count: 9,
        chunk_strategy: 'recursive',
      },
      gold_evaluation: {
        available: true,
        dataset_id: 'D-01',
        version: 'rag-gold-v1',
        status: 'provisional',
        labels_reviewed: false,
        metrics: { recall_at_5: 0.7407, mrr: 0.5506 },
      },
      comparison: {
        strategy: 'bm25_baseline',
        backend: 'bm25',
        query_latency_ms: 1.8,
        denied_count: 0,
        hits: [
          {
            chunk_id: 'c9',
            document_id: 'd9',
            title: 'Password Policy',
            score: 0.4,
          },
        ],
        gold: {
          available: true,
          metrics: { recall_at_5: 0.5, mrr: 0.4 },
        },
        metric_deltas: { recall_at_5: 0.2407, mrr: 0.1506 },
      },
      failures: ['No relevant hit for: password reset'],
      label: 'Actual retrieval over authorized corpus.',
    })
    const html = renderToStaticMarkup(
      createElement(LabVisualization, { labId: 'rag-engineering', result }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('How do I install the VPN client?')
    expect(visible).toContain('VPN Setup Guide')
    expect(visible).toContain('Install the VPN client from the Company Portal.')
    expect(visible).toContain('Access-denied chunks')
    expect(visible).toContain('Provisional labels')
    expect(visible).toContain(
      'Labels are provisional and not human-reviewed',
    )
    expect(visible).toContain('0.7407')
    expect(visible).toContain('Strategy comparison: bm25_baseline')
    expect(visible).toContain('Password Policy')
    expect(visible).toContain('+0.2407')
    expect(visible).toContain('Failures (1)')
    expect(visible).toContain('No relevant hit for: password reset')
  })

  it('renders agent topology, guardrails, observations, and critique progression', () => {
    const result = envelope('agent-engineering', {
      topology: 'reflective',
      graph: {
        nodes: [
          { id: 'prepare', label: 'Prepare context', type: 'prepare' },
          { id: 'draft', label: 'Draft', type: 'draft' },
          { id: 'critique', label: 'Critique', type: 'evaluate' },
          { id: 'revise', label: 'Revise', type: 'revise' },
        ],
        edges: [
          { source: 'prepare', target: 'draft', conditional: false },
          { source: 'draft', target: 'critique', conditional: false },
          {
            source: 'critique',
            target: 'revise',
            conditional: true,
            label: 'issues?',
          },
          { source: 'revise', target: 'critique', conditional: false },
        ],
      },
      visited_nodes: ['prepare', 'draft', 'critique', 'revise', 'critique'],
      plan: ['Retrieve knowledge', 'Draft answer', 'Critique and revise'],
      category: 'ticket',
      guardrail: {
        allowed: true,
        risk: 'none',
        reasons: ['No policy violation detected'],
        pii_redacted: true,
      },
      provider: {
        used: false,
        fallback_reason: 'Gemini is not configured',
        mode: 'deterministic-local-rules',
      },
      critique: {
        passed: true,
        issues: [],
        score: 1,
        word_count: 95,
      },
      initial_critique: {
        passed: false,
        issues: ['missing_citation'],
        score: 0.6667,
        word_count: 81,
      },
      observations: [
        {
          tool: 'classify_request',
          summary: 'category=ticket, urgency=high',
        },
      ],
      knowledge: {
        hits: [
          {
            chunk_id: 'c1',
            document_id: 'd1',
            title: 'VPN Setup Guide',
            section: 'Install',
            score: 0.88,
          },
        ],
        denied_count: 1,
      },
      initial_draft: 'Initial answer without a citation.',
      final: 'Final answer with a grounded citation.',
      step_count: 5,
      max_steps: 6,
      label: 'Deterministic local agent workflow.',
    })
    const html = renderToStaticMarkup(
      createElement(LabVisualization, {
        labId: 'agent-engineering',
        result,
      }),
    )
    const visible = visibleText(html)

    expect(html).toContain('aria-label="reflective agent topology graph"')
    expect(visible).toContain('Prepare context')
    expect(visible).toContain('Draft')
    expect(visible).toContain('Critique')
    expect(visible).toContain('Revise')
    expect(visible).toContain('issues?')
    expect(visible).toContain('1. prepare')
    expect(visible).toContain('Deterministic local rules')
    expect(visible).toContain('fallback: Gemini is not configured')
    expect(visible).toContain('guardrail allowed (risk none)')
    expect(visible).toContain('PII redacted')
    expect(visible).toContain('category ticket')
    expect(visible).toContain('classify_request')
    expect(visible).toContain('VPN Setup Guide')
    expect(visible).toContain('Initial answer without a citation.')
    expect(visible).toContain('Final answer with a grounded citation.')
    expect(visible).toContain('issues found')
  })

  it('renders evaluation release gates, answer cases, retrieval comparison, and suggestions', () => {
    const result = envelope('evaluation-optimization', {
      dataset_scope: 'both',
      release_gate: {
        passed: true,
        checks: { faithfulness: true, hallucination: true, recall: true },
        summary: {
          faithfulness: 1,
          high_risk_ratio: 0,
          recall: 0.7407,
        },
      },
      answers: {
        baseline: {
          strategy: 'concise',
          metrics: {
            faithfulness: 0.6833,
            relevance: 0.2533,
            expected_coverage: 0.3667,
          },
          risk_counts: { low: 4, medium: 0, high: 1 },
          high_risk_ratio: 0.2,
        },
        candidate: {
          strategy: 'evidence_first',
          metrics: {
            faithfulness: 1,
            relevance: 0.6,
            expected_coverage: 0.8,
          },
          risk_counts: { low: 5, medium: 0, high: 0 },
          high_risk_ratio: 0,
        },
        deltas: {
          faithfulness: 0.3167,
          relevance: 0.3467,
          expected_coverage: 0.4333,
        },
        cases: [
          {
            index: 1,
            question: 'How do I install the VPN client?',
            baseline_answer: 'Open the portal.',
            candidate_answer:
              'Open the Company Portal and install the VPN client.',
            passed: true,
            failure_reasons: [],
          },
          {
            index: 2,
            question: 'How do I reset MFA?',
            baseline_answer: 'Ask support.',
            candidate_answer: 'Use self-service reset.',
            passed: false,
            failure_reasons: ['missed_expected_term'],
          },
        ],
        failures: [{ question: 'How do I reset MFA?' }],
      },
      retrieval: {
        baseline: {
          strategy: 'fixed',
          metrics: { recall_at_5: 0.2593, mrr: 0.1926 },
          duration_ms: 2.1,
        },
        candidate: {
          strategy: 'hybrid',
          metrics: { recall_at_5: 0.7407, mrr: 0.55 },
          duration_ms: 3.4,
        },
        deltas: { recall_at_5: 0.4814, mrr: 0.3574 },
        cases: [{ id: 'q-001' }],
        failures: [
          {
            question: 'Legacy printer setup',
            failure_reasons: ['zero_hit'],
          },
        ],
      },
      suggestions: ['Cover the required expected concepts.'],
      label: 'Actual local evaluation metrics.',
    })
    const html = renderToStaticMarkup(
      createElement(LabVisualization, {
        labId: 'evaluation-optimization',
        result,
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Release gate')
    expect(visible).toContain('Passed')
    expect(visible).toContain('Faithfulness: pass')
    expect(visible).toContain('Hallucination: pass')
    expect(visible).toContain('Recall: pass')
    expect(visible).toContain('Answer quality: evidence_first vs concise')
    expect(visible).toContain('+0.3167')
    expect(visible).toContain('Candidate faithfulness')
    expect(visible).toContain('High-risk answers')
    expect(visible).toContain('Answer cases (2)')
    expect(visible).toContain('How do I install the VPN client?')
    expect(visible).toContain('Use self-service reset.')
    expect(visible).toContain('missed_expected_term')
    expect(visible).toContain('Retrieval quality: hybrid vs fixed')
    expect(visible).toContain('+0.4814')
    expect(visible).toContain('Legacy printer setup')
    expect(visible).toContain('Cover the required expected concepts.')
  })

  it('renders memory coverage, strategy comparison, isolation, and selected turns', () => {
    const result = envelope('memory-knowledge', {
      strategy: 'summary',
      selection_mode: 'extractive_summary',
      context: 'Assembled context: ticket TKT-1042, split tunnel, self-service reset.',
      selected_items: [
        {
          index: 1,
          turn_id: 't1',
          role: 'assistant',
          content:
            'Noted. Your support ticket is TKT-1042 and your VPN routing preference is split tunnel.',
          tokens: 23,
        },
      ],
      selected_count: 4,
      dropped_count: 0,
      context_tokens: 64,
      token_budget: 120,
      token_encoding: 'tiktoken:cl100k_base',
      actual_tokenizer: true,
      coverage: {
        expected_terms: ['split tunnel', 'TKT-1042', 'self-service reset'],
        covered_terms: ['split tunnel', 'TKT-1042', 'self-service reset'],
        missing_terms: [],
        coverage: 1,
      },
      vector_ranking: [],
      graph: {},
      isolation_probe: {
        caller_turns_written: 6,
        caller_turns_visible: 6,
        caller_foreign_leaks: 0,
        other_principal_leaks: 0,
        other_tenant_leaks: 0,
        foreign_visibility_correct: true,
        passed: true,
      },
      strategy_comparison: [
        {
          strategy: 'buffer',
          selection_mode: 'chronological_tail',
          selected_count: 4,
          dropped_count: 0,
          context_tokens: 55,
          token_budget: 120,
          fact_coverage: 0.3333,
          duration_ms: 1.2,
        },
        {
          strategy: 'summary',
          selection_mode: 'extractive_summary',
          selected_count: 4,
          dropped_count: 0,
          context_tokens: 64,
          token_budget: 120,
          fact_coverage: 1,
          duration_ms: 0.2,
        },
        {
          strategy: 'graph',
          selection_mode: 'graph_fact_ranking',
          selected_count: 4,
          dropped_count: 0,
          context_tokens: 67,
          token_budget: 120,
          fact_coverage: 1,
          duration_ms: 0.4,
        },
      ],
      best_strategy: 'graph',
      memory_store: {
        backend: 'ephemeral_sqlite_memory_store',
        access_scoped: true,
        durable_user_memory_modified: false,
      },
      label:
        'Actual execution of MemoryStore, token counting, and isolation probes.',
    })
    const html = renderToStaticMarkup(
      createElement(LabVisualization, {
        labId: 'memory-knowledge',
        result,
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Expected-fact coverage')
    expect(visible).toContain('100.0%')
    expect(visible).toContain('64 / 120')
    expect(visible).toContain('Assembled context: ticket TKT-1042')
    expect(visible).toContain(
      'Your support ticket is TKT-1042 and your VPN routing preference is split tunnel.',
    )
    expect(visible).toContain('Strategy comparison (best: graph)')
    expect(visible).toContain('33.3%')
    expect(html).toContain('pg-row--best')
    expect(visible).toContain('Isolation passed')
    expect(visible).toContain('foreign visibility correct')
    expect(visible).toContain('durable user memory untouched')
    expect(visible).toContain('ephemeral_sqlite_memory_store')
  })

  it('renders infrastructure measurements with explicit GPU and estimate limits', () => {
    const result = envelope('infrastructure-performance', {
      environment: {
        python_version: '3.12.15',
        platform: 'macOS-arm64',
        machine: 'arm64',
        cpu_count: 10,
        gpu_benchmark_measured: false,
        vllm_module_present: false,
        nvidia_smi_present: false,
        note: 'All measurements executed in-process on local CPU. GPU/vLLM serving capacity was not benchmarked and is not claimed.',
      },
      sections: {
        retrieval: {
          label: 'Actual local retrieval concurrency measurement.',
          workers: 4,
          total_requests: 12,
          correctness_rate: 1,
          speedup: 0.7936,
          sequential: { qps: 4461.9352, p95_ms: 0.2388 },
          concurrent: { qps: 3540.9553, p95_ms: 0.3226 },
          estimated_little_law_ceiling_qps: 17921.147,
          estimate_note:
            "Little's law ceiling = workers / measured sequential mean latency; an upper-bound estimate, not a load-test measurement.",
        },
        ingestion: {
          label: 'Actual local chunk_document execution.',
          documents: 8,
          repeats: 2,
          fastest_strategy: 'heading',
          strategies: {
            fixed: {
              chunks_per_pass: 22,
              chunks_per_second: 161172,
              documents_per_second: 5860,
              duration_ms: 0.273,
              stable_chunk_counts: true,
            },
            heading: {
              chunks_per_pass: 65,
              chunks_per_second: 210000,
              documents_per_second: 7600,
              duration_ms: 0.19,
              stable_chunk_counts: true,
            },
            recursive: {
              chunks_per_pass: 58,
              chunks_per_second: 149061,
              documents_per_second: 20560,
              duration_ms: 0.7782,
              stable_chunk_counts: true,
            },
          },
        },
        embedding_cache: {
          label:
            'Actual local run with FakeEmbeddingProvider hash vectors; not neural embedding latency or quality.',
          cold: { duration_ms: 7.5123, cache_misses: 56 },
          warm: { duration_ms: 0.154, cache_hits_delta: 58 },
          speedup: 48.7812,
          vectors_equal: true,
        },
        response_cache: {
          label:
            'Actual local InMemoryResponseCache timing with DeterministicProvider.',
          cold: { per_op_us: 4.429 },
          warm: { per_op_us: 0.892 },
          speedup: 5.1918,
          correctness: true,
        },
      },
      label: 'Measured local CPU behavior with labelled offline components.',
    })
    const html = renderToStaticMarkup(
      createElement(LabVisualization, {
        labId: 'infrastructure-performance',
        result,
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('CPU cores')
    expect(visible).toContain('10')
    expect(visible).toContain('GPU benchmark')
    expect(visible).toContain('Not measured')
    expect(visible).toContain('No GPU/vLLM capacity is claimed.')
    expect(visible).toContain('Retrieval concurrency')
    expect(visible).toContain('Sequential QPS')
    expect(visible).toContain('Thread-pool QPS')
    expect(visible).toContain("Little's law ceiling:")
    expect(visible).toContain('upper-bound estimate, not a load-test measurement')
    expect(visible).toContain('Embedding cache (fake hash vectors)')
    expect(visible).toContain('FakeEmbeddingProvider hash vectors')
    expect(visible).toContain('Vectors equal')
    expect(visible).toContain('Response cache')
    expect(visible).toContain('Fastest strategy: heading')
    expect(visible).toContain('Estimated')
    expect(visible).toContain(
      'GPU/vLLM serving capacity was not benchmarked and is not claimed.',
    )
    expect(visible).toContain('nvidia-smi present')
  })
})

// ---------------------------------------------------------------------------
// Lab workbench
// ---------------------------------------------------------------------------

const LAB_META: PlaygroundLabMeta = {
  id: 'llm-internals',
  label: 'LLM Internals & Inference',
  tagline: 'Tokenize, sample, and estimate inference cost',
  description: 'Explore tokenization and decoding.',
  icon: 'spark',
  step_labels: [
    'Learn',
    'Configure',
    'Execute',
    'Visualize',
    'Compare',
    'Evaluate',
    'Debug',
    'Save',
  ],
  learn: {
    objectives: ['Understand tokenization and KV-cache estimates.'],
    evidence_guide: ['Token counts are measured; sampling is simulated.'],
    concepts: [
      {
        title: 'Tokens before words',
        body: 'Models read token IDs rather than raw characters.',
      },
    ],
  },
  config_fields: [
    {
      key: 'prompt',
      label: 'Prompt',
      type: 'textarea',
      default: 'Explain RAG',
      help: 'Input text to tokenize.',
    },
    {
      key: 'temperature',
      label: 'Temperature',
      type: 'number',
      default: 0.7,
      min: 0,
      max: 2,
      step: 0.1,
    },
  ],
  default_config: { prompt: 'Explain RAG', temperature: 0.7 },
  presets: [
    {
      id: 'greedy',
      label: 'Greedy decoding',
      description: 'Deterministic lowest-temperature sampling.',
      config: { temperature: 0 },
    },
  ],
  capabilities: ['Actual tokenizer measurement', 'Simulated sampling'],
  notes: ['KV cache and FLOPs are formula-based estimates, not measurements.'],
  available: true,
  supports_async: true,
}

function runFixture(overrides: Partial<PlaygroundRun> = {}): PlaygroundRun {
  return {
    id: 'run_1',
    lab_id: 'llm-internals',
    experiment_id: 'exp_1',
    name: 'Baseline experiment',
    config: { prompt: 'Explain RAG', temperature: 0.7 },
    status: 'succeeded',
    summary: 'Tokenized prompt and sampled tokens.',
    metrics: { prompt_tokens: 17 },
    primary_metric: {
      key: 'prompt_tokens',
      label: 'Prompt tokens',
      value: 17,
      unit: 'tokens',
      evidence: 'actual',
    },
    error: '',
    job_id: '',
    trigger: 'manual',
    duration_ms: 12.5,
    created_at: GENERATED_AT,
    started_at: GENERATED_AT,
    finished_at: GENERATED_AT,
    durable: true,
    evaluation_score: 1,
    evaluation_passed: true,
    ...overrides,
  }
}

function experimentFixture(
  id: string,
  name: string,
): PlaygroundLabDetail['experiments'][number] {
  return {
    id,
    lab_id: 'llm-internals',
    name,
    description: 'Saved baseline configuration',
    config: { prompt: 'Explain RAG', temperature: 0 },
    tags: ['baseline'],
    created_at: GENERATED_AT,
    updated_at: GENERATED_AT,
    durable: true,
  }
}

function labDetailFixture(): PlaygroundLabDetail {
  return {
    lab: LAB_META,
    recent_runs: [runFixture()],
    experiments: [experimentFixture('exp_1', 'Greedy baseline')],
    progress: {
      lab_id: 'llm-internals',
      label: LAB_META.label,
      completed_steps: ['learn', 'configure'],
      completed_count: 2,
      total_steps: 8,
      ratio: 0.25,
      completions: { learn: 1, configure: 1 },
      last_completed_at: GENERATED_AT,
    },
  }
}

describe('LabWorkbench', () => {
  const wrappers: Array<[string, () => ReturnType<typeof createElement>]> = [
    ['llm-internals', () => createElement(LlmInternalsLabView)],
    ['rag-engineering', () => createElement(RagEngineeringFullLabView)],
    ['agent-engineering', () => createElement(AgentEngineeringLabView)],
    [
      'evaluation-optimization',
      () => createElement(EvaluationOptimizationLabView),
    ],
    ['memory-knowledge', () => createElement(MemoryKnowledgeLabView)],
    [
      'infrastructure-performance',
      () => createElement(InfrastructurePerformanceLabView),
    ],
  ]

  it('renders each of the six lab wrappers with a loading state', () => {
    for (const [labId, render] of wrappers) {
      const html = renderToStaticMarkup(render())
      const visible = visibleText(html)
      expect(visible).toContain(humanizeKey(labId))
      expect(visible).toContain(
        'Loading lab configuration and recent runs…',
      )
    }
  })

  it('shows a retryable error when the lab cannot be loaded', () => {
    queueResource(null, 'Playground resource not found.')
    const html = renderToStaticMarkup(createElement(LlmInternalsLabView))
    const visible = visibleText(html)

    expect(visible).toContain('Playground resource not found.')
    expect(visible).toContain('Retry')
  })

  it('renders the Learn step with objectives, concepts, evidence labels, and completed steps', () => {
    queueResource(labDetailFixture())
    const html = renderToStaticMarkup(createElement(LlmInternalsLabView))
    const visible = visibleText(html)

    expect(visible).toContain('LLM Internals & Inference')
    expect(visible).toContain('Tokenize, sample, and estimate inference cost')
    expect(html).toContain('aria-label="Experiment workflow"')
    for (const step of [
      'Learn',
      'Configure',
      'Execute',
      'Visualize',
      'Compare',
      'Evaluate',
      'Debug',
      'Save',
    ]) {
      expect(visible).toContain(step)
    }
    expect(html).toContain('pg-step--active')
    expect(html).toContain('pg-step--done')
    expect(visible).toContain('Learning objectives')
    expect(visible).toContain(
      'Understand tokenization and KV-cache estimates.',
    )
    expect(visible).toContain('Tokens before words')
    expect(visible).toContain(
      'Models read token IDs rather than raw characters.',
    )
    expect(visible).toContain('Evidence guide')
    expect(visible).toContain(
      'Token counts are measured; sampling is simulated.',
    )
    expect(visible).toContain('Actual')
    expect(visible).toContain('Estimated')
    expect(visible).toContain('Simulated')
    expect(visible).toContain('Actual tokenizer measurement')
    expect(visible).toContain(
      'KV cache and FLOPs are formula-based estimates, not measurements.',
    )
    expect(visible).toContain('Configure this lab')
    expect(html).toContain(
      'title="Deterministic simulation; not real model execution."',
    )
    expect(html).not.toContain('Baseline experiment')
  })
})

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

const PROGRESS_RAG = {
  lab_id: 'rag-engineering',
  label: 'RAG Engineering',
  completed_steps: ['learn', 'configure'],
  completed_count: 2,
  total_steps: 8,
  ratio: 0.25,
  completions: { learn: 1, configure: 1 },
  last_completed_at: GENERATED_AT,
}

const DASHBOARD_LABS: PlaygroundLabMeta[] = [
  LAB_META,
  {
    ...LAB_META,
    id: 'rag-engineering',
    label: 'RAG Engineering',
    tagline: 'Compare retrieval architectures on a real corpus',
    icon: 'book',
  },
]

const BENCHMARK_MAIN: PlaygroundBenchmarkReport = {
  id: 'rag-performance-benchmark',
  title: 'RAG Performance Benchmark',
  kind: 'benchmark',
  path: 'reports/rag/rag_performance_benchmark.json',
  available: true,
  source_label: 'Existing offline deterministic report artifact',
  environment: 'offline-deterministic',
  live_evidence: false,
  not_quality_evidence: true,
  generated_at: '2026-12-28T20:35:05Z',
  note: 'Timings are measured local execution; semantic quality is not measured by the fake hash provider.',
  retrieval: {
    dataset: {
      version: 'rag-gold-v1',
      status: 'provisional',
      labels_reviewed: false,
    },
    k: 5,
    results: {
      fixed: {
        chunk_count: 24,
        retrievers: {
          bm25: { recall_at_5: 0.2593, mrr: 0.1926 },
          dense_hash_256: { recall_at_5: 0.1481, mrr: 0.0763 },
        },
      },
      heading: {
        chunk_count: 65,
        retrievers: {
          bm25: { recall_at_5: 0.7407, mrr: 0.6072 },
          dense_hash_256: { recall_at_5: 0.6296, mrr: 0.4364 },
        },
      },
      recursive: {
        chunk_count: 58,
        retrievers: {
          bm25: { recall_at_5: 0.6667, mrr: 0.5555 },
        },
      },
    },
  },
}

const BENCHMARK_OPTIMIZATION: PlaygroundBenchmarkReport = {
  id: 'rag-optimization-after',
  title: 'RAG Optimization — After',
  kind: 'optimization',
  path: 'reports/rag/rag_optimization_after.json',
  available: true,
  source_label: 'Existing offline deterministic report artifact',
  environment: 'offline-deterministic',
  live_evidence: false,
  not_quality_evidence: true,
  strategies: {
    fixed: {
      chunk_count: 24,
      bm25: { recall_at_5: 0.2593, mrr: 0.1926 },
    },
    heading: {
      chunk_count: 65,
      bm25: { recall_at_5: 0.7407, mrr: 0.6072 },
    },
  },
}

const BENCHMARK_MISSING: PlaygroundBenchmarkReport = {
  id: 'rag-optimization-baseline',
  title: 'RAG Optimization — Baseline',
  kind: 'optimization',
  path: 'reports/rag/missing.json',
  available: false,
  reason: 'Report artifact is missing from the deployment.',
}

const BENCHMARK_PLAYGROUND: PlaygroundBenchmarkReport = {
  id: 'playground-local-baseline',
  title: 'AI Engineering Playground Local Baseline',
  kind: 'playground-baseline',
  path: 'reports/playground/playground_local_baseline.json',
  available: true,
  benchmark_version: 'playground-local-baseline-v1',
  source_label: 'Committed local Playground baseline (offline)',
  environment: 'offline-local-cpu',
  environment_details: {
    python_version: '3.12.15',
    platform: 'Darwin-arm64',
    machine: 'arm64',
    cpu_count: 10,
    tokenizer: 'tiktoken:cl100k_base',
    tokenizer_actual: true,
    offline: true,
    live_provider_calls: false,
  },
  live_evidence: false,
  not_quality_evidence: true,
  generated_at: GENERATED_AT,
  note: 'Offline default-configuration run of all six Playground labs.',
  labs: [
    {
      lab_id: 'llm-internals',
      label: 'LLM Internals & Inference',
      primary_metric: {
        key: 'prompt_tokens',
        label: 'Prompt tokens',
        value: 17,
        unit: 'tokens',
        evidence: 'actual',
      },
      evaluation: { score: 1, passed: true, summary: 'Checks passed.' },
      evidence_kinds: ['actual', 'estimated', 'simulated'],
      duration_ms: 56.3,
      warnings: [],
    },
    {
      lab_id: 'rag-engineering',
      label: 'RAG Engineering',
      primary_metric: {
        key: 'recall_at_5',
        label: 'Recall@5 (offline gold set)',
        value: 0.7407,
        unit: '',
        evidence: 'actual',
      },
      evaluation: { score: 1, passed: true, summary: 'Checks passed.' },
      evidence_kinds: ['actual'],
      duration_ms: 180.7,
      warnings: ['Gold-set labels are provisional.'],
    },
  ],
}

const RUN_FAILED = runFixture({
  id: 'run_failed',
  name: 'Failing embedding run',
  status: 'failed',
  summary: 'Execution failed.',
  primary_metric: {},
  evaluation_passed: null,
  evaluation_score: null,
  error: 'Provider timeout',
  duration_ms: 50,
})

const RUN_ACTIVE = runFixture({
  id: 'run_active',
  name: 'Running memory experiment',
  lab_id: 'memory-knowledge',
  status: 'running',
  summary: 'In progress.',
  primary_metric: {},
  evaluation_passed: null,
  evaluation_score: null,
})

const DASHBOARD: PlaygroundDashboard = {
  generated_at: GENERATED_AT,
  scope: 'caller-scoped',
  totals: {
    experiments: 3,
    saved_configurations: 2,
    runs: 5,
    recent_runs_7d: 4,
    succeeded_runs: 3,
    failed_runs: 1,
    cancelled_runs: 0,
    active_runs: 1,
    success_rate: 0.75,
  },
  status_counts: {
    queued: 0,
    running: 1,
    succeeded: 3,
    failed: 1,
    cancelled: 0,
  },
  labs: [
    {
      id: 'rag-engineering',
      label: 'RAG Engineering',
      tagline: 'Compare retrieval architectures on a real corpus',
      icon: 'book',
      run_count: 3,
      succeeded_runs: 2,
      failed_runs: 1,
      success_rate: 0.667,
      completed_steps: 2,
      total_steps: 8,
      progress_ratio: 0.25,
    },
    {
      id: 'memory-knowledge',
      label: 'Memory & Knowledge Systems',
      tagline: 'Compare memory strategies and context assembly',
      icon: 'clock',
      run_count: 1,
      succeeded_runs: 0,
      failed_runs: 0,
      success_rate: 0,
      completed_steps: 1,
      total_steps: 8,
      progress_ratio: 0.125,
    },
  ],
  recent_experiments: [experimentFixture('exp_1', 'Baseline hybrid retrieval')],
  saved_configurations: [
    experimentFixture('exp_1', 'Baseline hybrid retrieval'),
    experimentFixture('exp_2', 'Heading chunks with BM25'),
  ],
  execution_history: [
    runFixture({
      id: 'run_rag',
      name: 'Hybrid heading run',
      lab_id: 'rag-engineering',
      summary: 'Retrieved five gold hits.',
      primary_metric: {
        key: 'recall_at_5',
        label: 'Recall@5',
        value: 0.7407,
        unit: '',
        evidence: 'actual',
      },
    }),
    RUN_ACTIVE,
    RUN_FAILED,
  ],
  recent_runs: [runFixture()],
  recent_failures: [RUN_FAILED],
  frequent_labs: [
    {
      lab_id: 'rag-engineering',
      label: 'RAG Engineering',
      run_count: 3,
      share: 0.75,
    },
  ],
  performance: {
    latest_by_lab: [
      {
        lab_id: 'rag-engineering',
        lab_label: 'RAG Engineering',
        run_id: 'run_rag',
        name: 'Hybrid heading run',
        primary_metric: {
          key: 'recall_at_5',
          label: 'Recall@5',
          value: 0.7407,
          unit: '',
          evidence: 'actual',
        },
        previous_value: 0.5,
        delta: 0.2407,
        evaluation_score: 0.9,
        evaluation_passed: true,
        duration_ms: 12.5,
        created_at: GENERATED_AT,
      },
    ],
    recent_succeeded: [
      {
        id: 'run_rag',
        lab_id: 'rag-engineering',
        name: 'Hybrid heading run',
        summary: 'Retrieved five gold hits.',
        primary_metric: {
          key: 'recall_at_5',
          label: 'Recall@5',
          value: 0.7407,
          unit: '',
          evidence: 'actual',
        },
        evaluation_score: 0.9,
        evaluation_passed: true,
        duration_ms: 12.5,
        created_at: GENERATED_AT,
      },
    ],
  },
  learning_progress: {
    steps: [
      'learn',
      'configure',
      'execute',
      'visualize',
      'compare',
      'evaluate',
      'debug',
      'save',
    ],
    labs: {
      'rag-engineering': PROGRESS_RAG,
      'llm-internals': {
        ...PROGRESS_RAG,
        lab_id: 'llm-internals',
        label: 'LLM Internals & Inference',
        completed_steps: ['learn'],
        completed_count: 1,
        ratio: 0.125,
      },
    },
    overall: { completed: 3, total: 16, ratio: 0.1875 },
    overall_completed: 3,
    overall_total: 16,
    overall_ratio: 0.1875,
  },
  benchmarks: [
    BENCHMARK_MAIN,
    BENCHMARK_OPTIMIZATION,
    BENCHMARK_MISSING,
    BENCHMARK_PLAYGROUND,
  ],
  execution: {
    async_jobs_available: true,
    worker: { running: true, poll_seconds: 1 },
    active_runs: 1,
    mode: 'async jobs',
    note: 'Async job queue backed by durable platform jobs with scoped run records.',
  },
  capabilities: {
    labs: 6,
    evidence_kinds: ['actual', 'estimated', 'simulated'],
    experiments_crud: true,
    comparison: true,
    progress_tracking: true,
    benchmark_reports: true,
  },
  note: 'All counts are caller-scoped.',
}

describe('DashboardView', () => {
  it('shows a loading state while dashboard data is pending', () => {
    const html = renderToStaticMarkup(createElement(DashboardView))
    expect(visibleText(html)).toContain('Loading playground dashboard…')
  })

  it('shows a retryable error when the dashboard request fails', () => {
    queueResource(null, 'Sign in to use the AI Engineering Playground.')
    const html = renderToStaticMarkup(createElement(DashboardView))
    const visible = visibleText(html)
    expect(visible).toContain('Sign in to use the AI Engineering Playground.')
    expect(visible).toContain('Retry')
  })

  it('renders totals, experiment creation, history, failures, progress, and benchmark reports', () => {
    queueResource({ dashboard: DASHBOARD, labs: DASHBOARD_LABS })
    const html = renderToStaticMarkup(createElement(DashboardView))
    const visible = visibleText(html)

    expect(visible).toContain('AI Engineering Dashboard')
    expect(visible).toContain('Total experiments 3')
    expect(visible).toContain('Saved configurations 2')
    expect(visible).toContain('Total runs 5')
    expect(visible).toContain('Succeeded runs 3')
    expect(visible).toContain('Active runs 1')
    expect(visible).toContain('success rate 75%')
    expect(visible).toContain('Learning progress 18.8%')
    expect(visible).toContain('3 / 16 lab steps')

    expect(visible).toContain('Create experiment')
    expect(visible).toContain('Baseline hybrid retrieval')
    expect(visible).toContain('LLM Internals & Inference')
    expect(visible).toContain('RAG Engineering')
    expect(visible).toContain('Async job queue available')
    expect(visible).toContain(
      'Async job queue backed by durable platform jobs with scoped run records.',
    )
    expect(visible).toContain('caller-scoped')

    expect(visible).toContain('Recent experiments')
    expect(visible).toContain('Frequent labs')
    expect(visible).toContain('3 run(s)')
    expect(visible).toContain('75% share')

    expect(visible).toContain('Saved configurations')
    expect(visible).toContain('Heading chunks with BM25')
    expect(visible).toContain('baseline')
    expect(visible).toContain('Compare saved experiments (0)')

    expect(visible).toContain('Execution history')
    expect(visible).toContain('Hybrid heading run')
    expect(visible).toContain('Recall@5: 0.7407')
    expect(visible).toContain('Running memory experiment')
    expect(visible).toContain('Cancel')
    expect(visible).toContain('Failing embedding run')

    expect(visible).toContain('Performance by lab')
    expect(visible).toContain('Recall@5: 0.7407')
    expect(visible).toContain('Δ +0.2407')
    expect(visible).toContain('Previous: 0.5')

    expect(visible).toContain('Recent failures and cancellations')
    expect(visible).toContain('Provider timeout')
    expect(visible).not.toContain('sanitized error text')

    expect(visible).toContain('Learning progress')
    expect(visible).toContain('3/16 steps')
    expect(visible).toContain('18.8% complete')
    expect(visible).toContain('2/8 · 25%')
    expect(html).toContain('pg-mini-chip--done')

    expect(visible).toContain('Benchmark reports')
    expect(visible).toContain('RAG Performance Benchmark')
    expect(visible).toContain('RAG Optimization — After')
    expect(visible).toContain('RAG Optimization — Baseline')
    expect(visible).toContain('reports/rag/rag_performance_benchmark.json')
    expect(visible).toContain('Existing offline deterministic report artifact')
    expect(visible).toContain('Offline deterministic · not live evidence')
    expect(visible).toContain('Not model quality evidence')
    expect(visible).toContain('rag-gold-v1 · provisional · provisional labels')
    expect(visible).toContain('0.7407')
    expect(visible).toContain('0.6072')
    expect(visible).toContain('Timings are measured local execution')
    expect(visible).toContain('Report artifact is missing from the deployment.')

    expect(visible).toContain('AI Engineering Playground Local Baseline')
    expect(visible).toContain(
      'reports/playground/playground_local_baseline.json',
    )
    expect(visible).toContain('Committed local Playground baseline (offline)')
    expect(visible).toContain('offline-local-cpu')
    expect(visible).toContain(
      'Darwin-arm64 · Python 3.12.15 · 10 CPU cores · tiktoken:cl100k_base · no live provider calls',
    )
    expect(visible).toContain('Prompt tokens: 17 tokens')
    expect(visible).toContain('Recall@5 (offline gold set): 0.7407')
    expect(visible).toContain('Passed · score 1')
    expect(visible).toContain('56 ms')
    expect(visible).toContain('181 ms')
    expect(visible).not.toContain('undefined')
  })
})
