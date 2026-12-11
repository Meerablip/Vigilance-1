import type { PageId } from '../../types/api'
import type { BuildStatus } from '../../config/status'
import type { RoleId } from '../../config/roles'

export type StageId =
  | 'title'
  | 'architecture'
  | 'sensors'
  | 'policy'
  | 'roles'
  | 'dispatch'
  | 'audit'
  | 'saliency'
  | 'gaps'
  | 'closing'

export type TourAction = { click: string } | { console: string } | { closeConsole: true }

export interface Step {
  title: string
  body: string
  /** Real element to spotlight, by data-testid. */
  target?: string
  /** Full-screen blurred concept stage; `beat` is passed to it. */
  stage?: StageId
  beat?: number
  page?: PageId
  actions?: readonly TourAction[]
  /** Nav-rail role lens (design preview). */
  lens?: readonly RoleId[]
  /** Animated ghost marker inside the spotlight (map scene). */
  ghost?: boolean
  /** Status of this step when it differs from the scene. */
  status?: BuildStatus
  autoMs?: number
}

export interface Scene {
  id: string
  title: string
  status: BuildStatus | 'intro'
  steps: readonly Step[]
}

export const SCENES: readonly Scene[] = [
  {
    id: 'title',
    title: 'Vigilance',
    status: 'intro',
    steps: [
      { stage: 'title', beat: 0, title: 'Vigilance: human-supervised perimeter defense', body: 'AI detects and ranks threats. Humans authorize anything consequential. Every action is hash-chained.' },
      { stage: 'title', beat: 1, title: 'How to read this demo', body: 'Every scene carries one honest label: BUILT, PARTIAL, SIMULATED or DESIGN ONLY.' }
    ]
  },
  {
    id: 'architecture',
    title: 'Architecture',
    status: 'partial',
    steps: [
      { stage: 'architecture', beat: 0, title: 'End-to-end pipeline', body: 'Solid green paths carry real data today. Dashed paths are designed but not built.' },
      { stage: 'architecture', beat: 1, title: 'Sensing and agents', body: 'Only the vision agent runs: YOLO11s exported to ONNX. Radar (MSTAR CNN) and ground-signal (SWaT LSTM autoencoder) agents are not trained.' },
      { stage: 'architecture', beat: 2, title: 'Decision core', body: 'Bus, fusion and arbitrator are design only. The Threat Policy Engine and the human authorization queue are built.' },
      { stage: 'architecture', beat: 3, title: 'Outputs', body: 'Every decision lands in the SHA-256 audit chain (built). Connected systems are a simulator.' }
    ]
  },
  {
    id: 'sensors',
    title: 'Sensors',
    status: 'partial',
    steps: [
      { stage: 'sensors', beat: 0, title: 'Multi-sensor perimeter', body: 'Five sensors are seeded in the database: optical, radar and acoustic.' },
      { stage: 'sensors', beat: 1, title: 'What feeds the model today', body: 'Input is images and sampled video frames only. There is no live multi-sensor feed.' },
      { stage: 'sensors', beat: 2, title: 'When sensors disagree', body: 'The camera sees a person and the radar sees nothing. The arbitrator that should decide is design only.', status: 'design' }
    ]
  },
  {
    id: 'operations',
    title: 'Operations',
    status: 'partial',
    steps: [
      { page: 'operations', target: 'tactical-map', title: 'Tactical map', body: 'Incidents come from the live database. Markers sit at sector anchors, not at real positions.' },
      { page: 'operations', target: 'tactical-map', ghost: true, status: 'design', title: 'Geolocated fix (design)', body: 'Designed: place each track at its fused position. Today a marker only tells you the sector.' },
      { page: 'operations', target: 'aerial-feed-panel', status: 'built', title: 'Aerial feed', body: 'Frames go to POST /api/cv/detect. Boxes and the tripwire zone are drawn from the real response.' }
    ]
  },
  {
    id: 'detection',
    title: 'Detection',
    status: 'built',
    steps: [
      { page: 'demo', actions: [{ click: 'mode-recorded' }], target: 'demo-frame', title: 'Recorded live run', body: 'Saved responses from the live Space. Boxes, tripwire and routing are replayed exactly, with no network needed.' },
      { page: 'demo', actions: [{ click: 'step' }], target: 'demo-frame', title: 'Next frame', body: 'Each frame was sent to the real detector. The breach state comes from the tripwire polygon.' },
      { page: 'demo', target: 'demo-frame-stats', title: 'Evidence per frame', body: 'Detection count, inference milliseconds, image SHA-256 and the pinned model SHA.' },
      { page: 'demo', target: 'recorded-provenance', title: 'Provenance', body: 'The run states where, when and with which model it was recorded.' }
    ]
  },
  {
    id: 'policy',
    title: 'Policy engine',
    status: 'built',
    steps: [
      { page: 'demo', target: 'routing-summary', title: 'ThreatPolicyEngine routing', body: 'Level, confidence, the rule applied and the threshold, for this exact frame.' },
      { stage: 'policy', beat: 0, title: 'The rules', body: 'Rules run in priority order: fallback first, then auto-dispatch for L1-L2, then human review for L3-L5.' },
      { stage: 'policy', beat: 1, title: 'A real incident through the tree', body: 'This token carries the recorded run\'s level and confidence.' },
      { stage: 'policy', beat: 2, status: 'design', title: 'Who sets sensor_disagreement?', body: 'Today the caller supplies the flag and nothing computes it. That is the arbitrator\'s job (design only).' }
    ]
  },
  {
    id: 'roles',
    title: 'Roles',
    status: 'partial',
    steps: [
      { stage: 'roles', beat: 0, title: 'Eight roles in four layers', body: 'Five exist in the backend as role labels. Commander, Field Responder and ML Engineer are design only.' },
      { stage: 'roles', beat: 1, title: 'L5 escalation path', body: 'An L5 needs two officers. The incident travels up and the auditor verifies the chain.' },
      { target: 'rail', lens: ['operator', 'auditor', 'ml_engineer', 'administrator'], status: 'design', autoMs: 10000, title: 'Role lens (design preview)', body: 'What each role would see. This is a preview and is not enforced.' },
      { stage: 'roles', beat: 2, title: 'Honest gap: enforcement', body: 'Roles are stored labels. Decision endpoints do not check a token or required_role, and reviewer names are free text.' }
    ]
  },
  {
    id: 'authorization',
    title: 'Authorization',
    status: 'built',
    steps: [
      { page: 'authorization', target: 'auth-queue', title: 'Human-in-the-loop queue', body: 'L3 and above, plus every low-confidence call, waits here for an officer.' },
      { page: 'authorization', actions: [{ click: 'auth-row' }], target: 'decision-reason', title: 'Mandatory justification', body: 'No decision is accepted without a written reason. It goes into the audit chain.' },
      { page: 'authorization', target: 'decision-second', title: 'Dual-officer rule for L5', body: 'L5 approval needs a second officer. Deadlines are fixed per level, not a live countdown.', status: 'partial' }
    ]
  },
  {
    id: 'connected',
    title: 'Connected systems',
    status: 'simulated',
    steps: [
      { page: 'connected_systems', target: 'simulated-banner', title: 'Labelled as simulated', body: 'Status, latency and acknowledgements come from a deterministic simulator.' },
      { page: 'connected_systems', target: 'cs-status', title: 'Downstream systems', body: 'ASTERIX and QRF links are modelled, not connected.' },
      { stage: 'dispatch', beat: 0, title: 'The fake acknowledgement', body: 'On approval the API writes an "acknowledged" message stamped exactly 138 ms later. Nothing is transmitted.' }
    ]
  },
  {
    id: 'audit',
    title: 'Audit chain',
    status: 'built',
    steps: [
      { page: 'demo', actions: [{ click: 'mode-recorded' }], target: 'recorded-audit', title: 'Hash-chained audit log', body: 'Each entry stores the previous entry\'s SHA-256.' },
      { page: 'demo', actions: [{ click: 'verify-chain' }], target: 'chain-verdict', title: 'Verified in this browser', body: 'Every hash is re-derived with SubtleCrypto. It matches the server verdict.' },
      { stage: 'audit', beat: 0, title: 'The chain', body: 'Real recorded entries. Each block links to the hash of the one before.' },
      { stage: 'audit', beat: 1, title: 'Tamper test', body: 'One character of a local copy is changed and re-verified. The chain breaks at that block.' }
    ]
  },
  {
    id: 'console',
    title: 'Explanations',
    status: 'built',
    steps: [
      { actions: [{ console: '/why INC-2026-9041' }], target: 'console-drawer', title: 'Operator Console /why', body: 'Answers cite only stored detections, rules and audit rows. With no grounding, it says so.' },
      { stage: 'saliency', beat: 0, status: 'design', title: 'SHAP and saliency (design)', body: 'Concept: highlight the pixels and features behind a call. Not built. Today the console quotes stored evidence.' }
    ]
  },
  {
    id: 'model',
    title: 'Model integrity',
    status: 'built',
    steps: [
      { actions: [{ closeConsole: true }], page: 'model_health', target: 'model-sha-status', title: 'Pinned model', body: 'The loaded ONNX file must match the pinned SHA-256 or it is reported as not verified.' },
      { page: 'model_health', target: 'health-panel', title: 'Service health', body: 'Uptime, database, policy version and the audit-chain tail check.' }
    ]
  },
  {
    id: 'gaps',
    title: 'Roadmap',
    status: 'design',
    steps: [
      { stage: 'gaps', beat: 0, title: 'Not built yet', body: 'Designed, specified and planned. Each card names its planned technology.' },
      { stage: 'gaps', beat: 1, status: 'partial', title: 'Partial or simulated', body: 'These run today, narrower than the design.' },
      { stage: 'gaps', beat: 2, status: 'partial', title: 'Found in our own code review', body: 'Weaknesses we found ourselves and are disclosing.' }
    ]
  },
  {
    id: 'closing',
    title: 'Summary',
    status: 'intro',
    steps: [{ stage: 'closing', beat: 0, title: 'Built, partial, designed', body: 'Questions welcome.' }]
  }
]

export const SHAPE: readonly number[] = SCENES.map((s) => s.steps.length)

/** Every testid the script spotlights or clicks; kept in sync by the script test. */
export const KNOWN_TARGETS = [
  'tactical-map',
  'aerial-feed-panel',
  'mode-recorded',
  'step',
  'demo-frame',
  'demo-frame-stats',
  'recorded-provenance',
  'routing-summary',
  'rail',
  'auth-queue',
  'auth-row',
  'decision-reason',
  'decision-second',
  'simulated-banner',
  'cs-status',
  'recorded-audit',
  'verify-chain',
  'chain-verdict',
  'console-drawer',
  'model-sha-status',
  'health-panel'
] as const
