import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api/client'
import { useBackend } from '../../hooks/backendStatusContext'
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

/** Operations feed: HF aerial footage, upload, camera or screen share -> real Vigil detections. Never fabricates boxes. */
export default function AerialFeedPanel({ feedId, incidentSource, onIncidentRaised }: Props) {
  const backend = useBackend()
  const source = useFeedSource('hf')
  const zone = useZone()
  const [conf, setConf] = useState(0.25)
  const [auto, setAuto] = useState(false)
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
  const loop = useDetectLoop({ capture, detect, auto })
  const { reset } = loop

  useEffect(() => {
    reset()
  }, [source.src, source.stream, reset])

  const result = loop.result
  const showZone = zone.zone !== null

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
        <FeedMedia
          kind={source.kind}
          src={source.src}
          stream={source.stream}
          onElement={setElement}
          onError={source.onMediaError}
        >
          <BBoxOverlay
            detections={result?.detections ?? []}
            zone={zone.zone}
            armed={zone.armed}
            breach={result?.tripwire.breach ?? false}
          />
          {showZone && zone.zone && <ZoneEditorLayer zone={zone.zone} active={zone.editing} onChange={zone.setZone} />}
        </FeedMedia>
        <div className="feed-split">
          <FeedStats loop={loop} />
          <GeofenceBreach zone={zone} result={result} feedId={feedId} incidentSource={incidentSource} onRaised={onIncidentRaised} />
        </div>
      </div>
    </section>
  )
}
