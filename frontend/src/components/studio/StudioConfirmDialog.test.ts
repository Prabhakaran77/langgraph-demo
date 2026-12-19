import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { StudioConfirmDialog } from './StudioUi'

function render(
  overrides: Partial<Parameters<typeof StudioConfirmDialog>[0]> = {},
): string {
  return renderToStaticMarkup(
    createElement(StudioConfirmDialog, {
      open: true,
      title: 'Start fresh?',
      description:
        'This clears your RAG learning session for this caller only. It cannot be undone.',
      confirmLabel: 'Start fresh',
      busyLabel: 'Clearing…',
      busy: false,
      error: '',
      onCancel: () => undefined,
      onConfirm: () => undefined,
      ...overrides,
    }),
  )
}

describe('StudioConfirmDialog', () => {
  it('renders nothing when closed', () => {
    expect(render({ open: false })).toBe('')
  })

  it('renders an accessible confirmation dialog with cancel and confirm', () => {
    const html = render({
      children: createElement(
        'ul',
        { className: 'studio__dialog-list' },
        createElement('li', null, 'Removed: uploads and derived data.'),
        createElement('li', null, 'Preserved: shared corpus documents.'),
      ),
    })

    expect(html).toContain('role="dialog"')
    expect(html).toContain('aria-modal="true"')
    expect(html).toMatch(/aria-labelledby="[^"]+"/)
    expect(html).toMatch(/aria-describedby="[^"]+"/)
    expect(html).toContain('Start fresh?')
    expect(html).toContain('This clears your RAG learning session')
    expect(html).toContain('Removed: uploads and derived data.')
    expect(html).toContain('Preserved: shared corpus documents.')
    expect(html).toContain('Cancel')
    expect(html).toContain('Start fresh')
    expect(html).toContain('studio__button--danger')
    expect(html).not.toContain('Clearing…')
  })

  it('shows the busy label and disables both actions while clearing', () => {
    const html = render({ busy: true })

    expect(html).toContain('Clearing…')
    expect(html.match(/disabled/g) ?? []).toHaveLength(2)
  })

  it('shows a backend failure without pretending the session was cleared', () => {
    const html = render({
      error:
        'The learning session could not be fully cleared. Some session data may remain; refresh and try again.',
    })

    expect(html).toContain('role="alert"')
    expect(html).toContain('The learning session could not be fully cleared.')
    expect(html).not.toContain('Session cleared')
  })
})
