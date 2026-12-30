import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { StudioModuleId } from '../../lib/studio'
import StudioShell from './StudioShell'

function renderShell(activeModule: StudioModuleId): string {
  return renderToStaticMarkup(
    createElement(StudioShell, {
      activeModule,
      onSelectModule: () => undefined,
      onBackToChat: () => undefined,
      onOpenSidebar: () => undefined,
      theme: 'light',
      onChangeTheme: () => undefined,
      navCollapsed: false,
      onToggleNav: () => undefined,
    }),
  )
}

describe('StudioShell RAG module mapping', () => {
  it('opens the original RAG Studio view for the rag navigation entry', () => {
    const html = renderShell('rag')
    expect(html).toContain('RAG Studio')
    expect(html).toContain('Loading RAG configuration')
    expect(html).not.toContain('Loading lab configuration and recent runs')
  })

  it('keeps RAG Engineering mapped to the focused Reranking Demo separately', () => {
    const html = renderShell('rag-engineering')
    expect(html).toContain('Reranking Demo')
    expect(html).toContain(
      'Reranking reorders retrieved documents based on their relevance to your query.',
    )
    expect(html).toContain('Simulate Poor Initial Ranking')
    expect(html).toContain('Search')
    expect(html).not.toContain('After Reranking')
    expect(html).not.toContain('Loading RAG configuration')
    expect(html).not.toContain('Loading lab configuration and recent runs')
  })
})
