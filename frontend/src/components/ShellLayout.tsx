import { Activity, Brain, Crosshair, Radar, CirclePlay, Network, ScanSearch, ScrollText, Settings, ShieldCheck, TriangleAlert } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { Suspense, lazy, useEffect, useMemo, useState } from 'react'
import type { CSSProperties, ReactNode } from 'react'
import { setSession } from '../api/session'
import { NAV } from '../config/navigation'
import { ROLES } from '../config/roles'
import { useBackend } from '../hooks/backendStatusContext'
import { useGlobalShortcuts } from '../hooks/useGlobalShortcuts'
import { useOfficerSession } from '../hooks/useOfficerSession'
import type { PageId } from '../types/api'
import CommandPalette from './CommandPalette'
import type { PaletteAction } from './CommandPalette'
import ConsoleLauncher from './ConsoleLauncher'
import TelemetryStrip from './TelemetryStrip'
import { startTour, useTour } from '../features/tour/tourStore'

const TourOverlay = lazy(() => import('../features/tour/TourOverlay'))

const ICONS: Record<PageId, LucideIcon> = {
  operations: Crosshair,
  sensors: Radar,
  intelligence: Brain,
  incidents: TriangleAlert,
  authorization: ShieldCheck,
  audit: ScrollText,
  detection_lab: ScanSearch,
  model_health: Activity,
  connected_systems: Network,
  demo: CirclePlay,
  settings: Settings
}

interface Props {
  page: PageId
  onNavigate: (page: PageId) => void
  children: ReactNode
}

export default function ShellLayout({ page, onNavigate, children }: Props) {
  const backend = useBackend()
  const session = useOfficerSession()
  const [overlay, setOverlay] = useState<'palette' | 'help' | null>(null)
  const [consoleOpen, setConsoleOpen] = useState(false)
  const [consoleReserve, setConsoleReserve] = useState(0)
  const tour = useTour()

  // `?tour=<scene>` reopens the guided tour at a scene (1-based), e.g. after a reload mid-presentation.
  useEffect(() => {
    const n = Number(new URLSearchParams(window.location.search).get('tour'))
    if (n > 0) startTour(n - 1)
  }, [])

  useGlobalShortcuts({
    onNavigate,
    onPalette: () => setOverlay((o) => (o === 'palette' ? null : 'palette')),
    onHelp: () => setOverlay('help'),
    onConsole: () => setConsoleOpen((o) => !o)
  })

  const { refresh } = backend
  const actions = useMemo<PaletteAction[]>(
    () => [
      { id: 'act:tour', label: 'Start guided tour', hint: 'Esc exits', run: () => startTour(0) },
      { id: 'act:recheck', label: 'Re-check backend health', run: refresh },
      { id: 'act:console', label: 'Toggle Operator Console', hint: 'Ctrl+J', run: () => setConsoleOpen((o) => !o) },
      { id: 'act:help', label: 'Show keyboard shortcuts', hint: '?', run: () => setOverlay('help') },
      ...(session ? [{ id: 'act:signout', label: 'Sign out officer', run: () => setSession(null) }] : [])
    ],
    [refresh, session]
  )

  return (
    <div className="shell" data-testid="shell" style={{ '--console-w': `${consoleReserve}px` } as CSSProperties}>
      <nav className="rail" aria-label="Primary" data-testid="rail">
        <div className="rail__brand">VIGILANCE</div>
        <ul className="rail__list">
          {NAV.filter((n) => {
            const role = ROLES.find((r) => r.id === session?.role)
            return !role || role.views.includes(n.id) || n.id === 'settings' || n.id === 'demo'
          }).map((n) => {
            const Icon = ICONS[n.id]
            return (
              <li key={n.id}>
                <a
                  href={n.path}
                  className="rail__link"
                  aria-current={page === n.id ? 'page' : undefined}
                  data-testid={`nav-${n.id}`}
                  onClick={(e) => {
                    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
                    e.preventDefault()
                    onNavigate(n.id)
                  }}
                >
                  <Icon size={15} aria-hidden="true" />
                  <span className="rail__label">{n.label}</span>
                  <kbd aria-label={`shortcut g then ${n.key}`}>g {n.key}</kbd>
                </a>
              </li>
            )
          })}
        </ul>
      </nav>
      <TelemetryStrip page={page} onPalette={() => setOverlay('palette')} />
      <main className="main" id="main" data-testid="main" data-page={page}>
        {children}
      </main>
      <ConsoleLauncher open={consoleOpen} onOpenChange={setConsoleOpen} onNavigate={onNavigate} onReserve={setConsoleReserve} />
      {tour.active && (
        <Suspense fallback={null}>
          <TourOverlay onNavigate={onNavigate} onConsole={setConsoleOpen} />
        </Suspense>
      )}
      <CommandPalette mode={overlay} onClose={() => setOverlay(null)} onNavigate={onNavigate} actions={actions} />
    </div>
  )
}
