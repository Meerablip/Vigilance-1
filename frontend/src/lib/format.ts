/** Backend timestamps are naive UTC ISO strings. */
export function fmtTs(iso: string | null | undefined): string {
  if (!iso) return '-'
  return `${iso.replace('T', ' ').slice(0, 19)}Z`
}

export function fmtMs(value: number | null | undefined, digits = 1): string {
  return value === null || value === undefined || Number.isNaN(value) ? '-' : `${value.toFixed(digits)} ms`
}

export function fmtPct01(value: number): string {
  return `${Math.round(value * 100)}%`
}

export function fmtUptime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '-'
  const s = Math.floor(seconds)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  return h > 0 ? `${h}h ${m}m ${s % 60}s` : m > 0 ? `${m}m ${s % 60}s` : `${s}s`
}

export function parseSensors(value: string | string[] | null | undefined): string[] {
  if (Array.isArray(value)) return value
  if (!value) return []
  try {
    const parsed: unknown = JSON.parse(value)
    return Array.isArray(parsed) ? parsed.map(String) : [String(parsed)]
  } catch {
    return [value]
  }
}

export function pick(obj: unknown, ...keys: string[]): string | null {
  if (!obj || typeof obj !== 'object') return null
  for (const key of keys) {
    const value = (obj as Record<string, unknown>)[key]
    if (typeof value === 'string' && value) return value
  }
  return null
}

/** The trigger/evaluate responses are untyped; read the id from the keys the server uses, never invent one. */
export function incidentIdFrom(response: unknown): string | null {
  const direct = pick(response, 'incident_id', 'id')
  if (direct) return direct
  if (response && typeof response === 'object') {
    const nested = (response as Record<string, unknown>).incident
    return pick(nested, 'incident_id', 'id')
  }
  return null
}
