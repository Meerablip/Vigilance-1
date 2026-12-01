import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import { setSession } from '../../api/session'
import { sessionFrom } from '../../api/sessionFrom'
import { useOfficerSession } from '../../hooks/useOfficerSession'
import { pick } from '../../lib/format'
import { Notice, Panel } from '../ui'

export default function OfficerSignIn() {
  const session = useOfficerSession()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [totp, setTotp] = useState('')
  const [tempToken, setTempToken] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      if (tempToken) {
        const res = await api.auth.verifyMfa({ temp_token: tempToken, totp_code: totp })
        if (!sessionFrom(res, email)) setError('MFA accepted but the server returned no session token')
        setTempToken(null)
        setTotp('')
        setPassword('')
      } else {
        const res = await api.auth.login({ email, password })
        const temp = pick(res, 'temp_token')
        if (temp) setTempToken(temp)
        else if (sessionFrom(res, email)) setPassword('')
        else setError('Login succeeded but the server returned no session token')
      }
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  if (session) {
    return (
      <Panel title="Officer session" testId="officer-session">
        <dl className="kv">
          <dt>Officer</dt>
          <dd>{session.name ?? session.email ?? 'signed in'}</dd>
          <dt>Role</dt>
          <dd>{session.role ?? 'not reported'}</dd>
        </dl>
        <button type="button" className="btn" onClick={() => setSession(null)} data-testid="sign-out">Sign out</button>
      </Panel>
    )
  }

  return (
    <Panel title="Officer sign-in (optional)" testId="officer-signin">
      <form className="stack" onSubmit={submit}>
        <p className="dim">Viewing, detection and incident logging work without signing in. Sign in to authenticate L5 decisions and invites.</p>
        {!tempToken ? (
          <>
            <label className="field">
              <span>Email</span>
              <input className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </label>
            <label className="field">
              <span>Password</span>
              <input className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
          </>
        ) : (
          <label className="field">
            <span>Authenticator code</span>
            <input className="input mono" inputMode="numeric" autoComplete="one-time-code" maxLength={8} required value={totp} onChange={(e) => setTotp(e.target.value)} />
          </label>
        )}
        <button type="submit" className="btn btn--primary" disabled={busy}>
          {busy ? 'WORKING' : tempToken ? 'VERIFY CODE' : 'SIGN IN'}
        </button>
        {error && <Notice tone="bad">{error}</Notice>}
      </form>
    </Panel>
  )
}
