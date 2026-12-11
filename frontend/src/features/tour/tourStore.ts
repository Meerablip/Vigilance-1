import { useSyncExternalStore } from 'react'
import { SHAPE } from './script'

export interface TourState {
  active: boolean
  scene: number
  step: number
  autoplay: boolean
  blackout: boolean
}

export type TourAction =
  | { type: 'start'; scene?: number }
  | { type: 'next' }
  | { type: 'back' }
  | { type: 'jump'; scene: number }
  | { type: 'exit' }
  | { type: 'autoplay' }
  | { type: 'blackout' }

/** Step counts per scene; injected so the reducer stays pure and testable. */
export type Shape = readonly number[]

export const IDLE: TourState = { active: false, scene: 0, step: 0, autoplay: false, blackout: false }

const clampScene = (n: number, shape: Shape) => Math.max(0, Math.min(shape.length - 1, n))

export function tourReducer(state: TourState, action: TourAction, shape: Shape): TourState {
  switch (action.type) {
    case 'start':
      return { ...IDLE, active: true, scene: clampScene(action.scene ?? 0, shape) }
    case 'exit':
      return IDLE
    case 'jump':
      return { ...state, scene: clampScene(action.scene, shape), step: 0, blackout: false }
    case 'autoplay':
      return { ...state, autoplay: !state.autoplay }
    case 'blackout':
      return { ...state, blackout: !state.blackout }
    case 'next':
      if (state.step < shape[state.scene] - 1) return { ...state, step: state.step + 1 }
      if (state.scene < shape.length - 1) return { ...state, scene: state.scene + 1, step: 0 }
      return { ...state, autoplay: false }
    case 'back':
      if (state.step > 0) return { ...state, step: state.step - 1 }
      if (state.scene > 0) return { ...state, scene: state.scene - 1, step: shape[state.scene - 1] - 1 }
      return state
  }
}

let state: TourState = IDLE
const shape: Shape = SHAPE
const listeners = new Set<() => void>()

export function tourDispatch(action: TourAction): void {
  if (action.type !== 'exit' && action.type !== 'start' && !state.active) return
  state = tourReducer(state, action, shape)
  document.body.dataset.tour = state.active ? 'on' : 'off'
  listeners.forEach((l) => l())
}

export function getTour(): TourState {
  return state
}

export function startTour(scene = 0): void {
  tourDispatch({ type: 'start', scene })
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

export function useTour(): TourState {
  return useSyncExternalStore(subscribe, getTour)
}
