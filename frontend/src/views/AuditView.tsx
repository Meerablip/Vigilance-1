import { useState } from 'react'
import { api, errorMessage } from '../api/client'
import { Empty, Notice, Panel, ViewHeader } from '../components/ui'
import { useAsyncData } from '../hooks/useAsyncData'
import { fmtTs } from '../lib/format'
import type { AuditVerifyOut } from '../types/api'

const PAGE = 50

export default function AuditView() {
  const [action, setAction] = useState('')
  const [resource, setResource] = useState('')
  const [offset, setOffset] = useState(0)
  const [verify, setVerify] = useState<{ busy: boolean; result: AuditVerifyOut | null; error: string | null }>({
    busy: false,
    result: null,
    error: null
  })
  const page = useAsyncData(
    (s) => api.audit({ action: action || undefined, resource_id: resource || undefined, limit: PAGE, offset }, s),
    `audit-${action}-${resource}-${offset}`
  )
  const data = page.data

  const runVerify = async () => {
    setVerify({ busy: true, result: null, error: null })
    try {
      setVerify({ busy: false, result: await api.auditVerify(), error: null })
    } catch (error) {
      setVerify({ busy: false, result: null, error: errorMessage(error) })
    }
  }

  const v = verify.result
  return (
    <div className="view" data-testid="audit-view">
      <ViewHeader
        page="audit"
        actions={
          <button type="button" className="btn btn--primary" onClick={runVerify} disabled={verify.busy} data-testid="verify-chain">
            {verify.busy ? 'VERIFYING' : 'VERIFY CHAIN'}
          </button>
        }
      />
      {verify.error && <Notice tone="bad">{verify.error}</Notice>}
      {v && (
        <Notice tone={v.valid ? 'ok' : 'bad'} testId="verify-result">
          <dl className="kv">
            <dt>Chain</dt>
            <dd data-testid="verify-valid">{v.valid ? 'VALID' : 'BROKEN'}</dd>
            <dt>Entries checked</dt>
            <dd className="num" data-testid="verify-count">{v.count}</dd>
            <dt>Head hash</dt>
            <dd className="mono" data-testid="verify-head">{v.head_hash ?? '-'}</dd>
            {!v.valid && (
              <>
                <dt>Broken at</dt>
                <dd className="mono">{v.broken_at_id ?? '-'}</dd>
                <dt>Reason</dt>
                <dd>{v.broken_reason ?? '-'}</dd>
              </>
            )}
          </dl>
        </Notice>
      )}
      <div className="toolbar">
        <label className="field">
          <span>Action</span>
          <input className="input" value={action} placeholder="e.g. INCIDENT_CLASSIFIED_AND_ROUTED" onChange={(e) => { setAction(e.target.value); setOffset(0) }} />
        </label>
        <label className="field">
          <span>Resource ID</span>
          <input className="input" value={resource} placeholder="e.g. INC-2026-F0B64D" onChange={(e) => { setResource(e.target.value); setOffset(0) }} />
        </label>
        <button type="button" className="btn btn--sm" onClick={page.reload}>Refresh</button>
      </div>
      <Panel title={data ? `Audit log (${data.total} entries)` : 'Audit log'} flush testId="audit-table">
        {page.error && <Notice tone="bad">{page.error}</Notice>}
        {!data || data.items.length === 0 ? (
          <Empty>{page.loading ? 'Loading audit log' : 'No audit entries match'}</Empty>
        ) : (
          <div className="scroll-y">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Actor</th>
                  <th>Action</th>
                  <th>Resource</th>
                  <th>Details</th>
                  <th>Entry hash</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((e) => (
                  <tr key={e.id}>
                    <td className="mono">{fmtTs(e.timestamp)}</td>
                    <td>{e.user_identity}</td>
                    <td className="mono">{e.action}</td>
                    <td className="mono">{e.resource_type} {e.resource_id ?? ''}</td>
                    <td className="clip">{e.details}</td>
                    <td className="mono" title={e.entry_hash}>{e.entry_hash.slice(0, 12)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {data && (
        <div className="row">
          <button type="button" className="btn btn--sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Newer</button>
          <span className="num dim">
            {data.total === 0 ? 0 : offset + 1}-{Math.min(offset + PAGE, data.total)} of {data.total}
          </span>
          <button type="button" className="btn btn--sm" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Older</button>
        </div>
      )}
    </div>
  )
}
