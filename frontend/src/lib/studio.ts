import type { IconName } from '../components/Icon'

export type StudioModuleId =
  | 'dashboard'
  | 'llm-internals'
  | 'rag-engineering'
  | 'agent-engineering'
  | 'evaluation-optimization'
  | 'memory-knowledge'
  | 'infrastructure-performance'
  | 'rag'
  | 'workflow'
  | 'tools'
  | 'llm'
  | 'memory'
  | 'security'
  | 'evaluation'
  | 'tracing'
  | 'infrastructure'
  | 'analytics'
  | 'query-transformation'
  | 'rag-evaluation'

export interface StudioModuleDefinition {
  id: StudioModuleId
  label: string
  description: string
  icon: IconName
}

/**
 * Fixed sidebar order. This is the single source of truth for module
 * navigation; do not sort or derive it from dynamic registration.
 */
export const STUDIO_MODULE_ORDER: readonly StudioModuleId[] = [
  'rag',
  'rag-engineering',
  'query-transformation',
  'rag-evaluation',
  'dashboard',
  'llm-internals',
  'agent-engineering',
  'evaluation-optimization',
  'memory-knowledge',
  'infrastructure-performance',
  'workflow',
  'tools',
  'llm',
  'memory',
  'security',
  'evaluation',
  'tracing',
  'infrastructure',
  'analytics',
]

const STUDIO_MODULE_DEFINITIONS: Record<
  StudioModuleId,
  Omit<StudioModuleDefinition, 'id'>
> = {
  dashboard: {
    label: 'AI Engineering Dashboard',
    description: 'Experiments, runs, progress, and benchmarks',
    icon: 'grid',
  },
  'llm-internals': {
    label: 'LLM Internals & Inference',
    description: 'Tokenize, sample, and estimate inference cost',
    icon: 'spark',
  },
  'rag-engineering': {
    label: 'Reranking',
    description: 'Compare reranking strategies on your documents',
    icon: 'book',
  },
  'agent-engineering': {
    label: 'Agent Engineering',
    description: 'Build and inspect LangGraph agent topologies',
    icon: 'wrench',
  },
  'evaluation-optimization': {
    label: 'LLM Evaluation & Optimization',
    description: 'Measure quality, gate releases, and target fixes',
    icon: 'check',
  },
  'memory-knowledge': {
    label: 'Memory & Knowledge Systems',
    description: 'Compare memory strategies and context assembly',
    icon: 'clock',
  },
  'infrastructure-performance': {
    label: 'AI Infrastructure & Performance',
    description: 'Measure concurrency, throughput, and cache behavior',
    icon: 'cpu',
  },
  rag: {
    label: 'RAG Studio',
    description: 'Upload, chunk, embed, retrieve',
    icon: 'book',
  },
  workflow: {
    label: 'Agent Workflow',
    description: 'See how a request is routed',
    icon: 'spark',
  },
  tools: {
    label: 'Tools Explorer',
    description: 'Explore and execute local tools',
    icon: 'wrench',
  },
  llm: {
    label: 'LLM Explorer',
    description: 'Prompts, models, and generation',
    icon: 'spark',
  },
  memory: {
    label: 'Memory & State',
    description: 'Conversations and saved state',
    icon: 'clock',
  },
  security: {
    label: 'Security & Guardrails',
    description: 'Guardrails and safe text checks',
    icon: 'shield',
  },
  evaluation: {
    label: 'Evaluation Lab',
    description: 'Measure answer and retrieval quality',
    icon: 'check',
  },
  tracing: {
    label: 'Execution Tracing',
    description: 'Replay what happened in a run',
    icon: 'search',
  },
  infrastructure: {
    label: 'Infrastructure',
    description: 'Runtime and deployment status',
    icon: 'ticket',
  },
  analytics: {
    label: 'Cost & Performance',
    description: 'Latency, usage, and cost',
    icon: 'info',
  },
  'query-transformation': {
    label: 'Query Transformation Playground',
    description: 'Trace rewriting, decomposition, retrieval, and aggregation',
    icon: 'search',
  },
  'rag-evaluation': {
    label: 'RAG Evaluation',
    description: 'Measure Recall@K, MRR, and nDCG on a knowledge base',
    icon: 'check',
  },
}

export const STUDIO_MODULES: readonly StudioModuleDefinition[] =
  STUDIO_MODULE_ORDER.map((id) => ({
    id,
    ...STUDIO_MODULE_DEFINITIONS[id],
  }))


// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

export function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}

export function valueText(value: unknown, fallback = '—'): string {
  if (value === null || value === undefined || value === '') return fallback
  if (typeof value === 'string') return value
  if (typeof value === 'number') {
    return Number.isFinite(value) ? String(value) : fallback
  }
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  try {
    return JSON.stringify(value)
  } catch {
    return fallback
  }
}

export function formatNumber(value: unknown, digits = 0): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return value.toLocaleString(undefined, {
    maximumFractionDigits: digits,
    minimumFractionDigits: 0,
  })
}

