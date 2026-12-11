import { describe, expect, it } from 'vitest'
import { canonicalPayload, GENESIS_HASH, verifyAuditChainBrowser } from '../features/demo/auditChain'
import {
  allAuditEntries,
  cropOf,
  frameUrlOf,
  parseRecording,
  policyOf,
  routeLabel
} from '../features/demo/replay'
import type { DemoRecording } from '../features/demo/replay'
import type { AuditEntryOut } from '../types/api'
import RUN_JSON from '../../public/demo/run.json?raw'

/** The real file shipped to the browser, byte for byte. */
const RAW: unknown = JSON.parse(RUN_JSON)
const RECORDING: DemoRecording = parseRecording(RAW)
const ENTRIES: AuditEntryOut[] = allAuditEntries(RECORDING)

const clone = (entries: readonly AuditEntryOut[]): AuditEntryOut[] => entries.map((e) => ({ ...e }))
const flip = (s: string): string => s.slice(0, -1) + (s.endsWith('0') ? '1' : '0')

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
