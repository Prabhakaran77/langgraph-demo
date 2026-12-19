import { useEffect, useRef, useState } from 'react'

import { deleteSession, getHealth, openSession, streamChat } from '../api/client'
import { getStudioTrace, listStudioTraces } from '../api/studio'
import type { StudioTraceDetail } from '../api/studio'
import {
  emptyAssistant,
  mergeCitations,
  normalizeAssistant,
  normalizeCorrection,
  normalizeEvaluation,
  normalizePlan,
  normalizeTimeline,
  normalizeTool,
} from '../api/normalize'
import type {
  Assistant,
  ChatEvent,
  HistoryTurn,
  SessionResponse,
  UiMessage,
} from '../api/types'
import { titleFromMessage } from '../lib/format'
import {
  executionEventFromChatEvent,
  executionStatusForEvent,
} from '../lib/execution'
import type { ExecutionEvent, ExecutionStatus } from '../lib/execution'

const SESSION_KEY = 'nexus.session.v1'
const DEMO_KEY = 'nexus.demo.v1'
const CONVERSATIONS_KEY = 'nexus.conversations.v1'
const MAX_CONVERSATIONS = 30

export type ConnectionState = 'connecting' | 'online' | 'offline'

export interface ConversationSummary {
  id: string
  title: string
  updatedAt: string
}

export interface ExecutionState {
  events: ExecutionEvent[]
  trace: StudioTraceDetail | null
  traceError: string
  status: ExecutionStatus
  messageId: string
}

export interface ChatController {
  ready: boolean
  connection: ConnectionState
  sessionId: string | null
  demoMode: boolean
  demoAvailable: boolean
  model: string
  maxCorrectionAttempts: number
  examples: string[]
  messages: UiMessage[]
  conversations: ConversationSummary[]
  streaming: boolean
  switching: boolean
  currentStatus: string
  error: string | null
  execution: ExecutionState
  inspectMessage: (messageId: string) => void
  send: (message: string) => void
  retry: () => void
  stop: () => void
  newConversation: () => void
  selectConversation: (id: string) => void
  deleteConversation: (id: string) => void
  toggleDemoMode: () => void
  reconnect: () => void
  dismissError: () => void
}

function storageGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

function storageSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // Storage can be unavailable in private browsing; the app still works.
  }
}

function storageRemove(key: string): void {
  try {
    window.localStorage.removeItem(key)
  } catch {
    // Ignore.
  }
}

function readConversations(): ConversationSummary[] {
  const raw = storageGet(CONVERSATIONS_KEY)
  if (!raw) return []
  try {
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.flatMap((item) => {
      if (!item || typeof item !== 'object') return []
      const value = item as Record<string, unknown>
      if (typeof value.id !== 'string' || !value.id) return []
      return [
        {
          id: value.id,
          title:
            typeof value.title === 'string' && value.title
              ? value.title
              : 'New conversation',
          updatedAt:
            typeof value.updatedAt === 'string'
              ? value.updatedAt
              : new Date().toISOString(),
        },
      ]
    })
  } catch {
    return []
  }
}

function flattenHistory(history: HistoryTurn[]): UiMessage[] {
  const messages: UiMessage[] = []
  for (const [index, turn] of history.entries()) {
    const turnId = turn.id || String(index)
    messages.push({
      id: `user-${turnId}`,
      role: 'user',
      content: typeof turn.user === 'string' ? turn.user : '',
      createdAt: turn.created_at || '',
    })
    if (!turn.assistant) continue
    const assistant = normalizeAssistant(turn.assistant)
    if (!assistant.id) assistant.id = `assistant-${turnId}`
    messages.push({
      id: `assistant-${turnId}`,
      role: 'assistant',
      content: assistant.content,
      createdAt: assistant.created_at || turn.created_at || '',
      assistant,
    })
  }
  return messages
}

function errorMessage(error: unknown): string {
  if (error instanceof TypeError) {
    return 'The NEXUS service is not reachable. Start the backend, then retry.'
  }
  if (
    error instanceof Error &&
    error.message &&
    !/^(failed to fetch|load failed|networkerror|network error)/i.test(
      error.message,
    )
  ) {
    return error.message
  }
  return 'The NEXUS service is not reachable. Start the backend, then retry.'
}

function isNetworkError(error: unknown): boolean {
  return error instanceof TypeError
}

