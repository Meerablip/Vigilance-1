import type { PageId } from '../types/api'

export const PAGE_IDS = [
  'operations',
  'sensors',
  'intelligence',
  'incidents',
  'authorization',
  'audit',
  'detection_lab',
  'model_health',
  'connected_systems',
  'demo',
  'settings'
] as const satisfies readonly PageId[]

export interface NavEntry {
  id: PageId
  label: string
  path: string
  /** Second key of the `g <key>` go-to sequence. */
  key: string
}

export const NAV: readonly NavEntry[] = [
  { id: 'operations', label: 'Operations', path: '/', key: 'o' },
  { id: 'sensors', label: 'Sensors & Fusion', path: '/sensors', key: 'f' },
  { id: 'intelligence', label: 'Intelligence', path: '/intelligence', key: 'n' },
  { id: 'incidents', label: 'Incidents', path: '/incidents', key: 'i' },
  { id: 'authorization', label: 'Authorization', path: '/authorization', key: 'a' },
  { id: 'audit', label: 'Audit', path: '/audit', key: 'u' },
  { id: 'detection_lab', label: 'Detection Lab', path: '/detection-lab', key: 'l' },
  { id: 'model_health', label: 'Model Health', path: '/model-health', key: 'm' },
  { id: 'connected_systems', label: 'Connected Systems', path: '/connected-systems', key: 'c' },
  { id: 'demo', label: 'Demo', path: '/demo', key: 'd' },
  { id: 'settings', label: 'Settings', path: '/settings', key: 's' }
]

export function pageFromPath(pathname: string): PageId {
  const clean = pathname.replace(/\/+$/, '') || '/'
  if (clean === '/operations') return 'operations'
  return NAV.find((n) => n.path === clean)?.id ?? 'operations'
}

export function pathForPage(id: PageId): string {
  return NAV.find((n) => n.id === id)?.path ?? '/'
}

/** Navigate from anywhere (views, tests) without threading a callback; useRoute listens for popstate. */
export function goTo(id: PageId): void {
  const path = pathForPage(id)
  if (window.location.pathname !== path) window.history.pushState({}, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}
