import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import { NAV } from '../config/navigation'

vi.mock('maplibre-gl', () => {
  class FakeMap {
    remove() {}
    flyTo() {}
  }
  class FakeMarker {
    setLngLat() {
      return this
    }
    addTo() {
      return this
    }
    remove() {}
  }
  const setWorkerUrl = () => {}
  return { Map: FakeMap, Marker: FakeMarker, setWorkerUrl, default: { Map: FakeMap, Marker: FakeMarker, setWorkerUrl } }
})

const HEALTH = {
  status: 'healthy',
  service: 'VIGILANCE Defense Core API',
  policy_version: 'VIGILANCE-1.0',
  database: 'sqlite',
  database_connected: true,
  uptime_s: 12,
  audit_chain_valid: true,
  model_loaded: true,
  model_repo: 'thebenmerlin/Vigil',
  model_sha256_prefix: 'c4737dbd42f0',
  timestamp: '2026-12-01T21:35:20+00:00'
}

const FEEDS = [
  { id: 'UAV-FALCON-02', name: 'UAV Falcon-02', view: 'aerial', detector_applicable: true },
  { id: 'CAM-NORTH-04', name: 'Checkpoint', view: 'ground', detector_applicable: false }
]

const ROUTES: Record<string, unknown> = {
  '/api/health': HEALTH,
  '/api/cv/feeds': FEEDS,
  '/api/incidents/': [],
  '/api/connected-systems/status': [],
  '/api/connected-systems/messages': [],
  '/api/auth/system-status': { is_initialized: true, recommended_admin_email: 'x', recommended_admin_name: 'y' }
}

beforeEach(() => {
  window.history.replaceState({}, '', '/')
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), 'http://localhost').pathname
      return Promise.resolve(
        path in ROUTES
          ? new Response(JSON.stringify(ROUTES[path]), { status: 200 })
          : new Response(JSON.stringify({ detail: 'not mocked' }), { status: 404 })
      )
    })
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const key = (k: string, init: KeyboardEventInit = {}) => fireEvent.keyDown(document.body, { key: k, ...init })

