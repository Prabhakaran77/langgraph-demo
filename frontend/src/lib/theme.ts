export type Theme = 'dark' | 'light'

export const THEME_STORAGE_KEY = 'nexus.theme'

const THEME_COLORS: Record<Theme, string> = {
  dark: '#070b12',
  light: '#f2f5fa',
}

export function isTheme(value: unknown): value is Theme {
  return value === 'dark' || value === 'light'
}

export function normalizeTheme(value: unknown): Theme {
  return isTheme(value) ? value : 'dark'
}

export function readInitialTheme(): Theme {
  if (typeof document !== 'undefined') {
    const attribute = document.documentElement.getAttribute('data-theme')
    if (isTheme(attribute)) return attribute
  }
  if (typeof window !== 'undefined') {
    try {
      return normalizeTheme(window.localStorage.getItem(THEME_STORAGE_KEY))
    } catch {
      return 'dark'
    }
  }
  return 'dark'
}

export function applyTheme(theme: Theme): void {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  root.dataset.theme = theme
  root.style.colorScheme = theme
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', THEME_COLORS[theme])
}

export function persistTheme(theme: Theme): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // Storage can be unavailable; the active theme still applies to this tab.
  }
}
