import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  applyTheme,
  isTheme,
  normalizeTheme,
  persistTheme,
  readInitialTheme,
  THEME_STORAGE_KEY,
} from './theme'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('theme helpers', () => {
  it('validates and normalizes theme values', () => {
    expect(isTheme('light')).toBe(true)
    expect(isTheme('dark')).toBe(true)
    expect(isTheme('sepia')).toBe(false)
    expect(normalizeTheme('light')).toBe('light')
    expect(normalizeTheme(null)).toBe('dark')
  })

  it('prefers the bootstrapped data-theme attribute and falls back to storage or dark', () => {
    expect(readInitialTheme()).toBe('dark')

    const storage = new Map<string, string>()
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => storage.set(key, value),
      },
    })
    storage.set(THEME_STORAGE_KEY, 'light')
    expect(readInitialTheme()).toBe('light')

    vi.stubGlobal('document', {
      documentElement: {
        getAttribute: () => 'dark',
      },
      querySelector: () => null,
    })
    expect(readInitialTheme()).toBe('dark')
  })

  it('applies and persists the selected theme', () => {
    const root = {
      dataset: {} as Record<string, string>,
      style: {} as CSSStyleDeclaration,
      getAttribute: () => null,
    }
    const meta = { setAttribute: vi.fn() }
    vi.stubGlobal('document', {
      documentElement: root,
      querySelector: () => meta,
    })
    const store = new Map<string, string>()
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => store.get(key) ?? null,
        setItem: (key: string, value: string) => store.set(key, value),
      },
    })

    applyTheme('light')
    expect(root.dataset.theme).toBe('light')
    expect(root.style.colorScheme).toBe('light')
    expect(meta.setAttribute).toHaveBeenCalledWith('content', '#f2f5fa')

    persistTheme('light')
    expect(store.get(THEME_STORAGE_KEY)).toBe('light')
  })
})
