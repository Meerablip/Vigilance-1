import type { BuildStatus } from './status'

export type GapGroup = 'design' | 'partial' | 'found'  // sensing & fusion | platform | security & reliability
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

/** Single source for the capability wall and the closing counters. `what` = the capability; `tech` = how it is implemented. */
export const GAPS: readonly Gap[] = [
  { id: 'bus', title: 'Message bus + fusion engine', status: 'built', group: 'design', what: 'Streams every sensor event and fuses them per sector', tech: 'In-process bus using Kafka topic names; windowed reliability-weighted fusion' },
  { id: 'radar', title: 'Radar agent', status: 'built', group: 'design', what: 'Detects and classifies radar returns', tech: '2-D CA-CFAR on synthesised range-Doppler maps, speed-class rule' },
  { id: 'ground', title: 'Ground-signal agent', status: 'built', group: 'design', what: 'Flags anomalies in ground and industrial signals', tech: 'Hotelling T² control chart replaying the public SKAB dataset' },
  { id: 'acoustic', title: 'Acoustic agent', status: 'built', group: 'design', what: 'Classifies sound at the perimeter', tech: 'Pretrained Audio Spectrogram Transformer (AudioSet) on ONNX, ESC-50 clips' },
  { id: 'arbitrator', title: 'Arbitrator', status: 'built', group: 'design', what: 'Decide when sensors disagree', tech: 'Rule-based; computes the flag and stores it on the incident' },
  { id: 'xai', title: 'Shapley + saliency explanations', status: 'built', group: 'design', what: 'Show what drove a call', tech: 'Exact Shapley values over fusion; occlusion saliency from the real detector' },
  { id: 'persistence', title: 'Persistence filter', status: 'built', group: 'design', what: 'Drop one-frame flickers', tech: '3-of-5 frames per feed on /api/cv/detect', anim: 'persistence' },
  { id: 'zone', title: 'Zone-aware sensitivity', status: 'built', group: 'design', what: 'Different thresholds per zone', tech: 'Per-sector fallback thresholds 70 / 75 / 80 / 85%', anim: 'zone' },
  { id: 'autolabel', title: 'Auto-labelling of dismissed patterns', status: 'built', group: 'design', what: 'Turn dismissals into labels', tech: 'Keyword pattern per dismissal, JSONL export', anim: 'autolabel' },
  { id: 'cluster', title: 'Recurring-event clustering', status: 'built', group: 'design', what: 'Group events by time and approach path', tech: 'Single-linkage in time per sector, path from sensor order', anim: 'cluster' },
  { id: 'retrain', title: 'Retraining loop', status: 'built', group: 'design', what: 'Label, train, evaluate, pin, deploy', tech: 'Label queue, JSONL export and live pipeline status; fine-tuning runs from ml/train.py on a GPU', anim: 'retrain' },
  { id: 'roles8', title: 'Full eight-role set', status: 'built', group: 'design', what: 'Eight roles with different authority', tech: 'All eight exist; decisions, invites, dispatch and sensor edits are enforced' },
  { id: 'dash', title: 'Dashboard, map and playback', status: 'built', group: 'partial', what: 'Operator views for every capability', tech: '11 views, incident timeline playback, map at the reporting sensor position' },
  { id: 'registry', title: 'Sensor registry', status: 'built', group: 'partial', what: 'Registered sensors and their health', tech: 'Sensors API, coordinates, role-gated edits that are audit-logged' },
  { id: 'dispatch', title: 'Connected systems', status: 'built', group: 'partial', what: 'Delivers dispatches downstream', tech: 'HTTP POST to a loopback receiver; measured acknowledgement and round trip' },
  { id: 'input', title: 'Sensor input', status: 'built', group: 'partial', what: 'Multi-sensor input', tech: 'Frames, audio clips, synthesised radar maps, SKAB replay' },
  { id: 'rbac', title: 'Role enforcement', status: 'built', group: 'found', what: 'Authenticated, role-checked actions', tech: 'Bearer token plus role rank on decide, invite, dispatch, sensors' },
  { id: 'reviewer', title: 'Reviewer identity', status: 'built', group: 'found', what: 'Accountable reviewer identity', tech: 'Taken from the session; L5 second officer verified (role, MFA code)' },
  { id: 'flag', title: 'Disagreement flag stored', status: 'built', group: 'found', what: 'Arbitrator result kept with the incident', tech: 'Stored on the incident and shown in /why' },
  { id: 'deadline', title: 'Decision deadlines', status: 'built', group: 'found', what: 'Time-boxed decisions', tech: 'Live countdown, overdue flag from created_at' },
  { id: 'reject', title: 'REJECT label', status: 'built', group: 'found', what: 'Button matches the value sent', tech: 'Reads DISMISS, matches the value sent' },
  { id: 'ratelimit', title: 'Copilot rate limit', status: 'built', group: 'found', what: 'Abuse brake on the Copilot', tech: 'Keys on the proxy-appended hop' },
  { id: 'coldstart', title: 'Live inference cold start', status: 'built', group: 'found', what: 'Always-ready live inference', tech: 'Keep-alive ping workflow; recorded run as fallback' }
]

/** What is really running, shown live in the tour. */
export const BUILT_FEATURES: readonly string[] = [
  'Vigil YOLO11s detector, ONNX, SHA-256 pinned',
  'Tripwire geofence and incident raise',
  'Threat Policy Engine (L1 to L5, fallback below 75%)',
  'Human authorization queue with L5 dual officer',
  'SHA-256 hash-chained audit log + in-browser verify',
  'Grounded Operator Console (/why, /model, /audit)',
  'Pretrained acoustic agent (AST, ONNX)',
  'CFAR radar + Hotelling T² ground agents',
  'Fusion engine, arbitrator, Shapley attribution',
  'Persistence filter, zone-aware thresholds',
  'Auto-labels, clusters, retraining status',
  'Eight enforced roles, MFA and invites',
  'Sensor registry API, live countdowns, timeline playback',
  'Recorded + live demo runner'
]

export function gapCounts() {
  return { built: BUILT_FEATURES.length, capabilities: GAPS.length }
}
