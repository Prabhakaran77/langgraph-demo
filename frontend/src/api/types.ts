export type Verification =
  | 'verified'
  | 'unverified'
  | 'failed'
  | 'pending'
  | string

export type TimelineStatus =
  | 'running'
  | 'success'
  | 'passed'
  | 'failed'
  | 'blocked'
  | 'unverified'
  | 'verified'
  | string

export interface TimelineEntry {
  id: string
  phase: string
  label: string
  detail?: string
  status: TimelineStatus
  kind?: string
  tool?: string
  attempt?: number
  [key: string]: unknown
}

export interface RetrievalMetadata {
  backend?: string
  k?: number
  latency_ms?: number
  hit_count?: number
  zero_hit?: boolean
  top_score?: number | null
}

export type ResultKind = 'summary' | 'legacy' | 'denied' | string

export interface ToolEvidence {
  chunk_id?: string
  document_id?: string
  snippet: string
  truncated?: boolean
}

export interface ToolCall {
  id: string
  tool: string
  label: string
  summary?: string
  args?: Record<string, unknown>
  result?: string
  result_kind?: ResultKind
  success?: boolean
  blocked?: boolean
  duplicate?: boolean
  timestamp?: string
  citations?: Citation[]
  evidence?: ToolEvidence[]
  retrieval?: RetrievalMetadata
}

export interface EvaluationDimensionMap {
  [dimension: string]: number
}

export interface Evaluation {
  score: number
  passed: boolean
  verification_status: string
  threshold: number
  issues: string[]
  feedback?: string
  judge_fallback?: boolean
  needs_replan?: boolean
  dimensions?: EvaluationDimensionMap
  attempt?: number
}

export interface Correction {
  attempt: number
  max_attempts: number
  target: string
  issues: string[]
  reason: string
}

export interface PlanTask {
  step?: number
  description?: string
  tool_hint?: string | null
  [key: string]: unknown
}

export interface Plan {
  goal?: string
  tasks?: PlanTask[]
  summary?: string
  requires_tools?: boolean
  status?: string
}

export interface Citation {
  document_id: string
  title: string
  version?: string
  page?: number
  section?: string
  chunk_id?: string
  snippet?: string
  score?: number
}

export interface Assistant {
  id: string
  role: string
  request_id?: string
  turn_id?: string
  trace_id?: string
  content: string
  pending: boolean
  verification: Verification
  verification_label: string
  score: number
  best_score: number
  threshold: number
  execution_status: string
  issues: string[]
  feedback: string
  timeline: TimelineEntry[]
  tools: ToolCall[]
  plan: Plan
  evaluations: Evaluation[]
  corrections: Correction[]
  correction_attempts: number
  demo_mode: boolean
  created_at: string
  completed_at: string | null
  current_status?: string
  citations?: Citation[]
}

export interface HistoryTurn {
  id: string
  user: string
  assistant: Assistant
  created_at: string
}

export interface SessionResponse {
  session_id: string
  history: HistoryTurn[]
  demo_mode: boolean
  model: string
  max_correction_attempts: number
  examples: string[]
  contract_version?: string
}

export interface HealthResponse {
  status: string
  model: string
  tracing: boolean
  demo_available: boolean
  max_correction_attempts: number
  contract_version?: string
}

export interface ChatRequest {
  session_id: string
  message: string
  demo_mode?: boolean
}

export interface FinalEventData {
  assistant: Assistant
  session_id: string
  request_id: string
  turn_id: string
  trace_id?: string
  contract_version?: string
}

export interface ErrorEventData {
  message: string
  assistant?: Assistant
  request_id?: string
  turn_id?: string
  trace_id?: string
  timeline?: TimelineEntry[]
  current_status?: string
  contract_version?: string
}

export interface StatusEventData {
  timeline?: TimelineEntry[]
  current_status?: string
  request_id?: string
  turn_id?: string
  contract_version?: string
}

export interface PlanEventData extends StatusEventData {
  plan: Plan
}

export interface ToolEventData extends StatusEventData {
  tool: ToolCall
}

export interface EvaluationEventData extends StatusEventData {
  evaluation: Evaluation
}

export interface CorrectionEventData extends StatusEventData {
  correction: Correction
}

export interface AssistantStartEventData {
  assistant: Assistant
  request_id?: string
  turn_id?: string
  contract_version?: string
}

export interface ApprovalRequiredEventData {
  session_id: string
  request_id?: string
  turn_id?: string
  trace_id?: string
  approval?: Record<string, unknown>
  assistant?: Assistant
  current_status?: string
  contract_version?: string
}

export interface ChatEventMap {
  assistant_start: AssistantStartEventData
  status: StatusEventData
  plan: PlanEventData
  tool: ToolEventData
  evaluation: EvaluationEventData
  correction: CorrectionEventData
  approval_required: ApprovalRequiredEventData
  final: FinalEventData
  error: ErrorEventData
}

export type ChatEventName = keyof ChatEventMap

export type ChatEvent = {
  [K in ChatEventName]: { event: K; data: ChatEventMap[K] }
}[ChatEventName]

export interface UiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  createdAt: string
  assistant?: Assistant
  pending?: boolean
  error?: boolean
}

export interface PlatformModel {
  name: string
  provider: string
  context_window: number
  capabilities: string[]
  local: boolean
  available: boolean
  input_cost_per_1k: number
  output_cost_per_1k: number
}

export interface PlatformTool {
  name: string
  description: string
  risk: string
  required_tags: string[]
  requires_approval: boolean
}

export interface PlatformAgent {
  name: string
  role: string
  description: string
  tools: string[]
  capabilities: string[]
}

export interface PlatformGuardrails {
  prompt_injection_patterns: string[]
  unsafe_patterns: string[]
  pii_types: string[]
  pii_redaction: boolean
}

export interface ApprovalItem {
  id: string
  tool: string
  args: Record<string, unknown>
  requester: string
  reason: string
  status: string
  created_at: string
  decided_at?: string | null
  decided_by?: string | null
  decision_reason?: string
}

export interface AuditItem {
  id: string
  actor: string
  action: string
  resource: string
  outcome: string
  detail: Record<string, unknown>
  created_at: string
}

export interface PlatformCatalog {
  models: PlatformModel[]
  tools: PlatformTool[]
  agents: PlatformAgent[]
  guardrails: PlatformGuardrails
  approvals: { total: number; pending: number; approved: number; rejected: number }
  usage: { requests: number; cost_usd: number }
  costs: {
    requests: number
    cost_usd: number
    budget_usd: number
    remaining_usd: number
    within_budget: boolean
  }
  memory: { total: number }
  audit: { total: number; outcomes: Record<string, number> }
  mcp: { protocol_version: string; server: string; endpoint: string }
  access: { is_admin: boolean }
  contract_version?: string
}

export interface PlatformEvaluation {
  gold_version: string
  retrieval: {
    cases: number
    k: number
    metrics: Record<string, number>
  }
  answers: {
    cases: number
    metrics: Record<string, number>
    hallucination_risk: { low: number; medium: number; high: number }
  }
  release_gate: { passed: boolean; checks: Record<string, boolean> }
  contamination: {
    contaminated: boolean
    overlap: string[]
    overlap_ratio: number
  }
}
