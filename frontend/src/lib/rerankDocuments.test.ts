import { describe, expect, it } from 'vitest'

import type { PlaygroundDocument } from '../api/playground'
import {
  MAX_UPLOAD_BYTES,
  documentDisplayFilename,
  documentSizeLabel,
  documentStatusLabel,
  documentTypeLabel,
  isDuplicateDocument,
  validateSelectedFiles,
  validateUploadFile,
} from './rerankDocuments'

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

describe('documentDisplayFilename', () => {
  it('prefers the original uploaded filename over a derived title', () => {
    expect(documentDisplayFilename(document())).toBe('hr-policy.pdf')
  })

  it('falls back through metadata filename and title without using anonymous labels', () => {
    expect(
      documentDisplayFilename(
        document({
          filename: '',
          title: 'Employee Leave Policy',
          metadata: { filename: 'product-guide.md' },
        }),
      ),
    ).toBe('product-guide.md')
    expect(
      documentDisplayFilename(
        document({ filename: '', title: 'Employee Leave Policy', metadata: {} }),
      ),
    ).toBe('Employee Leave Policy')
    expect(
      documentDisplayFilename(
        document({ filename: '', title: '', metadata: {} }),
      ),
    ).toBe('Unnamed document')
  })
})

describe('document type, size, and status labels', () => {
  it('labels supported file types with extension fallback', () => {
    expect(documentTypeLabel(document({ source_type: 'pdf' }))).toBe('PDF')
    expect(documentTypeLabel(document({ source_type: 'docx' }))).toBe('DOCX')
    expect(documentTypeLabel(document({ source_type: 'text' }))).toBe('TXT')
    expect(documentTypeLabel(document({ source_type: 'markdown' }))).toBe(
      'Markdown',
    )
    expect(documentTypeLabel(document({ source_type: 'html' }))).toBe('HTML')
    expect(
      documentTypeLabel(
        document({ source_type: '', filename: 'notes.md' }),
      ),
    ).toBe('Markdown')
    expect(
      documentTypeLabel(document({ source_type: '', filename: 'notes.bin' })),
    ).toBe('Document')
  })

  it('formats file size only when available', () => {
    expect(documentSizeLabel(document({ size_bytes: 1536 }))).toBe('1.5 KB')
    expect(documentSizeLabel(document({ size_bytes: 0 }))).toBe('')
  })

  it('reports Uploading, Uploaded, and Failed states', () => {
    expect(documentStatusLabel(document({ status: 'uploading' }))).toBe(
      'Uploading',
    )
    expect(documentStatusLabel(document({ status: 'indexed' }))).toBe(
      'Uploaded',
    )
    expect(documentStatusLabel(document({ status: 'chunked' }))).toBe(
      'Uploaded',
    )
    expect(documentStatusLabel(document({ status: 'failed' }))).toBe('Failed')
  })
})

describe('upload validation and duplicate detection', () => {
  it('accepts every supported extension and rejects invalid or oversized files', () => {
    for (const name of [
      'a.pdf',
      'b.docx',
      'c.txt',
      'd.md',
      'e.markdown',
      'f.html',
      'g.htm',
    ]) {
      expect(validateUploadFile({ name, size: 10 })).toBe('')
    }
    expect(validateUploadFile({ name: '', size: 10 })).toContain('File name')
    expect(validateUploadFile({ name: 'payload.exe', size: 10 })).toContain(
      'Unsupported file type',
    )
    expect(validateUploadFile({ name: 'empty.md', size: 0 })).toContain(
      'empty',
    )
    expect(
      validateUploadFile({ name: 'big.pdf', size: MAX_UPLOAD_BYTES + 1 }),
    ).toContain('4 MB')
  })

  it('detects duplicate filenames case-insensitively within the session list', () => {
    const docs = [document({ filename: 'HR-Policy.pdf' })]
    expect(isDuplicateDocument('hr-policy.pdf', docs)).toBe(true)
    expect(isDuplicateDocument('product-guide.md', docs)).toBe(false)
    expect(isDuplicateDocument('', docs)).toBe(false)
  })
})


describe('validateSelectedFiles', () => {
  it('accepts multiple valid files without performing any upload', () => {
    const selected = [
      { name: 'sample_hr_policy.pdf', size: 46387, type: 'application/pdf' },
      { name: 'remote_work_policy.pdf', size: 28774, type: 'application/pdf' },
    ]
    const result = validateSelectedFiles(selected, [], [])
    expect(result.errors).toEqual([])
    expect(result.accepted).toEqual(selected)
    expect(result.accepted[0]).toBe(selected[0])
  })

  it('rejects invalid, pending, and already uploaded duplicates with clear messages', () => {
    const existing = [document({ filename: 'already-uploaded.md' })]
    const result = validateSelectedFiles(
      [
        { name: 'new.pdf', size: 100 },
        { name: 'new.pdf', size: 100 },
        { name: 'pending.md', size: 100 },
        { name: 'ALREADY-UPLOADED.MD', size: 100 },
        { name: 'bad.exe', size: 100 },
        { name: 'empty.txt', size: 0 },
      ],
      ['pending.md'],
      existing,
    )
    expect(result.accepted.map((item) => item.name)).toEqual(['new.pdf'])
    const errors = result.errors.join(' ')
    expect(errors).toContain('new.pdf: already selected.')
    expect(errors).toContain('pending.md: already selected.')
    expect(errors).toContain(
      'ALREADY-UPLOADED.MD: already uploaded. Clear documents before uploading it again.',
    )
    expect(errors).toContain('bad.exe: Unsupported file type')
    expect(errors).toContain('empty.txt: File is empty.')
  })
})
