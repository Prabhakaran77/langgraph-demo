import { createElement } from 'react'
import type { ComponentProps } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import Sidebar from './Sidebar'

type SidebarTestProps = ComponentProps<typeof Sidebar>

function baseProps(overrides: Partial<SidebarTestProps> = {}): SidebarTestProps {
  return {
    open: false,
    onClose: () => undefined,
    conversations: [
      {
        id: 'c1',
        title: 'Retrieval augmented generation',
        updatedAt: new Date().toISOString(),
      },
      {
        id: 'c2',
        title: 'Tool calling basics',
        updatedAt: new Date().toISOString(),
      },
    ],
    activeId: 'c1',
    onNew: () => undefined,
    onSelect: () => undefined,
    onDelete: () => undefined,
    demoMode: false,
    demoAvailable: true,
    onToggleDemo: () => undefined,
    busy: false,
    onOpenPlatform: () => undefined,
    studioActive: false,
    onOpenStudio: () => undefined,
    theme: 'dark',
    onChangeTheme: () => undefined,
    collapsed: false,
    onToggleCollapsed: () => undefined,
    ...overrides,
  }
}

describe('Sidebar', () => {
  it('renders an expanded sidebar with a collapse control', () => {
    const html = renderToStaticMarkup(createElement(Sidebar, baseProps()))

    expect(html).toContain('id="nexus-main-sidebar"')
    expect(html).toContain('class="sidebar"')
    expect(html).not.toContain('sidebar--collapsed')
    expect(html).toContain('aria-label="Collapse main sidebar"')
    expect(html).toContain('aria-expanded="true"')
    expect(html).toContain('aria-controls="nexus-main-sidebar"')
    expect(html).toContain('title="Collapse sidebar"')
    expect(html).toContain('Retrieval augmented generation')
  })

  it('renders a collapsed rail while keeping navigation and selected state', () => {
    const html = renderToStaticMarkup(
      createElement(Sidebar, baseProps({ collapsed: true, studioActive: true })),
    )

    expect(html).toContain('sidebar--collapsed')
    expect(html).toContain('aria-label="Expand main sidebar"')
    expect(html).toContain('aria-expanded="false"')
    expect(html).toContain('title="Expand sidebar"')

    expect(html).toContain('aria-label="New conversation"')
    expect(html).toContain('title="New conversation (⌘K)"')
    expect(html).toContain('aria-label="NEXUS Studio"')
    expect(html).toContain('aria-current="page"')
    expect(html).toContain('aria-label="Platform console"')
    expect(html).toContain('aria-label="Self-correction demo"')
    expect(html).toContain('role="switch"')
    expect(html).toContain('aria-label="Light theme"')
    expect(html).toContain('aria-label="Dark theme"')

    expect(html).toContain('aria-label="Retrieval augmented generation"')
    expect(html).toContain('title="Retrieval augmented generation"')
    expect(html).toContain('conversation--active')
    expect(html).toContain('aria-current="page"')
  })
})
