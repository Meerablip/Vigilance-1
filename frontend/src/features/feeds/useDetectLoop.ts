import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { recordInference } from '../../hooks/inferenceTelemetry'
import type { DetectResponse } from '../../types/api'

export interface DetectLoopOptions {
  /** Returns a JPEG frame, or null when the source has nothing decoded yet. */
  capture: () => Promise<Blob | null>
  detect: (frame: Blob, signal: AbortSignal) => Promise<DetectResponse>
  /** Continuous sampling. The next frame is only taken after the previous response arrived. */
  auto?: boolean
  /** Pause between a response and the next automatic frame. */
  minGapMs?: number
}

export interface DetectLoopState {
  busy: boolean
  result: DetectResponse | null
  error: string | null
  /** Client-measured capture + upload + inference + download time. */
  roundTripMs: number | null
  frames: number
  /** Requests ignored because one was already in flight. */
  skipped: number
}

const INITIAL: DetectLoopState = { busy: false, result: null, error: null, roundTripMs: null, frames: 0, skipped: 0 }
export const DEFAULT_GAP_MS = 250

interface InFlight {
  ac: AbortController
  promise: Promise<void>
}

/** Single-flight detection: at most one request exists at a time, so a slow Space can never queue work. */
export function useDetectLoop(options: DetectLoopOptions) {
  const optionsRef = useRef(options)
  const inFlight = useRef<InFlight | null>(null)
  const [state, setState] = useState<DetectLoopState>(INITIAL)

  useEffect(() => {
    optionsRef.current = options
  })

  const abort = useCallback(() => {
    const current = inFlight.current
    inFlight.current = null
    current?.ac.abort()
    setState((s) => (s.busy ? { ...s, busy: false } : s))
  }, [])

  const detectNow = useCallback((): Promise<void> => {
    if (inFlight.current) {
      setState((s) => ({ ...s, skipped: s.skipped + 1 }))
      return inFlight.current.promise
    }
    const entry: InFlight = { ac: new AbortController(), promise: Promise.resolve() }
    inFlight.current = entry
    const { signal } = entry.ac
    entry.promise = (async () => {
      setState((s) => ({ ...s, busy: true }))
      const startedAt = performance.now()
      try {
        const frame = await optionsRef.current.capture()
        if (signal.aborted) return
        if (!frame) {
          setState((s) => ({ ...s, error: 'Source not ready: no decoded frame yet' }))
          return
        }
        const result = await optionsRef.current.detect(frame, signal)
        if (signal.aborted) return
        recordInference(result.latency_ms, result.inference_ms)
        setState((s) => ({
          ...s,
          result,
          error: null,
          roundTripMs: performance.now() - startedAt,
          frames: s.frames + 1
        }))
      } catch (error) {
        if (signal.aborted) return
        setState((s) => ({ ...s, error: errorMessage(error) }))
      } finally {
        if (inFlight.current === entry) {
          inFlight.current = null
          setState((s) => ({ ...s, busy: false }))
        }
      }
    })()
    return entry.promise
  }, [])

  const reset = useCallback(() => {
    abort()
    setState(INITIAL)
  }, [abort])

  const auto = options.auto ?? false
  useEffect(() => {
    if (!auto) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      await detectNow()
      if (cancelled) return
      timer = setTimeout(tick, optionsRef.current.minGapMs ?? DEFAULT_GAP_MS)
    }
    void tick()
    return () => {
      cancelled = true
      clearTimeout(timer)
      abort()
    }
  }, [auto, detectNow, abort])

  useEffect(() => abort, [abort])

  return { ...state, detectNow, abort, reset }
}
