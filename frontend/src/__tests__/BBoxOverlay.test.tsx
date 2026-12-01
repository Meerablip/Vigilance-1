import { render, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import BBoxOverlay from '../features/feeds/BBoxOverlay'
import { OVERLAY_COLORS, boxColor, drawOverlay, isBreach, labelFor } from '../features/feeds/overlayDraw'
import type { DetectionItem, Polygon } from '../types/api'

interface Call {
  fn: string
  args: unknown[]
  strokeStyle: unknown
}

function fakeContext() {
  const calls: Call[] = []
  const ctx: Record<string, unknown> = { strokeStyle: '', fillStyle: '', lineWidth: 1, font: '', textBaseline: '' }
  for (const fn of ['clearRect', 'save', 'restore', 'beginPath', 'moveTo', 'lineTo', 'closePath', 'fill', 'stroke', 'setLineDash', 'strokeRect', 'fillRect', 'fillText', 'setTransform']) {
    ctx[fn] = (...args: unknown[]) => {
      calls.push({ fn, args, strokeStyle: ctx.strokeStyle })
    }
  }
  ctx.measureText = () => ({ width: 40 })
  return { ctx: ctx as unknown as CanvasRenderingContext2D, calls, of: (fn: string) => calls.filter((c) => c.fn === fn) }
}

const car = (over: Partial<DetectionItem> = {}): DetectionItem => ({
  class_id: 3,
  class_name: 'car',
  confidence: 0.9727,
  raw_confidence: 0.88,
  bbox: [0.1, 0.2, 0.5, 0.6],
  in_zone: false,
  ...over
})

const ZONE: Polygon = [
  [0.2, 0.2],
  [0.8, 0.2],
  [0.8, 0.8],
  [0.2, 0.8]
]

describe('drawOverlay', () => {
  it('scales normalized boxes to pixels', () => {
    const f = fakeContext()
    drawOverlay(f.ctx, 1000, 500, { detections: [car()], zone: null, armed: true, breach: false })
    const [x, y, w, h] = f.of('strokeRect')[0].args as number[]
    expect(x).toBeCloseTo(100)
    expect(y).toBeCloseTo(100)
    expect(w).toBeCloseTo(400)
    expect(h).toBeCloseTo(200)
  })

  it('labels with class name and the calibrated percentage', () => {
    expect(labelFor(car())).toBe('car 97%')
    const f = fakeContext()
    drawOverlay(f.ctx, 1000, 500, { detections: [car()], zone: null, armed: true, breach: false })
    expect(f.of('fillText')[0].args[0]).toBe('car 97%')
  })

  it('draws nothing when there are no detections and no zone', () => {
    const f = fakeContext()
    drawOverlay(f.ctx, 800, 450, { detections: [], zone: null, armed: true, breach: false })
    expect(f.of('strokeRect')).toHaveLength(0)
    expect(f.of('fillText')).toHaveLength(0)
    expect(f.of('stroke')).toHaveLength(0)
  })

  it('draws the polygon tripwire as a dashed closed path', () => {
    const f = fakeContext()
    drawOverlay(f.ctx, 1000, 500, { detections: [], zone: ZONE, armed: true, breach: false })
    expect(f.of('moveTo')[0].args).toEqual([200, 100])
    expect(f.of('lineTo')).toHaveLength(3)
    expect(f.of('closePath')).toHaveLength(1)
    expect(f.of('setLineDash')[0].args[0]).toEqual([6, 4])
    expect(f.of('stroke')[0].strokeStyle).toBe(OVERLAY_COLORS.zone)
  })

  it('highlights breaching detections and the zone in crimson', () => {
    const f = fakeContext()
    drawOverlay(f.ctx, 1000, 500, {
      detections: [car({ in_zone: true }), car({ in_zone: false, bbox: [0.6, 0.6, 0.9, 0.9] })],
      zone: ZONE,
      armed: true,
      breach: true
    })
    expect(f.of('stroke')[0].strokeStyle).toBe(OVERLAY_COLORS.breach)
    const rects = f.of('strokeRect')
    expect(rects[0].strokeStyle).toBe(OVERLAY_COLORS.breach)
    expect(rects[1].strokeStyle).toBe(OVERLAY_COLORS.normal)
  })

  it('does not call a detection a breach when disarmed or when no zone exists', () => {
    expect(isBreach(car({ in_zone: true }), false, ZONE)).toBe(false)
    expect(isBreach(car({ in_zone: true }), true, null)).toBe(false)
    expect(boxColor(car({ in_zone: true }), true, ZONE)).toBe(OVERLAY_COLORS.breach)
  })
})

describe('BBoxOverlay component', () => {
  beforeEach(() => {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
      width: 800,
      height: 450,
      top: 0,
      left: 0,
      right: 800,
      bottom: 450,
      x: 0,
      y: 0,
      toJSON: () => ({})
    })
  })

  it('paints real detections onto its canvas', async () => {
    const f = fakeContext()
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => f.ctx as never)
    const { getByTestId } = render(<BBoxOverlay detections={[car()]} zone={ZONE} armed breach={false} />)
    expect(getByTestId('bbox-overlay')).toBeInTheDocument()
    await waitFor(() => expect(f.of('strokeRect')).toHaveLength(1))
    const [x, y, w, h] = f.of('strokeRect')[0].args as number[]
    expect([x, y, w, h].map(Math.round)).toEqual([80, 90, 320, 180])
  })

  it('renders an empty canvas for an empty result', async () => {
    const f = fakeContext()
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => f.ctx as never)
    render(<BBoxOverlay detections={[]} zone={null} armed breach={false} />)
    await waitFor(() => expect(f.of('clearRect').length).toBeGreaterThan(0))
    expect(f.of('strokeRect')).toHaveLength(0)
  })
})
