import { useStats } from '../api/hooks'
import { Async, Badge, Card, PageHeader, Td, Th } from '../components/ui'

export default function AdminDashboardPage() {
  const q = useStats()
  const s = q.data
  const totalFeedback = s ? s.feedback_up + s.feedback_down : 0
  const helpfulPct = totalFeedback > 0 ? Math.round((s!.feedback_up / totalFeedback) * 1000) / 10 : 0

  const kpis: [string, string][] = s ? [
    ['Questions asked', s.total_queries.toLocaleString()],
    ['Answered with a source', `${s.answered_pct.toFixed(1)}%`],
    ['Open tickets', String(s.open_tickets_count)],
    ['Rated helpful', `${helpfulPct}%`],
  ] : []

  return (
    <>
      <PageHeader title="Dashboard" sub="How your team is using PolicyDesk." />
      <Async q={q}>
        {s && <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {kpis.map(([k, v]) => (
              <Card key={k}>
                <span className="text-sm text-muted">{k}</span>
                <b className="mt-1.5 block font-display text-[34px] font-semibold tracking-tight">{v}</b>
              </Card>
            ))}
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_1.4fr]">
            <Card>
              <h2 className="text-[21px]">Answer quality &amp; latency</h2>
              <table className="mt-3 w-full">
                <thead>
                  <tr><Th>Metric</Th><Th>Value</Th></tr>
                </thead>
                <tbody>
                  <tr><Td>Answered with source</Td><Td><b>{s.answered_count.toLocaleString()}</b></Td></tr>
                  <tr><Td>Unanswered</Td><Td><b>{s.unanswered_count.toLocaleString()}</b></Td></tr>
                  <tr><Td>Fallback responses</Td><Td><b>{s.fallback_count.toLocaleString()}</b></Td></tr>
                  <tr><Td>Average latency</Td><Td><b>{(s.avg_latency_ms / 1000).toFixed(2)} s</b> ({Math.round(s.avg_latency_ms)} ms)</Td></tr>
                  <tr><Td>Feedback</Td><Td><b>{s.feedback_up}</b> helpful / <b>{s.feedback_down}</b> not helpful</Td></tr>
                </tbody>
              </table>
            </Card>

            <Card>
              <h2 className="text-[21px]">Gaps in your policies</h2>
              <div className="mt-3.5 grid gap-3">
                {s.unanswered_list.length ? s.unanswered_list.map((r) => (
                  <div key={r.id} className="flex items-center justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium">{r.question}</p>
                      <span className="text-xs text-muted">{new Date(r.created_at).toLocaleString()}</span>
                    </div>
                    <Badge tone={r.ticket_status === 'resolved' ? 'ok' : 'warn'}>
                      {r.ticket_status ?? 'unanswered'}
                    </Badge>
                  </div>
                )) : <p className="text-muted">No gaps found. Every question had a source.</p>}
              </div>
            </Card>
          </div>
        </>}
      </Async>
    </>
  )
}
