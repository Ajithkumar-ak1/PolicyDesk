import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { api } from '../lib/api'
import { Button, Field, Input, Logo, PasswordInput } from '../components/ui'

type Mode = 'in' | 'up' | 'request' | 'confirm'
const COPY: Record<Mode, [string, string, string]> = {
  in: ['Welcome back', 'Sign in to ask and verify.', 'Sign in'],
  up: ['Create your account', 'Join your team’s workspace.', 'Create account'],
  request: ['Reset your password', 'We’ll send a reset link to your email.', 'Send reset link'],
  confirm: ['Choose a new password', 'Use at least 8 characters.', 'Save new password'],
}

export default function LoginPage() {
  const { user, login, register } = useAuth()
  const nav = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/chat'
  const [params] = useSearchParams()
  const token = params.get('token')
  const [mode, setMode] = useState<Mode>(token ? 'confirm' : 'in')
  const [f, setF] = useState({ name: '', email: '', password: '' })
  const [err, setErr] = useState('')
  const [info, setInfo] = useState('')
  const [busy, setBusy] = useState(false)
  if (user) return <Navigate to={from} replace />

  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value })
  const go = (m: Mode) => { setMode(m); setErr(''); setInfo('') }

  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(''); setInfo(''); setBusy(true)
    try {
      if (mode === 'in') { await login(f.email, f.password); nav(from, { replace: true }) }
      else if (mode === 'up') { await register(f.email, f.password, f.name); nav(from, { replace: true }) }
      else if (mode === 'request') { await api('/auth/password-reset/request', { method: 'POST', body: { email: f.email } }); setInfo('If that email has an account, a reset request has been sent to your admin.') }
      else { await api('/auth/password-reset/confirm', { method: 'POST', body: { token, new_password: f.password } }); go('in'); setInfo('Password updated. Sign in with your new password.') }
    } catch (x) { setErr(x instanceof Error ? x.message : 'Something went wrong') } finally { setBusy(false) }
  }
  const link = 'font-semibold text-brand hover:underline'
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="flex flex-col justify-center gap-6 px-7 py-12 sm:px-16 lg:px-[clamp(40px,8vw,110px)]">
        <Logo />
        <div><h1 className="text-[40px] leading-[1.05]">{COPY[mode][0]}</h1><p className="mt-2 text-muted">{COPY[mode][1]}</p></div>
        <form onSubmit={submit} className="grid max-w-sm gap-4">
          {mode === 'up' && <Field label="Full name"><Input value={f.name} onChange={set('name')} autoComplete="name" required /></Field>}
          {mode !== 'confirm' && <Field label="Work email"><Input type="email" value={f.email} onChange={set('email')} placeholder="you@company.com" autoComplete="email" required /></Field>}
          {mode !== 'request' && <Field label={mode === 'confirm' ? 'New password' : 'Password'}><PasswordInput value={f.password} onChange={set('password')} autoComplete={mode === 'in' ? 'current-password' : 'new-password'} minLength={mode === 'in' ? undefined : 8} required /></Field>}
          {err && <p role="alert" className="rounded-xl bg-bad-bg px-3.5 py-2.5 text-sm text-bad">{err}</p>}
          {info && <p role="status" className="rounded-xl bg-ok-bg px-3.5 py-2.5 text-sm text-ok">{info}</p>}
          <Button variant="primary" className="py-3" disabled={busy}>{busy ? 'Please wait' : COPY[mode][2]}</Button>
          <p className="text-sm text-muted">
            {mode === 'in'
              ? <><button type="button" className={link} onClick={() => go('request')}>Forgot password?</button> &nbsp; New here? <button type="button" className={link} onClick={() => go('up')}>Create an account</button></>
              : <button type="button" className={link} onClick={() => go('in')}>Back to sign in</button>}
          </p>
        </form>
      </div>
      <div className="hidden flex-col justify-center gap-5 rounded-l-3xl bg-[#12195C] p-12 text-[#EEF0FF] lg:flex">
        <h2 className="max-w-[14ch] text-[34px] leading-[1.1]">Every answer, checked against the page.</h2>
        <p className="text-[#A9B0E6]">Ask a question and open the exact line in the original policy.</p>
        <div className="rounded-2xl bg-[#F6F7FC] p-5 text-[#1B2140]">
          <p className="text-sm font-semibold text-[#53607E]">Travel and Expenses, page 9</p>
          <p className="mt-2 leading-[1.7]">Meals are reimbursed when <mark className="hl">itemized receipts are submitted within 30 days</mark> of travel.</p>
        </div>
      </div>
    </div>
  )
}
