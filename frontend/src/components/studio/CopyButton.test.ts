import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import CopyButton from './CopyButton'

describe('CopyButton', () => {
  it('renders its label as a ghost Studio button', () => {
    const html = renderToStaticMarkup(
      createElement(CopyButton, { text: 'hello', label: 'Copy text' }),
    )
    expect(html).toContain('Copy text')
    expect(html).toContain('studio__button--ghost')
  })

  it('handles empty text without crashing', () => {
    const html = renderToStaticMarkup(createElement(CopyButton, { text: '' }))
    expect(html).toContain('Copy')
  })
})
