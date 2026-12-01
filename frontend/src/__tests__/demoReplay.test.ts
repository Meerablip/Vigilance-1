import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { canonicalPayload, GENESIS_HASH, verifyAuditChainBrowser } from '../features/demo/auditChain'
import {
  allAuditEntries,
  cropOf,
  frameUrlOf,
  INITIAL_PLAYER,
  parseRecording,
  playerReducer,
  policyOf,
  routeLabel
} from '../features/demo/replay'
import type { DemoRecording, PlayerState } from '../features/demo/replay'
import { STEP_MS, useDemoPlayer } from '../features/demo/useDemoPlayer'
import type { AuditEntryOut } from '../types/api'
import RUN_JSON from '../../public/demo/run.json?raw'

/** The real file shipped to the browser, byte for byte. */
const RAW: unknown = JSON.parse(RUN_JSON)
const RECORDING: DemoRecording = parseRecording(RAW)
const ENTRIES: AuditEntryOut[] = allAuditEntries(RECORDING)

const clone = (entries: readonly AuditEntryOut[]): AuditEntryOut[] => entries.map((e) => ({ ...e }))
const flip = (s: string): string => s.slice(0, -1) + (s.endsWith('0') ? '1' : '0')
const loaded = (total: number): PlayerState => playerReducer(INITIAL_PLAYER, { type: 'load', total })

describe('recorded run.json', () => {
  it('parses into the five recorded steps with the quadrant crops', () => {
    expect(RECORDING.runs).toHaveLength(5)
    expect(RECORDING.runs.map((r) => cropOf(r.frame.name))).toEqual([null, 'tl', 'tr', 'bl', 'br'])
    expect(frameUrlOf('visdrone_sample.crop_br.jpg')).toBe('/videos/visdrone_sample.jpg')
    expect(frameUrlOf('visdrone_sample.jpg')).toBe('/videos/visdrone_sample.jpg')
  })

  it('rejects an unusable recording instead of rendering partial data', () => {
    expect(() => parseRecording({ schema: 2, runs: [] })).toThrow(/schema/)
    expect(() => parseRecording({ schema: 1, runs: [] })).toThrow(/no runs/)
    expect(() => parseRecording({ schema: 1, runs: [{ frame: {} }] })).toThrow(/malformed/)
  })

  it('exposes the three routing outcomes exactly as recorded', () => {
    const outcomes = RECORDING.runs.map((r) => r.incident.workflow_status)
    expect(new Set(outcomes)).toEqual(new Set(['pending_authorization', 'fallback_held', 'automated_dispatched']))
    expect(routeLabel('fallback_held')).toBe('FALLBACK HELD')
    expect(routeLabel('pending_authorization')).toBe('PENDING AUTHORIZATION')
    expect(routeLabel('automated_dispatched')).toBe('AUTOMATED DISPATCHED')
    const first = policyOf(RECORDING.runs[0])
    expect(first.rule).toBe('human_review')
    expect(first.thresholdPct).toBe(75)
    expect(first.explanation).toMatch(/needs human authorization/)
  })
})

describe('player reducer', () => {
  it('steps forward, clamps at the last step, and goes back, always pausing autoplay', () => {
    let s = loaded(3)
    expect(s).toMatchObject({ stepIndex: 0, playing: false, speed: 1, total: 3 })
    s = playerReducer(s, { type: 'step' })
    s = playerReducer(s, { type: 'step' })
    s = playerReducer(s, { type: 'step' })
    expect(s.stepIndex).toBe(2)
    s = playerReducer(s, { type: 'back' })
    expect(s.stepIndex).toBe(1)
    s = playerReducer(s, { type: 'back' })
    s = playerReducer(s, { type: 'back' })
    expect(s.stepIndex).toBe(0)
    s = playerReducer({ ...s, playing: true }, { type: 'step' })
    expect(s).toMatchObject({ stepIndex: 1, playing: false })
  })

  it('autoplays tick by tick and stops by itself on the last step', () => {
    let s = playerReducer(loaded(3), { type: 'toggle' })
    expect(s.playing).toBe(true)
    s = playerReducer(s, { type: 'tick' })
    expect(s).toMatchObject({ stepIndex: 1, playing: true })
    s = playerReducer(s, { type: 'tick' })
    expect(s).toMatchObject({ stepIndex: 2, playing: false })
    expect(playerReducer(s, { type: 'tick' })).toBe(s)
  })

  it('replays from the start when autoplay is toggled on at the end, and pauses when toggled again', () => {
    let s: PlayerState = { ...loaded(3), stepIndex: 2 }
    s = playerReducer(s, { type: 'toggle' })
    expect(s).toMatchObject({ stepIndex: 0, playing: true })
    s = playerReducer(s, { type: 'toggle' })
    expect(s).toMatchObject({ stepIndex: 0, playing: false })
  })

  it('switches speed between 1x and 2x without touching position', () => {
    let s: PlayerState = { ...loaded(3), stepIndex: 1, playing: true }
    s = playerReducer(s, { type: 'speed', speed: 2 })
    expect(s).toMatchObject({ speed: 2, stepIndex: 1, playing: true })
    s = playerReducer(s, { type: 'speed', speed: 1 })
    expect(s.speed).toBe(1)
  })

  it('restarts at step 0 paused and keeps the chosen speed', () => {
    const s = playerReducer({ ...loaded(5), stepIndex: 4, playing: true, speed: 2 }, { type: 'restart' })
    expect(s).toMatchObject({ stepIndex: 0, playing: false, speed: 2, total: 5 })
  })

  it('ignores toggle and step before a recording is loaded', () => {
    expect(playerReducer(INITIAL_PLAYER, { type: 'toggle' })).toBe(INITIAL_PLAYER)
    expect(playerReducer(INITIAL_PLAYER, { type: 'step' }).stepIndex).toBe(0)
  })
})

