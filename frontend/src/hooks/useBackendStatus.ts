import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errorMessage, isWakeSignal } from '../api/client'
import type { BackendState, HealthResponse } from '../types/api'

export interface BackendStatus {
  state: BackendState
  elapsedSeconds: number
  modelLoaded: boolean
  sha256Prefix: string | null
  uptimeS: number | null
  health: HealthResponse | null
  lastError: string | null
  attempts: number
  refresh: () => void
}

/** Poll cadence while the backend is not ready: 1s, 2s, then 3s. */
export const BACKOFF_MS = [1000, 2000, 3000] as const
export const READY_POLL_MS = 30000
/** Keep waiting this long for an unreachable Space before reporting DEGRADED. */
export const WAKE_GIVE_UP_S = 180
/** A healthy API without a loaded model is DEGRADED after this long. */
export const MODEL_LOAD_GRACE_S = 90

export function nextDelay(attempt: number, ready: boolean): number {
  if (ready) return READY_POLL_MS
  return BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)]
}

export function useBackendStatus(): BackendStatus {
  const [state, setState] = useState<BackendState>('COLD')
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [lastError, setLastError] = useState<string | null>(null)
  const [attempts, setAttempts] = useState(0)
  const [elapsedSeconds, setElapsed] = useState(0)
  const [nonce, setNonce] = useState(0)
  const startedAt = useRef(0)
  const frozen = useRef(false)

  useEffect(() => {
    const ac = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let ticker: ReturnType<typeof setInterval> | undefined
    let attempt = 0
    let healthySince: number | null = null
    startedAt.current = Date.now()
    frozen.current = false

    ticker = setInterval(() => {
      if (!frozen.current) setElapsed(Math.floor((Date.now() - startedAt.current) / 1000))
    }, 1000)

    const schedule = (ready: boolean) => {
      if (ac.signal.aborted) return
      timer = setTimeout(poll, nextDelay(attempt, ready))
      attempt += 1
    }

    const poll = async () => {
      if (ac.signal.aborted) return
      const waited = (Date.now() - startedAt.current) / 1000
      try {
        const h = await api.health(ac.signal)
        if (ac.signal.aborted) return
        setHealth(h)
        setLastError(null)
        setAttempts((n) => n + 1)
        if (h.status !== 'healthy' || h.database_connected === false) {
          setState('DEGRADED')
          frozen.current = false
          schedule(false)
          return
        }
        if (!h.model_loaded) {
          healthySince ??= Date.now()
          const loading = (Date.now() - healthySince) / 1000
          setState(loading > MODEL_LOAD_GRACE_S ? 'DEGRADED' : 'LOADING_MODEL')
          frozen.current = false
          schedule(false)
          return
        }
        frozen.current = true
        setElapsed(Math.floor(waited))
        setState('READY')
        schedule(true)
      } catch (error) {
        if (ac.signal.aborted) return
        setAttempts((n) => n + 1)
        setLastError(errorMessage(error))
        if (isWakeSignal(error)) {
          setState(waited > WAKE_GIVE_UP_S ? 'DEGRADED' : 'WAKING')
        } else {
          setState('DEGRADED')
        }
        frozen.current = false
        schedule(false)
      }
    }

    void poll()
    return () => {
      ac.abort()
      clearTimeout(timer)
      clearInterval(ticker)
      ticker = undefined
    }
  }, [nonce])

  const refresh = useCallback(() => {
    setElapsed(0)
    setState('COLD')
    setNonce((n) => n + 1)
  }, [])

  return {
    state,
    elapsedSeconds,
    modelLoaded: health?.model_loaded ?? false,
    sha256Prefix: health?.model_sha256_prefix ?? null,
    uptimeS: health?.uptime_s ?? null,
    health,
    lastError,
    attempts,
    refresh
  }
}
