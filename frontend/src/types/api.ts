/** Types mirror backend/openapi.snapshot.json plus the live response shapes of endpoints the snapshot leaves untyped. */

export type PageId =
  | 'operations'
  | 'sensors'
  | 'intelligence'
  | 'incidents'
  | 'authorization'
  | 'audit'
  | 'detection_lab'
  | 'model_health'
  | 'connected_systems'
  | 'demo'
  | 'settings'

export type ThreatLevel = 'L1' | 'L2' | 'L3' | 'L4' | 'L5'
export type Point = [number, number]
export type Polygon = Point[]
/** Normalized [x1, y1, x2, y2] in 0..1 image space. */
export type BBox = [number, number, number, number]

export interface HealthResponse {
  status: string
  service: string
  policy_version: string
  database: string
  database_connected: boolean
  uptime_s: number
  audit_chain_valid: boolean | null
  model_loaded: boolean
  model_repo: string | null
  model_sha256_prefix: string | null
  timestamp: string
}

export interface ModelCalibration {
  available: boolean
  method: string | null
  points: number | null
}

export interface DetectorInfo {
  engine: string
  ort_version: string
  providers: string[]
  intra_op_num_threads: number
  session_loaded: boolean
  input_hw: [number, number]
  input_hw_source: string
  classes: string[]
  default_conf_threshold: number
  nms_iou_threshold: number
  capability: string
}

export interface ModelInfoResponse {
  loaded: boolean
  repo: string | null
  revision: string | null
  filename: string | null
  source: string | null
  version: string | null
  sha256: string | null
  sha256_prefix: string | null
  expected_sha256: string | null
  sha256_verified: boolean
  manifest_present: boolean
  calibration: ModelCalibration
  last_error: string | null
  detector?: DetectorInfo | null
}

export interface DetectionItem {
  class_id: number
  class_name: string
  /** Calibrated confidence, 0..1. */
  confidence: number
  /** Raw model score before isotonic calibration, 0..1. */
  raw_confidence: number
  bbox: BBox
  in_zone: boolean
}

export interface TripwireState {
  armed: boolean
  zone_defined: boolean
  breach: boolean
  breach_count: number
}

export interface DetectResponse {
  feed_id: string
  model: { repo: string; revision: string; version: string; sha256_prefix: string; calibrated: boolean }
  image: { width: number; height: number }
  input_hw: [number, number]
  conf_threshold: number
  detections: DetectionItem[]
  detections_count: number
  tripwire: TripwireState
  threat_level: ThreatLevel
  confidence_pct: number
  summary: string
  latency_ms: number
  inference_ms: number
  timestamp: string
  /** N-of-M persistence filter state for this feed (3 of the last 5 frames). */
  persistence?: { hits: number; window: number; required: number; of: number; persistent: boolean }
}

export interface DetectOptions {
  feedId: string
  tripwireArmed: boolean
  confThreshold: number
  zonePolygon: Polygon | null
}

export interface FeedRegistryItem {
  id: string
  name: string
  type: string
  location: string
  lat: number
  lng: number
  resolution: string
  fov_deg: number
  thermal_capable: boolean
  tripwire_armed: boolean
  status: string
  view: string
  model_assigned: string
  model_capability: string
  detector_applicable: boolean
  capability_note: string
  metadata_source: string
  altitude_m?: number
  battery_pct?: number
  zoom?: string
  spectral_band?: string
}

export interface IncidentOut {
  id: string
  threat_level: ThreatLevel
  uncertainty_score: number | null
  timestamp: string
  created_at: string
  summary: string
  description: string
  /** JSON-encoded array on list responses, array on queue responses. */
  sensors_contributing: string | string[] | null
  authorization_status: string
  assigned_owner: string | null
  policy_version: string
  confidence: number
  location_id: string
  workflow_status: string
  communication_status: string | null
  decision_reason: string | null
  source: string
  sensor_disagreement?: boolean
}

export interface AuthorizationItem {
  auth_id: string
  incident_id: string
  threat_level: ThreatLevel
  summary: string
  description: string
  confidence: number
  uncertainty_score: number | null
  location_id: string
  sensors_contributing: string[]
  required_role: string
  workflow_status: string
  authorization_status: string
  decision_reason: string | null
  policy_version: string
  created_at: string
  deadline_minutes_remaining: number | null
  deadline_at?: string
  seconds_remaining?: number
  overdue?: boolean
}

export interface AuditEntryOut {
  id: string
  timestamp: string
  user_identity: string
  action: string
  resource_type: string
  resource_id: string | null
  details: string | null
  previous_hash: string | null
  entry_hash: string
}

