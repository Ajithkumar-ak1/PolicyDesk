import { useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from 'react'
import { Link } from 'react-router-dom'

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(' ')
export const fmtDate = (s: string) => new Date(s).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })

export function Logo({ to = '/' }: { to?: string }) {
  return (
    <Link to={to} className="flex items-center gap-2.5 font-display text-xl font-semibold tracking-tight">
      <span className="relative h-7 w-6 rounded-[5px] bg-brand"><span className="absolute -right-1 left-[5px] top-[11px] h-[7px] rounded-sm bg-hl" /></span>
      PolicyDesk
    </Link>
  )
}

const btn = {
  primary: 'bg-brand text-brand-ink border-transparent shadow-[0_8px_20px_-10px_rgb(var(--brand))]',
  ghost: 'bg-surface text-ink border-line',
  danger: 'bg-surface text-bad border-line',
  hl: 'bg-hl text-hl-ink border-transparent',
}
export function Button({ variant = 'ghost', small, className, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof btn; small?: boolean }) {
  return <button {...p} className={cx('inline-flex items-center justify-center gap-2 rounded-xl border font-semibold transition hover:-translate-y-px disabled:pointer-events-none disabled:opacity-50', small ? 'px-3 py-1.5 text-[13px]' : 'px-[18px] py-2.5 text-[14.5px]', btn[variant], className)} />
}

export const Card = ({ className, children }: { className?: string; children: ReactNode }) => (
  <div className={cx('rounded-2xl border border-line bg-surface p-5 sm:p-[22px]', className)}>{children}</div>
)

const tones = { ok: 'bg-ok-bg text-ok', warn: 'bg-warn-bg text-warn', bad: 'bg-bad-bg text-bad', brand: 'bg-tint text-brand' }
export const Badge = ({ tone = 'brand', children }: { tone?: keyof typeof tones; children: ReactNode }) => (
  <span className={cx('inline-block whitespace-nowrap rounded-full px-2.5 py-[3px] text-[12.5px] font-semibold', tones[tone])}>{children}</span>
)

export const PageHeader = ({ title, sub, actions }: { title: string; sub?: string; actions?: ReactNode }) => (
  <div className="mb-6 flex flex-wrap items-end justify-between gap-5">
    <div><h1 className="text-[32px] leading-[1.1]">{title}</h1>{sub && <p className="mt-1.5 text-muted">{sub}</p>}</div>
    {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
  </div>
)

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="mb-5 flex w-max max-w-full gap-1 overflow-auto rounded-xl bg-tint p-1">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cx('whitespace-nowrap rounded-[9px] px-4 py-2 font-semibold', value === t.id ? 'bg-surface text-ink shadow-sm' : 'text-muted')}>{t.label}</button>
      ))}
    </div>
  )
}

const field = 'w-full rounded-[11px] border border-line bg-bg px-3.5 py-[11px] outline-none focus:border-brand focus:ring-[3px] focus:ring-brand/25'
export const Input = (p: InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={cx(field, p.className)} />
export function PasswordInput(p: InputHTMLAttributes<HTMLInputElement>) {
  const [show, setShow] = useState(false)
  return (
    <div className="relative">
      <input {...p} type={show ? 'text' : 'password'} className={cx(field, 'pr-16', p.className)} />
      <button type="button" onClick={() => setShow((v) => !v)} aria-label={show ? 'Hide password' : 'Show password'}
        className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md px-2 py-1 text-xs font-medium text-muted hover:text-ink">
        {show ? 'Hide' : 'Show'}
      </button>
    </div>
  )
}
export const Textarea = (p: TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea {...p} className={cx(field, p.className)} />
export const Select = (p: SelectHTMLAttributes<HTMLSelectElement>) => <select {...p} className={cx(field, 'w-auto', p.className)} />
export const Field = ({ label, children }: { label: string; children: ReactNode }) => (
  <label className="block"><span className="mb-1.5 block text-[13.5px] font-semibold">{label}</span>{children}</label>
)

export const Spinner = ({ label = 'Loading' }: { label?: string }) => (
  <div role="status" className="flex items-center gap-3 p-6 text-muted"><span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-brand" />{label}</div>
)
export const ErrorState = ({ error, retry }: { error: unknown; retry?: () => void }) => (
  <div role="alert" className="rounded-2xl border border-line bg-bad-bg p-5 text-bad">
    <b>Something went wrong.</b> {error instanceof Error ? error.message : 'Please try again.'}
    {retry && <Button small className="ml-3" onClick={retry}>Try again</Button>}
  </div>
)
export const Empty = ({ title, hint }: { title: string; hint?: string }) => (
  <div className="rounded-2xl border border-dashed border-line p-10 text-center"><b>{title}</b>{hint && <p className="mt-1 text-muted">{hint}</p>}</div>
)

/** Shows a spinner / error / empty state, otherwise renders children. */
export function Async({ q, empty, children }: { q: { isLoading: boolean; error: unknown; refetch: () => unknown; data?: unknown }; empty?: ReactNode; children: ReactNode }) {
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />
  if (empty && Array.isArray(q.data) && !q.data.length) return <>{empty}</>
  return <>{children}</>
}

export const Th = ({ children }: { children?: ReactNode }) => <th className="px-3.5 pb-3 text-left text-[13px] font-semibold text-muted">{children}</th>
export const Td = ({ children, className }: { children?: ReactNode; className?: string }) => <td className={cx('border-t border-line px-3.5 py-3.5 align-middle', className)}>{children}</td>

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-ink/40 p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-lg rounded-2xl border border-line bg-surface p-6" onClick={(e) => e.stopPropagation()}>
        <h2 className="mb-4 text-xl">{title}</h2>{children}
      </div>
    </div>
  )
}

export function useConfirm() {
  const [id, setId] = useState<string | null>(null)
  return { id, ask: setId, cancel: () => setId(null) }
}
