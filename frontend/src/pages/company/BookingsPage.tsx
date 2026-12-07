// Reservation management: search, filter, inspect, cancel, and book for walk-in customers.
import { useRef, useState } from 'react'
import { useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { CalendarDays, Plus } from 'lucide-react'
import { api, ApiError, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { useAuth } from '../../lib/auth'
import { date, dateTime, money, words } from '../../ui/format'
import { Alert, Badge, Card, Field, PageHeader, Pager, SearchBox, Select, TextArea } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { DataTable } from '../../ui/table'
import { QuoteSummary, type Quote } from '../tenant/QuoteSummary'
import type { Booking, Named } from '../shared/types'

const STATUSES = ['awaiting_payment', 'payment_processing', 'confirmed', 'payment_confirmed', 'awaiting_collection', 'active', 'returned', 'completed', 'cancelled', 'expired']
const CANCELLABLE = ['awaiting_payment', 'confirmed', 'payment_confirmed', 'awaiting_collection']

function Details({ booking, canManage, onClose }: { booking: Booking; canManage: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const cancel = useMutation({
    mutationFn: (reason: string) => api(`/reservations/${booking.id}/cancel/`, { method: 'POST', json: { reason } }),
    onSuccess: () => { toast('Reservation cancelled.'); qc.invalidateQueries({ queryKey: ['bookings'] }); onClose() },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const askCancel = async () => {
    const v = await ask({ title: `Cancel ${booking.reference}?`, danger: true, confirmLabel: 'Cancel reservation', fields: [{ name: 'reason', label: 'Reason', type: 'textarea' }] })
    if (v) cancel.mutate(v.reason)
  }
  const facts: [string, string][] = [
    ['Customer', booking.customer_name], ['Vehicle', booking.vehicle_name], ['Source', words(booking.source)], ['Created', dateTime(booking.created_at)],
    ['Pickup', `${dateTime(booking.start_at)} · ${booking.pickup_branch_name}`], ['Return', `${dateTime(booking.end_at)} · ${booking.return_branch_name}`],
    ['Total', money(booking.total_amount, booking.currency)], ['Deposit', money(booking.deposit_amount, booking.currency)],
    ['Paid', money(booking.amount_paid, booking.currency)], ['Balance due', money(booking.balance_due, booking.currency)],
    ...(Number(booking.deposit_due) > 0 ? [['of which deposit', money(booking.deposit_due, booking.currency)] as [string, string]] : []),
  ]
  return (
    <Modal wide title={booking.reference} description={<Badge status={booking.status} />} onClose={onClose}>
      <dl className="grid gap-x-8 text-sm sm:grid-cols-2">{facts.map(([k, v]) => <div key={k} className="flex justify-between gap-3 border-b border-line py-2.5"><dt className="text-muted">{k}</dt><dd className="text-right font-semibold">{v}</dd></div>)}</dl>
      {booking.notes && <p className="mt-4 rounded-xl bg-mist p-3 text-sm"><b>Notes:</b> {booking.notes}</p>}
      {booking.cancel_reason && <div className="mt-4"><Alert tone="info" title="Cancellation reason">{booking.cancel_reason}</Alert></div>}
      {!!booking.history.length && (
        <ol className="mt-5 space-y-2 text-sm">
          {booking.history.map((h, i) => <li key={i} className="flex flex-wrap justify-between gap-2"><span className="font-medium">{words(h.to_status)}{h.note && <span className="font-normal text-muted"> · {h.note}</span>}</span><span className="text-xs text-slate-400">{dateTime(h.created_at)}</span></li>)}
        </ol>
      )}
      {canManage && CANCELLABLE.includes(booking.status) && <div className="mt-6 text-right"><button type="button" className="btn-danger" onClick={askCancel} disabled={cancel.isPending}>Cancel reservation</button></div>}
    </Modal>
  )
}

interface Customer { id: string; full_name: string; email: string }
interface Vehicle { id: string; name: string; registration_number: string }
interface Form { vehicle: string; pickup: string; return: string; return_branch: string; notes: string; accept_terms: boolean }

function NewBooking({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [term, setTerm] = useState('')
  const [customer, setCustomer] = useState<Customer | null>(null)
  const [quote, setQuote] = useState<Quote | null>(null)
  const [err, setErr] = useState('')
  const idem = useRef(crypto.randomUUID()) // one key per attempt: a double-click can never book twice
  const found = useQuery({ queryKey: ['customers', 'pick', term], enabled: term.length >= 2 && !customer, queryFn: () => api<{ results: Customer[] }>(`/customers/?q=${encodeURIComponent(term)}`) })
  const branches = useQuery({ queryKey: ['branches'], queryFn: () => fetchAll<Named>('/branches/') })
  const f = useForm<Form>()
  const changed = () => { setQuote(null); setErr('') }
  const [pickup, returning] = f.watch(['pickup', 'return'])
  const period = pickup && returning ? new URLSearchParams({ pickup, return: returning }).toString() : ''
  // Only vehicles the server says are free for these dates can be priced, so offer no others.
  const vehicles = useQuery({ queryKey: ['availability', period], enabled: !!period, retry: false, queryFn: () => api<Vehicle[]>(`/availability/?${period}`) })
  const payload = (v: Form) => ({ vehicle: v.vehicle, pickup: v.pickup, return: v.return, extras: [] })
  const price = useMutation({
    mutationFn: (v: Form) => api<Quote>('/quotations/', { method: 'POST', json: payload(v) }),
    onSuccess: (q) => { setQuote(q); setErr('') }, onError: (e) => setErr(errorText(e)),
  })
  const create = useMutation({
    mutationFn: (v: Form) => api('/reservations/', {
      method: 'POST', headers: { 'Idempotency-Key': idem.current },
      json: { ...payload(v), customer: customer?.id, return_branch: v.return_branch, notes: v.notes, accept_terms: v.accept_terms, expected_total: quote?.total },
    }),
    onSuccess: () => { toast('Booking created. Take payment to confirm it.'); qc.invalidateQueries({ queryKey: ['bookings'] }); onClose() },
    onError: (e) => {
      if (e instanceof ApiError && e.code === 'price_changed') { setQuote(e.details as Quote); setErr('The price changed. Please review the new total.') } else setErr(errorText(e))
      if (e instanceof ApiError) idem.current = crypto.randomUUID()
    },
  })
  const submit = f.handleSubmit((v) => (quote ? create.mutate(v) : price.mutate(v)))
  return (
    <Modal wide title="New booking" description="For a customer at your counter or on the phone." onClose={onClose}>
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          {customer ? (
            <div className="flex items-center justify-between rounded-xl bg-mist px-4 py-3 text-sm">
              <span><b>{customer.full_name}</b> · {customer.email}</span>
              <button type="button" className="link" onClick={() => { setCustomer(null); setTerm('') }}>Change</button>
            </div>
          ) : (
            <>
              <Field label="Customer" required placeholder="Search by name, email or phone" value={term} onChange={(e) => setTerm(e.target.value)} hint="Register walk-in customers under Customers first." />
              <ul className="mt-1 divide-y divide-line">
                {found.data?.results.slice(0, 6).map((c) => <li key={c.id}><button type="button" className="w-full py-2 text-left text-sm hover:opacity-70 transition" onClick={() => setCustomer(c)}>{c.full_name} <span className="text-muted">· {c.email}</span></button></li>)}
              </ul>
              {found.data?.results.length === 0 && <p className="text-sm text-muted">No customer matches.</p>}
            </>
          )}
        </div>
        <Field label="Pickup" type="datetime-local" required {...f.register('pickup', { required: true, onChange: changed })} />
        <Field label="Return" type="datetime-local" required {...f.register('return', { required: true, onChange: changed })} />
        <Select className="sm:col-span-2" label="Vehicle" required disabled={!vehicles.data?.length}
                error={vehicles.isError ? errorText(vehicles.error) : undefined}
                hint={!period ? 'Choose the dates first.' : vehicles.isLoading ? 'Checking availability…' : vehicles.data ? `${vehicles.data.length} available for these dates.` : undefined}
                {...f.register('vehicle', { required: true, onChange: changed })}>
          <option value="">Select a vehicle</option>{vehicles.data?.map((v) => <option key={v.id} value={v.id}>{v.name} ({v.registration_number})</option>)}
        </Select>
        <Select label="Return location" required={!!quote} {...f.register('return_branch', { required: !!quote })}>
          <option value="">Select a branch</option>{branches.data?.results.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </Select>
        <TextArea label="Notes" placeholder="Anything worth noting" rows={1} {...f.register('notes')} />
        {quote && <>
          <div className="sm:col-span-2"><QuoteSummary quote={quote} /></div>
          <label className="check sm:col-span-2"><input type="checkbox" {...f.register('accept_terms', { required: true })} />The customer has read and accepted the rental terms</label>
        </>}
        {err && <div className="sm:col-span-2"><Alert tone="error">{err}</Alert></div>}
        <div className="flex justify-end gap-2 sm:col-span-2">
          <button type="button" className="btn-secondary" onClick={onClose}>Close</button>
          <button className="btn-primary" disabled={!customer || price.isPending || create.isPending}>{quote ? (create.isPending ? 'Creating…' : 'Create booking') : 'Check price'}</button>
        </div>
      </form>
    </Modal>
  )
}

export function BookingsPage() {
  const { user } = useAuth()
  const canManage = !!user?.permissions.includes('reservations.manage')
  const [params, setParams] = useSearchParams()
  const [term, setTerm] = useState('')
  const [status, setStatus] = useState('')
  const [open, setOpen] = useState<Booking | null>(null)
  const adding = params.get('new') === '1'
  const search = new URLSearchParams()
  if (term) search.set('q', term)
  if (status) search.set('status', status)
  const q = usePage<Booking>(['bookings'], `/reservations/?${search}`)
  return (
    <>
      <PageHeader title="Bookings" description="Every reservation, online and walk-in."
                  actions={canManage && <button type="button" className="btn-primary" onClick={() => setParams({ new: '1' })}><Plus size={16} />New booking</button>} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox label="Search bookings" placeholder="Reference, customer name or email" value={term} onChange={setTerm} />
        <select aria-label="Filter by status" className="input !mt-0 !w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>{STATUSES.map((s) => <option key={s} value={s}>{words(s)}</option>)}
        </select>
      </div>
      <Card flush>
        {q.isError && <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>}
        <DataTable caption="Bookings" rows={q.rows} loading={q.isLoading} rowKey={(b) => b.id} empty={{ title: 'No bookings found', icon: <CalendarDays size={20} /> }}
          columns={[
            { header: 'Booking', cell: (b) => <button type="button" className="text-left" onClick={() => setOpen(b)}><span className="link block">{b.reference}</span><span className="block text-xs text-muted">{words(b.source)}</span></button> },
            { header: 'Customer', cell: (b) => b.customer_name },
            { header: 'Vehicle', cell: (b) => b.vehicle_name },
            { header: 'Dates', cell: (b) => <span className="whitespace-nowrap">{date(b.start_at)} – {date(b.end_at)}</span> },
            { header: 'Balance due', cell: (b) => money(b.balance_due, b.currency), align: 'right' },
            { header: 'Status', cell: (b) => <Badge status={b.status} /> },
            { header: '', align: 'right', cell: (b) => <button type="button" className="btn-secondary btn-sm" onClick={() => setOpen(b)}>View</button> },
          ]} />
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
      {open && <Details booking={open} canManage={canManage} onClose={() => setOpen(null)} />}
      {adding && canManage && <NewBooking onClose={() => setParams({})} />}
    </>
  )
}
