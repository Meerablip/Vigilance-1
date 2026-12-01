import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useBackendStatus } from '../hooks/useBackendStatus'

const HEALTHY = {
  status: 'healthy',
  service: 'VIGILANCE Defense Core API',
  policy_version: 'VIGILANCE-1.0',
  database: 'sqlite',
  database_connected: true,
  uptime_s: 153.04,
  audit_chain_valid: true,
  model_loaded: true,
  model_repo: 'thebenmerlin/Vigil',
  model_sha256_prefix: 'c4737dbd42f0',
  timestamp: '2026-12-01T21:35:20.779028+00:00'
}

const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })
let fetchMock: ReturnType<typeof vi.fn>

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

beforeEach(() => {
  vi.useFakeTimers()
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('useBackendStatus', () => {
  it('walks WAKING -> LOADING_MODEL -> READY on a 1s then 3s backoff', async () => {
    fetchMock
      .mockResolvedValueOnce(new Response('<html>Bad Gateway</html>', { status: 502 }))
      .mockResolvedValueOnce(new Response('<html>Space is starting</html>', { status: 200 }))
      .mockResolvedValueOnce(ok({ ...HEALTHY, model_loaded: false }))
      .mockResolvedValue(ok(HEALTHY))

    const { result } = renderHook(() => useBackendStatus())
    expect(result.current.state).toBe('COLD')

    await advance(0)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(result.current.state).toBe('WAKING')

    await advance(999)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    await advance(1)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(result.current.state).toBe('WAKING')
    expect(result.current.lastError).toMatch(/not JSON/i)

    await advance(2000)
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(result.current.state).toBe('LOADING_MODEL')
    expect(result.current.modelLoaded).toBe(false)

    await advance(3000)
    expect(fetchMock).toHaveBeenCalledTimes(4)
    expect(result.current.state).toBe('READY')
    expect(result.current.modelLoaded).toBe(true)
    expect(result.current.sha256Prefix).toBe('c4737dbd42f0')
    expect(result.current.uptimeS).toBeCloseTo(153.04)
  })

  it('tracks elapsed seconds while waking and freezes once READY', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch')).mockRejectedValueOnce(new TypeError('x'))
    fetchMock.mockResolvedValue(ok(HEALTHY))
    const { result } = renderHook(() => useBackendStatus())
    await advance(0)
    expect(result.current.state).toBe('WAKING')
    await advance(3000)
    expect(result.current.elapsedSeconds).toBeGreaterThanOrEqual(3)
    await advance(3000)
    expect(result.current.state).toBe('READY')
    const frozen = result.current.elapsedSeconds
    await advance(10000)
    expect(result.current.elapsedSeconds).toBe(frozen)
  })

  it('reports DEGRADED for a non-wake server error and for an unhealthy database', async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'boom' }), { status: 500 }))
    fetchMock.mockResolvedValueOnce(ok({ ...HEALTHY, database_connected: false }))
    const { result } = renderHook(() => useBackendStatus())
    await advance(0)
    expect(result.current.state).toBe('DEGRADED')
    await advance(1000)
    expect(result.current.state).toBe('DEGRADED')
    expect(result.current.health?.database_connected).toBe(false)
  })

  it('stops polling on unmount', async () => {
    fetchMock.mockResolvedValue(new Response('bad gateway', { status: 502 }))
    const { unmount } = renderHook(() => useBackendStatus())
    await advance(0)
    unmount()
    const calls = fetchMock.mock.calls.length
    await advance(20000)
    expect(fetchMock.mock.calls.length).toBe(calls)
  })
})
