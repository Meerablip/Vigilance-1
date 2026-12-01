import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import { useAsyncData } from '../../hooks/useAsyncData'
import type { BootstrapInitResponse } from '../../types/api'
import { Notice, Panel } from '../ui'

/** First-run administrator setup with TOTP. Rendered only when the server reports it is uninitialized. */
export default function BootstrapPanel() {
  const status = useAsyncData((s) => api.auth.systemStatus(s), 'sys-status')
  const [init, setInit] = useState<BootstrapInitResponse | null>(null)
  const [form, setForm] = useState({ password: '', totp: '' })
  const [msg, setMsg] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  if (!status.data) {
    return status.error ? (
      <Panel title="System setup"><Notice tone="bad">{status.error}</Notice></Panel>
    ) : null
  }
  if (status.data.is_initialized) {
    return <Panel title="System setup" testId="bootstrap-panel"><p className="dim">An administrator already exists. Setup is complete.</p></Panel>
  }

  const begin = async () => {
    setBusy(true)
    try {
      setInit(await api.auth.bootstrapInit())
      setMsg(null)
    } catch (e) {
      setMsg({ tone: 'bad', text: errorMessage(e) })
    } finally {
      setBusy(false)
    }
  }

  const finish = async (e: FormEvent) => {
    e.preventDefault()
    if (!init) return
    setBusy(true)
    try {
      await api.auth.bootstrapComplete({
        email: init.email,
        officer_name: init.officer_name,
        password: form.password,
        mfa_secret: init.mfa_secret,
        totp_code: form.totp
      })
      setMsg({ tone: 'ok', text: 'Administrator created. Sign in with the account above.' })
      setInit(null)
      status.reload()
    } catch (err) {
      setMsg({ tone: 'bad', text: errorMessage(err) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title="System setup: first administrator" testId="bootstrap-panel">
      <div className="stack">
        <p className="dim">No administrator exists yet. Proposed account: {status.data.recommended_admin_name} ({status.data.recommended_admin_email}).</p>
        {!init ? (
          <button type="button" className="btn" onClick={begin} disabled={busy}>BEGIN MFA SETUP</button>
        ) : (
          <form className="stack" onSubmit={finish}>
            <img className="qr" alt="Authenticator enrollment QR code" src={`data:image/png;base64,${init.qr_code_base64}`} />
            <p className="mono">Secret: {init.mfa_secret}</p>
            <label className="field">
              <span>Password</span>
              <input className="input" type="password" autoComplete="new-password" minLength={8} required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
            </label>
            <label className="field">
              <span>Authenticator code</span>
              <input className="input mono" inputMode="numeric" maxLength={8} required value={form.totp} onChange={(e) => setForm({ ...form, totp: e.target.value })} />
            </label>
            <button type="submit" className="btn btn--primary" disabled={busy}>CREATE ADMINISTRATOR</button>
          </form>
        )}
        {msg && <Notice tone={msg.tone}>{msg.text}</Notice>}
      </div>
    </Panel>
  )
}
