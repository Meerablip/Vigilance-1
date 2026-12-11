import type {
  AgentResult,
  BusEvent,
  ClusterOut,
  FusionAssessment,
  LabelOut,
  RetrainingOut,
  SaliencyOut,
  SensorOut,
  AuditPage,
  AuditVerifyOut,
  AuthorizationItem,
  BootstrapInitResponse,
  ConnectedMessage,
  ConnectedSystemItem,
  CopilotResponse,
  DecisionActionRequest,
  DetectOptions,
  DetectResponse,
  EvaluateThreatRequest,
  FeedRegistryItem,
  HealthResponse,
  IncidentOut,
  InviteValidationResponse,
  LooseResponse,
  ManualDispatchRequest,
  ModelInfoResponse,
  SystemStatusResponse,
  TriggerIncidentRequest
} from '../types/api'
import { getSession } from './session'

const env = import.meta.env
export const API_BASE_URL: string = String(env.VITE_API_URL || env.VITE_API_BASE || '/api').replace(/\/+$/, '')

export type ApiErrorKind = 'http' | 'non_json' | 'network'

export class ApiError extends Error {
  status: number
  kind: ApiErrorKind
  body: unknown

  constructor(message: string, status: number, kind: ApiErrorKind, body?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.kind = kind
    this.body = body
  }
}

/** True when the failure looks like the Space still waking behind the Vercel proxy. */
export function isWakeSignal(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false
  return error.kind === 'network' || error.kind === 'non_json' || [502, 503, 504].includes(error.status)
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return String(error)
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

type Query = Record<string, string | number | boolean | null | undefined>

function queryString(query?: Query): string {
  if (!query) return ''
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value))
  }
  const text = params.toString()
  return text ? `?${text}` : ''
}

/** FormData must keep the browser-generated multipart boundary, so Content-Type is never set for it. */
export function buildHeaders(body: BodyInit | null | undefined, extra?: HeadersInit): Headers {
  const headers = new Headers(extra)
  if (!headers.has('Accept')) headers.set('Accept', 'application/json')
  if (typeof FormData !== 'undefined' && body instanceof FormData) {
    headers.delete('Content-Type')
  } else if (typeof body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const session = getSession()
  if (session && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${session.token}`)
  return headers
}

function detailOf(body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : String(d)))
        .join('; ')
    }
  }
  return fallback
}

interface RequestOptions {
  method?: string
  query?: Query
  json?: unknown
  form?: FormData
  signal?: AbortSignal
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const body: BodyInit | undefined =
    options.form ?? (options.json !== undefined ? JSON.stringify(options.json) : undefined)
  const method = options.method ?? (body === undefined ? 'GET' : 'POST')
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}${queryString(options.query)}`, {
      method,
      headers: buildHeaders(body),
      body,
      signal: options.signal
    })
  } catch (error) {
    if (isAbort(error)) throw error
    throw new ApiError(errorMessage(error), 0, 'network')
  }
  const text = await response.text()
  let parsed: unknown
  let isJson = true
  try {
    parsed = text ? JSON.parse(text) : null
  } catch {
    isJson = false
  }
  if (!response.ok) {
    const fallback = `${response.status} ${response.statusText || 'request failed'}`.trim()
    throw new ApiError(isJson ? detailOf(parsed, fallback) : fallback, response.status, 'http', parsed ?? text)
  }
  if (!isJson) throw new ApiError('Response was not JSON', response.status, 'non_json', text.slice(0, 200))
  return parsed as T
}

export interface IncidentFilters {
  threat_level?: string
  workflow_status?: string
  include_demo?: boolean
}

export interface AuditFilters {
  resource_id?: string
  action?: string
  limit?: number
  offset?: number
}

