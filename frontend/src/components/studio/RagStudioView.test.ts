import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import RagStudioView from './RagStudioView'

describe('RagStudioView', () => {
  it('renders the staged RAG workspace shell while loading', () => {
    const html = renderToStaticMarkup(createElement(RagStudioView))

    expect(html).toContain('RAG Studio')
    expect(html).toContain('Loading RAG configuration')
    // The shell itself must not crash before the overview arrives.
    expect(html).not.toContain('undefined')
  })
})
