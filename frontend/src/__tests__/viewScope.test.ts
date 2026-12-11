import { render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { describe, expect, it } from 'vitest'
import ScopeBadge from '../components/ScopeBadge'
import { NAV, PAGE_IDS, pageFromPath, pathForPage } from '../config/navigation'
import { VIEW_SCOPE, scopeFor } from '../config/viewScope'

describe('view scope registry', () => {
  it('defines exactly the eleven views', () => {
    expect([...PAGE_IDS].sort()).toEqual(
      [
        'audit',
        'authorization',
        'connected_systems',
        'demo',
        'detection_lab',
        'incidents',
        'intelligence',
        'model_health',
        'operations',
        'sensors',
        'settings'
      ].sort()
    )
    expect(Object.keys(VIEW_SCOPE).sort()).toEqual([...PAGE_IDS].sort())
  })

  it('gives every view a label and detail', () => {
    for (const id of PAGE_IDS) {
      expect(scopeFor(id).label.length).toBeGreaterThan(0)
      expect(scopeFor(id).detail.length).toBeGreaterThan(0)
    }
  })

  it('marks the simulator and demo views as such, and inference views as live', () => {
    expect(scopeFor('connected_systems').scope).toBe('simulated')
    expect(scopeFor('demo').scope).toBe('demo')
    expect(scopeFor('settings').scope).toBe('local')
    for (const id of ['operations', 'incidents', 'authorization', 'audit', 'detection_lab', 'model_health'] as const) {
      expect(scopeFor(id).scope).toBe('live')
    }
  })

  it('has unique go-to keys and round-trips paths', () => {
    expect(new Set(NAV.map((n) => n.key)).size).toBe(11)
    expect(NAV.map((n) => n.key).sort().join('')).toBe('acdfilmnosu')
    for (const id of PAGE_IDS) expect(pageFromPath(pathForPage(id))).toBe(id)
    expect(pageFromPath('/')).toBe('operations')
    expect(pageFromPath('/operations/')).toBe('operations')
    expect(pageFromPath('/no-such-page')).toBe('operations')
  })

  it('renders ScopeBadge with testid and data-scope', () => {
    render(createElement(ScopeBadge, { page: 'connected_systems' }))
    const badge = screen.getByTestId('scope-badge')
    expect(badge).toHaveAttribute('data-scope', 'simulated')
    expect(badge).toHaveTextContent('LOOPBACK')
  })
})
