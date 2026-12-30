import { describe, expect, it } from 'vitest'

import {
  STUDIO_MODULE_ORDER,
  STUDIO_MODULES,
  WORKFLOW_COLUMN_GAP,
  WORKFLOW_NODE_HEIGHT,
  WORKFLOW_NODE_WIDTH,
  WORKFLOW_PADDING,
  WORKFLOW_ROW_GAP,
  asRecord,
  chunkBoundaryGeometry,
  formatBytes,
  formatCostUsd,
  formatDateTime,
  formatMs,
  formatNumber,
  formatPercent,
  formatTokens,
  humanizeKey,
  layoutWorkflowGraph,
  resolveChunkParameter,
  sharedChunkDefault,
  toneForStatus,
  valueText,
} from './studio'

describe('STUDIO_MODULES', () => {
  it('keeps the fixed sidebar order with RAG Studio first and Reranking second', () => {
    const ids = STUDIO_MODULES.map((module) => module.id)

    expect(ids).toEqual([
      'rag',
      'rag-engineering',
      'query-transformation',
      'rag-evaluation',
      'dashboard',
      'llm-internals',
      'agent-engineering',
      'evaluation-optimization',
      'memory-knowledge',
      'infrastructure-performance',
      'workflow',
      'tools',
      'llm',
      'memory',
      'security',
      'evaluation',
      'tracing',
      'infrastructure',
      'analytics',
    ])
    expect(STUDIO_MODULE_ORDER).toEqual(ids)
    expect(new Set(ids).size).toBe(19)
    expect(ids[0]).toBe('rag')
    expect(ids[1]).toBe('rag-engineering')
    expect(ids[2]).toBe('query-transformation')
    expect(ids[3]).toBe('rag-evaluation')
    expect(STUDIO_MODULES[0].label).toBe('RAG Studio')
    expect(STUDIO_MODULES[1].label).toBe('Reranking')
    expect(STUDIO_MODULES[2].label).toBe('Query Transformation Playground')
    expect(STUDIO_MODULES[3].label).toBe('RAG Evaluation')
    for (const module of STUDIO_MODULES) {
      expect(module.label.length).toBeGreaterThan(0)
      expect(module.description.length).toBeGreaterThan(0)
      expect(module.icon.length).toBeGreaterThan(0)
    }
  })
})

describe('value helpers', () => {
  it('asRecord only accepts plain objects', () => {
    expect(asRecord({ a: 1 })).toEqual({ a: 1 })
    expect(asRecord([1, 2])).toEqual({})
    expect(asRecord(null)).toEqual({})
    expect(asRecord('text')).toEqual({})
  })

  it('valueText renders primitives and serializes objects', () => {
    expect(valueText(null)).toBe('—')
    expect(valueText(undefined, 'n/a')).toBe('n/a')
    expect(valueText('')).toBe('—')
    expect(valueText('ready')).toBe('ready')
    expect(valueText(0)).toBe('0')
    expect(valueText(Number.NaN)).toBe('—')
    expect(valueText(true)).toBe('Yes')
    expect(valueText(false)).toBe('No')
    expect(valueText({ a: 1 })).toBe('{"a":1}')
  })

  it('humanizeKey turns snake and kebab keys into words', () => {
    expect(humanizeKey('node_count')).toBe('Node Count')
    expect(humanizeKey('p95-ms')).toBe('P95 Ms')
  })
})

describe('formatters', () => {
  it('formats numbers and rejects non-finite values', () => {
    expect(formatNumber(12.345, 1)).toBe('12.3')
    expect(formatNumber('12')).toBe('—')
    expect(formatNumber(Number.POSITIVE_INFINITY)).toBe('—')
  })

  it('formats latencies in ms and seconds', () => {
    expect(formatMs(0.5)).toBe('0.50 ms')
    expect(formatMs(12.4)).toBe('12 ms')
    expect(formatMs(1500)).toBe('1.50 s')
    expect(formatMs(-1)).toBe('—')
    expect(formatMs(undefined)).toBe('—')
  })

  it('formats percentages and bytes', () => {
    expect(formatPercent(0.1234, 1)).toBe('12.3%')
    expect(formatPercent(1)).toBe('100%')
    expect(formatPercent('x')).toBe('—')
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(2048)).toBe('2.0 KB')
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.00 MB')
    expect(formatBytes(-1)).toBe('—')
  })

  it('formats costs and tokens without inventing values', () => {
    expect(formatCostUsd(0)).toBe('$0.00')
    expect(formatCostUsd(0.0025)).toBe('$0.0025')
    expect(formatCostUsd(1.5)).toBe('$1.50')
    expect(formatCostUsd(null)).toBe('—')
    expect(formatTokens(5)).toBe('5')
    expect(formatTokens('lots')).toBe('—')
  })

  it('formats dates and passes invalid strings through', () => {
    expect(formatDateTime('')).toBe('—')
    expect(formatDateTime(null)).toBe('—')
    expect(formatDateTime('not-a-date')).toBe('not-a-date')
    expect(formatDateTime('2026-12-18T10:30:00Z')).not.toBe('—')
  })
})

describe('toneForStatus', () => {
  it('maps success, warning, danger, info, and unknown statuses', () => {
    expect(toneForStatus('success')).toBe('ok')
    expect(toneForStatus(' VERIFIED ')).toBe('ok')
    expect(toneForStatus('awaiting_approval')).toBe('warn')
    expect(toneForStatus('busy')).toBe('warn')
    expect(toneForStatus('error')).toBe('danger')
    expect(toneForStatus('blocked')).toBe('danger')
    expect(toneForStatus('low')).toBe('info')
    expect(toneForStatus('mystery')).toBe('muted')
    expect(toneForStatus(undefined)).toBe('muted')
  })
})

