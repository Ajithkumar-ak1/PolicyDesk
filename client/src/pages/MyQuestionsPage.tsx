import { useState } from 'react'
import { useFeedback, useMyQueries } from '../api/hooks'
import { openDocument } from '../lib/api'
import { items, type Feedback, type QueryItem } from '../lib/types'
import { Async, Badge, Button, Card, Empty, PageHeader, Tabs, fmtDate } from '../components/ui'

const status = (q: QueryItem) => q.found ? { t: 'Answered', tone: 'ok' as const } : q.ticket?.reply ? { t: 'Admin replied', tone: 'brand' as const } : { t: 'Ticket open', tone: 'warn' as const }

export default function MyQuestionsPage() {
  const [page, setPage] = useState(1)
  const [tab, setTab] = useState<'all' | 'answered' | 'follow'>('all')
  const q = useMyQueries(page)
  const fb = useFeedback()
  const rows = items(q.data).filter((r) => tab === 'all' || (tab === 'answered' ? r.found : !r.found))
  const total = q.data && !Array.isArray(q.data) ? q.data.total : undefined
  const size = (q.data && !Array.isArray(q.data) && q.data.page_size) || 20
  const rate = (r: QueryItem, v: Feedback) => fb.mutate({ id: r.id, feedback: r.feedback === v ? null : v })

  return (
    <>
      <PageHeader title="My questions" sub="Everything you’ve asked, with answers, sources, and admin replies." />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: 'all', label: 'All' }, { id: 'answered', label: 'Answered' }, { id: 'follow', label: 'Needs follow-up' }]} />
      <Async q={{ ...q, data: rows }} empty={<Empty title="No questions here yet" hint="Ask something in Policy chat and it will show up here." />}>
        <div className="grid gap-4">
          {rows.map((r) => { const s = status(r); return (
            <Card key={r.id}>
              <div className="flex flex-wrap items-center gap-2.5"><h3 className="flex-1 text-[17px]">{r.question}</h3><Badge tone={s.tone}>{s.t}</Badge><span className="text-sm text-muted">{fmtDate(r.created_at)}</span></div>
              <p className={`my-2.5 ${r.answer || r.ticket?.reply ? '' : 'text-muted'}`}>
                {r.answer ?? (r.ticket?.reply ? `Your admin replied: ${r.ticket.reply}` : 'Not found in your policies. A ticket was sent to your compliance admin.')}
              </p>
              <div className="flex flex-wrap items-center gap-2.5">
                {r.citations.map((c, i) => <button key={i} onClick={() => openDocument(c.document_id, c.page)}><Badge>{c.title}, p.{c.page}</Badge></button>)}
                <span className="flex-1" />
                <Button small variant={r.feedback === 'up' ? 'primary' : 'ghost'} onClick={() => rate(r, 'up')}>Helpful</Button>
                <Button small variant={r.feedback === 'down' ? 'primary' : 'ghost'} onClick={() => rate(r, 'down')}>Not helpful</Button>
              </div>
            </Card>) })}
        </div>
        {total !== undefined && total > size && (
          <div className="mt-6 flex items-center justify-center gap-3">
            <Button small disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
            <span className="text-sm text-muted">Page {page} of {Math.ceil(total / size)}</span>
            <Button small disabled={page * size >= total} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        )}
      </Async>
    </>
  )
}
