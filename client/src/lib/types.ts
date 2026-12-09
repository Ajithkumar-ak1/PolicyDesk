// Response shapes. Chat and query fields follow your backend contract; the rest are
// reasonable assumptions, so adjust them here if your API differs.
export type Citation = { document_id: string; title: string; page: number; snippet: string }
export type ChatResponse = {
  query_id: string; found: boolean; answer: string; provider: string
  citations: Citation[]; ticket_created: boolean
}
export type User = { id: string; email: string; name?: string; role?: string; permissions: string[] }
export type Feedback = 'up' | 'down' | null
export type QueryItem = {
  id: string; question: string; answer: string | null; found: boolean; citations: Citation[]
  feedback?: Feedback; created_at: string
  ticket?: { status: 'open' | 'resolved'; reply?: string | null } | null
}
export type Doc = { id: string; title: string; chunk_count?: number; version?: number; status?: string; created_at?: string; updated_at?: string }
export type Ticket = { id: string; question: string; user_email?: string; status: 'open' | 'resolved'; reply?: string | null; created_at: string }
export type UnansweredItem = { id: string; question: string; created_at: string; ticket_status?: 'open' | 'resolved' | null }
export type Stats = {
  total_queries: number
  answered_count: number
  answered_pct: number
  unanswered_count: number
  open_tickets_count: number
  feedback_up: number
  feedback_down: number
  avg_latency_ms: number
  fallback_count: number
  unanswered_list: UnansweredItem[]
  unanswered_total: number
  unanswered_page: number
  unanswered_page_size: number
  unanswered_total_pages: number
}
export type AdminUser = { id: string; email: string; name?: string; role_id: string; role_name?: string; is_active: boolean }
export type Role = { id: string; name: string; description?: string; permissions: string[]; user_count?: number }
export type PasswordReset = { id: string; user_id: string; user_email: string; status: 'pending' | 'approved' | 'rejected' | 'completed'; requested_ip: string; created_at: string; expires_at?: string | null; approved_by?: string | null; completed_at?: string | null }
export type AuditLog = { id: string; event_type: string; actor_user_id?: string | null; target_user_id?: string | null; ip_address: string; success: boolean; details: Record<string, unknown>; created_at: string }
export type Session = { id: string; ip_address: string; user_agent: string; created_at: string; last_used_at: string; expires_at: string; is_current: boolean }
export type Paged<T> = { items: T[]; total?: number; page?: number; page_size?: number }
export type Health = Record<string, unknown> & { status: string }

export const PERMISSIONS = [
  'chat:ask', 'queries:read_own', 'account:manage_own', 'documents:write', 'tickets:read',
  'admin:stats', 'users:read', 'roles:read', 'audit:read',
] as const

/** Accept either a bare array or { items } from the backend. */
export const items = <T,>(r: Paged<T> | T[] | undefined): T[] => (Array.isArray(r) ? r : r?.items ?? [])
