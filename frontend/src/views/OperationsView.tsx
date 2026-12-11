import { useCallback, useState } from 'react'
import { api } from '../api/client'
import TacticalMap from '../components/TacticalMap'
import { Empty, LevelBadge, Notice, Panel, ViewHeader } from '../components/ui'
import AerialFeedPanel from '../features/feeds/AerialFeedPanel'
import { useAsyncData } from '../hooks/useAsyncData'
import { fmtTs } from '../lib/format'

export default function OperationsView() {
  const [showDemo, setShowDemo] = useState(false)
  const [focusId, setFocusId] = useState<string | null>(null)
  const incidents = useAsyncData((s) => api.incidents({ include_demo: showDemo }, s), `ops-${showDemo}`, {
    intervalMs: 15000
  })
  const feeds = useAsyncData((s) => api.cvFeeds(s), 'feeds')
  const sensors = useAsyncData((s) => api.sensors(s), 'ops-sensors')
  const aerial = feeds.data?.find((f) => f.view === 'aerial' && f.detector_applicable)
  const list = incidents.data ?? []
  const { reload } = incidents
  const onRaised = useCallback(() => {
    setShowDemo(true)
    reload()
  }, [reload])

  return (
    <div className="view" data-testid="operations-view">
      <ViewHeader page="operations" />
      <div className="ops-grid">
        <Panel
          title="Tactical map"
          testId="ops-map-panel"
          actions={
            <label className="check">
              <input type="checkbox" checked={showDemo} onChange={(e) => setShowDemo(e.target.checked)} />
              Include demo
            </label>
          }
        >
          <TacticalMap incidents={list} sensors={sensors.data ?? undefined} focusId={focusId} onSelect={setFocusId} />
        </Panel>
        <AerialFeedPanel feedId={aerial?.id ?? 'UPLOAD'} onIncidentRaised={onRaised} />
      </div>
      <Panel title={`Live incidents (${list.length})`} flush testId="ops-incidents">
        {incidents.error && <Notice tone="bad">{incidents.error}</Notice>}
        {list.length === 0 && !incidents.error ? (
          <Empty>{incidents.loading ? 'Loading incidents' : 'No incidents recorded'}</Empty>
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
                </tr>
              </thead>
              <tbody>
                {list.slice(0, 12).map((i) => (
                  <tr key={i.id} aria-selected={i.id === focusId} onClick={() => setFocusId(i.id)}>
                    <td className="mono">{i.id}</td>
                    <td className="mono">{fmtTs(i.timestamp)}</td>
                    <td>
                      <LevelBadge level={i.threat_level} />
                    </td>
                    <td className="r num">{i.confidence.toFixed(1)}</td>
                    <td className="mono">{i.location_id}</td>
                    <td>{i.workflow_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}
