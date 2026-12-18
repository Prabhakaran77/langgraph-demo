import type { ComponentType } from 'react'

import { classNames } from '../../lib/format'
import { STUDIO_MODULES } from '../../lib/studio'
import type { StudioModuleId } from '../../lib/studio'
import Icon from '../Icon'
import AnalyticsView from './AnalyticsView'
import EvaluationLabView from './EvaluationLabView'
import InfrastructureView from './InfrastructureView'
import LlmExplorerView from './LlmExplorerView'
import MemoryExplorerView from './MemoryExplorerView'
import RagStudioView from './RagStudioView'
import SecurityView from './SecurityView'
import ToolsExplorerView from './ToolsExplorerView'
import TracingView from './TracingView'
import WorkflowExplorerView from './WorkflowExplorerView'

const MODULE_VIEWS: Record<StudioModuleId, ComponentType> = {
  rag: RagStudioView,
  workflow: WorkflowExplorerView,
  tools: ToolsExplorerView,
  llm: LlmExplorerView,
  memory: MemoryExplorerView,
  security: SecurityView,
  evaluation: EvaluationLabView,
  tracing: TracingView,
  infrastructure: InfrastructureView,
  analytics: AnalyticsView,
}

export default function StudioShell({
  activeModule,
  onSelectModule,
  onBackToChat,
  onOpenSidebar,
}: {
  activeModule: StudioModuleId
  onSelectModule: (module: StudioModuleId) => void
  onBackToChat: () => void
  onOpenSidebar: () => void
}) {
  const activeDefinition =
    STUDIO_MODULES.find((module) => module.id === activeModule) ?? STUDIO_MODULES[0]
  const ActiveView = MODULE_VIEWS[activeModule]

  return (
    <main className="studio" aria-label="NEXUS Studio">
      <header className="studio__shell-head">
        <div className="studio__shell-title">
          <button
            type="button"
            className="icon-button studio__sidebar-toggle"
            onClick={onOpenSidebar}
            aria-label="Open navigation sidebar"
          >
            <Icon name="menu" size={18} />
          </button>
          <span className="studio__shell-mark" aria-hidden="true">
            <Icon name="spark" size={16} />
          </span>
          <div>
            <h1>NEXUS Studio</h1>
            <p className="studio__shell-tagline">Learn AI by experimenting</p>
          </div>
        </div>
        <div className="studio__shell-actions">
          <button
            type="button"
            className="studio__button studio__button--back"
            onClick={onBackToChat}
          >
            <Icon name="chat" size={14} />
            Back to chat
          </button>
        </div>
      </header>

      <div className="studio__shell-body">
        <nav className="studio__nav" aria-label="NEXUS Studio modules">
          {STUDIO_MODULES.map((module) => {
            const active = module.id === activeModule
            return (
              <button
                type="button"
                className={classNames(
                  'studio__nav-item',
                  active && 'studio__nav-item--active',
                )}
                key={module.id}
                onClick={() => onSelectModule(module.id)}
                aria-current={active ? 'page' : undefined}
              >
                <span className="studio__nav-icon" aria-hidden="true">
                  <Icon name={module.icon} size={15} />
                </span>
                <span className="studio__nav-text">
                  <strong>{module.label}</strong>
                  <small>{module.description}</small>
                </span>
              </button>
            )
          })}
        </nav>

        <section
          className="studio__content"
          aria-label={`${activeDefinition.label} module`}
        >
          <ActiveView key={activeModule} />
        </section>
      </div>
    </main>
  )
}
