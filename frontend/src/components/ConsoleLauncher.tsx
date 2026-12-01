import { Terminal, X } from 'lucide-react'
import { Suspense, lazy, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import {
  CONSOLE_DEFAULT_WIDTH,
  CONSOLE_KEY_STEP,
  CONSOLE_MIN_WIDTH,
  clampConsoleWidth,
  maxConsoleWidth
} from '../features/console/layout'
import type { PageId } from '../types/api'

/** The drawer body (commands, blocks, citations) is its own chunk; the pill and drawer frame stay in the entry. */
const ConsoleDrawer = lazy(() => import('../features/console/ConsoleDrawer'))

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Citation chips navigate through this (incidents, audit, model_health). */
  onNavigate: (page: PageId) => void
  /** Pixels the open drawer occupies (0 when closed); the shell shrinks its main area by this much. */
  onReserve?: (px: number) => void
}

const PILL_GAP = 16

/**
 * Fixed bottom-right launcher plus a non-modal right drawer: no scrim and no focus trap, and the shell reserves
 * the drawer's width, so the map and every control in the views stay reachable. Ctrl/Cmd+J toggles it (Ctrl+K
 * stays the command palette).
 */
export default function ConsoleLauncher({ open, onOpenChange, onNavigate, onReserve }: Props) {
  const [width, setWidth] = useState(CONSOLE_DEFAULT_WIDTH)
  const dragging = useRef(false)
  const pill = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    onReserve?.(open ? width : 0)
  }, [open, width, onReserve])

  const resizeTo = (next: number) => setWidth(clampConsoleWidth(next, window.innerWidth))

  const onHandleKey = (e: ReactKeyboardEvent) => {
    if (e.key === 'ArrowLeft') resizeTo(width + CONSOLE_KEY_STEP)
    else if (e.key === 'ArrowRight') resizeTo(width - CONSOLE_KEY_STEP)
    else return
    e.preventDefault()
  }

  const onHandleDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    dragging.current = true
    e.currentTarget.setPointerCapture?.(e.pointerId)
    e.preventDefault()
  }

  const onHandleMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (dragging.current) resizeTo(window.innerWidth - e.clientX)
  }

  const close = () => {
    onOpenChange(false)
    pill.current?.focus()
  }

  return (
    <>
      <button
        ref={pill}
        type="button"
        className={`console-launcher${open ? ' console-launcher--open' : ''}`}
        style={open ? { right: width + PILL_GAP } : undefined}
        aria-expanded={open}
        aria-controls="console-drawer"
        aria-keyshortcuts="Control+J Meta+J"
        data-testid="console-launcher"
        onClick={() => onOpenChange(!open)}
      >
        <Terminal size={14} aria-hidden="true" />
        CONSOLE
        <kbd>Ctrl+J</kbd>
      </button>
      {open && (
        <aside
          id="console-drawer"
          className="console-drawer"
          style={{ width }}
          data-testid="console-drawer"
          aria-label="Operator Console"
          onKeyDown={(e) => {
            if (e.key === 'Escape') close()
          }}
        >
          <div
            className="console-drawer__handle"
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize console"
            aria-valuemin={CONSOLE_MIN_WIDTH}
            aria-valuemax={maxConsoleWidth(window.innerWidth)}
            aria-valuenow={width}
            tabIndex={0}
            data-testid="console-resize"
            onPointerDown={onHandleDown}
            onPointerMove={onHandleMove}
            onPointerUp={() => {
              dragging.current = false
            }}
            onPointerCancel={() => {
              dragging.current = false
            }}
            onKeyDown={onHandleKey}
          />
          <header className="panel__head">
            <h2 className="panel__title">Operator Console</h2>
            <button type="button" className="btn btn--sm" aria-label="Close console" onClick={close}>
              <X size={15} aria-hidden="true" />
            </button>
          </header>
          <div className="panel__body console-drawer__body" data-testid="console-drawer-body">
            <Suspense fallback={<p className="dim">Loading console</p>}>
              <ConsoleDrawer onNavigate={onNavigate} />
            </Suspense>
          </div>
        </aside>
      )}
    </>
  )
}
