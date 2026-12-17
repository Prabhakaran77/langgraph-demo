import { useMemo, useState } from 'react'
import type { KeyboardEvent } from 'react'

import { getStudioWorkflow } from '../../api/studio'
import { classNames, truncate } from '../../lib/format'
import { layoutWorkflowGraph } from '../../lib/studio'
import { KeyValueList, StudioCard, StudioPill, StudioStat, StudioViewHeader, TagList, UnavailableNotice } from './StudioUi'
import { useStudioResource } from './useStudioResource'

export default function WorkflowExplorerView() {
  const workflow = useStudioResource(() => getStudioWorkflow())
  const [selectedNodeId, setSelectedNodeId] = useState('')
  const data = workflow.data

  const layout = useMemo(
    () =>
      layoutWorkflowGraph(
        data?.nodes ?? [],
        data?.edges ?? [],
      ),
    [data],
  )

  const nodes = data?.nodes ?? []
  const edges = data?.edges ?? []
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
        eyebrow="Module 02"
        title="Agent Workflow Explorer"
        description="Rendered from the compiled LangGraph runnable attached to this runtime. No topology is hardcoded in the UI."
        onRefresh={workflow.reload}
        busy={workflow.busy}
      />

      {workflow.error ? (
        <div className="studio__error" role="alert">{workflow.error}</div>
      ) : null}
      {workflow.busy && !data ? (
        <div className="studio__loading"><span className="spinner" aria-hidden="true" />Loading compiled graph…</div>
      ) : null}

      {data && !data.available ? (
        <>
          <UnavailableNotice
            title="Compiled graph inspection unavailable"
            reason={data.reason || 'The runtime agent does not expose graph inspection.'}
          />
          <StudioCard title="Runtime metadata">
            <KeyValueList data={data.runtime as unknown as Record<string, unknown>} />
          </StudioCard>
        </>
      ) : null}

      {data && data.available ? (
        <>
          <div className="studio__stats">
            <StudioStat label="Nodes" value={data.node_count ?? nodes.length} />
            <StudioStat label="Edges" value={data.edge_count ?? edges.length} />
            <StudioStat label="Conditional sources" value={routes.length} />
            <StudioStat label="State fields" value={schema?.field_count ?? schema?.fields.length ?? 0} />
            <StudioStat
              label="Checkpointed"
              value={
                <StudioPill tone={data.runtime.checkpointed ? 'ok' : 'warn'}>
                  {data.runtime.checkpointed ? 'Yes' : 'No'}
                </StudioPill>
              }
            />
            <StudioStat label="Model" value={data.runtime.model || '—'} />
          </div>

          <StudioCard
            title="Compiled graph"
            subtitle={`${layout.layers} layer(s) · click a node to inspect edges`}
            wide
          >
            {nodes.length ? (
              <div className="studio__graph-scroll">
                <svg
                  className="studio__graph"
                  width={layout.width}
                  height={layout.height}
                  viewBox={`0 0 ${layout.width} ${layout.height}`}
                  role="img"
                  aria-label="Compiled LangGraph node and edge diagram"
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
                  {layout.nodes.map((node) => (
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
                      aria-label={`Inspect node ${node.name}`}
                      onClick={() => selectNode(node.id)}
                      onKeyDown={(event) => handleNodeKey(event, node.id)}
                    >
                      <rect width={node.width} height={node.height} rx="12" />
                      <text className="studio__graph-node-name" x={node.width / 2} y={24} textAnchor="middle">
                        {truncate(node.name, 20)}
                      </text>
                      <text className="studio__graph-node-type" x={node.width / 2} y={41} textAnchor="middle">
                        {truncate(node.type, 23)}
                      </text>
                    </g>
                  ))}
                </svg>
              </div>
            ) : (
              <div className="studio__empty">
                <strong>No nodes returned by the compiled graph.</strong>
              </div>
            )}
            <p className="studio__muted">{data.note || data.process_local ? 'Rendered from this process.' : ''}</p>
          </StudioCard>

          <div className="studio__grid studio__grid--two">
            <StudioCard title="Selected node" subtitle="Id, type and connected edges">
              {selectedNode ? (
                <dl className="studio__kv">
                  <div className="studio__kv-row"><dt>Name</dt><dd>{selectedNode.name}</dd></div>
                  <div className="studio__kv-row"><dt>Id</dt><dd><code>{selectedNode.id}</code></dd></div>
                  <div className="studio__kv-row"><dt>Type</dt><dd>{selectedNode.type}</dd></div>
                  <div className="studio__kv-row">
                    <dt>Flags</dt>
                    <dd>
                      {selectedNode.is_entry ? <StudioPill tone="info">entry</StudioPill> : null}
                      {selectedNode.is_exit ? <StudioPill tone="info">exit</StudioPill> : null}
                      {!selectedNode.is_entry && !selectedNode.is_exit ? <span className="studio__muted">node</span> : null}
                    </dd>
                  </div>
                  <div className="studio__kv-row">
                    <dt>Incoming</dt>
                    <dd>
                      {selectedIncoming.length
                        ? selectedIncoming.map((edge) => (
                            <span key={`${edge.source}-${edge.target}`} className="studio__tag">
                              {edge.source}{edge.label ? ` (${edge.label})` : ''}
                            </span>
                          ))
                        : 'None'}
                    </dd>
                  </div>
                  <div className="studio__kv-row">
                    <dt>Outgoing</dt>
                    <dd>
                      {selectedOutgoing.length
                        ? selectedOutgoing.map((edge) => (
                            <span key={`${edge.source}-${edge.target}`} className="studio__tag">
                              {edge.target}{edge.label ? ` (${edge.label})` : ''}
                            </span>
                          ))
                        : 'None'}
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="studio__muted">Select a node in the graph to inspect its edges.</p>
              )}
            </StudioCard>

            <StudioCard title="Conditional routes" subtitle="From compiled branch targets">
              {routes.length ? (
                <div className="studio__list">
                  {routes.map((entry) => (
                    <div className="studio__list-item" key={entry.source}>
                      <strong>{entry.source}</strong>
                      <div className="studio__tags">
                        {entry.routes.map((route) => (
                          <StudioPill tone="info" key={`${entry.source}-${route.target}-${route.label}`}>
                            {route.target}{route.label ? ` · ${route.label}` : ''}
                          </StudioPill>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="studio__muted">No conditional routes reported.</p>
              )}
            </StudioCard>
          </div>

          <StudioCard
            title="State schema and channels"
            subtitle="Field and channel names only; no runtime values are returned."
            wide
          >
            {schema?.available ? (
              <>
                <div className="studio__stats">
                  <StudioStat label="Fields" value={schema.field_count ?? schema.fields.length} />
                  <StudioStat label="Channels" value={schema.channel_count ?? schema.channels.length} />
                  <StudioStat label="Internal channels hidden" value={schema.internal_channel_count ?? 0} />
                </div>
                <div className="studio__grid studio__grid--two">
                  <div>
                    <h4 className="studio__subhead">State fields</h4>
                    <div className="studio__table studio__table--fields">
                      {schema.fields.map((field) => (
                        <div className="studio__row studio__row--fields" key={field.name}>
                          <code>{field.name}</code>
                          <span>{field.type || 'unknown'}</span>
                          <span className="studio__muted">{field.title || ''}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div>
                    <h4 className="studio__subhead">Channels</h4>
                    <TagList values={schema.channels} emptyLabel="No channels exposed." />
                  </div>
                </div>
              </>
            ) : (
              <UnavailableNotice reason="State schema was not available from the compiled graph." />
            )}
          </StudioCard>
        </>
      ) : null}
    </div>
  )
}