describe('Operations shell', () => {
  it('opens straight into Operations with no auth or MFA prompt', async () => {
    render(<App />)
    expect(await screen.findByTestId('operations-view')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.queryByText(/authenticator|MFA|sign in|password/i)).toBeNull()
    expect(screen.getByTestId('scope-badge')).toHaveAttribute('data-scope', 'live')
    expect(screen.getByTestId('main')).toHaveAttribute('data-page', 'operations')
  })

  it('renders the eleven-view rail with shortcut hints and marks the active view', async () => {
    render(<App />)
    const rail = screen.getByRole('navigation', { name: 'Primary' })
    const links = within(rail).getAllByRole('link')
    expect(links).toHaveLength(11)
    expect(links.map((l) => l.textContent)).toEqual(NAV.map((n) => `${n.label}g ${n.key}`))
    expect(screen.getByTestId('nav-operations')).toHaveAttribute('aria-current', 'page')
    await screen.findByTestId('operations-view')
  })

  it('shows backend warmup state, then READY with the model sha prefix', async () => {
    render(<App />)
    await waitFor(() => expect(screen.getByTestId('backend-state')).toHaveAttribute('data-state', 'READY'))
    expect(screen.getByTestId('model-sha')).toHaveTextContent('Vigil c4737dbd')
    expect(screen.getByTestId('model-sha')).not.toHaveTextContent('c4737dbd4')
    await screen.findByTestId('operations-view')
  })

  it('opens the command palette with Ctrl+K and closes it with Escape', async () => {
    render(<App />)
    await screen.findByTestId('operations-view')
    key('k', { ctrlKey: true })
    const palette = await screen.findByTestId('command-palette')
    expect(within(palette).getByRole('textbox', { name: 'Command' })).toBeInTheDocument()
    fireEvent.keyDown(palette, { key: 'Escape' })
    expect(screen.queryByTestId('command-palette')).toBeNull()
  })

  it('runs a palette command by typing and pressing Enter', async () => {
    render(<App />)
    await screen.findByTestId('operations-view')
    key('k', { metaKey: true })
    const input = await screen.findByRole('textbox', { name: 'Command' })
    fireEvent.change(input, { target: { value: 'audit' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(await screen.findByTestId('audit-view')).toBeInTheDocument()
    expect(window.location.pathname).toBe('/audit')
  })

  it('navigates with g-sequences and updates the scope badge per view', async () => {
    render(<App />)
    await screen.findByTestId('operations-view')

    key('g')
    key('i')
    expect(await screen.findByTestId('incidents-view')).toBeInTheDocument()
    expect(window.location.pathname).toBe('/incidents')
    expect(screen.getByTestId('scope-badge')).toHaveAttribute('data-scope', 'live')

    key('g')
    key('c')
    expect(await screen.findByTestId('connected-systems-view')).toBeInTheDocument()
    expect(screen.getByTestId('scope-badge')).toHaveAttribute('data-scope', 'simulated')
    expect(screen.getByTestId('simulated-banner')).toBeInTheDocument()

    key('g')
    key('d')
    expect(await screen.findByTestId('demo-view')).toBeInTheDocument()
    expect(screen.getByTestId('scope-badge')).toHaveAttribute('data-scope', 'demo')
    expect(screen.getByTestId('demo-stage')).toBeInTheDocument()
  })

  it('keeps sign-in inside Settings only', async () => {
    render(<App />)
    await screen.findByTestId('operations-view')
    expect(screen.queryByTestId('officer-signin')).toBeNull()
    key('g')
    key('s')
    expect(await screen.findByTestId('officer-signin')).toBeInTheDocument()
    expect(screen.getByTestId('scope-badge')).toHaveAttribute('data-scope', 'local')
  })

  it('shows keyboard help on ? and ignores shortcuts while typing in a field', async () => {
    render(<App />)
    await screen.findByTestId('operations-view')
    key('?')
    expect(await screen.findByTestId('shortcut-help')).toBeInTheDocument()
    fireEvent.keyDown(screen.getByTestId('command-palette'), { key: 'Escape' })

    key('k', { ctrlKey: true })
    const input = await screen.findByRole('textbox', { name: 'Command' })
    fireEvent.keyDown(input, { key: 'g' })
    fireEvent.keyDown(input, { key: 'i' })
    expect(window.location.pathname).toBe('/')
  })

  it('opens the console drawer from the launcher', async () => {
    render(<App />)
    await screen.findByTestId('operations-view')
    expect(screen.queryByTestId('console-drawer')).toBeNull()
    fireEvent.click(screen.getByTestId('console-launcher'))
    expect(screen.getByTestId('console-drawer')).toBeInTheDocument()
    expect(screen.getByTestId('console-drawer-body')).toBeInTheDocument()
  })

  it('toggles the console with Ctrl+J while Ctrl+K stays the palette', async () => {
    render(<App />)
    await screen.findByTestId('operations-view')
    expect(screen.getByTestId('console-launcher')).toHaveTextContent('Ctrl+J')
    const shell = screen.getByTestId('shell')
    expect(shell.style.getPropertyValue('--console-w')).toBe('0px')
    key('j', { ctrlKey: true })
    expect(screen.getByTestId('console-drawer')).toBeInTheDocument()
    expect(shell.style.getPropertyValue('--console-w')).toBe('480px')
    expect(screen.queryByTestId('command-palette')).toBeNull()
    key('j', { metaKey: true })
    expect(screen.queryByTestId('console-drawer')).toBeNull()
    expect(shell.style.getPropertyValue('--console-w')).toBe('0px')
    key('k', { ctrlKey: true })
    expect(await screen.findByTestId('command-palette')).toBeInTheDocument()
    expect(screen.queryByTestId('console-drawer')).toBeNull()
  })

  it('never fabricates detections or incident ids before a real response', async () => {
    render(<App />)
    await screen.findByTestId('aerial-feed-panel')
    expect(screen.getByTestId('stat-detections')).toHaveTextContent('-')
    expect(screen.getByTestId('raise-incident')).toBeDisabled()
    expect(screen.getByTestId('raise-incident')).toHaveTextContent('RAISE -- INCIDENT')
    expect(screen.queryByText(/INC-\d{4}/)).toBeNull()
  })
})
