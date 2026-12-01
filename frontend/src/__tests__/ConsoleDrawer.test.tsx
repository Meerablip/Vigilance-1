import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ConsoleLauncher from '../components/ConsoleLauncher'
import { QUICK_COMMANDS } from '../features/console/commands'
import { CONSOLE_DEFAULT_WIDTH, clampConsoleWidth } from '../features/console/layout'
import type { CopilotResponse, PageId } from '../types/api'

const SUPPORTED = ['/why <incident_id>', '/incidents [level>=L3] [24h] [demo]', '/audit [<resource_id>]', '/model', '/health']

function answer(partial: Partial<CopilotResponse>): CopilotResponse {
  return {
    query: '',
    mode: 'deterministic',
    grounded: true,
    command: null,
    summary: '',
    blocks: [],
    citations: [],
    supported_commands: SUPPORTED,
    ...partial
  }
}

const INCIDENTS = answer({
  command: '/incidents',
  summary: '2 incident(s) matched.',
  blocks: [
    {
      type: 'table',
      title: 'Incidents',
      columns: ['id', 'threat_level', 'confidence_pct', 'workflow_status'],
      rows: [
        ['INC-2026-9041', 'L5', 91.5, 'pending_authorization'],
        ['INC-2026-9040', 'L2', 84.7, 'automated_dispatched']
      ]
    }
  ],
  citations: [
    { type: 'incident', id: 'INC-2026-9041', label: 'INC-2026-9041 L5 pending_authorization' },
    { type: 'incident', id: 'INC-2026-9040', label: 'INC-2026-9040 L2 automated_dispatched' }
  ]
})

const AUDIT = answer({
  command: '/audit',
  summary: '1 audit entry.',
  blocks: [{ type: 'text', title: 'Chain', text: 'Chain head is intact.' }],
  citations: [{ type: 'audit', id: 'AUD-4CB3CB46DD16', label: 'INCIDENT_CLASSIFIED_AND_ROUTED @ 2026-12-01T21:33:11.429876' }]
})

const MODEL = answer({
  command: '/model',
  summary: 'Vigil is loaded.',
  blocks: [
    {
      type: 'kv',
      title: 'Model',
      rows: [
        { key: 'repo', value: 'thebenmerlin/Vigil' },
        { key: 'sha256_verified', value: true },
        { key: 'calibration_points', value: null }
      ]
    }
  ],
  citations: [{ type: 'model_card', id: 'docs/MODEL_CARD.md', label: 'Vigil model card' }]
})

const UNGROUNDED = answer({ grounded: false, summary: 'Not answerable from records' })

const ROUTES: Record<string, CopilotResponse> = { '/incidents': INCIDENTS, '/audit': AUDIT, '/model': MODEL }

function Harness({ onNavigate, onOutside }: { onNavigate: (page: PageId) => void; onOutside?: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={onOutside}>
        Underlying map control
      </button>
      <ConsoleLauncher open={open} onOpenChange={setOpen} onNavigate={onNavigate} />
    </>
  )
}

function queriesSent(): string[] {
  return vi
    .mocked(fetch)
    .mock.calls.filter(([url]) => String(url).endsWith('/copilot/query'))
    .map(([, init]) => (JSON.parse(String((init as RequestInit).body)) as { query: string }).query)
}

