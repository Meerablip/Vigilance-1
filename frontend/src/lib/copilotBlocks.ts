/** Typed view of CopilotResponse.blocks (backend/app/services/copilot_engine.py documents kv, table and text). */
export type CopilotBlock =
  | { type: 'kv'; title: string; rows: { key: string; value: unknown }[] }
  | { type: 'table'; title: string; columns: string[]; rows: unknown[][] }
  | { type: 'text'; title: string; text: string }
  | { type: 'error'; title: string; text: string }

const isRecord = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)

function asString(v: unknown, fallback = ''): string {
  return typeof v === 'string' ? v : fallback
}

/** Never invents content: a block of an unknown shape becomes a visible error block instead of being dropped. */
export function parseBlock(raw: unknown): CopilotBlock {
  if (!isRecord(raw)) return { type: 'error', title: 'Unreadable block', text: 'Block was not an object' }
  const title = asString(raw.title)
  switch (raw.type) {
    case 'kv': {
      const rows = Array.isArray(raw.rows) ? raw.rows.filter(isRecord) : []
      return { type: 'kv', title, rows: rows.map((r) => ({ key: asString(r.key), value: r.value })) }
    }
    case 'table': {
      const columns = Array.isArray(raw.columns) ? raw.columns.map((c) => String(c)) : []
      const rows = Array.isArray(raw.rows) ? raw.rows.filter(Array.isArray) : []
      return { type: 'table', title, columns, rows: rows as unknown[][] }
    }
    case 'text':
      return { type: 'text', title, text: asString(raw.text) }
    case 'error':
      return { type: 'error', title: title || 'Error', text: asString(raw.text, asString(raw.message)) }
    default:
      return { type: 'error', title: 'Unsupported block', text: `Block type ${String(raw.type)} is not rendered` }
  }
}

export function parseBlocks(raw: readonly unknown[]): CopilotBlock[] {
  return raw.map(parseBlock)
}

/** Table and key/value cells: null is a dash, objects are JSON, everything else is its plain string. */
export function formatCell(value: unknown): string {
  if (value === null || value === undefined || value === '') return '-'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export function kvLookup(blocks: readonly CopilotBlock[], titlePrefix: string): Record<string, unknown> {
  const block = blocks.find((b) => b.type === 'kv' && b.title.startsWith(titlePrefix))
  if (!block || block.type !== 'kv') return {}
  return Object.fromEntries(block.rows.map((r) => [r.key, r.value]))
}
