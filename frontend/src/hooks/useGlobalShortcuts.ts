import { useEffect, useRef } from 'react'
import { NAV } from '../config/navigation'
import type { PageId } from '../types/api'

interface Handlers {
  onNavigate: (page: PageId) => void
  onPalette: () => void
  onHelp: () => void
  /** Ctrl/Cmd+J: toggle the Operator Console. */
  onConsole?: () => void
}

export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)
}

const GO: Record<string, PageId> = Object.fromEntries(NAV.map((n) => [n.key, n.id]))

/** Ctrl/Cmd+K palette, Ctrl/Cmd+J console, `?` help, and `g <key>` go-to sequences. Runs in the capture phase so view-level keys never see consumed sequences. */
export function useGlobalShortcuts(handlers: Handlers): void {
  const ref = useRef(handlers)

  useEffect(() => {
    ref.current = handlers
  })

  useEffect(() => {
    let pendingG = false
    let timer: ReturnType<typeof setTimeout> | undefined

    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        ref.current.onPalette()
        return
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'j' && ref.current.onConsole) {
        e.preventDefault()
        ref.current.onConsole()
        return
      }
      if (e.ctrlKey || e.metaKey || e.altKey || isTypingTarget(e.target)) return
      if (pendingG) {
        pendingG = false
        clearTimeout(timer)
        const page = GO[e.key.toLowerCase()]
        if (page) {
          e.preventDefault()
          e.stopPropagation()
          ref.current.onNavigate(page)
        }
        return
      }
      if (e.key === 'g') {
        pendingG = true
        timer = setTimeout(() => {
          pendingG = false
        }, 1200)
        return
      }
      if (e.key === '?') {
        e.preventDefault()
        ref.current.onHelp()
      }
    }

    window.addEventListener('keydown', onKey, true)
    return () => {
      window.removeEventListener('keydown', onKey, true)
      clearTimeout(timer)
    }
  }, [])
}
