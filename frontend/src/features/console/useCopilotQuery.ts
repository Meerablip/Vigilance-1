import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { CopilotResponse } from '../../types/api'

export type ConsoleState =
  | { status: 'idle' }
  | { status: 'loading'; query: string }
  | { status: 'error'; query: string; message: string }
  | { status: 'done'; query: string; response: CopilotResponse }

/** One read-only POST /api/copilot/query at a time; a newer query aborts the older one. */
export function useCopilotQuery() {
  const [state, setState] = useState<ConsoleState>({ status: 'idle' })
  const inFlight = useRef<AbortController | null>(null)

  useEffect(() => () => inFlight.current?.abort(), [])

  const run = useCallback(async (raw: string) => {
    const query = raw.trim()
    if (!query) return
    inFlight.current?.abort()
    const ac = new AbortController()
    inFlight.current = ac
    setState({ status: 'loading', query })
    try {
      const response = await api.copilot(query, ac.signal)
      if (!ac.signal.aborted) setState({ status: 'done', query, response })
    } catch (error) {
      if (!ac.signal.aborted) setState({ status: 'error', query, message: errorMessage(error) })
    }
  }, [])

  return { state, run }
}
