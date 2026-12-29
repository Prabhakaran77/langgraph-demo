import type { ComponentType } from 'react'

import { STUDIO_MODULES } from '../../lib/studio'
import type { StudioModuleId } from '../../lib/studio'
import type { Theme } from '../../lib/theme'
import Icon from '../Icon'
import ThemeToggle from '../ThemeToggle'
import AnalyticsView from './AnalyticsView'
import DashboardView from './DashboardView'
import EvaluationLabView from './EvaluationLabView'
import InfrastructureView from './InfrastructureView'
import LlmExplorerView from './LlmExplorerView'
import {
  AgentEngineeringLabView,
  EvaluationOptimizationLabView,
  InfrastructurePerformanceLabView,
  LlmInternalsLabView,
  MemoryKnowledgeLabView,
  RagEngineeringLabView,
} from './LabWorkbench'
import MemoryExplorerView from './MemoryExplorerView'
import RagStudioView from './RagStudioView'
import SecurityView from './SecurityView'
import StudioNav from './StudioNav'
import ToolsExplorerView from './ToolsExplorerView'
import TracingView from './TracingView'
import WorkflowExplorerView from './WorkflowExplorerView'

const MODULE_VIEWS: Record<StudioModuleId, ComponentType> = {
  dashboard: DashboardView,
  'llm-internals': LlmInternalsLabView,
  'rag-engineering': RagEngineeringLabView,
  'agent-engineering': AgentEngineeringLabView,
  'evaluation-optimization': EvaluationOptimizationLabView,
  'memory-knowledge': MemoryKnowledgeLabView,
  'infrastructure-performance': InfrastructurePerformanceLabView,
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
  theme,
  onChangeTheme,
  navCollapsed,
  onToggleNav,
}: {
  activeModule: StudioModuleId
  onSelectModule: (module: StudioModuleId) => void
  onBackToChat: () => void
  onOpenSidebar: () => void
  theme: Theme
  onChangeTheme: (theme: Theme) => void
  navCollapsed: boolean
  onToggleNav: () => void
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
          <ThemeToggle theme={theme} onChange={onChangeTheme} />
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
        <StudioNav
          activeModule={activeModule}
          onSelectModule={onSelectModule}
          collapsed={navCollapsed}
          onToggleCollapsed={onToggleNav}
        />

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
