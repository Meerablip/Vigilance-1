import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '../api/client'

export interface AsyncData<T> {
  data: T | null
  error: string | null
  loading: boolean
  reload: () => void
}

interface Options {
  intervalMs?: number
  enabled?: boolean
}

interface Settled<T> {
  data: T | null
  error: string | null
  /** The key (plus reload count) this result belongs to. */
  settledFor: string | null
}

/** Loads `fetcher` whenever `key` changes; optional polling. The latest fetcher is always used. */
export function useAsyncData<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  key: string,
  options: Options = {}
): AsyncData<T> {
  const fetcherRef = useRef(fetcher)
  const [state, setState] = useState<Settled<T>>({ data: null, error: null, settledFor: null })
  const [nonce, setNonce] = useState(0)
  const { intervalMs, enabled = true } = options
  const requestKey = `${key}#${nonce}`

  useEffect(() => {
    fetcherRef.current = fetcher
  })

  useEffect(() => {
    if (!enabled) return
    const ac = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    const load = async () => {
      try {
        const data = await fetcherRef.current(ac.signal)
        if (!ac.signal.aborted) setState({ data, error: null, settledFor: requestKey })
      } catch (error) {
        if (!ac.signal.aborted) setState((s) => ({ ...s, error: errorMessage(error), settledFor: requestKey }))
      }
      if (!ac.signal.aborted && intervalMs) timer = setTimeout(load, intervalMs)
    }
    void load()
    return () => {
      ac.abort()
      clearTimeout(timer)
    }
  }, [requestKey, intervalMs, enabled])

  const reload = useCallback(() => setNonce((n) => n + 1), [])
  return { data: state.data, error: state.error, loading: enabled && state.settledFor !== requestKey, reload }
}
