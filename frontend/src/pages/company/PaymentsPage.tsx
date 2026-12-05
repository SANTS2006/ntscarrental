import { useRef, useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Banknote, CreditCard } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { date, money, words } from '../../ui/format'
import { Alert, Badge, Card, Field, PageHeader, Pager, SearchBox, Select } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { DataTable } from '../../ui/table'

interface Payment { refunded_amount: string; id: string; reference: string; reservation_reference: string; method: string; is_gateway: boolean; status: string; currency: string; amount: string; created_at: string; receipt_id: string | null }
interface Resv { id: string; reference: string; customer_name: string; vehicle_name: string; status: string; currency: string; total_amount: string; deposit_amount: string; amount_paid: string }

const STATUSES = ['pending', 'succeeded', 'failed', 'cancelled', 'refunded']
const METHODS = ['cash', 'mobile_money', 'mobile_money_office', 'other']

const schema = z.object({ amount: z.string().regex(/^\d+(\.\d{1,2})?$/, 'Enter an amount like 100.00'), method: z.enum(['cash', 'mobile_money_office', 'other']), reference: z.string().optional(), notes: z.string().optional() })
type Values = z.infer<typeof schema>

function RecordPayment({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [term, setTerm] = useState('')
  const [picked, setPicked] = useState<Resv | null>(null)
  const idem = useRef(crypto.randomUUID()) // one key per picked reservation: a double-click cannot record twice
  const found = useQuery({ queryKey: ['resv-search', term], enabled: term.length >= 3, queryFn: () => api<{ results: Resv[] }>(`/reservations/?q=${encodeURIComponent(term)}`) })
  const f = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { method: 'cash' } })
  const e = f.formState.errors
  const record = useMutation({
    mutationFn: (v: Values) => api('/payments/record/', { method: 'POST', headers: { 'Idempotency-Key': idem.current }, json: { ...v, reservation: picked?.id } }),
    onSuccess: () => {
      toast('Payment recorded and receipt issued.')
      for (const key of ['payments', 'dashboard', 'bookings']) qc.invalidateQueries({ queryKey: [key] })
      onClose()
    },
    onError: (x) => toast(errorText(x), 'error'),
  })
  return (
    <Modal wide title="Record an office payment" description="Cash or mobile money received at your counter." onClose={onClose}>
      {!picked ? (
        <>
          <Field label="Find the reservation" placeholder="Reference, customer name or email" value={term} onChange={(ev) => setTerm(ev.target.value)} hint="Type at least three characters." />
          <ul className="mt-2 divide-y divide-line">
            {found.data?.results.slice(0, 8).map((r) => (
              <li key={r.id}>
                <button type="button" onClick={() => { idem.current = crypto.randomUUID(); setPicked(r) }} className="flex w-full flex-wrap items-center justify-between gap-2 py-2.5 text-left text-sm hover:underline">
                  <span><b>{r.reference}</b> · {r.customer_name} · {r.vehicle_name}</span><Badge status={r.status} />
                </button>
              </li>
            ))}
          </ul>
          {found.data?.results.length === 0 && <p className="text-sm text-muted">No reservation matches.</p>}
        </>
      ) : (
        <form noValidate onSubmit={f.handleSubmit((v) => record.mutate(v))} className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <Alert tone="info" title={`${picked.reference} for ${picked.customer_name}`}>
              Rental {money(picked.total_amount, picked.currency)} + deposit {money(picked.deposit_amount, picked.currency)}, paid so far {money(picked.amount_paid, picked.currency)}. The server allocates the payment and rejects overpayments.{' '}
              <button type="button" className="link" onClick={() => setPicked(null)}>Choose another</button>
            </Alert>
          </div>
          <Field label={`Amount (${picked.currency})`} required inputMode="decimal" placeholder="100.00" error={e.amount?.message} {...f.register('amount')} />
          <Select label="Method" {...f.register('method')}><option value="cash">Cash</option><option value="mobile_money_office">Mobile money at the office</option><option value="other">Other</option></Select>
          <Field label="Reference or receipt number" placeholder="Optional" {...f.register('reference')} />
          <Field label="Notes" placeholder="Optional" {...f.register('notes')} />
          <button disabled={record.isPending} className="btn-primary sm:col-span-2">{record.isPending ? 'Recording…' : 'Record payment'}</button>
        </form>
      )}
    </Modal>
  )
}

