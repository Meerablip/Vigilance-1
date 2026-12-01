import type { ReactNode } from 'react'
import { NAV } from '../config/navigation'
import { scopeFor } from '../config/viewScope'
import type { PageId } from '../types/api'

export function ViewHeader({ page, actions }: { page: PageId; actions?: ReactNode }) {
  const title = NAV.find((n) => n.id === page)?.label ?? page
  return (
    <header className="view__head">
      <div>
        <h1>{title}</h1>
        <p className="dim">{scopeFor(page).detail}</p>
      </div>
      {actions && <div className="row">{actions}</div>}
    </header>
  )
}

interface PanelProps {
  title: string
  actions?: ReactNode
  flush?: boolean
  testId?: string
  className?: string
  children: ReactNode
}

export function Panel({ title, actions, flush, testId, className = '', children }: PanelProps) {
  return (
    <section className={`panel ${className}`.trim()} data-testid={testId} aria-label={title}>
      <header className="panel__head">
        <h2 className="panel__title">{title}</h2>
        {actions && <div className="row">{actions}</div>}
      </header>
      <div className={`panel__body${flush ? ' panel__body--flush' : ''}`}>{children}</div>
    </section>
  )
}

export function LevelBadge({ level }: { level: string }) {
  return (
    <span className="lvl" data-level={level}>
      {level}
    </span>
  )
}

export function Notice({ tone = 'info', children, testId }: { tone?: 'info' | 'ok' | 'warn' | 'bad'; children: ReactNode; testId?: string }) {
  return (
    <div className={`notice${tone === 'info' ? '' : ` notice--${tone}`}`} data-testid={testId} role={tone === 'bad' ? 'alert' : undefined}>
      {children}
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty dim">{children}</p>
}
