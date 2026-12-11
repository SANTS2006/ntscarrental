import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, errorText } from '../../lib/api'
import { BarList, ColumnChart, Donut } from '../../ui/charts'
import { date, money } from '../../ui/format'
import { Alert, Card, Field, PageHeader, Stat, StatGrid } from '../../ui/kit'
import { Loader } from '../../ui/Loader'

interface Money { currency: string; value?: string; total?: string }
interface Analytics {
  companies: { total: number; active: number; trial: number; suspended: number; deleted: number; new_in_period: number }
  users: number
  subscriptions: { mrr: Money[]; arr: Money[]; trial_conversion_percent: number; by_plan: { plan: string; currency: string; subscribers: number; trial: number; revenue: string }[] }
  payments: { paid: number; open: number; void: number; success_rate_percent: number | null; revenue: Money[]; daily: { day: string; currency: string; total: string }[] }
  withdrawals: { count: number; total: string }
  attention: { near_limits: { company: string; limit: string; used: number; allowed: number }[]; upcoming_renewals: { company: string; plan: string; ends: string }[]; overdue: { company: string; since: string | null }[] }
  operations: { vehicles_total: number; reservations: { total: number; active: number; completed: number; cancelled: number } }
}
const RANGES: [string, string][] = [['today', 'Today'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['90d', 'Last 90 days'], ['year', 'This year'], ['custom', 'Custom range']]
const first = (m: Money[], k: 'value' | 'total' = 'value') => m.length ? m.map((x) => money(x[k], x.currency)).join(' · ') : '0'

export function AnalyticsPage() {
  const [range, setRange] = useState('30d')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const ready = range !== 'custom' || (from && to)
  const qs = new URLSearchParams({ range, ...(range === 'custom' ? { from, to } : {}) })
  const q = useQuery({ queryKey: ['analytics', qs.toString()], enabled: !!ready, queryFn: () => api<Analytics>(`/platform/analytics/?${qs}`) })
  const d = q.data
  return (
    <>
      <PageHeader title="Analytics" description="Counted from the database. Subscription money is what companies pay the platform, never a company's own rental money." />
      <div className="mb-5 flex flex-wrap items-end gap-3">
        <select aria-label="Period" className="input !mt-0 !w-auto" value={range} onChange={(e) => setRange(e.target.value)}>{RANGES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        {range === 'custom' && <><Field label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /><Field label="To" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></>}
      </div>
      {q.isLoading && ready && <Loader />}
      {q.isError && <Alert tone="error">{errorText(q.error)}</Alert>}
      {d && (
        <div className="space-y-5">
          <StatGrid>
            <Stat label="Companies" value={d.companies.total} hint={`${d.companies.new_in_period} new in this period`} />
            <Stat label="Active · trial · suspended" value={`${d.companies.active} · ${d.companies.trial} · ${d.companies.suspended}`} hint={`${d.companies.deleted} deleted`} />
            <Stat label="Monthly recurring revenue" value={first(d.subscriptions.mrr)} hint={`Yearly: ${first(d.subscriptions.arr)}`} tone="dark" />
            <Stat label="Subscription revenue" value={first(d.payments.revenue, 'total')} hint="Paid in this period" />
            <Stat label="Payments paid · open · void" value={`${d.payments.paid} · ${d.payments.open} · ${d.payments.void}`} hint={d.payments.success_rate_percent === null ? 'No payments yet' : `${d.payments.success_rate_percent}% settled as paid`} />
            <Stat label="Trial conversion" value={`${d.subscriptions.trial_conversion_percent}%`} hint="Companies that have paid" />
            <Stat label="Withdrawn by the platform" value={money(d.withdrawals.total)} hint={`${d.withdrawals.count} withdrawals`} />
            <Stat label="Users" value={d.users} hint={`${d.operations.vehicles_total} vehicles · ${d.operations.reservations.total} bookings`} />
          </StatGrid>
          <div className="grid gap-5 lg:grid-cols-2">
            <Card title="Revenue by day"><ColumnChart label="Revenue" rows={d.payments.daily.map((x) => ({ label: x.day.slice(5), value: x.total }))} /></Card>
            <Card title="Companies by status"><Donut caption="companies" segments={[{ label: 'Active', value: d.companies.active }, { label: 'Trial', value: d.companies.trial }, { label: 'Suspended', value: d.companies.suspended }]} /></Card>
            <Card title="Subscribers by plan"><BarList empty="No plans yet" rows={d.subscriptions.by_plan.map((p) => ({ label: p.plan, value: String(p.subscribers) }))} /></Card>
            <Card title="Revenue by plan"><BarList empty="No revenue in this period" rows={d.subscriptions.by_plan.filter((p) => Number(p.revenue) > 0).map((p) => ({ label: `${p.plan} (${p.currency})`, value: p.revenue }))} /></Card>
          </div>
          <div className="grid gap-5 lg:grid-cols-3">
            <Card title="Near a plan limit">{d.attention.near_limits.length ? <ul className="space-y-1.5 text-sm">{d.attention.near_limits.map((n, i) => <li key={i}><b>{n.company}</b>: {n.used} of {n.allowed} {n.limit}</li>)}</ul> : <p className="text-sm text-muted">No company is close to a limit.</p>}</Card>
            <Card title="Renewing in 14 days">{d.attention.upcoming_renewals.length ? <ul className="space-y-1.5 text-sm">{d.attention.upcoming_renewals.map((n, i) => <li key={i}><b>{n.company}</b> · {n.plan} · {date(n.ends)}</li>)}</ul> : <p className="text-sm text-muted">Nothing renews soon.</p>}</Card>
            <Card title="Suspended for non-payment">{d.attention.overdue.length ? <ul className="space-y-1.5 text-sm">{d.attention.overdue.map((n, i) => <li key={i}><b>{n.company}</b>{n.since && <> · since {date(n.since)}</>}</li>)}</ul> : <p className="text-sm text-muted">None.</p>}</Card>
          </div>
        </div>
      )}
    </>
  )
}
