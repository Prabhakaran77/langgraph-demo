import type { ComponentType } from 'react'

import { STUDIO_MODULES } from '../../lib/studio'
import type { StudioModuleId } from '../../lib/studio'
import type { Theme } from '../../lib/theme'
import Icon from '../Icon'
import ThemeToggle from '../ThemeToggle'
import DashboardView from './DashboardView'
import {
  AgentEngineeringLabView,
  AgentWorkflowModuleView,
  CostPerformanceModuleView,
  EvaluationLabModuleView,
  EvaluationOptimizationLabView,
  ExecutionTracingModuleView,
  InfrastructureModuleView,
  InfrastructurePerformanceLabView,
  LlmExplorerModuleView,
  LlmInternalsLabView,
  MemoryKnowledgeLabView,
  MemoryStateModuleView,
  RagEngineeringLabView,
  SecurityGuardrailsModuleView,
  ToolsExplorerModuleView,
} from './LabWorkbench'
import QueryTransformationPlayground from './QueryTransformationPlayground'
import RagEvaluationPlayground from './RagEvaluationPlayground'
import RagStudioView from './RagStudioView'
import StudioNav from './StudioNav'

const MODULE_VIEWS: Record<StudioModuleId, ComponentType> = {
  dashboard: DashboardView,
  'llm-internals': LlmInternalsLabView,
  'rag-engineering': RagEngineeringLabView,
  'agent-engineering': AgentEngineeringLabView,
  'evaluation-optimization': EvaluationOptimizationLabView,
  'memory-knowledge': MemoryKnowledgeLabView,
  'infrastructure-performance': InfrastructurePerformanceLabView,
  rag: RagStudioView,
  workflow: AgentWorkflowModuleView,
  tools: ToolsExplorerModuleView,
  llm: LlmExplorerModuleView,
  memory: MemoryStateModuleView,
  security: SecurityGuardrailsModuleView,
  evaluation: EvaluationLabModuleView,
  tracing: ExecutionTracingModuleView,
  infrastructure: InfrastructureModuleView,
  analytics: CostPerformanceModuleView,
  'query-transformation': QueryTransformationPlayground,
  'rag-evaluation': RagEvaluationPlayground,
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
