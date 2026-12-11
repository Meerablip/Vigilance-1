import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Map as MapGL, Marker } from 'maplibre-gl'
import { errorMessage } from '../api/client'
import { DARK_STYLE } from '../config/mapStyle'
import { SECTORS, plotIncidents } from '../config/sectors'
import type { IncidentOut, SensorOut } from '../types/api'

type MapLib = typeof import('maplibre-gl')

const LEVEL_COLOR: Record<string, string> = {
  L1: '#64748b',
  L2: '#34d399',
  L3: '#d97706',
  L4: '#ea580c',
  L5: '#dc2626'
}

interface Props {
  incidents: readonly IncidentOut[]
  sensors?: readonly SensorOut[]
  focusId: string | null
  onSelect: (id: string) => void
}

export default function TacticalMap({ incidents, sensors, focusId, onSelect }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const lib = useRef<MapLib | null>(null)
  const markers = useRef<Marker[]>([])
  const [map, setMap] = useState<MapGL | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { plotted, unplotted } = useMemo(() => {
    const pos = new Map((sensors ?? []).filter((x) => x.lat != null && x.lng != null).map((x) => [x.id, { lat: x.lat as number, lng: x.lng as number }]))
    return plotIncidents(incidents, pos)
  }, [incidents, sensors])

  useEffect(() => {
    let disposed = false
    let instance: MapGL | undefined
    import('maplibre-gl')
      .then((mod) => {
        if (disposed || !host.current) return
        lib.current = mod
        // MapLibre derives its worker path from its own module URL, which code splitting moves; pin the emitted asset.
        mod.setWorkerUrl(workerUrl)
        instance = new mod.Map({
          container: host.current,
          style: DARK_STYLE,
          center: [80, 24],
          zoom: 3.4,
          minZoom: 2,
          attributionControl: { compact: true }
        })
        setMap(instance)
      })
      .catch((e: unknown) => {
        if (!disposed) setError(errorMessage(e))
      })
    return () => {
      disposed = true
      instance?.remove()
    }
  }, [])

  useEffect(() => {
    const mod = lib.current
    if (!map || !mod) return
    markers.current.forEach((m) => m.remove())
    markers.current = []
    for (const s of SECTORS) {
      const count = plotted.filter((p) => p.incident.location_id === s.id).length
      const el = document.createElement('div')
      el.className = 'map-sector'
      el.dataset.testid = `sector-${s.id}`
      el.innerHTML = '<span class="map-sector__box"></span>'
      const label = document.createElement('span')
      label.className = 'map-sector__label'
      label.textContent = `${s.id} (${count})`
      el.appendChild(label)
      markers.current.push(new mod.Marker({ element: el }).setLngLat([s.lng, s.lat]).addTo(map))
    }
    for (const { incident, lng, lat, dx, dy } of plotted) {
      const el = document.createElement('button')
      el.type = 'button'
      el.className = 'map-inc'
      el.dataset.focused = String(incident.id === focusId)
      el.style.background = LEVEL_COLOR[incident.threat_level] ?? LEVEL_COLOR.L1
      el.title = `${incident.id} ${incident.threat_level} at ${incident.location_id}`
      el.setAttribute('aria-label', el.title)
      el.addEventListener('click', () => onSelect(incident.id))
      markers.current.push(new mod.Marker({ element: el, offset: [dx, dy] }).setLngLat([lng, lat]).addTo(map))
    }
  }, [map, plotted, focusId, onSelect])

  useEffect(() => {
    const target = plotted.find((p) => p.incident.id === focusId)
    if (map && target) map.flyTo({ center: [target.lng, target.lat], duration: 400 })
  }, [map, plotted, focusId])

  return (
    <div className="map-wrap" data-testid="tactical-map">
      <div ref={host} className="map-host" />
      {!map && !error && <div className="map-status dim">Loading map</div>}
      {error && (
        <div className="map-status" role="alert" data-testid="map-error">
          Map unavailable: {error}
        </div>
      )}
      <div className="map-note faint">
        Markers sit at the registered position of the sensor that reported the incident (sector anchor if none). That is a sensor position, not a fused target fix.
        {unplotted.length > 0 && ` ${unplotted.length} incident(s) have an unknown location.`}
      </div>
    </div>
  )
}
