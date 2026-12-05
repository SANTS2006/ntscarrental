import { useEffect, useState } from 'react'
import { useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, ImageUp, Inbox, Plus, QrCode } from 'lucide-react'
import { api, downloadFile, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth } from '../../lib/auth'
import { date, money, words } from '../../ui/format'
import { Alert, Badge, Card, Empty, Field, PageHeader, Pager, Select, TextArea } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { DataTable } from '../../ui/table'
import type { Named } from '../shared/types'

interface Service { id: string; name: string; price: string | null; price_unit: string; is_active: boolean; is_available: boolean }
interface CatalogueLink { id: string; label: string; branch_name: string | null; is_active: boolean; visits: number; url: string }
interface Request { id: string; reference: string; source: string; status: string; name: string; email: string; phone: string; event_type: string; event_date: string; passengers: number | null; duration: string; pickup_location: string; destination: string; requirements: string; vehicle: string | null; vehicle_name: string | null; service_name: string | null; quoted_amount: string | null; reservation_reference: string | null }

function useServiceActions() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const done = (m: string) => { toast(m); qc.invalidateQueries({ queryKey: ['services'] }); qc.invalidateQueries({ queryKey: ['links'] }) }
  const onError = (e: unknown) => toast(errorText(e), 'error')
  return { done, onError }
}

function ServiceModal({ onClose }: { onClose: () => void }) {
  const { done, onError } = useServiceActions()
  const f = useForm({ defaultValues: { name: '', description: '', price: '', price_unit: 'on_request', terms: '' } })
  const add = useMutation({ mutationFn: (v: Record<string, string>) => api('/services/', { method: 'POST', json: { ...v, price: v.price || null } }), onSuccess: () => { done('Service added.'); onClose() }, onError })
  return (
    <Modal wide title="Add a service" description="Shown on your public website." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => add.mutate(v))} className="grid gap-4 sm:grid-cols-3">
        <Field className="sm:col-span-3" label="Name" required placeholder="e.g. Airport pickup" {...f.register('name')} />
        <Select className="sm:col-span-2" label="Pricing" {...f.register('price_unit')}><option value="on_request">Price on request</option><option value="fixed">Fixed price</option><option value="per_trip">Per trip</option><option value="per_day">Per day</option><option value="per_hour">Per hour</option></Select>
        <Field label="Price" inputMode="decimal" placeholder="0.00" {...f.register('price')} />
        <TextArea className="sm:col-span-3" label="Description" placeholder="Describe it briefly" rows={3} {...f.register('description')} />
        <Field className="sm:col-span-3" label="Terms" placeholder="Conditions that apply" {...f.register('terms')} />
        <button disabled={add.isPending} className="btn-primary sm:col-span-3">Add service</button>
      </form>
    </Modal>
  )
}

function LinkModal({ onClose }: { onClose: () => void }) {
  const { done, onError } = useServiceActions()
  const branches = useQuery({ queryKey: ['branches'], queryFn: () => fetchAll<Named>('/branches/') })
  const f = useForm({ defaultValues: { label: '', branch: '' } })
  const add = useMutation({ mutationFn: (v: { label: string; branch: string }) => api('/catalogue-links/', { method: 'POST', json: { label: v.label, branch: v.branch || null } }), onSuccess: () => { done('QR code created.'); onClose() }, onError })
  return (
    <Modal title="Create a QR catalogue" description="Print it on a poster; it opens your vehicle list." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => add.mutate(v))} className="grid gap-4">
        <Field label="Label" required placeholder="e.g. Front desk poster" {...f.register('label')} />
        <Select label="Branch" {...f.register('branch')}><option value="">All branches</option>{branches.data?.results.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select>
        <button disabled={add.isPending} className="btn-primary">Create QR code</button>
      </form>
    </Modal>
  )
}

