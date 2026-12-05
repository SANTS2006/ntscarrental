import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight, CalendarDays, CreditCard } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import type { TenantSiteData } from '../../lib/site'
import { date, dateTime, money, words } from '../../ui/format'
import { Alert, Badge, Card, Empty, PageHeader, Pager, Stat, Tabs } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { Agreements } from '../tenant/Agreements'
import { BookingReview } from './feedback'
import { MyDeposit } from '../tenant/MyDeposit'
import type { Booking } from '../shared/types'

const PAYABLE = ['awaiting_payment', 'payment_processing']
const CANCELLABLE = ['awaiting_payment', 'confirmed', 'payment_confirmed', 'awaiting_collection']
const RETURNED = ['returned', 'inspection_completed', 'completed']
const useBase = () => `/rentals/${useOutletContext<{ t: TenantSiteData }>().t.slug}`

function useBookingActions() {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const refresh = () => { qc.invalidateQueries({ queryKey: ['me-resv'] }); qc.invalidateQueries({ queryKey: ['booking'] }) }
  const pay = useMutation({
    mutationFn: (id: string) => api<{ redirect_url: string }>('/payments/initiate/', { method: 'POST', json: { reservation: id } }),
    onSuccess: (p) => { if (p.redirect_url.startsWith('https://')) window.location.href = p.redirect_url; else toast('The payment page could not be opened.', 'error') },
    onError: (x) => toast(errorText(x), 'error'),
  })
  const cancel = useMutation({
    mutationFn: (id: string) => api(`/reservations/${id}/cancel/`, { method: 'POST', json: {} }),
    onSuccess: () => { toast('Reservation cancelled.'); refresh() },
    onError: (x) => toast(errorText(x), 'error'),
  })
  const askCancel = async (b: Booking) => {
    if (await ask({ title: `Cancel ${b.reference}?`, body: 'The vehicle will be released. Refunds follow the cancellation policy.', danger: true, confirmLabel: 'Cancel reservation' })) cancel.mutate(b.id)
  }
  return { pay, askCancel }
}

function BookingRow({ b }: { b: Booking }) {
  const base = useBase()
  const { pay } = useBookingActions()
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
      <Link to={`${base}/account/bookings/${b.id}`} className="min-w-0 flex-1 basis-56 hover:opacity-80">
        <p className="font-semibold text-strong">{b.vehicle_name}</p>
        <p className="text-sm text-muted">{b.reference} · {date(b.start_at)} to {date(b.end_at)}</p>
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <span className="tabular text-sm font-semibold">{money(b.total_amount, b.currency)}</span>
        <Badge status={b.status} />
        {PAYABLE.includes(b.status) && <button type="button" className="btn-primary btn-sm" disabled={pay.isPending} onClick={() => pay.mutate(b.id)}>Pay now</button>}
        <Link to={`${base}/account/bookings/${b.id}`} aria-label={`Details of ${b.reference}`} className="btn-ghost btn-sm !px-2"><ArrowRight size={16} /></Link>
      </div>
    </li>
  )
}

/** Shown after returning from the payment page. Success is only ever reported by the server. */
function ReturnNotice() {
  const [params] = useSearchParams()
  if (!params.get('payment')) return null
  return <Alert tone="info">We are confirming your payment with the provider. Your booking is confirmed only once the payment is verified; this page updates automatically.</Alert>
}

export function AccountOverview() {
  const base = useBase()
  const { user } = useAuth()
  const [params] = useSearchParams()
  const q = usePage<Booking>(['me-resv'], '/reservations/', { refetchInterval: params.get('payment') ? 5000 : false })
  const rows = q.rows ?? []
  const current = rows.filter((b) => !['completed', 'cancelled', 'expired', 'inspection_completed'].includes(b.status))
  const due = current.filter((b) => PAYABLE.includes(b.status))
  return (
    <>
      <PageHeader title={`Welcome, ${user?.full_name.split(' ')[0]}`} description="Your bookings, payments and documents in one place."
                  actions={<Link to={`${base}/vehicles`} className="btn-primary">Book a car</Link>} />
      <ReturnNotice />
      <div className="stagger grid gap-3 sm:grid-cols-3">
        <Stat tone="dark" label="Current bookings" value={current.length} icon={<CalendarDays size={18} />} />
        <Stat label="Awaiting payment" value={due.length} icon={<CreditCard size={18} />} />
        <Stat label="All bookings" value={q.count} />
      </div>
      <Card title="Current reservations" actions={<Link to={`${base}/account/bookings`} className="link text-sm">Full history</Link>} flush>
        {q.isLoading ? <Loader variant="table" /> : current.length === 0
          ? <Empty icon={<CalendarDays size={20} />} title="No current reservations" action={<Link to={`${base}/vehicles`} className="btn-secondary btn-sm">Browse vehicles</Link>} />
          : <ul className="divide-y divide-line">{current.map((b) => <BookingRow key={b.id} b={b} />)}</ul>}
      </Card>
    </>
  )
}

