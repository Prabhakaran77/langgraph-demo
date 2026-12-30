import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import SessionDocumentUpload from './SessionDocumentUpload'

function visibleText(html: string): string {
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/\s+/g, ' ')
    .trim()
}

describe('SessionDocumentUpload', () => {
  it('renders a session-scoped upload area with an explicit empty state', () => {
    const html = renderToStaticMarkup(
      createElement(SessionDocumentUpload, {
        moduleId: 'rag-evaluation',
        title: 'RAG Evaluation documents',
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('RAG Evaluation documents')
    expect(visible).toContain('0 documents in this session')
    expect(visible).toContain('Upload documents')
    expect(visible).toContain('Upload Files')
    expect(visible).toContain('Clear Documents')
    expect(visible).toContain('No documents uploaded in this session.')
    expect(
      visible).toContain('continue without upload to use the built-in sample/demo mode.')
    expect(html).toContain('id="session-docs-rag-evaluation"')
    expect(html).toContain('accept=".pdf,.docx,.txt,.md,.markdown,.html,.htm"')
    expect(html).toContain('disabled=""')
  })
})