export interface AuditPage {
  items: AuditEntryOut[]
  total: number
  limit: number
  offset: number
}

export interface AuditVerifyOut {
  valid: boolean
  count: number
  head_hash: string | null
  broken_at_id: string | null
  broken_reason: string | null
}

export interface Citation {
  type: string
  id: string
  label: string
}

export interface CopilotResponse {
  query: string
  mode: 'deterministic'
  grounded: boolean
  command: string | null
  summary: string
  blocks: Record<string, unknown>[]
  citations: Citation[]
  supported_commands: string[]
}

export interface ConnectedSystemItem {
  id: string
  name: string
  type: string
  protocol: string
  status: string
  latency_ms: number
  packets_transmitted: number
  packet_delivery_rate: string
  security: string
  simulated: boolean
  mode: string
}

export interface ConnectedMessage {
  id: string
  incident_id: string
  destination_system: string
  status: string
  payload: Record<string, unknown>
  created_at: string
  ack_received_at: string | null
  round_trip_ms: number | null
  simulated: boolean
  mode: string
}

export interface TriggerIncidentRequest {
  feed_id: string
  confidence?: number | null
  detection_summary?: string | null
  detections_count?: number | null
  officer_email?: string | null
  source?: 'operational' | 'demo'
  threat_level?: ThreatLevel | null
}

export interface EvaluateThreatRequest {
  threat_level: string
  confidence: number
  location_id: string
  summary: string
  description: string
  sensors_contributing: string[]
  sensor_disagreement?: boolean
  source?: 'operational' | 'demo'
}

/** Matches backend/app/api/authorization.py: approved, dismissed, escalated, info_requested. */
export type AuthDecision = 'approved' | 'dismissed' | 'escalated' | 'info_requested'

export interface DecisionActionRequest {
  decision: AuthDecision
  reason: string
  reviewer_identity?: string
  destination_system?: string | null
  second_reviewer_identity?: string | null
  second_reviewer_role?: string | null
  second_reviewer_totp?: string | null
}

export interface ManualDispatchRequest {
  incident_id: string
  destination_system: string
  payload_summary: string
  dispatched_by?: string
}

export interface SystemStatusResponse {
  is_initialized: boolean
  recommended_admin_email: string
  recommended_admin_name: string
}

export interface BootstrapInitResponse {
  mfa_secret: string
  qr_code_base64: string
  totp_uri: string
  email: string
  officer_name: string
}

export interface InviteValidationResponse {
  valid: boolean
  role: string
  sector: string
  message?: string
}

/** Auth responses are untyped in the snapshot; callers read these keys defensively. */
export type LooseResponse = Record<string, unknown>

export type BackendState = 'COLD' | 'WAKING' | 'LOADING_MODEL' | 'READY' | 'DEGRADED'

export interface SensorOut {
  id: string
  name: string
  sensor_type: string
  modality: 'vision' | 'radar' | 'acoustic' | 'ground'
  location_id: string | null
  status: string
  data_quality: number
  lat: number | null
  lng: number | null
  last_heartbeat: string | null
}

export interface BusEvent {
  offset: number
  topic: string
  ts: string
  modality?: string
  sensor_id?: string
  location_id?: string
  label?: string
  present?: boolean
  confidence?: number
  threat_score?: number
  incident_id?: string
  [key: string]: unknown
}

export interface AgentResult {
  label: string
  present: boolean
  confidence: number
  threat_score: number
  event?: BusEvent
  [key: string]: unknown
}

export interface FusionAssessment {
  location_id: string
  window_s: number
  readings: BusEvent[]
  fused_score: number
  threat_level: string
  confidence_pct: number
  shapley: Record<string, number>
  arbitration: { disagreement: boolean; pairs: string[][]; reason: string }
  method: string
}

export interface SaliencyOut {
  method: string
  baseline_confidence_sum: number
  grid: number
  drop: number[][]
  normalized: number[][]
}

export interface LabelOut {
  id: string
  incident_id: string
  label: string
  pattern: string
  reason: string | null
  sensors: string[]
  location_id: string | null
  created_at: string
}

export interface ClusterOut {
  location_id: string
  count: number
  start: string
  end: string
  hour_bucket: string
  approach_path: string
  levels: string[]
  incident_ids: string[]
  recurring: boolean
}

export interface RetrainingOut {
  labels: number
  by_pattern: Record<string, number>
  trigger_at: number
  ready: boolean
  steps: { id: string; title: string; state: string; detail: string }[]
}
