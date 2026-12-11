// A company administrator's plan, what it uses of it and its invoices. Paying happens on Monime's own page;
// the plan changes only when the server has verified the payment, never because the browser came back.
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { CreditCard, Receipt } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Seo } from '../../lib/site'
import { date, money, words } from '../../ui/format'
import { Alert, Badge, Card, PageHeader } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { DataTable } from '../../ui/table'
import { useFeedback } from '../../ui/feedback'
import { INVOICE_TONE, INVOICE_WORDS, type Invoice } from '../shared/billing'

interface Plan { id: string; name: string; code: string; billing_period: string; price: string; currency: string; price_now?: string; credit?: string; switch_after?: string | null; max_vehicles: number | null; max_branches: number | null; max_staff: number | null; storage_mb: number | null }
interface Subscription {
  plan: Plan | null; state: 'none' | 'free' | 'paid' | 'unpaid'; paid_through: string | null; online_payments: boolean
  usage: { vehicles: number; branches: number; staff: number; storage_bytes: number }
  limits: { vehicles: number | null; branches: number | null; staff: number | null; storage_mb: number | null }
  plans: Plan[]; invoices: Invoice[]
}

const upTo = (n: number | null) => (n === null ? 'Unlimited' : String(n))

function Meter({ label, used, limit, unit = '' }: { label: string; used: number; limit: number | null; unit?: string }) {
  const full = limit !== null && used >= limit
  return (
    <div>
      <div className="flex justify-between gap-3 text-sm"><span className="text-soft">{label}</span><span className="tabular font-semibold text-strong">{used}{unit} of {limit === null ? 'unlimited' : `${limit}${unit}`}</span></div>
      {limit !== null && (
        <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-hover" role="presentation">
          <div className={`h-full rounded-full ${full ? 'bg-amber-500' : 'bg-signal-600'}`} style={{ width: `${Math.min(100, limit ? (used / limit) * 100 : 100)}%` }} />
        </div>
      )}
    </div>
  )
}

export function BillingPage() {
  const { user } = useAuth()
  const { toast } = useFeedback()
  const [params] = useSearchParams()
  const returned = params.get('checkout')
  const isAdmin = user?.role === 'company_admin'
  const q = useQuery({
    queryKey: ['subscription'], queryFn: () => api<Subscription>('/company/subscription/'), enabled: isAdmin,
    // After returning from the payment page, keep checking until the server has confirmed it.
    refetchInterval: (query) => (returned === 'returned' && query.state.data?.invoices.some((i) => i.status === 'open') ? 10_000 : false),
  })
  const pay = useMutation({
    mutationFn: (plan: string) => api<{ redirect_url: string }>('/company/subscription/checkout/', { method: 'POST', json: { plan } }),
    onSuccess: ({ redirect_url }) => {
      if (redirect_url.startsWith('https://')) window.location.assign(redirect_url)
      else toast('The payment page address was not valid.', 'error')
    },
    onError: (e) => toast(errorText(e), 'error'),
  })
  if (!isAdmin) return <Alert tone="warning">Only company administrators can see billing.</Alert>
  if (q.isError) return <Alert tone="error">{errorText(q.error)}</Alert>
  if (!q.data) return <Loader variant="page" />
  const s = q.data
  return (
    <div className="space-y-5">
      <Seo title="Plan and billing" noindex />
      <PageHeader title="Plan and billing" description="What your company pays for the platform." />
      {returned === 'returned' && <Alert tone="info">We are checking your payment with Monime. This page updates when it is confirmed.</Alert>}
      {returned === 'cancelled' && <Alert tone="warning">The payment was not completed.</Alert>}
      <Card title={s.plan ? `${s.plan.name} plan` : 'No plan'}
            description={s.state === 'paid' ? `Paid until ${date(s.paid_through)}` : s.state === 'free' ? 'Nothing to pay' : s.state === 'unpaid' ? (s.paid_through ? `Payment overdue since ${date(s.paid_through)}` : 'Not paid yet') : 'No limits apply'}
            actions={s.state === 'unpaid' ? <Badge tone="amber">Payment due</Badge> : s.state === 'paid' ? <Badge tone="green">Paid</Badge> : undefined}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Meter label="Vehicles" used={s.usage.vehicles} limit={s.limits.vehicles} />
          <Meter label="Branches" used={s.usage.branches} limit={s.limits.branches} />
          <Meter label="Staff accounts" used={s.usage.staff} limit={s.limits.staff} />
          <Meter label="File storage" used={Math.ceil(s.usage.storage_bytes / 1048576)} limit={s.limits.storage_mb} unit=" MB" />
        </div>
      </Card>
      <Card title="Buy or renew a plan" description="Renewing adds time after what you have paid. Changing plan starts today; unused time is not credited.">
        {!s.online_payments && <Alert tone="info">Online payment is not set up yet. Contact the platform to pay another way.</Alert>}
        {!s.plans.length ? <p className="text-sm text-muted">No plans can be bought online. Contact the platform.</p> : (
          <ul className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {s.plans.map((p) => (
              <li key={p.id} className="flex flex-col rounded-xl border border-line p-4">
                <p className="font-semibold text-strong">{p.name}{s.plan?.id === p.id && <span className="ml-2 text-xs text-muted">current</span>}</p>
                <p className="display tabular mt-1 text-xl text-strong">{money(p.price, p.currency)}<span className="text-xs font-normal text-muted"> / {p.billing_period === 'annual' ? 'year' : 'month'}</span></p>
                {p.credit && Number(p.credit) > 0 && <p className="text-xs text-muted">{p.switch_after ? `Starts ${p.switch_after}: your paid time is worth more.` : `Pay ${money(p.price_now, p.currency)} now after a ${money(p.credit, p.currency)} credit for your unused time.`}</p>}
                <p className="mt-2 text-xs text-muted">Vehicles: {upTo(p.max_vehicles)} · Branches: {upTo(p.max_branches)} · Staff: {upTo(p.max_staff)}</p>
                <button type="button" className="btn-primary btn-sm mt-4" disabled={!s.online_payments || pay.isPending} onClick={() => pay.mutate(p.code)}>
                  <CreditCard size={14} />{s.plan?.id === p.id ? 'Renew' : 'Choose'}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Invoices" flush>
        <DataTable caption="Subscription invoices" rows={s.invoices} rowKey={(i) => i.id} empty={{ title: 'No invoices yet', icon: <Receipt size={20} /> }}
          columns={[
            { header: 'Invoice', cell: (i) => <span><span className="font-semibold text-strong">{i.number}</span><span className="block text-xs text-muted">{date(i.created_at)}</span></span> },
            { header: 'Plan', cell: (i) => i.plan_name },
            { header: 'Covers', cell: (i) => (i.period_end ? `${date(i.period_start)} – ${date(i.period_end)}` : `${i.months} month${i.months > 1 ? 's' : ''}, due ${date(i.due_date)}`) },
            { header: 'Amount', align: 'right', cell: (i) => <b className="tabular">{money(i.amount, i.currency)}</b> },
            { header: 'Status', cell: (i) => <span><Badge tone={INVOICE_TONE[i.status]}>{INVOICE_WORDS[i.status]}</Badge>{i.method && <span className="block text-xs text-muted">{words(i.method)}</span>}</span> },
          ]} />
      </Card>
    </div>
  )
}
