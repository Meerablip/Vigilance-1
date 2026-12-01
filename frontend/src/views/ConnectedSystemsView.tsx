import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from '../api/client'
import { Empty, Notice, Panel, ViewHeader } from '../components/ui'
import { useAsyncData } from '../hooks/useAsyncData'
import { useOfficerSession } from '../hooks/useOfficerSession'
import { fmtMs, fmtTs } from '../lib/format'

export default function ConnectedSystemsView() {
  const systems = useAsyncData((s) => api.connectedStatus(s), 'cs-status')
  const messages = useAsyncData((s) => api.connectedMessages(s), 'cs-messages')
  const incidents = useAsyncData((s) => api.incidents({ include_demo: true }, s), 'cs-incidents')
  const session = useOfficerSession()
  const [ping, setPing] = useState<Record<string, string>>({})
  const [form, setForm] = useState({ incident: '', destination: '', summary: '' })
  const [feedback, setFeedback] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  const doPing = async (name: string) => {
    setPing((p) => ({ ...p, [name]: 'pinging' }))
    try {
      const res = await api.connectedPing(name)
      setPing((p) => ({ ...p, [name]: `ack ${JSON.stringify(res)}` }))
    } catch (error) {
      setPing((p) => ({ ...p, [name]: errorMessage(error) }))
    }
  }

  const dispatch = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api.connectedDispatch({
        incident_id: form.incident,
        destination_system: form.destination,
        payload_summary: form.summary,
        dispatched_by: session?.email ?? 'unauthenticated-operator'
      })
      setFeedback({ tone: 'ok', text: 'Recorded in the local ledger with a simulated acknowledgement. Nothing was transmitted.' })
      setForm((f) => ({ ...f, summary: '' }))
      messages.reload()
    } catch (error) {
      setFeedback({ tone: 'bad', text: errorMessage(error) })
    } finally {
      setBusy(false)
    }
  }

  const list = systems.data ?? []
  const msgs = messages.data ?? []

  return (
    <div className="view" data-testid="connected-systems-view">
      <ViewHeader page="connected_systems" />
      <Notice tone="warn" testId="simulated-banner">
        SIMULATED. Status, latency and acknowledgements come from a deterministic simulator. No packet leaves the API process.
      </Notice>
      {systems.error && <Notice tone="bad">{systems.error}</Notice>}
      <Panel title={`Connected systems (${list.length})`} flush testId="cs-status">
        {list.length === 0 ? (
          <Empty>{systems.loading ? 'Loading systems' : 'No systems reported'}</Empty>
        ) : (
          <div className="scroll-y">
            <table className="tbl">
              <thead>
                <tr>
                  <th>System</th>
                  <th>Protocol</th>
                  <th>Status</th>
                  <th className="r">Latency</th>
                  <th className="r">Packets</th>
                  <th>Delivery</th>
                  <th>Mode</th>
                  <th>Ping</th>
                </tr>
              </thead>
              <tbody>
                {list.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <div>{s.name}</div>
                      <div className="mono faint">{s.id}</div>
                    </td>
                    <td>{s.protocol}</td>
                    <td>{s.status}</td>
                    <td className="r num">{fmtMs(s.latency_ms)}</td>
                    <td className="r num">{s.packets_transmitted}</td>
                    <td className="num">{s.packet_delivery_rate}</td>
                    <td>
                      <span className="badge" data-testid="row-simulated">
                        <span className="dot" data-tone="warn" />
                        {s.simulated ? 'SIMULATED' : s.mode}
                      </span>
                    </td>
                    <td>
                      <button type="button" className="btn btn--sm" onClick={() => void doPing(s.name)}>PING</button>
                      {ping[s.name] && <div className="mono faint clip">{ping[s.name]}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <div className="split">
        <Panel title="Manual dispatch (simulated)" testId="cs-dispatch">
          <form className="stack" onSubmit={dispatch}>
            <label className="field">
              <span>Incident</span>
              <select className="select" required value={form.incident} onChange={(e) => setForm({ ...form, incident: e.target.value })}>
                <option value="" disabled>Select incident</option>
                {(incidents.data ?? []).map((i) => (
                  <option key={i.id} value={i.id}>{i.id} {i.threat_level}</option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Destination</span>
              <select className="select" required value={form.destination} onChange={(e) => setForm({ ...form, destination: e.target.value })}>
                <option value="" disabled>Select destination</option>
                {list.map((s) => (
                  <option key={s.id} value={s.name}>{s.name}</option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Payload summary</span>
              <textarea className="textarea" rows={2} required value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} />
            </label>
            <button type="submit" className="btn btn--primary" disabled={busy}>{busy ? 'RECORDING' : 'DISPATCH (SIMULATED)'}</button>
            {feedback && <Notice tone={feedback.tone}>{feedback.text}</Notice>}
          </form>
        </Panel>
        <Panel title={`Message ledger (${msgs.length})`} flush testId="cs-messages" actions={<button type="button" className="btn btn--sm" onClick={messages.reload}>Refresh</button>}>
          {messages.error && <Notice tone="bad">{messages.error}</Notice>}
          {msgs.length === 0 ? (
            <Empty>{messages.loading ? 'Loading ledger' : 'No messages recorded'}</Empty>
          ) : (
            <div className="scroll-y">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Created</th>
                    <th>Incident</th>
                    <th>Destination</th>
                    <th>Status</th>
                    <th className="r">RTT</th>
                  </tr>
                </thead>
                <tbody>
                  {msgs.map((m) => (
                    <tr key={m.id}>
                      <td className="mono">{fmtTs(m.created_at)}</td>
                      <td className="mono">{m.incident_id}</td>
                      <td>{m.destination_system}</td>
                      <td>{m.status}</td>
                      <td className="r num">{fmtMs(m.round_trip_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
    </div>
  )
}
