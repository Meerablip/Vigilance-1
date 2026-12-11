import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, api, errorMessage } from '../api/client'
import { Empty, LevelBadge, Notice, Panel, ViewHeader } from '../components/ui'
import { goTo } from '../config/navigation'
import { useAsyncData } from '../hooks/useAsyncData'
import { isTypingTarget } from '../hooks/useGlobalShortcuts'
import { useOfficerSession } from '../hooks/useOfficerSession'
import { fmtTs } from '../lib/format'
import type { AuthDecision } from '../types/api'

interface Feedback {
  tone: 'ok' | 'bad'
  text: string
  needsSignIn?: boolean
}

/** Live countdown to the decision deadline computed by the server (created_at + 25/12/5 min by level). */
function Countdown({ at, fallbackMin }: { at?: string; fallbackMin: number | null }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  if (!at) return <>{fallbackMin ?? '-'}</>
  const left = Math.round((new Date(at).getTime() - now) / 1000)
  const abs = Math.abs(left)
  const text = `${left < 0 ? '-' : ''}${Math.floor(abs / 60)}:${String(abs % 60).padStart(2, '0')}`
  return <span data-testid="countdown" style={{ color: left < 0 ? 'var(--l5)' : left < 120 ? 'var(--l3)' : undefined }}>{left < 0 ? `OVERDUE ${text}` : text}</span>
}

