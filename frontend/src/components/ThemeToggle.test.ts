import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import ThemeToggle from './ThemeToggle'

describe('ThemeToggle', () => {
  it('renders explicit light and dark options with the active theme pressed', () => {
    const html = renderToStaticMarkup(
      createElement(ThemeToggle, {
        theme: 'light',
        onChange: () => undefined,
      }),
    )

    expect(html).toContain('aria-label="Color theme"')
    expect(html).toContain('aria-label="Light theme"')
    expect(html).toContain('aria-label="Dark theme"')
    expect(html).toContain('aria-label="Light theme" aria-pressed="true"')
    expect(html).toContain('aria-label="Dark theme" aria-pressed="false"')
    expect(html).toContain('>Light</span>')
    expect(html).toContain('>Dark</span>')
  })

  it('renders the sidebar variant with an Appearance label', () => {
    const html = renderToStaticMarkup(
      createElement(ThemeToggle, {
        theme: 'dark',
        onChange: () => undefined,
        variant: 'sidebar',
      }),
    )

    expect(html).toContain('theme-toggle--sidebar')
    expect(html).toContain('Appearance')
    expect(html).toContain('aria-label="Dark theme" aria-pressed="true"')
  })
})
