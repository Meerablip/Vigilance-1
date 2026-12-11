import { api } from '../api/client'
import { Empty, LevelBadge, Notice, Panel, ViewHeader } from '../components/ui'
import { useAsyncData } from '../hooks/useAsyncData'
import { fmtTs } from '../lib/format'
import './sensors.css'

export default function IntelligenceView() {
  const clusters = useAsyncData((s) => api.clusters(s), 'clusters', { intervalMs: 20000 })
  const labels = useAsyncData((s) => api.labels(s), 'labels', { intervalMs: 20000 })
  const retrain = useAsyncData((s) => api.retraining(s), 'retrain', { intervalMs: 20000 })
  const r = retrain.data

  return (
    <div className="view" data-testid="intelligence-view">
      <ViewHeader page="intelligence" />
      <Panel title={r ? `Retraining loop · ${r.labels}/${r.trigger_at} labels to trigger` : 'Retraining loop'} testId="retraining">
        {retrain.error && <Notice tone="bad">{retrain.error}</Notice>}
        {r && (
          <div className="sx-steps">
            {r.steps.map((s, i) => (
              <div key={s.id} className="sx-step" data-state={s.state}>
                <div className="micro dim">{i + 1}. {s.state.toUpperCase()}</div>
                <strong>{s.title}</strong>
                <div className="micro">{s.detail}</div>
              </div>
            ))}
          </div>
        )}
      </Panel>
      <div className="split">
        <Panel
          title={`Auto-labels from dismissals (${labels.data?.length ?? 0})`}
          flush
          testId="labels"
          actions={<a className="btn btn--sm" href="/api/analytics/labels/export" target="_blank" rel="noreferrer">Export JSONL</a>}
        >
          {!labels.data?.length ? (
            <Empty>{labels.loading ? 'Loading' : 'No dismissals yet. Dismiss an incident in Authorization with a reason (e.g. "bird on the fence").'}</Empty>
          ) : (
            <div className="scroll-y">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Incident</th>
                    <th>Label</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {labels.data.map((l) => (
                    <tr key={l.id}>
                      <td className="mono">{fmtTs(l.created_at)}</td>
                      <td className="mono">{l.incident_id}</td>
                      <td className="mono">{l.label}</td>
                      <td className="clip">{l.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <Panel title={`Recurring-event clusters (${clusters.data?.length ?? 0})`} flush testId="clusters">
          {!clusters.data?.length ? (
            <Empty>{clusters.loading ? 'Loading' : 'No incidents to cluster'}</Empty>
          ) : (
            <div className="scroll-y">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Sector</th>
                    <th className="r">Events</th>
                    <th>Time of day</th>
                    <th>Approach path</th>
                    <th>Levels</th>
                    <th>Pattern</th>
                  </tr>
                </thead>
                <tbody>
                  {clusters.data.slice(0, 20).map((c, i) => (
                    <tr key={i}>
                      <td className="mono">{c.location_id}</td>
                      <td className="r num">{c.count}</td>
                      <td className="mono">{c.hour_bucket}</td>
                      <td className="mono">{c.approach_path}</td>
                      <td>{c.levels.map((l) => <LevelBadge key={l} level={l} />)}</td>
                      <td>{c.recurring ? <span className="badge">RECURRING</span> : <span className="dim">single</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="micro dim sx-pad">Single-linkage in time per sector (gap at most 6 h); approach path is the order sensor types reported in.</p>
        </Panel>
      </div>
    </div>
  )
}
