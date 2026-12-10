import { useDeferredValue, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, Landmark } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { date, money, words } from '../../ui/format'
import { Alert, Badge, Card, PageHeader, SearchBox, Stat, StatGrid } from '../../ui/kit'
import { usePage } from '../../ui/lists'
import { DataTable } from '../../ui/table'
import { useFeedback } from '../../ui/feedback'

interface Withdrawal {
  id: string; reference: string; currency: string; amount: string; balance_before: string; balance_after: string
  method: string; destination: string; external_reference: string; purpose: string; status: string
  made_by_name: string; reversed_by_name: string; reversed_at: string | null; reversal_reason: string; created_at: string
}
interface Balance { currency: string; total_paid?: string; refunded?: string; received?: string; withdrawn: string; available: string }
const METHODS = ['bank', 'mobile_money', 'cash', 'other']

/** A company's own withdrawals, or (platform) the platform administrator's withdrawals of subscription money. */
export function WithdrawalsPage({ platform = false }: { platform?: boolean }) {
  const { user } = useAuth()
  const base = platform ? '/platform/withdrawals' : '/withdrawals'
  const allowed = platform ? user?.role === 'platform_admin' : !!user?.permissions.includes('withdrawals.manage')
  const { ask, toast } = useFeedback()
  const qc = useQueryClient()
  const [term, setTerm] = useState('')
  const [status, setStatus] = useState('')
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  const search = useDeferredValue(term.trim())
  if (search) params.set('search', search)
  const bal = useQuery({ queryKey: ['wd-balance', platform], queryFn: () => api<Balance>(`${base}/balance/`), enabled: allowed })
  const q = usePage<Withdrawal>(['withdrawals', platform], `${base}/?${params}`)
  const refresh = () => { qc.invalidateQueries({ queryKey: ['withdrawals'] }); qc.invalidateQueries({ queryKey: ['wd-balance', platform] }) }
  const onError = (e: unknown) => toast(errorText(e), 'error')
  const make = useMutation({
    mutationFn: (v: Record<string, string>) => api(`${base}/`, { method: 'POST', headers: { 'Idempotency-Key': crypto.randomUUID() }, json: v }),
    onSuccess: () => { toast('Withdrawal recorded.'); refresh() }, onError,
  })
  const reverse = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => api(`${base}/${id}/reverse/`, { method: 'POST', json: { reason } }),
    onSuccess: () => { toast('Withdrawal reversed. The money is available again.'); refresh() }, onError,
  })
  const withdraw = async () => {
    const b = bal.data
    const v = await ask({
      title: 'Withdraw money', body: `Available: ${money(b?.available, b?.currency)}. This records a payout you made outside the system; nothing is sent from here.`, confirmLabel: 'Record withdrawal',
      fields: [
        { name: 'amount', label: `Amount (${b?.currency ?? ''})`, type: 'number', required: true },
        { name: 'method', label: 'Paid out by', type: 'select', required: true, options: METHODS.map((m) => [m, words(m)] as [string, string]) },
        { name: 'destination', label: 'Account, phone number or who received it', required: true },
        { name: 'reference', label: 'Bank or mobile money transaction number' },
        { name: 'purpose', label: 'Purpose', type: 'textarea' },
      ],
    })
    if (v) make.mutate(v)
  }
  const undo = async (w: Withdrawal) => {
    const v = await ask({ title: `Reverse ${w.reference}?`, body: `${money(w.amount, w.currency)} becomes available again. The record stays.`, danger: true, confirmLabel: 'Reverse', fields: [{ name: 'reason', label: 'Reason', type: 'textarea', required: true }] })
    if (v) reverse.mutate({ id: w.id, reason: v.reason })
  }
  if (!allowed) return <Alert tone="error">You do not have permission to manage withdrawals.</Alert>
  const b = bal.data
  return (
    <>
      <PageHeader title="Withdrawals" description={platform ? "Take out the subscription money companies have paid the platform. This never includes a company's own money. Every withdrawal is recorded and cannot be deleted." : "Take out money customers have paid to the system. Every withdrawal is recorded and cannot be deleted."}
                  actions={<button type="button" className="btn-primary" disabled={!b || Number(b.available) <= 0} onClick={withdraw}><ArrowUpRight size={16} />Withdraw</button>} />
      {bal.isError && <Alert tone="error">{errorText(bal.error)}</Alert>}
      {b && (
        <div className="mb-5">
          <StatGrid>
            <Stat label="Available" value={money(b.available, b.currency)} tone="dark" icon={<Landmark size={18} />} />
            {platform
              ? <Stat label="Subscription payments received" value={money(b.received, b.currency)} hint="Paid by companies for their plans" />
              : <Stat label="Rental money received" value={money(b.total_paid, b.currency)} hint="Security deposits are held for customers and not included" />}
            {!platform && <Stat label="Refunded" value={money(b.refunded, b.currency)} />}
            <Stat label="Withdrawn" value={money(b.withdrawn, b.currency)} />
          </StatGrid>
        </div>
      )}
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox label="Search withdrawals" placeholder="Reference, destination or purpose" value={term} onChange={setTerm} />
        <select aria-label="Filter by status" className="input !mt-0 !w-auto" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option><option value="completed">Completed</option><option value="reversed">Reversed</option></select>
      </div>
      <Card flush>
        {q.isError && <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>}
        <DataTable caption="Withdrawals" rows={q.rows} loading={q.isLoading} rowKey={(w) => w.id} empty={{ title: 'No withdrawals yet', icon: <Landmark size={20} /> }}
          columns={[
            { header: 'Reference', cell: (w) => <span><span className="font-semibold text-strong">{w.reference}</span><span className="block text-xs text-muted">{date(w.created_at)} · {w.made_by_name}</span></span> },
            { header: 'Paid to', cell: (w) => <span>{words(w.method)} · {w.destination}{w.external_reference && <span className="block text-xs text-muted">Ref {w.external_reference}</span>}{w.purpose && <span className="block text-xs text-muted">{w.purpose}</span>}</span> },
            { header: 'Amount', align: 'right', cell: (w) => <span><b className="tabular">{money(w.amount, w.currency)}</b><span className="block text-xs text-muted">Left {money(w.balance_after, w.currency)}</span></span> },
            { header: 'Status', cell: (w) => <span><Badge status={w.status} />{w.status === 'reversed' && <span className="block text-xs text-muted">{w.reversal_reason} · {w.reversed_by_name}</span>}</span> },
            { header: '', align: 'right', cell: (w) => w.status === 'completed' && <button type="button" className="btn-ghost btn-sm" onClick={() => undo(w)}>Reverse</button> },
          ]} />
      </Card>
    </>
  )
}

export const PlatformWithdrawalsPage = () => <WithdrawalsPage platform />
