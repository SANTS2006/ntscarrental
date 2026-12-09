// Payments and receipts, driver details and documents, saved vehicles.
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useOutletContext } from 'react-router-dom'
import { Heart, Upload } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import type { TenantSiteData } from '../../lib/site'
import { VehiclePhoto } from '../../ui/art'
import { date, dateTime, money, words } from '../../ui/format'
import { Badge, Card, Empty, Field, PageHeader, Pager, Select } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { DataTable } from '../../ui/table'
import { Agreements } from '../tenant/Agreements'
import { PhoneController } from '../../ui/PhoneField'

interface Payment { id: string; reference: string; reservation_reference: string; method: string; status: string; currency: string; amount: string; created_at: string; receipt_id: string | null }
interface Rcpt { id: string; number: string; content: { amount: string; currency: string; reservation: string; paid_at: string } }

export function AccountPayments() {
  const payments = usePage<Payment>(['me-payments'], '/payments/')
  const receipts = usePage<Rcpt>(['me-receipts'], '/receipts/')
  return (
    <>
      <PageHeader title="Payments and receipts" />
      <Card title="Payment history" flush>
        <DataTable caption="Your payments" rows={payments.rows} loading={payments.isLoading} rowKey={(p) => p.id} empty={{ title: 'No payments yet' }}
          columns={[
            { header: 'Date', cell: (p) => dateTime(p.created_at) },
            { header: 'Booking', cell: (p) => p.reservation_reference },
            { header: 'Method', cell: (p) => words(p.method) },
            { header: 'Amount', cell: (p) => money(p.amount, p.currency), align: 'right' },
            { header: 'Status', cell: (p) => <Badge status={p.status} /> },
            { header: '', cell: (p) => p.receipt_id && <Link className="link" to={`/receipts/${p.receipt_id}`}>Receipt</Link>, align: 'right' },
          ]} />
        <Pager page={payments.page} total={payments.count} size={PAGE_SIZE} onPage={payments.setPage} />
      </Card>
      <Card title="Receipts and invoices" flush>
        <DataTable caption="Your receipts" rows={receipts.rows} loading={receipts.isLoading} rowKey={(r) => r.id} empty={{ title: 'No receipts yet' }}
          columns={[
            { header: 'Number', cell: (r) => <span className="font-semibold">{r.number}</span> },
            { header: 'Booking', cell: (r) => r.content.reservation },
            { header: 'Paid', cell: (r) => date(r.content.paid_at) },
            { header: 'Amount', cell: (r) => money(r.content.amount, r.content.currency), align: 'right' },
            { header: '', cell: (r) => <Link className="link" to={`/receipts/${r.id}`}>View or print</Link>, align: 'right' },
          ]} />
        <Pager page={receipts.page} total={receipts.count} size={PAGE_SIZE} onPage={receipts.setPage} />
      </Card>
    </>
  )
}

interface Driver { date_of_birth: string | null; licence_number: string; licence_expiry: string | null; licence_country: string; licence_class: string; emergency_contact_name: string; emergency_contact_phone: string }
interface Doc { id: string; doc_type: string; status: string; expiry_date: string | null; review_note: string }

const DOC_TYPES: Record<string, string> = { licence_front: 'Driving licence (front)', licence_back: 'Driving licence (back)', id_document: 'National ID', passport: 'Passport', proof_of_address: 'Proof of address' }

const schema = z.object({
  date_of_birth: z.string().optional(), licence_number: z.string().min(3, 'Enter your licence number').or(z.literal('')),
  licence_expiry: z.string().optional(), licence_country: z.string().length(2, '2-letter code, e.g. SL').or(z.literal('')),
  licence_class: z.string().optional(), emergency_contact_name: z.string().optional(), emergency_contact_phone: z.string().optional(),
})
type DriverForm = z.infer<typeof schema>

