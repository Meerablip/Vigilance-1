import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import { SECTORS } from '../../config/sectors'
import { useOfficerSession } from '../../hooks/useOfficerSession'
import { pick } from '../../lib/format'
import type { InviteValidationResponse } from '../../types/api'
import { Notice, Panel } from '../ui'

function CreateInvite() {
  const session = useOfficerSession()
  const [form, setForm] = useState({ role: 'operator', sector: SECTORS[0].id as string, hours: '24' })
  const [out, setOut] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    try {
      const res = await api.auth.createInvite({ role: form.role, sector: form.sector, expiry_hours: Number(form.hours) })
      const token = pick(res, 'invite_token', 'token')
      setOut({ tone: 'ok', text: token ? `Invite token: ${token}` : JSON.stringify(res) })
    } catch (err) {
      setOut({ tone: 'bad', text: errorMessage(err) })
    }
  }

  return (
    <Panel title="Invite generator" testId="invite-generator">
      <form className="stack" onSubmit={submit}>
        {!session && <p className="dim">Requires an administrator session. Sign in first.</p>}
        <div className="toolbar">
          <label className="field">
            <span>Role</span>
            <input className="input" list="invite-roles" required value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} />
            <datalist id="invite-roles">
              {['administrator', 'commander', 'supervisor', 'operator', 'analyst', 'auditor', 'field_responder', 'ml_engineer'].map((r) => (
                <option key={r} value={r} />
              ))}
            </datalist>
          </label>
          <label className="field">
            <span>Sector</span>
            <select className="select" value={form.sector} onChange={(e) => setForm({ ...form, sector: e.target.value })}>
              {SECTORS.map((s) => <option key={s.id}>{s.id}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Expires (h)</span>
            <input className="input" type="number" min={1} max={720} value={form.hours} onChange={(e) => setForm({ ...form, hours: e.target.value })} />
          </label>
          <button type="submit" className="btn btn--primary" disabled={!session}>GENERATE INVITE</button>
        </div>
        {out && <Notice tone={out.tone}><span className="mono">{out.text}</span></Notice>}
      </form>
    </Panel>
  )
}

function RedeemInvite() {
  const [token, setToken] = useState('')
  const [checked, setChecked] = useState<InviteValidationResponse | null>(null)
  const [form, setForm] = useState({ email: '', name: '', password: '', totp: '' })
  const [mfa, setMfa] = useState<{ secret: string; qr: string | null } | null>(null)
  const [out, setOut] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null)

  const run = async (fn: () => Promise<void>) => {
    try {
      await fn()
    } catch (err) {
      setOut({ tone: 'bad', text: errorMessage(err) })
    }
  }

  return (
    <Panel title="Redeem invite" testId="invite-redeem">
      <div className="stack">
        <div className="toolbar">
          <label className="field">
            <span>Invite token</span>
            <input className="input mono" value={token} onChange={(e) => setToken(e.target.value)} />
          </label>
          <button type="button" className="btn" disabled={!token} onClick={() => void run(async () => { setChecked(await api.auth.validateInvite(token)); setOut(null) })}>VALIDATE</button>
        </div>
        {checked && (
          <Notice tone={checked.valid ? 'ok' : 'bad'}>
            {checked.valid ? `Valid: ${checked.role} in ${checked.sector}` : checked.message ?? 'Invite is not valid'}
          </Notice>
        )}
        {checked?.valid && (
          <>
            <div className="toolbar">
              <label className="field">
                <span>Email</span>
                <input className="input" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
              </label>
              <label className="field">
                <span>Officer name</span>
                <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </label>
              <button
                type="button"
                className="btn"
                disabled={!form.email}
                onClick={() =>
                  void run(async () => {
                    const res = await api.auth.inviteMfaInit(form.email)
                    setMfa({ secret: pick(res, 'mfa_secret') ?? '', qr: pick(res, 'qr_code_base64') })
                  })
                }
              >
                START MFA SETUP
              </button>
            </div>
            {mfa && (
              <form
                className="stack"
                onSubmit={(e) => {
                  e.preventDefault()
                  void run(async () => {
                    await api.auth.registerInvite({ invite_token: token, email: form.email, officer_name: form.name, password: form.password, mfa_secret: mfa.secret, totp_code: form.totp })
                    setOut({ tone: 'ok', text: 'Account created. Sign in above.' })
                  })
                }}
              >
                {mfa.qr && <img className="qr" alt="Authenticator enrollment QR code" src={`data:image/png;base64,${mfa.qr}`} />}
                <p className="mono">Secret: {mfa.secret}</p>
                <div className="toolbar">
                  <label className="field">
                    <span>Password</span>
                    <input className="input" type="password" autoComplete="new-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
                  </label>
                  <label className="field">
                    <span>Authenticator code</span>
                    <input className="input mono" inputMode="numeric" required value={form.totp} onChange={(e) => setForm({ ...form, totp: e.target.value })} />
                  </label>
                  <button type="submit" className="btn btn--primary">CREATE ACCOUNT</button>
                </div>
              </form>
            )}
          </>
        )}
        {out && <Notice tone={out.tone}>{out.text}</Notice>}
      </div>
    </Panel>
  )
}

export default function InvitePanel() {
  return (
    <>
      <CreateInvite />
      <RedeemInvite />
    </>
  )
}
