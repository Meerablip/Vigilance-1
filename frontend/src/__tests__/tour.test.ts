import { describe, expect, it } from 'vitest'
import { GAPS, gapCounts } from '../config/gaps'
import { ROLES } from '../config/roles'
import { KNOWN_TARGETS, SCENES, SHAPE } from '../features/tour/script'
import { IDLE, tourReducer } from '../features/tour/tourStore'

const shape = [2, 3, 1]

describe('tourReducer', () => {
  it('walks steps then scenes and stops at the end', () => {
    let s = tourReducer(IDLE, { type: 'start' }, shape)
    expect(s).toMatchObject({ active: true, scene: 0, step: 0 })
    s = tourReducer(s, { type: 'next' }, shape)
    s = tourReducer(s, { type: 'next' }, shape)
    expect(s).toMatchObject({ scene: 1, step: 0 })
    s = tourReducer(s, { type: 'jump', scene: 2 }, shape)
    s = tourReducer({ ...s, autoplay: true }, { type: 'next' }, shape)
    expect(s).toMatchObject({ scene: 2, step: 0, autoplay: false })
  })

  it('goes back into the previous scene at its last step and clamps jumps', () => {
    const s = tourReducer({ ...IDLE, active: true, scene: 2 }, { type: 'back' }, shape)
    expect(s).toMatchObject({ scene: 1, step: 2 })
    expect(tourReducer(s, { type: 'jump', scene: 99 }, shape).scene).toBe(2)
    expect(tourReducer(s, { type: 'exit' }, shape)).toEqual(IDLE)
  })
})

describe('tour script', () => {
  it('has 16 scenes, each with steps and a status', () => {
    expect(SCENES).toHaveLength(16)
    expect(SHAPE.every((n) => n > 0)).toBe(true)
  })

  it('only targets known test ids', () => {
    const used = SCENES.flatMap((s) =>
      s.steps.flatMap((st) => [st.target, ...(st.actions ?? []).map((a) => ('click' in a ? a.click : 'play' in a ? a.play : undefined))])
    ).filter((x): x is string => !!x)
    for (const id of used) expect(KNOWN_TARGETS).toContain(id)
  })

  it('every step is either a stage, a spotlight or a caption, never both stage and target', () => {
    for (const s of SCENES) for (const st of s.steps) expect(!!st.stage && !!st.target).toBe(false)
  })

  it('counts come from the gap registry and the role set is eight, all enforced', () => {
    const c = gapCounts()
    expect(c.capabilities).toBe(GAPS.length)
    expect(ROLES).toHaveLength(8)
    expect(ROLES.filter((r) => r.status === 'design')).toHaveLength(0)
  })
})
