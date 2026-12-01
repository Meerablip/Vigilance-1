import type { IncidentOut } from '../types/api'

/** Display anchors for the defense sectors. These position markers on the map; they are not sensor fixes. */
export const SECTORS = [
  { id: 'LOC-NORTH-01', name: 'Northern Command', lng: 74.8, lat: 34.09 },
  { id: 'LOC-WEST-02', name: 'Western Command', lng: 71.0, lat: 26.9 },
  { id: 'LOC-EAST-03', name: 'Eastern Command', lng: 94.2, lat: 27.1 },
  { id: 'LOC-CENTRAL-04', name: 'Central Command', lng: 78.0, lat: 21.0 }
] as const

export interface PlottedIncident {
  incident: IncidentOut
  /** Sector anchor. */
  lng: number
  lat: number
  /** Pixel offset from the anchor so co-located incidents sit on a ring below the sector label. */
  dx: number
  dy: number
}

const RING_SLOTS = 7

/** Deterministic ring placement: same input, same position. Not a geolocated fix. */
export function plotIncidents(incidents: readonly IncidentOut[]): { plotted: PlottedIncident[]; unplotted: IncidentOut[] } {
  const counts = new Map<string, number>()
  const plotted: PlottedIncident[] = []
  const unplotted: IncidentOut[] = []
  for (const incident of incidents) {
    const sector = SECTORS.find((s) => s.id === incident.location_id)
    if (!sector) {
      unplotted.push(incident)
      continue
    }
    const n = counts.get(sector.id) ?? 0
    counts.set(sector.id, n + 1)
    const ring = Math.floor(n / RING_SLOTS)
    const slot = n % RING_SLOTS
    const angle = ((20 + slot * (140 / (RING_SLOTS - 1))) * Math.PI) / 180
    const radius = 18 + ring * 10
    plotted.push({
      incident,
      lng: sector.lng,
      lat: sector.lat,
      dx: Math.round(radius * Math.cos(angle)),
      dy: Math.round(radius * Math.sin(angle))
    })
  }
  return { plotted, unplotted }
}
