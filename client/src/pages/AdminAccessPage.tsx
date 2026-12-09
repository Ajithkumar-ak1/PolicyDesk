import { useState } from 'react'
import { useAccessMutations, useAudit, useResets, useRoles, useUsers } from '../api/hooks'
import { useAuth } from '../lib/auth'
import { PERMISSIONS, type Role } from '../lib/types'
import { Async, Badge, Button, Card, Field, Input, Modal, PageHeader, Select, Tabs, Td, Th, fmtDate, useConfirm } from '../components/ui'

type Tab = 'users' | 'roles' | 'resets' | 'audit'

export default function AdminAccessPage() {
  const { can } = useAuth()
  const all: { id: Tab; label: string; perm: string }[] = [
    { id: 'users', label: 'Users', perm: 'users:read' }, { id: 'roles', label: 'Roles', perm: 'roles:read' },
    { id: 'resets', label: 'Password resets', perm: 'users:read' }, { id: 'audit', label: 'Audit log', perm: 'audit:read' },
  ]
  const tabs = all.filter((t) => can(t.perm))
  const [tab, setTab] = useState<Tab>(tabs[0]?.id ?? 'users')
  const [editing, setEditing] = useState<Partial<Role> | null>(null)
  const del = useConfirm()
  const users = useUsers(tab === 'users' || (tab === 'audit' && can('users:read'))), roles = useRoles(tab === 'roles' || tab === 'users'), resets = useResets(tab === 'resets'), audit = useAudit(tab === 'audit')
  const m = useAccessMutations()

  return (
    <>
      <PageHeader title="Access and audit" sub="Who can do what, and a record of every change."
        actions={tab === 'roles' && can('roles:read') ? <Button variant="primary" onClick={() => setEditing({ name: '', permissions: [] })}>New role</Button> : null} />
      <Tabs value={tab} onChange={setTab} tabs={tabs} />
      <Card className="overflow-x-auto !px-4 !py-2.5">
        {tab === 'users' && <Async q={users}><table className="w-full min-w-[560px]"><thead><tr><Th>User</Th><Th>Role</Th><Th>Status</Th><Th /></tr></thead><tbody>
          {users.data?.map((u) => <tr key={u.id}>
            <Td><b>{u.name ?? u.email}</b><p className="text-sm text-muted">{u.email}</p></Td>
            <Td><Select value={u.role_id} onChange={(e) => m.patchUser.mutate({ id: u.id, role_id: e.target.value })}>{roles.data?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>) ?? <option>{u.role_name}</option>}</Select></Td>
            <Td><Badge tone={u.is_active ? 'ok' : 'bad'}>{u.is_active ? 'Active' : 'Disabled'}</Badge></Td>
            <Td className="text-right"><Button small onClick={() => m.patchUser.mutate({ id: u.id, is_active: !u.is_active })}>{u.is_active ? 'Deactivate' : 'Activate'}</Button></Td></tr>)}</tbody></table></Async>}

        {tab === 'roles' && <Async q={roles}>{roles.data?.map((r) => (
          <div key={r.id} className="flex flex-wrap items-center gap-4 border-t border-line py-4 first:border-t-0">
            <div className="min-w-0 flex-1"><b>{r.name}</b><p className="text-sm text-muted">{r.description}</p>
              <p className="mt-1.5 flex flex-wrap gap-1.5">{r.permissions.map((p) => <code key={p} className="rounded bg-tint px-1.5 py-0.5 text-xs">{p}</code>)}</p></div>
            <span className="text-sm text-muted">{r.user_count ?? 0} users</span>
            <Button small onClick={() => setEditing(r)}>Edit</Button>
            <Button small variant="danger" onClick={() => del.ask(r.id)}>Delete</Button>
          </div>))}</Async>}

        {tab === 'resets' && <Async q={resets}><table className="w-full min-w-[480px]"><thead><tr><Th>Email</Th><Th>Requested</Th><Th>Status</Th><Th /></tr></thead><tbody>
          {resets.data?.map((p) => <tr key={p.id}><Td><b>{p.user_email}</b><p className="text-xs text-muted">{p.requested_ip}</p></Td><Td className="text-muted">{fmtDate(p.created_at)}</Td>
            <Td><Badge tone={p.status === 'pending' ? 'warn' : p.status === 'approved' || p.status === 'completed' ? 'ok' : 'bad'}>{p.status[0].toUpperCase() + p.status.slice(1)}</Badge></Td>
            <Td>{p.status === 'pending' && <div className="flex justify-end gap-2"><Button small variant="primary" onClick={() => m.resolveReset.mutate({ id: p.id, action: 'approve' })}>Approve</Button><Button small variant="danger" onClick={() => m.resolveReset.mutate({ id: p.id, action: 'reject' })}>Reject</Button></div>}</Td></tr>)}</tbody></table></Async>}

        {tab === 'audit' && <Async q={audit}><table className="w-full min-w-[560px]"><thead><tr><Th>When</Th><Th>Who</Th><Th>Action</Th><Th>Detail</Th></tr></thead><tbody>
          {audit.data?.map((a) => {
            const actor = a.actor_user_id ? users.data?.find((u) => u.id === a.actor_user_id) : undefined
            const who = actor ? (actor.name ? `${actor.name} (${actor.email})` : actor.email) : (a.actor_user_id ?? a.ip_address)
            return <tr key={a.id}><Td className="whitespace-nowrap text-muted">{new Date(a.created_at).toLocaleString()}</Td><Td><b>{who}</b></Td><Td>{a.event_type}</Td><Td className="text-muted">{Object.keys(a.details ?? {}).length ? JSON.stringify(a.details) : a.success ? 'OK' : 'Failed'}</Td></tr>
          })}</tbody></table></Async>}
      </Card>

      {editing && <RoleModal role={editing} onClose={() => setEditing(null)} saving={m.saveRole.isPending}
        onSave={(r) => m.saveRole.mutate(r, { onSuccess: () => setEditing(null) })} />}
      {del.id && <Modal title="Delete this role?" onClose={del.cancel}>
        <p className="text-muted">People with this role will lose its permissions. Reassign them first if needed.</p>
        <div className="mt-6 flex justify-end gap-2.5"><Button onClick={del.cancel}>Cancel</Button><Button variant="danger" onClick={() => m.deleteRole.mutate(del.id!, { onSettled: del.cancel })}>Delete role</Button></div></Modal>}
    </>
  )
}

