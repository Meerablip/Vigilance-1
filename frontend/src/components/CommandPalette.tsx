import { useEffect, useMemo, useRef, useState } from 'react'
import { NAV } from '../config/navigation'
import type { PageId } from '../types/api'

export interface PaletteAction {
  id: string
  label: string
  hint?: string
  run: () => void
}

interface Props {
  mode: 'palette' | 'help' | null
  onClose: () => void
  onNavigate: (page: PageId) => void
  actions: PaletteAction[]
}

const SHORTCUTS: ReadonlyArray<{ keys: string; what: string }> = [
  { keys: 'Ctrl+K / Cmd+K', what: 'Open command palette' },
  { keys: 'Ctrl+J / Cmd+J', what: 'Toggle Operator Console' },
  { keys: '?', what: 'Show this help' },
  ...NAV.map((n) => ({ keys: `g ${n.key}`, what: `Go to ${n.label}` })),
  { keys: 'j / k', what: 'Authorization: next / previous row' },
  { keys: 'A / R', what: 'Authorization: approve / reject selected' },
  { keys: 'Esc', what: 'Close dialog or cancel pending decision' }
]

export default function CommandPalette({ mode, onClose, onNavigate, actions }: Props) {
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(0)
  const input = useRef<HTMLInputElement>(null)

  const items = useMemo<PaletteAction[]>(() => {
    const nav = NAV.map((n) => ({
      id: `nav:${n.id}`,
      label: `Go to ${n.label}`,
      hint: `g ${n.key}`,
      run: () => onNavigate(n.id)
    }))
    const q = query.trim().toLowerCase()
    return [...nav, ...actions].filter((a) => !q || a.label.toLowerCase().includes(q))
  }, [query, actions, onNavigate])

  useEffect(() => {
    if (mode === 'palette') input.current?.focus()
  }, [mode])

  if (!mode) return null

  const run = (action: PaletteAction | undefined) => {
    if (!action) return
    onClose()
    action.run()
  }

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      setIndex((i) => Math.min(i + 1, items.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setIndex((i) => Math.max(i - 1, 0))
    } else if (e.key === 'Enter' && mode === 'palette') {
      e.preventDefault()
      run(items[index])
    }
  }

  return (
    <div className="scrim" onMouseDown={onClose} data-testid="palette-scrim">
      <div
        className="palette"
        role="dialog"
        aria-modal="true"
        aria-label={mode === 'help' ? 'Keyboard shortcuts' : 'Command palette'}
        data-testid="command-palette"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={onKeyDown}
      >
        {mode === 'palette' ? (
          <>
            <input
              ref={input}
              className="input palette__input"
              placeholder="Type a command or view name"
              aria-label="Command"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                setIndex(0)
              }}
            />
            <ul className="palette__list" role="listbox">
              {items.map((a, i) => (
                <li key={a.id} role="option" aria-selected={i === index}>
                  <button type="button" className="palette__item" data-active={i === index} onClick={() => run(a)}>
                    <span>{a.label}</span>
                    {a.hint && <kbd>{a.hint}</kbd>}
                  </button>
                </li>
              ))}
              {items.length === 0 && <li className="palette__empty dim">No matching command</li>}
            </ul>
          </>
        ) : (
          <div className="palette__help" data-testid="shortcut-help" tabIndex={-1} ref={(el) => el?.focus()}>
            <h2 className="panel__title">Keyboard shortcuts</h2>
            <table className="tbl">
              <tbody>
                {SHORTCUTS.map((s) => (
                  <tr key={s.keys}>
                    <td>
                      <kbd>{s.keys}</kbd>
                    </td>
                    <td>{s.what}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
