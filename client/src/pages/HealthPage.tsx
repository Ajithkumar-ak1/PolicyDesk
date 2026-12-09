import { Link } from 'react-router-dom'
import { useHealth } from '../api/hooks'
import { Badge, Button, Card, ErrorState, Logo, Spinner } from '../components/ui'

const label = (k: string) => ({ mongodb: 'MongoDB', qdrant: 'Qdrant vector store' }[k] ?? k.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()))
const text = (v: unknown): string => typeof v === 'object' && v ? Object.entries(v).map(([k, x]) => (k === 'status' ? String(x) : `${k}: ${String(x)}`)).join(', ') : String(v)
const good = (v: unknown) => /ok|up|connected|ready|healthy/i.test(text(v))

export default function HealthPage() {
  const q = useHealth()
  const ok = q.data?.status === 'ok'
  return (
    <div className="mx-auto max-w-3xl px-6 py-10">
      <div className="mb-10 flex items-center justify-between"><Logo /><Link to="/" className="text-muted hover:text-ink">Back to home</Link></div>
      <div className="mb-6 flex items-end justify-between gap-4">
        <div><h1 className="text-[32px]">System health</h1><p className="mt-1.5 text-muted">Live status of the services behind PolicyDesk.</p></div>
        <Button onClick={() => q.refetch()} disabled={q.isFetching}>{q.isFetching ? 'Checking' : 'Refresh'}</Button>
      </div>
      {q.isLoading ? <Spinner label="Checking services" /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : q.data && (
        <div className="grid gap-4">
          <Card className="flex items-center gap-4">
            <span className={`h-4 w-4 rounded-full ${ok ? 'bg-ok' : 'bg-warn'}`} />
            <div><h2 className="text-xl">{ok ? 'All systems operational' : 'Some services are degraded'}</h2><p className="text-sm text-muted">Overall status: {q.data.status}</p></div>
          </Card>
          {Object.entries(q.data).filter(([k]) => k !== 'status').map(([k, v]) => (
            <Card key={k} className="flex flex-wrap items-center gap-3">
              <span className={`h-2.5 w-2.5 rounded-full ${good(v) ? 'bg-ok' : 'bg-bad'}`} />
              <b className="flex-1">{label(k)}</b><span className="text-muted">{text(v)}</span>
              <Badge tone={good(v) ? 'ok' : 'bad'}>{good(v) ? 'Healthy' : 'Issue'}</Badge>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
