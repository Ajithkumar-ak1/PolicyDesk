import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type { User } from './types'

type Ctx = {
  user: User | null; loading: boolean
  login: (email: string, password: string) => Promise<void>
  register: (email: string, password: string, name?: string) => Promise<void>
  logout: (everywhere?: boolean) => Promise<void>
  can: (...perms: string[]) => boolean
}
const AuthCtx = createContext<Ctx>(null!)
export const useAuth = () => useContext(AuthCtx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  const loadMe = useCallback(async () => setUser(await api<User>('/auth/me')), [])

  useEffect(() => {
    loadMe().catch(() => setUser(null)).finally(() => setLoading(false))
    const out = () => { setUser(null); qc.clear() }
    window.addEventListener('pd:signed-out', out)
    return () => window.removeEventListener('pd:signed-out', out)
  }, [loadMe, qc])

  const value = useMemo<Ctx>(() => ({
    user, loading,
    async login(email, password) {
      await api('/auth/login', { method: 'POST', body: { email, password } })
      await loadMe()
    },
    async register(email, password) {
      await api('/auth/register', { method: 'POST', body: { email, password } })
      await loadMe()
    },
    async logout(everywhere) {
      try { await api(everywhere ? '/auth/logout-all' : '/auth/logout', { method: 'POST' }) } catch { /* already out */ }
      setUser(null); qc.clear()
    },
    can: (...perms) => !perms.length || perms.some((p) => user?.permissions.includes(p)),
  }), [user, loading, loadMe, qc])

  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>
}
