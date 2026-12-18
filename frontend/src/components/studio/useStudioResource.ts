import { useCallback, useEffect, useRef, useState } from 'react'

export interface StudioResource<T> {
  data: T | null
  error: string
  busy: boolean
  reload: () => void
}

/**
 * Load one Studio resource once on mount and on explicit refresh. The latest
 * loader closure is kept in a ref so callers can pass inline functions without
 * triggering a render loop; refresh always calls the latest closure.
 */
export function useStudioResource<T>(
  load: () => Promise<T>,
  options: { clearOnReload?: boolean } = {},
): StudioResource<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const [nonce, setNonce] = useState(0)
  const loaderRef = useRef(load)
  const clearOnReloadRef = useRef(Boolean(options.clearOnReload))
  const clearOnReload = Boolean(options.clearOnReload)

  useEffect(() => {
    loaderRef.current = load
  }, [load])

  useEffect(() => {
    clearOnReloadRef.current = clearOnReload
  }, [clearOnReload])

  useEffect(() => {
    let active = true
    Promise.resolve()
      .then(() => loaderRef.current())
      .then((result) => {
        if (!active) return
        setData(result)
        setBusy(false)
      })
      .catch((caught: unknown) => {
        if (!active) return
        setError(
          caught instanceof Error ? caught.message : 'Unable to load Studio data.',
        )
        setBusy(false)
      })
    return () => {
      active = false
    }
  }, [nonce])

  const reload = useCallback(() => {
    if (clearOnReloadRef.current) setData(null)
    setBusy(true)
    setError('')
    setNonce((value) => value + 1)
  }, [])

  return { data, error, busy, reload }
}
