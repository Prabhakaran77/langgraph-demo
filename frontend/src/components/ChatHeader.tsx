import { classNames } from '../lib/format'
import type { Theme } from '../lib/theme'
import Icon from './Icon'
import StatusBadge from './StatusBadge'
import ThemeToggle from './ThemeToggle'

interface ChatHeaderProps {
  title: string
  streaming: boolean
  demoMode: boolean
  executionOpen: boolean
  onToggleExecution: () => void
  onOpenAgentConfig: () => void
  onMenu: () => void
  onNew: () => void
  theme: Theme
  onChangeTheme: (theme: Theme) => void
}

export default function ChatHeader({
  title,
  streaming,
  demoMode,
  executionOpen,
  onToggleExecution,
  onOpenAgentConfig,
  onMenu,
  onNew,
  theme,
  onChangeTheme,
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
          <span className="chat-header__eyebrow">NEXUS</span>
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
        <ThemeToggle theme={theme} onChange={onChangeTheme} />
        <button
          type="button"
          className="chat-header__trace"
          onClick={onOpenAgentConfig}
          aria-label="Open agent configuration"
          title="Configure the agent profile, instructions, tools, and model"
        >
          <Icon name="wrench" size={15} />
          <span>Agent</span>
        </button>
        <button
          type="button"
          className={classNames(
            'chat-header__trace',
            executionOpen && 'is-active',
          )}
          onClick={onToggleExecution}
          aria-pressed={executionOpen}
          aria-label="Toggle Agent Inspector"
          title="Inspect runtime data, knowledge base, prompts, and traces"
        >
          <Icon name="search" size={16} />
          <span>{streaming ? 'Working…' : 'Inspector'}</span>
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
