import { useCallback, useState } from 'react'
import { api, errorMessage } from '../../api/client'
import { Empty, Notice, Panel } from '../../components/ui'
import { useAsyncData } from '../../hooks/useAsyncData'
import AerialFeedPanel from '../feeds/AerialFeedPanel'

interface Feedback {
  tone: 'ok' | 'bad'
  text: string
}

/** Real detections on the live Space; every incident raised from here is stored with source=demo. */
export default function LiveRunner() {
  const feeds = useAsyncData((s) => api.cvFeeds(s), 'demo-feeds')
  const aerial = feeds.data?.find((f) => f.view === 'aerial' && f.detector_applicable)
  const [raised, setRaised] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback | null>(null)

  const onRaised = useCallback((id: string | null) => {
    if (id) setRaised((list) => (list.includes(id) ? list : [id, ...list]))
  }, [])

  const purge = async () => {
    setBusy(true)
    setFeedback(null)
    try {
      const result = await api.deleteDemoIncidents()
      const deleted = typeof result.deleted === 'number' ? result.deleted : null
      setRaised([])
      setFeedback({ tone: 'ok', text: deleted === null ? 'Demo incidents purged' : `Purged ${deleted} demo incident(s)` })
    } catch (error) {
      setFeedback({ tone: 'bad', text: errorMessage(error) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="stack" data-testid="live-runner">
      <Notice tone="warn" testId="live-notice">
        <span className="badge" data-testid="live-tag">
          LIVE
        </span>{' '}
        Press play on the bundled drone footage (or load your own): every frame is sent to POST /api/cv/detect on the running
        Space, and a confirmed breach raises an incident on its own. Incidents raised here are stored with source=demo: hidden from the default incident list and removable below.
      </Notice>
      <AerialFeedPanel feedId={aerial?.id ?? 'UPLOAD'} incidentSource="demo" onIncidentRaised={onRaised} />
      <Panel
        title={`Demo incidents raised this session (${raised.length})`}
        testId="demo-incidents"
        actions={
          <button type="button" className="btn btn--sm btn--danger" onClick={() => void purge()} disabled={busy} data-testid="purge-demo">
            {busy ? 'PURGING' : 'Purge Demo Incidents'}
          </button>
        }
      >
        <div className="stack">
          {feedback && (
            <Notice tone={feedback.tone} testId="purge-feedback">
              {feedback.text}
            </Notice>
          )}
          {raised.length === 0 ? (
            <Empty>No incident raised yet. Run a detection, then raise it from the geofence panel.</Empty>
          ) : (
            <ul className="row mono" data-testid="demo-incident-ids">
              {raised.map((id) => (
                <li key={id} className="badge">
                  {id}
                </li>
              ))}
            </ul>
          )}
          <p className="dim">
            Purge sends DELETE /api/incidents/demo. It removes demo-tagged incidents and their linked authorizations and
            messages only; operational incidents and the audit chain are untouched.
          </p>
        </div>
      </Panel>
    </div>
  )
}
