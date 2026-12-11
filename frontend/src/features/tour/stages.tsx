import { Lock } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { CSSProperties } from 'react'
import { BUILT_FEATURES, GAPS, gapCounts } from '../../config/gaps'
import type { GapAnim, GapGroup } from '../../config/gaps'
import { ESCALATION, ROLES, ROLE_LAYERS } from '../../config/roles'
import { SEEDED_SENSORS } from '../../config/sensors'
import { api } from '../../api/client'
import { STATUS_LABEL, STATUS_MEANING } from '../../config/status'
import type { BuildStatus } from '../../config/status'
import type { AuditEntryOut, SaliencyOut } from '../../types/api'
import { verifyAuditChainBrowser } from '../demo/auditChain'
import type { ChainVerdict } from '../demo/auditChain'
import { allAuditEntries, loadRecording } from '../demo/replay'
import type { DemoRecording, RecordedRun } from '../demo/replay'
import type { StageId } from './script'
import '../demo/demo.css'
import '../../views/sensors.css'

const d = (i: number, step = 0.12): CSSProperties => ({ animationDelay: `${i * step}s` })

function Chip({ status }: { status: BuildStatus }) {
  if (status === 'built') return null
  return (
    <span className="tour-chip" data-status={status}>
      {STATUS_LABEL[status]}
    </span>
  )
}

function Stamp({ children = '' }: { children?: string }) {
  return <div className="tour-stamp">{children}</div>
}

let recordingPromise: Promise<DemoRecording> | null = null
function useRecording(): DemoRecording | null {
  const [rec, setRec] = useState<DemoRecording | null>(null)
  useEffect(() => {
    recordingPromise ??= loadRecording()
    let live = true
    recordingPromise.then((r) => live && setRec(r)).catch(() => (recordingPromise = null))
    return () => {
      live = false
    }
  }, [])
  return rec
}

const LEVEL_RANK: Record<string, number> = { L1: 1, L2: 2, L3: 3, L4: 4, L5: 5 }
const pickRun = (rec: DemoRecording): RecordedRun =>
  [...rec.runs].sort((a, b) => (LEVEL_RANK[b.incident.threat_level] ?? 0) - (LEVEL_RANK[a.incident.threat_level] ?? 0))[0]

