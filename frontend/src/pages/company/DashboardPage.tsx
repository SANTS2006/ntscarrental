import { useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ArrowDownRight, ArrowUpRight, Banknote, CalendarDays, Car, Gauge, Receipt, Smartphone, Users, Wallet } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { NoteList, useVisitNote, type Note } from '../../lib/NotificationBell'
import { BarList, Donut } from '../../ui/charts'
import { date, money, words } from '../../ui/format'
import { Alert, Badge, Card, Field, PageHeader, Stat, StatGrid, Tabs } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'
import { DataTable } from '../../ui/table'
import type { Booking } from '../shared/types'

interface Shift { id: string; opening_balance: string; cash_received: string; adjustments_in: string; adjustments_out: string; cash_refunds: string; expected_cash: string }
interface Cashier {
  kind: 'cashier'; transactions_today: number; cash_collected_today: string; mobile_money_today: string; successful: number; pending: number; failed: number
  reservations_created_today: number; walk_in_customers_today: number; receipts_today: number; outstanding_on_my_bookings: string
  recent: { reference: string; reservation: string; amount: string; method: string; status: string }[]; shift: Shift | null
}
interface Operations {
  kind: 'operations'; currency: string
  vehicles: { total: number; available: number; rented: number; maintenance: number; reserved: number }
  customers: { total: number; new: number }
  reservations: { total: number; today: number; upcoming: number; active: number; completed: number; cancelled: number }
  money: { revenue: string; expenses: string; net_operating: string; maintenance_expenses: string; outstanding: string; deposits_held: string; cash_collected: string; mobile_money_collected: string }
  utilisation_percent: string; staff_total: number; branch_total: number
  branches: { branch: string; reservations: number; revenue: string; expenses: string; net: string }[]
  staff: { name: string; reservations: number }[]; cashiers: { name: string; payments: number; amount: string }[]
  vehicle_profitability: { vehicle: string; vehicle_name: string; profit: string }[]
}
interface Finance {
  kind: 'finance'; currency: string; total_collections: string; rental_revenue: string; refunds: string; deposit_refunds: string; deposits_held: string
  outstanding: string; operating_expenses: string; net_operating: string
  collections_by_method: { method: string; amount: string; count: number }[]; expenses_by_category: { category: string; amount: string }[]
}
type Data = Cashier | Operations | Finance

function ShiftBox({ shift, done }: { shift: Shift | null; done: () => void }) {
  const { ask, toast } = useFeedback()
  const [amount, setAmount] = useState('')
  const [notes, setNotes] = useState('')
  const onError = (e: unknown) => toast(errorText(e), 'error')
  const open = useMutation({ mutationFn: () => api('/shifts/', { method: 'POST', json: { opening_balance: amount } }), onSuccess: () => { setAmount(''); toast('Shift opened.'); done() }, onError })
  const close = useMutation({ mutationFn: () => api<{ variance: string }>(`/shifts/${shift!.id}/close/`, { method: 'POST', json: { actual_cash: amount, notes } }), onSuccess: (r) => { setAmount(''); setNotes(''); toast(`Shift closed. Variance: ${r.variance}`); done() }, onError })
  const submit = async () => {
    if (!shift) return open.mutate()
    if (await ask({ title: 'Close this shift?', body: `You are declaring ${amount} counted.`, confirmLabel: 'Close shift' })) close.mutate()
  }
  const parts: [string, string][] = shift ? [['Opening', shift.opening_balance], ['Received', shift.cash_received], ['Added', shift.adjustments_in], ['Removed', shift.adjustments_out], ['Refunds', shift.cash_refunds], ['Expected in drawer', shift.expected_cash]] : []
  return (
    <Card title="Cash shift" actions={<Badge tone={shift ? 'green' : 'grey'}>{shift ? 'Open' : 'Closed'}</Badge>}>
      {shift ? (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">{parts.map(([k, v]) => <div key={k} className="rounded-xl bg-mist p-3"><dt className="eyebrow">{k}</dt><dd className="tabular mt-1 font-semibold">{money(v)}</dd></div>)}</dl>
      ) : <p className="text-sm text-muted">No open shift. Open one before taking cash.</p>}
      <form onSubmit={(e) => { e.preventDefault(); submit() }} className="mt-4 flex flex-wrap items-end gap-3">
        <Field label={shift ? 'Counted cash' : 'Opening balance'} inputMode="decimal" placeholder="0.00" value={amount} onChange={(e) => setAmount(e.target.value)} />
        {shift && <Field className="min-w-56 flex-1" label="Notes" placeholder="Explain any difference" value={notes} onChange={(e) => setNotes(e.target.value)} />}
        <button className="btn-primary" disabled={!amount || open.isPending || close.isPending}>{shift ? 'Close shift' : 'Open shift'}</button>
      </form>
    </Card>
  )
}