export function ServicesPage() {
  const { user } = useAuth()
  const canManage = user?.permissions.includes('services.manage') ?? false
  const { done, onError } = useServiceActions()
  const [adding, setAdding] = useState<'service' | 'link' | null>(null)
  const services = useQuery({ queryKey: ['services'], queryFn: () => fetchAll<Service>('/services/') })
  const links = useQuery({ queryKey: ['links'], enabled: canManage, queryFn: () => fetchAll<CatalogueLink>('/catalogue-links/') })
  const patch = useMutation({ mutationFn: ({ path, body }: { path: string; body: object }) => api(path, { method: 'PATCH', json: body }), onSuccess: () => done('Updated.'), onError })
  const upload = useMutation({ mutationFn: ({ id, file }: { id: string; file: File }) => { const fd = new FormData(); fd.append('file', file); return api(`/services/${id}/image/`, { method: 'POST', body: fd }) }, onSuccess: () => done('Image uploaded.'), onError })
  return (
    <div className="space-y-5">
      <PageHeader title="Services and QR codes"
                  actions={canManage && <>
                    <button type="button" className="btn-secondary" onClick={() => setAdding('link')}><QrCode size={16} />New QR code</button>
                    <button type="button" className="btn-primary" onClick={() => setAdding('service')}><Plus size={16} />Add service</button>
                  </>} />
      <Card title="Services on your website" flush>
        <DataTable caption="Services" rows={services.data?.results} loading={services.isLoading} rowKey={(s) => s.id} empty={{ title: 'No services yet' }}
          columns={[
            { header: 'Service', cell: (s) => <span className="font-semibold text-strong">{s.name}</span> },
            { header: 'Price', cell: (s) => (s.price ? `${money(s.price)} ${s.price_unit === 'fixed' ? '' : words(s.price_unit)}` : 'On request') },
            { header: 'Visibility', cell: (s) => <Badge tone={s.is_active ? 'green' : 'grey'}>{s.is_active ? 'Shown' : 'Hidden'}</Badge> },
            { header: '', align: 'right', cell: (s) => canManage && (
              <span className="flex justify-end gap-2">
                <label className="btn-ghost btn-sm cursor-pointer"><ImageUp size={14} />Photo<input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(e) => { const file = e.target.files?.[0]; if (file) upload.mutate({ id: s.id, file }); e.target.value = '' }} /></label>
                <button type="button" className="btn-secondary btn-sm" onClick={() => patch.mutate({ path: `/services/${s.id}/`, body: { is_active: !s.is_active } })}>{s.is_active ? 'Hide' : 'Show'}</button>
              </span>
            ) },
          ]} />
      </Card>
      {canManage && (
        <Card title="QR vehicle catalogues" flush>
          <DataTable caption="QR catalogues" rows={links.data?.results} loading={links.isLoading} rowKey={(l) => l.id} empty={{ title: 'No QR codes yet' }}
            columns={[
              { header: 'Label', cell: (l) => <span><span className="font-semibold text-strong">{l.label}</span><a className="link block break-all text-xs font-normal" href={l.url} target="_blank" rel="noopener noreferrer">{l.url}</a></span> },
              { header: 'Branch', cell: (l) => l.branch_name ?? 'All branches' },
              { header: 'Visits', cell: (l) => l.visits },
              { header: 'Status', cell: (l) => <Badge status={l.is_active ? 'active' : 'inactive'} /> },
              { header: '', align: 'right', cell: (l) => (
                <span className="flex justify-end gap-2">
                  <button type="button" className="btn-secondary btn-sm" onClick={() => downloadFile(`/catalogue-links/${l.id}/png/`, `${l.label}-qr.png`).catch(onError)}><Download size={14} />QR</button>
                  <button type="button" className="btn-ghost btn-sm" onClick={() => patch.mutate({ path: `/catalogue-links/${l.id}/`, body: { is_active: !l.is_active } })}>{l.is_active ? 'Turn off' : 'Turn on'}</button>
                </span>
              ) },
            ]} />
        </Card>
      )}
      {adding === 'service' && <ServiceModal onClose={() => setAdding(null)} />}
      {adding === 'link' && <LinkModal onClose={() => setAdding(null)} />}
    </div>
  )
}

