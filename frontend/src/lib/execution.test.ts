import { describe, expect, it } from 'vitest'

import type { ChatEvent } from '../api/types'
import {
  executionEventFromChatEvent,
  executionStatusForEvent,
  executionStatusLabel,
  executionTone,
  formatClock,
} from './execution'

const AT = '2026-12-18T10:30:00.000Z'

function chatEvent(name: ChatEvent['event'], data: unknown): ChatEvent {
  return { event: name, data } as ChatEvent
}

describe('executionEventFromChatEvent', () => {
  it('normalizes the turn start with request and turn ids', () => {
    const event = executionEventFromChatEvent(
      chatEvent('assistant_start', {
        assistant: {
          id: 'assistant-1',
          demo_mode: false,
          content: '',
          pending: true,
        },
        request_id: 'req-1',
        turn_id: 'turn-1',
      }),
      1,
      AT,
    )

    expect(event.id).toBe('evt-1')
    expect(event.sequence).toBe(1)
    expect(event.event).toBe('assistant_start')
    expect(event.label).toBe('Turn started')
    expect(event.status).toBe('running')
    expect(event.requestId).toBe('req-1')
    expect(event.turnId).toBe('turn-1')
    expect(event.at).toBe(AT)
  })

  it('falls back to the supplied ids when an event omits them', () => {
    const event = executionEventFromChatEvent(
      chatEvent('status', {
        current_status: 'Planning',
        timeline: [
          { id: 'tl-1', phase: 'planning', label: 'Planning', status: 'running' },
        ],
      }),
      2,
      AT,
      { requestId: 'req-9', turnId: 'turn-9' },
    )

    expect(event.requestId).toBe('req-9')
    expect(event.turnId).toBe('turn-9')
    expect(event.payload.current_status).toBe('Planning')
    expect(event.payload.timeline_entries).toBe(1)
    expect(event.payload.active).toEqual(['Planning'])
  })

  it('summarizes a plan without exposing internal fields', () => {
    const event = executionEventFromChatEvent(
      chatEvent('plan', {
        plan: {
          goal: 'Fix VPN',
          requires_tools: true,
          tasks: [
            { step: 1, description: 'Search the guide', tool_hint: 'search' },
          ],
        },
      }),
      3,
      AT,
    )

    expect(event.label).toBe('Plan created')
    expect(event.summary).toContain('Fix VPN')
    expect(event.summary).toContain('1 task')
    expect(event.payload.tasks).toEqual([
      { step: 1, description: 'Search the guide', tool_hint: 'search' },
    ])
  })

  it('keeps tool retrieval metadata and citation provenance but not full text', () => {
    const event = executionEventFromChatEvent(
      chatEvent('tool', {
        tool: {
          id: 'tool-1',
          tool: 'search_vpn_knowledge_base',
          label: 'Searching Knowledge Base',
          summary: 'Searched the knowledge base; 1 authorized source.',
          result: 'FULL TOOL OUTPUT SENTINEL',
          result_kind: 'summary',
          success: true,
          args: { query: 'install vpn' },
          retrieval: {
            backend: 'faiss',
            k: 4,
            hit_count: 1,
            top_score: 0.9,
          },
          citations: [
            {
              document_id: 'doc-1',
              title: 'VPN guide',
              page: 3,
              section: 'Install',
              chunk_id: 'chk-1',
              score: 0.9,
              snippet: 'SNIPPET SENTINEL text',
            },
          ],
        },
      }),
      4,
      AT,
    )

    expect(event.label).toBe('Tool · Searching Knowledge Base')
    expect(event.payload.retrieval).toEqual({
      backend: 'faiss',
      k: 4,
      hit_count: 1,
      top_score: 0.9,
    })
    expect(event.payload.result_chars).toBe('FULL TOOL OUTPUT SENTINEL'.length)
    expect(event.payload.args).toEqual({ query: 'install vpn' })
    const citations = event.payload.citations as Array<Record<string, unknown>>
    expect(citations[0]).toMatchObject({
      document_id: 'doc-1',
      page: 3,
      chunk_id: 'chk-1',
      snippet_chars: 'SNIPPET SENTINEL text'.length,
    })
    const serialized = JSON.stringify(event)
    expect(serialized).not.toContain('FULL TOOL OUTPUT SENTINEL')
    expect(serialized).not.toContain('SNIPPET SENTINEL')
  })

  it('records evaluation and correction decisions', () => {
    const evaluation = executionEventFromChatEvent(
      chatEvent('evaluation', {
        evaluation: {
          score: 82,
          passed: true,
          verification_status: 'verified',
          threshold: 80,
          issues: [],
          dimensions: { 'RAG grounding': 82 },
          attempt: 0,
        },
      }),
      5,
      AT,
    )
    expect(evaluation.summary).toBe('Score 82 · passed · verified')
    expect(evaluation.payload.dimensions).toEqual({ 'RAG grounding': 82 })

    const correction = executionEventFromChatEvent(
      chatEvent('correction', {
        correction: {
          attempt: 1,
          max_attempts: 2,
          target: 'executor',
          issues: ['Not grounded'],
          reason: 'Retry with evidence',
        },
      }),
      6,
      AT,
    )
    expect(correction.label).toBe('Correction')
    expect(correction.summary).toBe('Attempt 1/2 · executor')
    expect(correction.payload.issues).toEqual(['Not grounded'])
  })

  it('marks an approval request as waiting with its tools', () => {
    const event = executionEventFromChatEvent(
      chatEvent('approval_required', {
        session_id: 's-1',
        request_id: 'req-1',
        turn_id: 'turn-1',
        current_status: 'Approval required',
        approval: {
          type: 'approval_required',
          approvals: [
            { tool: 'provision_vpn_user' },
            { tool: 'create_support_ticket' },
          ],
        },
      }),
      7,
      AT,
    )

    expect(event.status).toBe('waiting')
    expect(event.label).toBe('Approval required')
    expect(event.summary).toContain('provision_vpn_user')
    expect(event.summary).toContain('create_support_ticket')
  })

  it('terminates with completed or failed statuses', () => {
    const final = executionEventFromChatEvent(
      chatEvent('final', {
        assistant: {
          verification: 'verified',
          verification_label: 'Verified',
          score: 95,
          best_score: 95,
          threshold: 80,
          execution_status: 'completed',
          correction_attempts: 0,
          citations: [{ document_id: 'doc-1', title: 'VPN', page: 2 }],
        },
        session_id: 's-1',
        request_id: 'req-1',
        turn_id: 'turn-1',
      }),
      8,
      AT,
    )
    expect(final.status).toBe('completed')
    expect(final.label).toBe('Final answer')
    expect(final.payload.citations).toEqual([
      {
        document_id: 'doc-1',
        title: 'VPN',
        version: '',
        page: 2,
        section: '',
        chunk_id: '',
        score: null,
        snippet_chars: 0,
      },
    ])

    const error = executionEventFromChatEvent(
      chatEvent('error', { message: 'The agent hit an internal error.' }),
      9,
      AT,
    )
    expect(error.status).toBe('failed')
    expect(error.summary).toBe('The agent hit an internal error.')
  })
})

describe('execution status helpers', () => {
  it('maps events to statuses', () => {
    expect(
      executionStatusForEvent(chatEvent('assistant_start', {})),
    ).toBe('running')
    expect(
      executionStatusForEvent(
        chatEvent('approval_required', { session_id: 's' }),
      ),
    ).toBe('waiting')
    expect(executionStatusForEvent(chatEvent('final', {}))).toBe('completed')
    expect(executionStatusForEvent(chatEvent('error', {}))).toBe('failed')
  })

  it('has a label and tone for every status', () => {
    const statuses = [
      'idle',
      'running',
      'waiting',
      'completed',
      'failed',
      'cancelled',
    ] as const
    for (const status of statuses) {
      expect(executionStatusLabel(status)).not.toBe('')
      expect(executionTone(status)).not.toBe('')
    }
    expect(executionStatusLabel('waiting')).toBe('Waiting for approval')
    expect(executionTone('failed')).toBe('danger')
    expect(executionTone('completed')).toBe('ok')
  })

  it('formats clocks and rejects invalid timestamps', () => {
    expect(formatClock('not-a-date')).toBe('—')
    expect(formatClock(AT)).not.toBe('—')
  })
})
