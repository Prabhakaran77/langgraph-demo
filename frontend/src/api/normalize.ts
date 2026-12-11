import type {
  Assistant,
  Citation,
  Correction,
  Evaluation,
  Plan,
  RetrievalMetadata,
  TimelineEntry,
  ToolCall,
} from './types'

function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object'
    ? (value as Record<string, unknown>)
    : {}
}

function text(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback
}

function number(value: unknown, fallback = 0): number {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string') {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return fallback
}

function strings(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : []
}

function boolean(value: unknown, fallback = false): boolean {
  return typeof value === 'boolean' ? value : fallback
}

export function verificationLabel(verification: string): string {
  switch (verification) {
    case 'verified':
      return 'Verified'
    case 'unverified':
      return 'Unverified'
    case 'failed':
      return 'Failed'
    default:
      return 'In progress'
  }
}

export function normalizeTimeline(value: unknown): TimelineEntry[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item, index) => {
    const entry = record(item)
    if (!entry.label && !entry.phase) return []
    return [
      {
        ...entry,
        id: text(entry.id, `timeline-${index}`),
        phase: text(entry.phase, 'status'),
        label: text(entry.label, 'Working'),
        detail: text(entry.detail),
        status: text(entry.status, 'running'),
        kind: text(entry.kind, 'status'),
      },
    ]
  })
}

export function normalizeTool(value: unknown): ToolCall | null {
  const tool = record(value)
  const name = text(tool.tool)
  if (!name) return null
  const args = record(tool.args)
  const citations = Array.isArray(tool.citations)
    ? tool.citations
        .map((citation) => normalizeCitation(citation))
        .filter((citation): citation is Citation => citation !== null)
    : []
  const rawRetrieval = record(tool.retrieval)
  const retrieval: RetrievalMetadata | undefined = Object.keys(rawRetrieval).length
    ? {
        backend: text(rawRetrieval.backend) || undefined,
        k: number(rawRetrieval.k) || undefined,
        latency_ms:
          typeof rawRetrieval.latency_ms === 'number'
            ? rawRetrieval.latency_ms
            : undefined,
        hit_count:
          typeof rawRetrieval.hit_count === 'number'
            ? rawRetrieval.hit_count
            : undefined,
        zero_hit:
          typeof rawRetrieval.zero_hit === 'boolean'
            ? rawRetrieval.zero_hit
            : undefined,
        top_score:
          typeof rawRetrieval.top_score === 'number'
            ? rawRetrieval.top_score
            : null,
      }
    : undefined
  return {
    id: text(tool.id, `tool-${name}`),
    tool: name,
    label: text(tool.label, name),
    args: Object.keys(args).length ? args : undefined,
    result: text(tool.result),
    success: typeof tool.success === 'boolean' ? tool.success : undefined,
    blocked: typeof tool.blocked === 'boolean' ? tool.blocked : undefined,
    duplicate:
      typeof tool.duplicate === 'boolean' ? tool.duplicate : undefined,
    timestamp: text(tool.timestamp) || undefined,
    citations: citations.length ? citations : undefined,
    retrieval,
  }
}

function normalizeEvaluation(value: unknown): Evaluation {
  const evaluation = record(value)
  return {
    score: number(evaluation.score),
    passed: boolean(evaluation.passed),
    verification_status: text(evaluation.verification_status, 'unavailable'),
    threshold: number(evaluation.threshold, 80),
    issues: strings(evaluation.issues),
    feedback: text(evaluation.feedback),
    evaluation_reason: text(evaluation.evaluation_reason),
    judge_fallback: boolean(evaluation.judge_fallback),
    needs_replan: boolean(evaluation.needs_replan),
    failed_criteria: strings(evaluation.failed_criteria),
    suggested_correction: text(evaluation.suggested_correction),
    dimensions: Object.fromEntries(
      Object.entries(record(evaluation.dimensions)).filter(
        (entry): entry is [string, number] => typeof entry[1] === 'number',
      ),
    ),
    attempt: number(evaluation.attempt),
  }
}

function normalizeCorrection(value: unknown): Correction {
  const correction = record(value)
  return {
    attempt: number(correction.attempt),
    max_attempts: number(correction.max_attempts, 2),
    target: text(correction.target),
    issues: strings(correction.issues),
    reason: text(correction.reason),
  }
}