export function AccountDocuments() {
  const { t } = useOutletContext<{ t: TenantSiteData }>()
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [docType, setDocType] = useState('licence_front')
  const me = useQuery({ queryKey: ['me-profile'], queryFn: () => api<{ driver: Driver }>('/customers/me/') })
  const docs = useQuery({ queryKey: ['me-docs'], queryFn: () => fetchAll<Doc>('/customers/me/documents/') })
  const f = useForm<DriverForm>({ resolver: zodResolver(schema), values: me.data?.driver as DriverForm | undefined })
  const e = f.formState.errors
  const onError = (x: unknown) => toast(errorText(x), 'error')
  const save = useMutation({
    mutationFn: (driver: DriverForm) => api('/customers/me/', { method: 'PATCH', json: { driver: Object.fromEntries(Object.entries(driver).map(([k, v]) => [k, v === '' && (k.includes('date') || k === 'licence_expiry') ? null : v])) } }),
    onSuccess: () => { toast('Details saved.'); qc.invalidateQueries({ queryKey: ['me-profile'] }) }, onError,
  })
  const upload = useMutation({
    mutationFn: (file: File) => { const fd = new FormData(); fd.append('file', file); fd.append('doc_type', docType); return api('/customers/me/documents/', { method: 'POST', body: fd }) },
    onSuccess: () => { toast('Document uploaded for review.'); qc.invalidateQueries({ queryKey: ['me-docs'] }) }, onError,
  })
  const remove = useMutation({
    mutationFn: (id: string) => api(`/customers/me/documents/${id}/`, { method: 'DELETE' }),
    onSuccess: () => { toast('Document removed.'); qc.invalidateQueries({ queryKey: ['me-docs'] }) }, onError,
  })
  const askRemove = async (d: Doc) => {
    if (await ask({ title: `Remove ${DOC_TYPES[d.doc_type]}?`, danger: true, confirmLabel: 'Remove' })) remove.mutate(d.id)
  }
  return (
    <>
      <PageHeader title="Documents" description="Your driver details, identity documents and rental agreements." />
      <Card title="Driver details">
        <form onSubmit={f.handleSubmit((v) => save.mutate(v))} noValidate className="grid gap-4 sm:grid-cols-2">
          <Field label="Date of birth" type="date" {...f.register('date_of_birth')} />
          <Field label="Licence number" placeholder="e.g. SL-1234567" error={e.licence_number?.message} {...f.register('licence_number')} />
          <Field label="Licence expiry date" type="date" {...f.register('licence_expiry')} />
          <Field label="Country of issue" maxLength={2} placeholder="SL" error={e.licence_country?.message} {...f.register('licence_country')} />
          <Field label="Licence class" placeholder="e.g. B" {...f.register('licence_class')} />
          <Field label="Emergency contact name" placeholder="e.g. Ibrahim Sesay" {...f.register('emergency_contact_name')} />
          <PhoneController control={f.control} name="emergency_contact_phone" label="Emergency contact phone" />
          <div className="sm:col-span-2"><button className="btn-primary" disabled={save.isPending || !me.data}>{save.isPending ? 'Saving…' : 'Save details'}</button></div>
        </form>
      </Card>
      <Card title="Identity documents" description={`JPEG, PNG or WebP up to 5 MB. Stored privately and reviewed by ${t.name}.`}>
        <div className="flex flex-wrap items-end gap-3">
          <Select className="min-w-56" label="Document type" value={docType} onChange={(ev) => setDocType(ev.target.value)}>{Object.entries(DOC_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
          <label className="btn-secondary cursor-pointer"><Upload size={15} />{upload.isPending ? 'Uploading…' : 'Choose file and upload'}
            <input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(ev) => { const file = ev.target.files?.[0]; if (file) upload.mutate(file); ev.target.value = '' }} />
          </label>
        </div>
        <ul className="mt-4 divide-y divide-line text-sm">
          {docs.data?.results.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
              <span><span className="font-medium">{DOC_TYPES[d.doc_type]}</span>{d.review_note && <span className="block text-xs text-muted">{d.review_note}</span>}</span>
              <span className="flex items-center gap-3"><Badge status={d.status} />{d.status !== 'verified' && <button type="button" className="text-sm font-medium text-red-600 hover:opacity-70 transition" onClick={() => askRemove(d)}>Remove</button>}</span>
            </li>
          ))}
          {docs.data?.results.length === 0 && <li className="py-3 text-muted">No documents uploaded yet.</li>}
        </ul>
      </Card>
      <Agreements />
    </>
  )
}

interface Saved { id: string; vehicle: { id: string; name: string; daily_rate: string; images: { url: string }[] } }

export function AccountSaved() {
  const { t } = useOutletContext<{ t: TenantSiteData }>()
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const saved = useQuery({ queryKey: ['me-saved'], queryFn: () => fetchAll<Saved>('/customers/me/saved-vehicles/') })
  const unsave = useMutation({
    mutationFn: (id: string) => api(`/customers/me/saved-vehicles/${id}/`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['me-saved'] }), onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <>
      <PageHeader title="Saved cars" />
      {saved.isLoading && <Loader variant="block" />}
      {saved.data?.results.length === 0 && (
        <Card><Empty icon={<Heart size={20} />} title="You have not saved any vehicles" action={<Link to={`/rentals/${t.slug}/vehicles`} className="btn-secondary btn-sm">Browse vehicles</Link>}>Use “Save” on a vehicle to keep it here.</Empty></Card>
      )}
      <ul className="stagger grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {saved.data?.results.map((s) => (
          <li key={s.id} className="card group overflow-hidden">
            <Link to={`/rentals/${t.slug}/vehicles/${s.vehicle.id}`}>
              <VehiclePhoto src={s.vehicle.images[0]?.url} alt={s.vehicle.name} className="aspect-[16/10]" />
              <div className="px-4 pt-3"><p className="font-semibold text-strong">{s.vehicle.name}</p><p className="tabular text-sm text-muted">{money(s.vehicle.daily_rate)} / day</p></div>
            </Link>
            <div className="p-4 pt-3"><button type="button" onClick={() => unsave.mutate(s.id)} className="btn-secondary btn-sm">Remove</button></div>
          </li>
        ))}
      </ul>
    </>
  )
}
