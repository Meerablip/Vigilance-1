import { createContext, useContext } from 'react'
import type { BackendStatus } from './useBackendStatus'

export const BackendStatusContext = createContext<BackendStatus | null>(null)

export function useBackend(): BackendStatus {
  const value = useContext(BackendStatusContext)
  if (!value) throw new Error('useBackend must be used inside BackendStatusContext.Provider')
  return value
}
