import { ChevronLeft, ChevronRight, Pause, Play, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { ROLES } from '../../config/roles'
import { NAV } from '../../config/navigation'
import { STATUS_LABEL } from '../../config/status'
import type { BuildStatus } from '../../config/status'
import { isTypingTarget } from '../../hooks/useGlobalShortcuts'
import type { PageId } from '../../types/api'
import { SCENES } from './script'
import type { Step } from './script'
import { Stage } from './stages'
import { tourDispatch, useTour } from './tourStore'
import { waitForTarget } from './waitForTarget'
import './tour.css'

interface Props {
  onNavigate: (page: PageId) => void
  onConsole: (open: boolean) => void
}

interface Rect {
  x: number
  y: number
  w: number
  h: number
}

const PAD = 8
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export function StatusChip({ status }: { status: BuildStatus }) {
  if (status === 'built') return null
  return (
    <span className="tour-chip" data-status={status}>
      {STATUS_LABEL[status]}
    </span>
  )
}

/** Follows the element every frame so the cutout stays aligned through scrolls, drawer resizes and tab switches. */
function useTrackedRect(el: HTMLElement | null): Rect | null {
  const [rect, setRect] = useState<Rect | null>(null)
  useEffect(() => {
    if (!el) {
      setRect(null)
      return
    }
    let raf = 0
    let last = ''
    const tick = () => {
      if (el.isConnected) {
        const r = el.getBoundingClientRect()
        const key = `${r.x}|${r.y}|${r.width}|${r.height}`
        if (key !== last) {
          last = key
          setRect({ x: r.x - PAD, y: r.y - PAD, w: r.width + PAD * 2, h: r.height + PAD * 2 })
        }
      }
      raf = requestAnimationFrame(tick)
    }
    tick()
    return () => cancelAnimationFrame(raf)
  }, [el])
  return rect
}

function Spotlight({ rect, ghost }: { rect: Rect; ghost?: boolean }) {
  const vw = window.innerWidth
  const vh = window.innerHeight
  const right = rect.x + rect.w
  const bottom = rect.y + rect.h
  return (
    <>
      <div className="tour-dim" style={{ left: 0, top: 0, width: vw, height: Math.max(0, rect.y) }} />
      <div className="tour-dim" style={{ left: 0, top: bottom, width: vw, height: Math.max(0, vh - bottom) }} />
      <div className="tour-dim" style={{ left: 0, top: rect.y, width: Math.max(0, rect.x), height: rect.h }} />
      <div className="tour-dim" style={{ left: right, top: rect.y, width: Math.max(0, vw - right), height: rect.h }} />
      <div className="tour-ring" style={{ left: rect.x, top: rect.y, width: rect.w, height: rect.h }} />
      {ghost && (
        <div className="tour-ghost" style={{ left: rect.x + rect.w * 0.45, top: rect.y + rect.h * 0.4 }}>
          <span className="tour-ghost__anchor">sector anchor</span>
          <span className="tour-ghost__dot" />
          <span className="tour-ghost__label">fused position · DESIGN</span>
        </div>
      )}
    </>
  )
}

/** Dims the nav entries a role would not see. Preview only: nothing is enforced. */
function RoleLens({ roles }: { roles: NonNullable<Step['lens']> }) {
  const [i, setI] = useState(0)
  useEffect(() => {
    const t = setInterval(() => setI((n) => (n + 1) % roles.length), 2500)
    return () => clearInterval(t)
  }, [roles])
  const role = ROLES.find((r) => r.id === roles[i])
  if (!role) return null
  const hidden = NAV.filter((n) => !role.views.includes(n.id))
  const css = hidden.map((n) => `[data-testid="nav-${n.id}"]`).join(',')
  return (
    <>
      {css && <style>{`${css}{opacity:.12;filter:grayscale(1);text-decoration:line-through}`}</style>}
      <div className="tour-lens" key={role.id}>
        <span className="micro dim">VIEWING AS</span>
        <strong>{role.title}</strong>
        <StatusChip status={role.status === 'built' ? 'partial' : 'design'} />
        <span className="micro dim">{role.views.length} of {NAV.length} views</span>
      </div>
    </>
  )
}

const RAIL_H = 56

/**
 * Places the caption card where it never covers the highlighted element, and keeps the highlight inside the
 * visible area (above the scene bar). When the target fills the screen, the highlight is shortened so the card
 * sits in the dimmed area below it.
 */
function placeCaption(rect: Rect | null, stage: boolean, card: { w: number; h: number }): { style: CSSProperties; rect: Rect | null } {
  const vw = window.innerWidth
  const vh = window.innerHeight
  const limit = vh - RAIL_H - 12
  if (stage) return { style: { left: (vw - card.w) / 2, bottom: RAIL_H + 12 }, rect: null }
  if (!rect) return { style: { left: (vw - card.w) / 2, top: (vh - card.h) / 2 }, rect: null }

  const x = Math.max(rect.x, 4)
  const top = Math.max(rect.y, 8)
  const bottom = Math.min(rect.y + rect.h, limit)
  let r: Rect = { x, y: top, w: Math.min(rect.w, vw - 4 - x), h: Math.max(60, bottom - top) }
  const gap = 16
  const clampTop = (t: number) => Math.max(12, Math.min(t, limit - card.h))
  const fits = (l: number, t: number) => l >= 12 && t >= 12 && l + card.w <= vw - 12 && t + card.h <= limit
  const options: [number, number][] = [
    [r.x + r.w + gap, clampTop(r.y)],
    [r.x - gap - card.w, clampTop(r.y)],
    [r.x, r.y + r.h + gap],
    [r.x, r.y - gap - card.h]
  ]
  for (const [l, t] of options) if (fits(l, t)) return { style: { left: l, top: t }, rect: r }

  const room = limit - card.h - gap
  r = { ...r, h: Math.max(120, Math.min(r.h, room - r.y)) }
  return {
    style: { left: Math.max(12, Math.min(vw - card.w - 12, r.x)), top: Math.min(r.y + r.h + gap, limit - card.h) },
    rect: r
  }
}

export default function TourOverlay({ onNavigate, onConsole }: Props) {
  const tour = useTour()
  const scene = SCENES[tour.scene]
  const step = scene.steps[tour.step]
  const [target, setTarget] = useState<HTMLElement | null>(null)
  const [missing, setMissing] = useState(false)
  const rect = useTrackedRect(target)
  const card = useRef<HTMLDivElement>(null)
  const [cardSize, setCardSize] = useState({ w: 380, h: 180 })
  const navRef = useRef(onNavigate)
  const consoleRef = useRef(onConsole)
  useEffect(() => {
    navRef.current = onNavigate
    consoleRef.current = onConsole
  })

  // Run the step: switch tab, perform its actions, then find the element to spotlight.
  useEffect(() => {
    let cancelled = false
    setTarget(null)
    setMissing(false)
    void (async () => {
      if (step.page) navRef.current(step.page)
      for (const a of step.actions ?? []) {
        if (cancelled) return
        if ('click' in a) {
          const el = await waitForTarget(a.click)
          if (cancelled) return
          el?.click()
          await sleep(200)
        } else if ('play' in a) {
          const el = await waitForTarget(a.play)
          if (cancelled) return
          if (el instanceof HTMLVideoElement) await el.play().catch(() => undefined)
        } else if ('console' in a) {
          consoleRef.current(true)
          const body = await waitForTarget('console-body', 6000)
          if (cancelled) return
          if (body) window.dispatchEvent(new CustomEvent('vigilance:console-run', { detail: a.console }))
          await sleep(150)
          // The drawer focuses its input; give the keys back to the presenter.
          if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
        } else {
          consoleRef.current(false)
        }
      }
      if (!step.target || cancelled) return
      const el = await waitForTarget(step.target, step.waitMs ?? 4000)
      if (cancelled) return
      if (!el) {
        setMissing(true)
        return
      }
      // Tall panels are aligned to the top so their heading and first rows are what gets highlighted.
      const tall = el.getBoundingClientRect().height > window.innerHeight * 0.55
      el.scrollIntoView({ block: tall ? 'start' : 'center', behavior: 'smooth' })
      setTarget(el)
    })()
    return () => {
      cancelled = true
    }
  }, [step])

  useLayoutEffect(() => {
    const el = card.current
    if (!el) return
    const r = el.getBoundingClientRect()
    setCardSize((c) => (Math.abs(r.width - c.w) > 1 || Math.abs(r.height - c.h) > 1 ? { w: r.width, h: r.height } : c))
  }, [tour.scene, tour.step, missing])

  // Presenter keys. Capture phase + stopPropagation keeps the demo player and view shortcuts quiet.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (isTypingTarget(e.target) && e.key !== 'Escape') return
      let handled = true
      switch (e.key) {
        case 'ArrowRight':
        case 'PageDown':
        case ' ':
          tourDispatch({ type: 'next' })
          break
        case 'ArrowLeft':
        case 'PageUp':
          tourDispatch({ type: 'back' })
          break
        case 'Escape':
          tourDispatch({ type: 'exit' })
          break
        case 'b':
        case 'B':
        case '.':
          tourDispatch({ type: 'blackout' })
          break
        case 'p':
        case 'P':
          tourDispatch({ type: 'autoplay' })
          break
        default:
          if (/^[0-9]$/.test(e.key)) tourDispatch({ type: 'jump', scene: e.key === '0' ? 9 : Number(e.key) - 1 })
          else handled = false
      }
      if (handled) {
        e.preventDefault()
        e.stopPropagation()
      }
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [])

  useEffect(() => {
    if (!tour.autoplay) return
    const t = setTimeout(() => tourDispatch({ type: 'next' }), step.autoMs ?? 7500)
    return () => clearTimeout(t)
  }, [tour.autoplay, step])

  const status = step.status ?? (scene.status === 'intro' ? null : scene.status)
  const hasStage = !!step.stage
  const stepKey = `${tour.scene}-${tour.step}`
  const placed = placeCaption(hasStage ? null : rect, hasStage, cardSize)

  return (
    <div className="tour" data-testid="tour-overlay" data-scene={scene.id} data-step={tour.step}>
      {step.stage && (
        <div className="tour-curtain" data-testid="tour-curtain">
          <div className="tour-stage" key={stepKey}>
            <Stage id={step.stage} beat={step.beat ?? 0} />
          </div>
        </div>
      )}
      {!hasStage && placed.rect && <Spotlight rect={placed.rect} ghost={step.ghost} />}
      {!hasStage && !rect && <div className="tour-dim tour-dim--full" />}
      {step.lens && <RoleLens roles={step.lens} />}

      <div
        ref={card}
        className={`tour-caption${hasStage ? ' tour-caption--stage' : ''}`}
        style={placed.style}
        key={`cap-${stepKey}`}
        data-testid="tour-caption"
        role="dialog"
        aria-live="polite"
        aria-label={step.title}
      >
        <div className="tour-caption__meta">
          {status && <StatusChip status={status} />}
          <span className="micro dim num">
            Scene {tour.scene + 1}/{SCENES.length} · step {tour.step + 1}/{scene.steps.length}
          </span>
        </div>
        <h2 className="tour-caption__title">{step.title}</h2>
        <p className="tour-caption__body">{step.body}</p>
        {missing && <p className="micro dim">This element is not on screen right now (no data yet). The point still stands.</p>}
        <div className="tour-caption__controls">
          <button type="button" tabIndex={-1} className="btn btn--sm" onMouseDown={(e) => e.preventDefault()} onClick={() => tourDispatch({ type: 'back' })}>
            <ChevronLeft size={14} aria-hidden="true" /> Back
          </button>
          <button type="button" tabIndex={-1} className="btn btn--sm btn--primary" onMouseDown={(e) => e.preventDefault()} onClick={() => tourDispatch({ type: 'next' })} data-testid="tour-next">
            Next <ChevronRight size={14} aria-hidden="true" />
          </button>
          <button type="button" tabIndex={-1} className={`btn btn--sm${tour.autoplay ? ' btn--active' : ''}`} onMouseDown={(e) => e.preventDefault()} onClick={() => tourDispatch({ type: 'autoplay' })}>
            {tour.autoplay ? <Pause size={14} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />} <kbd>P</kbd>
          </button>
          <button type="button" tabIndex={-1} className="btn btn--sm" onMouseDown={(e) => e.preventDefault()} onClick={() => tourDispatch({ type: 'exit' })} aria-label="Exit tour" data-testid="tour-exit">
            <X size={14} aria-hidden="true" /> <kbd>Esc</kbd>
          </button>
        </div>
      </div>

      <nav className="tour-rail" aria-label="Tour scenes">
        {SCENES.map((s, i) => (
          <button
            key={s.id}
            type="button"
            tabIndex={-1}
            className="tour-rail__chip"
            data-status={s.status}
            aria-current={i === tour.scene ? 'step' : undefined}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => tourDispatch({ type: 'jump', scene: i })}
          >
            <span className="num">{i + 1}</span> {s.title}
          </button>
        ))}
        <div className="tour-rail__progress" style={{ width: `${((tour.scene + (tour.step + 1) / scene.steps.length) / SCENES.length) * 100}%` }} />
      </nav>

      {tour.blackout && <div className="tour-blackout" onClick={() => tourDispatch({ type: 'blackout' })} />}
    </div>
  )
}
