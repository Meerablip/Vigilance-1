import { useEffect, useRef, useState } from 'react'
import { drawOverlay } from './overlayDraw'
import type { OverlayProps } from './overlayDraw'

export default function BBoxOverlay(props: OverlayProps) {
  const ref = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const { detections, zone, armed, breach } = props

  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const measure = () => {
      const r = canvas.getBoundingClientRect()
      setSize({ w: Math.round(r.width), h: Math.round(r.height) })
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const canvas = ref.current
    if (!canvas || size.w === 0 || size.h === 0) return
    const dpr = window.devicePixelRatio || 1
    canvas.width = size.w * dpr
    canvas.height = size.h * dpr
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    drawOverlay(ctx, size.w, size.h, { detections, zone, armed, breach })
  }, [size, detections, zone, armed, breach])

  return <canvas ref={ref} className="feed-overlay" data-testid="bbox-overlay" aria-hidden="true" />
}
