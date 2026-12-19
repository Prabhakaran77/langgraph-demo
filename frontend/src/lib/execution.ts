import type { ChatEvent, Citation, ToolCall } from '../api/types'

export type ExecutionStatus =
  | 'idle'
  | 'running'
  | 'waiting'
  | 'completed'
  | 'failed'
  | 'cancelled'

export type ExecutionTone = 'ok' | 'warn' | 'danger' | 'info' | 'muted'

export interface ExecutionEvent {
  id: string
  sequence: number
  event: string
  label: string
  summary: string
  status: ExecutionStatus
  at: string
  requestId: string
  turnId: string
  payload: Record<string, unknown>
}

export interface ExecutionIds {
  requestId?: string
  turnId?: string
}

function clip(text: unknown, limit = 220): string {
  const value = String(text ?? '')
    .replace(/\s+/g, ' ')
    .trim()
  return value.length > limit ? `${value.slice(0, limit - 1)}…` : value
}

function citationMeta(citations?: Citation[]): Array<Record<string, unknown>> {
  return (citations ?? []).slice(0, 12).map((citation) => ({
    document_id: citation.document_id,
    title: citation.title,
    version: citation.version ?? '',
    page: citation.page ?? null,
    section: citation.section ?? '',
    chunk_id: citation.chunk_id ?? '',
    score: citation.score ?? null,
    snippet_chars:
      typeof citation.snippet === 'string' ? citation.snippet.length : 0,
  }))
}

function toolPayload(tool: ToolCall): Record<string, unknown> {
  return {
    id: tool.id,
    tool: tool.tool,
    label: tool.label,
    summary: tool.summary ?? '',
    result_kind: tool.result_kind ?? '',
    success: tool.success ?? null,
    blocked: tool.blocked ?? null,
    duplicate: tool.duplicate ?? null,
    args: tool.args ?? null,
    result_chars: typeof tool.result === 'string' ? tool.result.length : 0,
    retrieval: tool.retrieval ?? null,
    citations: citationMeta(tool.citations),
    evidence_count: tool.evidence?.length ?? 0,
  }
}

function approvalTools(approval: Record<string, unknown> | undefined): string[] {
  const items = approval?.approvals
  if (!Array.isArray(items)) return []
  return items.flatMap((item) => {
    if (!item || typeof item !== 'object') return []
    const tool = (item as { tool?: unknown }).tool
    return typeof tool === 'string' && tool.trim() ? [tool.trim()] : []
  })
}

export function executionStatusForEvent(event: ChatEvent): ExecutionStatus {
  switch (event.event) {
    case 'final':
      return 'completed'
    case 'error':
      return 'failed'
    case 'approval_required':
      return 'waiting'
    default:
      return 'running'
  }
}

