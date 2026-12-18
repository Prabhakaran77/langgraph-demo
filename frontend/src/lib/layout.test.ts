import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  MAIN_SIDEBAR_COLLAPSED_KEY,
  persistFlag,
  readPersistedFlag,
  STUDIO_NAV_COLLAPSED_KEY,
} from './layout'

afterEach(() => {
  vi.unstubAllGlobals()
})

function stubStorage(store: Map<string, string>, fail = false): void {
  vi.stubGlobal('window', {
    localStorage: {
      getItem: (key: string) => {
        if (fail) throw new Error('unavailable')
        return store.get(key) ?? null
      },
      setItem: (key: string, value: string) => {
        if (fail) throw new Error('unavailable')
        store.set(key, value)
      },
    },
  })
}

describe('navigation layout persistence', () => {
  it('uses separate keys for the main sidebar and Studio module rail', () => {
    expect(MAIN_SIDEBAR_COLLAPSED_KEY).toBe('nexus.sidebar.collapsed.v1')
    expect(STUDIO_NAV_COLLAPSED_KEY).toBe('nexus.studio.nav.collapsed.v1')
    expect(MAIN_SIDEBAR_COLLAPSED_KEY).not.toBe(STUDIO_NAV_COLLAPSED_KEY)
  })

  it('reads and persists each panel flag independently', () => {
    const store = new Map<string, string>()
    stubStorage(store)

    expect(readPersistedFlag(MAIN_SIDEBAR_COLLAPSED_KEY)).toBe(false)
    expect(readPersistedFlag(STUDIO_NAV_COLLAPSED_KEY)).toBe(false)

    persistFlag(MAIN_SIDEBAR_COLLAPSED_KEY, true)
    expect(readPersistedFlag(MAIN_SIDEBAR_COLLAPSED_KEY)).toBe(true)
    expect(readPersistedFlag(STUDIO_NAV_COLLAPSED_KEY)).toBe(false)

    persistFlag(STUDIO_NAV_COLLAPSED_KEY, true)
    persistFlag(MAIN_SIDEBAR_COLLAPSED_KEY, false)
    expect(readPersistedFlag(MAIN_SIDEBAR_COLLAPSED_KEY)).toBe(false)
    expect(readPersistedFlag(STUDIO_NAV_COLLAPSED_KEY)).toBe(true)
    expect(store.get(STUDIO_NAV_COLLAPSED_KEY)).toBe('true')
  })

  it('falls back for invalid values and unavailable storage', () => {
    const store = new Map<string, string>([
      [MAIN_SIDEBAR_COLLAPSED_KEY, 'yes'],
    ])
    stubStorage(store)

    expect(readPersistedFlag(MAIN_SIDEBAR_COLLAPSED_KEY)).toBe(false)
    expect(readPersistedFlag(MAIN_SIDEBAR_COLLAPSED_KEY, true)).toBe(true)

    stubStorage(store, true)
    expect(readPersistedFlag(MAIN_SIDEBAR_COLLAPSED_KEY, true)).toBe(true)
    expect(() => persistFlag(MAIN_SIDEBAR_COLLAPSED_KEY, true)).not.toThrow()
  })

  it('returns the fallback outside the browser', () => {
    expect(readPersistedFlag(MAIN_SIDEBAR_COLLAPSED_KEY, true)).toBe(true)
    expect(() => persistFlag(MAIN_SIDEBAR_COLLAPSED_KEY, true)).not.toThrow()
  })
})
