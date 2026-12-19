import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { STUDIO_MODULES } from '../../lib/studio'
import type { StudioModuleId } from '../../lib/studio'
import StudioNav from './StudioNav'

function renderNav(
  activeModule: StudioModuleId,
  collapsed: boolean,
): string {
  return renderToStaticMarkup(
    createElement(StudioNav, {
      activeModule,
      onSelectModule: () => undefined,
      collapsed,
      onToggleCollapsed: () => undefined,
    }),
  )
}

function escapeAttribute(value: string): string {
  return value.replace(/&/g, '&amp;').replace(/"/g, '&quot;')
}

describe('StudioNav', () => {
  it('renders every module with its description and an expandable collapse control', () => {
    const html = renderNav('rag', false)

    expect(html).toContain('id="studio-module-nav"')
    expect(html).toContain('aria-label="NEXUS Studio modules"')
    expect(html).toContain('Modules')
    expect(html).toContain('aria-label="Collapse module navigation"')
    expect(html).toContain('aria-expanded="true"')
    expect(html).toContain('aria-controls="studio-module-nav"')
    expect(html).not.toContain('studio__nav--collapsed')

    for (const module of STUDIO_MODULES) {
      const label = escapeAttribute(module.label)
      expect(html).toContain(`aria-label="${label}"`)
      expect(html).toContain(module.description)
      expect(html).toContain(
        `title="${label} — ${escapeAttribute(module.description)}"`,
      )
    }
  })

  it('highlights and preserves the selected module when collapsed', () => {
    const html = renderNav('memory', true)

    expect(html).toContain('studio__nav--collapsed')
    expect(html).toContain('aria-label="Expand module navigation"')
    expect(html).toContain('aria-expanded="false"')
    expect(html).toContain('title="Expand modules"')

    expect(html).toContain(
      'class="studio__nav-item studio__nav-item--active"',
    )
    expect(html).toContain('aria-label="Memory &amp; State"')
    expect(html.match(/aria-current="page"/g)).toHaveLength(1)
    expect(html).toContain('aria-current="page"')
    expect(html).toContain(
      'title="Memory &amp; State — Conversations and saved state"',
    )

    for (const module of STUDIO_MODULES) {
      expect(html).toContain(`aria-label="${escapeAttribute(module.label)}"`)
    }
  })
})
