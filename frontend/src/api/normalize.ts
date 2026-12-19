import type {
  Assistant,
  Citation,
  Correction,
  Evaluation,
  Plan,
  RetrievalMetadata,
  TimelineEntry,
  ToolCall,
  ToolEvidence,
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

const KNOWN_TOOLS = new Set([
  'search_vpn_knowledge_base',
  'check_vpn_user',
  'create_support_ticket',
  'update_ticket',
  'provision_vpn_user',
])

const TOOL_ARGS: Record<string, string[]> = {
  search_vpn_knowledge_base: ['query'],
  check_vpn_user: ['employee_name'],
  create_support_ticket: ['employee_name', 'issue_type'],
  update_ticket: ['ticket_id', 'status'],
  provision_vpn_user: ['employee_name'],
}

function publicToolName(value: unknown): string {
  const name = text(value)
  return KNOWN_TOOLS.has(name) ? name : 'unsupported'
}

function publicArgs(value: unknown, tool: string): Record<string, unknown> | undefined {
  const raw = record(value)
  const args: Record<string, unknown> = {}
  for (const key of TOOL_ARGS[tool] ?? []) {
    const item = raw[key]
    if (
      typeof item === 'string' ||
      typeof item === 'number' ||
      typeof item === 'boolean'
    ) {
      args[key] = item
    }
  }
  return Object.keys(args).length ? args : undefined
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
    const tool = text(entry.tool)
    const attempt = number(entry.attempt, -1)
    const projected: TimelineEntry = {
      id: text(entry.id, `timeline-${index}`),
      phase: text(entry.phase, 'status'),
      label: text(entry.label, 'Working'),
      detail: text(entry.detail),
      status: text(entry.status, 'running'),
      kind: text(entry.kind, 'status'),
    }
    if (tool) projected.tool = publicToolName(tool)
    if (attempt >= 0) projected.attempt = attempt
    return [projected]
  })
}

function normalizeEvidence(value: unknown): ToolEvidence[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    const evidence = record(item)
    const snippet = text(evidence.snippet)
    if (!snippet) return []
    return [
      {
        chunk_id: text(evidence.chunk_id) || undefined,
        document_id: text(evidence.document_id) || undefined,
        snippet,
        truncated:
          typeof evidence.truncated === 'boolean'
            ? evidence.truncated
            : undefined,
      },
    ]
  })
}

export function normalizeTool(value: unknown): ToolCall | null {
  const tool = record(value)
  if (!text(tool.tool)) return null
  const name = publicToolName(tool.tool)
  const denied = name === 'unsupported'
  const citations =
    !denied && Array.isArray(tool.citations)
      ? tool.citations
          .map((citation) => normalizeCitation(citation))
          .filter((citation): citation is Citation => citation !== null)
      : []
  const evidence = denied ? [] : normalizeEvidence(tool.evidence)
  const rawRetrieval = record(tool.retrieval)
  const retrieval: RetrievalMetadata | undefined =
    !denied && Object.keys(rawRetrieval).length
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
  const requestedKind = text(tool.result_kind)
  const resultKind = denied
    ? 'denied'
    : requestedKind === 'legacy'
      ? 'legacy'
      : 'summary'
  return {
    id: text(tool.id, `tool-${name}`),
    tool: name,
    label: denied ? 'Unsupported action' : text(tool.label, name),
    summary: denied
      ? 'This action is not available.'
      : text(tool.summary) || undefined,
    args: publicArgs(tool.args, name),
    result: denied
      ? 'This action was not executed.'
      : text(tool.result) || undefined,
    result_kind: resultKind,
    success: denied
      ? false
      : typeof tool.success === 'boolean'
        ? tool.success
        : undefined,
    blocked: denied
      ? true
      : typeof tool.blocked === 'boolean'
        ? tool.blocked
        : undefined,
    duplicate: denied
      ? false
      : typeof tool.duplicate === 'boolean'
        ? tool.duplicate
        : undefined,
    timestamp: text(tool.timestamp) || undefined,
    citations: citations.length ? citations : undefined,
    evidence: evidence.length ? evidence : undefined,
    retrieval,
  }
}

export function normalizeEvaluation(value: unknown): Evaluation {
  const evaluation = record(value)
  return {
    score: number(evaluation.score),
    passed: boolean(evaluation.passed),
    verification_status: text(evaluation.verification_status, 'unavailable'),
    threshold: number(evaluation.threshold, 80),
    issues: strings(evaluation.issues),
    feedback: text(evaluation.feedback),
    judge_fallback: boolean(evaluation.judge_fallback),
    needs_replan: boolean(evaluation.needs_replan),
    dimensions: Object.fromEntries(
      Object.entries(record(evaluation.dimensions)).filter(
        (entry): entry is [string, number] => typeof entry[1] === 'number',
      ),
    ),
    attempt: number(evaluation.attempt),
  }
}

export function normalizeCorrection(value: unknown): Correction {
  const correction = record(value)
  return {
    attempt: number(correction.attempt),
    max_attempts: number(correction.max_attempts, 2),
    target: correction.target === 'planner' ? 'planner' : 'executor',
    issues: strings(correction.issues),
    reason: text(correction.reason),
  }
}

export function normalizePlan(value: unknown): Plan {
  const plan = record(value)
  return {
    goal: text(plan.goal) || undefined,
    tasks: Array.isArray(plan.tasks)
      ? plan.tasks.map((task) => {
          const item = record(task)
          const hint = text(item.tool_hint)
          return {
            step: number(item.step),
            description: text(item.description),
            tool_hint: KNOWN_TOOLS.has(hint) ? hint : null,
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
    trace_id: text(assistant.trace_id) || undefined,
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
