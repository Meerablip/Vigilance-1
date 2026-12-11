import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errorMessage } from '../api/client'
import type { SaliencyOut } from '../types/api'
import { Empty, Notice, Panel, ViewHeader } from '../components/ui'
import BBoxOverlay from '../features/feeds/BBoxOverlay'
import FeedControls from '../features/feeds/FeedControls'
import FeedMedia from '../features/feeds/FeedMedia'
import FeedStats from '../features/feeds/FeedStats'
import GeofenceBreach, { ZoneEditorLayer } from '../features/feeds/GeofenceBreach'
import { useDetectLoop } from '../features/feeds/useDetectLoop'
import { useFeedSource } from '../features/feeds/useFeedSource'
import { useFrameSampler } from '../features/feeds/useFrameSampler'
import type { FrameSource } from '../features/feeds/useFrameSampler'
import { useZone } from '../features/feeds/useZone'
import './sensors.css'

export default function DetectionLabView() {
  const source = useFeedSource('file')
  const zone = useZone()
  const [conf, setConf] = useState(0.25)
  const [feedId, setFeedId] = useState('UPLOAD')
  const [showJson, setShowJson] = useState(false)
  const element = useRef<FrameSource | null>(null)
  const setElement = useCallback((el: FrameSource | null) => {
    element.current = el
  }, [])
  const getSource = useCallback(() => element.current ?? source.stream, [source.stream])
  const capture = useFrameSampler(getSource)
  const detect = useCallback(
    (frame: Blob, signal: AbortSignal) =>
      api.detect(frame, { feedId: feedId.trim() || 'UPLOAD', tripwireArmed: zone.armed, confThreshold: conf, zonePolygon: zone.zone }, signal),
    [feedId, zone.armed, zone.zone, conf]
  )
  const loop = useDetectLoop({ capture, detect })
  const { reset } = loop

  useEffect(() => {
    reset()
  }, [source.src, source.stream, reset])

  const result = loop.result
  const [sal, setSal] = useState<SaliencyOut | null>(null)
  const [salBusy, setSalBusy] = useState(false)
  const [salError, setSalError] = useState<string | null>(null)
  const explain = async () => {
    setSalBusy(true)
    setSalError(null)
    try {
      const frame = await capture()
      if (!frame) throw new Error('No frame to explain yet: load media first')
      setSal(await api.saliency(frame))
    } catch (e) {
      setSalError(errorMessage(e))
    } finally {
      setSalBusy(false)
    }
  }

  return (
    <div className="view" data-testid="detection-lab-view">
      <ViewHeader page="detection_lab" />
      <div className="lab-grid">
        <Panel title="Workbench" testId="lab-workbench">
          <div className="stack">
            <FeedControls
              source={source}
              modes={['file', 'hf']}
              showAuto={false}
              confThreshold={conf}
              onConfThreshold={setConf}
              auto={false}
              onAuto={() => undefined}
              busy={loop.busy}
              canDetect={source.kind !== null}
              onDetect={() => void loop.detectNow()}
            />
            {source.error && <Notice tone="bad">{source.error}</Notice>}
            {source.notice && <Notice>{source.notice}</Notice>}
            {loop.error && <Notice tone="bad" testId="detect-error">{loop.error}</Notice>}
            <FeedMedia kind={source.kind} src={source.src} stream={source.stream} onElement={setElement} onError={source.onMediaError}>
              <BBoxOverlay detections={result?.detections ?? []} zone={zone.zone} armed={zone.armed} breach={result?.tripwire.breach ?? false} />
              {zone.zone && <ZoneEditorLayer zone={zone.zone} active={zone.editing} onChange={zone.setZone} />}
              {sal && (
                <div className="sx-sal" data-testid="saliency-overlay" style={{ gridTemplate: `repeat(${sal.grid}, 1fr) / repeat(${sal.grid}, 1fr)` }}>
                  {sal.normalized.flat().map((v, i) => (
                    <span key={i} style={{ opacity: v * 0.7 }} />
                  ))}
                </div>
              )}
            </FeedMedia>
          </div>
        </Panel>
        <div className="stack">
          <Panel title="Tripwire and incident">
            <label className="field">
              <span>Feed ID</span>
              <input className="input" maxLength={64} value={feedId} onChange={(e) => setFeedId(e.target.value)} />
            </label>
            <GeofenceBreach zone={zone} result={result} feedId={feedId.trim() || 'UPLOAD'} />
          </Panel>
          <Panel title="Timings">
            <FeedStats loop={loop} />
          </Panel>
          <Panel
            title="Explain (occlusion saliency)"
            testId="saliency-panel"
            actions={
              <button type="button" className="btn btn--sm" onClick={() => void explain()} disabled={salBusy || source.kind === null} data-testid="explain">
                {salBusy ? 'EXPLAINING' : 'Explain'}
              </button>
            }
          >
            <p className="dim micro">
              Greys out each cell of a 4x4 grid and re-runs the real detector (17 runs). The brighter the cell, the more detection
              confidence it carries.
            </p>
            {salError && <Notice tone="bad">{salError}</Notice>}
            {sal && <p className="mono micro">{sal.method}, baseline {sal.baseline_confidence_sum}</p>}
          </Panel>
        </div>
      </div>
      <Panel
        title={`Detections${result ? ` (${result.detections_count})` : ''}`}
        flush
        testId="lab-detections"
        actions={
          <button type="button" className="btn btn--sm" aria-pressed={showJson} onClick={() => setShowJson((s) => !s)}>
            {showJson ? 'TABLE' : 'RAW JSON'}
          </button>
        }
      >
        {!result ? (
          <Empty>Run DETECT NOW on an image or video frame to see calibrated and raw confidence per detection.</Empty>
        ) : showJson ? (
          <pre className="json" data-testid="lab-json">{JSON.stringify(result, null, 2)}</pre>
        ) : (
          <div className="scroll-y">
            <table className="tbl">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Class</th>
                  <th className="r">Calibrated</th>
                  <th className="r">Raw</th>
                  <th>BBox (x1 y1 x2 y2)</th>
                  <th>In zone</th>
                </tr>
              </thead>
              <tbody>
                {result.detections.map((d, i) => (
                  <tr key={i}>
                    <td className="num">{i + 1}</td>
                    <td>{d.class_name}</td>
                    <td className="r num">{(d.confidence * 100).toFixed(1)}%</td>
                    <td className="r num">{(d.raw_confidence * 100).toFixed(1)}%</td>
                    <td className="mono">{d.bbox.map((n) => n.toFixed(3)).join(' ')}</td>
                    <td>{d.in_zone ? 'yes' : 'no'}</td>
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
