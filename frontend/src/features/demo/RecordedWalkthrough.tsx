import { ChevronLeft, ChevronRight, Pause, Play, RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { Empty, LevelBadge, Notice, Panel } from '../../components/ui'
import { fmtMs, fmtTs } from '../../lib/format'
import type { ThreatLevel } from '../../types/api'
import { CitationChips, CopilotBlocks } from '../console/CopilotBlocks'
import BBoxOverlay from '../feeds/BBoxOverlay'
import { allAuditEntries, cropOf, frameUrlOf, policyOf, routeLabel, RECORDED_ZONE } from './replay'
import type { DemoRecording, RecordedRun } from './replay'
import { verifyAuditChainBrowser } from './auditChain'
import type { ChainVerdict } from './auditChain'
import { useDemoPlayer } from './useDemoPlayer'
import './demo.css'

const LEVELS: readonly ThreatLevel[] = ['L1', 'L2', 'L3', 'L4', 'L5']
const short = (hash: string | null, n = 12) => (hash ? hash.slice(0, n) : '-')

function RecordedFrame({ run }: { run: RecordedRun }) {
  const { detect, frame } = run
  const crop = cropOf(frame.name)
  const ratio = detect.image.width / detect.image.height
  return (
    <Panel title={`Frame ${frame.name}`} testId="demo-frame-panel">
      <div className="stack">
        <div
          className="feed-stage demo-frame"
          data-testid="demo-frame"
          data-crop={crop ?? 'full'}
          style={{ aspectRatio: String(ratio), width: `min(100%, ${(62 * ratio).toFixed(2)}vh)` }}
        >
          <img className="demo-frame__img" src={frameUrlOf(frame.name)} alt={`Recorded aerial frame ${frame.name}`} />
          <BBoxOverlay
            detections={detect.detections}
            zone={RECORDED_ZONE}
            armed={detect.tripwire.armed}
            breach={detect.tripwire.breach}
          />
        </div>
        <dl className="kv" data-testid="demo-frame-stats">
          <dt>Detections</dt>
          <dd className="num" data-testid="demo-detections">
            {detect.detections_count} found, {detect.detections_recorded} stored and drawn
          </dd>
          <dt>Summary</dt>
          <dd>{detect.summary}</dd>
          <dt>Tripwire</dt>
          <dd className="num">
            {detect.tripwire.breach ? 'BREACH' : 'CLEAR'}, {detect.tripwire.breach_count} in zone
          </dd>
          <dt>Image</dt>
          <dd className="num">
            {detect.image.width} x {detect.image.height}, sha256 <span className="mono">{short(frame.sha256)}</span>
          </dd>
          <dt>Inference</dt>
          <dd className="num">
            {fmtMs(detect.inference_ms)} model, {fmtMs(detect.latency_ms)} round trip
          </dd>
          <dt>Model</dt>
          <dd className="mono">
            {detect.model.repo} {short(detect.model.revision, 8)} / {detect.model.sha256_prefix}
          </dd>
        </dl>
      </div>
    </Panel>
  )
}

function RoutingSummary({ run }: { run: RecordedRun }) {
  const { detect, incident } = run
  const policy = policyOf(run)
  return (
    <Panel title="ThreatPolicyEngine routing" testId="routing-summary">
      <div className="stack">
        <div className="row">
          <div className="lvl-scale" role="img" aria-label={`Threat level ${incident.threat_level} of L1 to L5`}>
            {LEVELS.map((l) => (
              <span key={l} aria-current={l === incident.threat_level} data-testid={l === incident.threat_level ? 'route-level' : undefined}>
                <LevelBadge level={l} />
              </span>
            ))}
          </div>
          <span className="num" data-testid="route-confidence">
            {incident.confidence.toFixed(1)}% confidence
          </span>
          <span className="badge" data-testid="route-outcome" data-outcome={incident.workflow_status}>
            {routeLabel(incident.workflow_status)}
          </span>
        </div>
        <dl className="kv">
          <dt>Rule applied</dt>
          <dd className="mono">{policy.rule ?? '-'}</dd>
          <dt>Threshold</dt>
          <dd className="num">{policy.thresholdPct === null ? '-' : `${policy.thresholdPct}%`}</dd>
          <dt>Detector confidence</dt>
          <dd className="num">{detect.confidence_pct === null ? 'none (no detections)' : `${detect.confidence_pct}%`}</dd>
          <dt>Authorization</dt>
          <dd>{incident.authorization_status}</dd>
          <dt>Incident</dt>
          <dd className="mono">
            {incident.incident_id} (source {incident.source})
          </dd>
        </dl>
        {policy.explanation && <p>{policy.explanation}</p>}
      </div>
    </Panel>
  )
}

function WhyPanel({ run }: { run: RecordedRun }) {
  return (
    <Panel title="Copilot /why (recorded)" testId="recorded-why">
      <div className="stack">
        <code>{run.why.query}</code>
        <p>{run.why.summary}</p>
        <CopilotBlocks blocks={run.why.blocks} />
        <CitationChips citations={run.why.citations} />
      </div>
    </Panel>
  )
}

function AuditPanel({ run, recording }: { run: RecordedRun; recording: DemoRecording }) {
  const [verdict, setVerdict] = useState<ChainVerdict | null>(null)
  const [busy, setBusy] = useState(false)
  const entries = allAuditEntries(recording)
  const recorded = recording.audit_verify

  const verify = async () => {
    setBusy(true)
    try {
      setVerdict(await verifyAuditChainBrowser(entries))
    } finally {
      setBusy(false)
    }
  }

  const matches = verdict?.valid && verdict.count === recorded.count && verdict.headHash === recorded.head_hash

  return (
    <Panel
      title="AuditLog (recorded)"
      testId="recorded-audit"
      actions={
        <button type="button" className="btn btn--sm" onClick={() => void verify()} disabled={busy} data-testid="verify-chain">
          {busy ? 'VERIFYING' : 'Verify Chain'}
        </button>
      }
    >
      <div className="stack">
        <div className="scroll-y">
          <table className="tbl" data-testid="audit-entries">
            <thead>
              <tr>
                <th>ID</th>
                <th>Time</th>
                <th>Action</th>
                <th>Actor</th>
                <th>Prev hash</th>
                <th>Entry hash</th>
              </tr>
            </thead>
            <tbody>
              {run.audit_entries.map((e) => (
                <tr key={e.id}>
                  <td className="mono">{e.id}</td>
                  <td className="mono">{fmtTs(e.timestamp)}</td>
                  <td className="mono">{e.action}</td>
                  <td className="mono">{e.user_identity}</td>
                  <td className="mono">{short(e.previous_hash)}</td>
                  <td className="mono">{short(e.entry_hash)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="dim">
          Recorded verdict: {recorded.valid ? 'valid' : 'broken'}, {recorded.count} entries, head{' '}
          <span className="mono">{short(recorded.head_hash)}</span>. The button re-derives every SHA-256 in this browser
          over all {entries.length} recorded entries.
        </p>
        {verdict && (
          <Notice tone={verdict.valid ? 'ok' : 'bad'} testId="chain-verdict">
            {verdict.valid ? (
              <>
                <strong>CHAIN VALID</strong>: {verdict.count} entries, head <span className="mono">{short(verdict.headHash)}</span>
                {matches ? ', identical to the recorded verdict.' : ', but it differs from the recorded verdict.'}
              </>
            ) : (
              <>
                <strong>CHAIN BROKEN</strong> at <span className="mono">{verdict.brokenAtId}</span>: {verdict.brokenReason}
              </>
            )}
          </Notice>
        )}
      </div>
    </Panel>
  )
}

/** Steps through the saved /demo/run.json. Nothing here calls the API. */
export default function RecordedWalkthrough() {
  const player = useDemoPlayer(true)
  const { recording, run } = player

  if (recording.status === 'loading') return <Empty>Loading recorded run</Empty>
  if (recording.status === 'error' || !run) {
    return (
      <Notice tone="bad" testId="recording-error">
        {recording.status === 'error' ? recording.message : 'No recorded run'}
      </Notice>
    )
  }
  const rec = recording.recording

  return (
    <div className="stack" data-testid="recorded-walkthrough">
      <Notice testId="recorded-provenance">
        <span className="badge" data-testid="recorded-tag">
          RECORDED
        </span>{' '}
        Saved responses from {rec.provenance.target} on {fmtTs(rec.generated_at_utc)}, model {rec.model.repo} rev{' '}
        <span className="mono">{short(rec.model.revision, 8)}</span> sha256 <span className="mono">{rec.model.sha256_prefix}</span>
        . Boxes, routing, /why answers and audit entries are the stored responses, replayed without calling the API.
      </Notice>
      <div className="toolbar" role="group" aria-label="Playback" data-testid="playback">
        <button type="button" className="btn btn--sm" onClick={player.back} disabled={player.stepIndex === 0} aria-keyshortcuts="ArrowLeft">
          <ChevronLeft size={14} aria-hidden="true" />
          Back <kbd>Left</kbd>
        </button>
        <button type="button" className="btn btn--sm" onClick={player.toggleAutoplay} aria-pressed={player.playing} aria-keyshortcuts="Space" data-testid="autoplay">
          {player.playing ? <Pause size={14} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />}
          {player.playing ? 'Pause' : 'Autoplay'} <kbd>Space</kbd>
        </button>
        <button type="button" className="btn btn--sm" onClick={player.step} disabled={player.stepIndex >= player.total - 1} aria-keyshortcuts="ArrowRight" data-testid="step">
          Step <kbd>Right</kbd>
          <ChevronRight size={14} aria-hidden="true" />
        </button>
        <button type="button" className="btn btn--sm" onClick={player.restart} aria-keyshortcuts="R" data-testid="restart">
          <RotateCcw size={14} aria-hidden="true" />
          Restart <kbd>R</kbd>
        </button>
        <div className="row" role="group" aria-label="Speed">
          {([1, 2] as const).map((s) => (
            <button
              key={s}
              type="button"
              className={`btn btn--sm${player.speed === s ? ' btn--active' : ''}`}
              aria-pressed={player.speed === s}
              onClick={() => player.setSpeed(s)}
              data-testid={`speed-${s}`}
            >
              {s}x <kbd>{s}</kbd>
            </button>
          ))}
        </div>
        <span className="num micro" data-testid="step-indicator">
          Step {player.stepIndex + 1} / {player.total}
        </span>
      </div>
      <div className="demo-grid">
        <RecordedFrame run={run} />
        <div className="stack">
          <RoutingSummary run={run} />
          <WhyPanel run={run} />
        </div>
      </div>
      <AuditPanel run={run} recording={rec} />
    </div>
  )
}
