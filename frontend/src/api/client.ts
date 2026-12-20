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
