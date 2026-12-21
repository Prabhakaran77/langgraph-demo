import { classNames } from '../../lib/format'
import type { ExecutionStatus } from '../../lib/execution'
import type { ExecutionEvent } from '../../lib/execution'
import type { StudioTraceDetail } from '../../api/studio'
import type { UiMessage } from '../../api/types'
import Icon from '../Icon'
import InspectorAgentConfig from './InspectorAgentConfig'
import InspectorKb from './InspectorKb'
import {
  InspectorChatTab,
  InspectorCostTab,
  InspectorMemoryTab,
  InspectorPromptTab,
  InspectorRetrievalTab,
  InspectorTraceTab,
  InspectorWorkflowTab,
} from './InspectorTrace'

export type InspectorTabId =
  | 'chat'
  | 'agent'
  | 'kb'
  | 'trace'
  | 'prompt'
  | 'retrieval'
  | 'workflow'
  | 'memory'
  | 'cost'

const TABS: Array<{ id: InspectorTabId; label: string }> = [
  { id: 'chat', label: 'Chat' },
  { id: 'agent', label: 'Agent' },
  { id: 'kb', label: 'Knowledge Base' },
  { id: 'trace', label: 'Execution Trace' },
  { id: 'prompt', label: 'Prompt' },
  { id: 'retrieval', label: 'Retrieval' },
  { id: 'workflow', label: 'Agent Workflow' },
  { id: 'memory', label: 'Memory' },
  { id: 'cost', label: 'Performance & Cost' },
]

export default function InspectorPanel({
  activeTab,
  onTabChange,
  events,
  trace,
  traceError,
  status,
  streaming,
  expanded,
  onToggleExpanded,
  onClose,
  sessionId,
  messages,
  inspectedMessageId,
  onInspectMessage,
}: {
  activeTab: InspectorTabId
  onTabChange: (tab: InspectorTabId) => void
  events: ExecutionEvent[]
  trace: StudioTraceDetail | null
  traceError: string
  status: ExecutionStatus
  streaming: boolean
  expanded: boolean
  onToggleExpanded: () => void
  onClose: () => void
  sessionId: string | null
  messages: UiMessage[]
  inspectedMessageId: string
  onInspectMessage: (messageId: string) => void
}) {
  const hasTrace = Boolean(trace)

  return (
    <aside
      className={classNames(
        'execution',
        'inspector',
        expanded && 'execution--expanded',
      )}
      aria-label="Agent Inspector"
    >
      <header className="execution__head inspector__head">
        <div>
          <p className="execution__eyebrow">Agent Inspector</p>
          <h2>{hasTrace ? 'Execution & runtime debug' : 'Runtime debug console'}</h2>
        </div>
        <div className="execution__head-actions">
          {streaming ? <span className="inspector__live">live</span> : null}
          <button
            type="button"
            className="execution__icon-button"
            onClick={onToggleExpanded}
            aria-label={expanded ? 'Collapse inspector' : 'Expand inspector'}
            title={expanded ? 'Collapse inspector' : 'Expand inspector'}
          >
            {expanded ? 'Collapse' : 'Expand'}
          </button>
          <button
            type="button"
            className="execution__icon-button"
            onClick={onClose}
            aria-label="Close inspector"
          >
            <Icon name="close" size={12} />
          </button>
        </div>
      </header>

      <nav className="inspector__tabs" aria-label="Inspector sections" role="tablist">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            className={classNames(
              'inspector__tab',
              activeTab === tab.id && 'is-active',
            )}
            onClick={() => onTabChange(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      <div className="inspector__body">
        {activeTab === 'chat' ? (
          <InspectorChatTab
            messages={messages}
            inspectedMessageId={inspectedMessageId}
            onInspectMessage={onInspectMessage}
            trace={trace}
            traceError={traceError}
          />
        ) : null}
        {activeTab === 'agent' ? <InspectorAgentConfig /> : null}
        {activeTab === 'kb' ? <InspectorKb /> : null}
        {activeTab === 'trace' ? (
          <InspectorTraceTab
            trace={trace}
            traceError={traceError}
            events={events}
            status={status}
            streaming={streaming}
          />
        ) : null}
        {activeTab === 'prompt' ? <InspectorPromptTab trace={trace} /> : null}
        {activeTab === 'retrieval' ? <InspectorRetrievalTab trace={trace} /> : null}
        {activeTab === 'workflow' ? <InspectorWorkflowTab trace={trace} /> : null}
        {activeTab === 'memory' ? (
          <InspectorMemoryTab sessionId={sessionId} trace={trace} />
        ) : null}
        {activeTab === 'cost' ? (
          <InspectorCostTab sessionId={sessionId} trace={trace} />
        ) : null}
      </div>
    </aside>
  )
}
