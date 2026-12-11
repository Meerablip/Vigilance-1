import type { PageId } from '../types/api'
import type { BuildStatus } from './status'

export type RoleId =
  | 'administrator'
  | 'commander'
  | 'supervisor'
  | 'operator'
  | 'analyst'
  | 'auditor'
  | 'field_responder'
  | 'ml_engineer'

export interface RoleDef {
  id: RoleId
  title: string
  layer: string
  /** All eight roles exist in the backend and are enforced on decisions, invites, dispatch and sensor edits. */
  status: BuildStatus
  duty: string
  decides: string
  views: readonly PageId[]
}

export const ROLE_LAYERS = ['Command', 'Watch', 'Intelligence & Oversight', 'Field & Engineering'] as const

export const ROLES: readonly RoleDef[] = [
  {
    id: 'administrator',
    title: 'Administrator',
    layer: 'Command',
    status: 'built',
    duty: 'Bootstraps the system, issues role-bound invites',
    decides: 'L5 sign-off (with a second officer)',
    views: ['operations', 'sensors', 'intelligence', 'incidents', 'authorization', 'audit', 'detection_lab', 'model_health', 'connected_systems', 'demo', 'settings']
  },
  {
    id: 'commander',
    title: 'Commander',
    layer: 'Command',
    status: 'built',
    duty: 'Owns the sector, second officer for L5',
    decides: 'Dual-officer L5 approval, escalations',
    views: ['operations', 'sensors', 'intelligence', 'incidents', 'authorization', 'audit']
  },
  {
    id: 'supervisor',
    title: 'Supervisor / Watch Officer',
    layer: 'Watch',
    status: 'built',
    duty: 'Runs the watch, clears the review queue',
    decides: 'L3/L4 approvals and every low-confidence fallback',
    views: ['operations', 'sensors', 'incidents', 'authorization', 'audit', 'connected_systems']
  },
  {
    id: 'operator',
    title: 'Operator',
    layer: 'Watch',
    status: 'built',
    duty: 'Watches feeds and the map, raises incidents',
    decides: 'Raise or annotate, never approve',
    views: ['operations', 'sensors', 'incidents', 'detection_lab']
  },
  {
    id: 'analyst',
    title: 'Analyst',
    layer: 'Intelligence & Oversight',
    status: 'built',
    duty: 'Studies patterns, tunes zones and thresholds',
    decides: 'Recommends rule changes',
    views: ['intelligence', 'sensors', 'incidents', 'detection_lab', 'model_health', 'audit']
  },
  {
    id: 'auditor',
    title: 'Auditor',
    layer: 'Intelligence & Oversight',
    status: 'built',
    duty: 'Verifies the hash chain, reviews every decision',
    decides: 'Read-only, flags violations',
    views: ['audit', 'incidents', 'authorization']
  },
  {
    id: 'field_responder',
    title: 'Field Responder',
    layer: 'Field & Engineering',
    status: 'built',
    duty: 'Receives dispatch, acknowledges on scene',
    decides: 'Acknowledge or report back',
    views: ['operations', 'connected_systems']
  },
  {
    id: 'ml_engineer',
    title: 'ML / Systems Engineer',
    layer: 'Field & Engineering',
    status: 'built',
    duty: 'Owns models, retraining and SHA pins',
    decides: 'Promotes a model after evaluation',
    views: ['model_health', 'intelligence', 'sensors', 'detection_lab', 'settings']
  }
]

/** The L5 path the roles scene animates. */
export const ESCALATION: readonly { role: RoleId; act: string }[] = [
  { role: 'operator', act: 'raises L5' },
  { role: 'supervisor', act: 'reviews' },
  { role: 'commander', act: 'second officer' },
  { role: 'administrator', act: 'dual sign-off' },
  { role: 'auditor', act: 'verifies chain' }
]