export function AccountBookings() {
  const [status, setStatus] = useState<'' | 'awaiting_payment' | 'confirmed' | 'completed' | 'cancelled'>('')
  const q = usePage<Booking>(['me-resv', 'history'], `/reservations/${status ? `?status=${status}` : ''}`)
  return (
    <>
      <PageHeader title="My bookings" />
      <Tabs label="Filter bookings" value={status} onChange={setStatus}
            items={[{ value: '', label: 'All' }, { value: 'awaiting_payment', label: 'Awaiting payment' }, { value: 'confirmed', label: 'Confirmed' }, { value: 'completed', label: 'Completed' }, { value: 'cancelled', label: 'Cancelled' }]} />
      <Card flush>
        {q.isLoading ? <Loader variant="table" /> : !q.rows?.length ? <Empty icon={<CalendarDays size={20} />} title="No bookings here" />
          : <ul className="divide-y divide-line">{q.rows.map((b) => <BookingRow key={b.id} b={b} />)}</ul>}
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
    </>
  )
}

export function AccountBookingDetail() {
  const base = useBase()
  const { id } = useParams()
  const { pay, askCancel } = useBookingActions()
  const q = useQuery({
    queryKey: ['booking', id], queryFn: () => api<Booking>(`/reservations/${id}/`), retry: false,
    refetchInterval: (query) => (query.state.data?.status === 'payment_processing' ? 5000 : false),
  })
  if (q.isLoading) return <Loader variant="page" />
  if (!q.data) return <Card><Empty title="Booking not found" action={<Link to={`${base}/account/bookings`} className="btn-secondary">Back to bookings</Link>} /></Card>
  const b = q.data
  const facts: [string, string][] = [
    ['Pickup', `${dateTime(b.start_at)} · ${b.pickup_branch_name}`], ['Return', `${dateTime(b.end_at)} · ${b.return_branch_name}`],
    ['Rental total', money(b.total_amount, b.currency)], ['Security deposit', money(b.deposit_amount, b.currency)],
    ...(Number(b.extra_charges) > 0 ? [['Return charges', money(b.extra_charges, b.currency)] as [string, string]] : []),
    ['Paid', money(b.amount_paid, b.currency)], ['Balance due', money(b.balance_due, b.currency)],
    ...(Number(b.deposit_due) > 0 ? [['of which deposit', money(b.deposit_due, b.currency)] as [string, string]] : []),
  ]
  return (
    <>
      <Link to={`${base}/account/bookings`} className="inline-flex items-center gap-2 text-sm font-medium text-muted hover:text-strong"><ArrowLeft size={15} />My bookings</Link>
      <PageHeader eyebrow={b.reference} title={b.vehicle_name} description={<Badge status={b.status} />}
                  actions={<>
                    {PAYABLE.includes(b.status) && <button type="button" className="btn-primary" disabled={pay.isPending} onClick={() => pay.mutate(b.id)}>Pay now</button>}
                    {CANCELLABLE.includes(b.status) && <button type="button" className="btn-secondary !text-red-600" onClick={() => askCancel(b)}>Cancel reservation</button>}
                  </>} />
      {b.status === 'awaiting_payment' && b.hold_expires_at && <Alert tone="warning">This vehicle is held for you until {dateTime(b.hold_expires_at)}. Pay before then, online or at our office, to keep it.</Alert>}
      {b.cancel_reason && <Alert tone="info" title="Cancelled">{b.cancel_reason}</Alert>}
      <Card title="Trip and payment" flush>
        <dl className="divide-y divide-line text-sm">{facts.map(([k, v]) => <div key={k} className="flex flex-wrap justify-between gap-2 px-5 py-3"><dt className="text-muted">{k}</dt><dd className="tabular font-semibold text-strong">{v}</dd></div>)}</dl>
      </Card>
      {RETURNED.includes(b.status) && <Card title="Security deposit"><MyDeposit reservationId={b.id} /></Card>}
      {RETURNED.includes(b.status) && <BookingReview reservationId={b.id} />}
      <Agreements reservation={b.reference} />
      {!!b.history.length && (
        <Card title="Timeline">
          <ol className="space-y-4 border-l border-line pl-5">
            {b.history.map((h, i) => (
              <li key={i} className="relative text-sm">
                <span className="absolute -left-[25px] top-1.5 size-2.5 rounded-full" style={{ background: 'var(--accent)' }} />
                <p className="font-semibold text-strong">{words(h.to_status)}</p>
                <p className="text-xs text-muted">{dateTime(h.created_at)}{h.note && ` · ${h.note}`}</p>
              </li>
            ))}
          </ol>
        </Card>
      )}
    </>
  )
}