/* ---------- 1. Title ---------- */
function TitleStage({ beat }: { beat: number }) {
  const statuses: BuildStatus[] = ['simulated']
  return (
    <div className="ts-title">
      <img className="ts-title__logo" src="/logo-v-transparent.png" alt="" />
      <h1 className="ts-title__name">VIGILANCE</h1>
      <p className="ts-title__line">Multi-sensor threat detection · human authorization · tamper-evident audit</p>
      {beat >= 1 && (
        <div className="ts-legend">
          {statuses.map((s, i) => (
            <div key={s} className="ts-legend__item tour-pop" style={d(i, 0.35)}>
              <Chip status={s} />
              <span>{STATUS_MEANING[s]}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/* ---------- 2. Architecture ---------- */
interface ArchNode {
  id: string
  x: number
  y: number
  label: string
  sub: string
  status: BuildStatus
  tier: 1 | 2 | 3
}
const NW = 160
const NH = 58
const NODES: ArchNode[] = [
  { id: 'opt', x: 20, y: 30, label: 'Optical camera', sub: 'frames', status: 'built', tier: 1 },
  { id: 'rad', x: 20, y: 130, label: 'Radar sensor', sub: 'synthesised maps', status: 'simulated', tier: 1 },
  { id: 'gnd', x: 20, y: 230, label: 'Ground sensor', sub: 'SKAB replay', status: 'simulated', tier: 1 },
  { id: 'aco', x: 20, y: 330, label: 'Microphone', sub: 'audio clips', status: 'built', tier: 1 },
  { id: 'vis', x: 215, y: 30, label: 'Vision agent', sub: 'YOLO11s · ONNX', status: 'built', tier: 1 },
  { id: 'rcnn', x: 215, y: 130, label: 'Radar agent', sub: '2-D CA-CFAR', status: 'built', tier: 1 },
  { id: 'lstm', x: 215, y: 230, label: 'Ground agent', sub: 'Hotelling T²', status: 'built', tier: 1 },
  { id: 'ac', x: 215, y: 330, label: 'Acoustic agent', sub: 'AST · ONNX', status: 'built', tier: 1 },
  { id: 'bus', x: 410, y: 180, label: 'Event bus', sub: 'Kafka topic names', status: 'built', tier: 2 },
  { id: 'fus', x: 600, y: 100, label: 'Fusion engine', sub: 'noisy-OR + Shapley', status: 'built', tier: 2 },
  { id: 'arb', x: 600, y: 260, label: 'Arbitrator', sub: 'sensor conflict', status: 'built', tier: 2 },
  { id: 'pol', x: 790, y: 30, label: 'Threat Policy Engine', sub: 'L1-L5 · zone thresholds', status: 'built', tier: 2 },
  { id: 'hitl', x: 790, y: 150, label: 'Human authorization', sub: 'dual officer L5', status: 'built', tier: 2 },
  { id: 'cs', x: 965, y: 100, label: 'Connected systems', sub: 'loopback · measured ack', status: 'built', tier: 3 },
  { id: 'aud', x: 965, y: 250, label: 'Audit chain', sub: 'SHA-256 linked', status: 'built', tier: 3 }
]
const EDGES: [string, string, 'real' | 'sim' | 'design'][] = [
  ['opt', 'vis', 'real'],
  ['rad', 'rcnn', 'sim'],
  ['gnd', 'lstm', 'sim'],
  ['aco', 'ac', 'real'],
  ['vis', 'bus', 'real'],
  ['rcnn', 'bus', 'real'],
  ['lstm', 'bus', 'real'],
  ['ac', 'bus', 'real'],
  ['bus', 'fus', 'real'],
  ['fus', 'arb', 'real'],
  ['arb', 'pol', 'real'],
  ['pol', 'hitl', 'real'],
  ['hitl', 'cs', 'real'],
  ['hitl', 'aud', 'real']
]
const node = (id: string) => NODES.find((n) => n.id === id)!

function edgePath(a: ArchNode, b: ArchNode): string {
  if (Math.abs(a.x - b.x) < 5) {
    const down = b.y > a.y
    return `M ${a.x + NW / 2} ${down ? a.y + NH : a.y} L ${b.x + NW / 2} ${down ? b.y : b.y + NH}`
  }
  return `M ${a.x + NW} ${a.y + NH / 2} L ${b.x} ${b.y + NH / 2}`
}

function ArchitectureStage({ beat }: { beat: number }) {
  const lit = (n: ArchNode) => beat === 0 || n.tier === beat
  return (
    <div className="ts-arch">
      <svg viewBox="0 0 1140 410" className="ts-arch__svg" role="img" aria-label="System architecture">
        {EDGES.map(([from, to, kind], i) => {
          const a = node(from)
          const b = node(to)
          const p = edgePath(a, b)
          const on = lit(a) || lit(b)
          return (
            <g key={i} className={`ts-edge ts-edge--${kind}`} opacity={on ? 1 : 0.2}>
              <path d={p} />
              {kind !== 'design' && (
                <circle r="5" className="ts-packet">
                  <animateMotion dur={kind === 'sim' ? '2.2s' : '1.6s'} begin={`${i * 0.3}s`} repeatCount="indefinite" path={p} />
                </circle>
              )}
            </g>
          )
        })}
        {NODES.map((n, i) => (
          <g key={n.id} className="ts-node tour-pop" data-status={n.status} style={d(i, 0.06)} opacity={lit(n) ? 1 : 0.25}>
            <rect x={n.x} y={n.y} width={NW} height={NH} rx="4" />
            <text x={n.x + 10} y={n.y + 22} className="ts-node__label">
              {n.label}
            </text>
            <text x={n.x + 10} y={n.y + 40} className="ts-node__sub">
              {n.sub}
            </text>
            {n.status !== 'built' && (
              <text x={n.x + NW} y={n.y - 5} textAnchor="end" className="ts-node__status">
                {STATUS_LABEL[n.status]}
              </text>
            )}
          </g>
        ))}
      </svg>
      <div className="ts-arch__legend micro">
        <span><i className="ts-key ts-key--real" /> live data path</span>
        <span><i className="ts-key ts-key--sim" /> synthesised or replayed input</span>
      </div>
    </div>
  )
}

/* ---------- 3. Sensors ---------- */
function SensorTile({ kind, title, ids, status, dim }: { kind: string; title: string; ids: string[]; status: BuildStatus; dim: boolean }) {
  return (
    <div className={`ts-sensor tour-pop${dim ? ' ts-sensor--dim' : ''}`} data-status={status}>
      <div className={`ts-viz ts-viz--${kind}`}>
        {kind === 'optical' && (
          <>
            <div className="ts-cone" />
            <div className="ts-target" />
          </>
        )}
        {kind === 'radar' && (
          <>
            <div className="ts-sweep" />
            <span className="ts-blip" style={{ left: '62%', top: '30%' }} />
            <span className="ts-blip" style={{ left: '30%', top: '64%', animationDelay: '1.4s' }} />
          </>
        )}
        {kind === 'acoustic' && [0, 1, 2].map((i) => <span key={i} className="ts-ripple" style={d(i, 0.8)} />)}
        {kind === 'ground' && (
          <svg viewBox="0 0 200 80" className="ts-wave" preserveAspectRatio="none">
            <polyline points="0,40 20,38 40,42 60,39 80,41 95,40 100,10 105,70 110,40 130,41 150,38 170,42 200,40" />
          </svg>
        )}
      </div>
      <div className="ts-sensor__meta">
        <strong>{title}</strong>
        <Chip status={status} />
        <span className="mono micro dim">{ids.join(' · ')}</span>
      </div>
    </div>
  )
}

function SensorStage({ beat }: { beat: number }) {
  const ids = (k: string) => SEEDED_SENSORS.filter((s) => s.kind === k).map((s) => s.id)
  if (beat === 2) {
    return (
      <div className="ts-conflict">
        <div className="ts-conflict__row">
          <div className="ts-reading tour-pop" style={d(0)}>
            <span className="micro dim">CAM-NORTH-04</span>
            <strong>person · 0.91</strong>
          </div>
          <div className="ts-reading tour-pop" style={d(1, 0.4)}>
            <span className="micro dim">RAD-NORTH-02</span>
            <strong>no return</strong>
          </div>
        </div>
        <div className="ts-conflict__q tour-pop" style={d(2, 0.5)}>
          ≠
        </div>
        <div className="ts-conflict__arb tour-pop" style={d(3, 0.5)} data-status="built">
          <strong>Arbitrator</strong>
          <Chip status="built" />
          <span className="micro">sets sensor_disagreement = true</span>
        </div>
        <div className="ts-conflict__out tour-pop" style={d(4, 0.5)}>
          Policy → <span className="mono">fallback_held</span> → supervisor review
        </div>
      </div>
    )
  }
  return (
    <div className="ts-sensors-wrap">
      <div className="ts-sensors">
        <SensorTile kind="optical" title="Optical / thermal" ids={ids('optical')} status="built" dim={false} />
        <SensorTile kind="radar" title="Radar" ids={ids('radar')} status="simulated" dim={false} />
        <SensorTile kind="acoustic" title="Acoustic" ids={ids('acoustic')} status="built" dim={false} />
        <SensorTile kind="ground" title="Ground signal" ids={ids('ground')} status="simulated" dim={false} />
      </div>
      {beat === 1 && (
        <div className="ts-input tour-pop">
          frames → <span className="mono">/api/cv/detect</span> · audio → <span className="mono">/api/agents/acoustic</span> · radar →{' '}
          <span className="mono">/api/agents/radar</span> · ground → <span className="mono">/api/agents/ground</span> → event bus
        </div>
      )}
    </div>
  )
}

/* ---------- 6. Policy tree ---------- */
function PolicyStage({ beat }: { beat: number }) {
  const rec = useRecording()
  const run = rec ? pickRun(rec) : null
  const level = run?.incident.threat_level ?? 'L4'
  const conf = run?.incident.confidence ?? 82
  const rows = [
    { q: 'Confidence below 75%?', yes: conf < 75, out: 'FALLBACK HELD → supervisor' },
    { q: 'sensor_disagreement flag set?', yes: false, out: 'FALLBACK HELD → supervisor', flag: true },
    { q: 'Level L1 or L2?', yes: level === 'L1' || level === 'L2', out: 'AUTO-DISPATCH (no human)' },
    { q: 'Level L5?', yes: level === 'L5', out: 'ADMINISTRATOR + second officer' },
    { q: 'Otherwise (L3 / L4)', yes: true, out: 'SUPERVISOR review' }
  ]
  const stop = rows.findIndex((r) => r.yes)
  return (
    <div className="ts-policy">
      {beat >= 1 && (
        <div className="ts-token tour-pop">
          <span className="micro dim">{run ? `recorded ${run.incident.incident_id}` : 'example'}</span>
          <strong className="num">
            {level} · {conf.toFixed(1)}%
          </strong>
        </div>
      )}
      <ol className="ts-tree">
        {rows.map((r, i) => {
          const visited = beat === 1 && i <= stop
          const hit = beat === 1 && i === stop
          const flag = beat === 2 && r.flag
          return (
            <li
              key={r.q}
              className={`ts-tree__row tour-pop${visited ? ' is-visited' : ''}${hit ? ' is-hit' : ''}${flag ? ' is-flag' : ''}`}
              style={visited ? { animationDelay: `${i * 0.7}s` } : d(i)}
            >
              <span className="ts-tree__q">{r.q}</span>
              <span className="ts-tree__arrow">yes →</span>
              <span className="ts-tree__out">{r.out}</span>
              {flag && (
                <span className="ts-tree__callout">
                  Computed by the arbitrator from the fused readings and stored on the incident <Chip status="built" />
                </span>
              )}
            </li>
          )
        })}
      </ol>
      <p className="micro dim">Source: backend/app/services/threat_engine.py · ThreatPolicyEngine.decide (policy VIGILANCE-DEMO-2.4)</p>
    </div>
  )
}

/* ---------- 7. Roles ---------- */
function RolesStage({ beat }: { beat: number }) {
  if (beat === 1) {
    return (
      <div className="ts-esc">
        <div className="ts-esc__track">
          {ESCALATION.map((e, i) => {
            const role = ROLES.find((r) => r.id === e.role)!
            return (
              <div key={e.role} className="ts-esc__node tour-pop" style={d(i, 0.3)} data-status={role.status}>
                {e.role === 'administrator' && <Lock size={16} aria-hidden="true" />}
                <strong>{role.title}</strong>
                <span className="micro">{e.act}</span>
                <Chip status="built" />
              </div>
            )
          })}
          <div className="ts-esc__card">
            <span className="lvl" data-level="L5">L5</span> INC
          </div>
        </div>
        <p className="dim">L5 approval is refused unless a second officer is named (403 otherwise). Every hop is written to the audit chain.</p>
      </div>
    )
  }
  if (beat === 2) {
    return (
      <div className="ts-gapcard tour-pop">
        <h3>How roles are enforced</h3>
        <div className="ts-gapcard__cols">
          <div>
            <Chip status="built" />
            <ul>
              <li>Bearer token on decide, invite, dispatch and sensor edits</li>
              <li>required_role compared with the signed-in role</li>
              <li>Reviewer identity taken from the session</li>
              <li>L5 needs a different commander or administrator, MFA-verified</li>
            </ul>
          </div>
          <div>
            <Chip status="built" />
            <ul>
              <li>Invites are single-use and bound to a role and sector</li>
              <li>Every decision records the officer and role in the audit chain</li>
              <li>Navigation shows each role only its own views</li>
              <li>Eight roles across four layers</li>
            </ul>
          </div>
        </div>
      </div>
    )
  }
  return (
    <div className="ts-roles">
      {ROLE_LAYERS.map((layer, li) => (
        <div key={layer} className="ts-roles__layer">
          <div className="ts-roles__name micro">{layer}</div>
          <div className="ts-roles__cards">
            {ROLES.filter((r) => r.layer === layer).map((r, i) => (
              <div key={r.id} className="ts-role tour-pop" data-status={r.status} style={d(li * 2 + i, 0.15)}>
                <div className="ts-role__head">
                  <strong>{r.title}</strong>
                  <Chip status="built" />
                </div>
                <span className="micro">{r.duty}</span>
                <span className="micro dim">Decides: {r.decides}</span>
              </div>
            ))}
          </div>
        </div>
      ))}
      <p className="micro dim">Each role carries its own authority; the server checks it on decisions, invites, dispatch and sensor edits.</p>
    </div>
  )
}

/* ---------- 9. Dispatch ---------- */
function DispatchStage() {
  const [last, setLast] = useState<{ rtt: number | null; transport: string | null; dest: string } | null>(null)
  const [ms, setMs] = useState(0)
  useEffect(() => {
    api
      .connectedMessages()
      .then((list) => {
        const m = list.find((x) => x.round_trip_ms !== null && (x.payload as Record<string, unknown>)?.transport)
        if (m) setLast({ rtt: m.round_trip_ms, transport: String((m.payload as Record<string, unknown>).transport), dest: m.destination_system })
      })
      .catch(() => undefined)
  }, [])
  const target = last?.rtt ?? 12
  useEffect(() => {
    let raf = 0
    const t0 = performance.now()
    const loop = (t: number) => {
      const phase = ((t - t0) % 5000) / 2760
      setMs(Math.min(target, +(phase * target).toFixed(1)))
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [target])
  return (
    <div className="ts-dispatch">
      <div className="ts-dispatch__lane">
        <div className="ts-dispatch__end">Vigilance API</div>
        <div className="ts-dispatch__wire">
          <span className="ts-dispatch__out">DISPATCH</span>
          <span className="ts-dispatch__ack">ACK</span>
        </div>
        <div className="ts-dispatch__end ts-dispatch__end--far">{last?.dest ?? 'Receiving system'}</div>
      </div>
      <div className="ts-dispatch__clock num">
        {ms} ms <span className="micro dim">{last ? `(last measured round trip, ${last.transport}; animation slowed)` : '(example; approve an incident to record one)'}</span>
      </div>
      <code className="micro">POST /api/connected-systems/receiver/&#123;system&#125; → ack_id, received_at</code>
      <Stamp>LOOPBACK RECEIVER · acknowledgement measured, not written by hand</Stamp>
    </div>
  )
}

/* ---------- 10. Audit tamper ---------- */
function AuditStage({ beat }: { beat: number }) {
  const rec = useRecording()
  const [verdict, setVerdict] = useState<ChainVerdict | null>(null)
  const [tampered, setTampered] = useState<AuditEntryOut[] | null>(null)
  const entries = rec ? allAuditEntries(rec) : []
  const victim = Math.min(2, Math.max(0, entries.length - 1))

  useEffect(() => {
    if (!rec) return
    const list = allAuditEntries(rec)
    let live = true
    const copy = list.map((e) => ({ ...e }))
    if (beat === 1 && copy[victim]) {
      const det = copy[victim].details ?? ''
      copy[victim].details = det.length > 0 ? det.slice(0, -1) + (det.endsWith('0') ? '1' : '0') : 'x'
    }
    setTampered(beat === 1 ? copy : null)
    void verifyAuditChainBrowser(copy).then((v) => live && setVerdict(v))
    return () => {
      live = false
    }
  }, [rec, beat, victim])

  if (!rec) return <p className="dim">Loading recorded chain</p>
  const shown = entries.slice(0, 6)
  const brokenIdx = verdict && !verdict.valid ? entries.findIndex((e) => e.id === verdict.brokenAtId) : -1
  return (
    <div className="ts-audit">
      <div className="ts-chain">
        {shown.map((e, i) => (
          <div key={e.id} className={`ts-block tour-pop${brokenIdx >= 0 && i >= brokenIdx ? ' is-broken' : ''}`} style={d(i, 0.2)}>
            <span className="micro dim mono">#{i + 1} {e.action.slice(0, 22)}</span>
            <span className="mono micro">prev {(e.previous_hash ?? '').slice(0, 10)}</span>
            <span className="mono micro">hash {e.entry_hash.slice(0, 10)}</span>
            {i < shown.length - 1 && <span className="ts-block__link" />}
          </div>
        ))}
      </div>
      {beat === 1 && tampered && (
        <div className="ts-diff tour-pop">
          <span className="micro dim">Local copy of entry #{victim + 1}, details field, last character changed:</span>
          <code className="ts-diff__old">{(entries[victim]?.details ?? '').slice(-48)}</code>
          <code className="ts-diff__new">{(tampered[victim]?.details ?? '').slice(-48)}</code>
        </div>
      )}
      {verdict && (
        <div className={`ts-verdict tour-pop${verdict.valid ? '' : ' is-broken'}`}>
          {verdict.valid ? (
            <>
              <strong>CHAIN VALID</strong> · {verdict.count} entries re-hashed in this browser · head{' '}
              <span className="mono">{verdict.headHash?.slice(0, 16)}</span>
            </>
          ) : (
            <>
              <strong>CHAIN BROKEN</strong> at <span className="mono">{verdict.brokenAtId}</span> ·{' '}
              {verdict.brokenReason?.split(':')[0]}
            </>
          )}
        </div>
      )}
      <p className="micro dim">Real SHA-256 over the recorded entries. The tamper only touches a copy in memory; the API is never called.</p>
    </div>
  )
}

/* ---------- 11. Saliency concept ---------- */
type RecordedSaliency = SaliencyOut & { recorded?: { at_utc: string; model: { revision: string | null } } }

function SaliencyStage() {
  const rec = useRecording()
  const run = rec?.runs[0]
  const [sal, setSal] = useState<RecordedSaliency | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [live, setLive] = useState(false)
  // The map was recorded once from the real detector (17 passes), so this step shows instantly.
  useEffect(() => {
    let on = true
    fetch('/demo/saliency.json')
      .then((r) => r.json())
      .then((r: RecordedSaliency) => on && setSal(r))
      .catch((e: unknown) => on && setErr(e instanceof Error ? e.message : String(e)))
    return () => {
      on = false
    }
  }, [])
  const rerun = async () => {
    setLive(true)
    setErr(null)
    try {
      setSal(await api.saliency(await (await fetch('/videos/visdrone_sample.jpg')).blob()))
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setLive(false)
    }
  }
  return (
    <div className="ts-sal">
      <div className="ts-sal__frame">
        <div className="demo-frame ts-sal__img" style={{ aspectRatio: run ? `${run.detect.image.width / run.detect.image.height}` : '16/9' }}>
          <img className="demo-frame__img" src="/videos/visdrone_sample.jpg" alt="" />
          {sal && (
            <div className="sx-sal" style={{ gridTemplate: `repeat(${sal.grid}, 1fr) / repeat(${sal.grid}, 1fr)` }}>
              {sal.normalized.flat().map((v, i) => (
                <span key={i} style={{ opacity: v * 0.75 }} />
              ))}
            </div>
          )}
        </div>
      </div>
      <div className="ts-sal__bars">
        <strong>Occlusion saliency</strong>
        {sal ? (
          <>
            <span className="micro mono">{sal.method}</span>
            <span className="micro dim">
              Brighter cell = more detection confidence lost when that cell is greyed out. Baseline confidence sum {sal.baseline_confidence_sum}.
              {sal.recorded && ` Recorded from the live detector (model rev ${String(sal.recorded.model.revision).slice(0, 8)}).`}
            </span>
          </>
        ) : err ? (
          <span className="micro dim">Could not load the saliency map: {err}</span>
        ) : (
          <span className="micro dim">Loading…</span>
        )}
        <button type="button" className="btn btn--sm" onClick={() => void rerun()} disabled={live} data-testid="saliency-rerun">
          {live ? 'Running 17 detector passes…' : 'Re-run live (about 8 s)'}
        </button>
        <strong>Shapley attribution</strong>
        <span className="micro dim">Shown on the Sensors &amp; Fusion view: exact values that sum to the fused score.</span>
      </div>
    </div>
  )
}

/* ---------- 13. Gap wall ---------- */
function MiniAnim({ kind }: { kind: GapAnim }) {
  switch (kind) {
    case 'persistence':
      return (
        <div className="mini mini--persist">
          {[0, 1, 2, 3, 4].map((i) => (
            <span key={i} className={`mini__frame${i === 1 ? ' is-flicker' : i >= 2 ? ' is-track' : ''}`} />
          ))}
        </div>
      )
    case 'zone':
      return (
        <div className="mini mini--zone">
          <span>Gate 60%</span>
          <i style={{ width: '60%' }} />
          <span>Ridge 85%</span>
          <i style={{ width: '85%' }} />
        </div>
      )
    case 'autolabel':
      return (
        <div className="mini mini--label">
          <span className="mini__card">dismissed: bird</span>
          <span className="mini__bin">dataset</span>
        </div>
      )
    case 'cluster':
      return (
        <div className="mini mini--cluster">
          {Array.from({ length: 10 }, (_, i) => (
            <span key={i} style={{ '--sx': `${(i * 37) % 90}%`, '--sy': `${(i * 53) % 80}%`, '--tx': `${i * 9}%`, '--ty': `${i % 2 ? 25 : 65}%` } as CSSProperties} />
          ))}
        </div>
      )
    case 'retrain':
      return (
        <div className="mini mini--retrain">
          {['label', 'train', 'eval', 'pin SHA', 'deploy'].map((step, i) => (
            <span key={step} style={{ animationDelay: `${i * 0.8}s` }}>
              {step}
            </span>
          ))}
          <span className="mini__loop">↺</span>
        </div>
      )
  }
}

const GROUP_TITLE: Record<GapGroup, string> = {
  design: 'Sensing, fusion and explanation',
  partial: 'Operations platform',
  found: 'Security and reliability'
}

function GapsStage({ beat }: { beat: number }) {
  const group: GapGroup = beat === 0 ? 'design' : beat === 1 ? 'partial' : 'found'
  const list = GAPS.filter((g) => g.group === group)
  return (
    <div className="ts-gaps">
      <h3>
        {GROUP_TITLE[group]} <span className="dim num">({list.length})</span>
      </h3>
      <div className="ts-gaps__grid">
        {list.map((g, i) => (
          <div key={g.id} className="ts-gap tour-pop" data-status={g.status} style={d(i, 0.06)}>
            <div className="ts-gap__head">
              <strong>{g.title}</strong>
              <Chip status={g.status} />
            </div>
            <span className="micro">{g.what}</span>
            <span className="micro dim">{g.tech}</span>
            {g.anim && <MiniAnim kind={g.anim} />}
          </div>
        ))}
      </div>
    </div>
  )
}

/* ---------- 14. Closing ---------- */
function Counter({ to, label, status }: { to: number; label: string; status: BuildStatus }) {
  const [n, setN] = useState(0)
  useEffect(() => {
    let raf = 0
    const t0 = performance.now()
    const loop = (t: number) => {
      const p = Math.min(1, (t - t0) / 1400)
      setN(Math.round(to * p))
      if (p < 1) raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [to])
  return (
    <div className="ts-count" data-status={status}>
      <span className="ts-count__n num">{n}</span>
      <span className="micro">{label}</span>
    </div>
  )
}

function ClosingStage() {
  const c = gapCounts()
  return (
    <div className="ts-close">
      <div className="ts-close__counts">
        <Counter to={c.capabilities} label="capabilities from the design" status="built" />
        <Counter to={4} label="sensor agents on the bus" status="built" />
        <Counter to={ROLES.length} label="enforced officer roles" status="built" />
      </div>
      <ul className="ts-close__list">
        {BUILT_FEATURES.map((f, i) => (
          <li key={f} className="tour-pop" style={d(i, 0.1)}>
            {f}
          </li>
        ))}
      </ul>
      <p className="mono micro dim">thebenmerlin-vigilance.hf.space</p>
      <h2 className="ts-close__q">Questions?</h2>
    </div>
  )
}

export function Stage({ id, beat }: { id: StageId; beat: number }) {
  switch (id) {
    case 'title':
      return <TitleStage beat={beat} />
    case 'architecture':
      return <ArchitectureStage beat={beat} />
    case 'sensors':
      return <SensorStage beat={beat} />
    case 'policy':
      return <PolicyStage beat={beat} />
    case 'roles':
      return <RolesStage beat={beat} />
    case 'dispatch':
      return <DispatchStage />
    case 'audit':
      return <AuditStage beat={beat} />
    case 'saliency':
      return <SaliencyStage />
    case 'gaps':
      return <GapsStage beat={beat} />
    case 'closing':
      return <ClosingStage />
  }
}