export default function AuthorizationView() {
  const queue = useAsyncData((s) => api.authorizationQueue(s), 'auth-queue', { intervalMs: 15000 })
  const session = useOfficerSession()
  const rows = queue.data ?? []
  const [index, setIndex] = useState(0)
  const [pending, setPending] = useState<AuthDecision | null>(null)
  const [reason, setReason] = useState('')
  const [reviewer, setReviewer] = useState('')
  const [second, setSecond] = useState({ identity: '', role: '' })
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const reasonInput = useRef<HTMLInputElement>(null)

  const selected = rows[Math.min(index, Math.max(rows.length - 1, 0))]
  const dual = selected?.threat_level === 'L5'
  const reviewerIdentity = reviewer || session?.email || ''

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'Escape' && pending) {
        setPending(null)
        return
      }
      if (isTypingTarget(e.target)) return
      const k = e.key.toLowerCase()
      if (k === 'j') setIndex((i) => Math.min(i + 1, Math.max(rows.length - 1, 0)))
      else if (k === 'k') setIndex((i) => Math.max(i - 1, 0))
      else if ((k === 'a' || k === 'r') && selected && !busy) {
        setPending(k === 'a' ? 'approved' : 'dismissed')
        setFeedback(null)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [rows.length, selected, pending, busy])

  useEffect(() => {
    if (pending) reasonInput.current?.focus()
  }, [pending])

  const valid =
    reason.trim().length >= 3 &&
    !!session &&
    (!dual || (second.identity.trim() && second.identity.trim() !== reviewerIdentity.trim()))

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!selected || !pending || !valid) return
    setBusy(true)
    try {
      await api.decide(selected.auth_id, {
        decision: pending,
        reason: reason.trim(),
        second_reviewer_identity: dual ? second.identity.trim() : null,
        second_reviewer_totp: dual && second.role.trim() ? second.role.trim() : null
      })
      setFeedback({ tone: 'ok', text: `${selected.auth_id} ${pending}` })
      setPending(null)
      setReason('')
      setSecond({ identity: '', role: '' })
      queue.reload()
    } catch (error) {
      const authFailure = error instanceof ApiError && (error.status === 401 || error.status === 403)
      setFeedback({ tone: 'bad', text: errorMessage(error), needsSignIn: authFailure })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="view" data-testid="authorization-view">
      <ViewHeader
        page="authorization"
        actions={
          <>
            <span className="micro">{session ? `Officer ${session.email ?? 'signed in'}` : 'No officer session'}</span>
            <kbd>j</kbd>
            <kbd>k</kbd>
            <kbd>A</kbd>
            <kbd>R</kbd>
          </>
        }
      />
      {!session && (
        <Notice tone="warn" testId="signin-required">
          Decisions are enforced server-side: sign in as an officer (Settings). Supervisor decides L3/L4 and every fallback, administrator
          decides L5 with a second commander or administrator.
        </Notice>
      )}
      {feedback && (
        <Notice tone={feedback.tone} testId="auth-feedback">
          {feedback.text}
          {feedback.needsSignIn && (
            <>
              {' '}
              <button type="button" className="btn btn--sm" onClick={() => goTo('settings')}>
                Sign in under Settings
              </button>
            </>
          )}
        </Notice>
      )}
      {queue.error && <Notice tone="bad">{queue.error}</Notice>}
      <Panel title={`Pending queue (${rows.length})`} flush testId="auth-queue">
        {rows.length === 0 ? (
          <Empty>{queue.loading ? 'Loading queue' : 'No pending authorizations'}</Empty>
        ) : (
          <div className="scroll-y">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Auth</th>
                  <th>Incident</th>
                  <th>Level</th>
                  <th className="r">Conf %</th>
                  <th>Required role</th>
                  <th className="r">Deadline (min)</th>
                  <th>Created</th>
                  <th>Summary</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.auth_id} aria-selected={r.auth_id === selected?.auth_id} onClick={() => setIndex(i)} data-testid="auth-row">
                    <td className="mono">{r.auth_id}</td>
                    <td className="mono">{r.incident_id}</td>
                    <td>
                      <LevelBadge level={r.threat_level} />
                    </td>
                    <td className="r num">{r.confidence.toFixed(1)}</td>
                    <td>{r.required_role}</td>
                    <td className="r num"><Countdown at={r.deadline_at} fallbackMin={r.deadline_minutes_remaining} /></td>
                    <td className="mono">{fmtTs(r.created_at)}</td>
                    <td className="clip">{r.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {selected && (
        <Panel title={`Selected ${selected.auth_id}`} testId="auth-selected">
          <p>{selected.description}</p>
          <p className="dim">{selected.decision_reason}</p>
          {!pending && (
            <div className="row">
              <button type="button" className="btn btn--primary" onClick={() => setPending('approved')}>
                APPROVE <kbd>A</kbd>
              </button>
              <button type="button" className="btn btn--danger" onClick={() => setPending('dismissed')}>
                DISMISS <kbd>R</kbd>
              </button>
            </div>
          )}
        </Panel>
      )}
      {selected && pending && (
        <form className="confirm-bar" onSubmit={submit} data-testid="confirm-bar" aria-label="Confirm decision">
          <strong>
            {pending === 'approved' ? 'APPROVE' : 'DISMISS'} {selected.auth_id} ({selected.threat_level})
          </strong>
          <label className="field">
            <span>Reason (required)</span>
            <input ref={reasonInput} className="input" value={reason} onChange={(e) => setReason(e.target.value)} data-testid="decision-reason" />
          </label>
          <label className="field">
            <span>Reviewer identity</span>
            <input className="input" value={reviewerIdentity} onChange={(e) => setReviewer(e.target.value)} data-testid="decision-reviewer" />
          </label>
          {dual && (
            <>
              <label className="field">
                <span>Second officer email (commander or administrator)</span>
                <input className="input" value={second.identity} onChange={(e) => setSecond((s) => ({ ...s, identity: e.target.value }))} data-testid="decision-second" />
              </label>
              <label className="field">
                <span>Second officer authenticator code (if MFA is enrolled)</span>
                <input className="input" value={second.role} onChange={(e) => setSecond((s) => ({ ...s, role: e.target.value }))} />
              </label>
            </>
          )}
          <button type="submit" className={`btn ${pending === 'approved' ? 'btn--primary' : 'btn--danger'}`} disabled={!valid || busy} data-testid="decision-confirm">
            {busy ? 'SUBMITTING' : `CONFIRM ${pending === 'approved' ? 'APPROVE' : 'DISMISS'}`}
          </button>
          <button type="button" className="btn" onClick={() => setPending(null)}>
            Cancel <kbd>Esc</kbd>
          </button>
        </form>
      )}
    </div>
  )
}
