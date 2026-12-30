import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { SelectedUploadFile } from '../../lib/rerankDocuments'
import SelectedFilesList from './SelectedFilesList'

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

const FILES: SelectedUploadFile[] = [
  {
    id: 'pending-1',
    name: 'sample_hr_policy.pdf',
    size: 46387,
    typeLabel: 'PDF',
    sizeLabel: '45.3 KB',
  },
  {
    id: 'pending-2',
    name: 'remote_work_policy.pdf',
    size: 28774,
    typeLabel: 'PDF',
    sizeLabel: '28.1 KB',
  },
]

describe('SelectedFilesList', () => {
  it('shows selected filenames, types, and sizes without its own upload button', () => {
    const html = renderToStaticMarkup(
      createElement(SelectedFilesList, {
        files: FILES,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Selected files')
    expect(visible).toContain('2 selected')
    expect(visible).toContain('sample_hr_policy.pdf')
    expect(visible).toContain('PDF · 45.3 KB')
    expect(visible).toContain('remote_work_policy.pdf')
    expect(visible).toContain('PDF · 28.1 KB')
    expect(visible).toContain('Pending')
    expect(visible).not.toContain('Upload Files')
    expect(html).not.toContain('<button')
  })

  it('distinguishes uploading and failed pending files', () => {
    const html = renderToStaticMarkup(
      createElement(SelectedFilesList, {
        files: FILES,
        uploadingName: 'sample_hr_policy.pdf',
        errors: { 'pending-2': 'Backend rejected this file.' },
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('sample_hr_policy.pdf')
    expect(visible).toContain('Uploading')
    expect(visible).toContain('remote_work_policy.pdf')
    expect(visible).toContain('Failed')
    expect(visible).toContain('Backend rejected this file.')
    expect(visible).not.toContain('Upload Files')
  })
})