function ConvertModal({ request, onClose }: { request: Request; onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const f = useForm({ defaultValues: { vehicle: '', pickup: `${request.event_date}T09:00`, return: '', customer_email: request.email, accept_terms: false } })
  // Only vehicles free for the chosen period are offered; the server checks again when the booking is made.
  const [pickup, ret, chosen] = f.watch(['pickup', 'return', 'vehicle'])
  const period = pickup && ret && ret > pickup ? new URLSearchParams({ pickup, return: ret }).toString() : ''
  const vehicles = useQuery({ queryKey: ['available', period], queryFn: () => api<Named[]>(`/availability/?${period}`), enabled: !!period })
  const free = vehicles.data
  useEffect(() => {
    if (!free) return
    if (chosen && !free.some((v) => v.id === chosen)) f.setValue('vehicle', '')
    else if (!chosen && request.vehicle && free.some((v) => v.id === request.vehicle)) f.setValue('vehicle', request.vehicle)
  }, [free, chosen, request.vehicle, f])
  const hint = !period ? 'Set the pickup and return times first' : vehicles.isLoading ? 'Checking availability…' : free && !free.length ? 'No vehicle is free for this period' : 'Select'
  const convert = useMutation({
    mutationFn: (v: object) => api(`/event-requests/${request.id}/convert/`, { method: 'POST', json: v }),
    onSuccess: () => { toast('Reservation created. It is awaiting payment.'); qc.invalidateQueries({ queryKey: ['requests'] }); qc.invalidateQueries({ queryKey: ['bookings'] }); onClose() },
    onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <Modal wide title={`Create a reservation from ${request.reference}`} description="The customer needs an account with licence details. The price comes from your standard rates." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => convert.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Field label="Customer account email" required type="email" {...f.register('customer_email')} />
        <Field label="Pickup" required type="datetime-local" {...f.register('pickup')} />
        <Field label="Return" required type="datetime-local" {...f.register('return')} />
        <div className="sm:col-span-2">
          <Select label="Vehicle" required {...f.register('vehicle')}><option value="">{hint}</option>{free?.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</Select>
          {vehicles.isError && <Alert tone="error">{errorText(vehicles.error)}</Alert>}
        </div>
        <label className="check sm:col-span-2"><input type="checkbox" required {...f.register('accept_terms')} />The customer has accepted the rental terms</label>
        <button disabled={convert.isPending} className="btn-primary sm:col-span-2">{convert.isPending ? 'Creating…' : 'Create reservation'}</button>
      </form>
    </Modal>
  )
}

export function RequestsPage() {
  const { user } = useAuth()
  const canManage = !!user?.permissions.includes('reservations.manage')
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [converting, setConverting] = useState<Request | null>(null)
  const q = usePage<Request>(['requests'], '/event-requests/', { refetchInterval: 60_000 })
  const decide = useMutation({
    mutationFn: ({ id, ...body }: { id: string; status: string; amount?: string; note?: string }) => api(`/event-requests/${id}/decide/`, { method: 'POST', json: body }),
    onSuccess: () => { toast('Request updated.'); qc.invalidateQueries({ queryKey: ['requests'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const quote = async (r: Request) => {
    const v = await ask({ title: `Send a quote for ${r.reference}`, confirmLabel: 'Send quote', fields: [{ name: 'amount', label: 'Quoted amount', type: 'number', required: true }, { name: 'note', label: 'Message to the customer (optional)', type: 'textarea' }] })
    if (v) decide.mutate({ id: r.id, status: 'quoted', amount: v.amount, note: v.note })
  }
  const reject = async (r: Request) => {
    const v = await ask({ title: `Reject ${r.reference}?`, danger: true, confirmLabel: 'Reject request', fields: [{ name: 'note', label: 'Reason', type: 'textarea', required: true }] })
    if (v) decide.mutate({ id: r.id, status: 'rejected', note: v.note })
  }
  return (
    <>
      <PageHeader title="Requests" description="Event and special rental enquiries from your website and QR codes." />
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {q.rows?.length === 0 && <Card><Empty icon={<Inbox size={20} />} title="No requests yet" /></Card>}
      <ul className="space-y-3">
        {q.rows?.map((r) => (
          <li key={r.id} className="card p-5 text-sm">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="font-bold text-strong">{r.event_type} · {date(r.event_date)}</p>
                <p className="text-muted">{r.reference} · {r.source === 'qr' ? 'QR code' : 'Website'}{r.reservation_reference && ` · booked as ${r.reservation_reference}`}</p>
              </div>
              <div className="flex items-center gap-2">{r.quoted_amount && <b className="tabular">{money(r.quoted_amount)}</b>}<Badge status={r.status} /></div>
            </div>
            <p className="mt-3">{r.name} · <a className="link" href={`tel:${r.phone}`}>{r.phone}</a> · <a className="link" href={`mailto:${r.email}`}>{r.email}</a></p>
            <p className="mt-1 text-muted">{[r.vehicle_name, r.service_name, r.passengers && `${r.passengers} passengers`, r.duration, r.pickup_location, r.destination, r.requirements].filter(Boolean).join(' · ')}</p>
            {canManage && !['rejected', 'converted'].includes(r.status) && (
              <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-4">
                {r.status === 'new' && <button type="button" className="btn-secondary btn-sm" onClick={() => decide.mutate({ id: r.id, status: 'reviewing' })}>Mark reviewing</button>}
                {r.status !== 'approved' && <>
                  <button type="button" className="btn-secondary btn-sm" onClick={() => quote(r)}>Send quote</button>
                  <button type="button" className="btn-success btn-sm" onClick={() => decide.mutate({ id: r.id, status: 'approved' })}>Approve</button>
                </>}
                {r.status === 'approved' && <button type="button" className="btn-primary btn-sm" onClick={() => setConverting(r)}>Create reservation</button>}
                <button type="button" className="btn-ghost btn-sm" onClick={() => reject(r)}>Reject</button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      {converting && <ConvertModal request={converting} onClose={() => setConverting(null)} />}
    </>
  )
}