function RecentBookings() {
  const q = useQuery({ queryKey: ['bookings', 'recent'], queryFn: () => api<{ results: Booking[] }>('/reservations/') })
  return (
    <Card title="Recent bookings" actions={<Link to="/company/bookings" className="link text-sm">All bookings</Link>} flush>
      <DataTable caption="Most recent bookings" rows={q.data?.results.slice(0, 6)} loading={q.isLoading} rowKey={(b) => b.id} empty={{ title: 'No bookings yet' }}
        columns={[
          { header: 'Booking', cell: (b) => <span><span className="font-semibold text-strong">{b.reference}</span><span className="block text-xs text-muted">{b.customer_name}</span></span> },
          { header: 'Vehicle', cell: (b) => b.vehicle_name },
          { header: 'Pickup', cell: (b) => date(b.start_at) },
          { header: 'Total', cell: (b) => money(b.total_amount, b.currency), align: 'right' },
          { header: 'Status', cell: (b) => <Badge status={b.status} /> },
        ]} />
    </Card>
  )
}

function Activity() {
  const q = useQuery({ queryKey: ['notes'], queryFn: () => api<{ results: Note[] }>('/notifications/') })
  const { visit } = useVisitNote()
  return (
    <Card title="Activity" actions={<Link to="/company/notifications" className="link text-sm">All</Link>} flush>
      <div className="max-h-[26rem] overflow-y-auto"><NoteList notes={q.data?.results.slice(0, 8)} onOpen={visit} /></div>
    </Card>
  )
}