export function PaymentsPage() {
  const { user } = useAuth()
  const canRecord = !!user?.permissions.includes('payments.record')
  const canRefund = canRecord || !!user?.permissions.includes('refunds.manage')
  const { ask, toast } = useFeedback()
  const [adding, setAdding] = useState(false)
  const [status, setStatus] = useState('')
  const [method, setMethod] = useState('')
  const [term, setTerm] = useState('')
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  if (method) params.set('method', method)
  const q = usePage<Payment>(['payments'], `/payments/?${params}`)
  // The API has no text search for payments, so this narrows the page on screen only.
  const needle = term.toLowerCase()
  const rows = q.rows?.filter((p) => `${p.reference} ${p.reservation_reference}`.toLowerCase().includes(needle))
  const refund = useMutation({
    mutationFn: ({ p, amount, reason }: { p: Payment; amount: string; reason: string }) => api('/refunds/', { method: 'POST', headers: { 'Idempotency-Key': crypto.randomUUID() }, json: { payment: p.id, amount, reason } }),
    onSuccess: () => toast('Refund requested. It must be approved under Refunds.'), onError: (x) => toast(errorText(x), 'error'),
  })
  const askRefund = async (p: Payment) => {
    const v = await ask({
      title: `Refund from ${p.reference}`, body: `Payment of ${money(p.amount, p.currency)}. The refund still needs approval.`, confirmLabel: 'Request refund', danger: true,
      fields: [{ name: 'amount', label: `Amount (${p.currency})`, type: 'number', required: true }, { name: 'reason', label: 'Reason', type: 'textarea', required: true }],
    })
    if (v) refund.mutate({ p, amount: v.amount, reason: v.reason })
  }
  return (
    <>
      <PageHeader title="Payments" description="Money received online and at the counter."
                  actions={canRecord && <button type="button" className="btn-primary" onClick={() => setAdding(true)}><Banknote size={16} />Record payment</button>} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox label="Search this page" placeholder="Search this page by reference" value={term} onChange={setTerm} />
        <select aria-label="Filter by status" className="input !mt-0 !w-auto" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{STATUSES.map((s) => <option key={s} value={s}>{words(s)}</option>)}</select>
        <select aria-label="Filter by method" className="input !mt-0 !w-auto" value={method} onChange={(e) => setMethod(e.target.value)}><option value="">All methods</option>{METHODS.map((s) => <option key={s} value={s}>{words(s)}</option>)}</select>
      </div>
      <Card flush>
        {q.isError && <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>}
        <DataTable caption="Payments" rows={rows} loading={q.isLoading} rowKey={(p) => p.id} empty={{ title: 'No payments found', icon: <CreditCard size={20} /> }}
          columns={[
            { header: 'Reference', cell: (p) => <span><span className="font-semibold text-strong">{p.reference}</span><span className="block text-xs text-muted">{date(p.created_at)}</span></span> },
            { header: 'Booking', cell: (p) => p.reservation_reference },
            { header: 'Method', cell: (p) => <>{words(p.method)}{p.is_gateway && <span className="text-xs text-muted"> · online</span>}</> },
            { header: 'Amount', align: 'right', cell: (p) => <span><b className="tabular">{money(p.amount, p.currency)}</b>{Number(p.refunded_amount) > 0 && <span className="block text-xs text-red-600">Refunded {money(p.refunded_amount, p.currency)}</span>}</span> },
            { header: 'Status', cell: (p) => <Badge status={p.status} /> },
            { header: '', align: 'right', cell: (p) => (
              <span className="flex justify-end gap-2">
                {canRefund && p.status === 'succeeded' && <button type="button" className="btn-ghost btn-sm" onClick={() => askRefund(p)}>Refund</button>}
                {p.receipt_id && <Link className="btn-secondary btn-sm" to={`/receipts/${p.receipt_id}`}>Receipt</Link>}
              </span>
            ) },
          ]} />
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
      {adding && <RecordPayment onClose={() => setAdding(false)} />}
    </>
  )
}
