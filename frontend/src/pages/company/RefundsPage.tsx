import { useMutation, useQueryClient } from '@tanstack/react-query'
import { RotateCcw } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { dateTime, money } from '../../ui/format'
import { Alert, Badge, Card, PageHeader, Pager } from '../../ui/kit'
import { useFeedback } from '../../ui/feedback'
import { PAGE_SIZE, usePage } from '../../ui/lists'
import { DataTable } from '../../ui/table'

interface Refund { id: string; payment_reference: string; currency: string; amount: string; reason: string; status: string; external_reference: string; system_generated: boolean; created_at: string }
type Verb = 'approve' | 'reject' | 'process'

export function RefundsPage() {
  const { user } = useAuth()
  const canDecide = !!user?.permissions.includes('refunds.manage')
  const qc = useQueryClient()
  const { ask, toast } = useFeedback()
  const q = usePage<Refund>(['refunds'], '/refunds/')
  const act = useMutation({
    mutationFn: ({ r, verb, reference }: { r: Refund; verb: Verb; reference?: string }) => api(`/refunds/${r.id}/${verb}/`, { method: 'POST', json: { reference } }),
    onSuccess: (_d, v) => { toast(`Refund ${v.verb === 'process' ? 'marked as paid' : v.verb === 'approve' ? 'approved' : 'rejected'}.`); qc.invalidateQueries({ queryKey: ['refunds'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  const decide = async (r: Refund, verb: Verb) => {
    const amount = money(r.amount, r.currency)
    if (verb === 'process') {
      const v = await ask({ title: `Mark ${amount} as paid?`, body: 'Only do this once the money has really been returned to the customer.', confirmLabel: 'Mark as paid', fields: [{ name: 'reference', label: 'Payout reference (how it was returned)', required: true }] })
      if (v) act.mutate({ r, verb, reference: v.reference })
    } else if (await ask({ title: `${verb === 'approve' ? 'Approve' : 'Reject'} this refund of ${amount}?`, confirmLabel: verb === 'approve' ? 'Approve' : 'Reject', danger: verb === 'reject' })) {
      act.mutate({ r, verb })
    }
  }
  return (
    <>
      <PageHeader title="Refunds" description="Approve a request, return the money to the customer, then record the payout reference." />
      <Card flush>
        {q.isError && <div className="p-4"><Alert tone="error">{errorText(q.error)}</Alert></div>}
        <DataTable caption="Refunds" rows={q.rows} loading={q.isLoading} rowKey={(r) => r.id} empty={{ title: 'No refunds', icon: <RotateCcw size={20} /> }}
          columns={[
            { header: 'Requested', cell: (r) => dateTime(r.created_at) },
            { header: 'Payment', cell: (r) => <span><span className="font-semibold text-strong">{r.payment_reference}</span>{r.system_generated && <span className="block text-xs text-muted">Created automatically</span>}</span> },
            { header: 'Reason', cell: (r) => <span>{r.reason}{r.external_reference && <span className="block text-xs text-muted">Payout {r.external_reference}</span>}</span> },
            { header: 'Amount', align: 'right', cell: (r) => <b className="tabular">{money(r.amount, r.currency)}</b> },
            { header: 'Status', cell: (r) => <Badge status={r.status} /> },
            { header: '', align: 'right', cell: (r) => canDecide && (
              <span className="flex justify-end gap-2">
                {r.status === 'requested' && <>
                  <button type="button" className="btn-success btn-sm" onClick={() => decide(r, 'approve')}>Approve</button>
                  <button type="button" className="btn-ghost btn-sm" onClick={() => decide(r, 'reject')}>Reject</button>
                </>}
                {r.status === 'approved' && <button type="button" className="btn-primary btn-sm" onClick={() => decide(r, 'process')}>Mark as paid</button>}
              </span>
            ) },
          ]} />
        <Pager page={q.page} total={q.count} size={PAGE_SIZE} onPage={q.setPage} />
      </Card>
    </>
  )
}
