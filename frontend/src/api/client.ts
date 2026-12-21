import type {
  ChatEvent,
  ChatEventName,
  ChatRequest,
  HealthResponse,
  SessionResponse,
} from './types'

const JSON_HEADERS = { 'Content-Type': 'application/json' }

async function readError(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: unknown }
    if (typeof payload.detail === 'string') return payload.detail
    if (Array.isArray(payload.detail)) {
      return payload.detail
        .map((item) =>
          typeof item === 'object' && item && 'msg' in item
            ? String((item as { msg?: unknown }).msg ?? '')
            : String(item),
        )
        .filter(Boolean)
        .join('; ')
    }
  } catch {
    // Fall through to the status text.
  }
  return response.statusText || `Request failed with status ${response.status}`
}

export async function openSession(
  sessionId?: string,
  demoMode?: boolean,
): Promise<SessionResponse> {
  const response = await fetch('/api/session', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({
      ...(sessionId ? { session_id: sessionId } : {}),
      ...(demoMode === undefined ? {} : { demo_mode: demoMode }),
    }),
  })
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as SessionResponse
}

export async function deleteSession(sessionId: string): Promise<void> {
  const response = await fetch(`/api/session/${encodeURIComponent(sessionId)}`, {
    method: 'DELETE',
  })
  if (!response.ok && response.status !== 404) {
    throw new Error(await readError(response))
  }
}

export async function getHealth(): Promise<HealthResponse> {
  const response = await fetch('/api/health')
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as HealthResponse
}

export interface KnowledgeDocumentSummary {
  id?: string
  document_id: string
  title: string
  filename: string
  source_type: string
  chunk_count: number
  vector_count: number
  uploaded_at: string
}

export interface KnowledgeDocumentsResponse {
  available: boolean
  scope: string
  isolated_from_rag_studio: boolean
  documents: KnowledgeDocumentSummary[]
  summary: {
    document_count: number
    chunk_count: number
    vector_count: number
  }
}

export async function listKnowledgeDocuments(): Promise<KnowledgeDocumentsResponse> {
  const response = await fetch('/api/knowledge/documents')
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as KnowledgeDocumentsResponse
}

export async function uploadKnowledgeDocument(input: {
  filename: string
  content?: string
  content_base64?: string
}): Promise<KnowledgeDocumentSummary> {
  const response = await fetch('/api/knowledge/documents', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(input),
  })
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as KnowledgeDocumentSummary
}

export async function deleteKnowledgeDocument(
  documentId: string,
): Promise<void> {
  const response = await fetch(
    `/api/knowledge/documents/${encodeURIComponent(documentId)}?confirm=true`,
    { method: 'DELETE' },
  )
  if (!response.ok && response.status !== 404) {
    throw new Error(await readError(response))
  }
}

export interface AgentProfile {
  profile_id: string
  name: string
  description: string
  purpose: string
  avatar: string
  system_instructions: string
  role: string
  tone: string
  response_length: string
  response_format: string
  domain_restrictions: string
  knowledge_fallback: string
  use_knowledge: boolean
  use_tools: boolean
  ask_clarifying_questions: boolean
  provide_citations: boolean
  enabled_tools: string[]
  knowledge_sources: string[]
  provider: string
  model: string
  temperature: number | null
  max_output_tokens: number | null
}

export interface AgentConfigVersion {
  version: number
  profile: AgentProfile
  created_at: string
  created_by: string
  note: string
  active: boolean
  profile_id: string
  name: string
}

export interface AgentConfigCatalog {
  tools: Array<{
    id: string
    label: string
    description: string
    kind: string
  }>
  knowledge_sources: Array<{ id: string; label: string; description: string }>
  supported_providers: string[]
  response_lengths: string[]
  response_formats: string[]
  knowledge_fallbacks: string[]
  model_configured: boolean
}

export interface AgentConfigResponse {
  available: boolean
  active: AgentConfigVersion
  can_edit: boolean
  catalog: AgentConfigCatalog
  presets: Array<{ id: string; profile: Partial<AgentProfile> }>
  note: string
}

export interface AgentConfigHistoryResponse {
  available: boolean
  can_edit: boolean
  versions: AgentConfigVersion[]
}

export interface AgentConfigPreviewResponse {
  available: boolean
  version: number
  profile_id: string
  agent_name: string
  prompt_version: string
  configured_instructions: string
  business_rules: string
  planner: string
  executor_template: string
  judge: string
  note: string
}

export async function getAgentConfig(): Promise<AgentConfigResponse> {
  const response = await fetch('/api/agent/config')
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as AgentConfigResponse
}

export async function getAgentConfigHistory(
  limit = 50,
): Promise<AgentConfigHistoryResponse> {
  const response = await fetch(
    `/api/agent/config/history?limit=${encodeURIComponent(String(limit))}`,
  )
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as AgentConfigHistoryResponse
}

export async function getAgentConfigPreview(
  version?: number,
): Promise<AgentConfigPreviewResponse> {
  const query = version ? `?version=${encodeURIComponent(String(version))}` : ''
  const response = await fetch(`/api/agent/config/preview${query}`)
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as AgentConfigPreviewResponse
}

export async function saveAgentConfig(
  profile: Partial<AgentProfile>,
  note = '',
): Promise<{ saved: AgentConfigVersion; active: AgentConfigVersion }> {
  const response = await fetch('/api/agent/config', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ profile, note }),
  })
  if (!response.ok) throw new Error(await readError(response))
  return await response.json()
}

export async function rollbackAgentConfig(
  version: number,
  note = '',
): Promise<{ saved: AgentConfigVersion; active: AgentConfigVersion }> {
  const response = await fetch('/api/agent/config/rollback', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ version, note }),
  })
  if (!response.ok) throw new Error(await readError(response))
  return await response.json()
}

function parseEventBlock(block: string): ChatEvent | null {
  let eventName = 'message'
  const dataLines: string[] = []

  for (const rawLine of block.split('\n')) {
    const line = rawLine.replace(/\r$/, '')
    if (!line || line.startsWith(':')) continue
    if (line.startsWith('event:')) {
      eventName = line.slice(6).trim()
      continue
    }
    if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trimStart())
    }
  }

  if (!dataLines.length) return null
  const rawData = dataLines.join('\n')
  if (!rawData) return null

  let payload: unknown
  try {
    payload = JSON.parse(rawData)
  } catch {
    return null
  }

  const knownEvents: ChatEventName[] = [
    'assistant_start',
    'status',
    'plan',
    'tool',
    'evaluation',
    'correction',
    'approval_required',
    'final',
    'error',
  ]
  if (!knownEvents.includes(eventName as ChatEventName)) return null

  return {
    event: eventName as ChatEventName,
    data: payload,
  } as ChatEvent
}

export interface StreamChatOptions {
  signal?: AbortSignal
  onEvent: (event: ChatEvent) => void
}

export async function streamChat(
  request: ChatRequest,
  { signal, onEvent }: StreamChatOptions,
): Promise<void> {
  const response = await fetch('/api/chat', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(request),
    signal,
  })

  if (!response.ok) throw new Error(await readError(response))
  if (!response.body) {
    throw new Error('This browser does not support streamed responses.')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })

      let boundary = buffer.indexOf('\n\n')
      while (boundary >= 0) {
        const block = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        const event = parseEventBlock(block)
        if (event) onEvent(event)
        boundary = buffer.indexOf('\n\n')
      }
    }

    buffer += decoder.decode()
    const tail = buffer.trim()
    if (tail) {
      const event = parseEventBlock(tail)
      if (event) onEvent(event)
    }
  } finally {
    reader.releaseLock()
  }
}
