import { useMemo, useState } from 'react'
import type { KeyboardEvent } from 'react'

import { getStudioWorkflow } from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import { humanizeKey, layoutWorkflowGraph } from '../../lib/studio'
import {
  EmptyState,
  InlineError,
  KeyValueList,
  StudioPill,
  StudioViewHeader,
  UnavailableNotice,
} from './StudioUi'
import { useStudioResource } from './useStudioResource'

function nodeLabel(node: { id: string; name: string; is_entry: boolean; is_exit: boolean }): string {
  if (node.is_entry) return 'Start'
  if (node.is_exit) return 'End'
  return humanizeKey(node.name || node.id)
}

export default function WorkflowExplorerView() {
  const workflow = useStudioResource(() => getStudioWorkflow())
  const [selectedNodeId, setSelectedNodeId] = useState('')
  const data = workflow.data

  const layout = useMemo(
    () => layoutWorkflowGraph(data?.nodes ?? [], data?.edges ?? []),
    [data],
  )

  const nodes = data?.nodes ?? []
  const edges = data?.edges ?? []
  const nodeNames = new Map(nodes.map((node) => [node.id, nodeLabel(node)]))
  const selectedNode =
    nodes.find((node) => node.id === selectedNodeId) ?? null
  const selectedIncoming = selectedNode
    ? edges.filter((edge) => edge.target === selectedNode.id)
    : []
  const selectedOutgoing = selectedNode
    ? edges.filter((edge) => edge.source === selectedNode.id)
    : []
  const routes = data?.conditional_routes ?? []
  const schema = data?.state

  function selectNode(id: string): void {
    setSelectedNodeId(id)
  }

  function handleNodeKey(event: KeyboardEvent<SVGGElement>, id: string): void {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      selectNode(id)
    }
  }

  return (
    <div className="studio__view">
      <StudioViewHeader
        eyebrow="Follow the flow"
        title="Agent Workflow"
        description="See how a question moves through the agent. Click any step to inspect what comes before and after it."
        onRefresh={workflow.reload}
        busy={workflow.busy}
      />

      {workflow.error ? (
        <InlineError message={workflow.error} onRetry={workflow.reload} />
      ) : null}
      {workflow.busy && !data ? (
        <div className="studio__loading">
          <span className="spinner" aria-hidden="true" />
          Loading the workflow…
        </div>
      ) : null}

      {data && !data.available ? (
        <UnavailableNotice
          title="Workflow map unavailable"
          reason="The compiled agent graph is not available on this runtime."
        />
      ) : null}

      {data && data.available ? (
        <div className="learn-lab">
          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">1</span>
              <div>
                <h3>How a question flows</h3>
                <p>
                  Each box is a real step in the agent. Arrows show which step
                  runs next; dashed arrows are conditional branches.
                </p>
              </div>
            </header>
            {nodes.length ? (
              <div className="studio__graph-scroll">
                <svg
                  className="studio__graph"
                  width={layout.width}
                  height={layout.height}
                  viewBox={`0 0 ${layout.width} ${layout.height}`}
                  role="img"
                  aria-label="Agent workflow diagram"
                >
                  <defs>
                    <marker
                      id="studio-arrow"
                      viewBox="0 0 10 10"
                      refX="8"
                      refY="5"
                      markerWidth="7"
                      markerHeight="7"
                      orient="auto-start-reverse"
                    >
                      <path d="M 0 0 L 10 5 L 0 10 z" fill="currentColor" />
                    </marker>
                  </defs>
                  {layout.edges.map((edge, index) => (
                    <g
                      key={`${edge.source}-${edge.target}-${index}`}
                      className={classNames(
                        'studio__graph-edge',
                        edge.conditional && 'studio__graph-edge--conditional',
                      )}
                    >
                      <path d={edge.path} markerEnd="url(#studio-arrow)" />
                      {edge.label ? (
                        <text x={edge.labelX} y={edge.labelY} textAnchor="middle">
                          {truncate(edge.label, 24)}
                        </text>
                      ) : null}
                    </g>
                  ))}
                  {layout.nodes.map((node) => {
                    const source = nodes.find((item) => item.id === node.id)
                    const label = source ? nodeLabel(source) : humanizeKey(node.name)
                    return (
                      <g
                        key={node.id}
                        className={classNames(
                          'studio__graph-node',
                          selectedNodeId === node.id && 'studio__graph-node--selected',
                          node.is_entry && 'studio__graph-node--entry',
                          node.is_exit && 'studio__graph-node--exit',
                        )}
                        transform={`translate(${node.x} ${node.y})`}
                        role="button"
                        tabIndex={0}
                        aria-label={`Inspect step ${label}`}
                        onClick={() => selectNode(node.id)}
                        onKeyDown={(event) => handleNodeKey(event, node.id)}
                      >
                        <rect width={node.width} height={node.height} rx="12" />
                        <text
                          className="studio__graph-node-name"
                          x={node.width / 2}
                          y={24}
                          textAnchor="middle"
                        >
                          {truncate(label, 20)}
                        </text>
                        <text
                          className="studio__graph-node-type"
                          x={node.width / 2}
                          y={41}
                          textAnchor="middle"
                        >
                          {node.is_entry
                            ? 'Entry point'
                            : node.is_exit
                              ? 'Exit point'
                              : 'Agent step'}
                        </text>
                      </g>
                    )
                  })}
                </svg>
              </div>
            ) : (
              <EmptyState title="No workflow steps were returned." />
            )}
          </section>

          <div className="learn-grid learn-grid--two">
            <section className="learn-panel">
              <header className="learn-panel__head">
                <span className="learn-step-badge">2</span>
                <div>
                  <h3>Selected step</h3>
                  <p>Click a box in the map to see how it connects.</p>
                </div>
              </header>
              {selectedNode ? (
                <>
                  <div className="learn-result-head">
                    <div>
                      <p className="learn-kicker">Selected step</p>
                      <h4>{nodeLabel(selectedNode)}</h4>
                    </div>
                    <StudioPill
                      tone={
                        selectedNode.is_entry || selectedNode.is_exit
                          ? 'info'
                          : 'muted'
                      }
                    >
                      {selectedNode.is_entry
                        ? 'Start'
                        : selectedNode.is_exit
                          ? 'End'
                          : 'Step'}
                    </StudioPill>
                  </div>
                  <dl className="learn-facts">
                    <div>
                      <dt>Comes after</dt>
                      <dd>
                        {selectedIncoming.length ? (
                          <span className="studio__tags">
                            {selectedIncoming.map((edge) => (
                              <span
                                className="learn-chip"
                                key={`${edge.source}-${edge.target}`}
                              >
                                {nodeNames.get(edge.source) || humanizeKey(edge.source)}
                                {edge.label ? ` · ${edge.label}` : ''}
                              </span>
                            ))}
                          </span>
                        ) : (
                          'Nothing — this is where the run begins.'
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt>Goes to</dt>
                      <dd>
                        {selectedOutgoing.length ? (
                          <span className="studio__tags">
                            {selectedOutgoing.map((edge) => (
                              <span
                                className="learn-chip"
                                key={`${edge.source}-${edge.target}`}
                              >
                                {nodeNames.get(edge.target) || humanizeKey(edge.target)}
                                {edge.label ? ` · ${edge.label}` : ''}
                              </span>
                            ))}
                          </span>
                        ) : (
                          'Nothing — this is where the run ends.'
                        )}
                      </dd>
                    </div>
                  </dl>
                  <details className="studio__details">
                    <summary>Technical details for this step</summary>
                    <KeyValueList
                      data={{
                        id: selectedNode.id,
                        name: selectedNode.name,
                        type: selectedNode.type,
                        is_entry: selectedNode.is_entry,
                        is_exit: selectedNode.is_exit,
                        incoming: selectedIncoming.map((edge) => ({
                          source: edge.source,
                          target: edge.target,
                          label: edge.label || '',
                        })),
                        outgoing: selectedOutgoing.map((edge) => ({
                          source: edge.source,
                          target: edge.target,
                          label: edge.label || '',
                        })),
                      }}
                    />
                  </details>
                </>
              ) : (
                <EmptyState title="No step selected yet.">
                  Click a box in the workflow map above to follow its
                  connections.
                </EmptyState>
              )}
            </section>

            <section className="learn-panel">
              <header className="learn-panel__head">
                <span className="learn-step-badge">3</span>
                <div>
                  <h3>Branching decisions</h3>
                  <p>
                    Some steps can send the conversation down different paths.
                    These are the real branches in this workflow.
                  </p>
                </div>
              </header>
              {routes.length ? (
                <div className="studio__list">
                  {routes.map((entry) => (
                    <div className="studio__list-item" key={entry.source}>
                      <strong>
                        {nodeNames.get(entry.source) || humanizeKey(entry.source)}
                      </strong>
                      <div className="learn-chip-row">
                        {entry.routes.map((route) => (
                          <span
                            className="learn-chip learn-chip--info"
                            key={`${entry.source}-${route.target}-${route.label}`}
                          >
                            {route.label
                              ? `${route.label} → `
                              : 'Branch → '}
                            {nodeNames.get(route.target) ||
                              humanizeKey(route.target)}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="studio__muted">
                  This workflow moves straight through its steps without
                  conditional branches.
                </p>
              )}
              <details className="studio__details">
                <summary>Technical details: routes and runtime</summary>
                <p className="studio__muted">{data.note || ''}</p>
                <KeyValueList
                  data={{
                    node_count: data.node_count ?? nodes.length,
                    edge_count: data.edge_count ?? edges.length,
                    conditional_routes: routes,
                    runtime: data.runtime,
                    process_local: data.process_local ?? false,
                    note: data.note || '',
                  }}
                />
              </details>
            </section>
          </div>

          <section className="learn-panel">
            <header className="learn-panel__head">
              <span className="learn-step-badge">4</span>
              <div>
                <h3>What the agent remembers between steps</h3>
                <p>
                  The workflow shares a state schema while it runs. Only field
                  and channel names are shown — never live values.
                </p>
              </div>
            </header>
            {schema?.available ? (
              <details className="studio__details">
                <summary>
                  Technical details: state schema and channels
                </summary>
                <p className="studio__muted">{schema.note || ''}</p>
                <KeyValueList
                  data={{
                    field_count: schema.field_count ?? schema.fields.length,
                    channel_count:
                      schema.channel_count ?? schema.channels.length,
                    internal_channel_count:
                      schema.internal_channel_count ?? 0,
                    fields: schema.fields,
                    channels: schema.channels,
                  }}
                />
              </details>
            ) : (
              <UnavailableNotice reason="State schema details are not available for this workflow." />
            )}
          </section>
        </div>
      ) : null}
    </div>
  )
}
