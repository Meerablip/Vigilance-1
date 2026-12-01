import { useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import { useOfficerSession } from '../../hooks/useOfficerSession'
import { incidentIdFrom } from '../../lib/format'
import type { DetectResponse, Point, Polygon } from '../../types/api'
import { clamp01, insertVertex, round4 } from './geometry'
import { MIN_VERTICES, defaultZone } from './useZone'
import type { ZoneState } from './useZone'

interface LayerProps {
  zone: Polygon
  active: boolean
  onChange: (zone: Polygon) => void
}

/** Transparent layer over the media stage: click to add a vertex, drag a handle to move it, Alt+click a handle to remove it. */
export function ZoneEditorLayer({ zone, active, onChange }: LayerProps) {
  const layer = useRef<HTMLDivElement>(null)
  const dragging = useRef<number | null>(null)

  const toPoint = (e: ReactPointerEvent): Point => {
    const r = layer.current?.getBoundingClientRect()
    if (!r || r.width === 0 || r.height === 0) return [0, 0]
    return [round4(clamp01((e.clientX - r.left) / r.width)), round4(clamp01((e.clientY - r.top) / r.height))]
  }

  return (
    <div
      ref={layer}
      className="zone-layer"
      data-active={active}
      data-testid="zone-layer"
      onPointerDown={(e) => {
        if (active && e.target === e.currentTarget) onChange(insertVertex(zone, toPoint(e)))
      }}
      onPointerMove={(e) => {
        if (dragging.current === null) return
        const i = dragging.current
        onChange(zone.map((v, idx) => (idx === i ? toPoint(e) : v)))
      }}
      onPointerUp={() => {
        dragging.current = null
      }}
    >
      {active &&
        zone.map(([x, y], i) => (
          <button
            key={i}
            type="button"
            className="zone-handle"
            aria-label={`Zone vertex ${i + 1}`}
            style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
            onPointerDown={(e) => {
              e.stopPropagation()
              if (e.altKey) {
                if (zone.length > MIN_VERTICES) onChange(zone.filter((_, idx) => idx !== i))
                return
              }
              dragging.current = i
              e.currentTarget.setPointerCapture?.(e.pointerId)
            }}
          />
        ))}
    </div>
  )
}

interface PanelProps {
  zone: ZoneState
  result: DetectResponse | null
  feedId: string
  /** Tag stored with a raised incident; the Demo view uses 'demo' so Operations hides it by default. */
  incidentSource?: 'operational' | 'demo'
  onRaised?: (incidentId: string | null) => void
}

export default function GeofenceBreach({ zone: z, result, feedId, incidentSource = 'operational', onRaised }: PanelProps) {
  const session = useOfficerSession()
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  const tripwire = result?.tripwire
  const canRaise = !!result && result.detections_count > 0 && !busy

  const raise = async () => {
    if (!result) return
    if (!confirming) {
      setConfirming(true)
      clearTimeout(timer.current)
      timer.current = setTimeout(() => setConfirming(false), 5000)
      return
    }
    clearTimeout(timer.current)
    setConfirming(false)
    setBusy(true)
    try {
      const response = await api.triggerIncident({
        feed_id: feedId,
        confidence: result.confidence_pct,
        detections_count: result.detections_count,
        detection_summary: result.summary,
        threat_level: result.threat_level,
        officer_email: session?.email ?? null,
        source: incidentSource
      })
      const id = incidentIdFrom(response)
      setMessage({ tone: 'ok', text: id ? `Incident ${id} recorded` : 'Incident recorded' })
      onRaised?.(id)
    } catch (error) {
      setMessage({ tone: 'bad', text: errorMessage(error) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="stack" data-testid="geofence-panel">
      <div className="row">
        <label className="check">
          <input type="checkbox" checked={z.armed} onChange={(e) => z.setArmed(e.target.checked)} />
          Tripwire armed
        </label>
        <button
          type="button"
          className={`btn btn--sm${z.editing ? ' btn--active' : ''}`}
          aria-pressed={z.editing}
          disabled={!z.zone}
          onClick={() => z.setEditing(!z.editing)}
        >
          Edit zone
        </button>
        <button type="button" className="btn btn--sm" onClick={() => z.setZone(defaultZone())}>
          Reset
        </button>
        <button type="button" className="btn btn--sm" onClick={() => z.setZone(null)}>
          Clear
        </button>
      </div>
      <div className="row mono" data-testid="zone-vertices">
        {z.zone ? (
          z.zone.map(([x, y], i) => (
            <span key={i} className="badge">
              {i + 1}: {x.toFixed(2)},{y.toFixed(2)}
            </span>
          ))
        ) : (
          <span className="dim">No zone defined</span>
        )}
      </div>
      <div className="row">
        <span className="micro">Breach</span>
        <span className="badge" data-testid="breach-state">
          <span className="dot" data-tone={tripwire?.breach ? 'bad' : tripwire ? 'ok' : 'idle'} />
          {tripwire ? (tripwire.breach ? 'BREACH' : 'CLEAR') : 'NO DATA'}
        </span>
        <span className="num" data-testid="breach-count">
          {tripwire?.breach_count ?? 0} in zone
        </span>
      </div>
      <button
        type="button"
        className={`btn ${confirming ? 'btn--danger' : ''}`}
        disabled={!canRaise}
        onClick={raise}
        data-testid="raise-incident"
      >
        {confirming ? `CONFIRM RAISE ${result?.threat_level ?? ''}` : `RAISE ${result?.threat_level ?? '--'} INCIDENT`}
      </button>
      {message && <div className={`notice notice--${message.tone}`}>{message.text}</div>}
    </div>
  )
}