export function executionEventFromChatEvent(
  event: ChatEvent,
  sequence: number,
  at: string,
  ids: ExecutionIds = {},
): ExecutionEvent {
  const base = {
    id: `evt-${sequence}`,
    sequence,
    event: event.event,
    status: executionStatusForEvent(event),
    at,
  }

  switch (event.event) {
    case 'assistant_start':
      return {
        ...base,
        label: 'Turn started',
        summary: `Assistant ${event.data.assistant?.id || 'pending'} accepted the request.`,
        requestId: event.data.request_id || ids.requestId || '',
        turnId: event.data.turn_id || ids.turnId || '',
        payload: {
          request_id: event.data.request_id ?? '',
          turn_id: event.data.turn_id ?? '',
          assistant_id: event.data.assistant?.id ?? '',
          demo_mode: event.data.assistant?.demo_mode ?? null,
        },
      }
    case 'status': {
      const timeline = Array.isArray(event.data.timeline)
        ? event.data.timeline
        : []
      return {
        ...base,
        label: 'Status update',
        summary: event.data.current_status || 'Progress update',
        requestId: event.data.request_id || ids.requestId || '',
        turnId: event.data.turn_id || ids.turnId || '',
        payload: {
          current_status: event.data.current_status ?? '',
          timeline_entries: timeline.length,
          active: timeline
            .filter((entry) => entry.status === 'running')
            .map((entry) => clip(entry.label, 80))
            .slice(0, 6),
        },
      }
    }
    case 'plan': {
      const plan = event.data.plan
      const tasks = Array.isArray(plan?.tasks) ? plan.tasks : []
      return {
        ...base,
        label: 'Plan created',
        summary: `${clip(plan?.goal || plan?.summary || 'Execution plan', 140)} · ${tasks.length} task(s)`,
        requestId: event.data.request_id || ids.requestId || '',
        turnId: event.data.turn_id || ids.turnId || '',
        payload: {
          goal: plan?.goal ?? '',
          summary: plan?.summary ?? '',
          requires_tools: plan?.requires_tools ?? null,
          status: plan?.status ?? '',
          tasks: tasks.slice(0, 12).map((task) => ({
            step: task.step ?? null,
            description: clip(task.description, 160),
            tool_hint: task.tool_hint ?? null,
          })),
        },
      }
    }
    case 'tool': {
      const tool = event.data.tool
      return {
        ...base,
        label: `Tool · ${tool?.label || tool?.tool || 'tool'}`,
        summary: clip(
          tool?.summary || tool?.result || tool?.label || 'Tool executed',
        ),
        requestId: event.data.request_id || ids.requestId || '',
        turnId: event.data.turn_id || ids.turnId || '',
        payload: tool ? toolPayload(tool) : {},
      }
    }
    case 'evaluation': {
      const evaluation = event.data.evaluation
      return {
        ...base,
        label: 'Evaluation',
        summary: evaluation
          ? `Score ${evaluation.score} · ${evaluation.passed ? 'passed' : 'failed'} · ${evaluation.verification_status}`
          : 'Evaluation update',
        requestId: event.data.request_id || ids.requestId || '',
        turnId: event.data.turn_id || ids.turnId || '',
        payload: evaluation
          ? {
              score: evaluation.score,
              passed: evaluation.passed,
              verification_status: evaluation.verification_status,
              threshold: evaluation.threshold,
              attempt: evaluation.attempt ?? null,
              judge_fallback: evaluation.judge_fallback ?? false,
              needs_replan: evaluation.needs_replan ?? false,
              issues: (evaluation.issues ?? []).slice(0, 8).map((issue) => clip(issue, 200)),
              dimensions: evaluation.dimensions ?? {},
            }
          : {},
      }
    }
    case 'correction': {
      const correction = event.data.correction
      return {
        ...base,
        label: 'Correction',
        summary: correction
          ? `Attempt ${correction.attempt}/${correction.max_attempts} · ${correction.target}`
          : 'Correction update',
        requestId: event.data.request_id || ids.requestId || '',
        turnId: event.data.turn_id || ids.turnId || '',
        payload: correction
          ? {
              attempt: correction.attempt,
              max_attempts: correction.max_attempts,
              target: correction.target,
              reason: clip(correction.reason, 200),
              issues: (correction.issues ?? []).slice(0, 8).map((issue) => clip(issue, 200)),
            }
          : {},
      }
    }
    case 'approval_required': {
      const data = event.data
      const tools = approvalTools(data.approval)
      return {
        ...base,
        label: 'Approval required',
        summary: tools.length
          ? `Waiting for a human decision on ${tools.join(', ')}.`
          : 'Waiting for a human decision.',
        requestId: data.request_id || ids.requestId || '',
        turnId: data.turn_id || ids.turnId || '',
        payload: {
          session_id: data.session_id,
          current_status: data.current_status ?? '',
          approval: data.approval ?? {},
          assistant_id: data.assistant?.id ?? '',
        },
      }
    }
    case 'final':
      return {
        ...base,
        label: 'Final answer',
        summary: `${event.data.assistant?.verification_label || event.data.assistant?.verification || 'Completed'} · score ${event.data.assistant?.score ?? '—'}`,
        requestId: event.data.request_id || ids.requestId || '',
        turnId: event.data.turn_id || ids.turnId || '',
        payload: {
          verification: event.data.assistant?.verification ?? '',
          verification_label: event.data.assistant?.verification_label ?? '',
          score: event.data.assistant?.score ?? null,
          best_score: event.data.assistant?.best_score ?? null,
          threshold: event.data.assistant?.threshold ?? null,
          execution_status: event.data.assistant?.execution_status ?? '',
          correction_attempts: event.data.assistant?.correction_attempts ?? 0,
          citations: citationMeta(event.data.assistant?.citations),
          request_id: event.data.request_id ?? '',
          turn_id: event.data.turn_id ?? '',
        },
      }
    case 'error':
      return {
        ...base,
        label: 'Error',
        summary: clip(event.data.message || 'The turn failed.'),
        requestId: event.data.request_id || ids.requestId || '',
        turnId: event.data.turn_id || ids.turnId || '',
        payload: {
          message: clip(event.data.message, 400),
          assistant_id: event.data.assistant?.id ?? '',
          verification: event.data.assistant?.verification ?? '',
          request_id: event.data.request_id ?? '',
          turn_id: event.data.turn_id ?? '',
        },
      }
  }
}

export function executionStatusLabel(status: ExecutionStatus): string {
  switch (status) {
    case 'idle':
      return 'Idle'
    case 'running':
      return 'Running'
    case 'waiting':
      return 'Waiting for approval'
    case 'completed':
      return 'Completed'
    case 'failed':
      return 'Failed'
    case 'cancelled':
      return 'Cancelled'
  }
}

export function executionTone(status: ExecutionStatus): ExecutionTone {
  switch (status) {
    case 'running':
      return 'info'
    case 'waiting':
      return 'warn'
    case 'completed':
      return 'ok'
    case 'failed':
      return 'danger'
    case 'cancelled':
    case 'idle':
      return 'muted'
  }
}

export function formatClock(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}
