import { Command } from 'lucide-react'
import { useBackend } from '../hooks/backendStatusContext'
import { useInferenceTelemetry } from '../hooks/inferenceTelemetry'
import { fmtMs } from '../lib/format'
import type { BackendState, PageId } from '../types/api'
import ScopeBadge from './ScopeBadge'

const STATE_LABEL: Record<BackendState, string> = {
  COLD: 'COLD',
  WAKING: 'WAKING',
  LOADING_MODEL: 'LOADING MODEL',
  READY: 'READY',
  DEGRADED: 'DEGRADED'
}

const STATE_TONE: Record<BackendState, string> = {
  COLD: 'idle',
  WAKING: 'warn',
  LOADING_MODEL: 'warn',
  READY: 'ok',
  DEGRADED: 'bad'
}

interface Props {
  page: PageId
  onPalette: () => void
}

export default function TelemetryStrip({ page, onPalette }: Props) {
  const backend = useBackend()
  const inference = useInferenceTelemetry()
  const waiting = backend.state !== 'READY'
  const sha = backend.sha256Prefix?.slice(0, 8)

  return (
    <div className="strip" role="status" aria-label="Telemetry" data-testid="telemetry-strip">
      <span className="badge" data-testid="backend-state" data-state={backend.state}>
        <span className="dot" data-tone={STATE_TONE[backend.state]} />
        {STATE_LABEL[backend.state]}
        {waiting && <span className="num"> {backend.elapsedSeconds}s</span>}
      </span>
      <span className="strip__item mono" data-testid="model-sha">
        Vigil {sha ?? '--------'}
      </span>
      {inference.samples >= 2 && (
        <span className="strip__item mono" data-testid="warm-latency">
          INF {fmtMs(inference.inferenceMs)}
        </span>
      )}
      <span className="strip__spacer" />
      <ScopeBadge page={page} />
      <button type="button" className="btn btn--sm" data-testid="palette-trigger" onClick={onPalette}>
        <Command size={15} aria-hidden="true" />
        <kbd>Ctrl+K</kbd>
      </button>
    </div>
  )
}
