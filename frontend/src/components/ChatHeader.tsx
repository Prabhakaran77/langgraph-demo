import type { ConnectionState } from '../hooks/useChat'
import { classNames } from '../lib/format'
import Icon from './Icon'
import StatusBadge from './StatusBadge'

interface ChatHeaderProps {
  title: string
  model: string
  connection: ConnectionState
  streaming: boolean
  demoMode: boolean
  executionOpen: boolean
  onToggleExecution: () => void
  onMenu: () => void
  onNew: () => void
}

export default function ChatHeader({
  title,
  model,
  connection,
  streaming,
  demoMode,
  executionOpen,
  onToggleExecution,
  onMenu,
  onNew,
}: ChatHeaderProps) {
  return (
    <header className="chat-header">
      <div className="chat-header__left">
        <button
          type="button"
          className="icon-button chat-header__menu"
          onClick={onMenu}
          aria-label="Open conversation history"
        >
          <Icon name="menu" size={19} />
        </button>
        <div className="chat-header__titles">
          <span className="chat-header__eyebrow">
            NEXUS workspace
            <span className="chat-header__slash" aria-hidden="true">
              /
            </span>
            VPN support
          </span>
          <h2 className="chat-header__title" title={title}>
            {title}
          </h2>
        </div>
      </div>

      <div className="chat-header__right">
        {demoMode ? (
          <StatusBadge
            tone="info"
            icon="spark"
            className="chat-header__demo"
          >
            Demo
          </StatusBadge>
        ) : null}
        <StatusBadge
          tone={
            streaming
              ? 'info'
              : connection === 'online'
                ? 'success'
                : connection === 'connecting'
                  ? 'info'
                  : 'danger'
          }
          dot
          pulse={streaming || connection === 'connecting'}
          className="chat-header__state"
        >
          {streaming
            ? 'Working'
            : connection === 'online'
              ? 'Live'
              : connection === 'connecting'
                ? 'Connecting'
                : 'Offline'}
        </StatusBadge>
        {model ? (
          <span className="chat-header__model" title="Active model">
            {model}
          </span>
        ) : null}
        <button
          type="button"
          className={classNames(
            'icon-button',
            'chat-header__execution',
            executionOpen && 'is-active',
          )}
          onClick={onToggleExecution}
          aria-pressed={executionOpen}
          aria-label="Toggle execution inspector"
          title="Execution inspector"
        >
          <Icon name="spark" size={18} />
        </button>
        <button
          type="button"
          className={classNames(
            'icon-button',
            'chat-header__new',
            streaming && 'is-disabled',
          )}
          onClick={onNew}
          disabled={streaming}
          aria-label="New conversation"
          title="New conversation"
        >
          <Icon name="plus" size={18} />
        </button>
      </div>
    </header>
  )
}
