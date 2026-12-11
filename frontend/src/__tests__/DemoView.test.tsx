import { setSession } from '../api/session'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactElement } from 'react'
import GeofenceBreach from '../features/feeds/GeofenceBreach'
import { useZone } from '../features/feeds/useZone'
import { BackendStatusContext } from '../hooks/backendStatusContext'
import type { BackendStatus } from '../hooks/useBackendStatus'
import type { AuthorizationItem, DetectResponse } from '../types/api'
import AuthorizationView from '../views/AuthorizationView'
import DemoView from '../views/DemoView'
import RUN_JSON from '../../public/demo/run.json?raw'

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

const RECORDED = JSON.parse(RUN_JSON) as { runs: { incident: { incident_id: string }; frame: { name: string } }[] }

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
      if (path === '/demo/run.json') return Promise.resolve(new Response(RUN_JSON, { status: 200 }))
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
const key = (k: string, init: KeyboardEventInit = {}) => fireEvent.keyDown(document.body, { key: k, ...init })

describe('Demo view: recorded walkthrough', () => {
  it('opens on the RECORDED tag and replays the saved run without touching the API', async () => {
    render(withBackend(<DemoView />))
    expect(await screen.findByTestId('recorded-tag')).toHaveTextContent('RECORDED')
    expect(screen.getByTestId('demo-stage')).toBeInTheDocument()
    expect(screen.getByTestId('demo-view')).toHaveAttribute('data-mode', 'recorded')

    const frame = screen.getByTestId('demo-frame')
    expect(frame).toHaveAttribute('data-crop', 'full')
    expect(within(frame).getByRole('img')).toHaveAttribute('src', '/videos/visdrone_sample.jpg')
    expect(screen.getByTestId('bbox-overlay')).toBeInTheDocument()
    expect(screen.getByTestId('demo-detections')).toHaveTextContent('82 found, 25 stored and drawn')
    expect(screen.getByTestId('step-indicator')).toHaveTextContent('Step 1 / 5')
    expect(apiCalls()).toHaveLength(0)
  })

  it('steps through all five recorded runs: crop, level, outcome and recorded /why', async () => {
    render(withBackend(<DemoView />))
    await screen.findByTestId('recorded-tag')
    const seen: Array<{ crop: string | null; level: string | null; outcome: string | null }> = []
    for (let i = 0; i < 5; i++) {
      expect(screen.getByTestId('step-indicator')).toHaveTextContent(`Step ${i + 1} / 5`)
      seen.push({
        crop: screen.getByTestId('demo-frame').getAttribute('data-crop'),
        level: screen.getByTestId('route-level').textContent,
        outcome: screen.getByTestId('route-outcome').getAttribute('data-outcome')
      })
      expect(screen.getByTestId('recorded-why')).toHaveTextContent(`/why ${RECORDED.runs[i].incident.incident_id}`)
      if (i < 4) fireEvent.click(screen.getByTestId('step'))
    }
    expect(seen).toEqual([
      { crop: 'full', level: 'L5', outcome: 'pending_authorization' },
      { crop: 'tl', level: 'L5', outcome: 'pending_authorization' },
      { crop: 'tr', level: 'L1', outcome: 'fallback_held' },
      { crop: 'bl', level: 'L5', outcome: 'fallback_held' },
      { crop: 'br', level: 'L2', outcome: 'automated_dispatched' }
    ])
    expect(screen.getByTestId('step')).toBeDisabled()
    expect(screen.getByTestId('route-outcome')).toHaveTextContent('AUTOMATED DISPATCHED')
    expect(screen.getByTestId('route-confidence')).toHaveTextContent('84.7% confidence')
    expect(apiCalls()).toHaveLength(0)
  })

  it('drives the same player from the keyboard', async () => {
    render(withBackend(<DemoView />))
    await screen.findByTestId('recorded-tag')
    key('ArrowRight')
    key('ArrowRight')
    expect(screen.getByTestId('step-indicator')).toHaveTextContent('Step 3 / 5')
    key('2')
    expect(screen.getByTestId('speed-2')).toHaveAttribute('aria-pressed', 'true')
    key(' ')
    expect(screen.getByTestId('autoplay')).toHaveAttribute('aria-pressed', 'true')
    key('r')
    expect(screen.getByTestId('step-indicator')).toHaveTextContent('Step 1 / 5')
    expect(screen.getByTestId('autoplay')).toHaveAttribute('aria-pressed', 'false')
  })

  it('verifies the whole recorded chain in the browser and reports CHAIN VALID', async () => {
    render(withBackend(<DemoView />))
    await screen.findByTestId('recorded-tag')
    expect(screen.queryByTestId('chain-verdict')).toBeNull()
    fireEvent.click(screen.getByTestId('verify-chain'))
    const verdict = await screen.findByTestId('chain-verdict')
    expect(verdict).toHaveTextContent('CHAIN VALID')
    expect(verdict).toHaveTextContent('5 entries')
    expect(verdict).toHaveTextContent('identical to the recorded verdict')
    expect(apiCalls()).toHaveLength(0)
  })

  it('shows a visible error, not placeholder data, when run.json cannot be loaded', async () => {
    vi.mocked(fetch).mockImplementationOnce(() => json({ detail: 'gone' }, 404))
    render(withBackend(<DemoView />))
    expect(await screen.findByTestId('recording-error')).toHaveTextContent('Recorded run unavailable (404)')
    expect(screen.queryByTestId('demo-frame')).toBeNull()
  })
})

describe('Demo view: live aerial runner', () => {
  it('mounts the aerial feed panel tagged LIVE and purges demo incidents with DELETE /api/incidents/demo', async () => {
    render(withBackend(<DemoView />))
    await screen.findByTestId('recorded-tag')
    fireEvent.click(screen.getByTestId('mode-live'))
    expect(screen.queryByTestId('recorded-tag')).toBeNull()
    expect(screen.getByTestId('live-tag')).toHaveTextContent('LIVE')
    expect(screen.getByTestId('aerial-feed-panel')).toBeInTheDocument()
    expect(screen.getByTestId('live-notice')).toHaveTextContent('thebenmerlin/vigil-footage')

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
