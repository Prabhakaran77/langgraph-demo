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
export function useStudioResource<T>(load: () => Promise<T>): StudioResource<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const [nonce, setNonce] = useState(0)
  const loaderRef = useRef(load)

  useEffect(() => {
    loaderRef.current = load
  }, [load])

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
    setBusy(true)
    setError('')
    setNonce((value) => value + 1)
  }, [])

  return { data, error, busy, reload }
}
