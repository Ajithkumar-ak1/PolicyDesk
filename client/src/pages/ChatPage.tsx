import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useAsk, useDocuments, useFeedback, useMyQueries } from '../api/hooks'
import { openDocument } from '../lib/api'
import type { ChatResponse, Citation } from '../lib/types'
import { Button, Card, PageHeader, cx } from '../components/ui'

type Msg = { role: 'user'; text: string } | { role: 'bot'; res: ChatResponse } | { role: 'error'; text: string }

export default function ChatPage() {
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [text, setText] = useState('')
  const [active, setActive] = useState<Citation | null>(null)
  const [fb, setFb] = useState<Record<string, 'up' | 'down'>>({})
  const ask = useAsk(), feedback = useFeedback()
  const docs = useDocuments()
  const recent = useMyQueries(1)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [msgs.length, ask.isPending])

  async function send(q: string) {
    const question = q.trim()
    if (!question || ask.isPending) return
    setText(''); setMsgs((m) => [...m, { role: 'user', text: question }])
    try {
      const res = await ask.mutateAsync(question)
      setMsgs((m) => [...m, { role: 'bot', res }])
      if (res.citations[0]) setActive(res.citations[0])
    } catch (e) { setMsgs((m) => [...m, { role: 'error', text: e instanceof Error ? e.message : 'Could not reach the server.' }]) }
  }
  const submit = (e: FormEvent) => { e.preventDefault(); send(text) }
  const rate = (id: string, v: 'up' | 'down') => { setFb((s) => ({ ...s, [id]: v })); feedback.mutate({ id, feedback: v }) }

  const docList = docs.data ?? []
  const totalChunks = docList.reduce((sum, d) => sum + (d.chunk_count ?? 0), 0)
  const recentItems = recent.data?.items?.slice(0, 6) ?? []

  return (
    <>
      <PageHeader title="Policy chat" sub="Ask in plain language. Every answer shows where it came from." />
      <div className="grid items-start gap-6 xl:grid-cols-[1fr_340px]">
        <div>
          {!msgs.length ? (
            <div className="pt-2">
              <h2 className="font-display text-[36px] font-bold leading-[1.1] tracking-tight sm:text-[42px]">
                Ask once. <span className="bg-hl px-1.5 text-hl-ink">See the<br />exact line</span> it came from.
              </h2>
              <p className="mt-3 max-w-[540px] text-[15px] text-muted">
                PolicyDesk answers only from your company&rsquo;s policy documents, and opens the original page so you can check it yourself.
              </p>

              <form onSubmit={submit} className="mt-6 flex items-center gap-2 rounded-2xl border-2 border-brand/40 bg-surface p-2 shadow-sm focus-within:border-brand">
                <input
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="Ask a policy question"
                  aria-label="Ask a policy question"
                  className="min-w-0 flex-1 bg-transparent px-3 py-2 text-[15px] outline-none placeholder:text-muted"
                />
                <Button variant="primary" disabled={ask.isPending || !text.trim()}>Ask</Button>
              </form>
              <p className="mt-2 text-xs text-muted">
                Press Enter to send. If the documents don&rsquo;t say, PolicyDesk tells you and alerts your compliance admin.
              </p>

              {recentItems.length > 0 && (
                <div className="mt-8">
                  <h3 className="text-sm font-semibold text-ink">Your recent questions</h3>
                  <div className="mt-3 grid gap-3 sm:grid-cols-2">
                    {recentItems.map((q) => (
                      <button
                        key={q.id}
                        type="button"
                        onClick={() => send(q.question)}
                        className="rounded-2xl border border-line bg-surface p-4 text-left transition hover:border-brand"
                      >
                        <p className="font-medium text-ink">{q.question}</p>
                        {q.citations?.[0]?.title && (
                          <span className="mt-2.5 inline-block rounded-full bg-tint px-2.5 py-0.5 text-xs font-medium text-brand">
                            {q.citations[0].title}
                          </span>
                        )}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <>
              <div className="grid gap-5 pb-5" aria-live="polite">
                {msgs.map((m, i) => m.role === 'user' ? (
                  <div key={i} className="max-w-[75%] justify-self-end rounded-2xl rounded-br bg-brand px-4 py-3 text-brand-ink">{m.text}</div>
                ) : m.role === 'error' ? (
                  <div key={i} role="alert" className="rounded-2xl bg-bad-bg p-4 text-bad">{m.text}</div>
                ) : (
                  <Card key={i}>
                    <p className="whitespace-pre-wrap">{m.res.answer}</p>
                    {!m.res.found && <div className="mt-3 rounded-xl bg-warn-bg px-3.5 py-2.5 text-sm text-warn">Not covered in current policies — logged for your compliance admin.</div>}
                    {!!m.res.citations.length && (
                      <div className="mt-3.5 flex flex-wrap gap-2">
                        {m.res.citations.map((c, j) => (
                          <button key={j} type="button" onClick={() => setActive(c)}
                            className={cx('rounded-full border px-3 py-1 text-[13px] font-medium transition',
                              active === c ? 'border-brand bg-brand text-brand-ink' : 'border-line bg-tint hover:border-brand')}>
                            {c.title}, p. {c.page}
                          </button>
                        ))}
                      </div>
                    )}
                    <div className="mt-3.5 flex items-center gap-2 border-t border-line pt-3 text-[13px] text-muted">
                      <span>Was this helpful?</span>
                      {(['up', 'down'] as const).map((v) => (
                        <Button key={v} small variant={fb[m.res.query_id] === v ? 'primary' : undefined} onClick={() => rate(m.res.query_id, v)}>{v === 'up' ? 'Yes' : 'No'}</Button>
                      ))}
                    </div>
                  </Card>
                ))}
                {ask.isPending && <Card className="text-muted">Checking policies…</Card>}
                <div ref={end} />
              </div>

              <form onSubmit={submit} className="sticky bottom-3 flex gap-2.5 rounded-2xl border border-line bg-surface p-2.5 shadow-sm">
                <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask a policy question" aria-label="Ask a policy question"
                  className="min-w-0 flex-1 bg-transparent px-2.5 outline-none" />
                <Button variant="primary" disabled={ask.isPending || !text.trim()}>Ask</Button>
              </form>
            </>
          )}
        </div>

        <aside className="grid gap-4 xl:sticky xl:top-7">
          <Card>
            <h2 className="text-lg">Ready to answer from</h2>
            <p className="mt-0.5 text-sm text-muted">
              {docs.isLoading ? 'Loading documents…' : `${docList.length} ${docList.length === 1 ? 'document' : 'documents'}, ${totalChunks} chunks indexed`}
            </p>
            {docList.length > 0 && (
              <ul className="mt-3.5 divide-y divide-line">
                {docList.map((d) => (
                  <li key={d.id} className="flex items-center justify-between gap-2 py-2.5 text-sm">
                    <span className="flex items-center gap-2 truncate font-medium">
                      <span className="h-2 w-2 flex-none rounded-full bg-ok" />
                      <span className="truncate">{d.title}</span>
                    </span>
                    <span className="flex-none text-xs text-muted">{d.chunk_count ?? 0} chunks</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <h2 className="text-lg">Source</h2>
            {active ? (
              <div className="mt-3">
                <b className="block">{active.title}</b>
                <p className="mt-0.5 text-sm text-muted">Page {active.page}</p>
                {active.snippet && <blockquote className="my-3.5 rounded-r-xl border-l-[3px] border-hl bg-tint px-3.5 py-2.5 text-sm text-muted">{active.snippet}</blockquote>}
                <Button variant="primary" className="w-full" onClick={() => openDocument(active.document_id, active.page)}>Open original PDF</Button>
              </div>
            ) : <p className="mt-2 text-sm text-muted">Click any source pill on an answer to read the exact passage and open the PDF at that page.</p>}
          </Card>
        </aside>
      </div>
    </>
  )
}
