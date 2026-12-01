import { useState } from 'react'
import { API_BASE_URL, buildHeaders } from '../api/client'
import { fmtMs } from '../lib/format'
import { Panel } from './ui'

const ENDPOINTS = [
  '/health',
  '/model',
  '/cv/status',
  '/cv/feeds',
  '/incidents/',
  '/authorizations/queue',
  '/audit/verify',
  '/connected-systems/status',
  '/auth/system-status'
] as const

interface Probe {
  path: string
  status: number | null
  ms: number | null
  note: string
}

async function probe(path: string): Promise<Probe> {
  const started = performance.now()
  try {
    const res = await fetch(`${API_BASE_URL}${path}`, { headers: buildHeaders(undefined) })
    const body = await res.text()
    let json = true
    try {
      JSON.parse(body)
    } catch {
      json = false
    }
    return { path, status: res.status, ms: performance.now() - started, note: res.ok ? (json ? 'JSON' : 'NOT JSON') : 'error' }
  } catch (error) {
    return { path, status: null, ms: performance.now() - started, note: error instanceof Error ? error.message : 'network error' }
  }
}

export default function Diagnostics() {
  const [rows, setRows] = useState<Probe[]>([])
  const [busy, setBusy] = useState(false)

  const run = async () => {
    setBusy(true)
    setRows(await Promise.all(ENDPOINTS.map(probe)))
    setBusy(false)
  }

  return (
    <Panel
      title="API endpoint diagnostics"
      testId="diagnostics"
      flush
      actions={
        <button type="button" className="btn btn--sm" onClick={() => void run()} disabled={busy}>
          {busy ? 'PROBING' : 'RUN DIAGNOSTICS'}
        </button>
      }
    >
      <p className="dim diag-note">
        Base URL <span className="mono">{API_BASE_URL}</span>. Read-only GET probes.
      </p>
      {rows.length > 0 && (
        <table className="tbl">
          <thead>
            <tr>
              <th>Endpoint</th>
              <th className="r">HTTP</th>
              <th className="r">Time</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.path}>
                <td className="mono">{r.path}</td>
                <td className="r num">{r.status ?? '-'}</td>
                <td className="r num">{fmtMs(r.ms, 0)}</td>
                <td>{r.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  )
}