describe('layoutWorkflowGraph', () => {
  it('lays out a linear graph in layers', () => {
    const layout = layoutWorkflowGraph(
      [
        { id: 'start', is_entry: true },
        { id: 'planner' },
        { id: 'executor' },
        { id: 'end', is_exit: true },
      ],
      [
        { source: 'start', target: 'planner' },
        { source: 'planner', target: 'executor' },
        { source: 'executor', target: 'end' },
      ],
    )

    expect(layout.layers).toBe(4)
    expect(layout.nodes.map((node) => node.layer)).toEqual([0, 1, 2, 3])
    expect(layout.edges).toHaveLength(3)
    const start = layout.nodes[0]
    expect(start.x).toBe(WORKFLOW_PADDING)
    expect(start.y).toBe(WORKFLOW_PADDING)
    expect(start.width).toBe(WORKFLOW_NODE_WIDTH)
    expect(start.height).toBe(WORKFLOW_NODE_HEIGHT)
    expect(layout.nodes[1].x).toBe(
      WORKFLOW_PADDING + WORKFLOW_NODE_WIDTH + WORKFLOW_COLUMN_GAP,
    )
    expect(layout.width).toBeGreaterThanOrEqual(320)
    expect(layout.height).toBeGreaterThanOrEqual(180)
  })

  it('stacks sibling nodes in the same layer by input order', () => {
    const layout = layoutWorkflowGraph(
      [{ id: 'a', is_entry: true }, { id: 'b' }, { id: 'c' }],
      [
        { source: 'a', target: 'b' },
        { source: 'a', target: 'c' },
      ],
    )

    const b = layout.nodes.find((node) => node.id === 'b')
    const c = layout.nodes.find((node) => node.id === 'c')
    expect(b?.layer).toBe(1)
    expect(c?.layer).toBe(1)
    expect(b?.row).toBe(0)
    expect(c?.row).toBe(1)
    expect(c?.y).toBe(WORKFLOW_PADDING + WORKFLOW_NODE_HEIGHT + WORKFLOW_ROW_GAP)
  })

  it('handles cycles without looping forever', () => {
    const layout = layoutWorkflowGraph(
      [{ id: 'a', is_entry: true }, { id: 'b' }],
      [
        { source: 'a', target: 'b' },
        { source: 'b', target: 'a', conditional: true, label: 'retry' },
      ],
    )

    expect(layout.nodes).toHaveLength(2)
    expect(layout.edges).toHaveLength(2)
    const back = layout.edges.find(
      (edge) => edge.source === 'b' && edge.target === 'a',
    )
    expect(back?.conditional).toBe(true)
    expect(back?.label).toBe('retry')
    // The backwards edge bows below the forward edge.
    expect(back?.labelY).toBeGreaterThan(layout.nodes[0].y)
  })

  it('places disconnected nodes in the first layer and drops dangling edges', () => {
    const layout = layoutWorkflowGraph(
      [{ id: 'a' }, { id: 'b' }, { id: 'island' }],
      [
        { source: 'a', target: 'b' },
        { source: 'a', target: 'ghost' },
        { source: 'phantom', target: 'b' },
      ],
    )

    expect(layout.edges).toHaveLength(1)
    const island = layout.nodes.find((node) => node.id === 'island')
    expect(island?.layer).toBe(0)
  })

  it('returns a stable empty layout', () => {
    const layout = layoutWorkflowGraph([], [])

    expect(layout.nodes).toEqual([])
    expect(layout.edges).toEqual([])
    expect(layout.layers).toBe(1)
    expect(layout.width).toBe(320)
    expect(layout.height).toBe(180)
  })
})

describe('chunking playground helpers', () => {
  it('resolves custom, default, and missing chunk parameters', () => {
    expect(resolveChunkParameter('400', 1200)).toEqual({
      value: 400,
      source: 'custom',
    })
    expect(resolveChunkParameter('   ', 1200)).toEqual({
      value: 1200,
      source: 'default',
    })
    expect(resolveChunkParameter('', null)).toEqual({
      value: null,
      source: 'none',
    })
    expect(resolveChunkParameter('not-a-number', 1200)).toEqual({
      value: null,
      source: 'none',
    })
    // Zero is a real value, not "empty".
    expect(resolveChunkParameter('0', 1200)).toEqual({
      value: 0,
      source: 'custom',
    })
  })

  it('only shares a default when every selected strategy agrees', () => {
    expect(sharedChunkDefault([1200, 1200, null])).toBe(1200)
    expect(sharedChunkDefault([1200, 1600])).toBeNull()
    expect(sharedChunkDefault([null, null])).toBeNull()
    expect(sharedChunkDefault([])).toBeNull()
  })

  it('maps chunk ranges onto a shared boundary axis', () => {
    expect(chunkBoundaryGeometry(0, 400, 0, 1000)).toEqual({
      left: 0,
      width: 40,
      overlapWidth: 0,
    })
    expect(chunkBoundaryGeometry(500, 700, 40, 1000)).toEqual({
      left: 50,
      width: 20,
      overlapWidth: 20,
    })
    // Degenerate inputs stay finite and inside the axis.
    expect(chunkBoundaryGeometry(10, 10, 10, 0)).toEqual({
      left: 100,
      width: 100,
      overlapWidth: 100,
    })
  })
})
