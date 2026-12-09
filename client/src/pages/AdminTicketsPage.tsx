import { useEffect, useState } from 'react'
import { useReplyTicket, useTickets } from '../api/hooks'
import { Async, Badge, Button, Card, Empty, ErrorState, PageHeader, Tabs, Textarea, cx, fmtDate } from '../components/ui'

export default function AdminTicketsPage() {
  const [status, setStatus] = useState<'open' | 'resolved'>('open')
  const [sel, setSel] = useState<string | null>(null)
  const [reply, setReply] = useState('')
  const q = useTickets(status), send = useReplyTicket()
  const t = q.data?.find((x) => x.id === sel) ?? q.data?.[0]
  useEffect(() => { setReply(t?.reply ?? '') }, [t?.id, t?.reply])

  return (
    <>
      <PageHeader title="Support tickets" sub="Questions the documents couldn’t answer." />
      <Tabs value={status} onChange={(v) => { setStatus(v); setSel(null) }} tabs={[{ id: 'open', label: 'Open' }, { id: 'resolved', label: 'Resolved' }]} />
      <Async q={q} empty={<Empty title={status === 'open' ? 'Nothing waiting for you' : 'No resolved tickets yet'} hint="New unanswered questions appear here automatically." />}>
        <div className="grid items-start gap-5 lg:grid-cols-[380px_1fr]">
          <Card className="!p-3">
            {q.data?.map((x) => (
              <button key={x.id} onClick={() => setSel(x.id)} className={cx('block w-full rounded-[10px] border-t border-line px-2.5 py-3.5 text-left first:border-t-0', x.id === t?.id && 'bg-tint')}>
                <b className="block">{x.question}</b>
                <span className="mt-1.5 flex items-center gap-2 text-sm text-muted"><Badge tone={x.status === 'open' ? 'warn' : 'ok'}>{x.status === 'open' ? 'Open' : 'Resolved'}</Badge>{x.user_email} · {fmtDate(x.created_at)}</span>
              </button>))}
          </Card>
          {t && (
            <Card>
              <div className="flex items-center gap-2.5"><Badge tone={t.status === 'open' ? 'warn' : 'ok'}>{t.status === 'open' ? 'Open' : 'Resolved'}</Badge><span className="text-sm text-muted">Asked by {t.user_email}, {fmtDate(t.created_at)}</span></div>
              <h2 className="my-4 text-2xl">{t.question}</h2>
              <label className="mb-1.5 block text-[13.5px] font-semibold" htmlFor="reply">Your reply</label>
              <Textarea id="reply" rows={5} value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Write an answer. It’s sent to the employee and added to their history." />
              {send.error && <div className="mt-3"><ErrorState error={send.error} /></div>}
              <div className="mt-3.5 flex flex-wrap items-center gap-3">
                <Button variant="primary" disabled={!reply.trim() || send.isPending} onClick={() => send.mutate({ id: t.id, reply })}>{t.status === 'open' ? 'Send and resolve' : 'Update reply'}</Button>
                <span className="text-sm text-muted">Tip: update the source policy so this is answered next time.</span>
              </div>
            </Card>
          )}
        </div>
      </Async>
    </>
  )
}
