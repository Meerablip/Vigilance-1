import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'
import { setSession } from '../api/session'
import { resetInferenceTelemetry } from '../hooks/inferenceTelemetry'

afterEach(() => {
  cleanup()
  setSession(null)
  resetInferenceTelemetry()
})
