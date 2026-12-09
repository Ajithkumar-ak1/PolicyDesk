import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../lib/api'
import { items, type AdminUser, type AuditLog, type ChatResponse, type Doc, type Feedback, type Health, type Paged, type PasswordReset, type QueryItem, type Role, type Session, type Stats, type Ticket } from '../lib/types'

const useList = <T,>(path: string, key: unknown[], enabled = true) =>
  useQuery({ queryKey: key, enabled, queryFn: async () => items(await api<Paged<T> | T[]>(path)) })

// ---- employee ----
export const useAsk = () => {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (question: string) => api<ChatResponse>('/chat', { method: 'POST', body: { question } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['my-queries'] }),
  })
}
export const useFeedback = () => {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { id: string; feedback: Feedback }) => api(`/queries/${v.id}/feedback`, { method: 'POST', body: { feedback: v.feedback } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['my-queries'] }),
  })
}
export const useMyQueries = (page: number) =>
  useQuery({ queryKey: ['my-queries', page], queryFn: () => api<Paged<QueryItem>>(`/queries/mine?page=${page}`), placeholderData: (p) => p })

// ---- account ----
export const useSessions = () => useList<Session>('/auth/sessions', ['sessions'])
export const useRevokeSession = () => {
  const qc = useQueryClient()
  return useMutation({ mutationFn: (id: string) => api(`/auth/sessions/${id}`, { method: 'DELETE' }), onSuccess: () => qc.invalidateQueries({ queryKey: ['sessions'] }) })
}
export const useChangePassword = () =>
  useMutation({ mutationFn: (v: { current_password: string; new_password: string }) => api('/auth/change-password', { method: 'POST', body: v }) })

// ---- documents ----
export const useDocuments = () => useList<Doc>('/documents', ['documents'])
export const useDocMutations = () => {
  const qc = useQueryClient()
  const done = () => qc.invalidateQueries({ queryKey: ['documents'] })
  const form = (file: File) => { const f = new FormData(); f.append('file', file); return f }
  return {
    upload: useMutation({ mutationFn: (file: File) => api('/documents', { method: 'POST', form: form(file) }), onSuccess: done }),
    replace: useMutation({ mutationFn: (v: { id: string; file: File }) => api(`/documents/${v.id}`, { method: 'PUT', form: form(v.file) }), onSuccess: done }),
    remove: useMutation({ mutationFn: (id: string) => api(`/documents/${id}`, { method: 'DELETE' }), onSuccess: done }),
  }
}

// ---- tickets, stats ----
export const useTickets = (status: 'open' | 'resolved') => useList<Ticket>(`/admin/tickets?status=${status}`, ['tickets', status])
export const useReplyTicket = () => {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { id: string; reply: string }) => api(`/admin/tickets/${v.id}`, { method: 'PATCH', body: { admin_reply: v.reply, status: 'resolved' } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['tickets'] }),
  })
}
export const useStats = () => useQuery({ queryKey: ['stats'], queryFn: () => api<Stats>('/admin/stats') })

// ---- access control ----
export const useUsers = (on: boolean) => useList<AdminUser>('/admin/users', ['users'], on)
export const useRoles = (on: boolean) => useList<Role>('/admin/roles', ['roles'], on)
export const useResets = (on: boolean) => useList<PasswordReset>('/admin/password-resets', ['resets'], on)
export const useAudit = (on: boolean) => useList<AuditLog>('/admin/audit-logs', ['audit'], on)
export const useAccessMutations = () => {
  const qc = useQueryClient()
  const inv = (...k: string[]) => () => k.forEach((x) => qc.invalidateQueries({ queryKey: [x] }))
  return {
    patchUser: useMutation({ mutationFn: (v: { id: string; role_id?: string; is_active?: boolean }) => api(`/admin/users/${v.id}`, { method: 'PATCH', body: { role_id: v.role_id, is_active: v.is_active } }), onSuccess: inv('users', 'roles') }),
    saveRole: useMutation({ mutationFn: (v: { id?: string; name: string; description?: string; permissions: string[] }) => v.id ? api(`/admin/roles/${v.id}`, { method: 'PATCH', body: v }) : api('/admin/roles', { method: 'POST', body: v }), onSuccess: inv('roles') }),
    deleteRole: useMutation({ mutationFn: (id: string) => api(`/admin/roles/${id}`, { method: 'DELETE' }), onSuccess: inv('roles') }),
    resolveReset: useMutation({ mutationFn: (v: { id: string; action: 'approve' | 'reject' }) => api(`/admin/password-resets/${v.id}/${v.action}`, { method: 'POST' }), onSuccess: inv('resets', 'audit') }),
  }
}

export const useHealth = () => useQuery({ queryKey: ['health'], queryFn: () => api<Health>('/health'), refetchInterval: 30_000 })
