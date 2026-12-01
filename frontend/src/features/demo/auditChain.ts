import type { AuditEntryOut } from '../../types/api'

/** Mirrors backend/app/services/audit_chain.py: the first entry links to 64 zeros. */
export const GENESIS_HASH = '0'.repeat(64)

export interface ChainVerdict {
  valid: boolean
  count: number
  headHash: string | null
  brokenAtId: string | null
  brokenReason: string | null
}

export type HashedFields = Pick<
  AuditEntryOut,
  'id' | 'timestamp' | 'user_identity' | 'action' | 'resource_type' | 'resource_id' | 'details' | 'previous_hash'
>

/**
 * The exact JSON text the backend hashes. Keys are inserted alphabetically and JSON.stringify adds no
 * whitespace, which equals Python's json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False).
 * `timestamp` is the API string verbatim (it is already the canonical `timestamp_iso`).
 */
export function canonicalPayload(e: HashedFields): string {
  return JSON.stringify({
    action: e.action,
    details: e.details ?? null,
    id: e.id,
    previous_hash: e.previous_hash,
    resource_id: e.resource_id ?? null,
    resource_type: e.resource_type,
    timestamp_iso: e.timestamp,
    user_identity: e.user_identity
  })
}

export async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('')
}

export function computeEntryHash(e: HashedFields): Promise<string> {
  return sha256Hex(canonicalPayload(e))
}

/**
 * Re-derives every SHA-256 and previous_hash link in the given (chronological) order. Same checks and the
 * same reason strings as verify_audit_chain: a broken link is reported before a broken hash on the same row.
 */
export async function verifyAuditChainBrowser(entries: readonly AuditEntryOut[]): Promise<ChainVerdict> {
  const verdict: ChainVerdict = {
    valid: true,
    count: entries.length,
    headHash: entries.length > 0 ? entries[entries.length - 1].entry_hash : null,
    brokenAtId: null,
    brokenReason: null
  }
  let expectedPrev = GENESIS_HASH
  for (const entry of entries) {
    if (entry.previous_hash !== expectedPrev) {
      return {
        ...verdict,
        valid: false,
        brokenAtId: entry.id,
        brokenReason: `previous_hash mismatch: expected ${expectedPrev}, found ${entry.previous_hash}`
      }
    }
    const recomputed = await computeEntryHash(entry)
    if (entry.entry_hash !== recomputed) {
      return {
        ...verdict,
        valid: false,
        brokenAtId: entry.id,
        brokenReason: `entry_hash mismatch: stored ${entry.entry_hash}, recomputed ${recomputed}`
      }
    }
    expectedPrev = entry.entry_hash
  }
  return verdict
}
