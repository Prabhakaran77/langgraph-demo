export const MAIN_SIDEBAR_COLLAPSED_KEY = 'nexus.sidebar.collapsed.v1'
export const STUDIO_NAV_COLLAPSED_KEY = 'nexus.studio.nav.collapsed.v1'

export function readPersistedFlag(key: string, fallback = false): boolean {
  if (typeof window === 'undefined') return fallback
  try {
    const stored = window.localStorage.getItem(key)
    if (stored === 'true') return true
    if (stored === 'false') return false
  } catch {
    // Storage can be unavailable; use the fallback.
  }
  return fallback
}

export function persistFlag(key: string, value: boolean): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(key, String(value))
  } catch {
    // Storage can be unavailable; the current tab still keeps the state.
  }
}
