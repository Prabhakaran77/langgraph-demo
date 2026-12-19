import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { StudioChunkingStrategy } from '../../api/studio'
import ChunkingPlayground from './ChunkingPlayground'

const STRATEGIES: StudioChunkingStrategy[] = [
  {
    strategy: 'fixed',
    available: true,
    reason: '',
    default_chunk_size: 1200,
    default_chunk_overlap: 0,
    unit: 'characters',
    supports_overlap: true,
  },
  {
    strategy: 'recursive',
    available: true,
    reason: '',
    default_chunk_size: 1600,
    default_chunk_overlap: 200,
    unit: 'characters',
    supports_overlap: true,
  },
  {
    strategy: 'semantic',
    available: false,
    reason: 'semantic chunking is not implemented',
    default_chunk_size: null,
    default_chunk_overlap: null,
    unit: 'characters',
    supports_overlap: false,
  },
]

function render(): string {
  return renderToStaticMarkup(
    createElement(ChunkingPlayground, {
      strategies: STRATEGIES,
      documentOptions: [{ id: 'doc-vpn', label: 'VPN guide · corpus' }],
      failClosed: ['semantic'],
      documentId: '',
      onDocumentIdChange: () => undefined,
    }),
  )
}

describe('ChunkingPlayground', () => {
  it('renders the five configuration steps and an empty result state', () => {
    const html = render()

    expect(html).toContain('Select document')
    expect(html).toContain('Select chunking strategy')
    expect(html).toContain('Configure parameters')
    expect(html).toContain('Preview and execute')
    expect(html).toContain('Inspect generated chunks')
    expect(html).toContain('No chunks yet.')
    expect(html).toContain('VPN guide · corpus')
    // Visual learning is behind a disabled-by-default feature flag.
    expect(html).not.toContain('Chunking and overlap')
  })

  it('shows resolved defaults instead of an unexplained "default"', () => {
    const html = render()

    // The default selection is recursive: its real default is 1600 / 200.
    expect(html).toContain('placeholder="1600"')
    expect(html).toContain('placeholder="200"')
    expect(html).toContain('Effective size:')
    expect(html).toContain('1600 characters')
    expect(html).toContain('(resolved default)')
  })

  it('marks fail-closed strategies and explains the character unit', () => {
    const html = render()

    expect(html).toContain('fail-closed')
    expect(html).toContain('semantic')
    expect(html).toContain('character-based')
    expect(html).toContain('token-based')
  })
})
