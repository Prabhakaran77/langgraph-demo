import { useCallback, useEffect, useState } from 'react'

import {
  applyTheme,
  isTheme,
  persistTheme,
  readInitialTheme,
  THEME_STORAGE_KEY,
} from '../lib/theme'
import type { Theme } from '../lib/theme'

export interface ThemeController {
  theme: Theme
  setTheme: (theme: Theme) => void
}

export function useTheme(): ThemeController {
  const [theme, setThemeState] = useState<Theme>(readInitialTheme)

  useEffect(() => {
    applyTheme(theme)
    persistTheme(theme)
  }, [theme])

  useEffect(() => {
    function handleStorage(event: StorageEvent): void {
      if (event.key === THEME_STORAGE_KEY && isTheme(event.newValue)) {
        setThemeState(event.newValue)
      }
    }

    window.addEventListener('storage', handleStorage)
    return () => window.removeEventListener('storage', handleStorage)
  }, [])

  const setTheme = useCallback((next: Theme) => {
    setThemeState(next)
  }, [])

  return { theme, setTheme }
}
