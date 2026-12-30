import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import StudioShell from './StudioShell'
import RagEngineeringRerankDemo from './RagEngineeringRerankDemo'
import { RagEngineeringLabView, RagEngineeringFullLabView } from './LabWorkbench'

function visibleText(html: string): string {
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/&nbsp;/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

describe('RagEngineeringRerankDemo', () => {
  it('renders only the two-step reranking workflow', () => {
    const html = renderToStaticMarkup(createElement(RagEngineeringRerankDemo))
    const visible = visibleText(html)

    expect(visible).toContain('Reranking')
    expect(visible).not.toContain('RAG Engineering')
    expect(visible).toContain('Reranking Demo')
    expect(visible).toContain(
      'Reranking reorders retrieved documents based on their relevance to your query.',
    )
    expect(
      html.match(/Reranking reorders retrieved documents/g) ?? [],
    ).toHaveLength(1)

    expect(visible).toContain('Configure')
    expect(visible).toContain('Search query')
    expect(visible).toContain('Reranking strategy')
    expect(visible).toContain('Lexical')
    expect(visible).toContain('Cross-Encoder')
    expect(visible).toContain('LLM')
    expect(visible).toContain('Uses keyword and text overlap to estimate query-document relevance.')
    expect(visible).toContain('How it works')
    expect(visible).toContain('No external model required.')
    expect(visible).toContain('Ready')
    expect(visible).toContain('Simulate Poor Initial Ranking')
    expect(visible).toContain(
      'Intentionally disrupt the initial result order to demonstrate how reranking improves relevance.',
    )
    expect(html).toContain('id="rerank-engineering-simulate"')
    expect(html).not.toContain('checked=""')
    expect(visible).toContain('Select documents (optional)')
    expect(visible).toContain('Using sample documents.')
    const uploadRow = html.match(
      /<div class="rerank-engineering__upload-row">(.*?)<\/div>/s,
    )
    expect(uploadRow).not.toBeNull()
    expect(uploadRow?.[1]).toContain('id="rerank-engineering-upload"')
    expect(uploadRow?.[1]).toContain('type="file"')
    expect(uploadRow?.[1]).toContain('Upload Files')
    expect(html).toContain(
      'class="studio__button rerank-engineering__upload-button" disabled="">Upload Files</button>',
    )
    expect(html.indexOf('rerank-engineering__upload-row')).toBeLessThan(
      html.indexOf('aria-label="Selected files"'),
    )
    expect(html.indexOf('aria-label="Selected files"')).toBeLessThan(
      html.indexOf('aria-label="Uploaded documents"'),
    )
    expect(visible).toContain('Selected files')
    expect(visible).toContain('Upload Files')
    expect(visible).toContain('Uploaded documents')
    expect(visible).toContain('0 uploaded')
    expect(visible).toContain('Clear Documents')
    expect(visible).toContain('Reset Demo')
    expect(visible).not.toContain('(anonymous)')
    expect(visible).toContain('Search')
    expect(visible).not.toContain('Run Reranking')
    expect(visible).not.toContain('Initial Retrieval Results')
    expect(visible).not.toContain('After Reranking')
    expect(visible).not.toContain('Results Comparison')

    expect(html).toContain('id="rerank-engineering-query"')
    expect(html).toContain('id="rerank-engineering-strategy"')
    expect(html).toContain('id="rerank-engineering-upload"')
    expect(html).toContain('accept=".pdf,.docx,.txt,.md,.markdown,.html,.htm"')
    expect(html).toContain('value="If sync stops what should I do?"')
    expect(html).toContain(
      '<option value="lexical" selected="">Lexical Reranking</option>',
    )
    expect(html).toContain(
      '<option value="cross_encoder">Cross-Encoder Reranking</option>',
    )
    expect(html).toContain('<option value="llm">LLM Reranking</option>')
  })

  it('omits the general RAG Engineering workshop sections from the demo', () => {
    const visible = visibleText(
      renderToStaticMarkup(createElement(RagEngineeringRerankDemo)),
    )
    for (const removed of [
      'Learning objectives',
      'Evidence guide',
      'Core concepts',
      'Chunking strategy',
      'Compare all chunking strategies',
      'Evaluation dataset',
      'Recall@K',
      'Experiment workflow',
      'Evidence ledger',
      'Execution trace',
      'Save experiment',
      'Raw result envelope',
      'Presets',
      'Advanced options',
      'fallback_used',
      'candidate_count',
    ]) {
      expect(visible).not.toContain(removed)
    }
    for (const removedStep of [
      'Learn',
      'Execute',
      'Visualize',
      'Evaluate',
      'Debug',
      'Save',
    ]) {
      expect(visible).not.toContain(removedStep)
    }
  })

  it('keeps the focused view active and the full workshop reachable by name', () => {
    expect(visibleText(renderToStaticMarkup(createElement(RagEngineeringLabView)))).toContain(
      'Reranking Demo',
    )
    expect(
      visibleText(renderToStaticMarkup(createElement(RagEngineeringFullLabView))),
    ).toContain('Loading lab configuration and recent runs')
  })

  it('renders in both light and dark themes', () => {
    for (const theme of ['light', 'dark'] as const) {
      const html = renderToStaticMarkup(
        createElement(StudioShell, {
          activeModule: 'rag-engineering',
          onSelectModule: () => undefined,
          onBackToChat: () => undefined,
          onOpenSidebar: () => undefined,
          theme,
          onChangeTheme: () => undefined,
          navCollapsed: false,
          onToggleNav: () => undefined,
        }),
      )
      const visible = visibleText(html)
      expect(visible).toContain('Reranking Demo')
      expect(visible).toContain('Search')
      expect(visible).toContain('Simulate Poor Initial Ranking')
      expect(visible).toContain(
        'Reranking reorders retrieved documents based on their relevance to your query.',
      )
      expect(visible).not.toMatch(/vpn/i)
    }
  })
})