export function DashboardPage() {
  const qc = useQueryClient()
  const { user } = useAuth()
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [view, setView] = useState<'' | 'finance'>('')
  const params = new URLSearchParams()
  if (from) params.set('from', from)
  if (to) params.set('to', to)
  if (view) params.set('view', view)
  const q = useQuery({ queryKey: ['dashboard', from, to, view], queryFn: () => api<Data>(`/dashboard/?${params}`), retry: false, refetchInterval: 60_000 })
  const canBookings = !!user?.permissions.includes('reservations.view')
  const hello = `Hello, ${user?.full_name.split(' ')[0] ?? ''}`
  if (q.isLoading) return <Loader variant="page" />
  if (!q.data) return <Alert tone="error">{errorText(q.error)}</Alert>
  const d = q.data

  if (d.kind === 'cashier') {
    return (
      <div className="space-y-5">
        <PageHeader eyebrow="Cashier" title="My day" description={hello} actions={<Link to="/company/payments" className="btn-primary">Take a payment</Link>} />
        <ShiftBox shift={d.shift} done={() => qc.invalidateQueries({ queryKey: ['dashboard'] })} />
        <StatGrid>
          <Stat tone="dark" label="Cash collected" value={money(d.cash_collected_today)} icon={<Banknote size={18} />} />
          <Stat label="Mobile money" value={money(d.mobile_money_today)} icon={<Smartphone size={18} />} />
          <Stat label="Transactions" value={d.transactions_today} hint={`${d.successful} succeeded · ${d.pending} pending · ${d.failed} failed`} />
          <Stat label="Receipts" value={d.receipts_today} icon={<Receipt size={18} />} />
          <Stat label="Reservations created" value={d.reservations_created_today} />
          <Stat label="Walk-in customers" value={d.walk_in_customers_today} />
          <Stat label="Outstanding on my bookings" value={money(d.outstanding_on_my_bookings)} />
        </StatGrid>
        <Card title="My recent payments" flush>
          <DataTable caption="Recent payments" rows={d.recent} rowKey={(r) => r.reference} empty={{ title: 'No payments yet' }}
            columns={[
              { header: 'Reference', cell: (r) => r.reference }, { header: 'Booking', cell: (r) => r.reservation }, { header: 'Method', cell: (r) => words(r.method) },
              { header: 'Amount', cell: (r) => money(r.amount), align: 'right' }, { header: 'Status', cell: (r) => <Badge status={r.status} /> },
            ]} />
        </Card>
      </div>
    )
  }

  const toolbar = (
    <div className="flex flex-wrap items-end gap-3">
      <Tabs label="Dashboard view" value={view} onChange={setView} items={[{ value: '', label: 'Overview' }, { value: 'finance', label: 'Finance' }]} />
      <Field label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
      <Field label="To" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
      {(from || to) && <button type="button" className="btn-ghost" onClick={() => { setFrom(''); setTo('') }}>Reset</button>}
    </div>
  )
  const frame = (children: ReactNode) => (
    <div className="space-y-5">
      <PageHeader eyebrow={hello} title="Dashboard" description={`Amounts in ${d.currency}.`} actions={<Link to="/company/reports" className="btn-secondary">Open reports</Link>} />
      {toolbar}
      {children}
    </div>
  )

  if (d.kind === 'finance') {
    return frame(
      <>
        <StatGrid>
          <Stat tone="dark" label="Total collections" value={money(d.total_collections)} icon={<Wallet size={18} />} />
          <Stat label="Rental revenue" value={money(d.rental_revenue)} icon={<ArrowUpRight size={18} />} />
          <Stat label="Operating expenses" value={money(d.operating_expenses)} icon={<ArrowDownRight size={18} />} />
          <Stat label="Net operating" value={money(d.net_operating)} />
          <Stat label="Outstanding" value={money(d.outstanding)} />
          <Stat label="Refunds" value={money(d.refunds)} />
          <Stat label="Deposits held" value={money(d.deposits_held)} hint="Not income" />
          <Stat label="Deposit refunds" value={money(d.deposit_refunds)} />
        </StatGrid>
        <div className="grid gap-5 lg:grid-cols-2">
          <Card title="Collections by method"><BarList rows={d.collections_by_method.map((r) => ({ label: words(r.method), note: `${r.count} payments`, value: r.amount }))} /></Card>
          <Card title="Expenses by category"><BarList rows={d.expenses_by_category.map((r) => ({ label: words(r.category), value: r.amount }))} /></Card>
        </div>
      </>,
    )
  }

  const v = d.vehicles
  const other = Math.max(0, v.total - v.available - v.rented - v.reserved - v.maintenance)
  return frame(
    <>
      <StatGrid>
        <Stat tone="dark" label="Revenue" value={money(d.money.revenue)} hint="Includes deposit recoveries" icon={<ArrowUpRight size={18} />} />
        <Stat label="Net operating" value={money(d.money.net_operating)} hint={`Expenses ${money(d.money.expenses)}`} icon={<Wallet size={18} />} />
        <Stat label="Active rentals" value={d.reservations.active} hint={`${d.reservations.upcoming} upcoming`} icon={<CalendarDays size={18} />} />
        <Stat label="Fleet utilisation" value={`${d.utilisation_percent}%`} hint={`${v.available} of ${v.total} vehicles available`} icon={<Gauge size={18} />} />
        <Stat label="Outstanding" value={money(d.money.outstanding)} />
        <Stat label="Deposits held" value={money(d.money.deposits_held)} hint="Not income" />
        <Stat label="Bookings" value={d.reservations.total} hint={`${d.reservations.today} today · ${d.reservations.cancelled} cancelled`} icon={<Car size={18} />} />
        <Stat label="Customers" value={d.customers.total} hint={`${d.customers.new} new`} icon={<Users size={18} />} />
      </StatGrid>
      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Vehicle availability">
          <Donut caption="vehicles" segments={[
            { label: 'Rented', value: v.rented }, { label: 'Available', value: v.available }, { label: 'In maintenance', value: v.maintenance },
            { label: 'Reserved', value: v.reserved }, ...(other ? [{ label: 'Other', value: other }] : []),
          ]} />
        </Card>
        <Card title="Revenue by branch" className="lg:col-span-2"><BarList currency={d.currency} rows={d.branches.map((b) => ({ label: b.branch, note: `${b.reservations} bookings · net ${money(b.net)}`, value: b.revenue }))} /></Card>
      </div>
      {canBookings && <div className="grid items-start gap-5 xl:grid-cols-3"><div className="xl:col-span-2"><RecentBookings /></div><Activity /></div>}
      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Most profitable vehicles"><BarList rows={d.vehicle_profitability.map((x) => ({ label: x.vehicle_name, value: x.profit }))} /></Card>
        <Card title="Cashier collections"><BarList rows={d.cashiers.map((c) => ({ label: c.name, note: `${c.payments} payments`, value: c.amount }))} /></Card>
        <Card title="Bookings by staff member"><BarList rows={d.staff.map((s) => ({ label: s.name, value: s.reservations }))} /></Card>
      </div>
      <p className="text-xs text-muted">Cash collected {money(d.money.cash_collected, d.currency)} · Mobile money {money(d.money.mobile_money_collected, d.currency)} · Maintenance cost {money(d.money.maintenance_expenses, d.currency)} · {d.staff_total} staff · {d.branch_total} branches</p>
    </>,
  )
}
