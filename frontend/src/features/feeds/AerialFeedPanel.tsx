import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { findAerial } from './aerialSources'
import { api } from '../../api/client'
import { useBackend } from '../../hooks/backendStatusContext'
import { incidentIdFrom } from '../../lib/format'
import BBoxOverlay from './BBoxOverlay'
import FeedControls from './FeedControls'
import FeedMedia from './FeedMedia'
import FeedStats from './FeedStats'
import GeofenceBreach, { ZoneEditorLayer } from './GeofenceBreach'
import type { FrameSource } from './useFrameSampler'
import { useDetectLoop } from './useDetectLoop'
import { useFeedSource } from './useFeedSource'
import { useFrameSampler } from './useFrameSampler'
import { useZone } from './useZone'

interface Props {
  feedId: string
  /** 'demo' tags raised incidents source=demo so they can be purged with DELETE /api/incidents/demo. */
  incidentSource?: 'operational' | 'demo'
  onIncidentRaised?: (incidentId: string | null) => void
}

interface Outcome {
  tone: 'bad' | 'warn'
  text: string
  incidentId: string | null
  level: string
  workflow: string
}

/** Operations feed: bundled drone footage, upload, camera or screen share -> real Vigil detections. Never fabricates boxes. */
export default function AerialFeedPanel({ feedId, incidentSource, onIncidentRaised }: Props) {
  const backend = useBackend()
  const source = useFeedSource('hf')
  const zone = useZone()
  const [conf, setConf] = useState(0.25)
  const [auto, setAuto] = useState(true)
  const [playing, setPlaying] = useState(false)
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const lastRaise = useRef(0)
  const element = useRef<FrameSource | null>(null)
  const setElement = useCallback((el: FrameSource | null) => {
    element.current = el
  }, [])
  const getSource = useCallback(() => element.current ?? source.stream, [source.stream])
  const capture = useFrameSampler(getSource)
  const detect = useCallback(
    (frame: Blob, signal: AbortSignal) =>
      api.detect(frame, { feedId, tripwireArmed: zone.armed, confThreshold: conf, zonePolygon: zone.zone }, signal),
    [feedId, zone.armed, zone.zone, conf]
  )
  const footage = source.mode === 'hf' && source.kind === 'video'
  // Video: analysis follows the play button (live captures run continuously). Stills use DETECT NOW.
  const loop = useDetectLoop({ capture, detect, auto: auto && source.kind === 'video' && (source.stream !== null || playing), minGapMs: 0 })
  const { reset } = loop
  const { setZone } = zone

  useEffect(() => {
    reset()
    setPlaying(false)
    setOutcome(null)
    lastRaise.current = 0
  }, [source.src, source.stream, reset])

  // Built-in footage carries its own restricted zone.
  useEffect(() => {
    if (source.mode === 'hf') setZone(findAerial(source.hfId).zone)
  }, [source.mode, source.hfId, setZone])

  const result = loop.result
  const showZone = zone.zone !== null

  // Automatic outcome: a breach that persists (3 of the last 5 frames) raises a demo incident, once a minute.
  useEffect(() => {
    if (!footage || !result || !result.tripwire.breach || !result.persistence?.persistent) return
    if (Date.now() - lastRaise.current < 60_000) return
    lastRaise.current = Date.now()
    void api
      .triggerIncident({
        feed_id: feedId,
        confidence: result.confidence_pct,
        detections_count: result.detections_count,
        detection_summary: result.summary,
        threat_level: result.threat_level,
        officer_email: null,
        source: 'demo'
      })
      .then((r) => {
        const id = incidentIdFrom(r)
        setOutcome({ tone: 'bad', text: `Breach confirmed in ${result.persistence?.hits} of the last ${result.persistence?.window} frames: ${result.tripwire.breach_count} object(s) in the restricted zone.`, incidentId: id, level: result.threat_level, workflow: String((r as Record<string, unknown>).workflow_status ?? '') })
        onIncidentRaised?.(id)
      })
      .catch((e: unknown) => setOutcome({ tone: 'warn', text: `Breach confirmed but the incident could not be recorded: ${errorMessage(e)}`, incidentId: null, level: result.threat_level, workflow: '' }))
  }, [footage, result, feedId, onIncidentRaised])

  return (
    <section className="panel" aria-label="Aerial feed" data-testid="aerial-feed-panel">
      <header className="panel__head">
        <span className="panel__title">Aerial feed - {feedId}</span>
        <span className="micro">{source.label}</span>
      </header>
      <div className="panel__body stack">
        <FeedControls
          source={source}
          confThreshold={conf}
          onConfThreshold={setConf}
          auto={auto}
          onAuto={setAuto}
          busy={loop.busy}
          canDetect={source.kind !== null}
          onDetect={() => void loop.detectNow()}
        />
        {backend.state !== 'READY' && (
          <div className="notice notice--warn" data-testid="feed-backend-notice">
            Backend is {backend.state}. Detection requests will fail until the Space is READY.
          </div>
        )}
        {source.notice && <div className="notice">{source.notice}</div>}
        {source.error && <div className="notice notice--bad">{source.error}</div>}
        {loop.error && (
          <div className="notice notice--bad" data-testid="detect-error">
            {loop.error}
          </div>
        )}
        {footage && (
          <p className="micro dim" data-testid="footage-hint">
            {findAerial(source.hfId).scenario} Press play: every frame is analysed automatically, and a confirmed breach raises an incident on its own.
          </p>
        )}
        <FeedMedia
          kind={source.kind}
          src={source.src}
          stream={source.stream}
          onElement={setElement}
          onError={source.onMediaError}
          autoPlay={!footage}
          onPlayingChange={setPlaying}
        >
          <BBoxOverlay
            detections={result?.detections ?? []}
            zone={zone.zone}
            armed={zone.armed}
            breach={result?.tripwire.breach ?? false}
          />
          {showZone && zone.zone && <ZoneEditorLayer zone={zone.zone} active={zone.editing} onChange={zone.setZone} />}
        </FeedMedia>
        {outcome && (
          <div className={`notice notice--${outcome.tone}`} role="status" data-testid="auto-outcome">
            <strong>OUTCOME</strong> · {outcome.text}
            {outcome.incidentId && (
              <>
                {' '}
                Incident <span className="mono">{outcome.incidentId}</span> raised at {outcome.level}
                {outcome.workflow ? `, routed to ${outcome.workflow.replace(/_/g, ' ')}` : ''}.
              </>
            )}
          </div>
        )}
        <div className="feed-split">
          <FeedStats loop={loop} />
          <GeofenceBreach zone={zone} result={result} feedId={feedId} incidentSource={incidentSource} onRaised={onIncidentRaised} />
        </div>
      </div>
    </section>
  )
}
