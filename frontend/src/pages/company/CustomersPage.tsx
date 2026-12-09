import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, UserPlus, Users } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { date, words } from '../../ui/format'
import { Alert, Badge, Card, Empty, Field, PageHeader, Pager, SearchBox } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { DataTable } from '../../ui/table'
import { PhoneController } from '../../ui/PhoneField'

interface Customer { id: string; email: string; full_name: string; phone: string; is_email_verified: boolean; licence_number: string; licence_expiry: string | null; pending_documents: number }
interface Doc { id: string; doc_type: string; status: string; review_note: string }

const schema = z.object({ full_name: z.string().min(2, 'Enter the full name'), email: z.string().email('Enter a valid email'), phone: z.string().min(7, 'Enter a phone number'), country: z.string().length(2, '2-letter code, e.g. SL') })

function Documents({ customer, onClose }: { customer: Customer; onClose: () => void }) {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const q = useQuery({ queryKey: ['cust-docs', customer.id], queryFn: () => api<{ documents: Doc[] }>(`/customers/${customer.id}/documents/`) })
  const onError = (x: unknown) => toast(errorText(x), 'error')
  const open = async (d: Doc) => {
    try { const r = await api<{ url: string }>(`/customers/${customer.id}/documents/${d.id}/url/`); window.open(r.url, '_blank', 'noopener,noreferrer') } catch (x) { onError(x) }
  }
  const review = useMutation({
    mutationFn: ({ d, status, note }: { d: Doc; status: 'verified' | 'rejected'; note: string }) => api(`/customers/${customer.id}/documents/${d.id}/review/`, { method: 'POST', json: { status, note } }),
    onSuccess: () => { toast('Document reviewed.'); qc.invalidateQueries({ queryKey: ['cust-docs', customer.id] }); qc.invalidateQueries({ queryKey: ['customers'] }) },
    onError,
  })
  const reject = async (d: Doc) => {
    const v = await ask({ title: 'Reject this document?', danger: true, confirmLabel: 'Reject', fields: [{ name: 'note', label: 'Reason (the customer sees this)', type: 'textarea', required: true }] })
    if (v) review.mutate({ d, status: 'rejected', note: v.note })
  }
  return (
    <Modal wide title={customer.full_name} description={`${customer.email} · ${customer.phone}`} onClose={onClose}>
      <dl className="mb-4 grid gap-3 text-sm sm:grid-cols-3">
        <div className="rounded-xl bg-mist p-3"><dt className="eyebrow">Email</dt><dd className="mt-1 font-semibold">{customer.is_email_verified ? 'Verified' : 'Not verified'}</dd></div>
        <div className="rounded-xl bg-mist p-3"><dt className="eyebrow">Licence</dt><dd className="mt-1 font-semibold">{customer.licence_number || 'None on file'}</dd></div>
        <div className="rounded-xl bg-mist p-3"><dt className="eyebrow">Licence expires</dt><dd className="mt-1 font-semibold">{customer.licence_expiry ? date(customer.licence_expiry) : '—'}</dd></div>
      </dl>
      <h3 className="mb-1 text-sm font-bold">Identity documents</h3>
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {q.data?.documents.length === 0 && <Empty title="No documents uploaded" />}
      <ul className="divide-y divide-line">
        {q.data?.documents.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
            <span className="flex items-center gap-2">{words(d.doc_type)} <Badge status={d.status} />{d.review_note && <span className="text-muted">{d.review_note}</span>}</span>
            <span className="flex gap-2">
              <button type="button" className="btn-secondary btn-sm" onClick={() => open(d)}><Eye size={14} />View</button>
              {d.status === 'pending' && <>
                <button type="button" className="btn-success btn-sm" onClick={() => review.mutate({ d, status: 'verified', note: '' })}>Verify</button>
                <button type="button" className="btn-ghost btn-sm" onClick={() => reject(d)}>Reject</button>
              </>}
            </span>
          </li>
        ))}
      </ul>
    </Modal>
  )
}

function Register({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const f = useForm({ resolver: zodResolver(schema) })
  const e = f.formState.errors
  const create = useMutation({
    mutationFn: (v: z.infer<typeof schema>) => api('/customers/', { method: 'POST', json: v }),
    onSuccess: () => { toast('Customer registered. A code to activate their account was emailed.'); qc.invalidateQueries({ queryKey: ['customers'] }); onClose() },
    onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <Modal title="Register a walk-in customer" onClose={onClose}>
      <form noValidate onSubmit={f.handleSubmit((v) => create.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Full name" placeholder="e.g. Aminata Kamara" required error={e.full_name?.message} {...f.register('full_name')} />
        <Field label="Email" type="email" required error={e.email?.message} {...f.register('email')} />
        <PhoneController control={f.control} name="phone" label="Phone" required />
        <Field label="Country code" required maxLength={2} placeholder="SL" error={e.country?.message} {...f.register('country')} />
        <button disabled={create.isPending} className="btn-primary sm:col-span-2">{create.isPending ? 'Saving…' : 'Register customer'}</button>
      </form>
    </Modal>
  )
}

export function CustomersPage() {
  const [term, setTerm] = useState('')
  const [openId, setOpenId] = useState('')
  const [adding, setAdding] = useState(false)
  const q = usePage<Customer>(['customers', 'list'], `/customers/?q=${encodeURIComponent(term)}`)
  const open = q.rows?.find((c) => c.id === openId)
  return (
    <>
      <PageHeader title="Customers" actions={<button type="button" className="btn-primary" onClick={() => setAdding(true)}><UserPlus size={16} />Register walk-in</button>} />
      <div className="mb-4"><SearchBox label="Search customers" placeholder="Name, email, phone or licence" value={term} onChange={setTerm} /></div>
      <Card flush>
        {q.isError && <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>}
        <DataTable caption="Customers" rows={q.rows} loading={q.isLoading} rowKey={(c) => c.id} empty={{ title: 'No customers found', icon: <Users size={20} /> }}
          columns={[
            { header: 'Customer', cell: (c) => <button type="button" className="text-left" onClick={() => setOpenId(c.id)}><span className="link block">{c.full_name}</span><span className="block text-xs text-muted">{c.email}</span></button> },
            { header: 'Phone', cell: (c) => c.phone },
            { header: 'Licence', cell: (c) => c.licence_number || <span className="text-slate-400">None</span> },
            { header: 'Documents', cell: (c) => (c.pending_documents > 0 ? <Badge tone="amber">{c.pending_documents} to review</Badge> : <span className="text-muted">—</span>) },
            { header: '', align: 'right', cell: (c) => <button type="button" className="btn-secondary btn-sm" onClick={() => setOpenId(c.id)}>View</button> },
          ]} />
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
      {open && <Documents customer={open} onClose={() => setOpenId('')} />}
      {adding && <Register onClose={() => setAdding(false)} />}
    </>
  )
}