describe('useDemoPlayer', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(new Response(JSON.stringify(RAW), { status: 200 })))
    )
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  const key = (k: string, init: KeyboardEventInit = {}) => act(() => void window.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, ...init })))

  it('loads /demo/run.json (never the API) and starts at step 1', async () => {
    const { result } = renderHook(() => useDemoPlayer(true))
    expect(result.current.recording.status).toBe('loading')
    await waitFor(() => expect(result.current.recording.status).toBe('ready'))
    expect(vi.mocked(fetch).mock.calls[0][0]).toBe('/demo/run.json')
    expect(result.current).toMatchObject({ stepIndex: 0, total: 5, playing: false, speed: 1 })
    expect(result.current.run?.frame.name).toBe('visdrone_sample.jpg')
  })

  it('reports a failed load instead of inventing a run', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response('nope', { status: 404 }))
    const { result } = renderHook(() => useDemoPlayer(true))
    await waitFor(() => expect(result.current.recording.status).toBe('error'))
    expect(result.current.run).toBeNull()
  })

  it('maps Space, arrows, 1, 2 and R to the player actions', async () => {
    const { result } = renderHook(() => useDemoPlayer(true))
    await waitFor(() => expect(result.current.total).toBe(5))

    key('ArrowRight')
    key('ArrowRight')
    expect(result.current.stepIndex).toBe(2)
    key('ArrowLeft')
    expect(result.current.stepIndex).toBe(1)
    key('2')
    expect(result.current.speed).toBe(2)
    key('1')
    expect(result.current.speed).toBe(1)
    key(' ')
    expect(result.current.playing).toBe(true)
    key(' ')
    expect(result.current.playing).toBe(false)
    key('R')
    expect(result.current).toMatchObject({ stepIndex: 0, playing: false })
    key('ArrowRight')
    key('r')
    expect(result.current.stepIndex).toBe(0)
  })

  it('advances on a timer scaled by speed and stops on the last step', async () => {
    const { result } = renderHook(() => useDemoPlayer(true))
    await waitFor(() => expect(result.current.total).toBe(5))
    vi.useFakeTimers()

    key(' ')
    expect(result.current.playing).toBe(true)
    act(() => void vi.advanceTimersByTime(STEP_MS - 1))
    expect(result.current.stepIndex).toBe(0)
    act(() => void vi.advanceTimersByTime(1))
    expect(result.current.stepIndex).toBe(1)

    key('2')
    act(() => void vi.advanceTimersByTime(STEP_MS / 2))
    expect(result.current.stepIndex).toBe(2)
    // Each tick re-renders before the next timer is scheduled, so advance one 2x interval at a time.
    act(() => void vi.advanceTimersByTime(STEP_MS / 2))
    expect(result.current).toMatchObject({ stepIndex: 3, playing: true })
    act(() => void vi.advanceTimersByTime(STEP_MS / 2))
    expect(result.current).toMatchObject({ stepIndex: 4, playing: false })
  })

  it('ignores keys typed into a field, modified keys, and everything while disabled', async () => {
    const { result, rerender } = renderHook(({ on }) => useDemoPlayer(on), { initialProps: { on: true } })
    await waitFor(() => expect(result.current.total).toBe(5))

    const input = document.createElement('input')
    document.body.appendChild(input)
    act(() => void input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    input.remove()
    key('ArrowRight', { ctrlKey: true })
    expect(result.current.stepIndex).toBe(0)

    const button = document.createElement('button')
    document.body.appendChild(button)
    act(() => void button.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true })))
    button.remove()
    expect(result.current.playing).toBe(false)

    rerender({ on: false })
    key('ArrowRight')
    expect(result.current.stepIndex).toBe(0)
  })
})