export function useChat(): ChatController {
  const [ready, setReady] = useState(false)
  const [connection, setConnection] = useState<ConnectionState>('connecting')
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [demoMode, setDemoMode] = useState(false)
  const [demoAvailable, setDemoAvailable] = useState(false)
  const [model, setModel] = useState('')
  const [maxCorrectionAttempts, setMaxCorrectionAttempts] = useState(2)
  const [examples, setExamples] = useState<string[]>([])
  const [messages, setMessages] = useState<UiMessage[]>([])
  const [conversations, setConversations] =
    useState<ConversationSummary[]>(readConversations)
  const [streaming, setStreaming] = useState(false)
  const [switching, setSwitching] = useState(false)
  const [currentStatus, setCurrentStatus] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [executionEvents, setExecutionEvents] = useState<ExecutionEvent[]>([])
  const [executionTrace, setExecutionTrace] = useState<StudioTraceDetail | null>(
    null,
  )
  const [executionTraceError, setExecutionTraceError] = useState('')
  const [executionStatus, setExecutionStatus] =
    useState<ExecutionStatus>('idle')
  const [executionMessageId, setExecutionMessageId] = useState('')
  const messagesRef = useRef<UiMessage[]>([])

  const bootedRef = useRef(false)
  const sessionIdRef = useRef<string | null>(null)
  const demoRef = useRef(false)
  const demoAvailableRef = useRef(false)
  const streamingRef = useRef(false)
  const sendingRef = useRef(false)
  const stoppedRef = useRef(false)
  const abortRef = useRef<AbortController | null>(null)
  const lastAttemptRef = useRef<string | null>(null)
  const executionSequence = useRef(0)
  const executionToken = useRef(0)

  useEffect(() => {
    storageSet(CONVERSATIONS_KEY, JSON.stringify(conversations))
  }, [conversations])

  useEffect(() => {
    messagesRef.current = messages
  }, [messages])

  function storeSession(id: string): void {
    sessionIdRef.current = id
    setSessionId(id)
    storageSet(SESSION_KEY, id)
  }

  function touchConversation(
    id: string,
    fallbackTitle?: string,
    updatedAt = new Date().toISOString(),
  ): void {
    setConversations((previous) => {
      const existing = previous.find((item) => item.id === id)
      const title =
        existing && existing.title !== 'New conversation'
          ? existing.title
          : fallbackTitle || existing?.title || 'New conversation'
      const next = [
        { id, title, updatedAt },
        ...previous.filter((item) => item.id !== id),
      ]
      return next.slice(0, MAX_CONVERSATIONS)
    })
  }

  function applySession(
    session: SessionResponse,
    replaceMessages: boolean,
  ): void {
    storeSession(session.session_id)
    const isDemo = Boolean(session.demo_mode)
    demoRef.current = isDemo
    setDemoMode(isDemo)
    storageSet(DEMO_KEY, String(isDemo))
    setModel(session.model || '')
    setMaxCorrectionAttempts(Number(session.max_correction_attempts) || 2)
    setExamples(Array.isArray(session.examples) ? session.examples : [])

    const history = Array.isArray(session.history) ? session.history : []
    if (replaceMessages) setMessages(flattenHistory(history))

    if (history.length) {
      const first = history.find((turn) => turn.user)
      const last = history[history.length - 1]
      touchConversation(
        session.session_id,
        titleFromMessage(first?.user || 'Conversation'),
        last?.assistant?.completed_at ||
          last?.created_at ||
          new Date().toISOString(),
      )
    }
  }

  async function ensureSession(): Promise<string> {
    if (sessionIdRef.current) return sessionIdRef.current
    const session = await openSession(undefined, demoRef.current)
    applySession(session, true)
    return session.session_id
  }

  function patchAssistant(
    messageId: string,
    updater: (assistant: Assistant) => Assistant,
  ): void {
    setMessages((previous) =>
      previous.map((message) => {
        if (message.id !== messageId || !message.assistant) return message
        const assistant = updater(message.assistant)
        return {
          ...message,
          assistant,
          content: assistant.content,
          pending: assistant.pending,
        }
      }),
    )
  }

  function failAssistant(messageId: string, message: string): void {
    patchAssistant(messageId, (assistant) => ({
      ...assistant,
      pending: false,
      verification: 'failed',
      verification_label: 'Failed',
      execution_status: 'error',
      content: message,
      issues: assistant.issues.length ? assistant.issues : [message],
      timeline: assistant.timeline.map((entry) =>
        entry.status === 'running' ? { ...entry, status: 'failed' } : entry,
      ),
    }))
  }

  function stopAssistant(messageId: string): void {
    patchAssistant(messageId, (assistant) => ({
      ...assistant,
      pending: false,
      verification: 'unverified',
      verification_label: 'Stopped',
      execution_status: 'stopped',
      content: assistant.content || 'Response stopped.',
      timeline: assistant.timeline.map((entry) =>
        entry.status === 'running' ? { ...entry, status: 'blocked' } : entry,
      ),
    }))
  }

  function resetExecution(): void {
    executionToken.current += 1
    executionSequence.current = 0
    setExecutionEvents([])
    setExecutionTrace(null)
    setExecutionTraceError('')
    setExecutionStatus('idle')
  }

  async function loadTrace(
    token: number,
    traceId: string,
    requestId: string,
    turnId: string,
    sessionId: string | null = sessionIdRef.current,
  ): Promise<void> {
    if (!traceId && !requestId && !turnId) {
      setExecutionTraceError(
        'No trace, request, or turn id was provided for this execution.',
      )
      return
    }
    try {
      let resolvedId = traceId
      if (!resolvedId) {
        const listing = await listStudioTraces(50, {
          sessionId: sessionId || undefined,
        })
        const summary =
          listing.traces.find(
            (item) =>
              (requestId && item.request_id === requestId) ||
              (turnId && item.turn_id === turnId),
          ) ||
          (sessionId
            ? (
                await listStudioTraces(100)
              ).traces.find(
                (item) =>
                  (requestId && item.request_id === requestId) ||
                  (turnId && item.turn_id === turnId),
              )
            : undefined)
        if (!summary) {
          if (executionToken.current === token) {
            setExecutionTraceError(
              'No stored execution trace matched this turn yet.',
            )
          }
          return
        }
        resolvedId = summary.trace_id
      }
      const detail = await getStudioTrace(resolvedId)
      if (executionToken.current !== token) return
      setExecutionTrace(detail.trace)
      setExecutionTraceError('')
    } catch (caught) {
      if (executionToken.current !== token) return
      setExecutionTraceError(
        caught instanceof Error
          ? caught.message
          : 'Unable to load the execution trace.',
      )
    }
  }

  function inspectMessage(messageId: string): void {
    const message = messagesRef.current.find((item) => item.id === messageId)
    if (!message || message.role !== 'assistant') return
    const assistant = message.assistant
    if (!assistant) return
    executionToken.current += 1
    const token = executionToken.current
    setExecutionMessageId(messageId)
    setExecutionTraceError('')
    void loadTrace(
      token,
      assistant.trace_id || '',
      assistant.request_id || '',
      assistant.turn_id || '',
      sessionIdRef.current,
    )
  }

  async function streamTurn(
    activeSessionId: string,
    text: string,
    appendUser: boolean,
  ): Promise<void> {
    const now = new Date().toISOString()
    const messageId = `pending-${crypto.randomUUID()}`
    const placeholder: UiMessage = {
      id: messageId,
      role: 'assistant',
      content: '',
      createdAt: now,
      pending: true,
      assistant: emptyAssistant({ demoMode: demoRef.current, pending: true }),
    }

    setMessages((previous) => {
      if (!appendUser) return [...previous, placeholder]
      const userMessage: UiMessage = {
        id: `user-${crypto.randomUUID()}`,
        role: 'user',
        content: text,
        createdAt: now,
      }
      return [...previous, userMessage, placeholder]
    })
    setStreaming(true)
    streamingRef.current = true
    stoppedRef.current = false
    setCurrentStatus('Planning your request…')
    setError(null)

    const controller = new AbortController()
    abortRef.current = controller
    let terminal = false
    executionToken.current += 1
    const executionId = executionToken.current
    executionSequence.current = 0
    setExecutionEvents([])
    setExecutionTrace(null)
    setExecutionTraceError('')
    setExecutionStatus('running')
    let requestId = ''
    let turnId = ''
    let traceId = ''

    try {
      await streamChat(
        {
          session_id: activeSessionId,
          message: text,
          demo_mode: demoRef.current,
        },
        {
          signal: controller.signal,
          onEvent: (event: ChatEvent) => {
            if (stoppedRef.current) return
            if (event.event === 'assistant_start') {
              requestId = event.data.request_id || requestId
              turnId = event.data.turn_id || turnId
            }
            if (
              event.event === 'final' ||
              event.event === 'approval_required' ||
              event.event === 'error'
            ) {
              traceId = event.data.trace_id || traceId
            }
            executionSequence.current += 1
            const executionEvent = executionEventFromChatEvent(
              event,
              executionSequence.current,
              new Date().toISOString(),
              { requestId, turnId },
            )
            requestId = executionEvent.requestId || requestId
            turnId = executionEvent.turnId || turnId
            setExecutionEvents((previous) =>
              previous.length >= 200
                ? [...previous.slice(previous.length - 199), executionEvent]
                : [...previous, executionEvent],
            )
            setExecutionStatus(executionStatusForEvent(event))
            switch (event.event) {
              case 'assistant_start': {
                const data = event.data
                const started = normalizeAssistant(data.assistant)
                patchAssistant(messageId, (assistant) => ({
                  ...assistant,
                  id: started.id || assistant.id,
                  request_id:
                    started.request_id || data.request_id || assistant.request_id,
                  turn_id:
                    started.turn_id || data.turn_id || assistant.turn_id,
                  trace_id:
                    started.trace_id || traceId || assistant.trace_id,
                  demo_mode: started.demo_mode,
                }))
                break
              }
              case 'status': {
                const data = event.data
                patchAssistant(messageId, (assistant) => ({
                  ...assistant,
                  timeline: Array.isArray(data.timeline)
                    ? normalizeTimeline(data.timeline)
                    : assistant.timeline,
                }))
                if (data.current_status) setCurrentStatus(data.current_status)
                break
              }
              case 'plan': {
                const data = event.data
                patchAssistant(messageId, (assistant) => ({
                  ...assistant,
                  plan: data.plan
                    ? normalizePlan(data.plan)
                    : assistant.plan,
                  timeline: Array.isArray(data.timeline)
                    ? normalizeTimeline(data.timeline)
                    : assistant.timeline,
                }))
                if (data.current_status) setCurrentStatus(data.current_status)
                break
              }
              case 'tool': {
                const data = event.data
                const tool = normalizeTool(data.tool)
                if (tool) {
                  patchAssistant(messageId, (assistant) => {
                    const exists = assistant.tools.some(
                      (entry) => entry.id === tool.id,
                    )
                    return {
                      ...assistant,
                      tools: exists
                        ? assistant.tools.map((entry) =>
                            entry.id === tool.id ? tool : entry,
                          )
                        : [...assistant.tools, tool],
                      citations: mergeCitations(
                        assistant.citations,
                        tool.citations,
                      ),
                      timeline: Array.isArray(data.timeline)
                        ? normalizeTimeline(data.timeline)
                        : assistant.timeline,
                    }
                  })
                }
                if (data.current_status) setCurrentStatus(data.current_status)
                break
              }
              case 'evaluation': {
                const data = event.data
                patchAssistant(messageId, (assistant) => ({
                  ...assistant,
                  evaluations: data.evaluation
                    ? [
                        ...assistant.evaluations,
                        normalizeEvaluation(data.evaluation),
                      ]
                    : assistant.evaluations,
                  timeline: Array.isArray(data.timeline)
                    ? normalizeTimeline(data.timeline)
                    : assistant.timeline,
                }))
                if (data.current_status) setCurrentStatus(data.current_status)
                break
              }
              case 'correction': {
                const data = event.data
                patchAssistant(messageId, (assistant) => ({
                  ...assistant,
                  corrections: data.correction
                    ? [
                        ...assistant.corrections,
                        normalizeCorrection(data.correction),
                      ]
                    : assistant.corrections,
                  correction_attempts: data.correction
                    ? assistant.correction_attempts + 1
                    : assistant.correction_attempts,
                  timeline: Array.isArray(data.timeline)
                    ? normalizeTimeline(data.timeline)
                    : assistant.timeline,
                }))
                if (data.current_status) setCurrentStatus(data.current_status)
                break
              }
              case 'approval_required': {
                const data = event.data
                terminal = true
                if (data.assistant) {
                  const waiting = normalizeAssistant(data.assistant)
                  if (!waiting.id) waiting.id = messageId
                  if (!waiting.trace_id && data.trace_id) {
                    waiting.trace_id = data.trace_id
                  }
                  setMessages((previous) =>
                    previous.map((message) =>
                      message.id === messageId
                        ? {
                            ...message,
                            assistant: waiting,
                            content: waiting.content,
                            pending: false,
                          }
                        : message,
                    ),
                  )
                }
                setCurrentStatus(data.current_status || 'Approval required')
                traceId = data.trace_id || traceId
                void loadTrace(
                  executionId,
                  traceId,
                  requestId,
                  turnId,
                  activeSessionId,
                )
                break
              }
              case 'final': {
                const data = event.data
                const final = normalizeAssistant(data.assistant)
                if (!final.id) final.id = messageId
                if (!final.trace_id && data.trace_id) {
                  final.trace_id = data.trace_id
                }
                terminal = true
                setMessages((previous) =>
                  previous.map((message) =>
                    message.id === messageId
                      ? {
                          ...message,
                          assistant: final,
                          content: final.content,
                          pending: false,
                          error: false,
                        }
                      : message,
                  ),
                )
                setCurrentStatus('')
                setConnection('online')
                touchConversation(
                  activeSessionId,
                  text,
                  final.completed_at || new Date().toISOString(),
                )
                traceId = data.trace_id || traceId
                void loadTrace(
                  executionId,
                  traceId,
                  requestId,
                  turnId,
                  activeSessionId,
                )
                break
              }
              case 'error': {
                const data = event.data
                terminal = true
                if (data.assistant) {
                  const failed = normalizeAssistant(data.assistant)
                  if (!failed.id) failed.id = messageId
                  if (!failed.trace_id && data.trace_id) {
                    failed.trace_id = data.trace_id
                  }
                  setMessages((previous) =>
                    previous.map((message) =>
                      message.id === messageId
                        ? {
                            ...message,
                            assistant: failed,
                            content: failed.content || data.message,
                            pending: false,
                            error: true,
                          }
                        : message,
                    ),
                  )
                } else {
                  failAssistant(messageId, data.message)
                  setMessages((previous) =>
                    previous.map((message) =>
                      message.id === messageId
                        ? { ...message, error: true }
                        : message,
                    ),
                  )
                }
                setError(data.message)
                setCurrentStatus('')
                traceId = data.trace_id || traceId
                void loadTrace(
                  executionId,
                  traceId,
                  requestId,
                  turnId,
                  activeSessionId,
                )
                break
              }
              default:
                break
            }
          },
        },
      )

      if (!terminal && !stoppedRef.current) {
        const message =
          'The response ended before the agent finished. Please retry.'
        setError(message)
        failAssistant(messageId, message)
      }
    } catch (caught) {
      const aborted =
        stoppedRef.current ||
        (caught instanceof DOMException && caught.name === 'AbortError')
      if (aborted) {
        stopAssistant(messageId)
      } else {
        const message = errorMessage(caught)
        setError(message)
        failAssistant(messageId, message)
        if (isNetworkError(caught)) setConnection('offline')
      }
    } finally {
      if (stoppedRef.current) setExecutionStatus('cancelled')
      streamingRef.current = false
      setStreaming(false)
      setCurrentStatus('')
      abortRef.current = null
    }
  }

  async function startTurn(
    rawText: string,
    appendUser: boolean,
  ): Promise<void> {
    const message = rawText.trim()
    if (!message || sendingRef.current || streamingRef.current) return
    sendingRef.current = true
    lastAttemptRef.current = message
    setError(null)
    try {
      const activeSessionId = await ensureSession()
      touchConversation(activeSessionId, message)
      await streamTurn(activeSessionId, message, appendUser)
    } catch (caught) {
      const messageText = errorMessage(caught)
      setError(messageText)
      if (isNetworkError(caught)) setConnection('offline')
    } finally {
      sendingRef.current = false
    }
  }

  useEffect(() => {
    if (bootedRef.current) return
    bootedRef.current = true

    const storedDemo = storageGet(DEMO_KEY) === 'true'
    demoRef.current = storedDemo
    setDemoMode(storedDemo)
    const storedSession = storageGet(SESSION_KEY) || undefined

    async function boot(): Promise<void> {
      const healthPromise = getHealth().catch(() => null)
      try {
        const [health, session] = await Promise.all([
          healthPromise,
          openSession(storedSession, storedDemo),
        ])
        if (health) {
          demoAvailableRef.current = Boolean(health.demo_available)
          setDemoAvailable(Boolean(health.demo_available))
          setMaxCorrectionAttempts(
            Number(health.max_correction_attempts) || 2,
          )
        }
        applySession(session, true)
        setConnection('online')
      } catch (caught) {
        setConnection('offline')
        setError(errorMessage(caught))
      } finally {
        setReady(true)
      }
    }

    void boot()
  }, [])

  function send(message: string): void {
    void startTurn(message, true)
  }

  function retry(): void {
    if (streamingRef.current || !ready) return
    const lastUser = [...messages].reverse().find((item) => item.role === 'user')
    if (!lastUser) {
      if (lastAttemptRef.current) {
        setError(null)
        void startTurn(lastAttemptRef.current, true)
      }
      return
    }
    const last = messages[messages.length - 1]
    if (last?.role === 'assistant' && last.assistant && !last.pending) {
      setMessages((previous) => previous.filter((item) => item.id !== last.id))
    }
    setError(null)
    void startTurn(lastUser.content, false)
  }

  function stop(): void {
    stoppedRef.current = true
    abortRef.current?.abort()
  }

  async function createConversation(): Promise<void> {
    if (sendingRef.current) return
    setSwitching(true)
    setError(null)
    setCurrentStatus('')
    try {
      const session = await openSession(undefined, demoRef.current)
      applySession(session, true)
      setMessages([])
      resetExecution()
      setConnection('online')
    } catch (caught) {
      setError(errorMessage(caught))
      if (isNetworkError(caught)) setConnection('offline')
    } finally {
      setSwitching(false)
    }
  }

  function newConversation(): void {
    void createConversation()
  }

  async function selectConversation(id: string): Promise<void> {
    if (sendingRef.current || id === sessionIdRef.current) return
    setSwitching(true)
    setError(null)
    try {
      const session = await openSession(id, demoRef.current)
      applySession(session, true)
      resetExecution()
      setConnection('online')
    } catch (caught) {
      setError(errorMessage(caught))
      if (isNetworkError(caught)) setConnection('offline')
    } finally {
      setSwitching(false)
    }
  }

  async function removeConversation(id: string): Promise<void> {
    if (sendingRef.current) return
    try {
      await deleteSession(id)
    } catch {
      // Removing it locally still keeps the sidebar consistent.
    }
    setConversations((previous) =>
      previous.filter((item) => item.id !== id),
    )
    if (sessionIdRef.current === id) {
      sessionIdRef.current = null
      setSessionId(null)
      storageRemove(SESSION_KEY)
      setMessages([])
      await createConversation()
    }
  }

  async function enableDemo(next: boolean): Promise<void> {
    if (sendingRef.current) return
    if (next && demoAvailableRef.current === false) return
    demoRef.current = next
    setDemoMode(next)
    storageSet(DEMO_KEY, String(next))
    await createConversation()
  }

  function toggleDemoMode(): void {
    void enableDemo(!demoRef.current)
  }

  async function reconnect(): Promise<void> {
    if (sendingRef.current) return
    setConnection('connecting')
    setError(null)
    try {
      const health = await getHealth().catch(() => null)
      if (health) {
        demoAvailableRef.current = Boolean(health.demo_available)
        setDemoAvailable(Boolean(health.demo_available))
        setMaxCorrectionAttempts(
          Number(health.max_correction_attempts) || 2,
        )
      }
      const session = await openSession(
        sessionIdRef.current || undefined,
        demoRef.current,
      )
      applySession(session, true)
      setConnection('online')
    } catch (caught) {
      setConnection('offline')
      setError(errorMessage(caught))
    } finally {
      setReady(true)
    }
  }

  return {
    ready,
    connection,
    sessionId,
    demoMode,
    demoAvailable,
    model,
    maxCorrectionAttempts,
    examples,
    messages,
    conversations,
    streaming,
    switching,
    currentStatus,
    error,
    execution: {
      events: executionEvents,
      trace: executionTrace,
      traceError: executionTraceError,
      status: executionStatus,
      messageId: executionMessageId,
    },
    inspectMessage,
    send,
    retry,
    stop,
    newConversation,
    selectConversation: (id) => {
      void selectConversation(id)
    },
    deleteConversation: (id) => {
      void removeConversation(id)
    },
    toggleDemoMode,
    reconnect: () => {
      void reconnect()
    },
    dismissError: () => setError(null),
  }
}
