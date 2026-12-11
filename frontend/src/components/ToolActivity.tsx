import { useState } from 'react'

import type { ToolCall } from '../api/types'
import { classNames, formatTime, humanizeTool, summarizeArgs, truncate } from '../lib/format'
import Icon from './Icon'
import type { IconName } from './Icon'
import StatusBadge from './StatusBadge'

function toolIcon(tool: string): IconName {
  if (tool.includes('knowledge') || tool.includes('search')) return 'book'
  if (tool.includes('ticket')) return 'ticket'
  if (tool.includes('vpn') || tool.includes('user')) return 'user'
  if (tool.includes('provision')) return 'shield'
  return 'wrench'
}

function toolState(tool: ToolCall): {
  label: string
  tone: 'success' | 'warning' | 'danger' | 'info' | 'neutral'
} {
  if (tool.blocked) return { label: 'Needs consent', tone: 'warning' }
  if (tool.duplicate) return { label: 'Already completed', tone: 'info' }
  if (tool.success === false) return { label: 'Failed', tone: 'danger' }
  if (tool.success === true) return { label: 'Completed', tone: 'success' }
  return { label: 'Recorded', tone: 'neutral' }
}

export default function ToolActivity({ tools }: { tools: ToolCall[] }) {
  const [expanded, setExpanded] = useState(false)
  if (!tools.length) return null

  const failures = tools.filter(
    (tool) => tool.success === false || tool.blocked,
  ).length
  const latest = tools[tools.length - 1]

  return (
    <section className={classNames('tools', expanded && 'tools--open')}>
      <button
        type="button"
        className="tools__toggle"
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        <span className="tools__glyph" aria-hidden="true">
          <Icon name="wrench" size={15} />
        </span>
        <span className="tools__summary">
          <span className="tools__title">Tool activity</span>
          <span className="tools__subtitle">
            {tools.length} {tools.length === 1 ? 'action' : 'actions'}
            {failures ? ` · ${failures} need attention` : ''}
            {latest ? ` · last: ${humanizeTool(latest.tool)}` : ''}
          </span>
        </span>
        <Icon
          name="chevron-down"
          size={16}
          className={classNames(
            'tools__chevron',
            expanded && 'tools__chevron--open',
          )}
        />
      </button>

      {expanded ? (
        <div className="tools__list">
          {tools.map((tool) => {
            const state = toolState(tool)
            const args = summarizeArgs(tool.args)
            return (
              <article className="tool-card" key={tool.id}>
                <div className="tool-card__icon" aria-hidden="true">
                  <Icon name={toolIcon(tool.tool)} size={16} />
                </div>
                <div className="tool-card__body">
                  <div className="tool-card__head">
                    <span className="tool-card__name">
                      {tool.label || humanizeTool(tool.tool)}
                    </span>
                    <StatusBadge tone={state.tone} dot>
                      {state.label}
                    </StatusBadge>
                  </div>
                  <div className="tool-card__meta">
                    <span>{humanizeTool(tool.tool)}</span>
                    {tool.timestamp ? (
                      <>
                        <span className="tool-card__sep" aria-hidden="true" />
                        <span>{formatTime(tool.timestamp)}</span>
                      </>
                    ) : null}
                  </div>
                  {args ? <p className="tool-card__args">{args}</p> : null}
                  {tool.result ? (
                    <details className="tool-card__result">
                      <summary>View result</summary>
                      <pre>{truncate(tool.result, 1800)}</pre>
                    </details>
                  ) : null}
                </div>
              </article>
            )
          })}
        </div>
      ) : null}
    </section>
  )
}
