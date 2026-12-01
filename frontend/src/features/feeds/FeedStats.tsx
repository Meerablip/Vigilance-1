import { fmtMs } from '../../lib/format'
import type { DetectLoopState } from './useDetectLoop'

/** Readout of real timings and counts from the last detect response. Shows dashes until a response exists. */
export default function FeedStats({ loop }: { loop: DetectLoopState }) {
  const r = loop.result
  return (
    <dl className="kv feed-stats" data-testid="feed-stats">
      <dt>Server latency</dt>
      <dd data-testid="stat-latency">{fmtMs(r?.latency_ms)}</dd>
      <dt>Inference</dt>
      <dd data-testid="stat-inference">{fmtMs(r?.inference_ms)}</dd>
      <dt>Round trip</dt>
      <dd>{fmtMs(loop.roundTripMs, 0)}</dd>
      <dt>Detections</dt>
      <dd data-testid="stat-detections">{r ? r.detections_count : '-'}</dd>
      <dt>Policy level</dt>
      <dd>{r ? `${r.threat_level} at ${r.confidence_pct}%` : '-'}</dd>
      <dt>Frames / skipped</dt>
      <dd>
        {loop.frames} / {loop.skipped}
      </dd>
    </dl>
  )
}
