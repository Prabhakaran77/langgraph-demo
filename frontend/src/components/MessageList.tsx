import { useEffect, useRef, useState } from 'react'

import type { UiMessage } from '../api/types'
import { classNames } from '../lib/format'
import ChatMessage from './ChatMessage'
import Icon from './Icon'
import WelcomeState from './WelcomeState'

interface MessageListProps {
  messages: UiMessage[]
  currentStatus: string
  examples: string[]
  onExample: (prompt: string) => void
  ready: boolean
  switching: boolean
  streaming: boolean
  onInspectMessage?: (messageId: string) => void
  inspectedMessageId?: string
}

export default function MessageList({
  messages,
  currentStatus,
  examples,
  onExample,
  ready,
  switching,
  streaming,
  onInspectMessage,
  inspectedMessageId = '',
}: MessageListProps) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)
  const [showJump, setShowJump] = useState(false)

  useEffect(() => {
    if (!stickRef.current) return
    const node = scrollRef.current
    if (!node) return
    const frame = window.requestAnimationFrame(() => {
      node.scrollTop = node.scrollHeight
    })
    return () => window.cancelAnimationFrame(frame)
  }, [messages, currentStatus])

  function handleScroll(): void {
    const node = scrollRef.current
    if (!node) return
    const distance = node.scrollHeight - node.scrollTop - node.clientHeight
    const nearBottom = distance < 160
    stickRef.current = nearBottom
    setShowJump(distance > 280)
  }

  function jumpToLatest(): void {
    const node = scrollRef.current
    if (!node) return
    stickRef.current = true
    setShowJump(false)
    node.scrollTo({ top: node.scrollHeight, behavior: 'smooth' })
  }

  return (
    <div className="chat-panel">
      <div
        className={classNames(
          'chat-panel__scroll',
          switching && 'chat-panel__scroll--switching',
        )}
        ref={scrollRef}
        onScroll={handleScroll}
        aria-label="Conversation"
      >
        {switching && !messages.length ? (
          <div className="conversation-loading" role="status">
            <span className="step-spinner step-spinner--large" />
            <p>Loading conversation…</p>
          </div>
        ) : messages.length ? (
          <div className="message-list">
            {messages.map((message) => (
              <ChatMessage
                key={message.id}
                message={message}
                currentStatus={currentStatus}
                onInspect={
                  message.role === 'assistant' &&
                  !message.pending &&
                  !message.assistant?.pending &&
                  onInspectMessage
                    ? onInspectMessage
                    : undefined
                }
                inspected={inspectedMessageId === message.id}
              />
            ))}
            <div className="message-list__end" aria-hidden="true" />
          </div>
        ) : (
          <WelcomeState
            examples={examples}
            onExample={onExample}
            disabled={!ready || streaming || switching}
          />
        )}
      </div>

      {showJump && messages.length ? (
        <button
          type="button"
          className="jump-latest"
          onClick={jumpToLatest}
          aria-label="Jump to the latest message"
        >
          <Icon name="chevron-down" size={15} />
          Latest
        </button>
      ) : null}
    </div>
  )
}
