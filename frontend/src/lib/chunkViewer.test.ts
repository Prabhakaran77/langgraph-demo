import { describe, expect, it } from 'vitest'

import { inspectorDocumentFileUrl } from '../api/studio'
import type {
  StudioChunkDetailResponse,
  StudioCleaningOption,
  StudioCleaningPreview,
} from '../api/studio'
import {
  canApplyCleaning,
  cleaningChangeSummary,
  defaultCleaningSelection,
  downloadText,
  resolveChunkView,
  toggleExpandedChunk,
} from './chunkViewer'

const RAW = 'Line one\n\n  indented\tline two\n' + 'x'.repeat(200_000)

const detail = {
  views: {
    raw: RAW,
    formatted: {
      available: true,
      text: 'Line one\n\nindented line two',
      inferred: ['Joined 1 wrapped line(s) into paragraphs.'],
      note: 'Presentation only.',
    },
    markdown: {
      available: false,
      text: '',
      inferred: [],
      note: 'Markdown view unavailable; raw text is intact.',
    },
    json: { chunk_id: 'chunk-1', content: RAW, metadata: { page: 2 } },
    note: 'Derived views never replace raw.',
  },
} as unknown as Pick<StudioChunkDetailResponse, 'views'>

const options: StudioCleaningOption[] = [
  {
    id: 'normalize_whitespace',
    label: 'Normalize whitespace',
    description: '',
    default: true,
    risk: 'safe',
  },
  {
    id: 'repair_mojibake',
    label: 'Repair mojibake',
    description: '',
    default: false,
    risk: 'review',
  },
]

const preview: StudioCleaningPreview = {
  available: true,
  original: 'a  b',
  proposed: 'a b',
  options: ['normalize_whitespace'],
  option_catalog: options,
  changes: [
    {
      code: 'normalize_whitespace',
      label: 'Normalize whitespace',
      risk: 'safe',
      count: 1,
      detail: 'Collapsed spaces.',
    },
  ],
  stats: {
    chars_before: 4,
    chars_after: 3,
    lines_before: 1,
    lines_after: 1,
    removed_chars: 1,
    changed: true,
  },
  note: 'Preview only.',
}

describe('chunk viewer helpers', () => {
  it('returns raw text exactly, without formatting or truncation', () => {
    const view = resolveChunkView(detail, 'raw')
    expect(view.text).toBe(RAW)
    expect(view.text.length).toBe(RAW.length)
    expect(view.available).toBe(true)
  })

  it('resolves formatted and markdown views with their inference notes', () => {
    const formatted = resolveChunkView(detail, 'formatted')
    expect(formatted.available).toBe(true)
    expect(formatted.text).toContain('indented line two')
    expect(formatted.inferred).toHaveLength(1)
    const markdown = resolveChunkView(detail, 'markdown')
    expect(markdown.available).toBe(false)
    expect(markdown.note).toContain('raw text is intact')
  })

  it('renders JSON as a structured representation that still contains raw', () => {
    const view = resolveChunkView(detail, 'json')
    const parsed = JSON.parse(view.text) as { content: string }
    expect(parsed.content).toBe(RAW)
  })

  it('keeps at most one chunk expanded', () => {
    expect(toggleExpandedChunk(null, 'chunk-1')).toBe('chunk-1')
    expect(toggleExpandedChunk('chunk-1', 'chunk-1')).toBeNull()
    expect(toggleExpandedChunk('chunk-1', 'chunk-2')).toBe('chunk-2')
  })

  it('selects only safe default cleaning options', () => {
    expect(defaultCleaningSelection(options)).toEqual(['normalize_whitespace'])
  })

  it('requires a preview, acceptance, and explicit confirmation to apply', () => {
    expect(canApplyCleaning(null, true, true).allowed).toBe(false)
    expect(canApplyCleaning(preview, false, true).allowed).toBe(false)
    expect(canApplyCleaning(preview, true, false).allowed).toBe(false)
    expect(canApplyCleaning(preview, true, true).allowed).toBe(true)
  })

  it('summarizes proposed changes', () => {
    expect(cleaningChangeSummary(preview)).toBe('Normalize whitespace (1)')
  })

  it('builds PDF page links with an anchor and optional download', () => {
    expect(inspectorDocumentFileUrl('doc 1', { page: 3 })).toBe(
      '/api/studio/inspector/kb/documents/doc%201/file#page=3',
    )
    expect(inspectorDocumentFileUrl('doc-1', { download: true })).toBe(
      '/api/studio/inspector/kb/documents/doc-1/file?download=true',
    )
  })

  it('fails gracefully when a browser download API is unavailable', () => {
    expect(downloadText('chunk.txt', 'content')).toBe(false)
  })
})
