import { useEffect, useRef, useState } from 'react'

import './App.css'
import ChatComposer from './components/ChatComposer'
import ChatHeader from './components/ChatHeader'
import ErrorBanner from './components/ErrorBanner'
import InspectorPanel from './components/inspector/InspectorPanel'
import type { InspectorTabId } from './components/inspector/InspectorPanel'
import MessageList from './components/MessageList'
import PlatformConsole from './components/PlatformConsole'
import Sidebar from './components/Sidebar'
import StudioShell from './components/studio/StudioShell'
import { useChat } from './hooks/useChat'
import { usePersistentFlag } from './hooks/usePersistentFlag'
import { useTheme } from './hooks/useTheme'
import { classNames, titleFromMessage } from './lib/format'
import {
  MAIN_SIDEBAR_COLLAPSED_KEY,
  STUDIO_NAV_COLLAPSED_KEY,
} from './lib/layout'
import type { StudioModuleId } from './lib/studio'
import { studioSessionHeaders } from './lib/studioSession'

export default function App() {
  const chat = useChat()
  const { theme, setTheme } = useTheme()
  const [sidebarCollapsed, toggleSidebarCollapsed] = usePersistentFlag(
    MAIN_SIDEBAR_COLLAPSED_KEY,
  )
  const [studioNavCollapsed, toggleStudioNavCollapsed] = usePersistentFlag(
    STUDIO_NAV_COLLAPSED_KEY,
  )
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [platformOpen, setPlatformOpen] = useState(false)
  const [view, setView] = useState<'chat' | 'studio'>('chat')
  const [studioModule, setStudioModule] = useState<StudioModuleId>('dashboard')
  const [executionOpen, setExecutionOpen] = useState(false)
  const [executionExpanded, setExecutionExpanded] = useState(false)
  const [inspectorTab, setInspectorTab] = useState<InspectorTabId>('trace')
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
      view === 'studio' ? 'NEXUS Studio' : `${activeTitle} · NEXUS`
  }, [activeTitle, view])

  useEffect(() => {
    function handlePageHide(): void {
      const headers = studioSessionHeaders()
      try {
        void fetch('/api/playground/session', {
          method: 'DELETE',
          headers,
          keepalive: true,
        }).catch(() => undefined)
        void fetch('/api/studio/rag/session', {
          method: 'DELETE',
          headers,
          keepalive: true,
        }).catch(() => undefined)
      } catch {
        // Best-effort session cleanup; the server also expires sessions.
      }
    }
    window.addEventListener('pagehide', handlePageHide)
    return () => window.removeEventListener('pagehide', handlePageHide)
  }, [])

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

  function handleInspectMessage(messageId: string): void {
    setExecutionOpen(true)
    setInspectorTab('trace')
    chat.inspectMessage(messageId)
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
        busy={chat.streaming || chat.switching}
        onOpenPlatform={() => setPlatformOpen(true)}
        studioActive={view === 'studio'}
        onOpenStudio={handleOpenStudio}
        theme={theme}
        onChangeTheme={setTheme}
        collapsed={sidebarCollapsed}
        onToggleCollapsed={toggleSidebarCollapsed}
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
          streaming={chat.streaming}
          demoMode={chat.demoMode}
          executionOpen={executionOpen}
          onToggleExecution={() => {
            setExecutionOpen((value) => {
              if (!value) setInspectorTab('trace')
              return !value
            })
          }}
          onMenu={() => setSidebarOpen(true)}
          onNew={handleNewConversation}
          onOpenAgentConfig={() => {
            setExecutionOpen(true)
            setInspectorTab('agent')
          }}
          theme={theme}
          onChangeTheme={setTheme}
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
              onInspectMessage={handleInspectMessage}
              inspectedMessageId={chat.execution.messageId}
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
                onSend={chat.send}
                onStop={chat.stop}
              />
            </div>
          </div>

          {executionOpen ? (
            <InspectorPanel
              key={chat.sessionId ?? 'inspector'}
              activeTab={inspectorTab}
              onTabChange={setInspectorTab}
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
              sessionId={chat.sessionId}
              messages={chat.messages}
              inspectedMessageId={chat.execution.messageId}
              onInspectMessage={handleInspectMessage}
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
          theme={theme}
          onChangeTheme={setTheme}
          navCollapsed={studioNavCollapsed}
          onToggleNav={toggleStudioNavCollapsed}
        />
      ) : null}

      <PlatformConsole
        open={platformOpen}
        onClose={() => setPlatformOpen(false)}
      />
    </div>
  )
}
