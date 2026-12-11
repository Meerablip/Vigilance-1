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

export type TourAction = { click: string } | { play: string } | { console: string } | { closeConsole: true }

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
  /** How long to wait for `target` to appear (long agent runs). */
  waitMs?: number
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
      { stage: 'title', beat: 1, title: 'How to read this demo', body: 'Every scene shows the running system. Where an input is synthesised or replayed from a public dataset, it carries a SIMULATED tag.' }
    ]
  },
  {
    id: 'architecture',
    title: 'Architecture',
    status: 'built',
    steps: [
      { stage: 'architecture', beat: 0, title: 'End-to-end pipeline', body: 'Each node is code running in the API. Orange dotted paths carry synthesised or replayed input.' },
      { stage: 'architecture', beat: 1, title: 'Sensing and agents', body: 'Vision (YOLO11s ONNX) and acoustic (pretrained AST) run on real inputs. Radar runs CA-CFAR on synthesised range-Doppler maps; the ground agent runs a Hotelling T² chart over the public SKAB dataset.' },
      { stage: 'architecture', beat: 2, title: 'Decision core', body: 'An in-process bus with Kafka topic names feeds the fusion engine and rule-based arbitrator, then the Threat Policy Engine and the human authorization queue.' },
      { stage: 'architecture', beat: 3, title: 'Outputs', body: 'Every decision lands in the SHA-256 audit chain. Dispatch goes to a loopback receiver with a measured acknowledgement, not to an external system.' }
    ]
  },
  {
    id: 'sensors',
    title: 'Sensors',
    status: 'built',
    steps: [
      { stage: 'sensors', beat: 0, title: 'Multi-sensor perimeter', body: 'Seven sensors live in the registry across four modalities, with coordinates, and a status that role-holders can edit.' },
      { stage: 'sensors', beat: 1, title: 'What feeds the model today', body: 'Inputs: sampled frames, uploaded audio, synthesised radar maps and a replayed public ground-sensor dataset, all published as events.' },
      { stage: 'sensors', beat: 2, title: 'When sensors disagree', body: 'The camera sees a person and the radar sees nothing. The rule-based arbitrator flags it and the flag is stored on the incident.', status: 'built' }
    ]
  },
  {
    id: 'operations',
    title: 'Operations',
    status: 'built',
    steps: [
      { page: 'operations', target: 'tactical-map', title: 'Tactical map', body: 'Incidents come from the live database. Each marker sits at the registered position of the sensor that reported it.' }
    ]
  },
  {
    id: 'detection',
    title: 'Detection',
    status: 'built',
    steps: [
      { page: 'operations', actions: [{ play: 'feed-video' }], target: 'feed-stage', waitMs: 8000, autoMs: 9000, title: 'Real drone footage', body: 'Real-time drone video with a restricted zone drawn on it. Every frame goes to POST /api/cv/detect and the boxes follow the objects.' },
      { page: 'operations', target: 'feed-stats', title: 'Evidence per frame', body: 'Detections, model latency, the threat level the detector assigns and the pinned model it ran on.' },
      { page: 'operations', target: 'geofence-panel', title: 'Tripwire', body: 'Objects inside the zone count as a breach. The zone is editable and the check runs on the server.' },
      { page: 'operations', target: 'auto-outcome', waitMs: 25000, autoMs: 12000, title: 'Automatic outcome', body: 'A breach that persists for 3 of the last 5 frames raises an incident by itself and shows how the policy engine routed it.' }
    ]
  },
  {
    id: 'sensing',
    title: 'Sensors & Fusion',
    status: 'built',
    steps: [
      { page: 'sensors', actions: [{ click: 'run-scenario' }], target: 'agents', waitMs: 8000, title: 'Four agents, one click', body: 'Vision on a frame, CFAR radar, the pretrained acoustic model and the ground-signal chart all run and publish to the bus.' },
      { page: 'sensors', target: 'fusion-panel', waitMs: 60000, title: 'Fusion', body: 'Readings in the window are fused by reliability-weighted noisy-OR. Exact Shapley values show each sensor\'s contribution.' },
      { page: 'sensors', target: 'arbitration', waitMs: 15000, title: 'Arbitrator', body: 'Radar reports nothing while the others see something. The arbitrator flags it, and committing routes the incident to supervisor review.' },
      { page: 'sensors', target: 'bus-panel', title: 'Event bus', body: 'Every reading is an event on a topic, using the Kafka topic names, inside the API process.', status: 'built' }
    ]
  },
  {
    id: 'policy',
    title: 'Policy engine',
    status: 'built',
    steps: [
      { stage: 'policy', beat: 0, title: 'The rules', body: 'Rules run in priority order: fallback first, then auto-dispatch for L1-L2, then human review for L3-L5.' },
      { stage: 'policy', beat: 1, title: 'A real incident through the tree', body: 'This token carries the recorded run\'s level and confidence.' },
      { stage: 'policy', beat: 2, status: 'built', title: 'Who sets sensor_disagreement?', body: 'The arbitrator computes it from the fused readings and the incident stores it. Fallback thresholds also differ per zone.' }
    ]
  },
  {
    id: 'roles',
    title: 'Roles',
    status: 'built',
    steps: [
      { stage: 'roles', beat: 0, title: 'Eight roles in four layers', body: 'All eight roles exist in the backend. Decisions, invites, dispatch and sensor edits check the signed-in role.' },
      { stage: 'roles', beat: 1, title: 'L5 escalation path', body: 'An L5 needs two officers. The incident travels up and the auditor verifies the chain.' },
      { target: 'rail', lens: ['operator', 'auditor', 'ml_engineer', 'administrator'], status: 'built', autoMs: 10000, title: 'Role lens', body: 'The nav hides views a signed-in role does not use. The server enforces the actions.' },
      { stage: 'roles', beat: 2, title: 'Enforcement, and what is left', body: 'Bearer token, role rank, a verified second officer for L5, reviewer taken from the session. ' }
    ]
  },
  {
    id: 'authorization',
    title: 'Authorization',
    status: 'built',
    steps: [
      { page: 'authorization', target: 'auth-queue', title: 'Human-in-the-loop queue', body: 'L3 and above, plus every low-confidence call, waits here for an officer.' },
      { page: 'authorization', actions: [{ click: 'auth-row' }], target: 'decision-reason', title: 'Mandatory justification', body: 'No decision is accepted without a written reason. It goes into the audit chain.' },
      { page: 'authorization', target: 'decision-second', title: 'Dual-officer rule for L5', body: 'L5 approval needs a second commander or administrator, checked against their account and authenticator code. Deadlines count down live.', status: 'built' }
    ]
  },
  {
    id: 'connected',
    title: 'Connected systems',
    status: 'built',
    steps: [
      { page: 'connected_systems', target: 'simulated-banner', title: 'Link status is simulated', body: 'The link-status table is a deterministic simulator. Dispatches below it get a measured acknowledgement.' },
      { page: 'connected_systems', target: 'cs-status', title: 'Downstream systems', body: 'ASTERIX and QRF links are modelled, not connected.' },
      { stage: 'dispatch', beat: 0, title: 'Measured acknowledgement', body: 'A dispatch is an HTTP POST to a loopback receiver. The ack and round trip are measured, not written by hand. ', status: 'built' }
    ]
  },
  {
    id: 'audit',
    title: 'Audit chain',
    status: 'built',
    steps: [
      { page: 'audit', target: 'audit-table', waitMs: 8000, title: 'Hash-chained audit log', body: 'Every routing decision, approval, dismissal, dispatch and sensor edit is an entry. Each entry stores the previous entry\'s SHA-256.' },
      { page: 'audit', actions: [{ click: 'verify-chain' }], target: 'verify-result', waitMs: 8000, title: 'Verified by the server', body: 'The server re-derives every hash in the chain and reports the entry count and the head hash.' },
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
      { stage: 'saliency', beat: 0, status: 'built', title: 'Explainability', body: 'Occlusion saliency re-runs the real detector with each grid cell greyed out. Exact Shapley values explain the fused score.' }
    ]
  },
  {
    id: 'intelligence',
    title: 'Intelligence',
    status: 'built',
    steps: [
      { page: 'intelligence', target: 'labels', waitMs: 8000, title: 'Auto-labelled dismissals', body: 'Each dismissal becomes a labelled false-positive pattern, exportable as JSONL.' },
      { page: 'intelligence', target: 'clusters', title: 'Recurring events', body: 'Incidents are clustered by sector and time. The approach path is the order sensors reported in.' },
      { page: 'intelligence', target: 'retraining', status: 'built', title: 'Retraining loop', body: 'Labels, export and pin checks are live. Fine-tuning runs from ml/train.py on a GPU.' }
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
    title: 'Capabilities',
    status: 'built',
    steps: [
      { stage: 'gaps', beat: 0, title: 'Sensing, fusion and explanation', body: 'Every capability in the design, and the component that implements it.' },
      { stage: 'gaps', beat: 1, status: 'built', title: 'Operations platform', body: 'The views and services around the decision loop.' },
      { stage: 'gaps', beat: 2, status: 'built', title: 'Security and reliability', body: 'Enforced roles, accountable decisions and resilience.' }
    ]
  },
  {
    id: 'closing',
    title: 'Summary',
    status: 'intro',
    steps: [{ stage: 'closing', beat: 0, title: 'What was built', body: 'Questions welcome.' }]
  }
]

export const SHAPE: readonly number[] = SCENES.map((s) => s.steps.length)

/** Every testid the script spotlights or clicks; kept in sync by the script test. */
export const KNOWN_TARGETS = [
  'tactical-map',
  'feed-video',
  'feed-stage',
  'feed-stats',
  'geofence-panel',
  'auto-outcome',
  'rail',
  'auth-queue',
  'auth-row',
  'decision-reason',
  'decision-second',
  'simulated-banner',
  'cs-status',
  'audit-table',
  'verify-chain',
  'verify-result',
  'console-drawer',
  'model-sha-status',
  'health-panel',
  'agents',
  'run-scenario',
  'fusion-panel',
  'arbitration',
  'bus-panel',
  'labels',
  'clusters',
  'retraining'
] as const