const open = async () => {
  fireEvent.click(screen.getByTestId('console-launcher'))
  await screen.findByTestId('console-body')
}

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://localhost').pathname
      if (path === '/api/copilot/query') {
        const { query } = JSON.parse(String(init?.body)) as { query: string }
        if (query === '/boom') return Promise.resolve(new Response(JSON.stringify({ detail: 'copilot offline' }), { status: 500 }))
        const hit = ROUTES[query.split(' ')[0]]
        return Promise.resolve(new Response(JSON.stringify({ ...(hit ?? UNGROUNDED), query }), { status: 200 }))
      }
      return Promise.resolve(new Response('{}', { status: 404 }))
    })
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Operator Console launcher and drawer', () => {
  it('shows a fixed CONSOLE pill, and toggles a non-modal drawer open and closed', async () => {
    render(<Harness onNavigate={vi.fn()} />)
    const pill = screen.getByTestId('console-launcher')
    expect(pill).toHaveTextContent('CONSOLE')
    expect(pill).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByTestId('console-drawer')).toBeNull()

    await open()
    const drawer = screen.getByTestId('console-drawer')
    expect(pill).toHaveAttribute('aria-expanded', 'true')
    expect(drawer).toHaveStyle({ width: `${CONSOLE_DEFAULT_WIDTH}px` })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(drawer).not.toHaveAttribute('aria-modal')

    fireEvent.click(screen.getByRole('button', { name: 'Close console' }))
    expect(screen.queryByTestId('console-drawer')).toBeNull()
    expect(pill).toHaveFocus()

    await open()
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Console query' }), { key: 'Escape' })
    expect(screen.queryByTestId('console-drawer')).toBeNull()
    fireEvent.click(pill)
    expect(screen.getByTestId('console-drawer')).toBeInTheDocument()
    fireEvent.click(pill)
    expect(screen.queryByTestId('console-drawer')).toBeNull()
  })

  it('leaves the views underneath interactive while the drawer is open', async () => {
    const onOutside = vi.fn()
    render(<Harness onNavigate={vi.fn()} onOutside={onOutside} />)
    await open()
    fireEvent.click(screen.getByRole('button', { name: 'Underlying map control' }))
    expect(onOutside).toHaveBeenCalledTimes(1)
  })

  it('resizes from the handle by keyboard and by drag, never past half the viewport', async () => {
    render(<Harness onNavigate={vi.fn()} />)
    await open()
    const handle = screen.getByRole('separator', { name: 'Resize console' })
    const drawer = screen.getByTestId('console-drawer')
    const max = Math.floor(window.innerWidth * 0.5)

    fireEvent.keyDown(handle, { key: 'ArrowRight' })
    expect(drawer).toHaveStyle({ width: `${CONSOLE_DEFAULT_WIDTH - 24}px` })
    for (let i = 0; i < 20; i++) fireEvent.keyDown(handle, { key: 'ArrowLeft' })
    expect(drawer).toHaveStyle({ width: `${max}px` })
    expect(handle).toHaveAttribute('aria-valuenow', String(max))

    fireEvent.pointerDown(handle, { pointerId: 1, clientX: window.innerWidth - max })
    fireEvent.pointerMove(handle, { pointerId: 1, clientX: window.innerWidth - 400 })
    expect(drawer).toHaveStyle({ width: '400px' })
    fireEvent.pointerMove(handle, { pointerId: 1, clientX: 0 })
    expect(drawer).toHaveStyle({ width: `${max}px` })
    fireEvent.pointerUp(handle, { pointerId: 1 })
    fireEvent.pointerMove(handle, { pointerId: 1, clientX: window.innerWidth - 350 })
    expect(drawer).toHaveStyle({ width: `${max}px` })
  })

  it('clamps width to [320px, 50vw] and keeps the minimum on narrow screens', () => {
    expect(clampConsoleWidth(100, 1600)).toBe(320)
    expect(clampConsoleWidth(900, 1600)).toBe(800)
    expect(clampConsoleWidth(500, 1600)).toBe(500)
    expect(clampConsoleWidth(900, 500)).toBe(320)
  })

  it('offers the five quick commands and sends each one verbatim to POST /api/copilot/query', async () => {
    render(<Harness onNavigate={vi.fn()} />)
    await open()
    const quick = within(screen.getByTestId('console-quick'))
    expect(quick.getAllByRole('button').map((b) => b.textContent)).toEqual([...QUICK_COMMANDS])
    expect(QUICK_COMMANDS).toEqual(['/incidents', '/audit', '/model', '/health', '/why INC-2026-9041'])

    fireEvent.click(quick.getByRole('button', { name: '/incidents' }))
    await screen.findByTestId('console-grounded')
    fireEvent.click(quick.getByRole('button', { name: '/why INC-2026-9041' }))
    await waitFor(() => expect(queriesSent()).toEqual(['/incidents', '/why INC-2026-9041']))

    const [url, init] = vi.mocked(fetch).mock.calls[0]
    expect(String(url)).toBe('/api/copilot/query')
    expect((init as RequestInit).method).toBe('POST')
  })

  it('runs a typed slash command with Submit, and keeps Submit disabled for an empty query', async () => {
    render(<Harness onNavigate={vi.fn()} />)
    await open()
    const submit = screen.getByRole('button', { name: 'Submit' })
    expect(submit).toBeDisabled()
    fireEvent.change(screen.getByRole('textbox', { name: 'Console query' }), { target: { value: '/audit INC-2026-9041' } })
    expect(submit).toBeEnabled()
    fireEvent.click(submit)
    await screen.findByText('Chain head is intact.')
    expect(queriesSent()).toEqual(['/audit INC-2026-9041'])
  })

  it('renders a table block with tabular numbers and right-aligned numeric cells', async () => {
    render(<Harness onNavigate={vi.fn()} />)
    await open()
    fireEvent.click(screen.getByRole('button', { name: '/incidents' }))
    const table = await screen.findByRole('table')
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual([
      'id',
      'threat_level',
      'confidence_pct',
      'workflow_status'
    ])
    const rows = within(table).getAllByRole('row')
    expect(rows).toHaveLength(3)
    const cells = within(rows[1]).getAllByRole('cell')
    expect(cells.map((c) => c.textContent)).toEqual(['INC-2026-9041', 'L5', '91.5', 'pending_authorization'])
    expect(cells[2]).toHaveClass('num', 'r')
    expect(cells[0]).toHaveClass('mono')
    expect(screen.getByText('2 incident(s) matched.')).toBeInTheDocument()
  })

  it('renders kv rows, with null as a dash and booleans as text', async () => {
    render(<Harness onNavigate={vi.fn()} />)
    await open()
    fireEvent.click(screen.getByRole('button', { name: '/model' }))
    const block = await screen.findByRole('region', { name: 'Model' })
    const terms = within(block).getAllByRole('term').map((t) => t.textContent)
    const defs = within(block).getAllByRole('definition').map((d) => d.textContent)
    expect(terms).toEqual(['repo', 'sha256_verified', 'calibration_points'])
    expect(defs).toEqual(['thebenmerlin/Vigil', 'true', '-'])
  })

  it('renders citation chips and navigates to incidents, audit and model_health on click', async () => {
    const onNavigate = vi.fn()
    render(<Harness onNavigate={onNavigate} />)
    await open()

    fireEvent.click(screen.getByRole('button', { name: '/incidents' }))
    const incidentChip = await screen.findByRole('button', { name: '[INC-2026-9041]' })
    expect(screen.getByRole('button', { name: '[INC-2026-9040]' })).toBeInTheDocument()
    fireEvent.click(incidentChip)
    expect(onNavigate).toHaveBeenLastCalledWith('incidents')

    fireEvent.click(screen.getByRole('button', { name: '/audit' }))
    const auditChip = await screen.findByRole('button', { name: /^\[AUDIT\]/ })
    expect(auditChip).toHaveTextContent('AUD-4CB3CB46DD16')
    fireEvent.click(auditChip)
    expect(onNavigate).toHaveBeenLastCalledWith('audit')

    fireEvent.click(screen.getByRole('button', { name: '/model' }))
    fireEvent.click(await screen.findByRole('button', { name: '[MODEL_CARD]' }))
    expect(onNavigate).toHaveBeenLastCalledWith('model_health')
    expect(onNavigate).toHaveBeenCalledTimes(3)
    expect(screen.getByTestId('console-drawer')).toBeInTheDocument()
  })

  it('says Not answerable from records with the supported commands when the answer is not grounded', async () => {
    render(<Harness onNavigate={vi.fn()} />)
    await open()
    fireEvent.change(screen.getByRole('textbox', { name: 'Console query' }), { target: { value: 'what is the weather' } })
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }))

    const box = await screen.findByTestId('console-ungrounded')
    expect(within(box).getByText('Not answerable from records')).toBeInTheDocument()
    expect(screen.queryByTestId('console-grounded')).toBeNull()
    expect(screen.queryByTestId('citations')).toBeNull()
    const supported = within(screen.getByTestId('console-supported')).getAllByRole('button')
    expect(supported.map((b) => b.textContent)).toEqual(SUPPORTED)

    fireEvent.click(supported[3])
    expect(screen.getByRole('textbox', { name: 'Console query' })).toHaveValue('/model')
  })

  it('shows the server error instead of an answer when the request fails', async () => {
    render(<Harness onNavigate={vi.fn()} />)
    await open()
    fireEvent.change(screen.getByRole('textbox', { name: 'Console query' }), { target: { value: '/boom' } })
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }))
    expect(await screen.findByTestId('console-error')).toHaveTextContent('copilot offline')
    expect(screen.queryByTestId('console-grounded')).toBeNull()
  })

  it('renders error blocks and flags unknown block types rather than dropping them', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(
        JSON.stringify(
          answer({
            summary: 'Partial.',
            blocks: [
              { type: 'error', title: 'Lookup', text: 'Incident INC-0 not found' },
              { type: 'chart', title: 'x' }
            ]
          })
        ),
        { status: 200 }
      )
    )
    render(<Harness onNavigate={vi.fn()} />)
    await open()
    fireEvent.click(screen.getByRole('button', { name: '/health' }))
    const alerts = await screen.findAllByRole('alert')
    expect(alerts[0]).toHaveTextContent('Incident INC-0 not found')
    expect(alerts[1]).toHaveTextContent('Block type chart is not rendered')
  })
})
