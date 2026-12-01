import { useState } from 'react'
import type { Point, Polygon } from '../../types/api'

export const MIN_VERTICES = 4

export function defaultZone(): Polygon {
  return [
    [0.2, 0.2],
    [0.8, 0.2],
    [0.8, 0.8],
    [0.2, 0.8]
  ].map((p) => [...p] as Point)
}

export function useZone() {
  const [zone, setZone] = useState<Polygon | null>(defaultZone)
  const [armed, setArmed] = useState(true)
  const [editing, setEditing] = useState(false)
  return { zone, setZone, armed, setArmed, editing, setEditing }
}

export type ZoneState = ReturnType<typeof useZone>
