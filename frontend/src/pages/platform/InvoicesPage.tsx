// Subscription invoices of all companies, and recording money received outside the app.
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Receipt } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { fetchAll } from '../../lib/paging'
import { date, money, words } from '../../ui/format'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { Alert, Badge, Card, Field, PageHeader, Pager, Select } from '../../ui/kit'
import { Modal, useFeedback } from '../../ui/feedback'
import { DataTable } from '../../ui/table'
import { INVOICE_TONE, INVOICE_WORDS, type Invoice } from '../shared/billing'

interface Named { id: string; name: string }

function NewInvoice({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const companies = useQuery({ queryKey: ['tenants', 'all'], queryFn: () => fetchAll<Named>('/platform/tenants/') })
  const plans = useQuery({ queryKey: ['plans', 'all'], queryFn: () => fetchAll<Named>('/platform/plans/') })
  const f = useForm({ defaultValues: { tenant: '', plan: '', months: '', amount: '', notes: '' } })
  const create = useMutation({
    // Empty length and amount are left to the server, which uses the plan's.
    mutationFn: (v: Record<string, string>) => api('/platform/invoices/', { method: 'POST', json: Object.fromEntries(Object.entries(v).filter(([, x]) => x !== '')) }),
    onSuccess: () => { toast('Invoice created.'); qc.invalidateQueries({ queryKey: ['invoices'] }); onClose() },
    onError: (e) => toast(errorText(e), 'error'),
  })
  return (
    <Modal wide title="New invoice" description="Replaces any invoice that company still has waiting for payment." onClose={onClose}>
      <form onSubmit={f.handleSubmit((v) => create.mutate(v))} className="grid gap-4 sm:grid-cols-2">
        <Select label="Company" required {...f.register('tenant')}><option value="">Select</option>{companies.data?.results.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>
        <Select label="Plan" required {...f.register('plan')}><option value="">Select</option>{plans.data?.results.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>
        <Field label="Months" type="number" min="1" max="60" hint="Empty: the plan's billing period." {...f.register('months')} />
        <Field label="Amount" type="number" step="0.01" min="0.01" hint="Empty: the plan's price." {...f.register('amount')} />
        <div className="sm:col-span-2"><Field label="Note" maxLength={300} {...f.register('notes')} /></div>
        <button disabled={create.isPending} className="btn-primary sm:col-span-2">{create.isPending ? 'Creating…' : 'Create invoice'}</button>
      </form>
    </Modal>
  )
}

export function InvoicesPage() {
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const [adding, setAdding] = useState(false)
  const [status, setStatus] = useState('')
  const q = usePage<Invoice>(['invoices'], `/platform/invoices/?status=${status}`)
  const act = useMutation({
    mutationFn: ({ id, action, body }: { id: string; action: string; body?: object }) => api(`/platform/invoices/${id}/${action}/`, { method: 'POST', json: body ?? {} }),
    onSuccess: () => { toast('Invoice updated.'); qc.invalidateQueries({ queryKey: ['invoices'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const record = async (i: Invoice) => {
    const v = await ask({
      title: `Record payment for ${i.number}`, body: `Only record money you have actually received: ${money(i.amount, i.currency)} from ${i.tenant_name}.`, confirmLabel: 'Record as paid',
      fields: [
        { name: 'method', label: 'Method', type: 'select', initial: 'bank_transfer', options: [['bank_transfer', 'Bank transfer'], ['cash', 'Cash'], ['mobile_money', 'Mobile money'], ['other', 'Other']] },
        { name: 'reference', label: 'Reference' },
      ],
    })
    if (v) act.mutate({ id: i.id, action: 'record-payment', body: v })
  }
  const cancel = async (i: Invoice) => {
    if (await ask({ title: `Cancel invoice ${i.number}?`, danger: true, confirmLabel: 'Cancel invoice' })) act.mutate({ id: i.id, action: 'void' })
  }
  return (
    <>
      <PageHeader title="Billing" description="What rental companies owe and have paid for their plans." actions={<button type="button" className="btn-primary" onClick={() => setAdding(true)}><Plus size={16} />New invoice</button>} />
      <div className="mb-4">
        <select aria-label="Filter by status" className="input !mt-0 !w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option><option value="open">Awaiting payment</option><option value="paid">Paid</option><option value="void">Cancelled</option>
        </select>
      </div>
      <Card flush>
        {q.isError && <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>}
        <DataTable caption="Subscription invoices" rows={q.rows} loading={q.isLoading} rowKey={(i) => i.id} empty={{ title: 'No invoices', icon: <Receipt size={20} /> }}
          columns={[
            { header: 'Invoice', cell: (i) => <span><span className="font-semibold text-strong">{i.number}</span><span className="block text-xs text-muted">{date(i.created_at)}</span></span> },
            { header: 'Company', cell: (i) => <span>{i.tenant_name}<span className="block text-xs text-muted">{i.plan_name}</span></span> },
            { header: 'Covers', cell: (i) => (i.period_end ? `${date(i.period_start)} – ${date(i.period_end)}` : `${i.months} month${i.months > 1 ? 's' : ''}, due ${date(i.due_date)}`) },
            { header: 'Amount', align: 'right', cell: (i) => <b className="tabular">{money(i.amount, i.currency)}</b> },
            { header: 'Status', cell: (i) => <span><Badge tone={INVOICE_TONE[i.status]}>{INVOICE_WORDS[i.status]}</Badge>{i.method && <span className="block text-xs text-muted">{words(i.method)} {i.external_reference}</span>}</span> },
            { header: '', align: 'right', cell: (i) => i.status === 'open' && (
              <span className="flex justify-end gap-2">
                <button type="button" className="btn-secondary btn-sm" onClick={() => record(i)}>Record payment</button>
                <button type="button" className="btn-ghost btn-sm" onClick={() => cancel(i)}>Cancel</button>
              </span>
            ) },
          ]} />
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
      {adding && <NewInvoice onClose={() => setAdding(false)} />}
    </>
  )
}
