import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { StudioTraceDebug } from '../api/studio'
import ExecutionStages from './ExecutionStages'

const DEBUG: StudioTraceDebug = {
  query: {
    original: 'How do I reset my VPN profile?',
    retrieval_queries: ['reset VPN profile policy'],
    transformations: [
      {
        stage: 'retrieval',
        run_id: 'ret-1',
        query: 'reset VPN profile policy',
        backend: 'faiss',
        rewritten_query: null,
        subqueries: null,
      },
    ],
    plan: {
      goal: 'Reset the VPN profile',
      summary: 'Search the knowledge base',
      tasks: [{ step: 1, description: 'Search the VPN knowledge base' }],
    },
    not_captured: ['Internal query rewriting not returned by this retriever.'],
  },
  retrieval: {
    runs: [
      {
        id: 'ret-1',
        attempt: 0,
        query: 'reset VPN profile policy',
        backend: 'faiss',
        latency_ms: 733.7,
        hit_count: 2,
        candidate_count: 5,
        denied_count: 1,
        top_score: 0.7305,
        policy_version: 'rag-policy-v7',
        fallback_used: false,
        chunks_truncated: false,
        chunks: [
          {
            marker: 'S1',
            rank: 1,
            document_id: 'doc-vpn-access-policy',
            title: 'VPN Access and Retention Policy',
            version: '1.0',
            page: 2,
            section: 'Access lifecycle',
            chunk_id: 'chk_abc123',
            score: 0.7305,
            backend: 'faiss',
            rerank_score: null,
            rank_before: null,
            rank_after: 1,
            content:
              'VPN access is reviewed every 90 days. Inactive access is disabled after 30 days.',
            content_truncated: false,
            selection: 'Authorized hit #1 returned by faiss with score 0.7305',
          },
        ],
        citations: [
          {
            document_id: 'doc-vpn-access-policy',
            title: 'VPN Access and Retention Policy',
            chunk_id: 'chk_abc123',
            snippet: 'VPN access is reviewed every 90 days.',
          },
        ],
        filtered: {
          candidate_count: 5,
          denied_count: 1,
          note: 'Per-chunk filtering identities and reasons are not exposed.',
        },
      },
    ],
    not_captured: ['Per-chunk filtering identities and reasons.'],
  },
  reranking: {
    records: [],
    not_captured: ['Before/after rerank scores.'],
  },
  context: {
    runs: [
      {
        id: 'ctx-1',
        attempt: 0,
        retrieval_run_ids: ['ret-1'],
        combined:
          '[S1] VPN Access and Retention Policy\nVPN access is reviewed every 90 days.',
        chars: 82,
        input_tokens: 1450,
        llm_call_id: 'llm_1',
        context_window: 'Not captured',
        truncation: 'Not captured',
        deduplication: 'Not captured',
      },
    ],
  },
  llm: {
    calls: [
      {
        id: 'llm_1',
        node: 'executor',
        attempt: 0,
        model: 'gemini-3.1-flash-lite',
        provider: 'google_genai',
        messages: [
          {
            role: 'system',
            content: 'You are the VPN support executor.',
          },
          {
            role: 'human',
            content: 'How do I reset my VPN profile?',
          },
        ],
        parameters: { temperature: 0.2 },
        response: 'Open Settings and choose Reset VPN.',
        tool_calls: [],
        generation_count: 1,
        usage: { input_tokens: 1450, output_tokens: 18, total_tokens: 1468 },
        latency_ms: 640.2,
        status: 'success',
        error_type: null,
      },
    ],
  },
  attempts: [
    {
      index: 0,
      label: 'Attempt 1',
      status: 'rejected',
      response_evaluated: 'The VPN account is active.',
      model: 'gemini-3.1-flash-lite',
      model_id: 'gemini:gemini-3.1-flash-lite',
      dimensions: 3072,
      executor_error: '',
      evaluation: {
        score: 40,
        passed: false,
        threshold: 80,
        verification_status: 'verified',
        judge_passed: false,
        judge_fallback: false,
        needs_replan: false,
        issues: ['The claim is not supported by tool results.'],
        feedback: 'Add supporting evidence.',
        evaluation_reason: 'Unsupported account claim.',
        suggested_correction: 'Check the account or remove the claim.',
        dimensions: { 'Factual correctness': 40, 'RAG grounding': 20 },
        failed_criteria: [
          {
            criterion: 'RAG grounding',
            reason: 'No retrieved chunk supports the claim.',
          },
        ],
        strengths: [],
        scoring_uncertainty: '',
      },
      best_response: 'The VPN account is active.',
      best_score: 40,
      retrieval_run_ids: ['ret-1'],
      new_chunk_ids: [],
      retrieval_repeated: false,
      retry_triggered: true,
      correction_summary: { attempt: 1, target: 'executor' },
      next_response: 'The VPN account status could not be confirmed.',
    },
    {
      index: 1,
      label: 'Attempt 2',
      status: 'accepted',
      response_evaluated: 'Reset the VPN profile from Settings.',
      model: 'gemini-3.1-flash-lite',
      model_id: 'gemini:gemini-3.1-flash-lite',
      dimensions: 3072,
      executor_error: '',
      evaluation: {
        score: 95,
        passed: true,
        threshold: 80,
        verification_status: 'verified',
        judge_passed: true,
        judge_fallback: false,
        needs_replan: false,
        issues: [],
        feedback: 'Grounded and relevant.',
        evaluation_reason: 'Supported by the retrieved policy.',
        suggested_correction: '',
        dimensions: { 'Factual correctness': 95, 'RAG grounding': 95 },
        failed_criteria: [],
        strengths: ['Grounded'],
        scoring_uncertainty: '',
      },
      best_response: 'Reset the VPN profile from Settings.',
      best_score: 95,
      retrieval_run_ids: [],
      new_chunk_ids: ['chk_abc123'],
      retrieval_repeated: true,
      retry_triggered: false,
      correction_summary: null,
      next_response: '',
    },
  ],
  corrections: [
    {
      attempt: 1,
      after_attempt_index: 0,
      target: 'executor',
      feedback: 'Add supporting evidence.',
      instructions: 'Use the retrieved policy or remove the claim.',
      previous_response: 'The VPN account is active.',
      previous_score: 40,
      previous_issues: ['The claim is not supported by tool results.'],
      next_response: 'The VPN account status could not be confirmed.',
      retrieval_repeated: true,
      new_chunk_ids: ['chk_abc123'],
      execution_status: 'correcting',
      next_evaluation_index: 1,
    },
  ],
  final: {
    response: 'Reset the VPN profile from Settings [S1].',
    citations: [
      {
        document_id: 'doc-vpn-access-policy',
        title: 'VPN Access and Retention Policy',
        version: '1.0',
        page: 2,
        section: 'Access lifecycle',
        chunk_id: 'chk_abc123',
        score: 0.7305,
        snippet: 'VPN access is reviewed every 90 days.',
      },
    ],
    claim_map: [
      {
        marker: 'S1',
        citation_index: 1,
        occurrences: 1,
        resolved: true,
        document_id: 'doc-vpn-access-policy',
        title: 'VPN Access and Retention Policy',
        chunk_id: 'chk_abc123',
      },
    ],
    score: 95,
    best_score: 95,
    threshold: 80,
    verification: 'verified',
    execution_status: 'completed',
    duration_ms: 12345.6,
  },
  not_captured: ['Hidden chain-of-thought (never captured by design).'],
}

