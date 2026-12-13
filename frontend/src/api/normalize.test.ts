import { describe, expect, it } from 'vitest'

import {
  emptyAssistant,
  mergeCitations,
  normalizeAssistant,
  normalizeTimeline,
  normalizeTool,
  verificationLabel,
} from './normalize'

describe('normalizeTool', () => {
  it('keeps the public projection fields for a knowledge-base result', () => {
    const tool = normalizeTool({
      id: 'tool-0',
      tool: 'search_vpn_knowledge_base',
      label: 'Searching Knowledge Base',
      summary: 'Searched the knowledge base; 1 authorized source.',
      result: 'Searched the knowledge base; 1 authorized source.',
      result_kind: 'summary',
      args: { query: 'install VPN' },
      success: true,
      blocked: false,
      citations: [
        {
          document_id: 'doc-1',
          title: 'VPN Guide',
          chunk_id: 'chk-1',
          snippet: 'Open the Company Portal.',
        },
      ],
      evidence: [
        {
          document_id: 'doc-1',
          chunk_id: 'chk-1',
          snippet: 'Open the Company Portal.',
          truncated: false,
        },
      ],
      retrieval: {
        backend: 'faiss',
        k: 4,
        hit_count: 1,
        zero_hit: false,
      },
      // Simulated internal leakage that the normalizer must not copy.
      authorization: { access_fingerprint: 'secret' },
      content: 'full internal chunk',
    })

    expect(tool).not.toBeNull()
    expect(tool?.result_kind).toBe('summary')
    expect(tool?.summary).toBe(
      'Searched the knowledge base; 1 authorized source.',
    )
    expect(tool?.evidence?.[0].snippet).toBe('Open the Company Portal.')
    expect(tool?.citations?.[0].chunk_id).toBe('chk-1')
    expect(tool?.retrieval?.backend).toBe('faiss')
    expect(tool).not.toHaveProperty('authorization')
    expect(tool).not.toHaveProperty('content')
  })

  it('keeps denied unknown-tool payloads safe and label-only', () => {
    const tool = normalizeTool({
      id: 'tool-1',
      tool: 'unsupported',
      label: 'Unsupported action',
      summary: 'This action is not available.',
      result: 'This action was not executed.',
      result_kind: 'denied',
      args: {},
      success: false,
      blocked: true,
    })

    expect(tool?.result_kind).toBe('denied')
    expect(tool?.args).toBeUndefined()
    expect(tool?.blocked).toBe(true)
  })

  it('denies an unknown tool name even if the backend regresses', () => {
    const tool = normalizeTool({
      id: 'tool-2',
      tool: 'mystery_tool',
      label: 'Mystery',
      args: { secret: 'ARG-SENTINEL', query: 'leak' },
      result: 'TOOL-OUTPUT-SENTINEL',
      result_kind: 'summary',
      success: true,
      citations: [{ document_id: 'doc', title: 'Leak' }],
    })

    expect(tool?.tool).toBe('unsupported')
    expect(tool?.result_kind).toBe('denied')
    expect(tool?.args).toBeUndefined()
    expect(tool?.result).toBe('This action was not executed.')
    expect(tool?.citations).toBeUndefined()
    expect(tool?.blocked).toBe(true)
  })

  it('rejects records without a tool name', () => {
    expect(normalizeTool({ label: 'No name' })).toBeNull()
  })
})

describe('normalizeTimeline', () => {
  it('drops unknown fields and maps unknown tool names to unsupported', () => {
    const timeline = normalizeTimeline([
      {
        id: 'tl-1',
        phase: 'tool',
        label: 'Mystery',
        status: 'success',
        kind: 'tool',
        tool: 'mystery_tool',
        attempt: 2,
        internal_debug: 'TIMELINE-SENTINEL',
      },
    ])

    expect(timeline[0].tool).toBe('unsupported')
    expect(timeline[0].attempt).toBe(2)
    expect(timeline[0]).not.toHaveProperty('internal_debug')
  })
})

