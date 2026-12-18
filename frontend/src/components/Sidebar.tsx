import { useState } from 'react'

import type { ConversationSummary } from '../hooks/useChat'
import { classNames, relativeTime } from '../lib/format'
import type { Theme } from '../lib/theme'
import Icon from './Icon'
import ThemeToggle from './ThemeToggle'

interface SidebarProps {
  open: boolean
  onClose: () => void
  conversations: ConversationSummary[]
  activeId: string | null
  onNew: () => void
  onSelect: (id: string) => void
  onDelete: (id: string) => void
  demoMode: boolean
  demoAvailable: boolean
  onToggleDemo: () => void
  busy: boolean
  onOpenPlatform: () => void
  studioActive: boolean
  onOpenStudio: () => void
  theme: Theme
  onChangeTheme: (theme: Theme) => void
  collapsed: boolean
  onToggleCollapsed: () => void
}

export default function Sidebar({
  open,
  onClose,
  conversations,
  activeId,
  onNew,
  onSelect,
  onDelete,
  demoMode,
  demoAvailable,
  onToggleDemo,
  busy,
  onOpenPlatform,
  studioActive,
  onOpenStudio,
  theme,
  onChangeTheme,
  collapsed,
  onToggleCollapsed,
}: SidebarProps) {
  const [confirmingId, setConfirmingId] = useState<string | null>(null)

  function handleToggleCollapsed(): void {
    setConfirmingId(null)
    onToggleCollapsed()
  }

  return (
    <aside
      id="nexus-main-sidebar"
      className={classNames(
        'sidebar',
        collapsed && 'sidebar--collapsed',
        open && 'sidebar--open',
      )}
      aria-label="Conversation history"
    >
      <div className="sidebar__brand-row">
        <div className="brand">
          <span className="brand__mark" aria-hidden="true">
            <Icon name="logo" size={18} />
          </span>
          <span className="brand__text">
            <span className="brand__name">NEXUS</span>
            <span className="brand__tag">AI learning playground</span>
          </span>
        </div>
        <div className="sidebar__brand-actions">
          <button
            type="button"
            className="icon-button sidebar__collapse"
            onClick={handleToggleCollapsed}
            aria-label={
              collapsed ? 'Expand main sidebar' : 'Collapse main sidebar'
            }
            aria-expanded={!collapsed}
            aria-controls="nexus-main-sidebar"
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            <Icon
              name={collapsed ? 'chevron-right' : 'chevron-left'}
              size={16}
            />
          </button>
          <button
            type="button"
            className="icon-button sidebar__close"
            onClick={onClose}
            aria-label="Close sidebar"
          >
            <Icon name="close" size={18} />
          </button>
        </div>
      </div>

      <button
        type="button"
        className="new-chat"
        onClick={onNew}
        disabled={busy}
        aria-label="New conversation"
        title="New conversation (⌘K)"
      >
        <Icon name="plus" size={16} />
        <span className="new-chat__label">New conversation</span>
        <span className="new-chat__shortcut" aria-hidden="true">
          ⌘K
        </span>
      </button>

      <div className="sidebar__section-head">
        <span>Recent</span>
      </div>

      <nav className="sidebar__history" aria-label="Saved conversations">
        {conversations.length ? (
          <ul>
            {conversations.map((conversation) => {
              const active = conversation.id === activeId
              const confirming = !collapsed && confirmingId === conversation.id
              if (confirming) {
                return (
                  <li
                    className="conversation conversation--confirm"
                    key={conversation.id}
                  >
                    <span className="conversation__confirm-text">
                      Delete this conversation?
                    </span>
                    <div className="conversation__confirm-actions">
                      <button
                        type="button"
                        className="conversation__confirm-delete"
                        onClick={() => {
                          setConfirmingId(null)
                          onDelete(conversation.id)
                        }}
                      >
                        Delete
                      </button>
                      <button
                        type="button"
                        className="conversation__confirm-cancel"
                        onClick={() => setConfirmingId(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  </li>
                )
              }
              return (
                <li
                  className={classNames(
                    'conversation',
                    active && 'conversation--active',
                  )}
                  key={conversation.id}
                >
                  <button
                    type="button"
                    className="conversation__main"
                    onClick={() => {
                      setConfirmingId(null)
                      onSelect(conversation.id)
                    }}
                    disabled={busy}
                    aria-current={active ? 'page' : undefined}
                    aria-label={conversation.title}
                    title={conversation.title}
                  >
                    <Icon
                      name="chat"
                      size={15}
                      className="conversation__icon"
                    />
                    <span className="conversation__body">
                      <span className="conversation__title">
                        {conversation.title}
                      </span>
                      <span className="conversation__time">
                        {relativeTime(conversation.updatedAt)}
                      </span>
                    </span>
                  </button>
                  <button
                    type="button"
                    className="conversation__delete"
                    onClick={() => setConfirmingId(conversation.id)}
                    disabled={busy}
                    aria-label={`Delete ${conversation.title}`}
                    title="Delete conversation"
                  >
                    <Icon name="trash" size={14} />
                  </button>
                </li>
              )
            })}
          </ul>
        ) : (
          <div
            className="sidebar__empty"
            title="No conversations yet"
          >
            <Icon name="chat" size={18} />
            <p>Your conversations will appear here.</p>
            <span>History stays in this browser and the local demo server.</span>
          </div>
        )}
      </nav>

      <div className="sidebar__footer">
        <button
          type="button"
          className={classNames(
            'sidebar__platform sidebar__studio',
            studioActive && 'sidebar__studio--active',
          )}
          onClick={onOpenStudio}
          aria-current={studioActive ? 'page' : undefined}
          aria-label="NEXUS Studio"
          title="NEXUS Studio — experiment with AI concepts"
        >
          <span className="sidebar__platform-icon" aria-hidden="true">
            <Icon name="spark" size={15} />
          </span>
          <span className="sidebar__platform-body">
            <span className="sidebar__platform-title">NEXUS Studio</span>
            <span className="sidebar__platform-subtitle">
              Experiment with AI concepts
            </span>
          </span>
          <Icon name={studioActive ? 'check' : 'arrow-up-right'} size={13} />
        </button>

        <button
          type="button"
          className="sidebar__platform"
          onClick={onOpenPlatform}
          aria-label="Platform console"
          title="Platform console — models, approvals, audit, evaluation"
        >
          <span className="sidebar__platform-icon" aria-hidden="true">
            <Icon name="shield" size={15} />
          </span>
          <span className="sidebar__platform-body">
            <span className="sidebar__platform-title">Platform console</span>
            <span className="sidebar__platform-subtitle">
              Models, approvals, audit, evaluation
            </span>
          </span>
          <Icon name="external" size={13} />
        </button>

        <button
          type="button"
          className={classNames(
            'demo-toggle',
            demoMode && 'demo-toggle--on',
          )}
          role="switch"
          aria-checked={demoMode}
          aria-label="Self-correction demo"
          onClick={onToggleDemo}
          disabled={!demoAvailable || busy}
          title={
            demoAvailable
              ? 'Start a self-correction demo conversation'
              : 'The demo graph is not available on this server'
          }
        >
          <span className="demo-toggle__icon" aria-hidden="true">
            <Icon name="spark" size={15} />
          </span>
          <span className="demo-toggle__body">
            <span className="demo-toggle__title">Self-correction demo</span>
            <span className="demo-toggle__subtitle">
              {demoAvailable
                ? demoMode
                  ? 'On · starts a new conversation'
                  : 'Off · use the standard agent'
                : 'Not available on this server'}
            </span>
          </span>
          <span className="switch" aria-hidden="true">
            <span className="switch__thumb" />
          </span>
        </button>

        <ThemeToggle
          theme={theme}
          onChange={onChangeTheme}
          variant="sidebar"
        />

        <div className="sidebar__links">
          <span className="sidebar__privacy">
            <Icon name="lock" size={12} />
            Your documents stay private to you
          </span>
        </div>
      </div>
    </aside>
  )
}
