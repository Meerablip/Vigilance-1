import { api } from '../api/client'
import { Notice, Panel, ViewHeader } from '../components/ui'
import { BENCHMARK } from '../config/benchmark'
import { useBackend } from '../hooks/backendStatusContext'
import { useAsyncData } from '../hooks/useAsyncData'
import { fmtUptime } from '../lib/format'

function Row({ label, value, testId }: { label: string; value: React.ReactNode; testId?: string }) {
  return (
    <>
      <dt>{label}</dt>
      <dd data-testid={testId}>{value}</dd>
    </>
  )
}

export default function ModelHealthView() {
  const backend = useBackend()
  const model = useAsyncData((s) => api.model(s), 'model', { intervalMs: 30000 })
  const h = backend.health
  const m = model.data
  const d = m?.detector
  const shaOk = !!m && m.sha256_verified && !!m.sha256 && m.sha256 === m.expected_sha256

  return (
    <div className="view" data-testid="model-health-view">
      <ViewHeader
        page="model_health"
        actions={
          <button type="button" className="btn btn--sm" onClick={() => { backend.refresh(); model.reload() }}>
            Refresh
          </button>
        }
      />
      {model.error && <Notice tone="bad">{model.error}</Notice>}
      <div className="split">
        <Panel title="Service health" testId="health-panel">
          <dl className="kv">
            <Row label="Backend state" value={backend.state} testId="health-status" />
            <Row label="API status" value={h?.status ?? '-'} />
            <Row label="Service" value={h?.service ?? '-'} />
            <Row label="Policy version" value={h?.policy_version ?? '-'} />
            <Row label="Database dialect" value={h ? `${h.database} (${h.database_connected ? 'connected' : 'unreachable'})` : '-'} testId="health-db" />
            <Row label="Uptime" value={fmtUptime(h?.uptime_s)} />
            <Row label="Audit chain (recent tail)" value={h ? (h.audit_chain_valid === null ? 'unknown' : h.audit_chain_valid ? 'valid' : 'BROKEN') : '-'} />
            <Row label="Model repo" value={h?.model_repo ?? '-'} testId="health-model-repo" />
            <Row label="Model loaded" value={h ? (h.model_loaded ? 'yes' : 'no') : '-'} />
            <Row label="Checked" value={h?.timestamp ?? '-'} />
          </dl>
        </Panel>
        <Panel title="Model" testId="model-card">
          <dl className="kv">
            <Row label="Repo" value={m?.repo ?? '-'} testId="model-repo" />
            <Row label="Revision" value={<span className="mono">{m?.revision ?? '-'}</span>} />
            <Row label="File" value={m ? `${m.filename ?? '-'} (${m.source ?? '-'})` : '-'} />
            <Row label="SHA-256" value={<span className="mono">{m?.sha256 ?? '-'}</span>} />
            <Row label="Pinned SHA-256" value={<span className="mono">{m?.expected_sha256 ?? '-'}</span>} />
            <Row label="Verification" value={m ? (shaOk ? 'VERIFIED (matches pin)' : 'NOT VERIFIED') : '-'} testId="model-sha-status" />
            <Row
              label="Calibration"
              value={m ? (m.calibration.available ? `${m.calibration.method}, ${m.calibration.points}-point` : 'unavailable') : '-'}
              testId="model-calibration"
            />
            <Row label="Last error" value={m ? (m.last_error ?? 'none') : '-'} />
          </dl>
        </Panel>
      </div>
      <div className="split">
        <Panel title="ONNX runtime" testId="detector-panel">
          <dl className="kv">
            <Row label="Session loaded" value={d ? (d.session_loaded ? 'yes' : 'no') : '-'} />
            <Row label="Engine" value={d ? `${d.engine} ${d.ort_version}` : '-'} />
            <Row label="Providers" value={d?.providers.join(', ') ?? '-'} />
            <Row label="Intra-op threads" value={d?.intra_op_num_threads ?? '-'} testId="detector-threads" />
            <Row label="Input" value={d ? `${d.input_hw[0]} x ${d.input_hw[1]} (${d.input_hw_source})` : '-'} testId="detector-input" />
            <Row label="Default conf / NMS IoU" value={d ? `${d.default_conf_threshold} / ${d.nms_iou_threshold}` : '-'} />
            <Row label="Capability" value={d?.capability ?? '-'} />
            <Row label="Classes" value={d ? `${d.classes.length}: ${d.classes.join(', ')}` : '-'} />
          </dl>
        </Panel>
        <Panel title="Static benchmark (not live telemetry)" testId="benchmark-panel">
          <table className="tbl">
            <tbody>
              {BENCHMARK.rows.map((r) => (
                <tr key={r.label}>
                  <td>{r.label}</td>
                  <td className="r num">{r.value}</td>
                </tr>
              ))}
              <tr>
                <td>Scope</td>
                <td className="r">{BENCHMARK.scope}</td>
              </tr>
            </tbody>
          </table>
          <p className="faint">Source: {BENCHMARK.source} for {BENCHMARK.model}. Valid for overhead imagery only.</p>
        </Panel>
      </div>
    </div>
  )
}