describe('normalizeAssistant', () => {
  it('drops evaluator internals while keeping safe evaluation fields', () => {
    const assistant = normalizeAssistant({
      id: 'assistant-1',
      content: 'Restart the VPN client.',
      pending: false,
      verification: 'verified',
      score: 96,
      best_score: 96,
      threshold: 80,
      execution_status: 'completed',
      issues: ['The grounding check failed.'],
      feedback: 'Grounded in the source.',
      evaluations: [
        {
          score: 96,
          passed: true,
          verification_status: 'verified',
          threshold: 80,
          issues: [],
          feedback: 'Grounded in the source.',
          dimensions: { 'RAG grounding': 96 },
          attempt: 0,
          evaluation_reason: 'internal evaluator reason',
          failed_criteria: [
            { criterion: 'grounding', reason: 'internal failure detail' },
          ],
          suggested_correction: 'internal suggestion',
        },
      ],
      timeline: [
        { id: 'tl-1', phase: 'planning', label: 'Planning', status: 'success' },
      ],
      tools: [
        {
          id: 'tool-0',
          tool: 'unsupported',
          label: 'Unsupported action',
          result_kind: 'denied',
          result: 'This action was not executed.',
        },
      ],
    })

    expect(assistant.verification_label).toBe('Verified')
    expect(assistant.evaluations[0].dimensions?.['RAG grounding']).toBe(96)
    expect(assistant.evaluations[0]).not.toHaveProperty('evaluation_reason')
    expect(assistant.evaluations[0]).not.toHaveProperty('failed_criteria')
    expect(assistant.evaluations[0]).not.toHaveProperty('suggested_correction')
    expect(assistant.tools[0].result_kind).toBe('denied')
    expect(assistant.timeline[0].label).toBe('Planning')
  })

  it('allowlists plan tasks and correction targets', () => {
    const assistant = normalizeAssistant({
      plan: {
        goal: 'Fix VPN',
        tasks: [
          {
            step: 1,
            description: 'Search the guide',
            tool_hint: 'search_vpn_knowledge_base',
            internal_note: 'PLAN-SENTINEL',
          },
          {
            step: 2,
            description: 'Use a secret tool',
            tool_hint: 'mystery_tool',
            internal_note: 'PLAN-SENTINEL',
          },
        ],
        summary: 'Two steps',
        internal_plan: 'PLAN-SENTINEL',
      },
      corrections: [
        {
          attempt: 1,
          max_attempts: 2,
          target: 'rogue_agent',
          issues: [],
          reason: 'Retry',
        },
      ],
    })

    expect(assistant.plan.tasks?.[0].tool_hint).toBe('search_vpn_knowledge_base')
    expect(assistant.plan.tasks?.[1].tool_hint).toBeNull()
    expect(assistant.plan.tasks?.[0]).not.toHaveProperty('internal_note')
    expect(assistant.plan).not.toHaveProperty('internal_plan')
    expect(assistant.corrections[0].target).toBe('executor')
  })

  it('produces a usable empty assistant baseline', () => {
    const assistant = emptyAssistant({ demoMode: true, pending: false })

    expect(assistant.pending).toBe(false)
    expect(assistant.demo_mode).toBe(true)
    expect(assistant.verification).toBe('pending')
    expect(assistant.tools).toEqual([])
    expect(assistant.evaluations).toEqual([])
    expect(assistant.citations).toBeUndefined()
  })
})

describe('citations', () => {
  it('deduplicates by chunk id and keeps the first occurrence', () => {
    const merged = mergeCitations(
      [
        {
          document_id: 'doc-1',
          title: 'VPN Guide',
          chunk_id: 'chk-1',
          snippet: 'first',
        },
      ],
      [
        {
          document_id: 'doc-1',
          title: 'VPN Guide',
          chunk_id: 'chk-1',
          snippet: 'second',
        },
        {
          document_id: 'doc-2',
          title: 'VPN FAQ',
          chunk_id: 'chk-2',
          snippet: 'third',
        },
      ],
    )

    expect(merged).toHaveLength(2)
    expect(merged?.[0].snippet).toBe('first')
    expect(merged?.[1].chunk_id).toBe('chk-2')
  })

  it('maps verification values to stable labels', () => {
    expect(verificationLabel('verified')).toBe('Verified')
    expect(verificationLabel('unverified')).toBe('Unverified')
    expect(verificationLabel('failed')).toBe('Failed')
    expect(verificationLabel('pending')).toBe('In progress')
  })
})
