import { useRef, useState, type DragEvent } from 'react'
import { useDocMutations, useDocuments } from '../api/hooks'
import { openDocument } from '../lib/api'
import { Async, Badge, Button, Card, Empty, ErrorState, Modal, PageHeader, Td, Th, cx, fmtDate, useConfirm } from '../components/ui'

export default function AdminDocumentsPage() {
  const docs = useDocuments()
  const { upload, replace, remove } = useDocMutations()
  const pick = useRef<HTMLInputElement>(null), swap = useRef<HTMLInputElement>(null)
  const target = useRef<string>('')
  const del = useConfirm()
  const [over, setOver] = useState(false)
  const err = upload.error ?? replace.error ?? remove.error

  const uploadMany = (files: FileList | null) => files && Array.from(files).forEach((f) => upload.mutate(f))
  const onDrop = (e: DragEvent) => { e.preventDefault(); setOver(false); uploadMany(e.dataTransfer.files) }
  const toDelete = docs.data?.find((d) => d.id === del.id)

  return (
    <>
      <PageHeader title="Documents" sub="Policies your team can ask about. Replacing a file creates a new version."
        actions={<Button variant="primary" onClick={() => pick.current?.click()}>Upload document</Button>} />
      <input ref={pick} type="file" multiple accept=".pdf,.docx,.md" hidden onChange={(e) => { uploadMany(e.target.files); e.target.value = '' }} />
      <input ref={swap} type="file" accept=".pdf,.docx,.md" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) replace.mutate({ id: target.current, file: f }); e.target.value = '' }} />
      <div onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={onDrop}
        className={cx('mb-5 rounded-2xl border-2 border-dashed bg-surface p-7 text-center text-muted', over ? 'border-brand bg-tint' : 'border-line')}>
        <b className="text-ink">{upload.isPending ? 'Uploading and indexing...' : 'Drop PDF, DOCX, or Markdown files here'}</b>
        <p className="text-sm">or use Upload document. Files are split, indexed, and ready to cite in about a minute.</p>
      </div>
      {err && <div className="mb-4"><ErrorState error={err} /></div>}
      <Async q={docs} empty={<Empty title="No documents yet" hint="Upload your first policy to start answering questions." />}>
        <Card className="overflow-x-auto !p-2.5">
          <table className="w-full min-w-[760px]">
            <thead><tr><Th>Name</Th><Th>Chunks</Th><Th>Version</Th><Th>Status</Th><Th>Updated</Th><Th /></tr></thead>
            <tbody>{docs.data?.map((d) => (
              <tr key={d.id}>
                <Td><b>{d.title}</b></Td><Td>{d.chunk_count ?? 0}</Td><Td>{d.version ? `v${d.version}` : '-'}</Td>
                <Td><Badge tone={d.status === 'processing' ? 'warn' : 'ok'}>{d.status === 'processing' ? 'Processing' : 'Indexed'}</Badge></Td>
                <Td className="text-muted">{fmtDate(d.created_at ?? d.updated_at ?? '')}</Td>
                <Td><div className="flex justify-end gap-2">
                  <Button small onClick={() => openDocument(d.id)}>View</Button>
                  <Button small onClick={() => { target.current = d.id; swap.current?.click() }}>Replace</Button>
                  <Button small variant="danger" onClick={() => del.ask(d.id)}>Delete</Button>
                </div></Td>
              </tr>))}</tbody>
          </table>
        </Card>
      </Async>
      {toDelete && (
        <Modal title="Delete this document?" onClose={del.cancel}>
          <p className="text-muted"><b className="text-ink">{toDelete.title}</b> and its indexed content will be removed. Answers will no longer cite it.</p>
          <div className="mt-6 flex justify-end gap-2.5"><Button onClick={del.cancel}>Cancel</Button>
            <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate(toDelete.id, { onSettled: del.cancel })}>Delete document</Button></div>
        </Modal>
      )}
    </>
  )
}
