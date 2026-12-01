import { useSyncExternalStore } from 'react'
import { getSession, subscribeSession } from '../api/session'
import type { OfficerSession } from '../api/session'

export function useOfficerSession(): OfficerSession | null {
  return useSyncExternalStore(subscribeSession, getSession)
}
