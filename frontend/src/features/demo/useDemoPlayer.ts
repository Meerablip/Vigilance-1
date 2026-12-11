import { useCallback, useEffect, useReducer, useState } from 'react'
import { isTypingTarget } from '../../hooks/useGlobalShortcuts'
import { INITIAL_PLAYER, loadRecording, playerReducer } from './replay'
import type { DemoRecording, RecordedRun, Speed } from './replay'

export const STEP_MS = 4000

export type RecordingState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; recording: DemoRecording }

export interface DemoPlayer {
  recording: RecordingState
  run: RecordedRun | null
  stepIndex: number
  total: number
  playing: boolean
  speed: Speed
  step: () => void
  back: () => void
  toggleAutoplay: () => void
  setSpeed: (speed: Speed) => void
  restart: () => void
}

/** Controls that own Space or the arrow keys themselves must not also drive the walkthrough. */
function ownsKey(target: EventTarget | null, key: string): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (key === ' ') return target.closest('button, a, summary, [role="button"]') !== null
  return target.closest('[role="separator"], [role="slider"]') !== null
}

/**
 * Replays the recorded run saved in /demo/run.json. It never calls the API, so it works offline and
 * while the Space is still waking. Keys (while `enabled`): Space autoplay, Left/Right back/step, 1/2 speed, R restart.
 */
export function useDemoPlayer(enabled = true, stepMs = STEP_MS): DemoPlayer {
  const [recording, setRecording] = useState<RecordingState>({ status: 'loading' })
  const [state, dispatch] = useReducer(playerReducer, INITIAL_PLAYER)

  useEffect(() => {
    const ac = new AbortController()
    loadRecording(ac.signal)
      .then((rec) => {
        setRecording({ status: 'ready', recording: rec })
        dispatch({ type: 'load', total: rec.runs.length })
      })
      .catch((error: unknown) => {
        if (ac.signal.aborted) return
        setRecording({ status: 'error', message: error instanceof Error ? error.message : String(error) })
      })
    return () => ac.abort()
  }, [])

  useEffect(() => {
    if (!state.playing) return
    const timer = setTimeout(() => dispatch({ type: 'tick' }), stepMs / state.speed)
    return () => clearTimeout(timer)
  }, [state.playing, state.stepIndex, state.speed, stepMs])

  const step = useCallback(() => dispatch({ type: 'step' }), [])
  const back = useCallback(() => dispatch({ type: 'back' }), [])
  const toggleAutoplay = useCallback(() => dispatch({ type: 'toggle' }), [])
  const setSpeed = useCallback((speed: Speed) => dispatch({ type: 'speed', speed }), [])
  const restart = useCallback(() => dispatch({ type: 'restart' }), [])

  useEffect(() => {
    if (!enabled) return
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || isTypingTarget(e.target)) return
      // The guided tour owns the arrow and Space keys while it runs.
      if (document.body.dataset.tour === 'on') return
      const key = e.code === 'Space' ? ' ' : e.key
      if (ownsKey(e.target, key)) return
      switch (key) {
        case ' ':
          e.preventDefault()
          toggleAutoplay()
          break
        case 'ArrowRight':
          e.preventDefault()
          step()
          break
        case 'ArrowLeft':
          e.preventDefault()
          back()
          break
        case '1':
          setSpeed(1)
          break
        case '2':
          setSpeed(2)
          break
        case 'r':
        case 'R':
          restart()
          break
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [enabled, step, back, toggleAutoplay, setSpeed, restart])

  const run = recording.status === 'ready' ? (recording.recording.runs[state.stepIndex] ?? null) : null

  return {
    recording,
    run,
    stepIndex: state.stepIndex,
    total: state.total,
    playing: state.playing,
    speed: state.speed,
    step,
    back,
    toggleAutoplay,
    setSpeed,
    restart
  }
}