function normalizePlan(value: unknown): Plan {
  const plan = record(value)
  return {
    goal: text(plan.goal) || undefined,
    tasks: Array.isArray(plan.tasks)
      ? plan.tasks.map((task) => {
          const item = record(task)
          return {
            ...item,
            step: number(item.step),
            description: text(item.description),
            tool_hint:
              typeof item.tool_hint === 'string' ? item.tool_hint : null,
          }
        })
      : [],
    summary: text(plan.summary) || undefined,
    requires_tools:
      typeof plan.requires_tools === 'boolean'
        ? plan.requires_tools
        : undefined,
    status: text(plan.status) || undefined,
  }
}

function normalizeCitation(value: unknown): Citation | null {
  const citation = record(value)
  const documentId = text(citation.document_id)
  const title = text(citation.title)
  if (!documentId || !title) return null
  return {
    document_id: documentId,
    title,
    version: text(citation.version) || undefined,
    page: number(citation.page) || undefined,
    section: text(citation.section) || undefined,
    chunk_id: text(citation.chunk_id) || undefined,
    snippet: text(citation.snippet) || undefined,
    score:
      typeof citation.score === 'number' ? citation.score : undefined,
  }
}

export function mergeCitations(
  existing: Citation[] | undefined,
  incoming: Citation[] | undefined,
): Citation[] | undefined {
  if (!incoming?.length) return existing
  const byKey = new Map<string, Citation>()
  for (const citation of [...(existing ?? []), ...incoming]) {
    const key =
      citation.chunk_id ||
      `${citation.document_id}|${citation.page ?? ''}|${citation.section ?? ''}`
    if (!byKey.has(key)) byKey.set(key, citation)
  }
  return [...byKey.values()]
}

export function normalizeAssistant(raw: unknown): Assistant {
  const assistant = record(raw)
  const verification = text(assistant.verification, 'pending')
  const score = number(assistant.score)
  const bestScore = number(assistant.best_score, score)
  const citations = Array.isArray(assistant.citations)
    ? assistant.citations
        .map((citation) => normalizeCitation(citation))
        .filter((citation): citation is Citation => citation !== null)
    : []
  const currentStatus = text(assistant.current_status)

  return {
    id: text(assistant.id),
    role: text(assistant.role, 'assistant'),
    request_id: text(assistant.request_id) || undefined,
    turn_id: text(assistant.turn_id) || undefined,
    content: text(assistant.content),
    pending: boolean(assistant.pending),
    verification,
    verification_label: text(
      assistant.verification_label,
      verificationLabel(verification),
    ),
    score,
    best_score: bestScore,
    threshold: number(assistant.threshold, 80),
    execution_status: text(assistant.execution_status),
    issues: strings(assistant.issues),
    feedback: text(assistant.feedback),
    timeline: normalizeTimeline(assistant.timeline),
    tools: Array.isArray(assistant.tools)
      ? assistant.tools
          .map((tool) => normalizeTool(tool))
          .filter((tool): tool is ToolCall => tool !== null)
      : [],
    plan: normalizePlan(assistant.plan),
    evaluations: Array.isArray(assistant.evaluations)
      ? assistant.evaluations.map((item) => normalizeEvaluation(item))
      : [],
    corrections: Array.isArray(assistant.corrections)
      ? assistant.corrections.map((item) => normalizeCorrection(item))
      : [],
    correction_attempts: number(assistant.correction_attempts),
    demo_mode: boolean(assistant.demo_mode),
    created_at: text(assistant.created_at),
    completed_at: text(assistant.completed_at) || null,
    current_status: currentStatus || undefined,
    citations: citations.length ? citations : undefined,
  }
}

export function emptyAssistant(options?: {
  demoMode?: boolean
  pending?: boolean
}): Assistant {
  const now = new Date().toISOString()
  return {
    id: '',
    role: 'assistant',
    content: '',
    pending: options?.pending ?? true,
    verification: 'pending',
    verification_label: 'In progress',
    score: 0,
    best_score: 0,
    threshold: 80,
    execution_status: '',
    issues: [],
    feedback: '',
    timeline: [],
    tools: [],
    plan: {},
    evaluations: [],
    corrections: [],
    correction_attempts: 0,
    demo_mode: options?.demoMode ?? false,
    created_at: now,
    completed_at: null,
    citations: undefined,
  }
}
