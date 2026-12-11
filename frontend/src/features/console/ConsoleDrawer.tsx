import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Notice } from '../../components/ui'
import type { CopilotResponse, PageId } from '../../types/api'
import { CitationChips, CopilotBlocks } from './CopilotBlocks'
import { QUICK_COMMANDS } from './commands'
import { useCopilotQuery } from './useCopilotQuery'
import './console.css'

interface Props {
  onNavigate: (page: PageId) => void
}

function Answer({
  response,
  onNavigate,
  onFill
}: {
  response: CopilotResponse
  onNavigate: (page: PageId) => void
  onFill: (command: string) => void
}) {
  if (!response.grounded) {
    return (
      <div className="stack" data-testid="console-ungrounded">
        <Notice tone="warn">
          <strong>Not answerable from records</strong>
          {response.summary && response.summary !== 'Not answerable from records' && <p className="dim">{response.summary}</p>}
        </Notice>
        <div className="stack">
          <span className="micro">Supported commands</span>
          <ul className="console__commands" data-testid="console-supported">
            {response.supported_commands.map((c) => (
              <li key={c}>
                <button type="button" className="btn btn--sm mono" onClick={() => onFill(c)}>
                  {c}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </div>
    )
  }
  return (
    <div className="stack" data-testid="console-grounded">
      <p>{response.summary}</p>
      <CopilotBlocks blocks={response.blocks} />
      <CitationChips citations={response.citations} onCite={(page) => onNavigate(page)} />
    </div>
  )
}

/** Read-only, deterministic Operator Console body: slash commands in, grounded blocks and citations out. */
export default function ConsoleDrawer({ onNavigate }: Props) {
  const { state, run } = useCopilotQuery()
  const [input, setInput] = useState('')
  const field = useRef<HTMLInputElement>(null)
  const loading = state.status === 'loading'

  useEffect(() => {
    field.current?.focus()
  }, [])

  // The guided tour asks the console to run a command.
  useEffect(() => {
    const onRun = (e: Event) => {
      const command = (e as CustomEvent<string>).detail
      if (typeof command !== 'string') return
      setInput(command)
      void run(command)
    }
    window.addEventListener('vigilance:console-run', onRun)
    return () => window.removeEventListener('vigilance:console-run', onRun)
  }, [run])

  const fill = (command: string) => {
    setInput(command)
    field.current?.focus()
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(input)
  }

  return (
    <div className="console" data-testid="console-body">
      <div className="row" role="group" aria-label="Quick commands" data-testid="console-quick">
        {QUICK_COMMANDS.map((c) => (
          <button
            key={c}
            type="button"
            className="btn btn--sm mono"
            disabled={loading}
            onClick={() => {
              setInput(c)
              void run(c)
            }}
          >
            {c}
          </button>
        ))}
      </div>
      <form className="console__form" onSubmit={submit} aria-label="Console query">
        <input
          ref={field}
          className="input mono"
          aria-label="Console query"
          placeholder="/why INC-... or ask about incidents, audit, model"
          value={input}
          spellCheck={false}
          autoComplete="off"
          onChange={(e) => setInput(e.target.value)}
        />
        <button type="submit" className="btn btn--primary" disabled={!input.trim() || loading}>
          Submit
        </button>
      </form>
      <div className="console__out" aria-live="polite" data-testid="console-result">
        {state.status === 'idle' && (
          <p className="dim">
            Read-only. Every answer is built from stored incidents, the audit chain and the model manifest, with
            citations. Nothing is generated.
          </p>
        )}
        {state.status === 'loading' && <p className="dim">Running {state.query}</p>}
        {state.status === 'error' && (
          <Notice tone="bad" testId="console-error">
            {state.message}
          </Notice>
        )}
        {state.status === 'done' && (
          <>
            <div className="row">
              <code>{state.query}</code>
              <span className="badge">{state.response.mode}</span>
            </div>
            <Answer response={state.response} onNavigate={onNavigate} onFill={fill} />
          </>
        )}
      </div>
    </div>
  )
}
