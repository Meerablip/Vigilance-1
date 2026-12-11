import { Play, RotateCcw, Send } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errorMessage } from '../api/client'
import { Empty, LevelBadge, Notice, Panel, ViewHeader } from '../components/ui'
import { useAsyncData } from '../hooks/useAsyncData'
import { useOfficerSession } from '../hooks/useOfficerSession'
import type { AgentResult, BusEvent, FusionAssessment, SensorOut } from '../types/api'
import './sensors.css'

const SECTOR = 'LOC-NORTH-01'
const CLIPS = ['footsteps', 'engine', 'helicopter', 'dog'] as const
const SCENARIOS = ['clear', 'walker', 'group', 'vehicle', 'drone'] as const
const MOD_COLOR: Record<string, string> = { vision: 'var(--l2)', radar: '#60a5fa', acoustic: 'var(--l3)', ground: '#c084fc' }

type Results = Partial<Record<'vision' | 'radar' | 'acoustic' | 'ground', AgentResult>>

async function fetchBlob(url: string): Promise<Blob> {
  const r = await fetch(url)
  if (!r.ok) throw new Error(`${url}: ${r.status}`)
  return r.blob()
}

function Bar({ value, color = 'var(--l2)', label }: { value: number; color?: string; label?: string }) {
  return (
    <div className="sx-bar" title={label}>
      <span style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%`, background: color }} />
    </div>
  )
}

function RadarMap({ map }: { map: number[][] }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const c = ref.current
    const ctx = c?.getContext('2d')
    if (!c || !ctx) return
    const rows = map.length
    const cols = map[0]?.length ?? 0
    const img = ctx.createImageData(cols, rows)
    const flat = map.flat()
    const lo = Math.min(...flat)
    const hi = Math.max(...flat)
    map.forEach((row, r) =>
      row.forEach((v, d) => {
        const t = (v - lo) / (hi - lo || 1)
        const i = ((rows - 1 - r) * cols + d) * 4
        img.data[i] = Math.round(255 * Math.max(0, t * 1.6 - 0.6))
        img.data[i + 1] = Math.round(255 * Math.min(1, t * 1.3))
        img.data[i + 2] = Math.round(120 + 135 * (1 - t))
        img.data[i + 3] = 255
      })
    )
    c.width = cols
    c.height = rows
    ctx.putImageData(img, 0, 0)
  }, [map])
  return <canvas ref={ref} className="sx-radar" aria-label="Range-Doppler map: range up, radial speed left to right" />
}

function T2Chart({ t2, ucl, labels }: { t2: number[]; ucl: number; labels: number[] }) {
  const w = 300
  const h = 90
  const max = Math.max(ucl * 1.5, ...t2)
  const pts = t2.map((v, i) => `${(i / Math.max(1, t2.length - 1)) * w},${h - (v / max) * h}`).join(' ')
  const y = h - (ucl / max) * h
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="sx-t2" preserveAspectRatio="none" aria-label="Hotelling T-squared over time">
      {labels.map((l, i) => (l ? <rect key={i} x={(i / labels.length) * w} y={0} width={w / labels.length + 0.5} height={h} fill="rgb(220 38 38 / 0.15)" /> : null))}
      <line x1={0} x2={w} y1={y} y2={y} stroke="var(--l3)" strokeDasharray="4 3" />
      <polyline points={pts} fill="none" stroke="#c084fc" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

function Registry({ sensors, reload }: { sensors: SensorOut[]; reload: () => void }) {
  const session = useOfficerSession()
  const [error, setError] = useState<string | null>(null)
  const setStatus = async (id: string, status: string) => {
    setError(null)
    try {
      await api.updateSensor(id, { status })
      reload()
    } catch (e) {
      setError(errorMessage(e))
    }
  }
  return (
    <Panel title={`Sensor registry (${sensors.length})`} flush testId="sensor-registry">
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="scroll-y">
        <table className="tbl">
          <thead>
            <tr>
              <th>Sensor</th>
              <th>Agent</th>
              <th>Sector</th>
              <th>Position</th>
              <th className="r">Quality</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {sensors.map((s) => (
              <tr key={s.id}>
                <td>
                  <div className="mono">{s.id}</div>
                  <div className="faint micro">{s.name}</div>
                </td>
                <td>
                  <span className="sx-dot" style={{ background: MOD_COLOR[s.modality] }} /> {s.modality}
                </td>
                <td className="mono">{s.location_id}</td>
                <td className="mono micro">{s.lat != null && s.lng != null ? `${s.lat.toFixed(4)}, ${s.lng.toFixed(4)}` : '-'}</td>
                <td className="r num">{s.data_quality.toFixed(1)}</td>
                <td>
                  {session ? (
                    <select className="select" value={s.status} onChange={(e) => void setStatus(s.id, e.target.value)} aria-label={`Status of ${s.id}`}>
                      {['online', 'degraded', 'calibrating', 'offline'].map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  ) : (
                    s.status
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!session && <p className="dim micro sx-pad">Sign in (Settings) as administrator, supervisor or ML engineer to edit sensors. Edits are audit-logged.</p>}
    </Panel>
  )
}

function FusionPanel({ assessment, onCommit, onClear, busy, committed }: {
  assessment: FusionAssessment | null
  onCommit: () => void
  onClear: () => void
  busy: boolean
  committed: string | null
}) {
  const a = assessment
  const maxPhi = Math.max(0.0001, ...Object.values(a?.shapley ?? {}).map(Math.abs))
  return (
    <Panel
      title={`Fusion engine · ${SECTOR}`}
      testId="fusion-panel"
      actions={
        <>
          <button type="button" className="btn btn--sm" onClick={onClear}>
            <RotateCcw size={14} aria-hidden="true" /> Clear window
          </button>
          <button type="button" className="btn btn--sm btn--primary" onClick={onCommit} disabled={busy || !a?.readings.length} data-testid="fusion-commit">
            <Send size={14} aria-hidden="true" /> Commit to policy engine
          </button>
        </>
      }
    >
      {!a || a.readings.length === 0 ? (
        <Empty>No readings in the {a?.window_s ?? 600}s window. Run the agents.</Empty>
      ) : (
        <div className="stack">
          <div className="row sx-fused">
            <div>
              <div className="micro dim">Fused threat score</div>
              <div className="sx-big num">{(a.fused_score * 100).toFixed(1)}%</div>
            </div>
            <LevelBadge level={a.threat_level} />
            <Bar value={a.fused_score} color="var(--l4)" />
          </div>
          <div>
            <div className="micro dim">Shapley attribution (exact; sums to the fused score)</div>
            {Object.entries(a.shapley).map(([m, v]) => (
              <div key={m} className="sx-phi">
                <span className="mono micro">{m}</span>
                <Bar value={Math.abs(v) / maxPhi} color={MOD_COLOR[m]} />
                <span className="num micro">{v >= 0 ? '+' : ''}{(v * 100).toFixed(1)}</span>
              </div>
            ))}
          </div>
          <Notice tone={a.arbitration.disagreement ? 'warn' : 'ok'} testId="arbitration">
            <strong>Arbitrator: {a.arbitration.disagreement ? 'SENSOR DISAGREEMENT' : 'agreement'}</strong>. {a.arbitration.reason}
            {a.arbitration.disagreement && ' Committing will hold the incident in fallback for supervisor review.'}
          </Notice>
          {committed && <Notice tone="ok" testId="fusion-committed">Committed: {committed}</Notice>}
          <p className="micro dim">{a.method}</p>
        </div>
      )}
    </Panel>
  )
}

function BusPanel({ events }: { events: BusEvent[] }) {
  return (
    <Panel title="Event bus (in-process, Kafka topic names)" flush testId="bus-panel">
      {events.length === 0 ? (
        <Empty>No events yet</Empty>
      ) : (
        <ul className="sx-bus">
          {events.slice(-14).reverse().map((e) => (
            <li key={e.offset} className="sx-bus__row">
              <span className="mono micro faint">#{e.offset}</span>
              <span className="mono micro" style={{ color: MOD_COLOR[e.modality ?? ''] ?? 'var(--text)' }}>{e.topic}</span>
              <span className="micro">{e.sensor_id ?? e.incident_id}</span>
              <span className="micro dim">{e.label ?? (e.workflow_status as string | undefined)}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

export default function SensorsView() {
  const sensors = useAsyncData((s) => api.sensors(s), 'sensors')
  const [results, setResults] = useState<Results>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [scenario, setScenario] = useState<string>('clear')
  const [clip, setClip] = useState<string>('footsteps')
  const [start, setStart] = useState(600)
  const [assessment, setAssessment] = useState<FusionAssessment | null>(null)
  const [events, setEvents] = useState<BusEvent[]>([])
  const [committed, setCommitted] = useState<string | null>(null)
  const offset = useRef(0)

  const refresh = useCallback(async () => {
    try {
      const [a, ev] = await Promise.all([api.fusion(SECTOR), api.busEvents(offset.current)])
      setAssessment(a)
      if (ev.length) {
        offset.current = ev[ev.length - 1].offset
        setEvents((old) => [...old, ...ev].slice(-60))
      }
    } catch {
      /* backend asleep: panels show their empty state */
    }
  }, [])

  useEffect(() => {
    void refresh()
    const t = setInterval(() => void refresh(), 2500)
    return () => clearInterval(t)
  }, [refresh])

  const run = async (kind: keyof Results, fn: () => Promise<AgentResult>) => {
    setBusy(kind)
    setError(null)
    try {
      const r = await fn()
      setResults((old) => ({ ...old, [kind]: r }))
      await refresh()
    } catch (e) {
      setError(`${kind}: ${errorMessage(e)}`)
    } finally {
      setBusy(null)
    }
  }

  const runVision = () =>
    run('vision', async () => {
      const r = await api.detect(await fetchBlob('/videos/visdrone_sample.jpg'), {
        feedId: 'CAM-NORTH-04',
        tripwireArmed: true,
        confThreshold: 0.25,
        zonePolygon: [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]
      })
      return { label: `${r.detections_count} object(s)`, present: r.detections_count > 0, confidence: (r.confidence_pct ?? 0) / 100, threat_score: 0, detections_count: r.detections_count, persistence: (r as unknown as Record<string, unknown>).persistence }
    })
  const runRadar = () => run('radar', () => api.agentRadar({ sensor_id: 'RAD-NORTH-02', scenario }))
  const runAcoustic = (name = clip) => run('acoustic', async () => api.agentAcoustic(await fetchBlob(`/audio/${name}.wav`), 'ACS-NORTH-06'))
  const runGround = () => run('ground', () => api.agentGround({ sensor_id: 'GND-NORTH-05', dataset: 'other-9', start, length: 400 }))

  const runScenario = async () => {
    setCommitted(null)
    await api.fusionClear(SECTOR).catch(() => undefined)
    await runVision()
    await runRadar()
    await runAcoustic()
    await runGround()
  }

  const commit = async () => {
    setBusy('commit')
    try {
      const r = await api.fusionCommit(SECTOR)
      setCommitted(`${String(r.incident_id)} · ${String(r.threat_level)} · ${String(r.workflow_status)}${r.sensor_disagreement ? ' · disagreement stored' : ''}`)
      await refresh()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const radarRes = results.radar as (AgentResult & { map_db?: number[][]; detections?: { range_m: number; speed_mps: number; snr_db: number; class: string }[]; algorithm?: string }) | undefined
  const acRes = results.acoustic as (AgentResult & { top?: { label: string; prob: number; category: string }[]; model?: { repo: string }; inference_ms?: number }) | undefined
  const gRes = results.ground as (AgentResult & { t2?: number[]; ucl?: number; labels?: number[]; peak?: { top_features: { feature: string; contribution: number }[] }; window_metrics?: { f1: number; precision: number; recall: number }; method?: string }) | undefined

  return (
    <div className="view" data-testid="sensors-view">
      <ViewHeader
        page="sensors"
        actions={
          <button type="button" className="btn btn--primary" onClick={() => void runScenario()} disabled={!!busy} data-testid="run-scenario">
            <Play size={14} aria-hidden="true" /> {busy ? `Running ${busy}` : 'Run all four agents'}
          </button>
        }
      />
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="sx-agents" data-testid="agents">
        <Panel title="Vision · CAM-NORTH-04" testId="agent-vision" actions={<button type="button" className="btn btn--sm" onClick={() => void runVision()} disabled={!!busy}>Run</button>}>
          <div className="stack">
            <span className="micro dim">Vigil YOLO11s (ONNX, SHA-pinned) on a sampled frame, with the 3-of-5 persistence filter</span>
            {results.vision ? (
              <>
                <strong>{results.vision.label}</strong>
                <span className="micro">confidence {(results.vision.confidence * 100).toFixed(1)}%</span>
                {results.vision.persistence != null && (
                  <span className="micro mono">persistence {JSON.stringify(results.vision.persistence)}</span>
                )}
              </>
            ) : (
              <Empty>Not run</Empty>
            )}
          </div>
        </Panel>

        <Panel
          title="Radar · RAD-NORTH-02"
          testId="agent-radar"
          actions={
            <>
              <select className="select" value={scenario} onChange={(e) => setScenario(e.target.value)} aria-label="Radar scenario">
                {SCENARIOS.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
              <button type="button" className="btn btn--sm" onClick={() => void runRadar()} disabled={!!busy}>Run</button>
            </>
          }
        >
          <div className="stack">
            <span className="micro dim">2-D CA-CFAR on a synthesised range-Doppler map (no radar hardware)</span>
            {radarRes?.map_db ? (
              <div className="row sx-top">
                <RadarMap map={radarRes.map_db} />
                <div className="stack">
                  <strong>{radarRes.label}</strong>
                  {(radarRes.detections ?? []).slice(0, 4).map((d, i) => (
                    <span key={i} className="mono micro">{d.range_m} m · {d.speed_mps} m/s · {d.snr_db} dB · {d.class}</span>
                  ))}
                </div>
              </div>
            ) : (
              <Empty>Not run</Empty>
            )}
          </div>
        </Panel>

        <Panel
          title="Acoustic · ACS-NORTH-06"
          testId="agent-acoustic"
          actions={
            <>
              <select className="select" value={clip} onChange={(e) => setClip(e.target.value)} aria-label="Audio clip">
                {CLIPS.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
              <button type="button" className="btn btn--sm" onClick={() => void runAcoustic()} disabled={!!busy}>Run</button>
            </>
          }
        >
          <div className="stack">
            <span className="micro dim">Pretrained Audio Spectrogram Transformer (AudioSet, int8 ONNX). Clips: ESC-50.</span>
            <audio controls src={`/audio/${clip}.wav`} className="sx-audio" />
            {acRes?.top ? (
              <>
                {acRes.top.map((t) => (
                  <div key={t.label} className="sx-phi">
                    <span className="micro">{t.label}</span>
                    <Bar value={t.prob} color="var(--l3)" />
                    <span className="num micro">{(t.prob * 100).toFixed(0)}%</span>
                  </div>
                ))}
                <span className="micro dim">category {String(acRes.category)} · {acRes.inference_ms} ms</span>
              </>
            ) : (
              <Empty>Not run</Empty>
            )}
          </div>
        </Panel>

        <Panel
          title="Ground signal · GND-NORTH-05"
          testId="agent-ground"
          actions={
            <>
              <input className="input sx-num" type="number" min={0} max={1100} step={50} value={start} onChange={(e) => setStart(Number(e.target.value))} aria-label="Window start sample" />
              <button type="button" className="btn btn--sm" onClick={() => void runGround()} disabled={!!busy}>Run</button>
            </>
          }
        >
          <div className="stack">
            <span className="micro dim">Hotelling T² process control replaying SKAB (public stand-in for SWaT)</span>
            {gRes?.t2 ? (
              <>
                <T2Chart t2={gRes.t2} ucl={gRes.ucl ?? 1} labels={gRes.labels ?? []} />
                <span className="micro">
                  <strong>{gRes.label}</strong> · top driver {gRes.peak?.top_features[0]?.feature} · window F1 {gRes.window_metrics?.f1}
                </span>
                <span className="micro dim">Red bands are SKAB's own anomaly labels; dashed line is the control limit.</span>
              </>
            ) : (
              <Empty>Not run</Empty>
            )}
          </div>
        </Panel>
      </div>
      <div className="split">
        <FusionPanel assessment={assessment} onCommit={() => void commit()} onClear={() => void api.fusionClear(SECTOR).then(refresh)} busy={!!busy} committed={committed} />
        <BusPanel events={events} />
      </div>
      {sensors.data && <Registry sensors={sensors.data} reload={sensors.reload} />}
      {sensors.error && <Notice tone="bad">{sensors.error}</Notice>}
    </div>
  )
}
