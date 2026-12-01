import { kvLookup, parseBlocks } from '../../lib/copilotBlocks'
import type {
  AuditEntryOut,
  AuditVerifyOut,
  Citation,
  DetectionItem,
  Polygon,
  ThreatLevel,
  TripwireState
} from '../../types/api'

export const DEMO_RUN_URL = '/demo/run.json'
export const FRAME_BASE_URL = '/videos/'
/** The restricted zone scripts/record_demo.py sent with every recorded frame (it is not stored in run.json). */
export const RECORDED_ZONE: Polygon = [
  [0.1, 0.1],
  [0.9, 0.1],
  [0.9, 0.9],
  [0.1, 0.9]
]

export interface RecordedDetect {
  model: { repo: string; revision: string; version: string; sha256_prefix: string; calibrated: boolean }
  image: { width: number; height: number }
  summary: string
  detections_count: number
  /** Detections stored in run.json; the live response may have held more. */
  detections_recorded: number
  detections: DetectionItem[]
  tripwire: TripwireState
  threat_level: ThreatLevel
  confidence_pct: number | null
  latency_ms: number
  inference_ms: number
}

export interface RecordedIncident {
  incident_id: string
  source: string
  threat_level: ThreatLevel
  confidence: number
  workflow_status: string
  authorization_status: string
  detections_count: number
  message: string
}

export interface RecordedWhy {
  query: string
  grounded: boolean
  summary: string
  blocks: Record<string, unknown>[]
  citations: Citation[]
}

export interface RecordedRun {
  frame: { name: string; bytes: number; sha256: string }
  detect: RecordedDetect
  incident: RecordedIncident
  why: RecordedWhy
  audit_entries: AuditEntryOut[]
}

export interface DemoRecording {
  schema: number
  generated_at_utc: string
  provenance: { kind: string; target: string; model_sha256: string; model_matches_manifest: boolean }
  model: { repo: string; revision: string; sha256_prefix: string; sha256_verified: boolean }
  runs: RecordedRun[]
  audit_verify: AuditVerifyOut
}

const isRecord = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)

/** Shape check only: the numbers and records are used exactly as recorded. */
export function parseRecording(raw: unknown): DemoRecording {
  if (!isRecord(raw) || raw.schema !== 1) throw new Error('Unsupported demo recording schema')
  if (!Array.isArray(raw.runs) || raw.runs.length === 0) throw new Error('Demo recording has no runs')
  for (const run of raw.runs) {
    if (
      !isRecord(run) ||
      !isRecord(run.frame) ||
      !isRecord(run.detect) ||
      !Array.isArray(run.detect.detections) ||
      !isRecord(run.incident) ||
      !isRecord(run.why) ||
      !Array.isArray(run.audit_entries)
    ) {
      throw new Error('Demo recording has a malformed run')
    }
  }
  return raw as unknown as DemoRecording
}

export async function loadRecording(signal?: AbortSignal, url = DEMO_RUN_URL): Promise<DemoRecording> {
  const response = await fetch(url, { signal, headers: { Accept: 'application/json' } })
  if (!response.ok) throw new Error(`Recorded run unavailable (${response.status})`)
  return parseRecording(await response.json())
}

export function allAuditEntries(recording: DemoRecording): AuditEntryOut[] {
  return recording.runs.flatMap((r) => r.audit_entries)
}

export type Crop = 'tl' | 'tr' | 'bl' | 'br'

const CROP_PATTERN = /\.crop_(tl|tr|bl|br)(?=\.[a-z]+$)/i

/** `visdrone_sample.crop_tr.jpg` is the top-right quadrant of `visdrone_sample.jpg`. */
export function cropOf(frameName: string): Crop | null {
  const match = CROP_PATTERN.exec(frameName)
  return match ? (match[1].toLowerCase() as Crop) : null
}

export function frameUrlOf(frameName: string): string {
  return `${FRAME_BASE_URL}${frameName.replace(CROP_PATTERN, '')}`
}

const ROUTE_LABELS: Record<string, string> = {
  pending_authorization: 'PENDING AUTHORIZATION',
  fallback_held: 'FALLBACK HELD',
  automated_dispatched: 'AUTOMATED DISPATCHED'
}

export function routeLabel(workflowStatus: string): string {
  return ROUTE_LABELS[workflowStatus] ?? workflowStatus.replace(/_/g, ' ').toUpperCase()
}

export interface PolicySummary {
  rule: string | null
  thresholdPct: number | null
  explanation: string | null
}

/** Reads the recorded ThreatPolicyEngine evaluation out of the recorded /why blocks. */
export function policyOf(run: RecordedRun): PolicySummary {
  const rows = kvLookup(parseBlocks(run.why.blocks), 'Policy evaluation')
  const str = (k: string) => (typeof rows[k] === 'string' ? (rows[k] as string) : null)
  return {
    rule: str('rule_applied'),
    thresholdPct: typeof rows.confidence_threshold_pct === 'number' ? rows.confidence_threshold_pct : null,
    explanation: str('explanation')
  }
}

export type Speed = 1 | 2

export interface PlayerState {
  stepIndex: number
  playing: boolean
  speed: Speed
  total: number
}

export type PlayerAction =
  | { type: 'load'; total: number }
  | { type: 'step' }
  | { type: 'back' }
  | { type: 'tick' }
  | { type: 'toggle' }
  | { type: 'speed'; speed: Speed }
  | { type: 'restart' }

export const INITIAL_PLAYER: PlayerState = { stepIndex: 0, playing: false, speed: 1, total: 0 }

/** Manual step/back take control, so they pause autoplay. Autoplay stops by itself on the last step. */
export function playerReducer(state: PlayerState, action: PlayerAction): PlayerState {
  const last = Math.max(state.total - 1, 0)
  switch (action.type) {
    case 'load':
      return { ...state, total: action.total, stepIndex: Math.min(state.stepIndex, Math.max(action.total - 1, 0)), playing: false }
    case 'step':
      return { ...state, stepIndex: Math.min(state.stepIndex + 1, last), playing: false }
    case 'back':
      return { ...state, stepIndex: Math.max(state.stepIndex - 1, 0), playing: false }
    case 'tick': {
      if (!state.playing) return state
      const next = Math.min(state.stepIndex + 1, last)
      return { ...state, stepIndex: next, playing: next < last }
    }
    case 'toggle':
      if (state.total === 0) return state
      if (state.playing) return { ...state, playing: false }
      return state.stepIndex >= last ? { ...state, stepIndex: 0, playing: true } : { ...state, playing: true }
    case 'speed':
      return { ...state, speed: action.speed }
    case 'restart':
      return { ...state, stepIndex: 0, playing: false }
  }
}
