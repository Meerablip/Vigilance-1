import { useSyncExternalStore } from 'react'

export interface InferenceTelemetry {
  /** Server-side latency of the most recent detect call, ms. */
  latencyMs: number | null
  inferenceMs: number | null
  /** Number of successful calls; latency is only "warm" from the second call on. */
  samples: number
}

let snapshot: InferenceTelemetry = { latencyMs: null, inferenceMs: null, samples: 0 }
const listeners = new Set<() => void>()

export function recordInference(latencyMs: number, inferenceMs: number): void {
  snapshot = { latencyMs, inferenceMs, samples: snapshot.samples + 1 }
  listeners.forEach((l) => l())
}

export function resetInferenceTelemetry(): void {
  snapshot = { latencyMs: null, inferenceMs: null, samples: 0 }
  listeners.forEach((l) => l())
}

export function useInferenceTelemetry(): InferenceTelemetry {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    () => snapshot
  )
}
