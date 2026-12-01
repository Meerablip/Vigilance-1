import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setSession } from '../api/session'
import { ApiError, api, buildHeaders, isWakeSignal } from '../api/client'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function lastCall() {
  const [url, init] = fetchMock.mock.calls.at(-1) as [string, RequestInit]
  return { url, init, headers: init.headers as Headers }
}

describe('API_BASE_URL', () => {
  it('defaults to /api', async () => {
    vi.stubEnv('VITE_API_URL', '')
    vi.stubEnv('VITE_API_BASE', '')
    vi.resetModules()
    const mod = await import('../api/client')
    expect(mod.API_BASE_URL).toBe('/api')
  })

  it('prefers VITE_API_URL, then VITE_API_BASE, and strips trailing slashes', async () => {
    vi.stubEnv('VITE_API_URL', 'https://space.example/api/')
    vi.stubEnv('VITE_API_BASE', 'https://other.example/api')
    vi.resetModules()
    expect((await import('../api/client')).API_BASE_URL).toBe('https://space.example/api')
    vi.stubEnv('VITE_API_URL', '')
    vi.resetModules()
    expect((await import('../api/client')).API_BASE_URL).toBe('https://other.example/api')
  })
})

describe('headers', () => {
  it('never sets Content-Type for FormData so the multipart boundary survives', () => {
    const headers = buildHeaders(new FormData(), { 'Content-Type': 'application/json' })
    expect(headers.has('Content-Type')).toBe(false)
  })

  it('sets JSON content type for string bodies and none for GET', () => {
    expect(buildHeaders('{}').get('Content-Type')).toBe('application/json')
    expect(buildHeaders(undefined).has('Content-Type')).toBe(false)
  })

  it('attaches the officer bearer token when a session exists', () => {
    setSession({ token: 'tok-1', email: 'a@b.c', name: null, role: null })
    expect(buildHeaders(undefined).get('Authorization')).toBe('Bearer tok-1')
  })
})

describe('requests', () => {
  it('posts detect as multipart with the documented fields', async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({ detections: [] })))
    await api.detect(new Blob(['x'], { type: 'image/jpeg' }), {
      feedId: 'UAV-FALCON-02',
      tripwireArmed: true,
      confThreshold: 0.4,
      zonePolygon: [
        [0.1, 0.1],
        [0.9, 0.1],
        [0.9, 0.9],
        [0.1, 0.9]
      ]
    })
    const { url, init, headers } = lastCall()
    expect(url).toMatch(/\/cv\/detect$/)
    expect(init.method).toBe('POST')
    expect(headers.has('Content-Type')).toBe(false)
    const form = init.body as FormData
    expect(form.get('feed_id')).toBe('UAV-FALCON-02')
    expect(form.get('tripwire_armed')).toBe('true')
    expect(form.get('conf_threshold')).toBe('0.4')
    expect(JSON.parse(String(form.get('zone_polygon')))).toHaveLength(4)
    expect(form.get('file')).toBeInstanceOf(Blob)
  })

  it('omits zone_polygon when fewer than 3 points', async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({})))
    await api.detect(new Blob(['x']), { feedId: 'F', tripwireArmed: false, confThreshold: 0.25, zonePolygon: null })
    expect((lastCall().init.body as FormData).has('zone_polygon')).toBe(false)
  })

  it('builds query strings and drops empty values', async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json([])))
    await api.incidents({ threat_level: 'L5', workflow_status: '', include_demo: true })
    expect(lastCall().url).toMatch(/\/incidents\/\?threat_level=L5&include_demo=true$/)
    await api.audit({ limit: 50, offset: 0, action: undefined })
    expect(lastCall().url).toMatch(/\/audit\?limit=50&offset=0$/)
  })

  it('sends JSON bodies for trigger-incident and decide', async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({})))
    await api.triggerIncident({ feed_id: 'F1', threat_level: 'L3' })
    expect(lastCall().headers.get('Content-Type')).toBe('application/json')
    expect(JSON.parse(String(lastCall().init.body))).toEqual({ feed_id: 'F1', threat_level: 'L3' })
    await api.decide('AUTH-1', { decision: 'approved', reason: 'ok', reviewer_identity: 'r' })
    expect(lastCall().url).toMatch(/\/authorizations\/AUTH-1\/decide$/)
  })

  it('reaches every backend route family', async () => {
    fetchMock.mockImplementation(() => Promise.resolve(json({})))
    await Promise.all([
      api.health(),
      api.model(),
      api.cvStatus(),
      api.cvFeeds(),
      api.incident('INC-1'),
      api.authorizationQueue(),
      api.auditVerify(),
      api.connectedStatus(),
      api.connectedMessages(),
      api.connectedPing('X'),
      api.copilot('status'),
      api.auth.systemStatus()
    ])
    const urls = fetchMock.mock.calls.map((c) => String(c[0]))
    for (const suffix of [
      '/health',
      '/model',
      '/cv/status',
      '/cv/feeds',
      '/incidents/INC-1',
      '/authorizations/queue',
      '/audit/verify',
      '/connected-systems/status',
      '/connected-systems/messages',
      '/connected-systems/ping',
      '/copilot/query',
      '/auth/system-status'
    ]) {
      expect(urls.some((u) => u.endsWith(suffix))).toBe(true)
    }
  })
})

describe('errors', () => {
  it('surfaces FastAPI string and validation-array details', async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: 'payload is not a decodable image' }, 400))
    await expect(api.health()).rejects.toMatchObject({ status: 400, message: 'payload is not a decodable image' })
    fetchMock.mockResolvedValueOnce(json({ detail: [{ msg: 'bad one' }, { msg: 'bad two' }] }, 422))
    await expect(api.health()).rejects.toMatchObject({ status: 422, message: 'bad one; bad two' })
  })

  it('classifies proxy wake responses as wake signals', async () => {
    fetchMock.mockResolvedValueOnce(new Response('<html>Bad Gateway</html>', { status: 502 }))
    const e1 = await api.health().catch((e: unknown) => e)
    expect(e1).toBeInstanceOf(ApiError)
    expect(isWakeSignal(e1)).toBe(true)

    fetchMock.mockResolvedValueOnce(new Response('<html>starting</html>', { status: 200 }))
    const e2 = await api.health().catch((e: unknown) => e)
    expect((e2 as ApiError).kind).toBe('non_json')
    expect(isWakeSignal(e2)).toBe(true)

    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    const e3 = await api.health().catch((e: unknown) => e)
    expect((e3 as ApiError).kind).toBe('network')
    expect(isWakeSignal(e3)).toBe(true)

    fetchMock.mockResolvedValueOnce(json({ detail: 'boom' }, 500))
    expect(isWakeSignal(await api.health().catch((e: unknown) => e))).toBe(false)
  })

  it('rethrows aborts untouched', async () => {
    fetchMock.mockRejectedValueOnce(new DOMException('aborted', 'AbortError'))
    await expect(api.health()).rejects.toMatchObject({ name: 'AbortError' })
  })
})
