import { useEffect, useRef, useState } from 'react'

import './App.css'
import ChatComposer from './components/ChatComposer'
import ChatHeader from './components/ChatHeader'
import ErrorBanner from './components/ErrorBanner'
import ExecutionPanel from './components/ExecutionPanel'
import MessageList from './components/MessageList'
import PlatformConsole from './components/PlatformConsole'
import Sidebar from './components/Sidebar'
import StudioShell from './components/studio/StudioShell'
import { useChat } from './hooks/useChat'
import { classNames, titleFromMessage } from './lib/format'
import type { StudioModuleId } from './lib/studio'

export default function App() {
  const chat = useChat()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [platformOpen, setPlatformOpen] = useState(false)
  const [view, setView] = useState<'chat' | 'studio'>('chat')
  const [studioModule, setStudioModule] = useState<StudioModuleId>('rag')
  const [executionOpen, setExecutionOpen] = useState(false)
  const [executionExpanded, setExecutionExpanded] = useState(false)
  const chatRef = useRef(chat)

  useEffect(() => {
    chatRef.current = chat
  }, [chat])

  const activeTitle =
    chat.conversations.find((item) => item.id === chat.sessionId)?.title ||
    (chat.messages.find((item) => item.role === 'user')
      ? titleFromMessage(
          chat.messages.find((item) => item.role === 'user')?.content || '',
        )
      : 'New conversation')

  useEffect(() => {
    document.title =
      view === 'studio' ? 'AI Agent Studio · NEXUS' : `${activeTitle} · NEXUS`
  }, [activeTitle, view])

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent): void {
      if (
        (event.metaKey || event.ctrlKey) &&
        event.key.toLowerCase() === 'k'
      ) {
        event.preventDefault()
        if (!chatRef.current.streaming) {
          chatRef.current.newConversation()
          setView('chat')
          setSidebarOpen(false)
        }
      }
      if (event.key === 'Escape') setSidebarOpen(false)
    }

    function handleOnline(): void {
      if (chatRef.current.connection === 'offline') {
        chatRef.current.reconnect()
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    window.addEventListener('online', handleOnline)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      window.removeEventListener('online', handleOnline)
    }
  }, [])

  function handleNewConversation(): void {
    chat.newConversation()
    setView('chat')
    setSidebarOpen(false)
  }

  function handleSelectConversation(id: string): void {
    chat.selectConversation(id)
    setView('chat')
    setSidebarOpen(false)
  }

  function handleOpenStudio(): void {
    setView('studio')
    setSidebarOpen(false)
  }

  return (
    <div
      className={classNames(
        'app-shell',
        sidebarOpen && 'app-shell--sidebar-open',
      )}
    >
      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        conversations={chat.conversations}
        activeId={chat.sessionId}
        onNew={handleNewConversation}
        onSelect={handleSelectConversation}
        onDelete={chat.deleteConversation}
        demoMode={chat.demoMode}
        demoAvailable={chat.demoAvailable}
        onToggleDemo={chat.toggleDemoMode}
        model={chat.model}
        connection={chat.connection}
        busy={chat.streaming || chat.switching}
        onOpenPlatform={() => setPlatformOpen(true)}
        studioActive={view === 'studio'}
        onOpenStudio={handleOpenStudio}
      />

      <button
        type="button"
        className="sidebar-backdrop"
        onClick={() => setSidebarOpen(false)}
        aria-label="Close conversation history"
        tabIndex={sidebarOpen ? 0 : -1}
      />

      <main
        className={classNames('workspace', view === 'studio' && 'workspace--hidden')}
        aria-hidden={view === 'studio'}
      >
        <ChatHeader
          title={activeTitle}
          model={chat.model}
          connection={chat.connection}
          streaming={chat.streaming}
          demoMode={chat.demoMode}
          executionOpen={executionOpen}
          onToggleExecution={() => setExecutionOpen((value) => !value)}
          onMenu={() => setSidebarOpen(true)}
          onNew={handleNewConversation}
        />

        <div className="workspace__split">
          <div className="workspace__main">
            <MessageList
              key={chat.sessionId ?? 'welcome'}
              messages={chat.messages}
              currentStatus={chat.currentStatus}
              examples={chat.examples}
              onExample={chat.send}
              ready={chat.ready}
              switching={chat.switching}
              streaming={chat.streaming}
            />

            <div className="composer-dock">
              {chat.error ? (
                <ErrorBanner
                  message={chat.error}
                  onRetry={chat.retry}
                  onDismiss={chat.dismissError}
                  retryDisabled={chat.streaming || chat.switching}
                />
              ) : null}
              <ChatComposer
                disabled={!chat.ready || chat.switching}
                streaming={chat.streaming}
                currentStatus={chat.currentStatus}
                model={chat.model}
                onSend={chat.send}
                onStop={chat.stop}
              />
            </div>
          </div>

          {executionOpen ? (
            <ExecutionPanel
              key={chat.sessionId ?? 'execution'}
              events={chat.execution.events}
              trace={chat.execution.trace}
              status={chat.execution.status}
              traceError={chat.execution.traceError}
              streaming={chat.streaming}
              expanded={executionExpanded}
              onToggleExpanded={() =>
                setExecutionExpanded((value) => !value)
              }
              onClose={() => setExecutionOpen(false)}
            />
          ) : null}
        </div>

        <div className="visually-hidden" aria-live="polite">
          {chat.streaming ? chat.currentStatus : ''}
        </div>
      </main>

      {view === 'studio' ? (
        <StudioShell
          activeModule={studioModule}
          onSelectModule={setStudioModule}
          onBackToChat={() => setView('chat')}
          onOpenSidebar={() => setSidebarOpen(true)}
        />
      ) : null}

      <PlatformConsole
        open={platformOpen}
        onClose={() => setPlatformOpen(false)}
      />
    </div>
  )
}
