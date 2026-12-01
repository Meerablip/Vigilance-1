import { Fragment } from 'react'
import { formatCell, parseBlocks } from '../../lib/copilotBlocks'
import type { CopilotBlock } from '../../lib/copilotBlocks'
import type { Citation, PageId } from '../../types/api'
import { citationChipLabel, citationTarget } from './citations'
import './console.css'

const MONO_COLUMN = /(^id$|_id$|timestamp|_at$|hash|^action$)/

function Block({ block }: { block: CopilotBlock }) {
  switch (block.type) {
    case 'kv':
      return (
        <section className="cblock" data-block="kv" aria-label={block.title || 'Key values'}>
          {block.title && <h3 className="cblock__title">{block.title}</h3>}
          <dl className="kv">
            {block.rows.map((row, i) => (
              <Fragment key={`${row.key}-${i}`}>
                <dt className="mono">{row.key}</dt>
                <dd className="num">{formatCell(row.value)}</dd>
              </Fragment>
            ))}
          </dl>
        </section>
      )
    case 'table':
      return (
        <section className="cblock" data-block="table" aria-label={block.title || 'Table'}>
          {block.title && <h3 className="cblock__title">{block.title}</h3>}
          {block.rows.length === 0 ? (
            <p className="dim">No rows</p>
          ) : (
            <div className="cblock__scroll" tabIndex={0}>
              <table className="tbl">
                <thead>
                  <tr>
                    {block.columns.map((c) => (
                      <th key={c}>{c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.rows.map((row, r) => (
                    <tr key={r}>
                      {row.map((cell, c) => (
                        <td
                          key={c}
                          className={`num${typeof cell === 'number' ? ' r' : ''}${MONO_COLUMN.test(block.columns[c] ?? '') ? ' mono' : ''}`}
                        >
                          {formatCell(cell)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )
    case 'text':
      return (
        <section className="cblock" data-block="text" aria-label={block.title || 'Text'}>
          {block.title && <h3 className="cblock__title">{block.title}</h3>}
          <p>{block.text}</p>
        </section>
      )
    case 'error':
      return (
        <section className="cblock notice notice--bad" data-block="error" role="alert">
          {block.title && <strong>{block.title}</strong>} {block.text}
        </section>
      )
  }
}

export function CopilotBlocks({ blocks }: { blocks: readonly unknown[] }) {
  return (
    <div className="stack" data-testid="copilot-blocks">
      {parseBlocks(blocks).map((block, i) => (
        <Block key={i} block={block} />
      ))}
    </div>
  )
}

interface ChipsProps {
  citations: readonly Citation[]
  /** Omit for recorded (read-only) content, where the cited records do not exist in the live database. */
  onCite?: (page: PageId, citation: Citation) => void
}

export function CitationChips({ citations, onCite }: ChipsProps) {
  if (citations.length === 0) return null
  return (
    <div className="row" data-testid="citations" aria-label="Citations" role="group">
      {citations.map((c, i) => {
        const page = citationTarget(c)
        const label = citationChipLabel(c)
        const title = `${c.id} - ${c.label}`
        const suffix = c.type === 'audit' ? <span className="chip__id">{c.id}</span> : null
        return page && onCite ? (
          <button
            key={`${c.type}-${c.id}-${i}`}
            type="button"
            className="chip"
            title={title}
            data-cite-type={c.type}
            data-cite-target={page}
            onClick={() => onCite(page, c)}
          >
            {label}
            {suffix}
          </button>
        ) : (
          <span key={`${c.type}-${c.id}-${i}`} className="chip chip--static" title={title} data-cite-type={c.type}>
            {label}
            {suffix}
          </span>
        )
      })}
    </div>
  )
}
