import type { ComponentType } from 'react'

import { getStudioOverview } from '../../api/studio'
import type { StudioOverviewCapability } from '../../api/studio'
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
import {
  InlineError,
  StudioPill,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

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

function capabilityHint(id: StudioModuleId, capability: StudioOverviewCapability): string {
  const record = capability as Record<string, unknown>
  const count = (key: string): number | null =>
    typeof record[key] === 'number' ? (record[key] as number) : null
  if (!capability.available && capability.reason) return String(capability.reason)
  switch (id) {
    case 'rag': {
      const docs = count('corpus_document_count')
      const uploads = count('upload_count')
      return `${docs ?? 0} docs · ${uploads ?? 0} uploads`
    }
    case 'workflow': {
      const nodes = count('node_count')
      const edges = count('edge_count')
      return `${nodes ?? 0} nodes · ${edges ?? 0} edges`
    }
    case 'tools':
      return `${count('tool_count') ?? 0} tools`
    case 'llm':
      return `${count('provider_count') ?? 0} providers`
    case 'memory':
      return `${count('session_count') ?? 0} sessions`
    case 'security':
      return capability.is_admin ? 'admin governance' : 'caller policy'
    case 'evaluation':
      return record.datasets_available ? 'datasets present' : 'no datasets'
    case 'tracing':
      return `${count('trace_count') ?? 0} traces`
    case 'infrastructure':
      return 'runtime + artifacts'
    case 'analytics':
      return 'trace metrics'
  }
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
  const overview = useStudioResource(() => getStudioOverview())
  const overviewData = overview.data
  const activeDefinition =
    STUDIO_MODULES.find((module) => module.id === activeModule) ?? STUDIO_MODULES[0]
  const ActiveView = MODULE_VIEWS[activeModule]

  return (
    <main className="studio" aria-label="AI Agent Studio">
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
            <p className="studio__eyebrow">NEXUS · additive workspace</p>
            <h1>AI Agent Studio</h1>
          </div>
        </div>
        <div className="studio__shell-actions">
          <button
            type="button"
            className="studio__button studio__button--ghost"
            onClick={overview.reload}
            disabled={overview.busy}
          >
            <span
              className={classNames(
                'studio__refresh-icon',
                overview.busy && 'studio__spin',
              )}
            >
              <Icon name="refresh" size={14} />
            </span>
            Refresh overview
          </button>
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

      <section className="studio__overview" aria-label="Studio overview">
        {overview.error ? (
          <InlineError message={overview.error} onRetry={overview.reload} />
        ) : null}
        {overview.busy && !overviewData ? (
          <div className="studio__loading studio__loading--compact">
            <span className="spinner" aria-hidden="true" />
            Loading runtime overview…
          </div>
        ) : null}
        {overviewData && !overviewData.available ? (
          <UnavailableNotice
            title="Studio overview unavailable"
            reason="The runtime overview endpoint returned an unavailable state."
          />
        ) : null}
        {overviewData?.available ? (
          <>
            <div className="studio__overview-meta">
              <span>
                Model <strong>{overviewData.model || '—'}</strong>
              </span>
              <span>
                Environment <strong>{overviewData.environment || '—'}</strong>
              </span>
              <StudioPill tone={overviewData.is_admin ? 'ok' : 'info'}>
                {overviewData.is_admin ? 'Administrator' : 'Authenticated caller'}
              </StudioPill>
              <StudioPill tone={overviewData.process_local ? 'warn' : 'ok'}>
                {overviewData.process_local ? 'Process-local evidence' : 'Durable evidence'}
              </StudioPill>
              <span className="studio__overview-note">{overviewData.note}</span>
            </div>
            <div className="studio__capabilities" aria-label="Capability summary">
              {STUDIO_MODULES.map((module) => {
                const capability = overviewData.capabilities[module.id]
                if (!capability) return null
                return (
                  <button
                    type="button"
                    className={classNames(
                      'studio__capability',
                      module.id === activeModule && 'studio__capability--active',
                    )}
                    key={module.id}
                    onClick={() => onSelectModule(module.id)}
                    title={capabilityHint(module.id, capability)}
                  >
                    <span
                      className={classNames(
                        'studio__capability-dot',
                        capability.available
                          ? 'studio__capability-dot--ok'
                          : 'studio__capability-dot--warn',
                      )}
                      aria-hidden="true"
                    />
                    <span className="studio__capability-label">{module.label}</span>
                    <small>{capabilityHint(module.id, capability)}</small>
                  </button>
                )
              })}
            </div>
          </>
        ) : null}
      </section>

      <div className="studio__shell-body">
        <nav className="studio__nav" aria-label="AI Agent Studio modules">
          {STUDIO_MODULES.map((module, index) => {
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
                  <strong>
                    <span className="studio__nav-index">
                      {String(index + 1).padStart(2, '0')}
                    </span>
                    {module.label}
                  </strong>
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
