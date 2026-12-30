import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { PlaygroundDocument } from '../../api/playground'
import UploadedDocumentsList from './UploadedDocumentsList'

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

function document(
  overrides: Partial<PlaygroundDocument> = {},
): PlaygroundDocument {
  return {
    id: 'pg_doc_1',
    filename: 'hr-policy.pdf',
    title: 'Employee Leave Policy',
    source_type: 'pdf',
    status: 'indexed',
    error: '',
    size_bytes: 1536,
    checksum: 'checksum',
    version: 1,
    chunk_count: 3,
    chunk_strategy: 'recursive',
    chunk_size: 200,
    chunk_overlap: 40,
    embedding_model: 'fake-hash-v1',
    embedding_dimensions: 256,
    indexed: true,
    metadata: {},
    pipeline: [],
    synthetic: false,
    created_at: '2026-12-30T00:00:00Z',
    updated_at: '2026-12-30T00:00:00Z',
    ...overrides,
  }
}

describe('UploadedDocumentsList', () => {
  it('displays original filenames, type, size, status, count, and selection', () => {
    const html = renderToStaticMarkup(
      createElement(UploadedDocumentsList, {
        documents: [
          document(),
          document({
            id: 'pg_doc_2',
            filename: 'product-guide.md',
            title: 'Widget Cloud API',
            source_type: 'markdown',
            size_bytes: 2048,
            status: 'failed',
            error: 'Malformed document.',
          }),
        ],
        selectedIds: ['pg_doc_1'],
        onToggle: () => undefined,
        onClear: () => undefined,
        onReset: () => undefined,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Uploaded documents')
    expect(visible).toContain('2 uploaded')
    expect(visible).toContain('Clear Documents')
    expect(visible).toContain('Reset Demo')
    expect(visible).toContain('hr-policy.pdf')
    expect(visible).toContain('PDF · 1.5 KB')
    expect(visible).toContain('Uploaded')
    expect(visible).toContain('product-guide.md')
    expect(visible).toContain('Markdown · 2.0 KB')
    expect(visible).toContain('Failed')
    expect(visible).toContain('Malformed document.')
    expect(html).toContain('rerank-engineering__document--selected')
    expect(html).toContain('aria-label="Select hr-policy.pdf"')
    expect(html).toContain('aria-label="Select product-guide.md"')
    expect(visible).not.toContain('(anonymous)')
  })

  it('shows an uploading row while a file is being processed', () => {
    const html = renderToStaticMarkup(
      createElement(UploadedDocumentsList, {
        documents: [document()],
        selectedIds: ['pg_doc_1'],
        uploadingName: 'new-file.docx',
        onToggle: () => undefined,
        onClear: () => undefined,
        onReset: () => undefined,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('new-file.docx')
    expect(visible).toContain('Uploading')
    expect(visible).not.toContain('(anonymous)')
  })

  it('uses a meaningful fallback when filename metadata is missing', () => {
    const html = renderToStaticMarkup(
      createElement(UploadedDocumentsList, {
        documents: [
          document({ filename: '', title: '', metadata: {} }),
          document({
            id: 'pg_doc_2',
            filename: '',
            title: 'Unnamed Source Title',
            metadata: {},
          }),
        ],
        selectedIds: [],
        onToggle: () => undefined,
        onClear: () => undefined,
        onReset: () => undefined,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Unnamed document')
    expect(visible).toContain('Unnamed Source Title')
    expect(visible).not.toContain('(anonymous)')
  })

  it('renders an explicit empty state with zero uploaded documents', () => {
    const html = renderToStaticMarkup(
      createElement(UploadedDocumentsList, {
        documents: [],
        selectedIds: [],
        onToggle: () => undefined,
        onClear: () => undefined,
        onReset: () => undefined,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('0 uploaded')
    expect(visible).toContain(
      'No documents uploaded in this session. Sample documents will be used.',
    )
    expect(visible).toContain('Clear Documents')
    expect(visible).toContain('Reset Demo')
  })
})