export function formatMs(value: unknown): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
    return '—'
  }
  if (value < 1) return `${value.toFixed(2)} ms`
  if (value < 1000) return `${Math.round(value)} ms`
  return `${(value / 1000).toFixed(2)} s`
}

export function formatPercent(value: unknown, digits = 0): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

export function formatBytes(value: unknown): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
    return '—'
  }
  if (value < 1024) return `${Math.round(value)} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / (1024 * 1024)).toFixed(2)} MB`
}

export function formatCostUsd(value: unknown): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  if (value === 0) return '$0.00'
  return `$${value.toFixed(Math.abs(value) < 0.01 ? 4 : 2)}`
}

export function formatTokens(value: unknown): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return formatNumber(value)
}

export function formatDateTime(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

export function humanizeKey(value: string): string {
  return value
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
}

// ---------------------------------------------------------------------------
// Chunking playground helpers
// ---------------------------------------------------------------------------

export interface ResolvedChunkParameter {
  value: number | null
  source: 'custom' | 'default' | 'none'
}

export function resolveChunkParameter(
  raw: string,
  fallback: number | null,
): ResolvedChunkParameter {
  if (raw.trim()) {
    const parsed = Number(raw)
    return Number.isFinite(parsed)
      ? { value: parsed, source: 'custom' }
      : { value: null, source: 'none' }
  }
  return fallback === null
    ? { value: null, source: 'none' }
    : { value: fallback, source: 'default' }
}

export function sharedChunkDefault(values: Array<number | null>): number | null {
  const unique = Array.from(
    new Set(values.filter((value): value is number => typeof value === 'number')),
  )
  return unique.length === 1 ? unique[0] : null
}

export interface ChunkBoundaryGeometry {
  left: number
  width: number
  overlapWidth: number
}

export function chunkBoundaryGeometry(
  start: number,
  end: number,
  overlap: number,
  maxEnd: number,
): ChunkBoundaryGeometry {
  const axis = Math.max(1, maxEnd)
  const safeStart = Math.max(0, Math.min(start, axis))
  const safeEnd = Math.max(safeStart, Math.min(end, axis))
  const span = Math.max(1, safeEnd - safeStart)
  return {
    left: (safeStart / axis) * 100,
    width: (span / axis) * 100,
    overlapWidth: Math.min(100, (Math.max(0, overlap) / span) * 100),
  }
}

export type Tone = 'ok' | 'warn' | 'danger' | 'info' | 'muted'

const OK_STATUSES = new Set([
  'success',
  'verified',
  'approved',
  'ready',
  'completed',
  'passed',
  'healthy',
  'ok',
])
const WARN_STATUSES = new Set([
  'awaiting_approval',
  'pending',
  'running',
  'in_progress',
  'medium',
  'degraded',
  'busy',
  'cancelled',
])
const DANGER_STATUSES = new Set([
  'error',
  'failed',
  'rejected',
  'blocked',
  'denied',
  'high',
  'contaminated',
  'unavailable',
])

export function toneForStatus(status: unknown): Tone {
  const value = String(status ?? '')
    .trim()
    .toLowerCase()
  if (OK_STATUSES.has(value)) return 'ok'
  if (WARN_STATUSES.has(value)) return 'warn'
  if (DANGER_STATUSES.has(value)) return 'danger'
  if (value === 'low' || value === 'info') return 'info'
  return 'muted'
}

// ---------------------------------------------------------------------------
// Workflow graph layout
// ---------------------------------------------------------------------------

export interface WorkflowNodeLike {
  id: string
  name?: string
  type?: string
  is_entry?: boolean
  is_exit?: boolean
}

export interface WorkflowEdgeLike {
  source: string
  target: string
  conditional?: boolean
  label?: string
}

export interface LaidOutWorkflowNode extends WorkflowNodeLike {
  id: string
  name: string
  type: string
  x: number
  y: number
  layer: number
  row: number
  width: number
  height: number
}

export interface LaidOutWorkflowEdge {
  source: string
  target: string
  conditional: boolean
  label: string
  path: string
  labelX: number
  labelY: number
}

export interface WorkflowLayout {
  nodes: LaidOutWorkflowNode[]
  edges: LaidOutWorkflowEdge[]
  width: number
  height: number
  layers: number
}

export const WORKFLOW_NODE_WIDTH = 168
export const WORKFLOW_NODE_HEIGHT = 58
export const WORKFLOW_COLUMN_GAP = 224
export const WORKFLOW_ROW_GAP = 88
export const WORKFLOW_PADDING = 36

function buildEdgePath(
  source: LaidOutWorkflowNode,
  target: LaidOutWorkflowNode,
): { path: string; labelX: number; labelY: number } {
  const startX = source.x + source.width
  const startY = source.y + source.height / 2
  const endX = target.x
  const endY = target.y + target.height / 2
  if (target.layer > source.layer) {
    const bend = Math.max(42, (endX - startX) * 0.5)
    return {
      path: `M ${startX} ${startY} C ${startX + bend} ${startY}, ${endX - bend} ${endY}, ${endX} ${endY}`,
      labelX: (startX + endX) / 2,
      labelY: (startY + endY) / 2 - 7,
    }
  }
  const bend = 74
  const below = Math.max(source.y, target.y) + source.height + 44
  return {
    path: `M ${startX} ${startY} C ${startX + bend} ${below}, ${endX - bend} ${below}, ${endX} ${endY}`,
    labelX: (startX + endX) / 2,
    labelY: below - 8,
  }
}

export function layoutWorkflowGraph(
  inputNodes: readonly WorkflowNodeLike[],
  inputEdges: readonly WorkflowEdgeLike[],
): WorkflowLayout {
  const nodeIds = new Set(inputNodes.map((node) => node.id))
  const order = new Map(inputNodes.map((node, index) => [node.id, index]))
  const outgoing = new Map<string, string[]>()
  const incoming = new Map<string, string[]>()
  for (const node of inputNodes) {
    outgoing.set(node.id, [])
    incoming.set(node.id, [])
  }
  const validEdges = inputEdges.filter(
    (edge) => nodeIds.has(edge.source) && nodeIds.has(edge.target),
  )
  for (const edge of validEdges) {
    outgoing.get(edge.source)?.push(edge.target)
    incoming.get(edge.target)?.push(edge.source)
  }

  const layer = new Map<string, number>()
  const queue: string[] = []
  const enqueueRoot = (id: string): void => {
    if (layer.has(id)) return
    layer.set(id, 0)
    queue.push(id)
  }
  for (const node of inputNodes) {
    if (node.is_entry) enqueueRoot(node.id)
  }
  for (const node of inputNodes) {
    if ((incoming.get(node.id)?.length ?? 0) === 0) enqueueRoot(node.id)
  }
  let cursor = 0
  while (cursor < queue.length) {
    const current = queue[cursor]
    cursor += 1
    const currentLayer = layer.get(current) ?? 0
    for (const target of outgoing.get(current) ?? []) {
      if (layer.has(target)) continue
      layer.set(target, currentLayer + 1)
      queue.push(target)
    }
  }
  for (const node of inputNodes) {
    if (!layer.has(node.id)) {
      enqueueRoot(node.id)
      while (cursor < queue.length) {
        const current = queue[cursor]
        cursor += 1
        const currentLayer = layer.get(current) ?? 0
        for (const target of outgoing.get(current) ?? []) {
          if (layer.has(target)) continue
          layer.set(target, currentLayer + 1)
          queue.push(target)
        }
      }
    }
  }

  const layers = new Map<number, WorkflowNodeLike[]>()
  for (const node of inputNodes) {
    const value = layer.get(node.id) ?? 0
    const bucket = layers.get(value) ?? []
    bucket.push(node)
    layers.set(value, bucket)
  }
  const maxLayer = Math.max(0, ...Array.from(layers.keys(), (value) => value))
  const laidOut: LaidOutWorkflowNode[] = []
  for (const [layerIndex, bucket] of Array.from(layers.entries()).sort(
    (left, right) => left[0] - right[0],
  )) {
    bucket.sort((left, right) => {
      const leftOrder = order.get(left.id) ?? 0
      const rightOrder = order.get(right.id) ?? 0
      return leftOrder - rightOrder || left.id.localeCompare(right.id)
    })
    bucket.forEach((node, row) => {
      laidOut.push({
        ...node,
        id: node.id,
        name: node.name || node.id,
        type: node.type || 'node',
        x: WORKFLOW_PADDING + layerIndex * (WORKFLOW_NODE_WIDTH + WORKFLOW_COLUMN_GAP),
        y: WORKFLOW_PADDING + row * (WORKFLOW_NODE_HEIGHT + WORKFLOW_ROW_GAP),
        layer: layerIndex,
        row,
        width: WORKFLOW_NODE_WIDTH,
        height: WORKFLOW_NODE_HEIGHT,
      })
    })
  }
  const byId = new Map(laidOut.map((node) => [node.id, node]))
  const edges: LaidOutWorkflowEdge[] = []
  for (const edge of validEdges) {
    const source = byId.get(edge.source)
    const target = byId.get(edge.target)
    if (!source || !target) continue
    const geometry = buildEdgePath(source, target)
    edges.push({
      source: edge.source,
      target: edge.target,
      conditional: Boolean(edge.conditional),
      label: edge.label || '',
      ...geometry,
    })
  }
  let maxX = 0
  let maxY = 0
  for (const node of laidOut) {
    maxX = Math.max(maxX, node.x + node.width)
    maxY = Math.max(maxY, node.y + node.height)
  }
  return {
    nodes: laidOut,
    edges,
    width: Math.max(320, maxX + WORKFLOW_PADDING),
    height: Math.max(180, maxY + WORKFLOW_PADDING + 24),
    layers: maxLayer + 1,
  }
}
