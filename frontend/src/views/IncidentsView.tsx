import { useEffect, useState } from 'react'
import { api, errorMessage } from '../api/client'
import { Empty, LevelBadge, Notice, Panel, ViewHeader } from '../components/ui'
import { SECTORS } from '../config/sectors'
import { useAsyncData } from '../hooks/useAsyncData'
import { fmtTs, parseSensors } from '../lib/format'
import type { IncidentOut, LooseResponse } from '../types/api'
import './sensors.css'

const LEVELS = ['L1', 'L2', 'L3', 'L4', 'L5']
const WORKFLOWS = ['automated_dispatched', 'fallback_held', 'pending_authorization']

/** Replays the incident's recorded audit trail step by step (routing, decisions, dispatch). */
function Timeline({ incidentId }: { incidentId: string }) {
  const audit = useAsyncData((s) => api.audit({ limit: 200 }, s), `tl-${incidentId}`)
  const entries = (audit.data?.items ?? []).filter((e) => e.resource_id === incidentId || (e.details ?? '').includes(incidentId)).reverse()
  const [shown, setShown] = useState(0)
  const [playing, setPlaying] = useState(false)
  useEffect(() => {
    if (!playing) return
    if (shown >= entries.length) {
      setPlaying(false)
      return
    }
    const t = setTimeout(() => setShown((n) => n + 1), 900)
    return () => clearTimeout(t)
  }, [playing, shown, entries.length])
  return (
    <Panel
      title={`Timeline playback (${entries.length} audit entries)`}
      testId="incident-timeline"
      actions={
        <>
          <button type="button" className="btn btn--sm" onClick={() => { setShown(0); setPlaying(true) }} disabled={!entries.length}>Play</button>
          <button type="button" className="btn btn--sm" onClick={() => { setPlaying(false); setShown(entries.length) }} disabled={!entries.length}>All</button>
        </>
      }
    >
      {!entries.length ? (
        <Empty>{audit.loading ? 'Loading' : 'No audit entries found for this incident in the newest 200.'}</Empty>
      ) : (
        <ol className="sx-timeline">
          {entries.map((e, n) => (
            <li key={e.id} data-on={n < shown || (!playing && shown === 0)}>
              <span className="mono">{fmtTs(e.timestamp)}</span> <strong className="mono">{e.action}</strong>
              <div className="micro dim">{e.user_identity} · {e.details}</div>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  )
}

function IncidentDetail({ summary }: { summary: IncidentOut }) {
  const detail = useAsyncData((s) => api.incident(summary.id, s), `inc-${summary.id}`)
  const i = detail.data ?? summary
  return (
    <Panel title={`Incident ${i.id}`} testId="incident-detail">
      {detail.error && <Notice tone="warn">Showing list data. Detail fetch failed: {detail.error}</Notice>}
      <dl className="kv">
        <dt>Level</dt>
        <dd>
          <LevelBadge level={i.threat_level} />
        </dd>
        <dt>Confidence</dt>
        <dd className="num">
          {i.confidence.toFixed(1)}% (uncertainty {i.uncertainty_score?.toFixed(1) ?? '-'})
        </dd>
        <dt>Workflow</dt>
        <dd>{i.workflow_status}</dd>
        <dt>Authorization</dt>
        <dd>{i.authorization_status}</dd>
        <dt>Communication</dt>
        <dd>{i.communication_status ?? '-'}</dd>
        <dt>Location</dt>
        <dd className="mono">{i.location_id}</dd>
        <dt>Sensors</dt>
        <dd className="mono">{parseSensors(i.sensors_contributing).join(', ') || '-'}</dd>
        <dt>Source</dt>
        <dd>{i.source}</dd>
        <dt>Sensor disagreement</dt>
        <dd data-testid="disagreement-flag">{i.sensor_disagreement ? 'YES (arbitrator flag stored)' : 'no'}</dd>
        <dt>Policy</dt>
        <dd className="mono">{i.policy_version}</dd>
        <dt>Created</dt>
        <dd className="mono">{fmtTs(i.created_at)}</dd>
        <dt>Summary</dt>
        <dd>{i.summary}</dd>
        <dt>Description</dt>
        <dd>{i.description}</dd>
        <dt>Decision</dt>
        <dd>{i.decision_reason ?? '-'}</dd>
      </dl>
    </Panel>
  )
}

function IncidentPanels({ summary }: { summary: IncidentOut }) {
  return (
    <div className="stack">
      <IncidentDetail summary={summary} />
      <Timeline incidentId={summary.id} />
    </div>
  )
}

function PolicyTest({ onCreated }: { onCreated: () => void }) {
  const [form, setForm] = useState({
    threat_level: 'L2',
    confidence: '85',
    location_id: SECTORS[0].id as string,
    summary: '',
    description: '',
    sensors: 'MANUAL-TEST',
    disagreement: false,
    source: 'demo' as 'demo' | 'operational'
  })
  const [busy, setBusy] = useState(false)
  const [out, setOut] = useState<{ ok: boolean; body: LooseResponse | string } | null>(null)
  const set = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => setForm((f) => ({ ...f, [k]: v }))

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const body = await api.evaluate({
        threat_level: form.threat_level,
        confidence: Number(form.confidence),
        location_id: form.location_id,
        summary: form.summary,
        description: form.description,
        sensors_contributing: form.sensors.split(',').map((s) => s.trim()).filter(Boolean),
        sensor_disagreement: form.disagreement,
        source: form.source
      })
      setOut({ ok: true, body })
      onCreated()
    } catch (error) {
      setOut({ ok: false, body: errorMessage(error) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title="Policy test (creates a record)" testId="policy-test">
      <form className="stack" onSubmit={submit}>
        <div className="toolbar">
          <label className="field">
            <span>Level</span>
            <select className="select" value={form.threat_level} onChange={(e) => set('threat_level', e.target.value)}>
              {LEVELS.map((l) => (
                <option key={l}>{l}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Confidence %</span>
            <input className="input" type="number" min={0} max={100} step={0.1} value={form.confidence} onChange={(e) => set('confidence', e.target.value)} />
          </label>
          <label className="field">
            <span>Sector</span>
            <select className="select" value={form.location_id} onChange={(e) => set('location_id', e.target.value)}>
              {SECTORS.map((s) => (
                <option key={s.id}>{s.id}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Record source</span>
            <select className="select" value={form.source} onChange={(e) => set('source', e.target.value as 'demo' | 'operational')}>
              <option value="demo">demo (hidden by default)</option>
              <option value="operational">operational</option>
            </select>
          </label>
        </div>
        <label className="field">
          <span>Summary</span>
          <input className="input" required value={form.summary} onChange={(e) => set('summary', e.target.value)} />
        </label>
        <label className="field">
          <span>Description</span>
          <textarea className="textarea" rows={2} required value={form.description} onChange={(e) => set('description', e.target.value)} />
        </label>
        <div className="toolbar">
          <label className="field">
            <span>Sensors (comma separated)</span>
            <input className="input" value={form.sensors} onChange={(e) => set('sensors', e.target.value)} />
          </label>
          <label className="check">
            <input type="checkbox" checked={form.disagreement} onChange={(e) => set('disagreement', e.target.checked)} />
            Sensor disagreement
          </label>
          <button type="submit" className="btn btn--primary" disabled={busy}>
            {busy ? 'EVALUATING' : 'EVALUATE POLICY'}
          </button>
        </div>
        {out && (out.ok ? <pre className="json" data-testid="policy-result">{JSON.stringify(out.body, null, 2)}</pre> : <Notice tone="bad">{String(out.body)}</Notice>)}
      </form>
    </Panel>
  )
}

export default function IncidentsView() {
  const [level, setLevel] = useState('')
  const [workflow, setWorkflow] = useState('')
  const [demo, setDemo] = useState(false)
  const [selected, setSelected] = useState<IncidentOut | null>(null)
  const key = `inc-${level}-${workflow}-${demo}`
  const list = useAsyncData(
    (s) => api.incidents({ threat_level: level || undefined, workflow_status: workflow || undefined, include_demo: demo }, s),
    key,
    { intervalMs: 20000 }
  )
  const rows = list.data ?? []

  return (
    <div className="view" data-testid="incidents-view">
      <ViewHeader page="incidents" actions={<button type="button" className="btn btn--sm" onClick={list.reload}>Refresh</button>} />
      <div className="toolbar">
        <label className="field">
          <span>Threat level</span>
          <select className="select" value={level} onChange={(e) => setLevel(e.target.value)} data-testid="filter-level">
            <option value="">All</option>
            {LEVELS.map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Workflow status</span>
          <input className="input" list="workflow-options" value={workflow} placeholder="any" onChange={(e) => setWorkflow(e.target.value)} data-testid="filter-workflow" />
          <datalist id="workflow-options">
            {WORKFLOWS.map((w) => (
              <option key={w} value={w} />
            ))}
          </datalist>
        </label>
        <label className="check">
          <input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} data-testid="filter-demo" />
          Include demo records
        </label>
      </div>
      <div className="split">
        <Panel title={`Incidents (${rows.length})`} flush testId="incidents-table">
          {list.error && <Notice tone="bad">{list.error}</Notice>}
          {rows.length === 0 && !list.error ? (
            <Empty>{list.loading ? 'Loading incidents' : 'No incidents match the filters'}</Empty>
          ) : (
            <div className="scroll-y">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Time</th>
                    <th>Level</th>
                    <th className="r">Conf %</th>
                    <th>Sector</th>
                    <th>Workflow</th>
                    <th>Source</th>
                    <th>Summary</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((i) => (
                    <tr
                      key={i.id}
                      tabIndex={0}
                      aria-selected={selected?.id === i.id}
                      onClick={() => setSelected(i)}
                      onKeyDown={(e) => e.key === 'Enter' && setSelected(i)}
                    >
                      <td className="mono">{i.id}</td>
                      <td className="mono">{fmtTs(i.timestamp)}</td>
                      <td>
                        <LevelBadge level={i.threat_level} />
                      </td>
                      <td className="r num">{i.confidence.toFixed(1)}</td>
                      <td className="mono">{i.location_id}</td>
                      <td>{i.workflow_status}</td>
                      <td>{i.source}</td>
                      <td className="clip">{i.summary}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <div className="stack">
          {selected ? <IncidentPanels key={selected.id} summary={selected} /> : <Panel title="Incident detail"><Empty>Select an incident row to inspect it.</Empty></Panel>}
          <PolicyTest onCreated={list.reload} />
        </div>
      </div>
    </div>
  )
}
