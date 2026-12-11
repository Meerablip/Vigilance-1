import { Suspense, lazy } from 'react'
import type { ComponentType, LazyExoticComponent } from 'react'
import ShellLayout from './components/ShellLayout'
import { BackendStatusContext } from './hooks/backendStatusContext'
import { useBackendStatus } from './hooks/useBackendStatus'
import { useRoute } from './hooks/useRoute'
import type { PageId } from './types/api'

/** Every view is its own chunk; maplibre-gl is pulled in by Operations only. */
const VIEWS: Record<PageId, LazyExoticComponent<ComponentType>> = {
  operations: lazy(() => import('./views/OperationsView')),
  sensors: lazy(() => import('./views/SensorsView')),
  intelligence: lazy(() => import('./views/IntelligenceView')),
  incidents: lazy(() => import('./views/IncidentsView')),
  authorization: lazy(() => import('./views/AuthorizationView')),
  audit: lazy(() => import('./views/AuditView')),
  detection_lab: lazy(() => import('./views/DetectionLabView')),
  model_health: lazy(() => import('./views/ModelHealthView')),
  connected_systems: lazy(() => import('./views/ConnectedSystemsView')),
  demo: lazy(() => import('./views/DemoView')),
  settings: lazy(() => import('./views/SettingsView'))
}

export default function App() {
  const status = useBackendStatus()
  const { page, navigate } = useRoute()
  const View = VIEWS[page]

  return (
    <BackendStatusContext.Provider value={status}>
      <ShellLayout page={page} onNavigate={navigate}>
        <Suspense fallback={<p className="dim view__loading">Loading view</p>}>
          <View key={page} />
        </Suspense>
      </ShellLayout>
    </BackendStatusContext.Provider>
  )
}
