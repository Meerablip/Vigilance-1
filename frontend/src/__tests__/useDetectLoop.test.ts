import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { recordInference, useInferenceTelemetry } from '../hooks/inferenceTelemetry'
import { useDetectLoop } from '../features/feeds/useDetectLoop'
import type { DetectResponse } from '../types/api'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const response = (latency = 278.2, inference = 255.9): DetectResponse => ({
  feed_id: 'UPLOAD',
  model: { repo: 'thebenmerlin/Vigil', revision: 'r', version: 'v', sha256_prefix: 'c4737dbd42f0', calibrated: true },
  image: { width: 1920, height: 1080 },
  input_hw: [960, 960],
  conf_threshold: 0.25,
  detections: [],
  detections_count: 0,
  tripwire: { armed: true, zone_defined: false, breach: false, breach_count: 0 },
  threat_level: 'L1',
  confidence_pct: 0,
  summary: '',
  latency_ms: latency,
  inference_ms: inference,
  timestamp: '2026-12-01T00:00:00+00:00'
})

const frame = () => new Blob(['jpeg'], { type: 'image/jpeg' })
const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useDetectLoop', () => {
  it('is single-flight: concurrent requests share one detect call', async () => {
    const pending = deferred<DetectResponse>()
    const detect = vi.fn(() => pending.promise)
    const { result } = renderHook(() => useDetectLoop({ capture: async () => frame(), detect }))

    await act(async () => {
      void result.current.detectNow()
      void result.current.detectNow()
      void result.current.detectNow()
    })
    expect(detect).toHaveBeenCalledTimes(1)
    expect(result.current.busy).toBe(true)
    expect(result.current.skipped).toBe(2)

    await act(async () => {
      pending.resolve(response(310.5, 288.1))
      await pending.promise
    })
    expect(result.current.busy).toBe(false)
    expect(result.current.frames).toBe(1)
    expect(result.current.result?.latency_ms).toBe(310.5)
    expect(result.current.result?.inference_ms).toBe(288.1)
    expect(result.current.roundTripMs).not.toBeNull()
    expect(result.current.error).toBeNull()
  })

  it('applies backpressure in auto mode: a slow response never queues more requests', async () => {
    const pending: Array<ReturnType<typeof deferred<DetectResponse>>> = []
    const detect = vi.fn(() => {
      const d = deferred<DetectResponse>()
      pending.push(d)
      return d.promise
    })
    renderHook(() => useDetectLoop({ capture: async () => frame(), detect, auto: true, minGapMs: 100 }))

    await flush()
    expect(detect).toHaveBeenCalledTimes(1)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000)
    })
    expect(detect).toHaveBeenCalledTimes(1)

    await act(async () => {
      pending[0].resolve(response())
      await pending[0].promise
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(99)
    })
    expect(detect).toHaveBeenCalledTimes(1)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1)
    })
    expect(detect).toHaveBeenCalledTimes(2)
  })

  it('aborts the in-flight request on unmount', async () => {
    let seen: AbortSignal | undefined
    const detect = vi.fn((_f: Blob, signal: AbortSignal) => {
      seen = signal
      return new Promise<DetectResponse>(() => undefined)
    })
    const { result, unmount } = renderHook(() => useDetectLoop({ capture: async () => frame(), detect }))
    await act(async () => {
      void result.current.detectNow()
    })
    expect(seen?.aborted).toBe(false)
    unmount()
    expect(seen?.aborted).toBe(true)
  })

  it('reports an unready source without calling the backend', async () => {
    const detect = vi.fn()
    const { result } = renderHook(() => useDetectLoop({ capture: async () => null, detect }))
    await act(async () => {
      await result.current.detectNow()
    })
    expect(detect).not.toHaveBeenCalled()
    expect(result.current.error).toMatch(/not ready/i)
    expect(result.current.busy).toBe(false)
    expect(result.current.result).toBeNull()
  })

  it('surfaces errors, clears busy, and allows the next request', async () => {
    const detect = vi
      .fn<(f: Blob, s: AbortSignal) => Promise<DetectResponse>>()
      .mockRejectedValueOnce(new Error('503 model unavailable'))
      .mockResolvedValueOnce(response())
    const { result } = renderHook(() => useDetectLoop({ capture: async () => frame(), detect }))
    await act(async () => {
      await result.current.detectNow()
    })
    expect(result.current.error).toBe('503 model unavailable')
    expect(result.current.busy).toBe(false)
    expect(result.current.result).toBeNull()
    await act(async () => {
      await result.current.detectNow()
    })
    expect(result.current.error).toBeNull()
    expect(result.current.frames).toBe(1)
  })

  it('feeds real latency into the shared telemetry, warm from the second sample', async () => {
    const detect = vi.fn(async () => response(200, 180))
    const loop = renderHook(() => useDetectLoop({ capture: async () => frame(), detect }))
    const telemetry = renderHook(() => useInferenceTelemetry())
    expect(telemetry.result.current.samples).toBe(0)
    await act(async () => {
      await loop.result.current.detectNow()
    })
    await act(async () => {
      await loop.result.current.detectNow()
    })
    expect(telemetry.result.current).toEqual({ latencyMs: 200, inferenceMs: 180, samples: 2 })
    act(() => recordInference(150, 140))
    expect(telemetry.result.current.inferenceMs).toBe(140)
  })
})