export const api = {
  health: (signal?: AbortSignal) => request<HealthResponse>('/health', { signal }),
  model: (signal?: AbortSignal) => request<ModelInfoResponse>('/model', { signal }),

  cvStatus: (signal?: AbortSignal) => request<LooseResponse>('/cv/status', { signal }),
  cvFeeds: (signal?: AbortSignal) => request<FeedRegistryItem[]>('/cv/feeds', { signal }),
  detect(image: Blob, options: DetectOptions, signal?: AbortSignal) {
    const form = new FormData()
    form.append('file', image, 'frame.jpg')
    form.append('feed_id', options.feedId)
    form.append('tripwire_armed', String(options.tripwireArmed))
    form.append('conf_threshold', String(options.confThreshold))
    if (options.zonePolygon && options.zonePolygon.length >= 3) {
      form.append('zone_polygon', JSON.stringify(options.zonePolygon))
    }
    return request<DetectResponse>('/cv/detect', { method: 'POST', form, signal })
  },
  triggerIncident: (body: TriggerIncidentRequest, signal?: AbortSignal) =>
    request<LooseResponse>('/cv/trigger-incident', { method: 'POST', json: body, signal }),

  incidents: (filters: IncidentFilters = {}, signal?: AbortSignal) =>
    request<IncidentOut[]>('/incidents/', { query: { ...filters }, signal }),
  incident: (id: string, signal?: AbortSignal) =>
    request<IncidentOut>(`/incidents/${encodeURIComponent(id)}`, { signal }),
  evaluate: (body: EvaluateThreatRequest, signal?: AbortSignal) =>
    request<LooseResponse>('/incidents/evaluate', { method: 'POST', json: body, signal }),
  deleteDemoIncidents: (olderThanHours?: number, signal?: AbortSignal) =>
    request<LooseResponse>('/incidents/demo', {
      method: 'DELETE',
      query: { older_than_hours: olderThanHours },
      signal
    }),

  authorizationQueue: (signal?: AbortSignal) => request<AuthorizationItem[]>('/authorizations/queue', { signal }),
  decide: (authId: string, body: DecisionActionRequest, signal?: AbortSignal) =>
    request<LooseResponse>(`/authorizations/${encodeURIComponent(authId)}/decide`, {
      method: 'POST',
      json: body,
      signal
    }),

  audit: (filters: AuditFilters = {}, signal?: AbortSignal) =>
    request<AuditPage>('/audit', { query: { ...filters }, signal }),
  auditVerify: (signal?: AbortSignal) => request<AuditVerifyOut>('/audit/verify', { signal }),

  connectedStatus: (signal?: AbortSignal) => request<ConnectedSystemItem[]>('/connected-systems/status', { signal }),
  connectedMessages: (signal?: AbortSignal) =>
    request<ConnectedMessage[]>('/connected-systems/messages', { signal }),
  connectedPing: (destination_system: string, signal?: AbortSignal) =>
    request<LooseResponse>('/connected-systems/ping', { method: 'POST', json: { destination_system }, signal }),
  connectedDispatch: (body: ManualDispatchRequest, signal?: AbortSignal) =>
    request<LooseResponse>('/connected-systems/dispatch', { method: 'POST', json: body, signal }),

  sensors: (signal?: AbortSignal) => request<SensorOut[]>('/sensors', { signal }),
  updateSensor: (id: string, body: Partial<Pick<SensorOut, 'name' | 'status' | 'data_quality' | 'lat' | 'lng'>>) =>
    request<SensorOut>(`/sensors/${encodeURIComponent(id)}`, { method: 'PATCH', json: body }),
  agentAcoustic(audio: Blob, sensorId: string, signal?: AbortSignal) {
    const form = new FormData()
    form.append('file', audio, 'clip.wav')
    form.append('sensor_id', sensorId)
    return request<AgentResult>('/agents/acoustic', { method: 'POST', form, signal })
  },
  agentRadar: (body: { sensor_id: string; scenario: string }, signal?: AbortSignal) =>
    request<AgentResult>('/agents/radar', { method: 'POST', json: body, signal }),
  agentGround: (body: { sensor_id: string; dataset: string; start: number; length: number }, signal?: AbortSignal) =>
    request<AgentResult>('/agents/ground', { method: 'POST', json: body, signal }),
  busEvents: (since = 0, signal?: AbortSignal) => request<BusEvent[]>('/bus/events', { query: { since }, signal }),
  fusion: (locationId: string, signal?: AbortSignal) =>
    request<FusionAssessment>(`/fusion/${encodeURIComponent(locationId)}`, { signal }),
  fusionCommit: (locationId: string) =>
    request<LooseResponse>(`/fusion/${encodeURIComponent(locationId)}/commit`, { method: 'POST', json: { source: 'demo' } }),
  fusionClear: (locationId: string) =>
    request<LooseResponse>(`/fusion/${encodeURIComponent(locationId)}`, { method: 'DELETE' }),
  saliency(image: Blob, signal?: AbortSignal) {
    const form = new FormData()
    form.append('file', image, 'frame.jpg')
    return request<SaliencyOut>('/cv/saliency', { method: 'POST', form, signal })
  },
  labels: (signal?: AbortSignal) => request<LabelOut[]>('/analytics/labels', { signal }),
  clusters: (signal?: AbortSignal) => request<ClusterOut[]>('/analytics/clusters', { signal }),
  retraining: (signal?: AbortSignal) => request<RetrainingOut>('/analytics/retraining', { signal }),

  copilot: (query: string, signal?: AbortSignal) =>
    request<CopilotResponse>('/copilot/query', { method: 'POST', json: { query }, signal }),

  auth: {
    systemStatus: (signal?: AbortSignal) => request<SystemStatusResponse>('/auth/system-status', { signal }),
    bootstrapInit: (signal?: AbortSignal) =>
      request<BootstrapInitResponse>('/auth/bootstrap-init', { method: 'POST', signal }),
    bootstrapComplete: (body: {
      email: string
      officer_name: string
      password: string
      mfa_secret: string
      totp_code: string
    }) => request<LooseResponse>('/auth/bootstrap-complete', { method: 'POST', json: body }),
    login: (body: { email: string; password: string }) =>
      request<LooseResponse>('/auth/login', { method: 'POST', json: body }),
    verifyMfa: (body: { temp_token: string; totp_code: string }) =>
      request<LooseResponse>('/auth/verify-mfa', { method: 'POST', json: body }),
    createInvite: (body: { role: string; sector: string; expiry_hours?: number }) =>
      request<LooseResponse>('/auth/invite/create', { method: 'POST', json: body }),
    validateInvite: (token: string) =>
      request<InviteValidationResponse>(`/auth/invite/validate/${encodeURIComponent(token)}`),
    inviteMfaInit: (email: string) =>
      request<LooseResponse>(`/auth/invite/mfa-init/${encodeURIComponent(email)}`),
    registerInvite: (body: {
      invite_token: string
      email: string
      officer_name: string
      password: string
      mfa_secret: string
      totp_code: string
    }) => request<LooseResponse>('/auth/invite/register', { method: 'POST', json: body })
  }
}
