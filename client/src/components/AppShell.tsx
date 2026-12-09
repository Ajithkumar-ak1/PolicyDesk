import { NavLink, Outlet, Navigate, useLocation } from 'react-router-dom'
import { Logo, cx, Button } from './ui'
import { useAuth } from '../lib/auth'
import { useTheme } from '../lib/theme'

const NAV = [
  { group: 'Employee', items: [
    { to: '/chat', label: 'Policy chat', perms: ['chat:ask'] },
    { to: '/my-questions', label: 'My questions', perms: ['queries:read_own'] },
    { to: '/account', label: 'Account', perms: ['account:manage_own'] },
  ] },
  { group: 'Admin', items: [
    { to: '/admin/dashboard', label: 'Dashboard', perms: ['admin:stats'] },
    { to: '/admin', label: 'Documents', perms: ['documents:write'], end: true },
    { to: '/admin/tickets', label: 'Tickets', perms: ['tickets:read'] },
    { to: '/admin/access', label: 'Access and audit', perms: ['users:read', 'roles:read', 'audit:read'] },
  ] },
  { group: 'System', items: [{ to: '/health', label: 'Health', perms: [] as string[] }] },
]

export function RequireAuth() {
  const { user, loading } = useAuth()
  const loc = useLocation()
  if (loading) return <div className="grid min-h-screen place-items-center text-muted">Loading</div>
  return user ? <Outlet /> : <Navigate to="/login" replace state={{ from: loc.pathname }} />
}

export function Can({ perms, children }: { perms: string[]; children: React.ReactNode }) {
  const { can } = useAuth()
  if (can(...perms)) return <>{children}</>
  return <div className="rounded-2xl border border-line bg-surface p-10 text-center"><h2 className="text-2xl">You don’t have access to this page</h2><p className="mt-2 text-muted">Ask an admin to add the needed permission to your role.</p></div>
}

export function AppShell() {
  const { user, can, logout } = useAuth()
  const { dark, toggle } = useTheme()
  const initials = (user?.name ?? user?.email ?? '?').split(/[ @]/).map((s) => s[0]).slice(0, 2).join('').toUpperCase()
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[250px_1fr]">
      <aside className="flex items-center gap-1 overflow-auto border-b border-line p-3 lg:sticky lg:top-0 lg:h-screen lg:flex-col lg:items-stretch lg:gap-1 lg:border-b-0 lg:border-r lg:p-4">
        <div className="px-2 lg:px-2.5 lg:pb-4 lg:pt-1"><Logo to="/chat" /></div>
        {NAV.map((g) => {
          const shown = g.items.filter((i) => can(...i.perms))
          return shown.length ? (
            <div key={g.group} className="flex gap-1 lg:block">
              <div className="hidden px-2.5 pb-1.5 pt-3.5 text-[12.5px] font-semibold text-muted lg:block">{g.group}</div>
              {shown.map((i) => (
                <NavLink key={i.to} to={i.to} end={'end' in i} className={({ isActive }) => cx('block whitespace-nowrap rounded-[10px] px-3 py-2 font-medium', isActive ? 'bg-brand text-brand-ink' : 'text-muted hover:bg-tint hover:text-ink')}>{i.label}</NavLink>
              ))}
            </div>
          ) : null
        })}
        <div className="ml-auto hidden items-center gap-2.5 rounded-2xl border border-line bg-surface p-3 lg:ml-0 lg:mt-auto lg:flex">
          <div className="grid h-[34px] w-[34px] flex-none place-items-center rounded-full bg-hl font-semibold text-hl-ink">{initials}</div>
          <div className="min-w-0 flex-1"><b className="block truncate text-sm">{user?.name ?? user?.email}</b><span className="text-[13px] text-muted">{user?.role ?? 'Member'}</span></div>
          <Button small onClick={toggle} aria-label="Toggle dark mode">{dark ? '☀' : '◐'}</Button>
        </div>
        <Button small className="hidden lg:inline-flex" onClick={() => logout()}>Sign out</Button>
      </aside>
      <main className="min-w-0 px-4 pb-14 pt-6 sm:px-6 lg:px-10 lg:pt-8"><Outlet /></main>
    </div>
  )
}