function RoleModal({ role, onClose, onSave, saving }: { role: Partial<Role>; onClose: () => void; saving: boolean; onSave: (r: { id?: string; name: string; description?: string; permissions: string[] }) => void }) {
  const [name, setName] = useState(role.name ?? '')
  const [description, setDescription] = useState(role.description ?? '')
  const [perms, setPerms] = useState<string[]>(role.permissions ?? [])
  const toggle = (p: string) => setPerms((s) => (s.includes(p) ? s.filter((x) => x !== p) : [...s, p]))
  return (
    <Modal title={role.id ? 'Edit role' : 'New role'} onClose={onClose}>
      <div className="grid gap-4">
        <Field label="Role name"><Input value={name} onChange={(e) => setName(e.target.value)} autoFocus /></Field>
        <Field label="Description"><Input value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        <fieldset><legend className="mb-2 text-[13.5px] font-semibold">Permissions</legend>
          <div className="grid gap-2 sm:grid-cols-2">{PERMISSIONS.map((p) => (
            <label key={p} className="flex items-center gap-2 text-sm"><input type="checkbox" className="accent-[rgb(var(--brand))]" checked={perms.includes(p)} onChange={() => toggle(p)} /><code>{p}</code></label>))}</div></fieldset>
      </div>
      <div className="mt-6 flex justify-end gap-2.5"><Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={!name.trim() || saving} onClick={() => onSave({ id: role.id, name: name.trim(), description, permissions: perms })}>Save role</Button></div>
    </Modal>
  )
}
