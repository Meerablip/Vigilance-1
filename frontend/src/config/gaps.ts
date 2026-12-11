import type { BuildStatus } from './status'

export type GapGroup = 'design' | 'partial' | 'found'
export type GapAnim = 'persistence' | 'zone' | 'autolabel' | 'cluster' | 'retrain'

export interface Gap {
  id: string
  title: string
  status: BuildStatus
  group: GapGroup
  what: string
  tech: string
  anim?: GapAnim
}

/** Single source for the gap wall and the closing counters. */
export const GAPS: readonly Gap[] = [
  { id: 'bus', title: 'Message bus + fusion engine', status: 'design', group: 'design', what: 'Streams every sensor event and fuses them per track', tech: 'Kafka topics, Flink windowed joins' },
  { id: 'radar', title: 'Radar agent', status: 'design', group: 'design', what: 'Classifies radar returns', tech: 'Small CNN on MSTAR, not trained' },
  { id: 'ground', title: 'Ground-signal agent', status: 'design', group: 'design', what: 'Flags anomalies in ground and industrial signals', tech: 'LSTM autoencoder on SWaT, not trained' },
  { id: 'arbitrator', title: 'Arbitrator', status: 'design', group: 'design', what: 'Decides when sensors disagree and sets the flag', tech: 'Today the caller supplies sensor_disagreement' },
  { id: 'xai', title: 'SHAP + saliency explanations', status: 'design', group: 'design', what: 'Shows which pixels and features drove a call', tech: 'Grad-CAM on the detector, SHAP on fusion' },
  { id: 'persistence', title: 'Persistence filter', status: 'design', group: 'design', what: 'Drops one-frame flickers before they alert', tech: 'N-of-M frames per track', anim: 'persistence' },
  { id: 'zone', title: 'Zone-aware sensitivity', status: 'design', group: 'design', what: 'Different thresholds per zone', tech: 'Per-zone policy table', anim: 'zone' },
  { id: 'autolabel', title: 'Auto-labelling of dismissed patterns', status: 'design', group: 'design', what: 'Turns dismissals into training labels', tech: 'Dismissal reason to label queue', anim: 'autolabel' },
  { id: 'cluster', title: 'Recurring-event clustering', status: 'design', group: 'design', what: 'Groups events by time and approach path', tech: 'DBSCAN over time and heading', anim: 'cluster' },
  { id: 'retrain', title: 'Retraining loop', status: 'design', group: 'design', what: 'Label, train, evaluate, pin SHA, deploy', tech: 'Kaggle/Colab job, manifest gate', anim: 'retrain' },
  { id: 'roles8', title: 'Full eight-role set', status: 'design', group: 'design', what: 'Commander, Field Responder, ML Engineer', tech: 'Five roles exist as labels only' },
  { id: 'dash', title: 'Dashboard and map', status: 'partial', group: 'partial', what: 'Nine views, no incident playback', tech: 'Markers sit at sector anchors, not real positions' },
  { id: 'registry', title: 'Sensor registry', status: 'partial', group: 'partial', what: 'Seed data only', tech: 'No sensors API and no screen to view or edit it' },
  { id: 'dispatch', title: 'Connected systems', status: 'simulated', group: 'partial', what: 'Dispatch acknowledgement is fabricated', tech: 'Ack written at a fixed +138 ms' },
  { id: 'input', title: 'Sensor input', status: 'partial', group: 'partial', what: 'Images and sampled video frames only', tech: 'No live multi-sensor feed' },
  { id: 'rbac', title: 'Role enforcement', status: 'partial', group: 'found', what: 'Decision, invite and dispatch endpoints need no token', tech: 'required_role is stored, never checked' },
  { id: 'reviewer', title: 'Reviewer identity', status: 'partial', group: 'found', what: 'Free text, not taken from the session', tech: 'Dual officer only checks a 3+ char name' },
  { id: 'flag', title: 'Disagreement flag not stored', status: 'partial', group: 'found', what: 'Incident does not keep sensor_disagreement', tech: 'Copilot /why infers it' },
  { id: 'deadline', title: 'Decision deadlines', status: 'partial', group: 'found', what: 'Fixed 12 / 5 / 25 minutes', tech: 'No live countdown or expiry' },
  { id: 'basemap', title: 'Basemap', status: 'partial', group: 'found', what: 'Water polygons and graticule only', tech: 'No labels or borders (keyless tiles)' },
  { id: 'reject', title: 'REJECT label', status: 'partial', group: 'found', what: 'Button reads REJECT', tech: 'Value sent is dismissed' },
  { id: 'e2e', title: 'End-to-end tests', status: 'partial', group: 'found', what: 'Playwright spec targets the old nav', tech: 'Unit tests are current' },
  { id: 'auth-shapes', title: 'Login / MFA client', status: 'partial', group: 'found', what: 'Response shapes not verified', tech: 'Client reads token or access_token' },
  { id: 'ratelimit', title: 'Copilot rate limit', status: 'partial', group: 'found', what: 'Keys on X-Forwarded-For', tech: 'Abuse brake, not security' },
  { id: 'coldstart', title: 'Live inference cold start', status: 'partial', group: 'found', what: 'Free Space sleeps when idle', tech: 'Demo defaults to the recorded run' }
]

/** What is really running, shown live in the tour. */
export const BUILT_FEATURES: readonly string[] = [
  'Vigil YOLO11s detector, ONNX, SHA-256 pinned',
  'Tripwire geofence and incident raise',
  'Threat Policy Engine (L1 to L5, fallback below 75%)',
  'Human authorization queue with L5 dual officer',
  'SHA-256 hash-chained audit log + in-browser verify',
  'Grounded Operator Console (/why, /model, /audit)',
  'Recorded + live demo runner',
  'Officer bootstrap, MFA and invites',
  'Nine-view operations console'
]

export function gapCounts() {
  return {
    built: BUILT_FEATURES.length,
    partial: GAPS.filter((g) => g.status === 'partial' || g.status === 'simulated').length,
    design: GAPS.filter((g) => g.status === 'design').length
  }
}
