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

  it('keeps Playground RAG Engineering mapped to the LabWorkbench separately', () => {
    const html = renderShell('rag-engineering')
    expect(html).toContain('AI Engineering Lab')
    expect(html).toContain('Loading lab configuration and recent runs')
    expect(html).not.toContain('Loading RAG configuration')
  })
})
