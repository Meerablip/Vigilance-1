import type { DetectionItem, Polygon } from '../../types/api'

export const OVERLAY_COLORS = {
  normal: '#34d399',
  breach: '#dc2626',
  zone: '#d97706',
  zoneIdle: '#64748b',
  labelBg: '#0b0c0e',
  labelText: '#d9dce2'
} as const

export interface OverlayProps {
  detections: DetectionItem[]
  zone: Polygon | null
  /** Tripwire armed: in-zone detections are highlighted as breaches. */
  armed: boolean
  breach: boolean
}

export function isBreach(det: DetectionItem, armed: boolean, zone: Polygon | null): boolean {
  return armed && zone !== null && zone.length >= 3 && det.in_zone
}

export function boxColor(det: DetectionItem, armed: boolean, zone: Polygon | null): string {
  return isBreach(det, armed, zone) ? OVERLAY_COLORS.breach : OVERLAY_COLORS.normal
}

export function labelFor(det: DetectionItem): string {
  return `${det.class_name} ${Math.round(det.confidence * 100)}%`
}

/** Draws normalized detections and the tripwire polygon at CSS-pixel size (width x height). */
export function drawOverlay(ctx: CanvasRenderingContext2D, width: number, height: number, props: OverlayProps): void {
  const { detections, zone, armed, breach } = props
  ctx.clearRect(0, 0, width, height)

  if (zone && zone.length >= 3) {
    ctx.save()
    ctx.beginPath()
    zone.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x * width, y * height) : ctx.lineTo(x * width, y * height)))
    ctx.closePath()
    const hot = armed && breach
    ctx.fillStyle = hot ? 'rgba(220, 38, 38, 0.10)' : armed ? 'rgba(217, 119, 6, 0.08)' : 'rgba(100, 116, 139, 0.06)'
    ctx.fill()
    ctx.setLineDash([6, 4])
    ctx.lineWidth = 1.5
    ctx.strokeStyle = hot ? OVERLAY_COLORS.breach : armed ? OVERLAY_COLORS.zone : OVERLAY_COLORS.zoneIdle
    ctx.stroke()
    ctx.restore()
  }

  ctx.font = '600 10px "IBM Plex Mono", monospace'
  ctx.textBaseline = 'top'
  for (const det of detections) {
    const [x1, y1, x2, y2] = det.bbox
    const rx = x1 * width
    const ry = y1 * height
    const rw = (x2 - x1) * width
    const rh = (y2 - y1) * height
    const color = boxColor(det, armed, zone)
    ctx.lineWidth = 1.5
    ctx.strokeStyle = color
    ctx.setLineDash([])
    ctx.strokeRect(rx, ry, rw, rh)
    if (rw < 24) continue
    const text = labelFor(det)
    const tw = ctx.measureText(text).width + 6
    const ly = ry >= 13 ? ry - 13 : ry
    ctx.fillStyle = OVERLAY_COLORS.labelBg
    ctx.fillRect(rx, ly, tw, 13)
    ctx.fillStyle = color
    ctx.fillText(text, rx + 3, ly + 2)
  }
}
