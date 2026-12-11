import type { PageId } from '../types/api'

export type ScopeKind = 'live' | 'simulated' | 'demo' | 'local'

export interface ViewScope {
  scope: ScopeKind
  label: string
  detail: string
}

/** Exhaustive by construction: adding a PageId without an entry here fails the type check. */
export const VIEW_SCOPE: Record<PageId, ViewScope> = {
  operations: {
    scope: 'live',
    label: 'LIVE',
    detail: 'Vigil ONNX inference on real frames and live incident database'
  },
  sensors: {
    scope: 'live',
    label: 'LIVE',
    detail: 'Sensor registry, four sensor agents, the in-process event bus and the fusion engine'
  },
  intelligence: {
    scope: 'live',
    label: 'LIVE',
    detail: 'Auto-labels from dismissals, recurring-event clusters and the retraining loop'
  },
  incidents: { scope: 'live', label: 'LIVE', detail: 'Incident records read from the live database' },
  authorization: { scope: 'live', label: 'LIVE', detail: 'Pending authorization queue from the live database' },
  audit: { scope: 'live', label: 'LIVE', detail: 'Hash-chained audit log read from the live database' },
  detection_lab: { scope: 'live', label: 'LIVE', detail: 'Real Vigil ONNX inference on operator-supplied media' },
  model_health: { scope: 'live', label: 'LIVE', detail: 'Live /api/health and /api/model telemetry' },
  connected_systems: {
    scope: 'simulated',
    label: 'LOOPBACK',
    detail: 'Link status is simulated; dispatches get a real, measured ack from a loopback receiver'
  },
  demo: { scope: 'demo', label: 'DEMO', detail: 'Demo-tagged records, hidden from the default incident list' },
  settings: { scope: 'local', label: 'LOCAL', detail: 'Officer session and endpoint diagnostics for this browser' }
}

export function scopeFor(page: PageId): ViewScope {
  return VIEW_SCOPE[page]
}
