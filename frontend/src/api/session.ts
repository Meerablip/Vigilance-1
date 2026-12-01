export interface OfficerSession {
  token: string
  email: string | null
  name: string | null
  role: string | null
}

const KEY = 'vigilance.officer.session'
let cache: OfficerSession | null | undefined
const listeners = new Set<() => void>()

export function getSession(): OfficerSession | null {
  if (cache === undefined) {
    try {
      const raw = globalThis.sessionStorage?.getItem(KEY)
      cache = raw ? (JSON.parse(raw) as OfficerSession) : null
    } catch {
      cache = null
    }
  }
  return cache
}

export function setSession(session: OfficerSession | null): void {
  cache = session
  try {
    if (session) globalThis.sessionStorage?.setItem(KEY, JSON.stringify(session))
    else globalThis.sessionStorage?.removeItem(KEY)
  } catch {
    /* storage unavailable: session lives in memory only */
  }
  listeners.forEach((l) => l())
}

export function subscribeSession(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
