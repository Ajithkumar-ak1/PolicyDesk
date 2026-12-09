import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useChangePassword, useRevokeSession, useSessions } from '../api/hooks'
import { useAuth } from '../lib/auth'
import { Async, Badge, Button, Card, Field, PageHeader, PasswordInput, Td } from '../components/ui'

export default function AccountPage() {
  const { user, logout } = useAuth()
  const nav = useNavigate()
  const sessions = useSessions(), revoke = useRevokeSession(), change = useChangePassword()
  const [pw, setPw] = useState({ current_password: '', new_password: '' })
  const [msg, setMsg] = useState<{ ok: boolean; t: string } | null>(null)

  async function submit(e: FormEvent) {
    e.preventDefault(); setMsg(null)
    try { await change.mutateAsync(pw); setPw({ current_password: '', new_password: '' }); setMsg({ ok: true, t: 'Password updated.' }) }
    catch (x) { setMsg({ ok: false, t: x instanceof Error ? x.message : 'Could not update password.' }) }
  }
  const initials = (user?.name ?? user?.email ?? '?').split(/[ @]/).map((s) => s[0]).slice(0, 2).join('').toUpperCase()
  return (
    <>
      <PageHeader title="Account and security" sub="Your profile, password, and signed-in devices."
        actions={<Button variant="danger" onClick={async () => { await logout(true); nav('/login') }}>Sign out everywhere</Button>} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-[21px]">Profile</h2>
          <div className="my-5 flex items-center gap-3.5">
            <div className="grid h-14 w-14 place-items-center rounded-full bg-hl text-xl font-semibold text-hl-ink">{initials}</div>
            <div><b>{user?.name ?? 'Your account'}</b><p className="text-sm text-muted">{user?.email}</p></div>
          </div>
          {user?.role && <Badge>{user.role}</Badge>}
          <p className="mt-3.5 text-sm text-muted">Permissions: {user?.permissions.join(', ')}</p>
        </Card>
        <Card>
          <h2 className="text-[21px]">Change password</h2>
          <form onSubmit={submit} className="mt-4 grid gap-4">
            <Field label="Current password"><PasswordInput autoComplete="current-password" required value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
            <Field label="New password"><PasswordInput autoComplete="new-password" minLength={8} required value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
            {msg && <p role="status" className={`rounded-xl px-3.5 py-2.5 text-sm ${msg.ok ? 'bg-ok-bg text-ok' : 'bg-bad-bg text-bad'}`}>{msg.t}</p>}
            <div><Button variant="primary" disabled={change.isPending}>Update password</Button></div>
          </form>
        </Card>
      </div>
      <Card className="mt-4">
        <h2 className="mb-2 text-[21px]">Active sessions</h2>
        <Async q={sessions}>
          <div className="overflow-x-auto"><table className="w-full"><tbody>
            {sessions.data?.map((s) => (
              <tr key={s.id}>
                <Td><b className="break-all">{s.user_agent || 'Unknown device'}</b><p className="text-sm text-muted">{s.ip_address}</p></Td>
                <Td className="text-muted">{s.is_current ? 'Now' : new Date(s.last_used_at).toLocaleString()}</Td>
                <Td className="text-right">{s.is_current ? <Badge tone="ok">This device</Badge> : <Button small variant="danger" disabled={revoke.isPending} onClick={() => revoke.mutate(s.id)}>Revoke</Button>}</Td>
              </tr>))}
          </tbody></table></div>
        </Async>
      </Card>
    </>
  )
}