describe('verifyAuditChainBrowser', () => {
  it('re-derives every recorded SHA-256 and link, matching the backend verdict', async () => {
    expect(ENTRIES).toHaveLength(5)
    expect(ENTRIES[0].previous_hash).toBe(GENESIS_HASH)
    const verdict = await verifyAuditChainBrowser(ENTRIES)
    expect(verdict).toEqual({
      valid: true,
      count: RECORDING.audit_verify.count,
      headHash: RECORDING.audit_verify.head_hash,
      brokenAtId: null,
      brokenReason: null
    })
  })

  it('serialises exactly like json.dumps(sort_keys, compact, ensure_ascii=False), nulls and non-ASCII included', async () => {
    const entry = {
      id: 'AUD-0123456789AB',
      timestamp: '2026-12-02T10:15:30.123456',
      user_identity: 'officer é "quoted"',
      action: 'A',
      resource_type: 'Incident',
      resource_id: null,
      details: null,
      previous_hash: GENESIS_HASH
    }
    const expected =
      `{"action":"A","details":null,"id":"AUD-0123456789AB","previous_hash":"${GENESIS_HASH}",` +
      `"resource_id":null,"resource_type":"Incident","timestamp_iso":"2026-12-02T10:15:30.123456",` +
      `"user_identity":"officer é \\"quoted\\""}`
    expect(canonicalPayload(entry)).toBe(expected)
    // SHA-256 of the string above as produced by Python: hashlib.sha256(json.dumps(..., sort_keys=True,
    // separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    const entry_hash = 'f030073e8d4cfa1302b2d644dc5379bb8b12e1100eaf1ec1e023e7fdd49f7e11'
    expect(await verifyAuditChainBrowser([{ ...entry, entry_hash }])).toMatchObject({ valid: true, count: 1, headHash: entry_hash })
  })

  it('an empty log is valid with no head', async () => {
    expect(await verifyAuditChainBrowser([])).toEqual({ valid: true, count: 0, headHash: null, brokenAtId: null, brokenReason: null })
  })

  it('fails when a single character of a recorded detail is changed', async () => {
    const tampered = clone(ENTRIES)
    tampered[2].details = (tampered[2].details ?? '').replace('L1', 'L2')
    expect(tampered[2].details).not.toBe(ENTRIES[2].details)
    const verdict = await verifyAuditChainBrowser(tampered)
    expect(verdict.valid).toBe(false)
    expect(verdict.brokenAtId).toBe(ENTRIES[2].id)
    expect(verdict.brokenReason).toMatch(/^entry_hash mismatch: stored [0-9a-f]{64}, recomputed [0-9a-f]{64}$/)
  })

  it('fails when one character of a stored entry_hash, timestamp or actor changes', async () => {
    for (const field of ['entry_hash', 'timestamp', 'user_identity'] as const) {
      const tampered = clone(ENTRIES)
      tampered[1][field] = flip(tampered[1][field])
      const verdict = await verifyAuditChainBrowser(tampered)
      expect(verdict.valid, field).toBe(false)
      expect(verdict.brokenAtId, field).toBe(ENTRIES[1].id)
    }
  })

  it('reports a broken link at the next row when an entry is deleted or the order is swapped', async () => {
    const deleted = clone(ENTRIES)
    deleted.splice(1, 1)
    const afterDelete = await verifyAuditChainBrowser(deleted)
    expect(afterDelete).toMatchObject({ valid: false, brokenAtId: ENTRIES[2].id, count: 4 })
    expect(afterDelete.brokenReason).toMatch(/^previous_hash mismatch: expected [0-9a-f]{64}, found [0-9a-f]{64}$/)

    const swapped = clone(ENTRIES)
    ;[swapped[0], swapped[1]] = [swapped[1], swapped[0]]
    expect((await verifyAuditChainBrowser(swapped)).valid).toBe(false)
  })

  it('rejects a chain that does not start at the genesis hash', async () => {
    const verdict = await verifyAuditChainBrowser(ENTRIES.slice(1))
    expect(verdict).toMatchObject({ valid: false, brokenAtId: ENTRIES[1].id })
    expect(verdict.brokenReason).toContain(`expected ${GENESIS_HASH}`)
  })
})
