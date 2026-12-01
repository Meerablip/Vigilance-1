import { pick } from '../lib/format'
import type { LooseResponse } from '../types/api'
import { setSession } from './session'

/** Stores a session only if the server returned a token; otherwise reports the response shape honestly. */
export function sessionFrom(res: LooseResponse, fallbackEmail: string): boolean {
  const token = pick(res, 'access_token', 'token')
  if (!token) return false
  const user = (res.user && typeof res.user === 'object' ? res.user : res) as Record<string, unknown>
  setSession({
    token,
    email: pick(user, 'email') ?? fallbackEmail,
    name: pick(user, 'officer_name', 'name'),
    role: pick(user, 'role')
  })
  return true
}
