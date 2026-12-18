import { useCallback, useEffect, useState } from 'react'

import { persistFlag, readPersistedFlag } from '../lib/layout'

export function usePersistentFlag(
  key: string,
  fallback = false,
): [boolean, () => void] {
  const [value, setValue] = useState(() => readPersistedFlag(key, fallback))

  useEffect(() => {
    persistFlag(key, value)
  }, [key, value])

  useEffect(() => {
    function handleStorage(event: StorageEvent): void {
      if (event.key !== key) return
      if (event.newValue === 'true') setValue(true)
      if (event.newValue === 'false') setValue(false)
    }

    window.addEventListener('storage', handleStorage)
    return () => window.removeEventListener('storage', handleStorage)
  }, [key])

  const toggle = useCallback(() => setValue((current) => !current), [])

  return [value, toggle]
}
