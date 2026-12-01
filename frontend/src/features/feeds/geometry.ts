import type { Point, Polygon } from '../../types/api'

export const clamp01 = (n: number): number => Math.min(1, Math.max(0, n))
export const round4 = (n: number): number => Math.round(n * 10000) / 10000

function distToSegment(p: Point, a: Point, b: Point): number {
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]]
  const len2 = dx * dx + dy * dy
  const t = len2 === 0 ? 0 : clamp01(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2)
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))
}

/** Index at which a new vertex should be inserted so it joins the nearest edge. */
export function insertIndex(zone: Polygon, p: Point): number {
  let best = zone.length
  let bestDist = Infinity
  zone.forEach((a, i) => {
    const d = distToSegment(p, a, zone[(i + 1) % zone.length])
    if (d < bestDist) {
      bestDist = d
      best = i + 1
    }
  })
  return best
}

export function insertVertex(zone: Polygon, p: Point): Polygon {
  const next = zone.map((v) => [...v] as Point)
  next.splice(insertIndex(zone, p), 0, p)
  return next
}