describe('ExecutionStages', () => {
  it('renders every expandable stage with the captured end-to-end data', () => {
    const html = renderToStaticMarkup(createElement(ExecutionStages, { debug: DEBUG }))

    for (const title of [
      'Query',
      'Retrieval &amp; chunk matching',
      'Reranking',
      'Context assembly',
      'LLM generation',
      'Evaluation &amp; rejection',
      'Self-correction / retry',
      'Final response',
    ]) {
      expect(html).toContain(title)
    }

    // Query and retrieval details, including full chunk content.
    expect(html).toContain('How do I reset my VPN profile?')
    expect(html).toContain('reset VPN profile policy')
    expect(html).toContain('VPN Access and Retention Policy')
    expect(html).toContain('doc-vpn-access-policy')
    expect(html).toContain('chk_abc123')
    expect(html).toContain('0.7305')
    expect(html).toContain('faiss')
    expect(html).toContain('VPN access is reviewed every 90 days.')

    // Honest gaps instead of fabricated rerank scores.
    expect(html).toContain('Not captured')
    expect(html).toContain('Before/after rerank scores.')

    // Context and LLM details.
    expect(html).toContain('1,450')
    expect(html).toContain('You are the VPN support executor.')
    expect(html).toContain('Open Settings and choose Reset VPN.')
    expect(html).toContain('google_genai')

    // Rejected and accepted attempts, with failed checks highlighted.
    expect(html).toContain('Response A')
    expect(html).toContain('Response B')
    expect(html).toContain('execution-attempt--rejected')
    expect(html).toContain('execution-attempt--accepted')
    expect(html).toContain('RAG grounding')
    expect(html).toContain('No retrieved chunk supports the claim.')
    expect(html).toContain('The claim is not supported by tool results.')

    // Self-correction and final answer mapping.
    expect(html).toContain('Rejected response')
    expect(html).toContain('Next response')
    expect(html).toContain('Use the retrieved policy or remove the claim.')
    expect(html).toContain('Reset the VPN profile from Settings [S1].')
    expect(html).toContain('Citation markers in the answer')
    expect(html).toContain('12.35 s')
  })

  it('reports missing debug data honestly', () => {
    const html = renderToStaticMarkup(createElement(ExecutionStages, {}))
    expect(html).toContain('No structured debug data is available')
  })
})
