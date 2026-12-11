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

export interface ToolCall {
  id: string
  tool: string
  label: string
  args?: Record<string, unknown>
  result?: string
  success?: boolean
  blocked?: boolean
  duplicate?: boolean
  timestamp?: string
  citations?: Citation[]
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
  evaluation_reason?: string
  judge_fallback?: boolean
  needs_replan?: boolean
  failed_criteria?: string[]
  suggested_correction?: string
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
}

export interface HealthResponse {
  status: string
  model: string
  tracing: boolean
  demo_available: boolean
  max_correction_attempts: number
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
}

export interface ErrorEventData {
  message: string
  assistant?: Assistant
  request_id?: string
  turn_id?: string
  timeline?: TimelineEntry[]
  current_status?: string
}

export interface StatusEventData {
  timeline?: TimelineEntry[]
  current_status?: string
  request_id?: string
  turn_id?: string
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
}

export interface ChatEventMap {
  assistant_start: AssistantStartEventData
  status: StatusEventData
  plan: PlanEventData
  tool: ToolEventData
  evaluation: EvaluationEventData
  correction: CorrectionEventData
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
