import { setSession } from '../api/session'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactElement } from 'react'
import GeofenceBreach from '../features/feeds/GeofenceBreach'
import { useZone } from '../features/feeds/useZone'
import { BackendStatusContext } from '../hooks/backendStatusContext'
import type { BackendStatus } from '../hooks/useBackendStatus'
import type { AuthorizationItem, DetectResponse } from '../types/api'
import AuthorizationView from '../views/AuthorizationView'
import DemoView from '../views/DemoView'

const READY: BackendStatus = {
  state: 'READY',
  elapsedSeconds: 0,
  modelLoaded: true,
  sha256Prefix: 'c4737dbd42f0',
  uptimeS: 12,
  health: null,
  lastError: null,
  attempts: 1,
  refresh: () => {}
}

const withBackend = (ui: ReactElement) => <BackendStatusContext.Provider value={READY}>{ui}</BackendStatusContext.Provider>

const FEEDS = [{ id: 'UAV-FALCON-02', name: 'UAV Falcon-02', view: 'aerial', detector_applicable: true }]

interface Call {
  method: string
  path: string
  body: unknown
}
let calls: Call[] = []

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status }))
}

beforeEach(() => {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://localhost').pathname
      const method = init?.method ?? 'GET'
      calls.push({ method, path, body: typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body })
      if (path === '/api/cv/feeds') return json(FEEDS)
      if (path === '/api/health') return json({ status: 'healthy', model_loaded: true, model_sha256_prefix: 'c4737dbd42f0' })
      if (path === '/api/cv/trigger-incident') return json({ incident_id: 'INC-2026-AAAAAA' })
      if (path === '/api/incidents/demo' && method === 'DELETE') return json({ deleted: 3, older_than_hours: null })
      if (path === '/api/authorizations/queue') return json([AUTH_ROW])
      if (path.endsWith('/decide')) return json({ success: true })
      return json({ detail: 'not mocked' }, 404)
    })
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const apiCalls = () => calls.filter((c) => c.path.startsWith('/api/'))

describe('Demo view: live aerial runner', () => {
  it('opens on the tour launcher and the aerial feed panel tagged LIVE and purges demo incidents with DELETE /api/incidents/demo', async () => {
    render(withBackend(<DemoView />))
    expect(await screen.findByTestId('live-tag')).toHaveTextContent('LIVE')
    expect(screen.getByTestId('tour-hero')).toBeInTheDocument()
    expect(screen.getByTestId('aerial-feed-panel')).toBeInTheDocument()
    expect(screen.getByTestId('live-notice')).toHaveTextContent('bundled drone footage')

    fireEvent.click(screen.getByTestId('purge-demo'))
    await waitFor(() => expect(screen.getByTestId('purge-feedback')).toHaveTextContent('Purged 3 demo incident(s)'))
    expect(apiCalls().find((c) => c.method === 'DELETE')).toMatchObject({ path: '/api/incidents/demo' })
  })
})

const DETECTION: DetectResponse = {
  feed_id: 'UAV-FALCON-02',
  model: { repo: 'thebenmerlin/Vigil', revision: 'aac4a326', version: 'c4737dbd42f0', sha256_prefix: 'c4737dbd42f0', calibrated: true },
  image: { width: 1920, height: 1080 },
  input_hw: [640, 640],
  conf_threshold: 0.25,
  detections: [],
  detections_count: 4,
  tripwire: { armed: true, zone_defined: true, breach: true, breach_count: 2 },
  threat_level: 'L3',
  confidence_pct: 81.2,
  summary: '4 detection(s): 4 car',
  latency_ms: 300,
  inference_ms: 280,
  timestamp: '2026-12-02T10:00:00'
}

function Raise({ source }: { source?: 'demo' }) {
  const zone = useZone()
  return <GeofenceBreach zone={zone} result={DETECTION} feedId="UAV-FALCON-02" incidentSource={source} />
}

describe('incident source tagging', () => {
  it.each([
    ['demo', 'demo'],
    [undefined, 'operational']
  ] as const)('raises with source=%s as %s', async (prop, expected) => {
    render(<Raise source={prop} />)
    fireEvent.click(screen.getByTestId('raise-incident'))
    fireEvent.click(screen.getByTestId('raise-incident'))
    await screen.findByText('Incident INC-2026-AAAAAA recorded')
    expect(apiCalls().find((c) => c.path === '/api/cv/trigger-incident')?.body).toMatchObject({
      source: expected,
      threat_level: 'L3',
      detections_count: 4
    })
  })
})

const AUTH_ROW: AuthorizationItem = {
  auth_id: 'AUTH-1',
  incident_id: 'INC-2026-9041',
  threat_level: 'L3',
  summary: 'Perimeter breach',
  description: 'Vehicle in restricted zone',
  confidence: 88,
  uncertainty_score: 12,
  location_id: 'LOC-NORTH-01',
  sensors_contributing: ['UAV-FALCON-02'],
  required_role: 'administrator',
  workflow_status: 'pending_authorization',
  authorization_status: 'pending',
  decision_reason: null,
  policy_version: 'VIGILANCE-1.0',
  created_at: '2026-12-02T10:00:00',
  deadline_minutes_remaining: 30
}

describe('Authorization decision value', () => {
  it('sends the backend enum value dismissed (not rejected) for the dismiss action', async () => {
    setSession({ token: 't', email: 'officer@example.test', name: null, role: 'supervisor' })
    render(<AuthorizationView />)
    await screen.findByTestId('auth-selected')
    fireEvent.click(screen.getByRole('button', { name: /DISMISS/ }))
    fireEvent.change(screen.getByTestId('decision-reason'), { target: { value: 'Not a threat' } })
    fireEvent.change(screen.getByTestId('decision-reviewer'), { target: { value: 'officer@example.test' } })
    fireEvent.click(screen.getByTestId('decision-confirm'))
    await screen.findByText('AUTH-1 dismissed')
    const decide = apiCalls().find((c) => c.path === '/api/authorizations/AUTH-1/decide')
    expect(decide?.method).toBe('POST')
    expect(decide?.body).toMatchObject({ decision: 'dismissed', reason: 'Not a threat' })
    expect(JSON.stringify(decide?.body)).not.toContain('rejected')
  })
})
